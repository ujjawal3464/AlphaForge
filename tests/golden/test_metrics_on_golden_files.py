"""Fast A8d checks on the golden files that *are* in Git (no data/raw/legacy needed).

metrics.py, applied to the golden daily NAV paths and review log, must give the protected numbers of
docs/STRATEGY_RULES.md section 3 and the values in the legacy step-1 summary. This tests the metric
formulas on real results; tests/golden/test_port_metrics.py repeats it on the ported results.
Gross CAGR is the one protected number not checkable here: no gross NAV file is in tests/golden.
"""
import json

import pandas as pd
import pytest

import bam.legacy_repro as lr
from bam import cli
from bam.analytics import metrics

STEP1 = lr.GOLDEN / "bam_2022_2026_step1"


@pytest.fixture(scope="module")
def golden():
    return {
        "net": pd.read_csv(STEP1 / "BAM_daily_NAV.csv"),
        "reviews": pd.read_csv(STEP1 / "BAM_review_decisions.csv"),
        "summary": json.loads((STEP1 / "BAM_summary.json").read_text(encoding="utf-8")),
        "p22": pd.read_csv(lr.GOLDEN / "bam_2022_2026_parking" / "daily_NAV.csv"),
        "p22_comparison": pd.read_csv(lr.GOLDEN / "bam_2022_2026_parking" / "comparison.csv"),
        "early": pd.read_csv(lr.GOLDEN / "bam_2016_2020_parking" / "daily_NAV.csv"),
        "early_comparison": pd.read_csv(lr.GOLDEN / "bam_2016_2020_parking" / "comparison.csv"),
    }


def test_protected_numbers_from_golden_files(golden):
    g = golden
    checks = cli.protected_checks_from(g["p22"], g["early"], g["net"], None, g["reviews"])
    assert len(checks) == 30  # all 31 but gross CAGR
    assert {c["group"] for c in checks} == set(lr.PROTECTED_GROUPS)
    bad = [f"{c['check']}: {c['regenerated']} vs {c['protected']}" for c in checks if c["result"] != "PASS"]
    assert not bad, "\n".join(bad)


def test_metrics_reproduce_step1_summary(golden):
    net, s = golden["net"], golden["summary"]
    got = metrics.nav_summary(net)
    assert (got["start"], got["end"]) == (s["start"], s["end"])
    assert got["final_wealth"] == s["final_net_wealth"]
    assert got["cagr"] == pytest.approx(s["net_cagr"], rel=1e-12, abs=0)
    assert got["max_drawdown"] == pytest.approx(s["max_drawdown"], rel=1e-12, abs=0)
    counts = metrics.review_counts(golden["reviews"], s["start"], s["end"])
    assert counts == {"review_decisions": s["review_decisions"], "cash_review_decisions": s["cash_review_decisions"]}
    assert len(metrics.cash_intervals(net.date, net.regime)) == s["cash_intervals"]
    assert metrics.sessions_in_cash(net.regime) == s["cash_sessions"]
    assert len(net) == s["total_sessions"]


def test_annual_returns_match_step1_yearly_file(golden):
    yearly = pd.read_csv(STEP1 / "BAM_yearly_returns.csv")
    got = metrics.annual_returns(golden["net"].date, golden["net"].nav)
    assert list(got) == yearly.period.tolist()
    for y, r in zip(yearly.period, yearly.net_return):
        assert got[y] == pytest.approx(r, rel=1e-12, abs=1e-15), y


def test_cash_intervals_match_step1_cash_periods(golden):
    periods = pd.read_csv(STEP1 / "BAM_cash_periods.csv")
    got = metrics.cash_intervals(golden["net"].date, golden["net"].regime)
    want = [(a, None if pd.isna(b) else b) for a, b in zip(periods.cash_entry_open, periods.equity_reentry_open)]
    assert got == want
    assert periods.cash_sessions.sum() == metrics.sessions_in_cash(golden["net"].regime)


@pytest.mark.parametrize("study,keys", [("p22", ["cohort", "fill", "choice"]), ("early", ["period", "fill", "choice"])])
def test_metrics_equal_golden_comparison_tables(golden, study, keys):
    """CAGR, max drawdown and final wealth from metrics.py equal the golden comparison.csv for every
    configuration whose daily NAV is saved (ETF cost 0.05% per side)."""
    nav, comp = golden[study], golden[f"{study}_comparison"]
    comp = comp[comp.etf_cost_per_side.eq(0.0005)]
    groups = {k: g.reset_index(drop=True) for k, g in nav.groupby(keys, sort=False)}
    assert len(comp) == len(groups) > 0
    for _, row in comp.iterrows():
        s = metrics.nav_summary(groups[tuple(row[keys])])
        assert s["final_wealth"] == row.final_wealth
        assert s["cagr"] == pytest.approx(row.cagr, rel=1e-12, abs=1e-15), tuple(row[keys])
        assert s["max_drawdown"] == pytest.approx(row.max_drawdown, rel=1e-12, abs=1e-15), tuple(row[keys])


def test_check_catches_a_change(golden):
    """Negative control: raise Gold's final 2022-26 NAV by 0.1%; exactly its CAGR and ending value fail."""
    p22 = golden["p22"].copy()
    sel = p22.cohort.eq(cli.HEADLINE_COHORT) & p22["fill"].eq("open") & p22.choice.eq("GOLDBEES")
    p22.loc[p22[sel].index[-1], "nav"] *= 1.001
    checks = cli.protected_checks_from(p22, golden["early"], golden["net"], None, golden["reviews"])
    assert sorted(c["check"] for c in checks if c["result"] != "PASS") == ["GOLDBEES ending value", "GOLDBEES net CAGR %"]
