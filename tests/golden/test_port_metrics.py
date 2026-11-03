"""A8d checks: every protected number of docs/STRATEGY_RULES.md section 3 is computed from the *ported*
results through bam.analytics.metrics (no legacy runner involved), and `bam run` writes a complete,
hash-checked run folder.

Needs data/raw/legacy (not in Git); skipped otherwise.
"""
import json

import pandas as pd
import pytest

import bam.legacy_repro as lr
from bam import cli
from bam.analytics import metrics


@pytest.fixture(scope="session")
def ported_results(ported_signals, ported_ledgers, ported_parking):
    """The same shape cli.compute() returns, built from the shared session fixtures."""
    return {"signals": ported_signals, "ledgers": ported_ledgers, "parking": ported_parking}


@pytest.fixture(scope="session")
def ported_checks(ported_results):
    return cli.protected_checks(ported_results)


@pytest.mark.golden
@pytest.mark.parametrize("group", list(lr.PROTECTED_GROUPS))
def test_protected_numbers_from_ported_metrics(ported_checks, group):
    rows = [r for r in ported_checks if r["group"] == group]
    assert len(rows) == lr.PROTECTED_GROUPS[group]
    bad = [f"{r['check']}: computed {r['regenerated']} vs protected {r['protected']}" for r in rows if r["result"] != "PASS"]
    assert not bad, "\n".join(bad)


@pytest.mark.golden
def test_all_31_protected_checks_present(ported_checks):
    assert len(ported_checks) == sum(lr.PROTECTED_GROUPS.values()) == 31


@pytest.mark.golden
def test_metrics_equal_study_comparison_exactly(ported_parking):
    """metrics.py on the daily NAV gives the very floats the parking studies report (same arithmetic)."""
    for folder, keys in [("bam_2022_2026_parking", ["cohort", "fill", "choice"]),
                         ("bam_2016_2020_parking", ["period", "fill", "choice"])]:
        frames, _ = ported_parking[folder]
        comp = frames["comparison.csv"]
        comp = comp[comp.etf_cost_per_side.eq(0.0005)]
        nav = frames["daily_NAV.csv"]
        assert len(comp) > 0
        for _, row in comp.iterrows():
            d = nav[(nav[keys] == row[keys]).all(axis=1)].reset_index(drop=True)
            s = metrics.nav_summary(d)
            assert s["cagr"] == row.cagr and s["max_drawdown"] == row.max_drawdown, tuple(row[keys])
            assert s["final_wealth"] == row.final_wealth


@pytest.mark.golden
def test_metrics_match_golden_step1_summary(ported_ledgers, ported_signals):
    """Ported 2022 ledgers through metrics.py vs tests/golden/bam_2022_2026_step1/BAM_summary.json."""
    led = ported_ledgers["_2022"][0]
    gold = json.loads((lr.GOLDEN / "bam_2022_2026_step1" / "BAM_summary.json").read_text(encoding="utf-8"))
    f = metrics.bam_cash_facts(led["net"].daily, led["gross"].daily, ported_signals.signals)
    for k in ["review_decisions", "cash_review_decisions", "cash_intervals", "cash_sessions", "total_sessions"]:
        assert f[k] == gold[k], k
    assert f["final_wealth"] == gold["final_net_wealth"]
    for k, g in [("net_cagr", "net_cagr"), ("gross_cagr", "gross_cagr"), ("max_drawdown", "max_drawdown")]:
        assert f[k] == pytest.approx(gold[g], rel=1e-12, abs=0), k


@pytest.mark.golden
def test_negative_control_catches_a_change(ported_results):
    """Shift one parking NAV path by 0.1% on the last day; exactly the dependent checks must fail."""
    frames, validation = ported_results["parking"]["bam_2022_2026_parking"]
    nav = frames["daily_NAV.csv"].copy()
    sel = nav.cohort.eq(cli.HEADLINE_COHORT) & nav["fill"].eq("open") & nav.choice.eq("GOLDBEES")
    last = nav[sel].index[-1]
    nav.loc[last, "nav"] *= 1.001
    bumped = dict(ported_results, parking=dict(ported_results["parking"],
                                               bam_2022_2026_parking=(dict(frames, **{"daily_NAV.csv": nav}), validation)))
    failed = sorted(r["check"] for r in cli.protected_checks(bumped) if r["result"] != "PASS")
    assert failed == ["GOLDBEES ending value", "GOLDBEES net CAGR %"]


# --- bam run, end to end --------------------------------------------------------------------------------

@pytest.fixture(scope="session")
def bam_run():
    from conftest import _need_data
    _need_data()
    run_id = lr.default_run_id("pytest_bam_run")
    assert cli.main(["run", "--run-id", run_id, "--data-version", "v1"]) == 0  # compared with legacy golden files
    return lr.ROOT / "runs" / run_id


@pytest.mark.golden
def test_bam_run_folder_contents(bam_run):
    for rel in ["signals/draft_bam_signals.csv", "signals/draft_signal_inputs.csv", "result.json", "manifest.json",
                "REPORT.md", "parking/bam_2022_2026_parking/comparison.csv", "parking/bam_2016_2020_parking/comparison.csv"]:
        assert (bam_run / rel).is_file(), rel
    navs = sorted(p.name for p in (bam_run / "ledgers").glob("draft_nav_*.csv"))
    assert len(navs) == 12  # six ledgers x gross/net
    assert (bam_run / "REPORT.md").read_text(encoding="utf-8").rstrip().endswith(cli.DISCLAIMER)


@pytest.mark.golden
def test_bam_run_result_json(bam_run):
    r = json.loads((bam_run / "result.json").read_text(encoding="utf-8"))
    assert r["baseline_check"]["passed"] and len(r["baseline_check"]["checks"]) == 31
    assert len(r["cash_intervals_2022_2026"]) == 13
    assert [(c["entry"], c["re_entry"]) for c in r["cash_intervals_2022_2026"]] == lr.PROTECTED_INTERVALS
    assert sum(c["sessions_in_cash"] for c in r["cash_intervals_2022_2026"]) == 446
    assert len(r["review_log"]) == 259
    assert not [w for w in r["warnings"] if w["kind"] in ("ledger_issue", "ledger_incomplete")]
    assert r["disclaimer"] == cli.DISCLAIMER


@pytest.mark.golden
def test_bam_run_outputs_match_golden(bam_run):
    assert lr.sha256(bam_run / "signals/draft_bam_signals.csv") == lr.sha256(lr.RAW / "draft_bam_signals.csv")
    ok, why = lr.compare_frames(pd.read_csv(bam_run / "ledgers/draft_nav_net_2022.csv"),
                                pd.read_csv(lr.GOLDEN / "bam_2022_2026_step1/BAM_daily_NAV.csv"))
    assert ok, why
    for folder in ["bam_2022_2026_parking", "bam_2016_2020_parking"]:
        for gold in (lr.GOLDEN / folder).glob("*.csv"):
            new = bam_run / "parking" / folder / gold.name
            if new.exists():
                ok, why = lr.compare_frames(pd.read_csv(new, low_memory=False), pd.read_csv(gold, low_memory=False))
                assert ok, f"{folder}/{gold.name}: {why}"


@pytest.mark.golden
def test_bam_run_manifest(bam_run):
    m = json.loads((bam_run / "manifest.json").read_text(encoding="utf-8"))
    known = lr.manifest_hashes()
    assert m["inputs"] and all(i["matches_manifest"] and known[i["path"]] == i["sha256"] for i in m["inputs"])
    assert {i["path"] for i in m["inputs"]} >= {f"data/raw/legacy/{f}" for f in cli.INPUT_FILES}
    assert m["git"]["commit"] and isinstance(m["git"]["dirty_files"], list)
    assert m["packages"] == {"pandas": pd.__version__, "numpy": __import__("numpy").__version__}
    outs = {o["path"]: o["sha256"] for o in m["outputs"]}
    assert outs["result.json"] == lr.sha256(bam_run / "result.json")


@pytest.mark.golden
def test_bam_run_refuses_existing_folder(bam_run):
    with pytest.raises(SystemExit, match="never overwritten"):
        cli.main(["run", "--run-id", bam_run.name])
