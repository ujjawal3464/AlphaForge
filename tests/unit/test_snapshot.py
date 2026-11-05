"""B1 snapshot on the synthetic market of tests/lookahead/_lookahead_market.py (no real data needed)."""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lookahead"))
from _lookahead_market import make_inputs  # noqa: E402

from bam import cli  # noqa: E402
from bam import legacy_repro as lr  # noqa: E402
from bam.analytics import lookahead as la  # noqa: E402
from bam.analytics import snapshot as sn  # noqa: E402
from bam.signals.select import FIRST_REVIEW  # noqa: E402


@pytest.fixture(scope="module")
def inp():
    return make_inputs()


@pytest.fixture(scope="module")
def log(inp):
    """The review log from the frozen code (select.build_signals) on the full synthetic history."""
    return la.build_from_inputs(inp, FIRST_REVIEW).signals


@pytest.fixture(scope="module")
def snaps(inp, log):
    """Snapshots for every review date and a spread of non-review dates."""
    reviews = list(log.signal_date)
    others = [d for d in inp.days[inp.days >= FIRST_REVIEW][::7] if d not in set(reviews)][:12]
    return {d: sn.build_snapshot(inp, d, "v2", "abc1234") for d in sorted(set(reviews) | set(others))}


def _joined(rows):
    return "|".join(r["symbol"] for r in rows)


def test_snapshot_matches_the_review_log_on_every_review(log, snaps):
    """Synthetic version of the Phase B acceptance test (tests/golden/test_snapshot_golden.py)."""
    assert len(log) > 15 and set(log.target.ne("")) == {True, False}
    for r in log.itertuples():
        s = snaps[r.signal_date]
        assert s["is_review_date"] is True
        assert abs(s["breadth"]["value"] - r.breadth) <= 1e-12
        assert s["universe"]["members"] == r.members and s["universe"]["breadth_eligible"] == r.breadth_eligible
        assert _joined(s["momentum_top10"]) == r.momentum_top10 and _joined(s["alpha_top10"]) == r.alpha_top10
        assert "|".join(s["candidates"]) == r.intersection
        assert s["gate_if_reviewed_today"] == ("equity" if r.target else "cash")
        assert s["last_review"]["signal_date"] == r.signal_date.strftime("%Y-%m-%d")
        assert "|".join(s["last_review"]["target"]) == r.target
        assert s["last_review"]["execution_date"] == r.execution_date.strftime("%Y-%m-%d")


def test_six_components_average_to_breadth(snaps):
    for s in snaps.values():
        c = s["breadth"]["components"]
        assert list(c) == sn.COMPONENTS
        assert all(0 <= v <= 1 for v in c.values())
        assert abs(sum(c.values()) / 6 - s["breadth"]["value"]) <= 1e-12


def test_distance_to_gate_in_points(snaps):
    for s in snaps.values():
        assert s["breadth"]["distance_to_gate_pp"] == pytest.approx((s["breadth"]["value"] - 0.5) * 100, abs=1e-12)


def test_scores_are_ranked(snaps):
    for s in snaps.values():
        for key in ("momentum_top10", "alpha_top10"):
            scores = [r["score"] for r in s[key]]
            assert len(scores) == 10 and scores == sorted(scores, reverse=True)
            assert [r["rank"] for r in s[key]] == list(range(1, 11))


def _frames(breadth_tests_passed, eligible=(True, True, True, True)):
    dt = pd.Timestamp("2024-01-15")
    syms = ["A", "B", "C", "D"]
    cl = pd.DataFrame([[1.0] * 4], index=[dt], columns=syms)
    momentum = pd.Series([4.0, 3.0, 2.0, 1.0], index=syms)
    alpha = pd.Series([1.0, 3.0, 2.0, 4.0], index=syms)
    tests = pd.DataFrame([breadth_tests_passed], index=[dt], columns=syms, dtype=float)
    elig = pd.DataFrame([list(eligible)], index=[dt], columns=syms)
    return dt, syms, pd.DataFrame([momentum], index=[dt]), pd.DataFrame([alpha], index=[dt]), tests, elig, cl


@pytest.mark.parametrize("passed,eligible,want", [
    ((3, 3, 3, 3), (True,) * 4, ["A", "B", "C", "D"]),   # breadth exactly 0.50: equity
    ((3, 3, 3, 2), (True,) * 4, []),                     # 11/24 < 0.50: cash
    ((6, 6, 0, 0), (True, True, False, False), ["A", "B", "C", "D"]),  # ineligible members don't count
])
def test_gate(passed, eligible, want):
    dt, syms, m, a, t, e, cl = _frames(passed, eligible)
    row = sn._review_row(dt, syms, m, a, t, e, cl)
    assert row["intersection"] == syms  # all four are in both top 10s
    assert row["target"] == want


def test_gate_cash_when_intersection_empty(monkeypatch):
    dt, syms, m, a, t, e, cl = _frames((6, 6, 6, 6))
    monkeypatch.setattr(sn, "top_n", lambda s, members, n=10: s.reindex(members).sort_values(ascending=False).head(2))
    row = sn._review_row(dt, syms, m, a, t, e, cl)  # momentum top 2 = A, B; alpha top 2 = D, B -> B
    assert row["intersection"] == ["B"] and row["target"] == ["B"]
    a2 = pd.DataFrame([pd.Series([1.0, 2.0, 3.0, 4.0], index=syms)], index=[dt])  # alpha top 2 = D, C
    row = sn._review_row(dt, syms, m, a2, t, e, cl)
    assert row["breadth"] == 1.0 and row["intersection"] == [] and row["target"] == []


def test_last_and_next_review_on_non_review_dates(log, snaps):
    reviews = list(log.signal_date)
    for d, s in snaps.items():
        if d in set(reviews):
            continue
        last = [r for r in reviews if r <= d]
        nxt = [r for r in reviews if r > d]
        assert s["is_review_date"] is False
        if not last:
            assert s["last_review"] is None
            continue
        assert s["last_review"]["signal_date"] == last[-1].strftime("%Y-%m-%d")
        row = log[log.signal_date.eq(last[-1])].iloc[0]
        assert s["bam_state"]["state"] == ("equity" if row.target else "cash")
        assert "|".join(s["bam_state"]["target"]) == row.target
        assert s["next_review_date"] == nxt[0].strftime("%Y-%m-%d")
        assert any("Not a review date" in c for c in s["caveats"])


def test_holdings_at_close_on_a_review_date_are_the_previous_review(log, snaps):
    """On a review date the new decision is executed at the next open, so the close still holds the earlier one."""
    for prev, cur in zip(log.itertuples(), log.iloc[1:].itertuples()):
        s = snaps[cur.signal_date]
        assert s["bam_state"]["holdings_from_review"] == prev.signal_date.strftime("%Y-%m-%d")
        assert "|".join(s["bam_state"]["holdings_at_close"]) == prev.target


def test_first_review_and_before(inp, log):
    first = log.signal_date.iloc[0]
    before = inp.days[inp.days.get_loc(first) - 1]
    s = sn.build_snapshot(inp, before)
    assert s["last_review"] is None and s["bam_state"]["state"] is None
    assert s["next_review_date"] == first.strftime("%Y-%m-%d")
    assert any("No review on or before" in c for c in s["caveats"])


def test_next_review_null_at_the_end_of_the_calendar(inp, log):
    last_day = inp.days[-1]
    s = sn.build_snapshot(inp, last_day)
    assert s["next_review_date"] is None and s["is_review_date"] is None
    assert any("Next review date unknown" in c for c in s["caveats"])
    assert any("last session in trading_days.txt" in c for c in s["caveats"])
    # The last confirmed review is still reported, and equals the log.
    assert s["last_review"]["signal_date"] == log.signal_date.iloc[-1].strftime("%Y-%m-%d")
    # A day whose only later review candidate is the calendar's last day: unknown, never guessed.
    candidates = [d for d in sn.review_dates(inp.days) if d > log.signal_date.iloc[-1]]
    assert candidates == [last_day]
    s = sn.build_snapshot(inp, inp.days[-3])
    assert s["next_review_date"] is None


def test_next_review_needs_its_next_session_in_the_calendar(inp):
    """With the calendar ending on a 15th, that 15th is not confirmed as a review (the 16th might be a session
    or not; it is never guessed); with the full calendar it is."""
    days = inp.days
    fifteenth = [d for d in days if d.day == 15 and d > FIRST_REVIEW][-3]
    cut = days[: days.get_loc(fifteenth) + 1]
    as_of = cut[-2]
    assert sn.next_review_date(cut, as_of) is None
    assert sn.next_review_date(days, as_of) == fifteenth


@pytest.mark.parametrize("seed", [0, 1])
def test_planted_future_never_changes_the_snapshot(inp, log, seed):
    for d in [log.signal_date.iloc[0], log.signal_date.iloc[8], inp.days[inp.days.get_loc(log.signal_date.iloc[12]) + 3]]:
        want = sn.build_snapshot(inp, d, "v2", "x")
        got = sn.build_snapshot(la.plant_future_signal_inputs(inp, d, seed), d, "v2", "x")
        assert json.dumps(got, sort_keys=True) == json.dumps(want, sort_keys=True), d


def test_snapshot_is_json_and_ends_with_the_disclaimer(snaps):
    s = next(iter(snaps.values()))
    text = json.dumps(s, allow_nan=False)
    assert list(s)[-1] == "disclaimer" and s["disclaimer"] == cli.DISCLAIMER == sn.DISCLAIMER
    assert s["agents"] == {} and text.endswith(f'"disclaimer": "{cli.DISCLAIMER}"}}')
    assert s["as_of"] and s["data_version"] == "v2" and s["git_commit"] == "abc1234"


def test_refuses_dates_without_data(inp):
    saturday = next(d for d in pd.date_range(inp.days[500], periods=7) if d.weekday() == 5)
    with pytest.raises(sn.SnapshotDateError, match="not a session"):
        sn.build_snapshot(inp, saturday)
    d = inp.days[600]
    no_closes = la.SignalInputs(inp.raw[inp.raw.date.ne(d)], inp.actions, inp.days, inp.bench, inp.membership)
    with pytest.raises(sn.SnapshotDateError, match="no stock closes"):
        sn.build_snapshot(no_closes, d)
    no_index = la.SignalInputs(inp.raw, inp.actions, inp.days, inp.bench.where(inp.bench.index != d), inp.membership)
    with pytest.raises(sn.SnapshotDateError, match="NIFTY50"):
        sn.build_snapshot(no_index, d)


def test_member_without_close_is_disclosed_not_carried_forward(inp, log):
    d = log.signal_date.iloc[5]
    sym = sorted(sn.Membership(inp.membership).members_on(d))[0]
    gap = la.SignalInputs(inp.raw[~(inp.raw.date.eq(d) & inp.raw.symbol.eq(sym))], inp.actions, inp.days,
                          inp.bench, inp.membership)
    s = sn.build_snapshot(gap, d)
    assert s["universe"]["members_without_close"] == [sym]
    assert s["universe"]["breadth_eligible"] == sn.build_snapshot(inp, d)["universe"]["breadth_eligible"] - 1
    assert sym not in [r["symbol"] for r in s["momentum_top10"] + s["alpha_top10"]]
    assert any(sym in c and "carried forward" in c for c in s["caveats"])


# --- CLI ----------------------------------------------------------------------------------------------

@pytest.fixture
def fake_root(tmp_path, inp, monkeypatch):
    raw = tmp_path / "data" / "raw" / "legacy"
    files = []
    for f in cli.SNAPSHOT_INPUT_FILES + ["prices/NIFTY50_2014-01-01.json"]:
        p = raw / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(f.encode())
        files.append(p)
    known = {p.relative_to(tmp_path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    monkeypatch.setattr(lr, "manifest_hashes", lambda: known)
    monkeypatch.setattr(cli, "load_snapshot_inputs", lambda raw_dir, version: inp)
    return tmp_path, raw


def test_cli_writes_snapshot_folder(fake_root, log):
    root, raw = fake_root
    d = log.signal_date.iloc[3].strftime("%Y-%m-%d")
    out = cli.snapshot("snap1", d, root=root, raw_dir=raw, data_version="v2")
    assert sorted(p.name for p in out.iterdir()) == ["SNAPSHOT.md", "manifest.json", "snapshot.json"]
    snap = json.loads((out / "snapshot.json").read_text(encoding="utf-8"))
    assert snap["as_of"] == d and snap["data_version"] == "v2"
    assert (out / "SNAPSHOT.md").read_text(encoding="utf-8").rstrip().endswith(cli.DISCLAIMER)
    assert (out / "snapshot.json").read_text(encoding="utf-8").rstrip().endswith(f'"disclaimer": "{cli.DISCLAIMER}"\n}}')
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["data_version"] == "v2" and len(m["corrections"]) == 1 and len(m["corrections"][0]["sha256"]) == 64
    assert len(m["inputs"]) == 5 and all(i["matches_manifest"] for i in m["inputs"])
    assert {o["path"] for o in m["outputs"]} == {"SNAPSHOT.md", "snapshot.json"}
    assert "commit" in m["git"] and m["disclaimer"] == cli.DISCLAIMER


def test_cli_refuses_existing_folder(fake_root, log):
    root, raw = fake_root
    (root / "runs" / "exists").mkdir(parents=True)
    with pytest.raises(SystemExit, match="never overwritten"):
        cli.snapshot("exists", log.signal_date.iloc[3].strftime("%Y-%m-%d"), root=root, raw_dir=raw)


def test_cli_refuses_a_date_with_no_data(fake_root, inp):
    root, raw = fake_root
    saturday = next(d for d in pd.date_range(inp.days[500], periods=7) if d.weekday() == 5)
    with pytest.raises(SystemExit, match="Refusing to snapshot: .*not a session"):
        cli.snapshot("weekend", saturday.strftime("%Y-%m-%d"), root=root, raw_dir=raw)
    assert not (root / "runs" / "weekend").exists()
    with pytest.raises(SystemExit, match="Refusing to snapshot"):
        cli.snapshot("after_end", "2030-01-01", root=root, raw_dir=raw)
    assert not (root / "runs" / "after_end").exists()


def test_cli_refuses_a_changed_input(fake_root, log):
    root, raw = fake_root
    (raw / "membership_draft.csv").write_bytes(b"edited")
    with pytest.raises(cli.InputHashError):
        cli.snapshot("hash", log.signal_date.iloc[3].strftime("%Y-%m-%d"), root=root, raw_dir=raw)
    assert not (root / "runs" / "hash").exists()


def test_cli_argument_parsing(fake_root, monkeypatch, log):
    root, raw = fake_root
    seen = {}
    monkeypatch.setattr(cli, "snapshot", lambda run_id, as_of, **k: seen.update(run_id=run_id, as_of=as_of, **k)
                        or pytest.skip("stop after parsing"))
    with pytest.raises(SystemExit):
        cli.main(["snapshot", "--as-of", "30-10-2026"])
    with pytest.raises(pytest.skip.Exception):
        cli.main(["snapshot", "--as-of", "2026-10-30", "--data-version", "v1", "--run-id", "x"])
    assert seen["as_of"] == "2026-10-30" and seen["data_version"] == "v1" and seen["run_id"] == "x"


# --- T1: build_snapshots (frames computed once) equals build_snapshot -------------------------------------

@pytest.fixture(scope="module")
def every_day(inp):
    """build_snapshot (the reference, inputs cut at each date) and build_snapshots on every session."""
    days = list(inp.days)
    slow = {d: sn.build_snapshot(inp, d, "v2", "abc1234") for d in days}
    return slow, sn.build_snapshots(inp, days, "v2", "abc1234")


def _same(a, b):
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(b, sort_keys=True, allow_nan=False)


def test_build_snapshots_equals_build_snapshot_on_every_session(inp, log, every_day):
    slow, fast = every_day
    assert list(fast) == list(inp.days)
    bad = [d.date() for d in inp.days if not _same(fast[d], slow[d])]
    assert not bad, bad[:10]
    # The cases are covered: reviews in both states, the split ex-dates, the gap, the membership change, the end.
    states = {fast[d]["gate_if_reviewed_today"] for d in log.signal_date}
    assert states == {"equity", "cash"} and fast[inp.days[-1]]["is_review_date"] is None
    assert any(fast[d]["universe"]["members_without_close"] for d in inp.days)


def test_build_snapshots_keeps_one_column_per_split_epoch(inp):
    """Before a split's ex-date the snapshot sees closes not yet divided by it; from the ex-date on, divided. The
    full frames keep both columns and pick by as_of (one fully adjusted table would rescale the past)."""
    split = inp.actions[inp.actions.share_multiplier.ne(1)].iloc[-1]
    d = inp.days[inp.days.get_loc(split.date) - 5]
    ff = sn._full_frames(inp)
    assert [c for _, c in ff.epochs[split.symbol]] == [f"{split.symbol}@0", f"{split.symbol}@1"]
    assert ff.column(split.symbol, d) == f"{split.symbol}@0"
    assert ff.column(split.symbol, split.date) == f"{split.symbol}@1"
    early = ff.cl[f"{split.symbol}@0"].loc[:d]
    late = ff.cl[f"{split.symbol}@1"].loc[:d]
    assert np.allclose(early / late, split.share_multiplier) and not early.equals(late)


@pytest.mark.parametrize("seed", [0, 1])
def test_build_snapshots_ignores_planted_future(inp, log, every_day, seed):
    """Full history scrambled after each date (prices, index, splits, a future-only symbol, a new membership):
    build_snapshots on it equals build_snapshot on the clean inputs."""
    slow, _ = every_day
    splits = inp.actions[inp.actions.share_multiplier.ne(1)].date
    dates = [log.signal_date.iloc[0], log.signal_date.iloc[8], log.signal_date.iloc[-1],
             inp.days[inp.days.get_loc(log.signal_date.iloc[12]) + 3], inp.days[559], inp.days[560],
             inp.days[501]] + [inp.days[inp.days.get_loc(s) + k] for s in splits for k in (-1, 0)]
    for d in dates:
        got = sn.build_snapshots(la.plant_future_signal_inputs(inp, d, seed), [d], "v2", "abc1234")[d]
        assert _same(got, slow[d]), d


def test_build_snapshots_refuses_like_build_snapshot(inp):
    saturday = next(d for d in pd.date_range(inp.days[500], periods=7) if d.weekday() == 5)
    with pytest.raises(sn.SnapshotDateError, match="not a session"):
        sn.build_snapshots(inp, [inp.days[500], saturday])
    d = inp.days[600]
    no_closes = la.SignalInputs(inp.raw[inp.raw.date.ne(d)], inp.actions, inp.days, inp.bench, inp.membership)
    with pytest.raises(sn.SnapshotDateError, match="no stock closes"):
        sn.build_snapshots(no_closes, [d])
    no_index = la.SignalInputs(inp.raw, inp.actions, inp.days, inp.bench.where(inp.bench.index != d), inp.membership)
    with pytest.raises(sn.SnapshotDateError, match="NIFTY50"):
        sn.build_snapshots(no_index, [d])
    late = la.SignalInputs(inp.raw, inp.actions, inp.days, inp.bench, inp.membership.assign(
        effective_date=inp.membership.effective_date.where(inp.membership.effective_date.ne(inp.days[0]), inp.days[5])))
    with pytest.raises(sn.SnapshotDateError, match="no membership"):
        sn.build_snapshots(late, [inp.days[2]])
    assert sn.build_snapshots(inp, []) == {}


def test_build_snapshots_with_a_member_gap(inp, log):
    d = log.signal_date.iloc[5]
    sym = sorted(sn.Membership(inp.membership).members_on(d))[0]
    gap = la.SignalInputs(inp.raw[~(inp.raw.date.eq(d) & inp.raw.symbol.eq(sym))], inp.actions, inp.days,
                          inp.bench, inp.membership)
    near = [inp.days[inp.days.get_loc(d) + k] for k in (-1, 0, 1, 2)]
    fast = sn.build_snapshots(gap, near, "v1", None)
    for day in near:
        assert _same(fast[day], sn.build_snapshot(gap, day, "v1", None)), day
    assert fast[d]["universe"]["members_without_close"] == [sym]
