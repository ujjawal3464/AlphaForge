"""C3 bam-data tool functions (src/bam/agents/bam_data.py) on synthetic snapshot folders (no real data needed)."""
import hashlib
import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lookahead"))
from _lookahead_market import make_inputs  # noqa: E402

from bam import cli  # noqa: E402
from bam import legacy_repro as lr  # noqa: E402
from bam.agents import bam_data as bd  # noqa: E402
from bam.agents.findings import FindingsStore  # noqa: E402
from bam.agents.sources import SNAPSHOT_SOURCE_NAME, canonical_value, resolve_pointer, snapshot_source_url  # noqa: E402
from bam.analytics import lookahead as la  # noqa: E402
from bam.signals.select import FIRST_REVIEW  # noqa: E402

UTC = timezone.utc


@pytest.fixture(scope="module")
def inp():
    return make_inputs()


@pytest.fixture(scope="module")
def dates(inp):
    """Three review dates and one non-review date, as YYYY-MM-DD."""
    log = la.build_from_inputs(inp, FIRST_REVIEW).signals
    reviews = [d.strftime("%Y-%m-%d") for d in log.signal_date.iloc[[2, 5, 8]]]
    other = next(d for d in inp.days[inp.days >= FIRST_REVIEW] if d not in set(log.signal_date))
    return reviews + [other.strftime("%Y-%m-%d")]


@pytest.fixture
def root(tmp_path, inp, monkeypatch):
    """A fake project root whose snapshot inputs hash-match, as in tests/unit/test_snapshot.py."""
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
    return tmp_path


def _snap(root, run_id, as_of):
    """A real B1 snapshot folder, written by the CLI."""
    return cli.snapshot(run_id, as_of, root=root, raw_dir=root / "data" / "raw" / "legacy", data_version="v2")


def _tree(root: Path) -> dict:
    """Every file and folder under root, with a SHA-256 for files: the read-only check."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for n in dirnames:
            out[Path(dirpath, n).relative_to(root).as_posix() + "/"] = "dir"
        for n in filenames:
            p = Path(dirpath, n)
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


# --- envelope -------------------------------------------------------------------------------------------

def test_sourced_envelope():
    e = bd.sourced("t", {"x": 1}, " bam snapshot ", "runs/a/snapshot.json#", date(2026, 10, 15), ["c1"])
    assert tuple(e) == bd.ENVELOPE_KEYS
    assert e == {"tool": "t", "ok": True, "data": {"x": 1}, "source_name": "bam snapshot",
                 "source_url": "runs/a/snapshot.json#", "as_of": "2026-10-15", "caveats": ["c1"], "error": None}
    assert bd.sourced("t", 1, "s", "u", "2026-10-15", "one caveat")["caveats"] == ["one caveat"]
    json.dumps(e)


@pytest.mark.parametrize("name,url", [("", "u"), ("  ", "u"), (None, "u"), ("s", ""), ("s", " "), ("s", None)])
def test_sourced_refuses_a_blank_source(name, url):
    with pytest.raises(bd.EnvelopeError, match="source"):
        bd.sourced("t", 1, name, url, "2026-10-15")


@pytest.mark.parametrize("as_of", [None, "", "  ", "15-10-2026", "2026-13-01", 20261015,
                                   datetime(2026, 10, 15, tzinfo=UTC)])
def test_sourced_refuses_a_missing_or_bad_as_of(as_of):
    with pytest.raises(bd.EnvelopeError, match="as_of"):
        bd.sourced("t", 1, "s", "u", as_of)


def test_no_data_envelope():
    e = bd.no_data("t", " file missing ")
    assert tuple(e) == bd.ENVELOPE_KEYS
    assert e == {"tool": "t", "ok": False, "data": None, "source_name": None, "source_url": None, "as_of": None,
                 "caveats": [], "error": "file missing"}
    with pytest.raises(bd.EnvelopeError):
        bd.no_data("t", "")
    with pytest.raises(bd.EnvelopeError):
        bd.no_data("", "why")


def test_registry():
    assert bd.TOOLS == {"list_snapshots": bd.list_snapshots, "get_bam_status": bd.get_bam_status,
                        "get_snapshot_value": bd.get_snapshot_value, "get_findings": bd.get_findings}


# --- list_snapshots and folder problems -----------------------------------------------------------------

def test_list_snapshots_sorted_by_as_of_then_run_id(root, dates):
    late, early = dates[2], dates[0]
    _snap(root, "zz_early", early)
    _snap(root, "b_late", late)
    _snap(root, "a_late", late)
    e = bd.list_snapshots(root)
    assert e["ok"] and e["caveats"] == [] and e["as_of"] == late and e["source_name"] == SNAPSHOT_SOURCE_NAME
    assert [(r["run_id"], r["as_of"]) for r in e["data"]] == [("zz_early", early), ("a_late", late), ("b_late", late)]
    assert all(r["data_version"] == "v2" and r["git_commit"] == lr.git_state()["commit"] for r in e["data"])
    assert set(e["data"][0]) == {"run_id", "as_of", "data_version", "git_commit"}


def test_no_runs_folder_or_no_snapshots_is_no_data(root):
    for f in (bd.list_snapshots, bd.get_bam_status):
        e = f(root=root)
        assert e["ok"] is False and e["data"] is None and "no hash-checked snapshots" in e["error"]
    (root / "runs" / "backtest_run").mkdir(parents=True)
    (root / "runs" / "backtest_run" / "result.json").write_text("{}")
    assert bd.list_snapshots(root)["ok"] is False


def test_problem_folders_are_skipped_and_named(root, dates):
    _snap(root, "good", dates[0])
    for name in ("no_manifest", "tampered", "bad_manifest", "not_listed"):
        _snap(root, name, dates[1])
    (root / "runs" / "no_manifest" / "manifest.json").unlink()
    p = root / "runs" / "tampered" / "snapshot.json"
    p.write_text(p.read_text(encoding="utf-8").replace('"is_review_date": true', '"is_review_date": false'),
                 encoding="utf-8")
    (root / "runs" / "bad_manifest" / "manifest.json").write_text("{not json", encoding="utf-8")
    m = root / "runs" / "not_listed" / "manifest.json"
    man = json.loads(m.read_text(encoding="utf-8"))
    man["outputs"] = [o for o in man["outputs"] if o["path"] != "snapshot.json"]
    m.write_text(json.dumps(man), encoding="utf-8")
    # Extra folders that aren't snapshots are passed over silently.
    (root / "runs" / "backtest_run").mkdir()
    (root / "runs" / "backtest_run" / "result.json").write_text("{}")
    (root / "runs" / ".pytest_tmp").mkdir()
    (root / "runs" / "stray.txt").write_text("x")
    # An extra file in a snapshot folder doesn't matter.
    (root / "runs" / "good" / "notes.txt").write_text("x")

    e = bd.list_snapshots(root)
    assert e["ok"] and [r["run_id"] for r in e["data"]] == ["good"]
    assert len(e["caveats"]) == 4
    cav = dict(c.split(": ", 1) for c in e["caveats"])
    assert "no manifest.json" in cav["skipped runs/no_manifest"]
    assert "does not match the manifest" in cav["skipped runs/tampered"]
    assert "unreadable" in cav["skipped runs/bad_manifest"]
    assert "0 times" in cav["skipped runs/not_listed"]
    # The latest pick ignores the bad folders even though they are dated later.
    s = bd.get_bam_status(root=root)
    assert s["ok"] and s["source_url"] == "runs/good/snapshot.json#" and s["as_of"] == dates[0]
    assert all(c in s["caveats"] for c in e["caveats"])
    for name in ("no_manifest", "tampered", "bad_manifest", "not_listed"):
        for r in (bd.get_bam_status(name, root), bd.get_snapshot_value(name, "/as_of", root)):
            assert r["ok"] is False and r["data"] is None and r["error"]


def test_missing_run_folder_or_file(root, dates):
    assert "no run folder runs/nope" == bd.get_bam_status("nope", root)["error"]
    _snap(root, "r1", dates[0])
    (root / "runs" / "r1" / "snapshot.json").unlink()
    assert bd.get_bam_status("r1", root)["error"] == "runs/r1 has no snapshot.json"


def test_manifest_as_of_must_match(root, dates):
    _snap(root, "r1", dates[0])
    m = root / "runs" / "r1" / "manifest.json"
    man = json.loads(m.read_text(encoding="utf-8"))
    man["as_of"] = dates[1]
    m.write_text(json.dumps(man), encoding="utf-8")
    assert "differs" in bd.get_bam_status("r1", root)["error"]


# --- get_bam_status -------------------------------------------------------------------------------------

def test_get_bam_status_by_run_and_latest(root, dates):
    _snap(root, "first", dates[1])
    _snap(root, "second", dates[3])
    _snap(root, "third", dates[0])
    want = max(dates[1], dates[3], dates[0])
    latest = {dates[1]: "first", dates[3]: "second", dates[0]: "third"}[want]
    e = bd.get_bam_status(root=root)
    assert e["ok"] and e["as_of"] == want and e["source_url"] == f"runs/{latest}/snapshot.json#"
    assert e["caveats"][0] == f"latest of 3 hash-checked snapshot(s): run {latest}, as of {want}"
    assert e["data"] == json.loads((root / "runs" / latest / "snapshot.json").read_text(encoding="utf-8"))
    assert e["caveats"][1:] == e["data"]["caveats"]
    one = bd.get_bam_status("first", root)
    assert one["ok"] and one["as_of"] == dates[1] and one["data"]["as_of"] == dates[1]
    assert one["source_url"] == snapshot_source_url("first", "") and one["caveats"] == one["data"]["caveats"]
    json.dumps(e)


# --- get_snapshot_value ---------------------------------------------------------------------------------

POINTERS = ["", "/as_of", "/breadth/value", "/breadth/distance_to_gate_pp", "/breadth/components",
            "/breadth/components/rsi14_above_50", "/momentum_top10/0/symbol", "/momentum_top10/9/score",
            "/alpha_top10/3/rank", "/candidates", "/gate_if_reviewed_today", "/bam_state", "/next_review_date",
            "/universe/members_without_close", "/is_review_date"]


@pytest.mark.parametrize("pointer", POINTERS)
def test_pointer_values_round_trip(root, dates, pointer):
    _snap(root, "r1", dates[0])
    snap = json.loads((root / "runs" / "r1" / "snapshot.json").read_text(encoding="utf-8"))
    e = bd.get_snapshot_value("r1", pointer, root)
    assert e["ok"] and e["as_of"] == dates[0] and e["source_name"] == SNAPSHOT_SOURCE_NAME
    assert e["source_url"] == f"runs/r1/snapshot.json#{pointer}" == snapshot_source_url("r1", pointer)
    assert e["data"]["pointer"] == pointer and e["data"]["value"] == resolve_pointer(snap, pointer)
    assert e["data"]["canonical_value"] == canonical_value(resolve_pointer(snap, pointer))
    if isinstance(e["data"]["value"], float):
        assert float(e["data"]["canonical_value"]) == e["data"]["value"]   # lossless


def test_bad_pointers_are_no_data(root, dates):
    _snap(root, "r1", dates[0])
    for p in ("/nope", "/momentum_top10/10", "/momentum_top10/-", "/as_of/x", "breadth", "/a~2"):
        e = bd.get_snapshot_value("r1", p, root)
        assert e["ok"] is False and "pointer" in e["error"].lower(), p


# --- path traversal -------------------------------------------------------------------------------------

BAD_IDS = ["..", "../..", "../outside", "a/../../outside", "/etc", "/tmp/x", "C:\\Windows", "C:/x", "a/b",
           "", " ", ".hidden", "-x", "a#b", "a..b", 3]


@pytest.mark.parametrize("run_id", BAD_IDS)
def test_run_ids_that_leave_runs_are_refused(root, dates, run_id):
    # A real snapshot one level up, so a traversal that worked would find something.
    _snap(root, "r1", dates[0])
    outside = root / "outside"
    outside.mkdir()
    for f in ("snapshot.json", "manifest.json"):
        (outside / f).write_bytes((root / "runs" / "r1" / f).read_bytes())
    for e in (bd.get_bam_status(run_id, root), bd.get_snapshot_value(run_id, "/as_of", root)):
        assert e["ok"] is False and e["data"] is None and e["error"]


def test_get_snapshot_value_needs_a_run_id(root, dates):
    _snap(root, "r1", dates[0])
    e = bd.get_snapshot_value(None, "/as_of", root)   # None means "latest" only for get_bam_status
    assert e["ok"] is False and "not a single runs/ folder name" in e["error"]


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need extra rights on Windows")
def test_symlink_out_of_runs_is_refused(root, dates):
    _snap(root, "r1", dates[0])
    outside = root / "outside"
    outside.mkdir()
    for f in ("snapshot.json", "manifest.json"):
        (outside / f).write_bytes((root / "runs" / "r1" / f).read_bytes())
    (root / "runs" / "link").symlink_to(outside, target_is_directory=True)
    e = bd.get_bam_status("link", root)
    assert e["ok"] is False and "outside" in e["error"]
    assert "skipped runs/link" in " ".join(bd.list_snapshots(root)["caveats"])


# --- get_findings ---------------------------------------------------------------------------------------

def _store(root, dates):
    s = FindingsStore(root / "data" / "findings.db")
    s.start_run("run1", started_at=datetime(2026, 11, 3, 1, 0, tzinfo=UTC))
    s.add_finding(run_id="run1", agent="bam_tracker", subject_type="topic", subject="BAM", claim="Breadth is x.",
                  value=0.29564489112227804, source_url=snapshot_source_url("r1", "/breadth/value"),
                  source_name=SNAPSHOT_SOURCE_NAME, as_of=dates[0], created_at=datetime(2026, 11, 3, 1, 1, tzinfo=UTC))
    return s


def test_get_findings(root, dates):
    s = _store(root, dates)
    e = bd.get_findings("run1", root=root)
    assert e["ok"] and e["data"] == s.to_snapshot_section("run1")
    assert e["source_name"] == bd.FINDINGS_SOURCE_NAME and e["source_url"] == "data/findings.db?run_id=run1"
    assert e["as_of"] == "2026-11-03"
    same = bd.get_findings("run1", root / "data" / "findings.db", root)
    assert same["data"] == e["data"] and same["source_url"] == e["source_url"]
    assert bd.get_findings("run1", "data/findings.db", root)["data"] == e["data"]
    json.dumps(e)


def test_get_findings_no_data(root, dates, tmp_path_factory):
    assert "no findings database" in bd.get_findings("run1", root=root)["error"]
    _store(root, dates)
    assert "no run 'nope'" in bd.get_findings("nope", root=root)["error"]
    other = tmp_path_factory.mktemp("elsewhere") / "findings.db"
    FindingsStore(other)
    assert "outside the project root" in bd.get_findings("run1", other, root)["error"]
    assert "outside the project root" in bd.get_findings("run1", "../x.db", root)["error"]
    (root / "data" / "empty.db").write_bytes(b"")
    assert "not a findings database" in bd.get_findings("run1", "data/empty.db", root)["error"]
    (root / "data" / "junk.db").write_bytes(b"not a database at all" * 100)
    assert "unreadable" in bd.get_findings("run1", "data/junk.db", root)["error"]


# --- read-only ------------------------------------------------------------------------------------------

def test_nothing_under_root_changes(root, dates):
    _snap(root, "r1", dates[0])
    _snap(root, "r2", dates[1])
    _snap(root, "tampered", dates[2])
    p = root / "runs" / "tampered" / "snapshot.json"
    p.write_text(p.read_text(encoding="utf-8") + " ", encoding="utf-8")
    (root / "runs" / "no_manifest").mkdir()
    (root / "runs" / "no_manifest" / "snapshot.json").write_text("{}")
    _store(root, dates)
    (root / "data" / "empty.db").write_bytes(b"")
    before = _tree(root)
    calls = [lambda: bd.list_snapshots(root), lambda: bd.get_bam_status(root=root),
             lambda: bd.get_bam_status("r1", root), lambda: bd.get_bam_status("tampered", root),
             lambda: bd.get_bam_status("nope", root), lambda: bd.get_bam_status("../outside", root)]
    calls += [lambda p=p: bd.get_snapshot_value("r2", p, root) for p in POINTERS + ["/nope"]]
    calls += [lambda: bd.get_findings("run1", root=root), lambda: bd.get_findings("nope", root=root),
              lambda: bd.get_findings("run1", "data/empty.db", root),
              lambda: bd.get_findings("run1", "data/missing.db", root)]
    for call in calls:
        call()
        assert _tree(root) == before
    assert not (root / "data" / "missing.db").exists()
