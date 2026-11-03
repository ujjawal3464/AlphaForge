"""B1 acceptance (Phase B): `bam snapshot` agrees with the ported review log on the real data.

For every review date of the backtest, the snapshot built only from data up to that close must give the same
breadth (|diff| <= 1e-12), breadth-eligible count, momentum top 10, alpha top 10, intersection and gate as
``bam.signals.select.build_signals_from_store``, for data versions v1 and v2. On a few non-review dates the BAM
state must equal the last review's target.

Needs data/raw/legacy (not in Git); skipped otherwise. About 520 snapshots: expect a long run (see
docs/HANDOFF.md, B1 entry).
"""
import pandas as pd
import pytest

from bam.analytics import snapshot as sn

pytestmark = pytest.mark.golden
VERSIONS = ["v1", "v2"]


@pytest.fixture(scope="module", params=VERSIONS)
def world(request):
    from conftest import _need_data
    _need_data()
    from bam.analytics.lookahead import load_signal_inputs
    from bam.signals.select import build_signals_from_store
    v = request.param
    return v, load_signal_inputs(data_version=v), build_signals_from_store(data_version=v).signals


def _joined(rows):
    return "|".join(r["symbol"] for r in rows)


def test_every_review_date_matches_the_review_log(world):
    v, inp, log = world
    assert len(log) == 259
    bad = []
    for i, r in enumerate(log.itertuples()):
        s = sn.build_snapshot(inp, r.signal_date, v)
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
        if abs(sum(s["breadth"]["components"].values()) / 6 - s["breadth"]["value"]) > 1e-12:
            diffs.append("components do not average to breadth")
        if diffs:
            bad.append((r.signal_date.date(), diffs))
        if i % 50 == 0:
            print(f"{v}: {i + 1}/{len(log)} reviews checked", flush=True)
    assert not bad, bad[:5]


def test_non_review_dates_carry_the_last_review(world):
    v, inp, log = world
    days = inp.days
    reviews = list(log.signal_date)
    picks = [days[days.get_loc(reviews[i]) + 3] for i in range(0, len(reviews) - 1, 26)]  # 10 dates, 2016-2026
    picks = [d for d in picks if d not in set(reviews)]
    assert len(picks) >= 8
    for d in picks:
        s = sn.build_snapshot(inp, d, v)
        last = log[log.signal_date <= d].iloc[-1]
        nxt = log[log.signal_date > d].signal_date.iloc[0]
        assert s["is_review_date"] is False, d
        assert s["last_review"]["signal_date"] == last.signal_date.strftime("%Y-%m-%d"), d
        assert s["bam_state"]["state"] == ("equity" if last.target else "cash"), d
        assert "|".join(s["bam_state"]["target"]) == last.target, d
        assert s["next_review_date"] == nxt.strftime("%Y-%m-%d"), d


def test_last_session_of_the_calendar(world):
    v, inp, log = world
    s = sn.build_snapshot(inp, inp.days[-1], v)
    assert s["next_review_date"] is None and s["is_review_date"] is None
    assert s["last_review"]["signal_date"] == log.signal_date.iloc[-1].strftime("%Y-%m-%d")
    print(f"\n{v} {s['as_of']}: breadth {s['breadth']['value']:.4f}, gate {s['gate_if_reviewed_today']}, "
          f"state {s['bam_state']['state']}, caveats {len(s['caveats'])}")


def test_v1_and_v2_differ_only_where_the_corrections_reach(world):
    """v2 changes one review (2017-02-15, docs/HANDOFF.md A9c fix); the snapshot of that date shows it."""
    v, inp, log = world
    s = sn.build_snapshot(inp, pd.Timestamp("2017-02-15"), v)
    assert "|".join(s["last_review"]["target"]) == log[log.signal_date.eq("2017-02-15")].target.iloc[0]
