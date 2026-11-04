"""D1 Portfolio agent, deterministic part: the owner's Kite holdings as a sourced snapshot and findings.

ARCHITECTURE §5.1: the Portfolio agent tracks value, P&L, concentration and overlap with BAM candidates. Hard
rule 6: every number here comes from Python arithmetic on the holdings rows, never from an LLM. Hard rule 1: the
rows come from Kite ``get_holdings`` through the read-only allowlist (``bam.agents.tools``); nothing in this
module calls Kite, the network or the engine. Hard rule 9: the owner's holdings are private, so they are written
only below ``runs/`` (git-ignored, as is ``**/holdings*.json``), and tests use synthetic rows only.

``holdings_snapshot(holdings, as_of, bam_snapshot)`` builds a JSON-ready dict from ``get_holdings``-shaped rows
(``HOLDING_KEYS``):

- per holding: cost (quantity x average_price), value (quantity x last_price), P&L (value - cost), P&L as a
  fraction of cost, and weight (value / total value of the priced holdings);
- totals over the priced holdings;
- concentration: the largest weight, the top-5 weight (``TOP_N``) and the Herfindahl index (sum of squared
  weights);
- overlap: held symbols that are BAM candidates or in the momentum or alpha top 10 of ``bam_snapshot``;
- caveats.

A holding whose ``last_price`` is missing, zero, negative or not a finite number has no value: it is left out of
the totals, the weights and concentration, and named in the caveats. No price is carried forward and no other
price (``close_price``, the BAM snapshot) is used in its place. The rows carry no sector, so there is no sector
breakdown, and none is guessed.

``write_holdings_run`` writes ``runs/<run_id>/holdings.json`` and a ``manifest.json`` with its SHA-256, so the
Verifier checks the Portfolio agent's findings the way it checks the BAM Tracker's. ``holdings_findings`` turns
the snapshot into findings citing ``runs/<run_id>/holdings.json#<pointer>`` (``bam.agents.sources``).

Research only, not investment advice. No claim uses buy/sell wording (``BANNED_WORDS``, tested).
"""
from __future__ import annotations

import hashlib
import json
import math
import platform
import sys
from datetime import date, datetime
from pathlib import Path

from bam.agents.sources import (HOLDINGS_FILE, HOLDINGS_SOURCE_NAME, canonical_value, holdings_source_url,
                                resolve_pointer)
from bam.agents.wording import BANNED_WORDS, DISCLAIMER  # noqa: F401  (BANNED_WORDS: claims are tested against it)

ROOT = Path(__file__).resolve().parents[3]
MANIFEST_FILE = "manifest.json"
KIND = "kite holdings snapshot"
AGENT = "portfolio"
TOPIC = "Portfolio"
TOP_N = 5

# The keys of a Kite ``get_holdings`` row that this module reads (C1 handoff: ``get_holdings`` is on the
# read-only allowlist). Other keys Kite returns are ignored. Every row must have all of these.
HOLDING_KEYS = ("tradingsymbol", "exchange", "isin", "quantity", "average_price", "last_price", "close_price",
                "pnl", "day_change")

STANDING_CAVEATS = (
    "Kite get_holdings rows carry no sector or industry field, so there is no sector breakdown; sectors are "
    "never guessed.",
    "Values use Kite's last_price as read; they are not checked against an NSE close.",
    "Only the quantity field is counted; any other quantity fields Kite returns are not added.",
    "P&L is unrealised, pre-tax and before charges: value minus quantity x average_price. Kite's own pnl is "
    "kept as kite_pnl for comparison.",
)


def _finite(x) -> float | None:
    """``x`` as a float if it is a finite number (not a bool); otherwise None."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    x = float(x)
    return x if math.isfinite(x) else None


def _as_of(as_of) -> str:
    if isinstance(as_of, datetime):
        raise ValueError(f"as_of must be a date, not a datetime: {as_of!r}")
    if isinstance(as_of, date):
        return as_of.isoformat()
    try:
        return date.fromisoformat(as_of).isoformat()
    except (TypeError, ValueError):
        raise ValueError(f"as_of {as_of!r} is not a YYYY-MM-DD date") from None


def _check_row(i: int, row) -> None:
    """Raise ``ValueError`` if a row lacks a ``HOLDING_KEYS`` key or has an unusable symbol, quantity or cost."""
    if not isinstance(row, dict):
        raise ValueError(f"holding {i} is a {type(row).__name__}, not a dict")
    missing = [k for k in HOLDING_KEYS if k not in row]
    if missing:
        raise ValueError(f"holding {i} lacks the get_holdings key(s): {', '.join(missing)}")
    sym = row["tradingsymbol"]
    if not isinstance(sym, str) or not sym.strip():
        raise ValueError(f"holding {i} has no tradingsymbol")
    q, avg = _finite(row["quantity"]), _finite(row["average_price"])
    if q is None or q < 0:
        raise ValueError(f"holding {i} ({sym}): quantity {row['quantity']!r} is not a non-negative number")
    if avg is None or avg < 0:
        raise ValueError(f"holding {i} ({sym}): average_price {row['average_price']!r} is not a non-negative number")


def _holding(row: dict) -> dict:
    """One holding's figures before weights. ``value`` and everything after it are None without a usable price."""
    q, avg = _finite(row["quantity"]), _finite(row["average_price"])
    lp = _finite(row["last_price"])
    price = lp if lp is not None and lp > 0 else None
    cost = q * avg
    value = q * price if price is not None else None
    pnl = value - cost if value is not None else None
    return {
        "tradingsymbol": row["tradingsymbol"], "exchange": row["exchange"], "isin": row["isin"],
        "quantity": int(q) if q.is_integer() else q, "average_price": avg, "last_price": price,
        "close_price": _finite(row["close_price"]), "day_change": _finite(row["day_change"]),
        "priced": price is not None, "cost": cost, "value": value, "pnl": pnl,
        "pnl_pct": pnl / cost if pnl is not None and cost > 0 else None, "weight": None,
        "kite_pnl": _finite(row["pnl"]),
    }


def _overlap(holdings: list[dict], bam_snapshot: dict) -> dict:
    """Held symbols (matched on tradingsymbol) that are candidates or in either top 10 of ``bam_snapshot``."""
    if not isinstance(bam_snapshot, dict) or bam_snapshot.get("kind") != "bam snapshot":
        raise ValueError("not a bam snapshot: expected a dict with kind 'bam snapshot'")
    cands = set(bam_snapshot["candidates"])
    ranks = {key: {r["symbol"]: r["rank"] for r in bam_snapshot[key]} for key in ("momentum_top10", "alpha_top10")}
    rows = []
    for sym in dict.fromkeys(h["tradingsymbol"] for h in holdings):   # first-seen order, each symbol once
        mom, alp = ranks["momentum_top10"].get(sym), ranks["alpha_top10"].get(sym)
        if sym not in cands and mom is None and alp is None:
            continue
        weights = [h["weight"] for h in holdings if h["tradingsymbol"] == sym and h["weight"] is not None]
        rows.append({"symbol": sym, "weight": sum(weights) if weights else None, "candidate": sym in cands,
                     "momentum_rank": mom, "alpha_rank": alp})
    return {"bam_snapshot_as_of": bam_snapshot.get("as_of"), "bam_snapshot_git_commit": bam_snapshot.get("git_commit"),
            "count": len(rows), "holdings": rows}


def holdings_snapshot(holdings: list[dict], as_of, bam_snapshot: dict | None) -> dict:
    """The holdings snapshot (module docstring) for Kite ``get_holdings`` rows read on ``as_of``.

    Holdings are ordered by value, largest first, then the unpriced ones; ties by tradingsymbol, then exchange.
    Raises ``ValueError`` for a row that lacks a ``HOLDING_KEYS`` key or has no symbol, a negative or non-numeric
    quantity or average price, or for a ``bam_snapshot`` that is not one.
    """
    as_of = _as_of(as_of)
    if not isinstance(holdings, list):
        raise ValueError("holdings must be a list of get_holdings rows")
    for i, row in enumerate(holdings):
        _check_row(i, row)
    hs = [_holding(r) for r in holdings]
    hs.sort(key=lambda h: (not h["priced"], -(h["value"] or 0.0), h["tradingsymbol"], str(h["exchange"])))
    priced = [h for h in hs if h["priced"]]
    unpriced = [h for h in hs if not h["priced"]]

    total = sum(h["value"] for h in priced) if priced else None
    for h in priced:
        h["weight"] = h["value"] / total if total else None
    cost = sum(h["cost"] for h in priced)
    pnl = total - cost if total is not None else None
    totals = {"holdings": len(hs), "priced": len(priced), "unpriced": len(unpriced), "value": total,
              "cost": cost if priced else None, "pnl": pnl,
              "pnl_pct": pnl / cost if pnl is not None and cost > 0 else None,
              "cost_unpriced": sum(h["cost"] for h in unpriced)}

    weighted = sorted((h for h in priced if h["weight"] is not None), key=lambda h: -h["weight"])
    concentration = {
        "largest_weight": weighted[0]["weight"] if weighted else None,
        "largest_symbol": weighted[0]["tradingsymbol"] if weighted else None,
        "top5_weight": sum(h["weight"] for h in weighted[:TOP_N]) if weighted else None,
        "top5_symbols": [h["tradingsymbol"] for h in weighted[:TOP_N]],
        "herfindahl": sum(h["weight"] ** 2 for h in weighted) if weighted else None,
    }

    caveats = list(STANDING_CAVEATS)
    if not hs:
        caveats.append("No holdings were given.")
    if unpriced:
        caveats.append(f"{len(unpriced)} holding(s) have no usable last_price on {as_of} and get no value; they are "
                       "left out of totals, weights and concentration, and no price is carried forward: "
                       + ", ".join(h["tradingsymbol"] for h in unpriced) + ".")
    if total == 0:
        caveats.append("Every priced holding has zero quantity, so total value is zero and weights are not defined.")
    differ = [h["tradingsymbol"] for h in priced if h["kite_pnl"] is None or abs(h["kite_pnl"] - h["pnl"]) > 1]
    if differ:
        caveats.append("Kite's pnl is missing or differs by more than 1 rupee from value minus cost for: "
                       + ", ".join(differ) + ". The figures here use value minus cost.")
    if bam_snapshot is None:
        overlap = None
        caveats.append("No BAM snapshot was given, so overlap with BAM candidates and top-10 lists is not computed.")
    else:
        overlap = _overlap(hs, bam_snapshot)
        caveats.append("Overlap matches Kite tradingsymbol to the BAM snapshot's NSE symbol exactly; a holding "
                       "listed under another symbol (BSE code, renamed company) is not matched.")
        if overlap["bam_snapshot_as_of"] != as_of:
            caveats.append(f"The BAM snapshot is as of {overlap['bam_snapshot_as_of']}, not {as_of}.")

    return {"kind": KIND, "as_of": as_of, "source": "Kite get_holdings (read-only)", "currency": "INR",
            "holdings": hs, "totals": totals, "concentration": concentration, "overlap": overlap,
            "caveats": caveats, "disclaimer": DISCLAIMER}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_holdings_run(run_dir, snapshot: dict, root: Path = ROOT) -> Path:
    """Write ``run_dir/holdings.json`` and ``run_dir/manifest.json``; return ``run_dir``.

    ``run_dir`` must be a new folder directly under ``root/runs`` (git-ignored) with a valid run id. Anything
    else, an existing folder, or a snapshot that is not a holdings snapshot or not strict JSON (NaN), is refused
    before anything is written.
    """
    runs = (Path(root) / "runs").resolve()
    run_dir = Path(run_dir)
    target = run_dir.resolve()
    if target.parent != runs:
        raise ValueError(f"{run_dir} is not a folder directly under {runs}; holdings are written only below runs/")
    holdings_source_url(target.name, "")   # raises ValueError on a bad run id
    if target.exists():
        raise FileExistsError(f"{target} exists; runs are never overwritten")
    if not isinstance(snapshot, dict) or snapshot.get("kind") != KIND:
        raise ValueError(f"not a holdings snapshot: expected a dict with kind {KIND!r}")
    text = json.dumps(snapshot, indent=2, allow_nan=False, ensure_ascii=False)
    started = datetime.now().isoformat(timespec="seconds")
    runs.mkdir(parents=True, exist_ok=True)
    target.mkdir(exist_ok=False)
    path = target / HOLDINGS_FILE
    path.write_text(text, encoding="utf-8")
    manifest = {"run_id": target.name, "kind": KIND, "as_of": snapshot["as_of"], "started": started,
                "finished": datetime.now().isoformat(timespec="seconds"), "python": sys.version.split()[0],
                "platform": platform.platform(), "source": snapshot.get("source"),
                "private": "Owner's holdings: runs/ is git-ignored; never copy this folder into Git.",
                "outputs": [{"path": HOLDINGS_FILE, "sha256": _sha256(path)}], "disclaimer": DISCLAIMER}
    (target / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return target


# --- findings -----------------------------------------------------------------------------------------

def _rupees(x: float) -> str:
    """Rupees with thousands commas and two decimals, for reading only (``-1234.5`` → ``-₹1,234.50``)."""
    return f"{'-' if x < 0 else ''}₹{abs(x):,.2f}"


def _pct(x: float) -> str:
    return f"{x * 100:.2f}%"


def _finding(snap: dict, run_id: str, pointer: str, claim: str, unit: str | None = None,
             subject_type: str = "topic", subject: str = TOPIC) -> dict:
    """One finding's ``FindingsStore.add_finding`` keyword arguments, minus ``run_id`` and ``created_at``."""
    return {"agent": AGENT, "subject_type": subject_type, "subject": subject, "claim": claim,
            "value": canonical_value(resolve_pointer(snap, pointer)), "unit": unit,
            "source_url": holdings_source_url(run_id, pointer), "source_name": HOLDINGS_SOURCE_NAME,
            "as_of": snap["as_of"]}


def holdings_findings(holdings_snap: dict, run_id: str) -> list[dict]:
    """The Portfolio agent's findings for one holdings snapshot written to ``runs/<run_id>/``, in a fixed order.

    Order: total value, total P&L, largest weight, top-5 weight, overlap count, then one finding per overlap
    holding (snapshot order) citing its weight. Each finding's value is the cited value in ``holdings.json``.
    """
    if not isinstance(holdings_snap, dict) or holdings_snap.get("kind") != KIND:
        raise ValueError(f"not a holdings snapshot: expected a dict with kind {KIND!r}")
    as_of, t, c = holdings_snap["as_of"], holdings_snap["totals"], holdings_snap["concentration"]
    unpriced = (f" {t['unpriced']} holding(s) without a usable price are left out." if t["unpriced"] else "")
    out = []

    if t["value"] is None:
        claim = f"Total value of the Kite holdings is not available on {as_of}: no holding has a usable price."
    else:
        claim = (f"Total value of the {t['priced']} priced Kite holding(s) is {_rupees(t['value'])} on {as_of}."
                 + unpriced)
    out.append(_finding(holdings_snap, run_id, "/totals/value", claim, "INR"))

    if t["pnl"] is None:
        claim = f"Total unrealised P&L of the Kite holdings is not available on {as_of}: no holding has a usable price."
    else:
        pct = f" ({_pct(t['pnl_pct'])} of cost)" if t["pnl_pct"] is not None else ""
        claim = (f"Total unrealised P&L of the priced Kite holdings is {_rupees(t['pnl'])}{pct} on {as_of}, "
                 "pre-tax and before charges." + unpriced)
    out.append(_finding(holdings_snap, run_id, "/totals/pnl", claim, "INR"))

    if c["largest_weight"] is None:
        claim = f"The largest holding weight is not available on {as_of}: no holding has a usable value."
    else:
        claim = f"The largest holding is {c['largest_symbol']} at {_pct(c['largest_weight'])} of value on {as_of}."
    out.append(_finding(holdings_snap, run_id, "/concentration/largest_weight", claim, "fraction"))

    if c["top5_weight"] is None:
        claim = f"The top-{TOP_N} holding weight is not available on {as_of}: no holding has a usable value."
    else:
        claim = (f"The {len(c['top5_symbols'])} largest holding(s) ({', '.join(c['top5_symbols'])}) are "
                 f"{_pct(c['top5_weight'])} of value on {as_of}.")
    out.append(_finding(holdings_snap, run_id, "/concentration/top5_weight", claim, "fraction"))

    ov = holdings_snap["overlap"]
    if ov is None:
        out.append(_finding(holdings_snap, run_id, "/overlap",
                            f"Overlap with BAM lists is not computed on {as_of}: no BAM snapshot was given."))
        return out
    names = ", ".join(r["symbol"] for r in ov["holdings"]) or "none"
    out.append(_finding(holdings_snap, run_id, "/overlap/count",
                        f"{ov['count']} held stock(s) are BAM candidates or in the momentum or alpha top 10 of the "
                        f"BAM snapshot of {ov['bam_snapshot_as_of']}: {names}.", "count"))
    for i, r in enumerate(ov["holdings"]):
        tags = (["a BAM candidate"] if r["candidate"] else [])
        tags += [f"rank {r[k]} in the {label} top 10" for k, label in (("momentum_rank", "momentum"),
                                                                       ("alpha_rank", "alpha")) if r[k] is not None]
        weight = (f"{_pct(r['weight'])} of value" if r["weight"] is not None else "no usable value")
        out.append(_finding(holdings_snap, run_id, f"/overlap/holdings/{i}/weight",
                            f"{r['symbol']} is held ({weight}) and is {' and '.join(tags)} in the BAM snapshot of "
                            f"{ov['bam_snapshot_as_of']}.", "fraction", subject_type="stock", subject=r["symbol"]))
    return out
