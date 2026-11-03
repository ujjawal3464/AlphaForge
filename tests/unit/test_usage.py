"""Fast unit tests of the C6 agent usage log on a temporary SQLite file (no market data, no SDK needed)."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from bam.agents import findings as fs
from bam.agents import usage as us
from bam.agents.findings import AGENTS, FindingsStore
from bam.agents.usage import InvalidUsageError, UsageLog, from_sdk_result

T0 = datetime(2026, 11, 2, 13, 30, tzinfo=timezone.utc)   # 19:00 IST, the daily run time
IST = timezone(timedelta(hours=5, minutes=30))
RUN = "2026-11-02"
MODEL = "model-a"


@pytest.fixture
def log(tmp_path):
    return UsageLog(tmp_path / "findings.db")


def good(**over):
    kw = dict(run_id=RUN, agent="bam_tracker", model=MODEL, started_at=T0, finished_at=T0 + timedelta(seconds=40),
              input_tokens=1200, output_tokens=300, cache_read_tokens=5000, cache_creation_tokens=800,
              num_turns=3, cost_usd=0.0125)
    kw.update(over)
    return kw


def sdk_dict(**over):
    d = {"usage": {"input_tokens": 10, "output_tokens": 20, "cache_read_input_tokens": 30,
                   "cache_creation_input_tokens": 40},
         "total_cost_usd": 0.5, "num_turns": 2}
    d.update(over)
    return d


def _names(path):
    with sqlite3.connect(path) as con:
        out = sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
    con.close()
    return out


def _sql(path, table):
    with sqlite3.connect(path) as con:
        out = sorted(r[0] for r in con.execute("SELECT sql FROM sqlite_master WHERE tbl_name = ? AND sql IS NOT NULL",
                                               (table,)))
    con.close()
    return out


# --- schema -------------------------------------------------------------------------------------------

USAGE_OBJECTS = ["agent_usage", "agent_usage_no_delete", "agent_usage_no_update", "agent_usage_run",
                 "agent_usage_started"]
FINDINGS_OBJECTS = ["findings", "findings_immutable", "findings_no_delete", "findings_run", "findings_subject",
                    "runs"]


def test_default_path_is_the_findings_db():
    assert us.DEFAULT_PATH == fs.DEFAULT_PATH == fs.ROOT / "data" / "findings.db"


def test_schema_creation_is_idempotent(tmp_path):
    p = tmp_path / "f.db"
    rid = UsageLog(p).record(**good())
    UsageLog(p)   # second open on an existing file: no error, nothing lost
    assert [r["id"] for r in UsageLog(p).usage_for_run(RUN)] == [rid]
    assert _names(p) == USAGE_OBJECTS
    with sqlite3.connect(p) as con:
        cols = tuple(r[1] for r in con.execute("PRAGMA table_info(agent_usage)"))
    con.close()
    assert cols == us.USAGE_COLUMNS


@pytest.mark.parametrize("findings_first", [True, False])
def test_schema_coexists_with_findings_store(tmp_path, findings_first):
    p = tmp_path / "f.db"
    if findings_first:
        fstore = FindingsStore(p)
        UsageLog(p)
    else:
        UsageLog(p)
        fstore = FindingsStore(p)
    fstore.start_run(RUN, started_at=T0)
    fid = fstore.add_finding(run_id=RUN, agent="bam_tracker", subject_type="topic", subject="BAM", claim="c",
                             source_url="runs/x/snapshot.json#", source_name="bam snapshot", as_of="2026-11-02",
                             created_at=T0)
    findings_sql = _sql(p, "findings") + _sql(p, "runs")
    log = UsageLog(p)   # reopen both, in turn, several times
    FindingsStore(p)
    UsageLog(p)
    rid = log.record(**good())
    assert _names(p) == sorted(USAGE_OBJECTS + FINDINGS_OBJECTS)
    assert _sql(p, "findings") + _sql(p, "runs") == findings_sql   # findings schema untouched
    assert [f["id"] for f in fstore.findings_for_run(RUN)] == [fid]
    assert [r["id"] for r in log.usage_for_run(RUN)] == [rid]


def test_usage_schema_does_not_name_findings_tables():
    sql = us.SCHEMA.lower()
    assert "findings" not in sql and " runs" not in sql and "drop" not in sql


# --- record and validation ----------------------------------------------------------------------------

def test_record_round_trip(log):
    rid = log.record(**good(started_at=T0.astimezone(IST), finished_at=(T0 + timedelta(seconds=40)).astimezone(IST)))
    [row] = log.usage_for_run(RUN)
    assert tuple(row) == us.USAGE_COLUMNS
    assert row == {"id": rid, "run_id": RUN, "agent": "bam_tracker", "model": MODEL,
                   "started_at": "2026-11-02T13:30:00.000000+00:00",
                   "finished_at": "2026-11-02T13:30:40.000000+00:00",
                   "input_tokens": 1200, "output_tokens": 300, "cache_read_tokens": 5000,
                   "cache_creation_tokens": 800, "cost_usd": 0.0125, "num_turns": 3, "status": "ok", "error": None}


def test_record_error_row_and_null_cost(log):
    log.record(**good(status="error", error="  timed out  ", cost_usd=None))
    [row] = log.usage_for_run(RUN)
    assert (row["status"], row["error"], row["cost_usd"]) == ("error", "timed out", None)


def test_every_roster_agent_is_accepted(log):
    for a in AGENTS:
        log.record(**good(agent=a))
    assert [r["agent"] for r in log.usage_for_run(RUN)] == list(AGENTS)


def test_equal_start_and_finish_is_allowed(log):
    log.record(**good(finished_at=T0))


@pytest.mark.parametrize("agent", ["Orchestrator", "trader", "", None, " bam_tracker"])
def test_unknown_agent_is_refused(log, agent):
    with pytest.raises(InvalidUsageError, match="unknown agent"):
        log.record(**good(agent=agent))


@pytest.mark.parametrize("field", us.TOKEN_FIELDS + ("num_turns",))
def test_negative_counts_are_refused(log, field):
    with pytest.raises(InvalidUsageError, match="can't be negative"):
        log.record(**good(**{field: -1}))


@pytest.mark.parametrize("field", us.TOKEN_FIELDS + ("num_turns",))
@pytest.mark.parametrize("bad", [1.5, "10", None, True])
def test_non_integer_counts_are_refused(log, field, bad):
    with pytest.raises(InvalidUsageError, match="must be an integer"):
        log.record(**good(**{field: bad}))


@pytest.mark.parametrize("field", ["started_at", "finished_at"])
def test_naive_datetime_is_refused(log, field):
    with pytest.raises(InvalidUsageError, match="no time zone"):
        log.record(**good(**{field: datetime(2026, 11, 2, 13, 30, 20)}))


@pytest.mark.parametrize("field", ["started_at", "finished_at"])
def test_non_datetime_is_refused(log, field):
    with pytest.raises(InvalidUsageError, match="must be a datetime"):
        log.record(**good(**{field: "2026-11-02T13:30:00+00:00"}))


def test_finish_before_start_is_refused(log):
    with pytest.raises(InvalidUsageError, match="before started_at"):
        log.record(**good(finished_at=T0 - timedelta(microseconds=1)))


def test_finish_before_start_across_time_zones_is_refused(log):
    # 18:59:59 IST is before 13:30 UTC (19:00 IST) even though the wall-clock hour is larger
    with pytest.raises(InvalidUsageError, match="before started_at"):
        log.record(**good(finished_at=datetime(2026, 11, 2, 18, 59, 59, tzinfo=IST)))


@pytest.mark.parametrize("cost", [-0.01, float("nan"), float("inf"), "0.1", True])
def test_bad_cost_is_refused(log, cost):
    with pytest.raises(InvalidUsageError, match="cost_usd"):
        log.record(**good(cost_usd=cost))


@pytest.mark.parametrize("over, msg", [
    (dict(run_id=""), "run_id is empty"),
    (dict(run_id="   "), "run_id is empty"),
    (dict(model=""), "model is empty"),
    (dict(model=None), "model is empty"),
    (dict(status="failed"), "is not 'ok' or 'error'"),
    (dict(status="error"), "no error text"),
    (dict(status="error", error="   "), "no error text"),
    (dict(error="boom"), "status is 'ok' but"),
    (dict(error=42), "error must be text"),
])
def test_other_rules(log, over, msg):
    with pytest.raises(InvalidUsageError, match=msg):
        log.record(**good(**over))


def test_refused_row_inserts_nothing(log):
    with pytest.raises(InvalidUsageError):
        log.record(**good(input_tokens=-5))
    assert log.usage_for_run(RUN) == []


def test_schema_checks_back_the_rules(log):
    """Raw inserts that skip ``record`` still hit the table's CHECK constraints."""
    cols = ", ".join(us.USAGE_COLUMNS[1:])
    base = [RUN, "bam_tracker", MODEL, "2026-11-02T13:30:00.000000+00:00", "2026-11-02T13:31:00.000000+00:00",
            1, 1, 1, 1, None, 1, "ok", None]
    for i, bad in [(1, "trader"), (4, "2026-11-02T13:29:00.000000+00:00"), (5, -1), (9, -1.0), (10, -1),
                   (11, "failed")]:
        vals = list(base)
        vals[i] = bad
        with sqlite3.connect(log.path) as con, pytest.raises(sqlite3.IntegrityError):
            con.execute(f"INSERT INTO agent_usage ({cols}) VALUES ({', '.join('?' * len(vals))})", vals)
        con.close()


# --- append-only --------------------------------------------------------------------------------------

def test_no_update_or_delete_api():
    public = sorted(n for n in dir(UsageLog) if not n.startswith("_"))
    assert public == ["record", "summary_by_agent", "to_snapshot_section", "usage_for_run"]
    for n in public:
        for word in ("update", "delete", "remove", "edit", "replace", "drop", "purge", "clear", "set"):
            assert word not in n


@pytest.mark.parametrize("col", us.USAGE_COLUMNS)
def test_raw_update_is_blocked(log, col):
    rid = log.record(**good())
    with sqlite3.connect(log.path) as con, pytest.raises(sqlite3.IntegrityError, match="append-only"):
        con.execute(f"UPDATE agent_usage SET {col} = {col} WHERE id = ?", (rid,))
    con.close()


def test_raw_delete_is_blocked(log):
    log.record(**good())
    with sqlite3.connect(log.path) as con, pytest.raises(sqlite3.IntegrityError, match="append-only"):
        con.execute("DELETE FROM agent_usage")
    con.close()
    assert len(log.usage_for_run(RUN)) == 1


# --- from_sdk_result ----------------------------------------------------------------------------------

EXPECTED = {"input_tokens": 10, "output_tokens": 20, "cache_read_tokens": 30, "cache_creation_tokens": 40,
            "cost_usd": 0.5, "num_turns": 2}


def test_maps_a_dict():
    assert from_sdk_result(sdk_dict()) == EXPECTED


def test_maps_an_object_with_dict_usage():
    # The SDK's ResultMessage is a dataclass whose ``usage`` is a plain dict.
    d = sdk_dict()
    obj = SimpleNamespace(usage=d["usage"], total_cost_usd=0.5, num_turns=2, subtype="success", is_error=False)
    assert from_sdk_result(obj) == EXPECTED


def test_maps_an_object_with_object_usage():
    obj = SimpleNamespace(usage=SimpleNamespace(**sdk_dict()["usage"]), total_cost_usd=0.5, num_turns=2)
    assert from_sdk_result(obj) == EXPECTED


def test_extra_fields_are_ignored():
    d = sdk_dict(model_usage={"x": 1}, result="text")
    d["usage"]["server_tool_use"] = {"web_search_requests": 1}
    assert from_sdk_result(d) == EXPECTED


@pytest.mark.parametrize("cost_over", [{"total_cost_usd": None}, "drop"])
def test_unreported_cost_is_none_not_estimated(cost_over):
    d = sdk_dict()
    if cost_over == "drop":
        del d["total_cost_usd"]
    else:
        d.update(cost_over)
    assert from_sdk_result(d) == {**EXPECTED, "cost_usd": None}


def test_zero_cost_is_kept_as_zero():
    assert from_sdk_result(sdk_dict(total_cost_usd=0))["cost_usd"] == 0.0


@pytest.mark.parametrize("key", list(us.SDK_TOKEN_KEYS.values()))
def test_missing_token_field_is_an_error(key):
    d = sdk_dict()
    del d["usage"][key]
    with pytest.raises(InvalidUsageError, match=f"no {key}"):
        from_sdk_result(d)
    obj = SimpleNamespace(usage=SimpleNamespace(**d["usage"]), total_cost_usd=0.5, num_turns=2)
    with pytest.raises(InvalidUsageError, match=f"no {key}"):
        from_sdk_result(obj)


@pytest.mark.parametrize("key", list(us.SDK_TOKEN_KEYS.values()))
def test_none_token_field_is_an_error(key):
    d = sdk_dict()
    d["usage"][key] = None
    with pytest.raises(InvalidUsageError, match="is None"):
        from_sdk_result(d)


@pytest.mark.parametrize("bad", [-1, 1.0, "5"])
def test_bad_token_value_is_an_error(bad):
    d = sdk_dict()
    d["usage"]["output_tokens"] = bad
    with pytest.raises(InvalidUsageError):
        from_sdk_result(d)


def test_missing_or_none_usage_is_an_error():
    d = sdk_dict()
    del d["usage"]
    with pytest.raises(InvalidUsageError, match="no usage"):
        from_sdk_result(d)
    with pytest.raises(InvalidUsageError, match="no usage"):
        from_sdk_result(SimpleNamespace(total_cost_usd=0.5, num_turns=2))
    with pytest.raises(InvalidUsageError, match="usage is None"):
        from_sdk_result(sdk_dict(usage=None))


def test_missing_or_none_num_turns_is_an_error():
    d = sdk_dict()
    del d["num_turns"]
    with pytest.raises(InvalidUsageError, match="no num_turns"):
        from_sdk_result(d)
    with pytest.raises(InvalidUsageError, match="num_turns is None"):
        from_sdk_result(sdk_dict(num_turns=None))


def test_bad_reported_cost_is_an_error():
    with pytest.raises(InvalidUsageError, match="cost_usd"):
        from_sdk_result(sdk_dict(total_cost_usd=-1))


def test_mapping_feeds_record(log):
    log.record(run_id=RUN, agent="news", model=MODEL, started_at=T0, finished_at=T0, **from_sdk_result(sdk_dict()))
    [row] = log.usage_for_run(RUN)
    assert {k: row[k] for k in EXPECTED} == EXPECTED


# --- summaries ----------------------------------------------------------------------------------------

def _fill(log):
    """Three runs on three days; two models; one error row; one row with no reported cost."""
    day = timedelta(days=1)
    log.record(**good(run_id="r1", agent="bam_tracker", input_tokens=100, output_tokens=10, cache_read_tokens=0,
                      cache_creation_tokens=0, num_turns=1, cost_usd=0.25))
    log.record(**good(run_id="r1", agent="news", model="model-b", input_tokens=200, output_tokens=20,
                      cache_read_tokens=5, cache_creation_tokens=1, num_turns=2, cost_usd=None))
    log.record(**good(run_id="r2", agent="bam_tracker", started_at=T0 + day, finished_at=T0 + day,
                      input_tokens=300, output_tokens=30, cache_read_tokens=7, cache_creation_tokens=3,
                      num_turns=3, cost_usd=0.5))
    log.record(**good(run_id="r2", agent="bam_tracker", model="model-b", started_at=T0 + day,
                      finished_at=T0 + day, input_tokens=1, output_tokens=0, cache_read_tokens=0,
                      cache_creation_tokens=0, num_turns=0, cost_usd=0.0, status="error", error="api error"))
    log.record(**good(run_id="r3", agent="news", model="model-b", started_at=T0 + 2 * day,
                      finished_at=T0 + 2 * day, input_tokens=400, output_tokens=40, cache_read_tokens=9,
                      cache_creation_tokens=2, num_turns=4, cost_usd=0.125))


def test_usage_for_run_is_in_id_order(log):
    _fill(log)
    rows = log.usage_for_run("r2")
    assert [r["input_tokens"] for r in rows] == [300, 1]
    assert rows[0]["id"] < rows[1]["id"]
    assert log.usage_for_run("nope") == []


def test_summary_by_agent_over_all_runs(log):
    _fill(log)
    s = log.summary_by_agent()
    assert [(r["agent"], r["model"]) for r in s] == [("bam_tracker", "model-a"), ("bam_tracker", "model-b"),
                                                    ("news", "model-b")]
    a, b, n = s
    assert a == {"agent": "bam_tracker", "model": "model-a", "cache_creation_tokens": 3, "cache_read_tokens": 7,
                 "cost_unreported": 0, "cost_usd": 0.75, "errors": 0, "input_tokens": 400, "invocations": 2,
                 "num_turns": 4, "ok": 2, "output_tokens": 40}
    assert (b["invocations"], b["ok"], b["errors"], b["cost_usd"]) == (1, 0, 1, 0.0)
    assert (n["invocations"], n["input_tokens"], n["cache_read_tokens"], n["cost_usd"], n["cost_unreported"]) == \
        (2, 600, 14, 0.125, 1)


def test_summary_by_agent_time_window(log):
    _fill(log)
    day = timedelta(days=1)
    only_r2 = log.summary_by_agent(since=T0 + day, until=T0 + 2 * day)   # since inclusive, until exclusive
    assert [(r["agent"], r["model"], r["invocations"]) for r in only_r2] == [("bam_tracker", "model-a", 1),
                                                                             ("bam_tracker", "model-b", 1)]
    from_r2 = log.summary_by_agent(since=(T0 + day).astimezone(IST))
    assert sum(r["invocations"] for r in from_r2) == 3
    before_r2 = log.summary_by_agent(until=T0 + day)
    assert sum(r["invocations"] for r in before_r2) == 2
    assert log.summary_by_agent(since=T0 + 10 * day) == []


def test_summary_bounds_must_be_aware(log):
    with pytest.raises(InvalidUsageError, match="no time zone"):
        log.summary_by_agent(since=datetime(2026, 11, 2))
    with pytest.raises(InvalidUsageError, match="no time zone"):
        log.summary_by_agent(until=datetime(2026, 11, 2))


def test_cost_is_none_when_no_row_reported_one(log):
    log.record(**good(cost_usd=None))
    log.record(**good(cost_usd=None))
    [s] = log.summary_by_agent()
    assert (s["cost_usd"], s["cost_unreported"]) == (None, 2)


# --- snapshot section ---------------------------------------------------------------------------------

def test_snapshot_section_contents(log):
    _fill(log)
    sec = log.to_snapshot_section("r2")
    assert sec == {
        "by_agent": {"bam_tracker": {"cache_creation_tokens": 3, "cache_read_tokens": 7, "cost_unreported": 0,
                                     "cost_usd": 0.5, "errors": 1, "input_tokens": 301, "invocations": 2,
                                     "models": ["model-a", "model-b"], "num_turns": 3, "ok": 1,
                                     "output_tokens": 30}},
        "run_id": "r2",
        "total": {"cache_creation_tokens": 3, "cache_read_tokens": 7, "cost_unreported": 0, "cost_usd": 0.5,
                  "errors": 1, "input_tokens": 301, "invocations": 2, "num_turns": 3, "ok": 1,
                  "output_tokens": 30}}


def test_snapshot_section_run_total_sums_agents(log):
    _fill(log)
    sec = log.to_snapshot_section("r1")
    assert list(sec["by_agent"]) == ["bam_tracker", "news"]
    for f in us.TOKEN_FIELDS + ("invocations", "num_turns", "ok", "errors", "cost_unreported"):
        assert sec["total"][f] == sum(a[f] for a in sec["by_agent"].values())
    assert sec["total"]["cost_usd"] == 0.25 and sec["total"]["cost_unreported"] == 1


def test_snapshot_section_is_stable_and_sorted(log, tmp_path):
    _fill(log)
    first = json.dumps(log.to_snapshot_section("r1"))
    assert json.dumps(log.to_snapshot_section("r1")) == first
    assert json.dumps(UsageLog(log.path).to_snapshot_section("r1")) == first
    assert json.dumps(json.loads(first), sort_keys=True) == first   # every level has sorted keys
    # Insertion order doesn't matter: the same rows written in reverse give the same section.
    other = UsageLog(tmp_path / "other.db")
    for row in reversed(log.usage_for_run("r1")):
        kw = {k: row[k] for k in us.USAGE_COLUMNS if k not in ("id", "started_at", "finished_at")}
        other.record(started_at=datetime.fromisoformat(row["started_at"]),
                     finished_at=datetime.fromisoformat(row["finished_at"]), **kw)
    assert json.dumps(other.to_snapshot_section("r1")) == first


def test_snapshot_section_of_empty_run(log):
    sec = log.to_snapshot_section("none")
    assert sec["by_agent"] == {} and sec["run_id"] == "none"
    assert sec["total"] == {"cache_creation_tokens": 0, "cache_read_tokens": 0, "cost_unreported": 0,
                            "cost_usd": None, "errors": 0, "input_tokens": 0, "invocations": 0, "num_turns": 0,
                            "ok": 0, "output_tokens": 0}
