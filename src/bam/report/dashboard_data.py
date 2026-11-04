"""G1: the data file the dashboard v2 artifact reads, built from existing run folders (ARCHITECTURE §4).

``build_dashboard_data(root)`` reads three kinds of ``runs/<run_id>/`` folder and copies their numbers into one
JSON-ready dict. It computes nothing: every value is taken as written in a run output and carries its
``source`` (``runs/<run_id>/<file>#<pointer>``) and ``as_of``.

Kinds are told apart by ``manifest.json``, never by folder name:

- ``bam run`` (``bam.cli.run``): no ``kind`` key; ``command`` starts ``bam run``. Read: ``result.json`` and
  ``parking/bam_2022_2026_parking/daily_NAV.csv``.
- ``bam snapshot`` (``bam.cli.snapshot``): ``kind == "bam snapshot"``. Read: ``snapshot.json``.
- ``bam agents run`` (``bam.agents.orchestrator.run_daily``): ``kind == "bam agents run"``. Read:
  ``agents_section.json`` and ``brief.md`` (a passed brief only).

Folders without a ``manifest.json`` (pytest's temp folder) and manifests of other kinds are passed over. The
latest run of a kind is: ``bam run`` by (``started``, run id); ``bam snapshot`` by (``as_of``, run id), as
``bam_data.list_snapshots``; ``bam agents run`` by (snapshot ``as_of``, ``started``, run id). "Latest" passes
over ``bam run`` folders not on the default data version and dry agents runs (``default_eligible``).

Every file read is first checked against its manifest's ``outputs`` (path and SHA-256), and parsed from the
bytes that were hashed. A file that is missing, unlisted or changed leaves its section(s) empty with a caveat;
it is never included and never replaced by an older run. A kind with no run gives empty sections and a caveat.

Pointers: JSON files use RFC 6901 (``bam.agents.sources.resolve_pointer``), and each value is read back
through its own pointer. ``daily_NAV.csv`` is a table, so its series cite a row filter, e.g.
``runs/<id>/parking/bam_2022_2026_parking/daily_NAV.csv#cohort=...&fill=open&etf_cost_per_side=0.0005&choice=CASH_0``;
the series' ``as_of`` is its last date and each point's own date is in ``date``.

``write_dashboard_data(path, data)`` writes the dict as JSON with every object's keys sorted, except that the
top-level ``disclaimer`` is always the last field. It writes one file, under ``runs/`` and outside every run
folder, and never overwrites unless asked.

Run locally (Windows):  .venv\\Scripts\\python -m bam.report.dashboard_data --out runs\\dashboard\\<name>.json
(with ``src`` on the path, as pytest.ini sets it; or ``.venv\\Scripts\\python src\\bam\\report\\dashboard_data.py``).

Research only, not investment advice.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from pathlib import Path

if __package__ in (None, ""):  # run as a script: make ``import bam`` work without installing the package
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bam import legacy_repro as lr
from bam.agents.sources import PointerError, escape_token, resolve_pointer
from bam.data.store import DATA_VERSION

ROOT = lr.ROOT
DISCLAIMER = "Research only, not investment advice. Past results don't predict future returns."
SCHEMA = "alphaforge dashboard v2 data (G1)"
MANIFEST_FILE = "manifest.json"

BAM_RUN, SNAPSHOT, AGENTS = "bam run", "bam snapshot", "bam agents run"
KINDS = (BAM_RUN, SNAPSHOT, AGENTS)

RESULT_FILE = "result.json"
NAV_FILE = "parking/bam_2022_2026_parking/daily_NAV.csv"
SNAPSHOT_FILE = "snapshot.json"
SECTION_FILE, BRIEF_FILE = "agents_section.json", "brief.md"

# The headline cohort of bam.cli (HEADLINE_COHORT, open fill, HEADLINE_COST); repeated here so this module stays
# light, and checked against bam.cli in the tests.
HEADLINE_COHORT = "2022_full_with_disclosed_fallback"
HEADLINE_FILL = "open"
HEADLINE_COST = 0.0005

# Units of the copied numbers, by key (for the dashboard's formatting only; values are never converted).
UNITS = {"cagr": "fraction", "net_cagr": "fraction", "gross_cagr": "fraction", "max_drawdown": "fraction",
         "final_wealth": "rupees", "capital": "rupees", "review_decisions": "count",
         "cash_review_decisions": "count", "cash_intervals": "count", "cash_sessions": "count",
         "total_sessions": "count", "sessions": "count"}


class _Untrusted(Exception):
    """A run file failed its manifest check (missing, unlisted or SHA-256 changed)."""


# --- reading run folders --------------------------------------------------------------------------------

def run_kind(manifest: dict) -> str | None:
    """``bam run``, ``bam snapshot``, ``bam agents run`` or None, from the manifest only (module docstring)."""
    kind = manifest.get("kind")
    if kind in (SNAPSHOT, AGENTS):
        return kind
    cmd = manifest.get("command")
    if kind is None and isinstance(cmd, str) and cmd.split()[:2] == ["bam", "run"]:
        return BAM_RUN
    return None


def _sort_key(kind: str, run_id: str, m: dict) -> tuple:
    if kind == SNAPSHOT:
        return (str(m.get("as_of") or ""), run_id)
    if kind == AGENTS:
        return (str((m.get("snapshot") or {}).get("as_of") or ""), str(m.get("started") or ""), run_id)
    return (str(m.get("started") or ""), run_id)


def scan_runs(root: Path = ROOT) -> tuple[dict[str, list[tuple[str, dict]]], list[str]]:
    """``{kind: [(run_id, manifest), ...]}`` oldest first, and caveats for unreadable manifests."""
    runs = Path(root) / "runs"
    found: dict[str, list[tuple[str, dict]]] = {k: [] for k in KINDS}
    caveats: list[str] = []
    if not runs.is_dir():
        return found, caveats
    for d in sorted(p for p in runs.iterdir() if p.is_dir()):
        mp = d / MANIFEST_FILE
        if not mp.is_file():
            continue
        try:
            m = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            caveats.append(f"skipped runs/{d.name}: {MANIFEST_FILE} is not readable JSON ({e})")
            continue
        kind = run_kind(m) if isinstance(m, dict) else None
        if kind is not None:
            found[kind].append((d.name, m))
    for kind in KINDS:
        found[kind].sort(key=lambda r, k=kind: _sort_key(k, r[0], r[1]))
    return found, caveats


def read_checked(root: Path, run_id: str, manifest: dict, rel: str) -> bytes:
    """The bytes of ``runs/<run_id>/<rel>`` after they match the manifest's ``outputs``; raises ``_Untrusted``."""
    listed = {o.get("path"): o.get("sha256") for o in manifest.get("outputs") or [] if isinstance(o, dict)}
    if rel not in listed:
        raise _Untrusted(f"runs/{run_id}/{rel} is not listed in its manifest's outputs")
    p = Path(root) / "runs" / run_id / rel
    if not p.is_file():
        raise _Untrusted(f"runs/{run_id}/{rel} is missing")
    data = p.read_bytes()
    if hashlib.sha256(data).hexdigest() != listed[rel]:
        raise _Untrusted(f"runs/{run_id}/{rel} does not match the SHA-256 in its manifest")
    return data


def _json_checked(root, run_id, manifest, rel) -> dict:
    try:
        return json.loads(read_checked(root, run_id, manifest, rel).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise _Untrusted(f"runs/{run_id}/{rel} is not readable JSON ({e})") from None


def _ptr(*tokens) -> str:
    return "".join("/" + escape_token(str(t)) for t in tokens)


def _cite(doc, run_id: str, file: str, pointer: str, as_of, unit: str | None = None) -> dict:
    """``{"value", "source", "as_of"[, "unit"]}``: the value read back through its own pointer."""
    out = {"value": resolve_pointer(doc, pointer), "source": f"runs/{run_id}/{file}#{pointer}", "as_of": as_of}
    if unit:
        out["unit"] = unit
    return out


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# --- sections -------------------------------------------------------------------------------------------

def overview_section(result: dict, run_id: str) -> dict:
    """The protected headline numbers of ``result.json`` (docs/STRATEGY_RULES.md section 3), each cited."""
    as_of = result["baseline_window"]["end"]

    def c(*tokens, unit=None):
        return _cite(result, run_id, RESULT_FILE, _ptr(*tokens), as_of, unit)

    def rows(key, label_keys):
        out = []
        for i, r in enumerate(result["summary"][key]):
            row = {k: r[k] for k in label_keys}
            row.update({k: c("summary", key, i, k, unit=UNITS[k])
                        for k in ("cagr", "max_drawdown", "final_wealth") if k in r})
            out.append(row)
        return out

    facts = result["summary"]["bam_cash_2022_2026"]
    bam_cash = {k: c("summary", "bam_cash_2022_2026", k, unit=UNITS.get(k)) for k, v in facts.items()
                if _is_number(v)}
    bam_cash["annual_returns"] = {y: c("summary", "bam_cash_2022_2026", "annual_returns", y, unit="fraction")
                                  for y in facts.get("annual_returns") or {}}
    checks = result["baseline_check"]["checks"]
    w = result["baseline_window"]
    return {
        "run_id": run_id, "as_of": as_of, "data_version": result.get("data_version"),
        "window": {"start": w["start"], "end": w["end"], "fill": w.get("fill"), "costs": w.get("costs"),
                   "capital": c("baseline_window", "capital", unit="rupees")},
        "parking_2022_2026": rows("parking_2022_2026", ["choice"]),
        "parking_2016_2020": rows("parking_2016_2020", ["period", "choice"]),
        "bam_cash_2022_2026": bam_cash,
        "baseline_check": {"passed": c("baseline_check", "passed"),
                           "failed_checks": [x["check"] for x in checks if x.get("result") != "PASS"],
                           "source": f"runs/{run_id}/{RESULT_FILE}#/baseline_check/checks", "as_of": as_of},
    }


def cash_intervals_section(result: dict, run_id: str) -> dict:
    """Each 2022-26 cash interval of ``result.json``: entry, re-entry and each choice's net parking return. An
    interval's as_of is its re-entry date, or the window's end for one still open."""
    end = result["baseline_window"]["end"]
    out = []
    for i, iv in enumerate(result["cash_intervals_2022_2026"]):
        as_of = iv["re_entry"] or end
        p = ("cash_intervals_2022_2026", i)
        out.append({"entry": iv["entry"], "re_entry": iv["re_entry"], "open_at_end": iv["open_at_end"],
                    "sessions_in_cash": _cite(result, run_id, RESULT_FILE, _ptr(*p, "sessions_in_cash"), as_of,
                                              "count"),
                    "net_parking_return": {ch: _cite(result, run_id, RESULT_FILE,
                                                     _ptr(*p, "net_parking_return", ch), as_of, "fraction")
                                           for ch in iv["net_parking_return"]}})
    return {"run_id": run_id, "as_of": end, "intervals": out}


def nav_section(nav_csv: bytes, run_id: str) -> dict:
    """The headline cohort's daily NAV per parking choice, copied row by row from ``daily_NAV.csv`` (file order)."""
    series: dict[str, dict] = {}
    for r in csv.DictReader(io.StringIO(nav_csv.decode("utf-8"))):
        if not (r["cohort"] == HEADLINE_COHORT and r["fill"] == HEADLINE_FILL
                and float(r["etf_cost_per_side"]) == HEADLINE_COST):
            continue
        s = series.setdefault(r["choice"], {"date": [], "nav": [], "bam_regime": []})
        s["date"].append(r["date"][:10])
        s["nav"].append(float(r["nav"]))   # the decimal text as written; float() round-trips it
        s["bam_regime"].append(r["bam_regime"])
    rows = f"cohort={HEADLINE_COHORT}&fill={HEADLINE_FILL}&etf_cost_per_side={HEADLINE_COST}"
    out = {choice: {**s, "unit": "rupees", "as_of": s["date"][-1],
                    "source": f"runs/{run_id}/{NAV_FILE}#{rows}&choice={choice}"} for choice, s in series.items()}
    return {"run_id": run_id, "rows": rows, "choices": out}


def today_section(snap: dict, run_id: str) -> dict:
    """BAM at the close of the snapshot's as_of: breadth, its six components, gate, state, next review,
    candidates and the snapshot's caveats."""
    as_of = snap["as_of"]

    def c(*tokens, unit=None):
        return _cite(snap, run_id, SNAPSHOT_FILE, _ptr(*tokens), as_of, unit)

    lr_ = snap.get("last_review")
    return {
        "run_id": run_id, "as_of": as_of, "data_version": snap.get("data_version"),
        "is_review_date": c("is_review_date"),
        "breadth": {"value": c("breadth", "value", unit="fraction"), "gate": c("breadth", "gate", unit="fraction"),
                    "distance_to_gate_pp": c("breadth", "distance_to_gate_pp", unit="pp"),
                    "components": {k: c("breadth", "components", k, unit="fraction")
                                   for k in snap["breadth"]["components"]}},
        "universe": {"members": c("universe", "members", unit="count"),
                     "breadth_eligible": c("universe", "breadth_eligible", unit="count")},
        "gate_if_reviewed_today": c("gate_if_reviewed_today"),
        "state": c("bam_state", "state"), "target": c("bam_state", "target"),
        "holdings_at_close": c("bam_state", "holdings_at_close"),
        "next_review_date": c("next_review_date"),
        "candidates": c("candidates"),
        "last_review": None if lr_ is None else {
            "signal_date": lr_["signal_date"], "execution_date": lr_["execution_date"],
            "decision": c("last_review", "decision"), "breadth": c("last_review", "breadth", unit="fraction")},
        "caveats": list(snap.get("caveats") or []),
    }


def brief_section(root: Path, run_id: str, manifest: dict, caveats: list[str]) -> dict:
    """The agents run's brief: status, text (passed) or problems (blocked), findings counts and usage totals.
    A failed run or a blocked brief is shown as such; ``brief.md`` is read only for a passed brief."""
    snap_info = manifest.get("snapshot") or {}
    as_of = snap_info.get("as_of")
    sec = _json_checked(root, run_id, manifest, SECTION_FILE)

    def c(*tokens, unit=None):
        return _cite(sec, run_id, SECTION_FILE, _ptr(*tokens), as_of, unit)

    def m(*tokens):
        return _cite(manifest, run_id, MANIFEST_FILE, _ptr(*tokens), as_of)

    out = {"run_id": run_id, "as_of": as_of, "snapshot_run_id": snap_info.get("run_id"),
           "dry_run": m("dry_run"), "run_status": m("status"), "failure_reason": m("failure_reason"),
           "status": c("brief", "status"), "attempts": c("brief", "attempts", unit="count"),
           "problems": c("brief", "problems"),
           "findings_counts": {k: c("findings", "counts", k, unit="count") for k in sec["findings"]["counts"]},
           "usage_total": {k: c("usage", "total", k, unit=("usd" if k == "cost_usd" else "count"))
                           for k in sec["usage"]["total"]},
           "text": None}
    if sec["brief"]["status"] == "passed":
        try:
            text = read_checked(root, run_id, manifest, BRIEF_FILE).decode("utf-8")
            out["text"] = {"value": text, "source": f"runs/{run_id}/{BRIEF_FILE}", "as_of": as_of}
        except (_Untrusted, UnicodeDecodeError) as e:
            caveats.append(f"brief: text left out: {e}")
    return out


# --- build ----------------------------------------------------------------------------------------------

def default_eligible(kind: str, m: dict) -> bool:
    """May this run be picked as "latest" when no run id is given? Test and check runs are passed over: a
    ``bam run`` must be on the default data version (the golden fixture writes v1 runs), and an agents run must
    not be a dry run (its brief is written by code, not the model). An explicit run id may still name either."""
    if kind == BAM_RUN:
        return m.get("data_version") == DATA_VERSION
    if kind == AGENTS:
        return m.get("dry_run") is not True
    return True


def _pick(found: dict, kind: str, run_id: str | None, caveats: list[str]) -> tuple[str, dict] | None:
    runs = found[kind]
    if run_id is None:
        if not runs:
            caveats.append(f"no {kind} folder under runs/")
            return None
        eligible = [r for r in runs if default_eligible(kind, r[1])]
        if not eligible:
            caveats.append(f"no {kind} folder is eligible as latest (default data version {DATA_VERSION}, "
                           f"not a dry run); used the latest of any: runs/{runs[-1][0]}")
            return runs[-1]
        return eligible[-1]
    for rid, m in runs:
        if rid == run_id:
            return rid, m
    caveats.append(f"runs/{run_id} is not a {kind} folder (by its manifest)")
    return None


def _runs_section(root, found, selected) -> list[dict]:
    rows = []
    for kind in KINDS:
        for rid, m in found[kind]:
            git = m.get("git") or {}
            row = {"run_id": rid, "kind": kind, "git_commit": git.get("commit"),
                   "git_dirty": bool(git.get("dirty_files")), "data_version": m.get("data_version"),
                   "selected": selected.get(kind) == rid, "as_of": None, "date_range": None}
            if kind == SNAPSHOT:
                row["as_of"] = m.get("as_of")
            elif kind == AGENTS:
                row.update(as_of=(m.get("snapshot") or {}).get("as_of"),
                           snapshot_run_id=(m.get("snapshot") or {}).get("run_id"),
                           status=m.get("status"), brief_status=(m.get("brief") or {}).get("status"),
                           dry_run=m.get("dry_run"))
            else:
                try:
                    w = _json_checked(root, rid, m, RESULT_FILE)["baseline_window"]
                    row["date_range"] = {"start": w["start"], "end": w["end"]}
                except (_Untrusted, KeyError, TypeError):
                    row["date_range"] = None   # the overview/caveats say why for the selected run
                row["baseline_check_passed"] = m.get("baseline_check_passed")
            rows.append(row)
    return rows


def build_dashboard_data(root: Path = ROOT, bam_run_id: str | None = None, snapshot_run_id: str | None = None,
                         agents_run_id: str | None = None) -> dict:
    """The dashboard v2 data from ``root/runs`` (module docstring). Each ``None`` run id means the latest run of
    that kind. Deterministic: the same folders give the same dict. Reads only; writes nothing."""
    root = Path(root)
    found, caveats = scan_runs(root)
    sections = {"overview": {}, "nav": {}, "cash_intervals": {}, "today": {}, "brief": {}}
    selected = {}

    bam = _pick(found, BAM_RUN, bam_run_id, caveats)
    if bam:
        rid, m = bam
        selected[BAM_RUN] = rid
        try:
            result = _json_checked(root, rid, m, RESULT_FILE)
            sections["overview"] = overview_section(result, rid)
            sections["cash_intervals"] = cash_intervals_section(result, rid)
            if not result["baseline_check"]["passed"]:
                caveats.append(f"overview: runs/{rid} did not pass its baseline check "
                               f"({', '.join(sections['overview']['baseline_check']['failed_checks'])})")
        except (_Untrusted, KeyError, TypeError, PointerError) as e:
            sections["overview"], sections["cash_intervals"] = {}, {}
            caveats.append(f"overview and cash_intervals left out: {e}")
        try:
            sections["nav"] = nav_section(read_checked(root, rid, m, NAV_FILE), rid)
            if not sections["nav"]["choices"]:
                caveats.append(f"nav: no {HEADLINE_COHORT} open-fill rows in runs/{rid}/{NAV_FILE}")
        except (_Untrusted, UnicodeDecodeError, KeyError, ValueError) as e:
            sections["nav"] = {}
            caveats.append(f"nav left out: {e}")

    snap = _pick(found, SNAPSHOT, snapshot_run_id, caveats)
    if snap:
        rid, m = snap
        selected[SNAPSHOT] = rid
        try:
            sections["today"] = today_section(_json_checked(root, rid, m, SNAPSHOT_FILE), rid)
        except (_Untrusted, KeyError, TypeError, PointerError) as e:
            caveats.append(f"today left out: {e}")

    agents = _pick(found, AGENTS, agents_run_id, caveats)
    if agents:
        rid, m = agents
        selected[AGENTS] = rid
        try:
            sections["brief"] = brief_section(root, rid, m, caveats)
            used = sections["brief"]["snapshot_run_id"]
            if snap and used != snap[0]:
                caveats.append(f"brief: agents run {rid} is on snapshot {used}, not on today's snapshot {snap[0]}")
            if sections["brief"]["status"]["value"] == "blocked":
                caveats.append(f"brief: the brief of {rid} was blocked by the Verifier and is not shown")
            if sections["brief"]["run_status"]["value"] == "failed":
                caveats.append(f"brief: agents run {rid} failed: {sections['brief']['failure_reason']['value']}")
        except (_Untrusted, KeyError, TypeError, PointerError) as e:
            sections["brief"] = {}
            caveats.append(f"brief left out: {e}")

    data = {"schema": SCHEMA, "selected": {k: selected.get(k) for k in KINDS},
            "runs": _runs_section(root, found, selected), "caveats": caveats, **sections}
    return _ordered(data)


def _sorted(obj):
    if isinstance(obj, dict):
        return {k: _sorted(obj[k]) for k in sorted(obj)}
    if isinstance(obj, list):
        return [_sorted(v) for v in obj]
    return obj


def _ordered(data: dict) -> dict:
    """Every object's keys sorted, then the disclaimer as the last top-level field."""
    out = _sorted({k: v for k, v in data.items() if k != "disclaimer"})
    out["disclaimer"] = DISCLAIMER
    return out


def dumps(data: dict) -> str:
    return json.dumps(_ordered(data), indent=2, ensure_ascii=False, allow_nan=False) + "\n"


# --- write ----------------------------------------------------------------------------------------------

def write_dashboard_data(path, data: dict, *, overwrite: bool = False, root: Path = ROOT) -> Path:
    """Write ``data`` to ``path`` (relative paths are under ``root``). Refuses a path outside ``root/runs``, a
    path inside a run folder (one with a ``manifest.json``, so no run output is ever replaced) and an existing
    file unless ``overwrite=True``. Creates missing parent folders under ``runs/``."""
    root = Path(root)
    p = Path(path)
    p = (p if p.is_absolute() else root / p).resolve()
    runs = (root / "runs").resolve()
    if runs not in p.parents:
        raise ValueError(f"refusing to write {p}: dashboard data goes under {runs}")
    for d in p.parents:
        if d == runs:
            break
        if (d / MANIFEST_FILE).exists():
            raise ValueError(f"refusing to write {p}: {d} is a run folder; run outputs are never replaced")
    if p.exists() and not overwrite:
        raise FileExistsError(f"refusing to overwrite {p}; pass overwrite=True")
    text = dumps(data)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dashboard_data", description="Build the dashboard v2 data JSON (research only).")
    ap.add_argument("--out", required=True, help="output file under runs/, outside every run folder")
    ap.add_argument("--bam-run-id", default=None)
    ap.add_argument("--snapshot-run-id", default=None)
    ap.add_argument("--agents-run-id", default=None)
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args(argv)
    data = build_dashboard_data(ROOT, args.bam_run_id, args.snapshot_run_id, args.agents_run_id)
    out = write_dashboard_data(args.out, data, overwrite=args.overwrite)
    print(f"Wrote {out}")
    print("Selected: " + ", ".join(f"{k} {v}" for k, v in data["selected"].items()))
    for c in data["caveats"]:
        print(f"Caveat: {c}")
    print(DISCLAIMER)
    return 0


if __name__ == "__main__":
    sys.exit(main())
