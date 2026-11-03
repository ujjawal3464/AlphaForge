"""A10, corporate actions (synthetic, fast): a split/bonus with an ex-date after t cannot change the signal at t.

``split_adjusted_closes`` divides *all* history before an ex-date by the multiplier, so a split dated
after t rescales every close up to t by one constant. That is harmless only if every signal formula is
scale-invariant within the adjusted history. These tests prove it per formula and end to end, and show
that a *past* split does matter (so the check can see a difference when there is one).
"""
import numpy as np
import pandas as pd
import pytest

from _lookahead_market import first_review, make_inputs
from bam.analytics import lookahead as la
from bam.data.corporate_actions import split_adjusted_closes
from bam.signals.alpha import rolling_alpha
from bam.signals.breadth import breadth_tests, rsi_wilder
from bam.signals.momentum import momentum_score

FACTORS = [0.1, 0.5, 2.0, 3.0, 7.3, 10.0]


@pytest.fixture(scope="module")
def inp():
    return make_inputs()


@pytest.fixture(scope="module")
def adjusted(inp):
    return split_adjusted_closes(inp.raw, inp.actions, inp.days)


def _scale_prefix(cl, t, factor, cols):
    out = cl.copy()
    out.loc[out.index <= t, cols] *= factor
    return out


@pytest.mark.parametrize("factor", FACTORS)
def test_each_formula_is_scale_invariant_up_to_t(inp, adjusted, factor):
    """Scaling a symbol's history up to t (what a later split does) leaves every formula at t unchanged."""
    cols = list(adjusted.columns[::3])
    for t in inp.days[[430, 690]]:
        scaled = _scale_prefix(adjusted, t, factor, cols)
        a, b = momentum_score(adjusted).loc[t], momentum_score(scaled).loc[t]
        assert np.allclose(a, b, rtol=1e-12, atol=1e-15, equal_nan=True)
        a, b = rolling_alpha(adjusted, inp.bench).loc[t], rolling_alpha(scaled, inp.bench).loc[t]
        assert np.allclose(a, b, rtol=1e-9, atol=1e-15, equal_nan=True)
        for c in cols:
            ra, rb = rsi_wilder(adjusted[c]).loc[:t], rsi_wilder(scaled[c]).loc[:t]
            assert np.allclose(ra, rb, rtol=1e-12, atol=1e-10, equal_nan=True)
        (ta, ea), (tb, eb) = breadth_tests(adjusted, inp.bench), breadth_tests(scaled, inp.bench)
        assert ea.loc[t].equals(eb.loc[t])
        assert ta.loc[t].equals(tb.loc[t])


@pytest.mark.parametrize("factor", FACTORS)
def test_future_split_leaves_the_review_unchanged(inp, factor):
    """End to end: add a split dated after t for every member (raw prices move accordingly after it)."""
    full = la.build_from_inputs(inp, first_review(inp))
    for t in full.signals.signal_date.iloc[[0, 7, 15, 30]]:
        k = inp.days.get_loc(t)
        ex = inp.days[min(k + 5, len(inp.days) - 1)]
        members = sorted(set(inp.membership.symbol))
        raw = inp.raw.copy()
        raw.loc[(raw.date >= ex) & raw.symbol.isin(members), ["open", "close"]] /= factor
        acts = pd.concat([inp.actions, pd.DataFrame({"symbol": members, "date": ex, "share_multiplier": factor,
                                                     "cash_per_share": 0.0, "review": ""})], ignore_index=True)
        changed = la.SignalInputs(raw, acts, inp.days, inp.bench, inp.membership)
        row, rank = la.signal_at(changed, t, restrict_to_members=False)
        want = full.signals[full.signals.signal_date.eq(t)].iloc[0]
        want_rank = full.rankings[full.rankings.date.eq(t)].reset_index(drop=True)
        assert la.compare_signal_rows(want, row, want_rank, rank) == [], (t, factor)


def test_dropping_future_actions_leaves_the_review_unchanged(inp):
    full = la.build_from_inputs(inp, first_review(inp))
    for t in full.signals.signal_date:
        if not (inp.actions.date > t).any():
            continue
        row, rank = la.signal_at(la.drop_future_actions(inp, t), t)
        want = full.signals[full.signals.signal_date.eq(t)].iloc[0]
        want_rank = full.rankings[full.rankings.date.eq(t)].reset_index(drop=True)
        assert la.compare_signal_rows(want, row, want_rank, rank) == [], t


def test_a_missing_past_split_does_change_signals(inp):
    """Contrast: drop a split whose ex-date is *before* t; the unadjusted price drop shows in the signals."""
    full = la.build_from_inputs(inp, first_review(inp))
    split = inp.actions[inp.actions.share_multiplier.ne(1)].sort_values("date").iloc[1]  # S11, x5
    t = full.signals.signal_date[full.signals.signal_date > split.date].iloc[2]
    broken = la.SignalInputs(inp.raw, inp.actions.drop(index=split.name), inp.days, inp.bench, inp.membership)
    row, rank = la.signal_at(broken, t, restrict_to_members=False)
    want = full.signals[full.signals.signal_date.eq(t)].iloc[0]
    want_rank = full.rankings[full.rankings.date.eq(t)].reset_index(drop=True)
    assert la.compare_signal_rows(want, row, want_rank, rank) != []


def test_nan_multiplier_would_wipe_history():
    """Latent hazard, not a leak in the data: a missing share_multiplier is not equal to 1, so the
    division turns all earlier history NaN, even for an ex-date after t. The real-data test asserts every
    multiplier in parsed_entitlements.csv is finite and positive."""
    days = pd.bdate_range("2024-01-01", periods=5)
    raw = pd.DataFrame({"date": days, "symbol": "A", "close": [10.0, 11, 12, 13, 14]})
    acts = pd.DataFrame({"symbol": ["A"], "date": [days[4]], "share_multiplier": [np.nan]})
    assert split_adjusted_closes(raw, acts, days).A.iloc[:4].isna().all()
