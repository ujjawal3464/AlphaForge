"""Fast tests of the C4 BAM Tracker on real snapshots of the synthetic market (no real data needed)."""
import copy
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lookahead"))
from _lookahead_market import make_inputs  # noqa: E402

from bam.agents import bam_tracker as bt  # noqa: E402
from bam.agents.findings import FindingsStore  # noqa: E402
from bam.agents.sources import (SNAPSHOT_SOURCE_NAME, canonical_value, parse_snapshot_source_url,  # noqa: E402
                                resolve_pointer)
from bam.analytics import lookahead as la  # noqa: E402
from bam.analytics import snapshot as sn  # noqa: E402
from bam.signals.select import FIRST_REVIEW  # noqa: E402

T0 = datetime(2026, 11, 2, 13, 30, tzinfo=timezone.utc)
RUN = "2026-11-02"
BANNED = re.compile(r"\b(" + "|".join(re.escape(w) for w in bt.BANNED_WORDS) + r")\b", re.IGNORECASE)


@pytest.fixture(scope="module")
def inp():
    return make_inputs()


@pytest.fixture(scope="module")
def log(inp):
    return la.build_from_inputs(inp, FIRST_REVIEW).signals


def _as_file(snap):
    """The snapshot as ``bam snapshot`` writes it and an agent reads it back (cli.snapshot: json.dumps)."""
    return json.loads(json.dumps(snap, indent=2, allow_nan=False))


@pytest.fixture(scope="module")
def snaps(inp, log):
    """Named snapshots: reviews either side of the synthetic gate crossing (2016-02-15 cash, 2016-02-29 equity),
    a non-review date, the day before the first review (no state) and the calendar's last day (next review null)."""
    r = list(log.signal_date)
    cross = next(i for i in range(1, len(log)) if (log.breadth.iloc[i - 1] >= 0.5) != (log.breadth.iloc[i] >= 0.5))
    dates = {"before_cross": r[cross - 1], "cross": r[cross], "non_review": inp.days[inp.days.get_loc(r[cross]) + 3],
             "pre_first": inp.days[inp.days.get_loc(r[0]) - 1], "last_day": inp.days[-1], "review_5": r[5]}
    return {k: _as_file(sn.build_snapshot(inp, d, "v2", "abc1234")) for k, d in dates.items()}


@pytest.fixture
def store(tmp_path):
    s = FindingsStore(tmp_path / "findings.db")
    s.start_run(RUN, started_at=T0)
    return s


def _all_items(snaps, days):
    for name, s in snaps.items():
        yield name, s, bt.snapshot_findings(s, f"snap_{name}")
    for a, b in (("before_cross", "cross"), ("cross", "non_review"), ("pre_first", "before_cross")):
        yield f"{a}->{b}", snaps[b], bt.state_change_alerts(snaps[a], snaps[b], f"snap_{b}", trading_days=days)


# --- shape and sources ----------------------------------------------------------------------------------

def test_snapshot_dates_cover_the_cases(snaps):
    assert snaps["cross"]["is_review_date"] is True and snaps["non_review"]["is_review_date"] is False
    assert snaps["before_cross"]["breadth"]["value"] < 0.5 <= snaps["cross"]["breadth"]["value"]
    assert snaps["pre_first"]["bam_state"]["state"] is None
    assert snaps["last_day"]["next_review_date"] is None


def test_finding_list_and_pointers(snaps):
    s = snaps["cross"]
    items = bt.snapshot_findings(s, "snap1")
    pointers = [parse_snapshot_source_url(f["source_url"])[1] for f in items]
    ranks = [f"/{k}/{i}/rank" for sym in s["candidates"] for k in ("momentum_top10", "alpha_top10")
             for i, r in enumerate(s[k]) if r["symbol"] == sym]
    assert pointers == (["/breadth/value"] + [f"/breadth/components/{c}" for c in sn.COMPONENTS]
                        + ["/breadth/distance_to_gate_pp", "/gate_if_reviewed_today", "/bam_state/state",
                           "/next_review_date", "/universe/breadth_eligible", "/universe/members_without_close",
                           "/candidates"] + ranks)
    assert len(ranks) == 2 * len(s["candidates"]) > 0
    for f in items:
        assert f["agent"] == "bam_tracker" and f["source_name"] == SNAPSHOT_SOURCE_NAME and f["as_of"] == s["as_of"]
        assert parse_snapshot_source_url(f["source_url"])[0] == "snap1"
        if "/rank" in f["source_url"]:
            sym = resolve_pointer(s, f["source_url"].split("#")[1].rsplit("/", 1)[0])["symbol"]
            assert f["subject_type"] == "stock" and f["subject"] == sym and sym in s["candidates"]
        else:
            assert f["subject_type"] == "topic" and f["subject"] == "BAM"
    assert set(items[0]) == {"agent", "subject_type", "subject", "claim", "value", "unit", "source_url",
                             "source_name", "as_of"}


def test_every_value_matches_its_source(snaps, inp):
    for name, s, items in _all_items(snaps, inp.days):
        for f in items:
            _, ptr = parse_snapshot_source_url(f["source_url"])
            assert f["value"] == canonical_value(resolve_pointer(s, ptr)), (name, f["source_url"])
            assert f["as_of"] == s["as_of"]


def test_every_finding_passes_add_finding(snaps, inp, store):
    n = 0
    for _, _, items in _all_items(snaps, inp.days):
        for f in items:
            fid = store.add_finding(run_id=RUN, created_at=T0, **f)
            got = store.get_finding(fid)
            assert got["value"] == f["value"] and got["source_url"] == f["source_url"] and got["claim"] == f["claim"]
            n += 1
    assert n == len(store.findings_for_run(RUN)) > 50


def test_no_claim_has_banned_wording(snaps, inp):
    for name, _, items in _all_items(snaps, inp.days):
        for f in items:
            assert not BANNED.search(f["claim"]), (name, f["claim"])


def test_banned_list_matches_the_brief():
    assert bt.BANNED_WORDS == ("buy", "sell", "recommend", "target price", "should", "accumulate", "exit")
    assert BANNED.search("Exit now") and BANNED.search("a TARGET PRICE of") and not BANNED.search("buyback, exits")


def test_output_is_deterministic(snaps, inp):
    a = [(n, items) for n, _, items in _all_items(snaps, inp.days)]
    b = [(n, items) for n, _, items in _all_items(copy.deepcopy(snaps), inp.days)]
    assert json.dumps(a) == json.dumps(b)


# --- claims ---------------------------------------------------------------------------------------------

def test_breadth_claim_text(snaps):
    s = copy.deepcopy(snaps["cross"])
    s["breadth"].update(value=0.2956, distance_to_gate_pp=(0.2956 - 0.5) * 100)
    f = bt.snapshot_findings(s, "x")
    assert f[0]["claim"] == f"Nifty 200 breadth is 29.56% on {s['as_of']}, below the 50% gate by 20.44 points."
    assert f[0]["value"] == "0.2956" and f[0]["unit"] == "fraction"
    assert f[7]["claim"] == f"Breadth is 20.44 percentage points below the 50% gate on {s['as_of']}."
    assert f[7]["value"] == canonical_value((0.2956 - 0.5) * 100)   # exact, not the rounded text


def test_claims_for_review_and_non_review_dates(snaps):
    rev = bt.snapshot_findings(snaps["cross"], "x")[8]["claim"]
    non = bt.snapshot_findings(snaps["non_review"], "x")[8]["claim"]
    assert "is a review date" in rev and "is not a review date" in non


def test_next_review_null_stays_null_with_reason(snaps):
    s = snaps["last_day"]
    f = next(f for f in bt.snapshot_findings(s, "x") if f["source_url"].endswith("#/next_review_date"))
    assert f["value"] == "null"
    assert "is unknown" in f["claim"] and "trading_days.txt is a historical file" in f["claim"]
    s2 = copy.deepcopy(s)
    s2["caveats"] = []
    f2 = next(f for f in bt.snapshot_findings(s2, "x") if f["source_url"].endswith("#/next_review_date"))
    assert f2["claim"].endswith("unknown: the snapshot gives no reason")


def test_no_state_before_the_first_review(snaps):
    f = next(f for f in bt.snapshot_findings(snaps["pre_first"], "x") if f["source_url"].endswith("#/bam_state/state"))
    assert f["value"] == "null" and "no state yet" in f["claim"]


def test_members_without_close_listed(snaps):
    s = copy.deepcopy(snaps["cross"])
    s["universe"]["members_without_close"] = ["S03", "S07"]
    f = next(f for f in bt.snapshot_findings(s, "x") if f["source_url"].endswith("members_without_close"))
    assert f["value"] == '["S03","S07"]' and "2 Nifty 200 member(s) have no close" in f["claim"]
    f = next(f for f in bt.snapshot_findings(snaps["cross"], "x") if f["source_url"].endswith("members_without_close"))
    assert f["value"] == "[]" and f["claim"].startswith("Every Nifty 200 member has a close")


def test_null_breadth(snaps):
    s = copy.deepcopy(snaps["cross"])
    s["breadth"].update(value=None, distance_to_gate_pp=None, components={k: None for k in sn.COMPONENTS})
    s["candidates"] = []
    items = bt.snapshot_findings(s, "x")
    assert [f["value"] for f in items[:8]] == ["null"] * 8
    assert all("not available" in f["claim"] for f in items[:8])
    assert items[-1]["claim"].startswith("No stock is in both")


def test_rejects_non_snapshots_and_inconsistent_candidates(snaps):
    with pytest.raises(ValueError, match="not a bam snapshot"):
        bt.snapshot_findings({"kind": "other"}, "x")
    s = copy.deepcopy(snaps["cross"])
    s["candidates"] = s["candidates"] + ["ZZZ"]
    with pytest.raises(ValueError, match="ZZZ"):
        bt.snapshot_findings(s, "x")
    with pytest.raises(ValueError, match="run id"):
        bt.snapshot_findings(snaps["cross"], "../x")


# --- alerts ---------------------------------------------------------------------------------------------

def _pair(snaps, **curr_over):
    prev, curr = copy.deepcopy(snaps["before_cross"]), copy.deepcopy(snaps["before_cross"])
    curr["as_of"] = "2016-02-16"
    for k, v in curr_over.items():
        if k == "breadth":
            curr["breadth"]["value"] = v
        elif k == "state":
            curr["bam_state"]["state"] = v
        else:
            curr[k] = v
    return prev, curr


def _ptrs(alerts):
    return [a["source_url"].split("#")[1] for a in alerts]


def test_no_alerts_without_a_change(snaps):
    prev, curr = _pair(snaps)
    assert bt.state_change_alerts(prev, curr, "c") == []
    assert bt.state_change_alerts(None, curr, "c") == []


@pytest.mark.parametrize("pb,cb,want", [(0.49, 0.5, "rose to or above"), (0.5, 0.4999, "fell below"),
                                        (0.3, 0.49, None), (0.6, 0.5, None), (None, 0.6, None)])
def test_gate_crossing_alert(snaps, pb, cb, want):
    prev, curr = _pair(snaps, breadth=cb)
    prev["breadth"]["value"] = pb
    alerts = bt.state_change_alerts(prev, curr, "c")
    if want is None:
        assert alerts == []
    else:
        assert _ptrs(alerts) == ["/breadth/value"] and alerts[0]["claim"].startswith(f"Alert: Nifty 200 breadth {want}")
        assert alerts[0]["value"] == canonical_value(cb) and alerts[0]["as_of"] == "2016-02-16"


def test_state_change_alert(snaps):
    prev, curr = _pair(snaps, state="equity")
    prev["bam_state"]["state"] = "cash"
    a = bt.state_change_alerts(prev, curr, "c")
    assert _ptrs(a) == ["/bam_state/state"] and a[0]["value"] == "equity"
    assert "from 'cash'" in a[0]["claim"] and "to 'equity'" in a[0]["claim"]
    prev["bam_state"]["state"] = None
    assert "none (no review yet)" in bt.state_change_alerts(prev, curr, "c")[0]["claim"]


def test_candidate_change_alert(snaps):
    prev, curr = _pair(snaps, candidates=["S01", "S10", "S99"])
    prev["candidates"] = ["S01", "S02", "S10"]
    a = bt.state_change_alerts(prev, curr, "c")
    assert _ptrs(a) == ["/candidates"] and a[0]["value"] == '["S01","S10","S99"]'
    assert "added S99; removed S02" in a[0]["claim"]


def test_review_soon_alert_counts_sessions_in_the_calendar(snaps, inp):
    days = inp.days
    s = copy.deepcopy(snaps["non_review"])
    review = pd.Timestamp(s["next_review_date"])
    k = days.get_loc(review)
    for back, fires in ((1, True), (2, True), (3, False)):
        s["as_of"] = days[k - back].strftime("%Y-%m-%d")
        a = bt.state_change_alerts(None, s, "c", trading_days=days)
        assert bool(a) is fires, back
        if fires:
            assert _ptrs(a) == ["/next_review_date"] and f"{back} session(s) after" in a[0]["claim"]
            assert a[0]["value"] == s["next_review_date"]
    s["as_of"] = days[k - 1].strftime("%Y-%m-%d")
    assert bt.state_change_alerts(None, s, "c") == []                                  # no calendar: no count
    assert bt.state_change_alerts(None, s, "c", trading_days=[d.date() for d in days])  # dates work too
    assert bt.state_change_alerts(None, s, "c", trading_days=days[days < review]) == []  # review not in it
    assert bt.ALERT_SESSIONS == 2


def test_alerts_all_together_and_in_order(snaps, inp):
    a = bt.state_change_alerts(snaps["before_cross"], snaps["cross"], "snap_cross", trading_days=inp.days)
    assert _ptrs(a)[:3] == ["/breadth/value", "/bam_state/state", "/candidates"]
    assert all(x["claim"].startswith("Alert:") for x in a)


def test_prev_must_be_earlier(snaps):
    with pytest.raises(ValueError, match="not earlier"):
        bt.state_change_alerts(snaps["cross"], snaps["before_cross"], "c")
    with pytest.raises(ValueError, match="not earlier"):
        bt.state_change_alerts(snaps["cross"], snaps["cross"], "c")


# --- record ---------------------------------------------------------------------------------------------

def test_record_adds_findings_then_alerts(snaps, inp, store):
    ids = bt.record(store, RUN, snaps["cross"], "snap_cross", prev=snaps["before_cross"], trading_days=inp.days,
                    created_at=T0)
    rows = store.findings_for_run(RUN)
    want = (bt.snapshot_findings(snaps["cross"], "snap_cross")
            + bt.state_change_alerts(snaps["before_cross"], snaps["cross"], "snap_cross", trading_days=inp.days))
    assert ids == [r["id"] for r in rows] and len(ids) == len(want)
    assert [(r["claim"], r["value"], r["source_url"]) for r in rows] == [(w["claim"], w["value"], w["source_url"])
                                                                          for w in want]
    assert all(r["verifier_status"] == "pending" and r["agent"] == "bam_tracker" for r in rows)


def test_record_adds_nothing_on_a_bad_snapshot(snaps, store):
    s = copy.deepcopy(snaps["cross"])
    s["candidates"] = ["ZZZ"]
    with pytest.raises(ValueError):
        bt.record(store, RUN, s, "x")
    assert store.findings_for_run(RUN) == []
