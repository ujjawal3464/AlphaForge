"""AlphaForge command line.

    bam run [--run-id NAME] [--data-version v2|v1]
    bam snapshot --as-of YYYY-MM-DD [--data-version v2|v1] [--run-id NAME]
    bam agents run --snapshot-run-id ID [--dry-run]

Runs the ported BAM pipeline (signals -> six ledgers -> both parking studies -> metrics) on the
hash-checked inputs in ``data/raw/legacy/`` and writes a new ``runs/<run_id>/`` folder:

    signals/    review log and per-member rankings
    ledgers/    NAV, trades, dividends (gross and net) and audit summary for each of the six ledgers
    parking/    bam_2022_2026_parking/ and bam_2016_2020_parking/
    result.json summary metrics, review log, cash intervals, warnings, baseline check
    manifest.json  git commit and dirty files, Python and package versions, SHA-256 of every input and output
    REPORT.md   short human-readable summary

Refuses to run if the run folder already exists or if any input's SHA-256 differs from
docs/DATA_MANIFEST.md. Nothing in data/raw/, legacy_ref/ or tests/golden/ is written.

``bam snapshot`` writes runs/<run_id>/snapshot.json, SNAPSHOT.md and manifest.json: BAM's state at the close of
one date, built only from data dated on or before it (bam.analytics.snapshot). Same refusals as ``bam run``, and
it refuses a date that is not a session or has no closes in the data.

``bam agents run`` runs the daily agents run on one snapshot folder (bam.agents.orchestrator): BAM Tracker and
Verifier in Python, then the Orchestrator's brief, gated by the Verifier. It writes runs/agents_<as_of>_<time>/
with brief.md (or brief_blocked.md), agents_section.json and manifest.json. ``--dry-run`` uses a fixed brief built
from the findings and makes no model call; without it the run uses the Claude Agent SDK and API credits.

Data versions: v2 (default) applies the reviewed entitlement corrections in
src/bam/data/corrections/entitlements_v2.csv and checks the v2 baseline; v1 uses the legacy inputs unchanged and
checks the legacy baseline.

Without an installed ``bam`` entry point, run it as:
    .venv/Scripts/python src/bam/cli.py run            (Windows)
    .venv/bin/python src/bam/cli.py run                (Linux/macOS)
Research only, not investment advice.
"""
from __future__ import annotations

import argparse
import json
import platform
import re
import sys
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):  # run as a script: make ``import bam`` work without installing the package
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd

from bam import legacy_repro as lr
from bam.analytics import metrics
from bam.data import store

DISCLAIMER = "Research only, not investment advice. Past results don't predict future returns."

# Inputs the ported pipeline reads (bam.data.store); every one must be listed in docs/DATA_MANIFEST.md.
INPUT_FILES = ["raw_nse_prices.pkl", "trading_days.txt", "parsed_entitlements.csv", "membership_draft.csv",
               "reconciled_etf_prices.csv", "etf_nse_observations.csv"]
INDEX_GLOB = "prices/NIFTY50_*.json"  # read by store.load_index_close

LEDGER_CONFIGS = [(None, "open"), (None, "close"), ("2017-01-01", "open"), ("2017-01-01", "close"),
                  ("2022-01-01", "open"), ("2022-01-01", "close")]  # same six runs as legacy_repro.STEPS
HEADLINE_SUFFIX = "_2022"  # 2022-26 BAM + cash, open fill: the protected baseline window
# Protected early-period numbers per data version (docs/STRATEGY_RULES.md section 3). v2 adds the A9c entitlement
# corrections; only these four numbers differ from v1 (owner-approved re-baseline, docs/HANDOFF.md A9c fix entry).
PROTECTED_EARLY_BY_VERSION = {
    "v1": lr.PROTECTED_EARLY,
    "v2": [("2016-2020", "CASH_0", 18.11), ("2016-2020", "GOLDBEES", 25.00),
           ("2017-2020", "CASH_0", 16.88), ("2017-2020", "GOLDBEES", 25.53)],
}
HEADLINE_COHORT = "2022_full_with_disclosed_fallback"
HEADLINE_COST = 0.0005  # ETF cost per side of the frozen rules
KNOWN_LIMITATIONS = [
    "Settlement not modelled: sale proceeds are reused the same day (docs/STRATEGY_RULES.md section 4).",
    "Opening-price fills for a stock sale followed by an ETF buy are assumed; order-book depth unverified.",
    "Fractional units, proportional costs and ex-date dividends are approximations; drawdowns use daily closes.",
    "Membership is reconstructed from NSE notices, not certified; some delisted/merged stocks lack prices.",
    "Pre-tax only; no personal income-tax modelling.",
]
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")


class InputHashError(SystemExit):
    """An input is missing, unlisted in docs/DATA_MANIFEST.md, or its SHA-256 differs."""


# --- inputs -------------------------------------------------------------------------------------------

def input_paths(raw_dir: Path = lr.RAW) -> list[Path]:
    return [raw_dir / f for f in INPUT_FILES] + sorted(raw_dir.glob(INDEX_GLOB))


def verify_inputs(paths: list[Path], known: dict[str, str], root: Path = lr.ROOT) -> list[dict]:
    """SHA-256 of each input checked against the manifest; raises InputHashError on any problem."""
    problems, out = [], []
    if not any(p.match("NIFTY50_*.json") for p in paths):
        problems.append(f"no {INDEX_GLOB} files found")
    for p in paths:
        rel = p.resolve().relative_to(root.resolve()).as_posix() if p.is_absolute() else p.as_posix()
        if not p.is_file():
            problems.append(f"{rel}: missing")
            continue
        h = lr.sha256(p)
        if rel not in known:
            problems.append(f"{rel}: not listed in docs/DATA_MANIFEST.md")
        elif known[rel] != h:
            problems.append(f"{rel}: SHA-256 {h[:12]}... does not match docs/DATA_MANIFEST.md {known[rel][:12]}...")
        out.append({"path": rel, "bytes": p.stat().st_size, "sha256": h, "matches_manifest": known.get(rel) == h})
    if problems:
        raise InputHashError("Refusing to run; input check failed:\n  " + "\n  ".join(problems))
    return out


def new_run_dir(run_id: str, runs_dir: Path) -> Path:
    """Validate the run id and return runs_dir/run_id; raises if it already exists (never overwrite)."""
    if not RUN_ID_RE.match(run_id):
        raise SystemExit(f"invalid run id {run_id!r}: use letters, digits, '_', '-', '.' (no path separators)")
    run = runs_dir / run_id
    if run.exists():
        raise SystemExit(f"{run} exists; runs are never overwritten")
    return run


# --- pipeline -----------------------------------------------------------------------------------------

def compute(raw_dir: Path = lr.RAW, data_version: str = "v2") -> dict:
    """Signals -> six ledgers -> both parking studies, all on ported code (deterministic).

    ``data_version``: 'v1' legacy inputs (reproduces the legacy baseline) or 'v2' with the A9c corrections."""
    from bam.analytics.parking_studies import study_2022, study_early
    from bam.engine.ledger import PriceTables, ledger_suffix, run_gross_and_net
    from bam.signals.select import build_signals_from_store

    sig = build_signals_from_store(raw_dir, data_version)
    prices = PriceTables.from_raw(store.load_raw_prices(raw_dir))
    actions = store.load_entitlements(raw_dir, data_version)
    ledgers = {ledger_suffix(fill, start): run_gross_and_net(prices, sig.signals, actions, fill, start)
               for start, fill in LEDGER_CONFIGS}

    def net(suffix):
        return ledgers[suffix][0]["net"].daily.set_index("date")

    etf = store.load_etf_prices(raw_dir)
    parking = {
        "bam_2022_2026_parking": study_2022(net("_2022"), net("_close_2022"), etf),
        "bam_2016_2020_parking": study_early({2016: (net(""), net("_close")), 2017: (net("_2017"), net("_close_2017"))},
                                             etf, store.load_etf_observations(raw_dir)),
    }
    return {"signals": sig, "ledgers": ledgers, "parking": parking, "data_version": data_version}


# --- metrics and checks -------------------------------------------------------------------------------

def _d(x) -> str:
    return pd.Timestamp(x).strftime("%Y-%m-%d")


def headline_parking(daily_2022: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """2022-26 daily NAV per parking choice: full cohort, open fill, frozen ETF cost.

    ``daily_2022``: the ``daily_NAV.csv`` frame of the bam_2022_2026_parking study."""
    d = daily_2022
    d = d[d.cohort.eq(HEADLINE_COHORT) & d["fill"].eq("open") & d.etf_cost_per_side.eq(HEADLINE_COST)]
    return {c: g.reset_index(drop=True) for c, g in d.groupby("choice", sort=False)}


def early_parking(daily_early: pd.DataFrame) -> dict[tuple[str, str], pd.DataFrame]:
    """2016/2017-2020 daily NAV per (period, choice): open fill, frozen ETF cost."""
    d = daily_early
    d = d[d["fill"].eq("open") & d.etf_cost_per_side.eq(HEADLINE_COST)]
    return {k: g.reset_index(drop=True) for k, g in d.groupby(["period", "choice"], sort=False)}


def protected_checks_from(daily_2022: pd.DataFrame, daily_early: pd.DataFrame, net: pd.DataFrame,
                          gross: pd.DataFrame | None, signals: pd.DataFrame,
                          protected_early: list = lr.PROTECTED_EARLY) -> list[dict]:
    """Every protected number of docs/STRATEGY_RULES.md section 3, recomputed through ``metrics`` and compared
    at the published precision. Inputs: the two parking studies' daily NAV frames, the 2022-start net and gross
    ledger daily frames and the review log. ``gross=None`` omits the gross-CAGR check (30 checks, not 31)."""
    res = []
    head = headline_parking(daily_2022)
    for choice, cagr, dd, end, unit in lr.PROTECTED_PARKING:
        s = metrics.nav_summary(head[choice])
        g = "parking_2022_2026"
        got = round(s["cagr"] * 100, 2)
        res.append(lr.check(g, f"{choice} net CAGR %", got, cagr, got == cagr))
        got = round(-s["max_drawdown"] * 100, 2)
        res.append(lr.check(g, f"{choice} max drawdown %", got, dd, got == dd))
        got = round(s["final_wealth"] / unit) * unit
        res.append(lr.check(g, f"{choice} ending value", round(got, 2), end, abs(got - end) < unit / 2))

    early = early_parking(daily_early)
    for period, choice, cagr in protected_early:
        got = round(metrics.nav_summary(early[(period, choice)])["cagr"] * 100, 2)
        res.append(lr.check("early_period", f"{period} {choice} CAGR %", got, cagr, got == cagr))

    first, last = net.date.iloc[0], net.date.iloc[-1]
    iv = metrics.cash_intervals(net.date, net.regime)
    facts = {**metrics.review_counts(signals, first, last), "cash_intervals": len(iv),
             "cash_sessions": metrics.sessions_in_cash(net.regime), "total_sessions": len(net)}
    if gross is not None:
        facts["gross_cagr_pct"] = round(metrics.cagr(gross.nav.iloc[-1], first, last) * 100, 2)
    for k, want in lr.PROTECTED_CASH_FACTS.items():
        if k in facts:
            res.append(lr.check("bam_cash_facts", k, facts[k], want, facts[k] == want))
    res.append(lr.check("cash_intervals", "cash intervals (entry -> re-entry)", iv, lr.PROTECTED_INTERVALS,
                        iv == lr.PROTECTED_INTERVALS))
    yr = metrics.annual_returns(net.date, net.nav)
    for y, want in lr.PROTECTED_ANNUAL.items():
        got = round(yr[y] * 100, 2)
        res.append(lr.check("annual_returns", f"annual net {y} %", got, want, got == want))
    return res


def protected_checks(results: dict) -> list[dict]:
    """The 31 protected checks from the ported results of ``compute()`` (not from the legacy runner)."""
    led = results["ledgers"][HEADLINE_SUFFIX][0]
    return protected_checks_from(results["parking"]["bam_2022_2026_parking"][0]["daily_NAV.csv"],
                                 results["parking"]["bam_2016_2020_parking"][0]["daily_NAV.csv"],
                                 led["net"].daily, led["gross"].daily, results["signals"].signals,
                                 PROTECTED_EARLY_BY_VERSION[results.get("data_version", "v1")])


def warnings_for(results: dict) -> list[dict]:
    out = []
    for suffix, (led, _) in results["ledgers"].items():
        for label, r in led.items():
            for issue in r.issues:
                out.append({"kind": "ledger_issue", "ledger": f"{label}{suffix}", **issue})
            if not r.complete:
                out.append({"kind": "ledger_incomplete", "ledger": f"{label}{suffix}",
                            "detail": f"{len(r.daily)} of {r.sessions} sessions"})
    v22 = results["parking"]["bam_2022_2026_parking"][1]
    vearly = results["parking"]["bam_2016_2020_parking"][1]
    for e in v22["errors"]:
        out.append({"kind": "parking_unavailable", "study": "bam_2022_2026_parking", **e})
    for e in vearly["unavailable_comparisons"]:
        out.append({"kind": "parking_unavailable", "study": "bam_2016_2020_parking", **e})
    fb = results["parking"]["bam_2022_2026_parking"][0]["prelisting_cash_fallbacks.csv"]
    fb = fb[fb.cohort.eq(HEADLINE_COHORT) & fb["fill"].eq("open")]
    for r in fb.itertuples():
        out.append({"kind": "prelisting_cash_fallback", "study": "bam_2022_2026_parking", "choice": r.choice,
                    "entry": _d(r.entry), "asset": r.asset, "detail": r.reason})
    out += [{"kind": "known_limitation", "detail": t} for t in KNOWN_LIMITATIONS]
    return out


def build_result(run_id: str, results: dict) -> dict:
    sig = results["signals"].signals
    led = results["ledgers"][HEADLINE_SUFFIX][0]
    net, gross = led["net"].daily, led["gross"].daily
    facts = metrics.bam_cash_facts(net, gross, sig)
    head = headline_parking(results["parking"]["bam_2022_2026_parking"][0]["daily_NAV.csv"])

    parking_rows = []
    for choice, d in head.items():
        s = metrics.nav_summary(d)
        parking_rows.append({"choice": choice, **s, "annual_returns": metrics.annual_returns(d.date, d.nav)})
    early_rows = [{"period": p, "choice": c, **metrics.nav_summary(d)} for (p, c), d in early_parking(results["parking"]["bam_2016_2020_parking"][0]["daily_NAV.csv"]).items()]

    ints = results["parking"]["bam_2022_2026_parking"][0]["cash_interval_returns.csv"]
    ints = ints[ints.cohort.eq(HEADLINE_COHORT) & ints["fill"].eq("open") & ints.etf_cost_per_side.eq(HEADLINE_COST)]
    by_entry = {}
    for r in ints.itertuples():
        by_entry.setdefault(_d(r.entry), {})[r.choice] = float(r.net_parking_return)
    dates = pd.to_datetime(net.date)
    cash = metrics.cash_mask(net.regime).to_numpy()
    cash_intervals = []
    for entry, reentry in metrics.cash_intervals(net.date, net.regime):
        stop = pd.Timestamp(reentry) if reentry else dates.iloc[-1] + pd.Timedelta(days=1)
        inside = cash & (dates >= pd.Timestamp(entry)).to_numpy() & (dates < stop).to_numpy()
        cash_intervals.append({"entry": entry, "re_entry": reentry, "open_at_end": reentry is None,
                               "sessions_in_cash": int(inside.sum()),
                               "net_parking_return": by_entry.get(entry, {})})

    review_log = [{"signal_date": _d(r.signal_date), "execution_date": _d(r.execution_date),
                   "breadth": None if pd.isna(r.breadth) else float(r.breadth),
                   "candidates": [s for s in str(r.intersection or "").split("|") if s and s != "nan"],
                   "holdings": [s for s in str(r.target or "").split("|") if s and s != "nan"],
                   "state": "equity" if isinstance(r.target, str) and r.target else "cash"}
                  for r in sig.itertuples()]

    checks = protected_checks(results)
    return {
        "run_id": run_id, "kind": "bam backtest (ported engine)", "data_version": results.get("data_version", "v1"),
        "baseline_window": {"start": _d(net.date.iloc[0]), "end": _d(net.date.iloc[-1]),
                            "capital": metrics.INITIAL_CAPITAL, "fill": "open", "costs": "net of costs, pre-tax"},
        "summary": {
            "bam_cash_2022_2026": {**facts, "annual_returns": metrics.annual_returns(net.date, net.nav)},
            "bam_cash_ledgers": {suffix or "_2016": metrics.nav_summary(l[0]["net"].daily)
                                 for suffix, l in results["ledgers"].items()},
            "parking_2022_2026": parking_rows,
            "parking_2016_2020": early_rows,
        },
        "review_log": review_log,
        "cash_intervals_2022_2026": cash_intervals,
        "warnings": warnings_for(results),
        "baseline_check": {"passed": all(c["result"] == "PASS" for c in checks), "checks": checks},
        "definitions": {"cagr": "(final / 1e6) ** (1 / years) - 1, years = days / 365.25",
                        "max_drawdown": "min(nav / running high - 1), daily closes, running high starts at 1e6",
                        "annual_returns": "year-end NAV over previous year-end (first year over 1e6); last year YTD"},
        "disclaimer": DISCLAIMER,
    }


def build_report(result: dict, manifest: dict) -> str:
    s = result["summary"]["bam_cash_2022_2026"]
    w = result["baseline_window"]
    lines = [f"# BAM run `{result['run_id']}`", "",
             f"Git `{manifest['git']['commit'][:7]}`{' (dirty)' if manifest['git']['dirty_files'] else ''}; "
             f"Python {manifest['python']}, pandas {manifest['packages']['pandas']}, numpy {manifest['packages']['numpy']}. "
             f"{len(manifest['inputs'])} inputs, all SHA-256 matched docs/DATA_MANIFEST.md.", "",
             f"Window {w['start']} to {w['end']}, Rs 10 lakh start, {w['costs']}, {w['fill']} fills.", "",
             "## Parking choices (2022-26)", "", "| Choice | Net CAGR | Max drawdown | Ending value |", "|---|---:|---:|---:|"]
    for r in result["summary"]["parking_2022_2026"]:
        lines.append(f"| {r['choice']} | {r['cagr'] * 100:.2f}% | {-r['max_drawdown'] * 100:.2f}% | {r['final_wealth']:,.2f} |")
    lines += ["", f"BAM + cash: {s['review_decisions']} reviews, {s['cash_review_decisions']} cash reviews, "
              f"{s['cash_intervals']} cash intervals, {s['cash_sessions']} of {s['total_sessions']} daily closes in cash; "
              f"gross CAGR {s['gross_cagr'] * 100:.2f}%.", "",
              "Annual net: " + ", ".join(f"{y} {r * 100:.2f}%" for y, r in s["annual_returns"].items()) + ".", ""]
    b = result["baseline_check"]
    n_pass = sum(c["result"] == "PASS" for c in b["checks"])
    lines += [f"Data version {result.get('data_version', 'v1')} (v2 = legacy inputs + A9c entitlement corrections).",
              ""]
    lines += [f"## Baseline check (docs/STRATEGY_RULES.md section 3): {'PASS' if b['passed'] else 'FAIL'} "
              f"({n_pass}/{len(b['checks'])})", ""]
    lines += [f"- FAIL {c['check']}: {c['regenerated']} vs protected {c['protected']}" for c in b["checks"]
              if c["result"] != "PASS"]
    kinds = {}
    for x in result["warnings"]:
        kinds[x["kind"]] = kinds.get(x["kind"], 0) + 1
    lines += ["", "## Warnings", ""] + [f"- {k}: {n}" for k, n in kinds.items()] + ["", "Details in result.json.", "",
              DISCLAIMER, ""]
    return "\n".join(lines)


# --- writing ------------------------------------------------------------------------------------------

def _json_default(o):
    if isinstance(o, (pd.Timestamp, datetime)):
        return o.isoformat()
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return str(o)


def write_outputs(run: Path, results: dict) -> None:
    from bam.analytics.parking_studies import write_study

    (run / "signals").mkdir()
    results["signals"].signals.to_csv(run / "signals" / "draft_bam_signals.csv", index=False)
    results["signals"].rankings.to_csv(run / "signals" / "draft_signal_inputs.csv", index=False)
    (run / "ledgers").mkdir()
    for suffix, (led, summary) in results["ledgers"].items():
        for label, r in led.items():
            for kind, frame in (("nav", r.daily), ("trades", r.trades), ("dividends", r.dividends)):
                frame.to_csv(run / "ledgers" / f"draft_{kind}_{label}{suffix}.csv", index=False)
        (run / "ledgers" / f"draft_ledger_audit{suffix}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    for folder, (frames, validation) in results["parking"].items():
        write_study(run / "parking" / folder, frames, validation)


def run(run_id: str, root: Path = lr.ROOT, raw_dir: Path = lr.RAW, argv: list[str] | None = None,
        data_version: str = "v2") -> Path:
    started = datetime.now().isoformat(timespec="seconds")
    run_dir = new_run_dir(run_id, root / "runs")
    inputs = verify_inputs(input_paths(raw_dir), lr.manifest_hashes(), root)  # before any computation
    print(f"{len(inputs)} inputs match docs/DATA_MANIFEST.md; computing...", flush=True)
    results = compute(raw_dir, data_version)
    inputs_after = verify_inputs(input_paths(raw_dir), lr.manifest_hashes(), root)
    if inputs_after != inputs:
        raise InputHashError("inputs changed during the run; nothing written")
    run_dir.mkdir(parents=True, exist_ok=False)
    write_outputs(run_dir, results)
    result = build_result(run_id, results)
    (run_dir / "result.json").write_text(json.dumps(result, indent=2, default=_json_default), encoding="utf-8")
    outputs = [{"path": p.relative_to(run_dir).as_posix(), "sha256": lr.sha256(p)}
               for p in sorted(run_dir.rglob("*")) if p.is_file()]
    manifest = {
        "run_id": run_id, "command": "bam " + " ".join(argv or ["run", "--run-id", run_id]),
        "started": started, "finished": datetime.now().isoformat(timespec="seconds"),
        "git": lr.git_state(), "python": sys.version.split()[0], "platform": platform.platform(),
        "packages": {"pandas": pd.__version__, "numpy": np.__version__},
        "inputs": inputs, "inputs_checked_against": "docs/DATA_MANIFEST.md", "data_version": data_version,
        "corrections": ([{"path": store.ENTITLEMENT_CORRECTIONS.relative_to(root).as_posix(),
                          "sha256": lr.sha256(store.ENTITLEMENT_CORRECTIONS)}] if data_version == "v2" else []),
        "outputs": outputs,
        "baseline_check_passed": result["baseline_check"]["passed"], "disclaimer": DISCLAIMER,
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, default=_json_default), encoding="utf-8")
    (run_dir / "REPORT.md").write_text(build_report(result, manifest), encoding="utf-8")
    return run_dir


# --- snapshot -----------------------------------------------------------------------------------------

SNAPSHOT_INPUT_FILES = ["raw_nse_prices.pkl", "trading_days.txt", "parsed_entitlements.csv", "membership_draft.csv"]


def snapshot_input_paths(raw_dir: Path = lr.RAW) -> list[Path]:
    """The inputs ``bam snapshot`` reads (bam.analytics.lookahead.load_signal_inputs)."""
    return [raw_dir / f for f in SNAPSHOT_INPUT_FILES] + sorted(raw_dir.glob(INDEX_GLOB))


def load_snapshot_inputs(raw_dir: Path, data_version: str):
    from bam.analytics.lookahead import load_signal_inputs
    return load_signal_inputs(raw_dir, data_version)


def build_snapshot_report(snap: dict, manifest: dict) -> str:
    b, u = snap["breadth"], snap["universe"]
    pct = lambda x: "n/a" if x is None else f"{x * 100:.2f}%"  # noqa: E731
    lr_ = snap["last_review"]
    lines = [f"# BAM snapshot at the close of {snap['as_of']}", "",
             f"Run `{manifest['run_id']}`; git `{(snap['git_commit'] or '')[:7]}`"
             f"{' (dirty)' if manifest['git']['dirty_files'] else ''}; data version {snap['data_version']}; "
             f"{len(manifest['inputs'])} inputs, all SHA-256 matched docs/DATA_MANIFEST.md.", "",
             f"- Members {u['members']}, breadth-eligible {u['breadth_eligible']}",
             f"- Breadth {pct(b['value'])} (gate {pct(b['gate'])}; distance "
             f"{'n/a' if b['distance_to_gate_pp'] is None else format(b['distance_to_gate_pp'], '+.2f') + ' pp'})",
             f"- Candidates (momentum top 10 and alpha top 10): {', '.join(snap['candidates']) or 'none'}",
             f"- Gate if reviewed today: {snap['gate_if_reviewed_today']}"
             f"{'' if snap['is_review_date'] else ' (not a review date)' if snap['is_review_date'] is False else ' (review status unknown)'}",
             f"- Last review: " + (f"{lr_['signal_date']} -> {lr_['decision']}"
                                   f"{' (' + ', '.join(lr_['target']) + ')' if lr_['target'] else ''}" if lr_ else "none"),
             f"- BAM state: {snap['bam_state']['state'] or 'n/a'}; next review: {snap['next_review_date'] or 'unknown'}",
             "", "## Breadth components (share of eligible members passing)", "", "| Test | Share |", "|---|---:|"]
    lines += [f"| {k} | {pct(v)} |" for k, v in b["components"].items()]
    lines += ["", "## Momentum top 10", "", "| # | Symbol | Score |", "|---:|---|---:|"]
    lines += [f"| {r['rank']} | {r['symbol']} | {r['score']:.4f} |" for r in snap["momentum_top10"]]
    lines += ["", "## Alpha top 10 (daily OLS intercept)", "", "| # | Symbol | Alpha |", "|---:|---|---:|"]
    lines += [f"| {r['rank']} | {r['symbol']} | {r['score']:.6f} |" for r in snap["alpha_top10"]]
    lines += ["", "## Caveats", ""] + [f"- {c}" for c in snap["caveats"]] + ["", DISCLAIMER, ""]
    return "\n".join(lines)


def snapshot(run_id: str, as_of: str, root: Path = lr.ROOT, raw_dir: Path = lr.RAW, data_version: str = "v2",
             argv: list[str] | None = None) -> Path:
    """Write runs/<run_id>/{snapshot.json, SNAPSHOT.md, manifest.json}; refuses before writing anything if the
    folder exists, an input hash differs from docs/DATA_MANIFEST.md, or the date cannot be snapshotted."""
    from bam.analytics.snapshot import SnapshotDateError, build_snapshot

    started = datetime.now().isoformat(timespec="seconds")
    run_dir = new_run_dir(run_id, root / "runs")
    inputs = verify_inputs(snapshot_input_paths(raw_dir), lr.manifest_hashes(), root)
    git = lr.git_state()
    try:
        snap = build_snapshot(load_snapshot_inputs(raw_dir, data_version), as_of, data_version, git["commit"])
    except SnapshotDateError as e:
        raise SystemExit(f"Refusing to snapshot: {e}")
    if verify_inputs(snapshot_input_paths(raw_dir), lr.manifest_hashes(), root) != inputs:
        raise InputHashError("inputs changed during the snapshot; nothing written")
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "snapshot.json").write_text(json.dumps(snap, indent=2, default=_json_default, allow_nan=False),
                                           encoding="utf-8")
    manifest = {
        "run_id": run_id, "command": "bam " + " ".join(argv or ["snapshot", "--as-of", str(as_of)]),
        "kind": "bam snapshot", "as_of": snap["as_of"], "started": started,
        "finished": datetime.now().isoformat(timespec="seconds"), "git": git, "python": sys.version.split()[0],
        "platform": platform.platform(), "packages": {"pandas": pd.__version__, "numpy": np.__version__},
        "inputs": inputs, "inputs_checked_against": "docs/DATA_MANIFEST.md", "data_version": data_version,
        "corrections": ([{"path": store.ENTITLEMENT_CORRECTIONS.relative_to(lr.ROOT).as_posix(),
                          "sha256": lr.sha256(store.ENTITLEMENT_CORRECTIONS)}] if data_version == "v2" else []),
    }
    (run_dir / "SNAPSHOT.md").write_text(build_snapshot_report(snap, manifest), encoding="utf-8")
    manifest["outputs"] = [{"path": p.name, "sha256": lr.sha256(p)} for p in sorted(run_dir.iterdir()) if p.is_file()]
    manifest["disclaimer"] = DISCLAIMER
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, default=_json_default), encoding="utf-8")
    return run_dir


def _date_arg(s: str) -> str:
    try:
        return datetime.strptime(s, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM-DD, got {s!r}")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(prog="bam", description="AlphaForge BAM research engine (research only).")
    sub = ap.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="run the ported backtest into a new runs/<run_id>/ folder")
    r.add_argument("--run-id", default=None, help="folder name under runs/ (default bam_run_<time>)")
    r.add_argument("--data-version", choices=store.DATA_VERSIONS, default=store.DATA_VERSION,
                   help="v2 (default): legacy inputs + A9c corrections; v1: legacy inputs, reproduces the legacy baseline")
    sn = sub.add_parser("snapshot", help="BAM state at the close of one date, into a new runs/<run_id>/ folder")
    sn.add_argument("--as-of", required=True, type=_date_arg, help="YYYY-MM-DD, a session with closes in the data")
    sn.add_argument("--data-version", choices=store.DATA_VERSIONS, default=store.DATA_VERSION,
                    help="v2 (default): legacy inputs + A9c corrections; v1: legacy inputs")
    sn.add_argument("--run-id", default=None, help="folder name under runs/ (default snapshot_<date>_<time>)")
    ag = sub.add_parser("agents", help="agent runs (research only, read-only)")
    ag_sub = ag.add_subparsers(dest="agents_command", required=True)
    ar = ag_sub.add_parser("run", help="daily agents run on one snapshot, into a new runs/agents_<as_of>_<time>/")
    ar.add_argument("--snapshot-run-id", required=True, help="a bam snapshot folder under runs/")
    ar.add_argument("--dry-run", action="store_true",
                    help="fixed brief built from the findings: no model call, no API credits")
    args = ap.parse_args(argv)
    if args.command == "agents":
        from bam.agents import orchestrator
        out = orchestrator.run_daily(args.snapshot_run_id, dry_run=args.dry_run)
        m = json.loads((out / orchestrator.MANIFEST_FILE).read_text(encoding="utf-8"))
        print(f"Wrote {out}")
        if m["status"] == "failed":
            print(f"Run failed: {m['failure_reason']}")
        else:
            b = m["brief"]
            print(f"Brief {b['status']} after {b['attempts']} attempt(s)"
                  + (f"; {len(b['problems'])} problem(s), see {orchestrator.BLOCKED_FILE}" if b["problems"] else ""))
        print(DISCLAIMER)
        return 0 if m["status"] == "completed" and m["brief"]["status"] == "passed" else 1
    if args.command == "snapshot":
        run_id = args.run_id or lr.default_run_id(f"snapshot_{args.as_of}")
        out = snapshot(run_id, args.as_of, data_version=args.data_version, argv=argv)
        snap = json.loads((out / "snapshot.json").read_text(encoding="utf-8"))
        print(f"Wrote {out}")
        print(f"{snap['as_of']}: breadth {snap['breadth']['value']}, gate if reviewed today "
              f"{snap['gate_if_reviewed_today']}, BAM state {snap['bam_state']['state']}, "
              f"next review {snap['next_review_date']}")
        print(DISCLAIMER)
        return 0
    if args.command == "run":
        run_id = args.run_id or lr.default_run_id("bam_run")
        out = run(run_id, argv=argv, data_version=args.data_version)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        b = result["baseline_check"]
        print(f"Wrote {out}")
        print(f"Baseline check: {'PASS' if b['passed'] else 'FAIL'} "
              f"({sum(c['result'] == 'PASS' for c in b['checks'])}/{len(b['checks'])})")
        print(DISCLAIMER)
        return 0 if b["passed"] else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
