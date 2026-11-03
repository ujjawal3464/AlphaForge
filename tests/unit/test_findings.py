"""Fast unit tests of the C2 findings store on a temporary SQLite file (no market data needed)."""
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone

import pytest

from bam.agents import findings as fs
from bam.agents.findings import FindingNotFoundError, FindingsStore, InvalidFindingError

T0 = datetime(2026, 11, 2, 13, 30, tzinfo=timezone.utc)   # 19:00 IST, the daily run time
RUN = "2026-11-02"


@pytest.fixture
def store(tmp_path):
    s = FindingsStore(tmp_path / "findings.db")
    s.start_run(RUN, started_at=T0)
    return s


def good(**over):
    kw = dict(run_id=RUN, agent="bam_tracker", subject_type="topic", subject="breadth",
              claim="Breadth is 46.2%, 3.8 points below the 50% gate", value="46.2", unit="%",
              source_url="runs/2026-11-02/snapshot.json", source_name="BAM engine", as_of="2026-11-02",
              created_at=T0)
    kw.update(over)
    return kw


# --- schema -------------------------------------------------------------------------------------------

def test_schema_creation_is_idempotent(tmp_path):
    p = tmp_path / "f.db"
    s1 = FindingsStore(p)
    s1.start_run(RUN, started_at=T0)
    fid = s1.add_finding(**good())
    s2 = FindingsStore(p)   # second open on an existing file: no error, nothing lost
    assert [f["id"] for f in s2.findings_for_run(RUN)] == [fid]
    with sqlite3.connect(p) as con:
        names = sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'trigger')"
                                                 " AND name NOT LIKE 'sqlite_%'"))
        cols = [r[1] for r in con.execute("PRAGMA table_info(findings)")]
        run_cols = [r[1] for r in con.execute("PRAGMA table_info(runs)")]
    con.close()
    assert names == ["findings", "findings_immutable", "findings_no_delete", "runs"]
    assert tuple(cols) == fs.FINDING_COLUMNS
    assert run_cols == ["run_id", "started_at", "finished_at", "status"]


def test_default_path_is_git_ignored_data_folder():
    assert fs.DEFAULT_PATH == fs.ROOT / "data" / "findings.db"


def test_roster_matches_architecture():
    assert fs.AGENTS == ("orchestrator", "bam_tracker", "portfolio", "fixed_income", "news", "fundamentals",
                         "macro", "verifier")


# --- add_finding validation ---------------------------------------------------------------------------

def test_valid_finding_round_trips(store):
    fid = store.add_finding(**good())
    f = store.get_finding(fid)
    assert f == {"id": fid, "run_id": RUN, "agent": "bam_tracker", "created_at": "2026-11-02T13:30:00+00:00",
                 "subject_type": "topic", "subject": "breadth",
                 "claim": "Breadth is 46.2%, 3.8 points below the 50% gate", "value": "46.2", "unit": "%",
                 "source_url": "runs/2026-11-02/snapshot.json", "source_name": "BAM engine", "as_of": "2026-11-02",
                 "verifier_status": "pending", "verifier_note": None}


@pytest.mark.parametrize("field", ["source_url", "source_name"])
@pytest.mark.parametrize("bad", [None, "", "   ", "\t\n"])
def test_rejects_missing_or_blank_source(store, field, bad):
    with pytest.raises(InvalidFindingError, match=field):
        store.add_finding(**good(**{field: bad}))


@pytest.mark.parametrize("bad", [None, "", "  "])
def test_rejects_missing_as_of(store, bad):
    with pytest.raises(InvalidFindingError, match="as_of is missing"):
        store.add_finding(**good(as_of=bad))


@pytest.mark.parametrize("bad", ["02-11-2026", "2026-13-01", "yesterday", 20261102, datetime(2026, 11, 2)])
def test_rejects_malformed_as_of(store, bad):
    with pytest.raises(InvalidFindingError, match="as_of"):
        store.add_finding(**good(as_of=bad))


def test_rejects_as_of_after_created_at(store):
    with pytest.raises(InvalidFindingError, match="future"):
        store.add_finding(**good(as_of="2026-11-03"))
    with pytest.raises(InvalidFindingError, match="future"):
        store.add_finding(**good(as_of=date(2027, 1, 1)))


def test_as_of_judged_on_ist_calendar_date(store):
    # 19:30 UTC on 2 Nov is 01:00 IST on 3 Nov: a 3 Nov as-of date is today in India, so it is accepted;
    # 4 Nov is still in the future.
    late = datetime(2026, 11, 2, 19, 30, tzinfo=timezone.utc)
    store.add_finding(**good(as_of="2026-11-03", created_at=late))
    with pytest.raises(InvalidFindingError, match="future"):
        store.add_finding(**good(as_of="2026-11-04", created_at=late))


def test_as_of_same_day_and_past_accepted(store):
    store.add_finding(**good(as_of=date(2026, 11, 2)))
    store.add_finding(**good(as_of="2025-03-31"))
    assert len(store.findings_for_run(RUN)) == 2


def test_naive_created_at_refused(store):
    with pytest.raises(InvalidFindingError, match="time zone"):
        store.add_finding(**good(created_at=datetime(2026, 11, 2, 13, 30)))


def test_created_at_stored_as_utc(store):
    ist = datetime(2026, 11, 2, 19, 0, tzinfo=fs.IST)
    fid = store.add_finding(**good(created_at=ist))
    assert store.get_finding(fid)["created_at"] == "2026-11-02T13:30:00+00:00"


def test_default_created_at_is_now_utc(store):
    before = datetime.now(timezone.utc).replace(microsecond=0)
    fid = store.add_finding(**good(created_at=None))
    got = datetime.fromisoformat(store.get_finding(fid)["created_at"])
    assert got.tzinfo is not None and got.utcoffset() == timedelta(0)
    assert before <= got <= datetime.now(timezone.utc)


@pytest.mark.parametrize("bad", ["Verifier", "BAM Tracker", "trader", "", None, "kite"])
def test_rejects_unknown_agent(store, bad):
    with pytest.raises(InvalidFindingError, match="unknown agent"):
        store.add_finding(**good(agent=bad))


@pytest.mark.parametrize("agent", fs.AGENTS)
def test_every_roster_agent_accepted(store, agent):
    store.add_finding(**good(agent=agent))


@pytest.mark.parametrize("bad", [None, "", "   "])
def test_rejects_empty_claim(store, bad):
    with pytest.raises(InvalidFindingError, match="claim is empty"):
        store.add_finding(**good(claim=bad))


@pytest.mark.parametrize("bad", [None, "", "  "])
def test_rejects_empty_subject(store, bad):
    with pytest.raises(InvalidFindingError, match="subject is empty"):
        store.add_finding(**good(subject=bad))


@pytest.mark.parametrize("bad", ["sector", "Stock", "", None])
def test_rejects_unknown_subject_type(store, bad):
    with pytest.raises(InvalidFindingError, match="subject_type"):
        store.add_finding(**good(subject_type=bad))


def test_rejects_unknown_run_and_closed_run(store):
    with pytest.raises(InvalidFindingError, match="start_run"):
        store.add_finding(**good(run_id="no-such-run"))
    store.finish_run(RUN, finished_at=T0 + timedelta(minutes=5))
    with pytest.raises(InvalidFindingError, match="completed"):
        store.add_finding(**good())


def test_value_and_unit_nullable_and_numbers_stored_as_text(store):
    a = store.add_finding(**good(value=None, unit=None))
    b = store.add_finding(**good(value=46.2))
    c = store.add_finding(**good(value=1250))
    assert store.get_finding(a)["value"] is None and store.get_finding(a)["unit"] is None
    assert store.get_finding(b)["value"] == "46.2" and store.get_finding(c)["value"] == "1250"


@pytest.mark.parametrize("bad", [True, float("nan"), float("inf"), [1], {"x": 1}])
def test_rejects_bad_value(store, bad):
    with pytest.raises(InvalidFindingError, match="value"):
        store.add_finding(**good(value=bad))


def test_failed_validation_inserts_nothing(store):
    with pytest.raises(InvalidFindingError):
        store.add_finding(**good(source_url=""))
    assert store.findings_for_run(RUN) == []


def test_unicode_claims(store):
    claim = "रिलायंस: Q2 नतीजे 14-Nov को — ₹ figures pending; 株価 ✓ 🚀"
    fid = store.add_finding(**good(subject_type="stock", subject="RELIANCE", claim=claim, unit="₹ crore",
                                   source_name="NSE कॉर्पोरेट घोषणाएँ"))
    f = store.get_finding(fid)
    assert f["claim"] == claim and f["unit"] == "₹ crore" and f["source_name"] == "NSE कॉर्पोरेट घोषणाएँ"
    section = store.to_snapshot_section(RUN)
    assert json.loads(json.dumps(section, ensure_ascii=False))["by_agent"]["bam_tracker"][0]["claim"] == claim


# --- runs ---------------------------------------------------------------------------------------------

def test_run_lifecycle(store):
    assert store.get_run(RUN) == {"run_id": RUN, "started_at": "2026-11-02T13:30:00+00:00", "finished_at": None,
                                  "status": "running"}
    with pytest.raises(InvalidFindingError, match="already exists"):
        store.start_run(RUN)
    with pytest.raises(InvalidFindingError, match="status"):
        store.finish_run(RUN, status="running")
    store.finish_run(RUN, status="failed", finished_at=T0 + timedelta(hours=1))
    assert store.get_run(RUN)["status"] == "failed"
    assert store.get_run(RUN)["finished_at"] == "2026-11-02T14:30:00+00:00"
    with pytest.raises(InvalidFindingError, match="already failed"):
        store.finish_run(RUN)
    with pytest.raises(FindingNotFoundError):
        store.finish_run("nope")
    with pytest.raises(FindingNotFoundError):
        store.get_run("nope")


# --- queries ------------------------------------------------------------------------------------------

def test_query_helpers(store):
    store.start_run("r2", started_at=T0 + timedelta(days=1))
    a = store.add_finding(**good(subject_type="stock", subject="TCS", claim="Results on 9 Oct"))
    b = store.add_finding(**good(claim="Breadth 46%"))
    c = store.add_finding(**good(run_id="r2", subject_type="stock", subject=" TCS ", claim="Results declared",
                                 created_at=T0 + timedelta(days=1)))
    assert [f["id"] for f in store.findings_for_run(RUN)] == [a, b]
    assert [f["id"] for f in store.findings_for_run("r2")] == [c]
    assert [f["id"] for f in store.findings_about("TCS")] == [a, c]   # subject trimmed on insert and query
    assert store.findings_for_run("unknown") == [] and store.findings_about("INFY") == []
    store.set_verifier_status(a, "verified", agent="verifier")
    assert [f["id"] for f in store.pending_for_verifier(RUN)] == [b]
    assert [f["id"] for f in store.pending_for_verifier("r2")] == [c]
    with pytest.raises(FindingNotFoundError):
        store.get_finding(999)


# --- append-only --------------------------------------------------------------------------------------

def test_no_update_or_delete_api():
    public = {n for n in dir(FindingsStore) if not n.startswith("_")}
    assert public == {"add_finding", "findings_about", "findings_for_run", "finish_run", "get_finding", "get_run",
                      "pending_for_verifier", "set_verifier_status", "start_run", "to_snapshot_section"}
    for word in ("update", "delete", "remove", "edit", "replace", "drop", "purge", "clear"):
        assert not [n for n in public if word in n]


@pytest.mark.parametrize("column, new", [("claim", "changed"), ("value", "99"), ("unit", "bps"),
                                         ("source_url", "https://x"), ("source_name", "X"), ("as_of", "2026-01-01"),
                                         ("agent", "macro"), ("subject", "OTHER"), ("created_at", "2020"),
                                         ("run_id", "r2"), ("subject_type", "stock"), ("value", None)])
def test_schema_blocks_direct_update_of_content(store, column, new):
    store.start_run("r2", started_at=T0)   # so a run_id change can't fail on the foreign key instead
    fid = store.add_finding(**good())
    before = store.get_finding(fid)
    with sqlite3.connect(store.path) as con, pytest.raises(sqlite3.IntegrityError, match="append-only"):
        con.execute(f"UPDATE findings SET {column} = ? WHERE id = ?", (new, fid))
    con.close()
    assert store.get_finding(fid) == before


def test_schema_blocks_direct_delete(store):
    fid = store.add_finding(**good())
    with sqlite3.connect(store.path) as con, pytest.raises(sqlite3.IntegrityError, match="append-only"):
        con.execute("DELETE FROM findings WHERE id = ?", (fid,))
    con.close()
    assert store.get_finding(fid)["id"] == fid


# --- verifier -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("agent", [a for a in fs.AGENTS if a != "verifier"] + ["Verifier", ""])
def test_only_verifier_may_set_status(store, agent):
    fid = store.add_finding(**good())
    with pytest.raises(InvalidFindingError, match="only the 'verifier'"):
        store.set_verifier_status(fid, "verified", agent=agent)
    assert store.get_finding(fid)["verifier_status"] == "pending"


def test_agent_is_keyword_only(store):
    fid = store.add_finding(**good())
    with pytest.raises(TypeError):
        store.set_verifier_status(fid, "verified", None, "verifier")
    with pytest.raises(TypeError):
        store.set_verifier_status(fid, "verified")


@pytest.mark.parametrize("bad", ["pending", "ok", "VERIFIED", ""])
def test_status_must_be_verified_or_rejected(store, bad):
    fid = store.add_finding(**good())
    with pytest.raises(InvalidFindingError, match="verifier status"):
        store.set_verifier_status(fid, bad, agent="verifier")


def test_verify_then_flip_needs_note(store):
    fid = store.add_finding(**good())
    store.set_verifier_status(fid, "verified", agent="verifier")
    assert store.get_finding(fid)["verifier_status"] == "verified"
    for blank in (None, "", "   "):
        with pytest.raises(InvalidFindingError, match="needs a note"):
            store.set_verifier_status(fid, "rejected", blank, agent="verifier")
    assert store.get_finding(fid)["verifier_status"] == "verified"
    store.set_verifier_status(fid, "rejected", "NSE file shows 45.9%, not 46.2%", agent="verifier")
    f = store.get_finding(fid)
    assert (f["verifier_status"], f["verifier_note"]) == ("rejected", "NSE file shows 45.9%, not 46.2%")


def test_reject_then_verify_needs_note(store):
    fid = store.add_finding(**good())
    store.set_verifier_status(fid, "rejected", "source page 404", agent="verifier")
    with pytest.raises(InvalidFindingError, match="needs a note"):
        store.set_verifier_status(fid, "verified", agent="verifier")
    store.set_verifier_status(fid, "verified", "source restored, figure matches", agent="verifier")
    assert store.get_finding(fid)["verifier_status"] == "verified"


def test_same_state_again_is_allowed_and_keeps_note(store):
    fid = store.add_finding(**good())
    store.set_verifier_status(fid, "rejected", "first reason", agent="verifier")
    store.set_verifier_status(fid, "rejected", agent="verifier")
    assert store.get_finding(fid)["verifier_note"] == "first reason"
    store.set_verifier_status(fid, "rejected", "second reason", agent="verifier")
    assert store.get_finding(fid)["verifier_note"] == "second reason"


def test_verifier_unknown_finding(store):
    with pytest.raises(FindingNotFoundError):
        store.set_verifier_status(42, "verified", agent="verifier")


# --- snapshot section ---------------------------------------------------------------------------------

def test_snapshot_section_shape_is_stable(store):
    n1 = store.add_finding(**good(agent="news", subject_type="stock", subject="INFY", claim="Board meeting 16 Oct",
                                  value=None, unit=None, source_url="https://www.nseindia.com/x",
                                  source_name="NSE announcements", as_of="2026-10-31"))
    b1 = store.add_finding(**good())
    n2 = store.add_finding(**good(agent="news", claim="SEBI order", source_name="SEBI"))
    store.start_run("other", started_at=T0)
    store.add_finding(**good(run_id="other", agent="macro"))   # another run: must not appear
    store.set_verifier_status(n1, "verified", agent="verifier")
    store.set_verifier_status(n2, "rejected", "no such order on sebi.gov.in", agent="verifier")

    s = store.to_snapshot_section(RUN)
    assert list(s) == ["by_agent", "counts", "run"]
    assert list(s["by_agent"]) == ["bam_tracker", "news"]
    assert [f["id"] for f in s["by_agent"]["news"]] == [n1, n2]
    assert s["counts"] == {"pending": 1, "rejected": 1, "verified": 1}
    assert list(s["counts"]) == ["pending", "rejected", "verified"]
    assert s["run"] == {"finished_at": None, "run_id": RUN, "started_at": "2026-11-02T13:30:00+00:00",
                        "status": "running"}
    keys = sorted(c for c in fs.FINDING_COLUMNS if c != "run_id")
    for fl in s["by_agent"].values():
        for f in fl:
            assert list(f) == keys
    assert s["by_agent"]["bam_tracker"][0] == {
        "agent": "bam_tracker", "as_of": "2026-11-02", "claim": "Breadth is 46.2%, 3.8 points below the 50% gate",
        "created_at": "2026-11-02T13:30:00+00:00", "id": b1, "source_name": "BAM engine",
        "source_url": "runs/2026-11-02/snapshot.json", "subject": "breadth", "subject_type": "topic", "unit": "%",
        "value": "46.2", "verifier_note": None, "verifier_status": "pending"}
    # JSON-ready and deterministic: same text with or without sort_keys, and on a second call
    assert json.dumps(s) == json.dumps(s, sort_keys=True) == json.dumps(store.to_snapshot_section(RUN))


def test_snapshot_section_empty_run_and_unknown_run(store):
    assert store.to_snapshot_section(RUN) == {"by_agent": {}, "counts": {"pending": 0, "rejected": 0, "verified": 0},
                                              "run": store.get_run(RUN)}
    with pytest.raises(FindingNotFoundError):
        store.to_snapshot_section("nope")
