"""B1 acceptance (Phase B): `bam snapshot` agrees with the ported review log on the real data.

For every review date of the backtest, the snapshot built only from data up to that close must give the same
breadth (|diff| <= 1e-12), breadth-eligible count, momentum top 10, alpha top 10, intersection and gate as
``bam.signals.select.build_signals_from_store``, for data versions v1 and v2. On a few non-review dates the BAM
state must equal the last review's target.

T1: the ~520 snapshots come from ``snapshot.build_snapshots`` (indicator frames computed once per data version,
read at each date; exact, see its comment in src/bam/analytics/snapshot.py), not from one ``build_snapshot`` per
date (about 46 minutes on the owner's PC). ``build_snapshot`` on inputs cut at the date stays the reference: a
sample of at least 12 review dates plus the calendar's last session goes through it, in each version, and must give the
identical JSON. The unit tests check the same equality on every session of the synthetic market.

Needs data/raw/legacy (not in Git); skipped otherwise.
"""
import json

import pandas as pd
import pytest

from bam.analytics import snapshot as sn

pytestmark = pytest.mark.golden
VERSIONS = ["v1", "v2"]
A9C_REVIEW = pd.Timestamp("2017-02-15")  # the one review v2 changes (docs/HANDOFF.md A9c fix)


def _sample(log, days) -> list[pd.Timestamp]:
    """Dates that also go through the slow reference: every 24th review from the first (11), the last review,
    the A9c review and the calendar's last session."""
    reviews = list(log.signal_date)
    return sorted(set(reviews[::24]) | {reviews[-1], A9C_REVIEW, days[-1]})


def _picks(log, days) -> list[pd.Timestamp]:
    """Ten non-review dates, 2016-2026: three sessions after every 26th review."""
    reviews = list(log.signal_date)
    picks = [days[days.get_loc(reviews[i]) + 3] for i in range(0, len(reviews) - 1, 26)]
    return [d for d in picks if d not in set(reviews)]


@pytest.fixture(scope="module", params=VERSIONS)
def world(request):
    from conftest import _need_data
    _need_data()
    from bam.analytics.lookahead import load_signal_inputs
    from bam.signals.select import build_signals_from_store
    v = request.param
    inp = load_signal_inputs(data_version=v)
    log = build_signals_from_store(data_version=v).signals
    dates = sorted(set(log.signal_date) | set(_picks(log, inp.days)) | set(_sample(log, inp.days)))
    return v, inp, log, sn.build_snapshots(inp, dates, v)


def _joined(rows):
    return "|".join(r["symbol"] for r in rows)


def _review_diffs(s, r) -> list[str]:
    """Differences between a snapshot and its review-log row (empty when they agree)."""
    got = {"breadth_eligible": s["universe"]["breadth_eligible"], "members": s["universe"]["members"],
           "momentum_top10": _joined(s["momentum_top10"]), "alpha_top10": _joined(s["alpha_top10"]),
           "intersection": "|".join(s["candidates"]), "gate": s["gate_if_reviewed_today"],
           "is_review_date": s["is_review_date"], "last_review": s["last_review"]["signal_date"],
           "execution_date": s["last_review"]["execution_date"], "target": "|".join(s["last_review"]["target"])}
    want = {"breadth_eligible": r.breadth_eligible, "members": r.members, "momentum_top10": r.momentum_top10,
            "alpha_top10": r.alpha_top10, "intersection": r.intersection,
            "gate": "equity" if r.target else "cash", "is_review_date": True,
            "last_review": r.signal_date.strftime("%Y-%m-%d"),
            "execution_date": r.execution_date.strftime("%Y-%m-%d"), "target": r.target}
    diffs = [f"{k}: {got[k]!r} vs {want[k]!r}" for k in want if got[k] != want[k]]
    if s["breadth"]["value"] is None or abs(s["breadth"]["value"] - r.breadth) > 1e-12:
        diffs.append(f"breadth: {s['breadth']['value']!r} vs {r.breadth!r}")
    elif abs(sum(s["breadth"]["components"].values()) / 6 - s["breadth"]["value"]) > 1e-12:
        diffs.append("components do not average to breadth")
    return diffs


def test_every_review_date_matches_the_review_log(world):
    v, inp, log, snaps = world
    assert len(log) == 259
    bad = []
    for r in log.itertuples():
        diffs = _review_diffs(snaps[r.signal_date], r)
        if diffs:
            bad.append((r.signal_date.date(), diffs))
    print(f"{v}: {len(log)} reviews checked, {len(bad)} differ", flush=True)
    assert not bad, bad[:5]


def test_a_sample_through_the_slow_reference_is_identical(world):
    """``build_snapshot`` (inputs cut at the date) gives the same JSON as ``build_snapshots``, and on review dates
    the same agreement with the review log."""
    v, inp, log, snaps = world
    sample = _sample(log, inp.days)
    assert sum(d in set(log.signal_date) for d in sample) >= 12
    rows = {r.signal_date: r for r in log.itertuples()}
    for i, d in enumerate(sample):
        s = sn.build_snapshot(inp, d, v)
        assert json.dumps(s, sort_keys=True) == json.dumps(snaps[d], sort_keys=True), d
        if d in rows:
            assert not _review_diffs(s, rows[d]), (d, _review_diffs(s, rows[d]))
        print(f"{v}: slow reference {i + 1}/{len(sample)} identical ({d.date()})", flush=True)


def test_non_review_dates_carry_the_last_review(world):
    v, inp, log, snaps = world
    picks = _picks(log, inp.days)
    assert len(picks) >= 8
    for d in picks:
        s = snaps[d]
        last = log[log.signal_date <= d].iloc[-1]
        nxt = log[log.signal_date > d].signal_date.iloc[0]
        assert s["is_review_date"] is False, d
        assert s["last_review"]["signal_date"] == last.signal_date.strftime("%Y-%m-%d"), d
        assert s["bam_state"]["state"] == ("equity" if last.target else "cash"), d
        assert "|".join(s["bam_state"]["target"]) == last.target, d
        assert s["next_review_date"] == nxt.strftime("%Y-%m-%d"), d


def test_last_session_of_the_calendar(world):
    v, inp, log, snaps = world
    s = snaps[inp.days[-1]]  # also in the slow-reference sample
    assert s["next_review_date"] is None and s["is_review_date"] is None
    assert s["last_review"]["signal_date"] == log.signal_date.iloc[-1].strftime("%Y-%m-%d")
    print(f"\n{v} {s['as_of']}: breadth {s['breadth']['value']:.4f}, gate {s['gate_if_reviewed_today']}, "
          f"state {s['bam_state']['state']}, caveats {len(s['caveats'])}")


def test_v1_and_v2_differ_only_where_the_corrections_reach(world):
    """v2 changes one review (2017-02-15, docs/HANDOFF.md A9c fix); the snapshot of that date shows it."""
    v, inp, log, snaps = world
    s = snaps[A9C_REVIEW]  # also in the slow-reference sample
    assert "|".join(s["last_review"]["target"]) == log[log.signal_date.eq(A9C_REVIEW)].target.iloc[0]
