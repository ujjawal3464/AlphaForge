"""Synthetic unit tests for bam.analytics.metrics (no data needed). Expected values are worked by hand."""
import math

import numpy as np
import pandas as pd
import pytest

from bam.analytics import metrics as m


def _daily(dates, nav, regime=None):
    d = pd.DataFrame({"date": pd.to_datetime(dates), "nav": nav})
    if regime is not None:
        d["regime"] = regime
    return d


def test_years_and_cagr_use_365_25_day_years():
    assert m.years_between("2020-01-01", "2021-01-01") == 366 / 365.25
    # Doubling over 1461 days (exactly 4 years of 365.25 days) is 2 ** (1/4) - 1 a year.
    assert m.cagr(2e6, "2020-01-01", "2024-01-01") == 2 ** (1 / 4) - 1
    assert m.cagr(1e6, "2020-01-01", "2023-06-30") == 0.0
    assert m.cagr(2e6, "2020-01-01", "2020-12-31", capital=2e6) == 0.0


def test_cagr_matches_legacy_arithmetic_order_exactly():
    final, days = 3390302.5, 1761
    legacy = (final / 1e6) ** (1 / (days / 365.25)) - 1
    assert m.cagr(final, "2022-01-03", pd.Timestamp("2022-01-03") + pd.Timedelta(days=days)) == legacy


def test_nav_cagr_uses_first_and_last_date():
    d = _daily(["2021-01-01", "2021-07-01", "2022-01-01"], [1.1e6, 0.9e6, 1.21e6])
    assert m.nav_cagr(d.date, d.nav) == pytest.approx(1.21 ** (365.25 / 365) - 1, rel=1e-15)


def test_max_drawdown_from_running_high_including_capital():
    nav = pd.Series([1.10e6, 0.99e6, 1.20e6, 0.90e6, 1.30e6])
    assert m.max_drawdown(nav) == pytest.approx(0.90 / 1.20 - 1)
    # A loss on day one counts: the running high starts at the initial capital.
    assert m.max_drawdown(pd.Series([0.95e6, 0.97e6])) == pytest.approx(-0.05)
    # Rising path: no drawdown.
    assert m.max_drawdown(pd.Series([1.01e6, 1.02e6, 1.03e6])) == 0.0
    assert isinstance(m.max_drawdown(nav), float)


def test_max_drawdown_matches_legacy_expression():
    rng = np.random.default_rng(7)
    nav = pd.Series(1e6 * np.cumprod(1 + rng.normal(0.0005, 0.01, 500)))
    high = np.maximum.accumulate(np.r_[1e6, nav])[1:]
    assert m.max_drawdown(nav) == float((nav / high - 1).min())


REGIME = ["equity", "cash", "cash", "equity", "equity", "cash", "equity", "cash", "cash"]
DATES = pd.bdate_range("2024-01-01", periods=len(REGIME))


def test_cash_intervals_entry_reentry_and_open_interval():
    got = m.cash_intervals(pd.Series(DATES), pd.Series(REGIME))
    assert got == [("2024-01-02", "2024-01-04"), ("2024-01-08", "2024-01-09"), ("2024-01-10", None)]


def test_cash_intervals_starting_in_cash_and_none():
    assert m.cash_intervals(pd.Series(DATES[:3]), pd.Series(["cash", "equity", "equity"])) == [("2024-01-01", "2024-01-02")]
    assert m.cash_intervals(pd.Series(DATES[:2]), pd.Series(["equity", "equity"])) == []
    # Works on a frame column with a non-default index, as a filtered ledger frame would have.
    d = pd.DataFrame({"date": DATES, "regime": REGIME}).iloc[1:]
    assert m.cash_intervals(d.date, d.regime)[0] == ("2024-01-02", "2024-01-04")


def test_sessions_in_cash():
    assert m.sessions_in_cash(pd.Series(REGIME)) == 5
    assert m.sessions_in_cash(pd.Series(["equity"])) == 0


def test_review_counts_window_inclusive_and_empty_target_is_cash():
    sig = pd.DataFrame({"execution_date": ["2023-12-15", "2024-01-02", "2024-01-16", "2024-02-01", "2024-02-16"],
                        "target": ["A|B", np.nan, "A", "", "C"]})
    assert m.review_counts(sig, "2024-01-02", "2024-02-01") == {"review_decisions": 3, "cash_review_decisions": 2}
    assert m.review_counts(sig, "2025-01-01", "2025-12-31") == {"review_decisions": 0, "cash_review_decisions": 0}
    assert sig.target.isna().sum() == 1  # input frame not modified


def test_annual_returns_first_year_from_capital_last_year_ytd():
    d = _daily(["2022-03-01", "2022-12-30", "2023-06-30", "2023-12-29", "2024-05-31"],
               [1.05e6, 1.20e6, 1.00e6, 1.50e6, 1.35e6])
    got = m.annual_returns(d.date, d.nav)
    assert list(got) == [2022, 2023, 2024]
    assert got[2022] == pytest.approx(0.20)
    assert got[2023] == pytest.approx(0.25)
    assert got[2024] == pytest.approx(-0.10)
    assert math.prod(1 + r for r in got.values()) == pytest.approx(1.35)


def test_nav_summary():
    d = _daily(["2022-01-03", "2022-06-01", "2023-01-03"], [1.0e6, 0.8e6, 1.2e6])
    s = m.nav_summary(d)
    assert s["start"] == "2022-01-03" and s["end"] == "2023-01-03" and s["sessions"] == 3
    assert s["final_wealth"] == 1.2e6
    assert s["max_drawdown"] == pytest.approx(-0.2)
    assert s["cagr"] == pytest.approx(1.2 ** (365.25 / 365) - 1)


def test_bam_cash_facts():
    net = _daily(DATES, np.linspace(1e6, 1.1e6, len(DATES)), REGIME)
    gross = net.assign(nav=net.nav * 1.01)
    sig = pd.DataFrame({"execution_date": [DATES[0], DATES[1], DATES[3], DATES[5], DATES[6], DATES[7],
                                           DATES[-1] + pd.Timedelta(days=1)],
                        "target": ["A", "", "B", "", "A", "", "A"]})
    f = m.bam_cash_facts(net, gross, sig)
    assert f["review_decisions"] == 6 and f["cash_review_decisions"] == 3
    assert f["cash_intervals"] == 3 and f["cash_sessions"] == 5 and f["total_sessions"] == len(DATES)
    assert f["gross_cagr"] == m.cagr(gross.nav.iloc[-1], DATES[0], DATES[-1])
    assert f["net_cagr"] == m.cagr(net.nav.iloc[-1], DATES[0], DATES[-1])
    assert f["max_drawdown"] == 0.0 and f["final_wealth"] == pytest.approx(1.1e6)
