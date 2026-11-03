"""A10, signals (synthetic, fast): a review on signal date t uses nothing dated after t.

Truncation: inputs cut at t give the same row as the full run. Planted future: scrambled prices, index
closes, bogus splits/dividends, a future-only symbol and a different membership from the next session
leave the row for t unchanged. A deliberately leaky momentum shows the check has teeth.
"""
import numpy as np
import pandas as pd
import pytest

from _lookahead_market import first_review, make_inputs
from bam.analytics import lookahead as la
from bam.signals import momentum as momentum_mod
from bam.signals.schedule import review_dates


@pytest.fixture(scope="module")
def inp():
    return make_inputs()


@pytest.fixture(scope="module")
def full(inp):
    return la.build_from_inputs(inp, first_review(inp))


def _dates(full):
    s = full.signals
    state = s.target.ne("")
    switches = s.signal_date[state.ne(state.shift()) & (s.index > 0)].tolist()
    # first, last, every cash/equity switch, and the review just after the membership change
    after_change = s.signal_date[s.signal_date >= pd.Timestamp("2016-02-23")].iloc[0]
    return sorted({s.signal_date.iloc[0], s.signal_date.iloc[-1], after_change, *switches})


def _row(full, t):
    s, r = full.signals, full.rankings
    return s[s.signal_date.eq(t)].iloc[0], r[r.date.eq(t)].reset_index(drop=True)


def test_dates_cover_both_states(full):
    dates = _dates(full)
    states = {full.signals.set_index("signal_date").target.loc[t] != "" for t in dates}
    assert len(dates) >= 6 and states == {True, False}


@pytest.mark.parametrize("restrict", [False, True], ids=["all_columns", "member_columns"])
def test_truncated_inputs_give_the_same_row(inp, full, restrict):
    for t in _dates(full):
        row, rank = la.signal_at(la.truncate_signal_inputs(inp, t), t, restrict_to_members=restrict)
        want, want_rank = _row(full, t)
        assert la.compare_signal_rows(want, row, want_rank, rank) == [], t


def test_truncation_really_removes_the_future(inp, full):
    t = _dates(full)[2]
    cut = la.truncate_signal_inputs(inp, t)
    assert cut.raw.date.max() <= t and cut.actions.date.max() <= t
    assert cut.membership.effective_date.max() <= t
    assert cut.days[-1] == la.next_session(inp.days, t) and len(cut.days) == inp.days.get_loc(t) + 2
    assert cut.bench.iloc[-1] != cut.bench.iloc[-1]  # NaN: the next session's index close is not known


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_planted_future_does_not_change_the_row(inp, full, seed):
    for t in _dates(full):
        if t >= inp.days[-2]:
            continue
        planted = la.plant_future_signal_inputs(inp, t, seed)
        row, rank = la.signal_at(planted, t, restrict_to_members=False)
        want, want_rank = _row(full, t)
        assert la.compare_signal_rows(want, row, want_rank, rank) == [], t


def test_planted_future_changes_later_reviews(inp, full):
    """The plant must really change later reviews, or the test above would prove nothing."""
    t = _dates(full)[1]
    later = la.build_from_inputs(la.plant_future_signal_inputs(inp, t, 0), t).signals
    base = full.signals[full.signals.signal_date >= t].reset_index(drop=True)
    assert later.signal_date.tolist() == base.signal_date.tolist()
    changed = (later.momentum_top10 != base.momentum_top10) | (later.members != base.members)
    assert not changed.iloc[0] and changed.iloc[1:].mean() > 0.5


def test_check_catches_a_leaky_formula(inp, full, monkeypatch):
    """Negative control: a momentum that peeks one session ahead must be caught by the truncation check."""
    honest = momentum_mod.momentum_score
    monkeypatch.setattr(momentum_mod, "momentum_score", lambda cl: honest(cl).shift(-1))
    leaky_full = la.build_from_inputs(inp, first_review(inp))
    hits = 0
    for t in _dates(full):
        row, rank = la.signal_at(la.truncate_signal_inputs(inp, t), t)
        want, want_rank = _row(leaky_full, t)
        hits += bool(la.compare_signal_rows(want, row, want_rank, rank))
    assert hits == len(_dates(full))


def test_compare_flags_each_field():
    row = pd.Series({"execution_date": pd.Timestamp("2024-01-02"), "members": 3, "breadth_eligible": 3,
                     "momentum_top10": "A|B", "alpha_top10": "B|A", "intersection": "A|B", "target": "A|B",
                     "breadth": 0.5})
    assert la.compare_signal_rows(row, row.copy()) == []
    assert la.compare_signal_rows(row, row.copy().replace({0.5: 0.5 + 1e-13})) == []
    for f, v in [("target", ""), ("members", 4), ("breadth", 0.5 + 1e-9), ("alpha_top10", "A|B")]:
        other = row.copy()
        other[f] = v
        assert len(la.compare_signal_rows(row, other)) == 1, f


# --- trading calendar (a timing assumption, documented in docs/A10_LOOKAHEAD.md) -------------------------

def test_review_dates_need_only_the_next_session(inp):
    """Each review date is still a review date when the calendar ends at its next session."""
    for t in review_dates(inp.days)[:-1]:
        k = inp.days.get_loc(t)
        assert t in review_dates(inp.days[:k + 2])


def test_review_dates_do_need_the_next_session(inp):
    """...but not without it: cut at t itself, every day looks like the last one of its month. Knowing
    that t is the last session on/before the 15th or of the month needs the next session's date."""
    days = inp.days
    ordinary = [d for d in days[30:200] if d not in set(review_dates(days))]
    assert ordinary and all(d in review_dates(days[:days.get_loc(d) + 1]) for d in ordinary)


def test_membership_timing_report(inp, full):
    rep = la.membership_timing(inp.membership, full.signals)
    assert len(rep) == 2
    change = rep.iloc[1]
    assert change.effective_date == inp.days[560]
    assert change.first_review_using_it == full.signals.signal_date[full.signals.signal_date >= inp.days[560]].iloc[0]
    # The review before the change still uses the old list.
    before = full.signals[full.signals.signal_date < inp.days[560]].iloc[-1]
    after = full.signals[full.signals.signal_date >= inp.days[560]].iloc[0]
    assert before.members == after.members == 28
    assert set(full.rankings[full.rankings.date.eq(before.signal_date)].symbol) != \
        set(full.rankings[full.rankings.date.eq(after.signal_date)].symbol)
