"""A6: one-command reproduction of the legacy BAM baseline.

Runs the unchanged scripts in ``legacy_ref/`` against AlphaForge's copies of the
legacy data, then compares the results with ``tests/golden/`` and the protected
numbers in ``docs/STRATEGY_RULES.md`` section 3.

The legacy scripts resolve every path from their own folder (``R = Path(__file__).parent``)
and write results to ``R.parent / 'outputs'``. So each run stages the scripts and a
*copy* of their inputs into ``runs/<run_id>/work/``; nothing in ``legacy_ref/``,
``data/raw/`` or ``tests/golden/`` is written.

Usage:  .venv/Scripts/python src/bam/legacy_repro.py [--run-id NAME]
Exit code 0 only if every comparison passes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
LEGACY_REF = ROOT / "legacy_ref"
RAW = ROOT / "data" / "raw" / "legacy"
GOLDEN = ROOT / "tests" / "golden"
MANIFEST_MD = ROOT / "docs" / "DATA_MANIFEST.md"

SCRIPTS = ["build_bam_signals.py", "run_bam_ledger.py", "bam_parking_2022.py", "parking_early_period.py"]
INPUT_FILES = ["raw_nse_prices.pkl", "trading_days.txt", "parsed_entitlements.csv", "membership_draft.csv",
               "reconciled_etf_prices.csv", "etf_nse_observations.csv"]
INPUT_DIRS = ["prices"]

# Order matters: signals -> ledgers (open and close fills, three start dates) -> parking.
STEPS = [
    ("signals", "build_bam_signals.py", []),
    ("ledger_2016_open", "run_bam_ledger.py", []),
    ("ledger_2016_close", "run_bam_ledger.py", ["--close"]),
    ("ledger_2017_open", "run_bam_ledger.py", ["--start", "2017-01-01"]),
    ("ledger_2017_close", "run_bam_ledger.py", ["--start", "2017-01-01", "--close"]),
    ("ledger_2022_open", "run_bam_ledger.py", ["--start", "2022-01-01"]),
    ("ledger_2022_close", "run_bam_ledger.py", ["--start", "2022-01-01", "--close"]),
    ("parking_2022_2026", "bam_parking_2022.py", []),
    ("parking_2016_2020", "parking_early_period.py", []),
]

# (golden file, regenerated file relative to the run folder)
GOLDEN_PAIRS = [
    ("data/raw/legacy/draft_bam_signals.csv", "work/draft_bam_signals.csv"),
    ("tests/golden/bam_2022_2026_step1/BAM_daily_NAV.csv", "work/draft_nav_net_2022.csv"),
] + [(f"tests/golden/bam_2022_2026_parking/{f}", f"outputs/bam_2022_2026_parking/{f}") for f in [
    "comparison.csv", "daily_NAV.csv", "cash_interval_returns.csv", "parking_trades_and_liquidity.csv",
    "prelisting_cash_fallbacks.csv", "validation.json"]
] + [(f"tests/golden/bam_2016_2020_parking/{f}", f"outputs/bam_2016_2020_parking/{f}") for f in [
    "comparison.csv", "daily_NAV.csv", "cash_intervals.csv", "parking_trades.csv", "gold_buy_and_hold.csv",
    "period_returns.csv", "validation.json"]
]
# Golden files made by legacy scripts that were never copied (report/summary generators).
NOT_REPRODUCED = {
    "bam_2022_2026_step1": "summarize_bam_2022.py (not copied); daily NAV and summary are checked from the ledger instead",
    "bam_2022_2026_parking": "report_parking_2022.py (not copied) makes the .md, .zip and monthly/quarterly/annual returns",
    "bam_2016_2020_parking": "report_early_period.py (not copied) makes the .md and .zip",
}

# docs/STRATEGY_RULES.md section 3, as published (percent to 2 dp, rupees as shown).
PROTECTED_PARKING = [  # choice, net CAGR %, max drawdown %, ending value (rupees, rounding unit)
    ("CASH_0", 28.82, 22.75, 3390302.50, 0.01),
    ("GOLDBEES", 42.17, 24.44, 54.54e5, 1e3),
    ("SILVERBEES", 38.74, 45.01, 48.49e5, 1e3),
    ("GOLDBEES+SILVERBEES", 40.88, 35.10, 52.19e5, 1e3),
    ("GOLDBEES+LIQUIDCASE", 35.27, 17.26, 42.92e5, 1e3),  # was 35.28 (double rounding), corrected 3 Nov 2026
]
PROTECTED_EARLY = [("2016-2020", "CASH_0", 18.02), ("2016-2020", "GOLDBEES", 24.91),
                   ("2017-2020", "CASH_0", 16.77), ("2017-2020", "GOLDBEES", 25.42)]
PROTECTED_CASH_FACTS = {"review_decisions": 116, "cash_review_decisions": 44, "cash_intervals": 13,
                        "cash_sessions": 446, "total_sessions": 1197, "gross_cagr_pct": 31.63}
PROTECTED_ANNUAL = {2022: 29.74, 2023: 70.01, 2024: 26.89, 2025: 9.72, 2026: 10.41}
PROTECTED_INTERVALS = [
    ("2022-02-01", "2022-04-01"), ("2022-05-02", "2022-07-18"), ("2022-10-03", "2022-11-01"),
    ("2023-01-02", "2023-04-17"), ("2023-11-01", "2023-11-16"), ("2024-03-18", "2024-04-01"),
    ("2024-10-16", "2024-12-16"), ("2025-01-01", "2025-04-01"), ("2025-08-01", "2025-09-16"),
    ("2025-10-01", "2025-10-16"), ("2025-12-16", "2026-01-01"), ("2026-01-16", "2026-04-16"),
    ("2026-09-16", None),  # still open on 2026-10-30
]
RTOL = 1e-9  # numeric fallback when files are not byte-identical


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest_hashes() -> dict[str, str]:
    rows = re.findall(r"^\| `([^`]+)` \|(?: `[^`]+` \|)? [\d,]+ \| `([0-9a-f]{64})` \|", MANIFEST_MD.read_text(encoding="utf-8"), re.M)
    return dict(rows)


def git_state() -> dict:
    def git(*a):
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    return {"commit": git("rev-parse", "HEAD"), "dirty_files": git("status", "--porcelain").splitlines()}


def stage(run: Path, known: dict[str, str]) -> list[dict]:
    """Copy scripts and inputs into run/work, checking each source against DATA_MANIFEST.md first."""
    work = run / "work"
    work.mkdir(parents=True)
    staged = []
    sources = [LEGACY_REF / s for s in SCRIPTS] + [RAW / f for f in INPUT_FILES]
    for d in INPUT_DIRS:
        sources += sorted(p for p in (RAW / d).rglob("*") if p.is_file())
    for src in sources:
        rel = src.relative_to(ROOT).as_posix()
        h = sha256(src)
        if known.get(rel) != h:
            raise SystemExit(f"{rel}: hash does not match docs/DATA_MANIFEST.md; refusing to run")
        dst = work / src.relative_to(LEGACY_REF if src.parent == LEGACY_REF else RAW)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        staged.append({"source": rel, "sha256": h})
    return staged


def run_steps(run: Path) -> list[dict]:
    logs = run / "logs"
    logs.mkdir()
    done = []
    for name, script, args in STEPS:
        t0 = time.time()
        p = subprocess.run([sys.executable, "-I", script, *args], cwd=run / "work", capture_output=True, text=True)
        (logs / f"{name}.log").write_text(f"$ python {script} {' '.join(args)}\n--- stdout\n{p.stdout}\n--- stderr\n{p.stderr}", encoding="utf-8")
        done.append({"step": name, "script": script, "args": args, "returncode": p.returncode, "seconds": round(time.time() - t0, 1)})
        print(f"  {name:<20} rc={p.returncode} {done[-1]['seconds']}s", flush=True)
        if p.returncode:
            raise RuntimeError(f"step {name} failed; see {logs / (name + '.log')}")
    return done


def compare_frames(a: pd.DataFrame, b: pd.DataFrame) -> tuple[bool, str]:
    if list(a.columns) != list(b.columns) or len(a) != len(b):
        return False, f"shape/columns differ: {a.shape} {list(a.columns)[:5]} vs {b.shape} {list(b.columns)[:5]}"
    worst = 0.0
    for c in a.columns:
        x, y = a[c], b[c]
        if pd.api.types.is_numeric_dtype(x) and pd.api.types.is_numeric_dtype(y):
            xv, yv = x.to_numpy(float), y.to_numpy(float)
            if not np.array_equal(np.isnan(xv), np.isnan(yv)):
                return False, f"{c}: missing values differ"
            m = ~np.isnan(xv)
            if not np.allclose(xv[m], yv[m], rtol=RTOL, atol=1e-9):
                i = int(np.argmax(np.abs(xv - yv) * m))
                return False, f"{c}: row {i} {xv[i]!r} vs {yv[i]!r}"
            with np.errstate(divide="ignore", invalid="ignore"):
                rel = np.abs(xv[m] - yv[m]) / np.maximum(np.abs(yv[m]), 1e-300)
            worst = max(worst, float(rel.max()) if rel.size else 0.0)
        elif not x.fillna("<NA>").astype(str).equals(y.fillna("<NA>").astype(str)):
            i = int((x.fillna("<NA>").astype(str) != y.fillna("<NA>").astype(str)).to_numpy().argmax())
            return False, f"{c}: row {i} {x.iloc[i]!r} vs {y.iloc[i]!r}"
    return True, f"numerically equal (max relative difference {worst:.1e})"


def compare_json(a, b, path="") -> tuple[bool, str]:
    if isinstance(a, dict) and isinstance(b, dict):
        if a.keys() != b.keys():
            return False, f"{path}: keys differ"
        for k in a:
            ok, why = compare_json(a[k], b[k], f"{path}.{k}")
            if not ok:
                return ok, why
        return True, "values equal"
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return False, f"{path}: length {len(a)} vs {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            ok, why = compare_json(x, y, f"{path}[{i}]")
            if not ok:
                return ok, why
        return True, "values equal"
    if isinstance(a, float) or isinstance(b, float):
        return (bool(np.isclose(a, b, rtol=RTOL, atol=1e-9)), f"{path}: {a!r} vs {b!r}")
    return (a == b, f"{path}: {a!r} vs {b!r}")


def compare_golden(run: Path) -> list[dict]:
    out = []
    for gold_rel, new_rel in GOLDEN_PAIRS:
        gold, new = ROOT / gold_rel, run / new_rel
        row = {"golden": gold_rel, "regenerated": new_rel}
        if not new.exists():
            row.update(result="FAIL", detail="not produced")
        elif sha256(gold) == sha256(new):
            row.update(result="PASS", detail="byte-identical")
        elif gold.suffix == ".json":
            ok, why = compare_json(json.loads(new.read_text()), json.loads(gold.read_text()))
            row.update(result="PASS" if ok else "FAIL", detail=why if not ok else "not byte-identical; " + why)
        else:
            ok, why = compare_frames(pd.read_csv(new, low_memory=False), pd.read_csv(gold, low_memory=False))
            row.update(result="PASS" if ok else "FAIL", detail=("not byte-identical; " if ok else "") + why)
        out.append(row)
    return out


# Protected-check groups, one pytest case each in tests/golden/test_golden.py
PROTECTED_GROUPS = {"parking_2022_2026": 15, "early_period": 4, "bam_cash_facts": 6, "cash_intervals": 1,
                    "annual_returns": 5}  # group -> expected number of checks


def check(group: str, name: str, got, want, ok: bool) -> dict:
    return {"group": group, "check": name, "regenerated": got, "protected": want, "result": "PASS" if ok else "FAIL"}


def check_protected(run: Path) -> list[dict]:
    """Recompute the published baseline numbers from regenerated files and compare at published precision."""
    res = []
    m = pd.read_csv(run / "outputs/bam_2022_2026_parking/comparison.csv")
    m = m[m.cohort.eq("2022_full_with_disclosed_fallback") & m["fill"].eq("open") & m.etf_cost_per_side.eq(0.0005)]
    for choice, cagr, dd, end, unit in PROTECTED_PARKING:
        r = m[m.choice.eq(choice)].iloc[0]
        g = "parking_2022_2026"
        res.append(check(g, f"{choice} net CAGR %", round(r.cagr * 100, 2), cagr, round(r.cagr * 100, 2) == cagr))
        res.append(check(g, f"{choice} max drawdown %", round(-r.max_drawdown * 100, 2), dd, round(-r.max_drawdown * 100, 2) == dd))
        got = round(r.final_wealth / unit) * unit
        res.append(check(g, f"{choice} ending value", round(got, 2), end, abs(got - end) < unit / 2))

    e = pd.read_csv(run / "outputs/bam_2016_2020_parking/comparison.csv")
    e = e[e["fill"].eq("open") & e.etf_cost_per_side.eq(0.0005)]
    for period, choice, cagr in PROTECTED_EARLY:
        got = round(e[e.period.eq(period) & e.choice.eq(choice)].cagr.iloc[0] * 100, 2)
        res.append(check("early_period", f"{period} {choice} CAGR %", got, cagr, got == cagr))

    net = pd.read_csv(run / "work/draft_nav_net_2022.csv", parse_dates=["date"])
    gross = pd.read_csv(run / "work/draft_nav_gross_2022.csv", parse_dates=["date"])
    sig = pd.read_csv(run / "work/draft_bam_signals.csv", parse_dates=["execution_date"]).fillna({"target": ""})
    sig = sig[sig.execution_date.between(net.date.iloc[0], net.date.iloc[-1])]
    years = (net.date.iloc[-1] - net.date.iloc[0]).days / 365.25
    cash = net.regime.eq("cash")
    starts = net.date[cash & ~cash.shift(fill_value=False)].dt.strftime("%Y-%m-%d").tolist()
    ends = net.date[~cash & cash.shift(fill_value=False)].dt.strftime("%Y-%m-%d").tolist()
    facts = {"review_decisions": len(sig), "cash_review_decisions": int(sig.target.eq("").sum()),
             "cash_intervals": len(starts), "cash_sessions": int(cash.sum()), "total_sessions": len(net),
             "gross_cagr_pct": round(((gross.nav.iloc[-1] / 1e6) ** (1 / years) - 1) * 100, 2)}
    for k, want in PROTECTED_CASH_FACTS.items():
        res.append(check("bam_cash_facts", k, facts[k], want, facts[k] == want))
    got_iv = list(zip(starts, ends + [None] * (len(starts) - len(ends))))
    res.append(check("cash_intervals", "cash intervals (entry -> re-entry)", got_iv, PROTECTED_INTERVALS, got_iv == PROTECTED_INTERVALS))
    s = net.set_index("date").nav
    yearly = s.groupby(s.index.year).last()
    yr = yearly.pct_change()
    yr.iloc[0] = yearly.iloc[0] / 1e6 - 1
    for y, want in PROTECTED_ANNUAL.items():
        got = round(yr.loc[y] * 100, 2)
        res.append(check("annual_returns", f"annual net {y} %", got, want, got == want))
    return res


def default_run_id(prefix: str = "legacy_repro") -> str:
    return f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"


def reproduce(run_id: str) -> dict:
    """Stage, run and compare into runs/<run_id>; write manifest.json and REPORT.md; return the manifest."""
    run = ROOT / "runs" / run_id
    if run.exists():
        raise SystemExit(f"{run} exists; runs are never overwritten")
    started = datetime.now().isoformat(timespec="seconds")
    print(f"Run folder: {run}")
    known = manifest_hashes()
    staged = stage(run, known)
    print(f"Staged {len(staged)} files (all hashes match docs/DATA_MANIFEST.md)")
    steps = run_steps(run)
    golden = compare_golden(run)
    protected = check_protected(run)
    passed = all(r["result"] == "PASS" for r in golden + protected)
    manifest = {
        "run_id": run.name, "started": started, "finished": datetime.now().isoformat(timespec="seconds"),
        "task": "A6 legacy baseline reproduction", "git": git_state(),
        "python": sys.version.split()[0], "platform": platform.platform(),
        "packages": {"pandas": pd.__version__, "numpy": np.__version__},
        "staged_inputs": staged, "steps": steps,
        "golden_comparison": golden, "not_reproduced": NOT_REPRODUCED, "protected_checks": protected,
        "rtol_numeric_fallback": RTOL, "passed": passed,
    }
    (run / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")

    lines = [f"# Legacy reproduction run `{run.name}`", "",
             f"Git `{manifest['git']['commit'][:7]}`{' (dirty)' if manifest['git']['dirty_files'] else ''}; "
             f"Python {manifest['python']}, pandas {pd.__version__}, numpy {np.__version__}.", "",
             f"**Overall: {'PASS' if passed else 'FAIL'}**", "", "## Golden files", "",
             "| Golden | Result | Detail |", "|---|---|---|"]
    lines += [f"| `{r['golden']}` | {r['result']} | {r['detail']} |" for r in golden]
    lines += ["", "Not reproducible with copied scripts:", ""] + [f"- `{k}/`: {v}" for k, v in NOT_REPRODUCED.items()]
    lines += ["", "## Protected numbers (docs/STRATEGY_RULES.md section 3)", "",
              "| Check | Regenerated | Protected | Result |", "|---|---|---|---|"]
    lines += [f"| {r['check']} | {r['regenerated'] if 'intervals' not in r['check'] else 'see manifest'} | "
              f"{r['protected'] if 'intervals' not in r['check'] else '13 intervals'} | {r['result']} |" for r in protected]
    lines += ["", "Research only, not investment advice. Past results don't predict future returns.", ""]
    (run / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-id", default=default_run_id())
    manifest = reproduce(ap.parse_args().run_id)
    run, golden, protected, passed = (ROOT / "runs" / manifest["run_id"], manifest["golden_comparison"],
                                      manifest["protected_checks"], manifest["passed"])
    fails = [r for r in golden + protected if r["result"] != "PASS"]
    print(f"Golden files: {sum(r['result'] == 'PASS' for r in golden)}/{len(golden)} pass; "
          f"protected checks: {sum(r['result'] == 'PASS' for r in protected)}/{len(protected)} pass")
    for r in fails:
        print("  FAIL", r.get("golden") or r["check"], r.get("detail", ""), r.get("regenerated", ""), r.get("protected", ""))
    print(f"{'PASS' if passed else 'FAIL'} - report: {run / 'REPORT.md'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
