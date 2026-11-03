"""Fast unit tests of the signal building blocks on small synthetic data (no market data needed)."""
import numpy as np
import pandas as pd
import pytest

from bam.data.corporate_actions import split_adjusted_closes
from bam.signals.alpha import daily_risk_free, rolling_alpha
from bam.signals.breadth import breadth_tests, rsi_wilder
from bam.signals.momentum import momentum_score
from bam.signals.schedule import review_dates
from bam.signals.select import top_n
from bam.universe.membership import Membership


def test_daily_risk_free():
    assert daily_risk_free() == pytest.approx(1.065 ** (1 / 252) - 1, rel=0, abs=0)


def test_rsi_flat_rising_and_seed():
    idx = pd.RangeIndex(20)
    assert np.isnan(rsi_wilder(pd.Series(100.0, index=idx)).iloc[13])  # 13 changes: not seeded yet
    assert rsi_wilder(pd.Series(100.0, index=idx)).iloc[14] == 50       # no gains, no losses
    assert rsi_wilder(pd.Series(np.arange(20.0), index=idx)).iloc[19] == 100


def test_rsi_wilder_smoothing_by_hand():
    s = pd.Series([10.0] + [11.0, 10.0] * 7 + [12.0])  # 14 changes: 7 gains of 1, 7 losses of 1
    out = rsi_wilder(s)
    assert out.iloc[14] == 50                            # seed: ag = al = 0.5
    ag, al = (0.5 * 13 + 2) / 14, (0.5 * 13 + 0) / 14     # next change +2
    assert out.iloc[15] == pytest.approx(100 - 100 / (1 + ag / al))


def test_rsi_restarts_after_gap():
    s = pd.Series(np.r_[np.arange(16.0), np.nan, np.arange(10.0)])
    out = rsi_wilder(s)
    assert out.iloc[15] == 100 and out.iloc[16:].isna().all()  # 9 changes after the gap: not seeded


def test_momentum_weights():
    p = np.full(253, 100.0)
    p[0], p[126], p[189] = 50.0, 100.0, 80.0  # 252, 126 and 63 sessions before the last row
    score = momentum_score(pd.DataFrame({"A": p}))
    # 0.4 x (100/80 - 1) + 0.3 x (100/100 - 1) + 0.3 x (100/50 - 1) = 0.1 + 0 + 0.3
    assert score.iloc[-1, 0] == pytest.approx(0.4)
    assert np.isnan(score.iloc[251, 0])  # no 252-session lookback yet


def test_alpha_recovers_intercept():
    rng = np.random.default_rng(0)
    rf = daily_risk_free()
    xr = rng.normal(0.0005, 0.01, 400)
    yr = rf + 0.0003 + 1.2 * (xr - rf)  # exact linear excess-return relation
    bench = pd.Series(100 * np.cumprod(np.r_[1, 1 + xr]))
    cl = pd.DataFrame({"A": 50 * np.cumprod(np.r_[1, 1 + yr])})
    a = rolling_alpha(cl, bench)
    assert np.isnan(a.iloc[377, 0])           # needs 378 returns
    assert a.iloc[378, 0] == pytest.approx(0.0003, abs=1e-12)
    cl.iloc[200, 0] = np.nan                  # a gap inside the window -> no alpha
    assert np.isnan(rolling_alpha(cl, bench).iloc[400, 0])


def test_breadth_tests_and_eligibility():
    n = 260
    bench = pd.Series(np.linspace(100, 110, n))
    cl = pd.DataFrame({"UP": np.linspace(100, 200, n), "DOWN": np.linspace(200, 100, n),
                       "SHORT": np.r_[np.full(100, np.nan), np.linspace(100, 200, n - 100)]})
    tests, eligible = breadth_tests(cl, bench)
    assert tests.iloc[-1].tolist()[:2] == [6.0, 0.0]
    assert eligible.iloc[-1].tolist() == [True, True, False]  # SHORT lacks 200 valid closes


def test_split_adjustment_divides_history_only():
    days = pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"])
    raw = pd.DataFrame({"date": days, "symbol": "A", "close": [200.0, 210.0, 105.0]})
    actions = pd.DataFrame({"symbol": ["A", "A"], "date": pd.to_datetime(["2024-01-03", "2024-01-02"]),
                            "share_multiplier": [2.0, 1.0]})
    assert split_adjusted_closes(raw, actions, days).A.tolist() == [100.0, 105.0, 105.0]


def test_review_dates():
    days = pd.bdate_range("2024-02-01", "2024-03-31")
    assert [d.strftime("%m-%d") for d in review_dates(days)] == ["02-15", "02-29", "03-15", "03-29"]
    feb = pd.DatetimeIndex(["2024-02-01", "2024-02-02"])  # only early-month days: both rules give 02-02
    assert review_dates(feb) == [pd.Timestamp("2024-02-02")]


def test_top_n_ties_alphabetical_and_members_only():
    scores = pd.Series({"B": 1.0, "A": 1.0, "C": 2.0, "X": 9.0, "D": np.nan})
    assert list(top_n(scores, ["A", "B", "C", "D"], 2).index) == ["C", "A"]


def test_membership_point_in_time():
    m = Membership(pd.DataFrame({"effective_date": pd.to_datetime(["2020-01-01", "2020-01-01", "2020-06-01"]),
                                 "symbol": ["B", "A", "C"]}))
    assert m.members_on(pd.Timestamp("2019-12-31")) is None
    assert m.members_on(pd.Timestamp("2020-05-31")) == ["A", "B"]
    assert m.members_on(pd.Timestamp("2020-06-01")) == ["C"]
