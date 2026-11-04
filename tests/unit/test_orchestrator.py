"""C7 daily run on real ``bam snapshot`` folders written by the CLI from the synthetic market.

No real data and no API calls: every test uses the dry-run client or a fake client.
"""
import hashlib
import importlib
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lookahead"))
from _lookahead_market import make_inputs  # noqa: E402

from bam import cli  # noqa: E402
from bam import legacy_repro as lr  # noqa: E402
from bam.agents import mcp_bam_data, orchestrator as orc  # noqa: E402
from bam.agents.findings import FindingsStore  # noqa: E402
from bam.agents.usage import UsageLog  # noqa: E402
from bam.agents.wording import DISCLAIMER  # noqa: E402

BEFORE = "2016-02-15"   # a review of the synthetic market in cash (breadth below the gate)
REVIEW = "2016-02-29"   # the next review, equity: the gate crossing
T0 = datetime(2026, 11, 3, 13, 30, tzinfo=timezone.utc)
RESULT = {"usage": {"input_tokens": 1200, "output_tokens": 300, "cache_read_input_tokens": 50,
                    "cache_creation_input_tokens": 0}, "num_turns": 2, "total_cost_usd": 0.042}


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    """A root with runs/snap0 (BEFORE) and runs/snapA (REVIEW), written by ``cli.snapshot``, and a real
    trading_days.txt of the synthetic sessions."""
    root = tmp_path_factory.mktemp("template")
    raw = root / "data" / "raw" / "legacy"
    inp = make_inputs()
    files = []
    for f in cli.SNAPSHOT_INPUT_FILES + ["prices/NIFTY50_2014-01-01.json"]:
        p = raw / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(f.encode())
        files.append(p)
    (raw / "trading_days.txt").write_text("\n".join(d.strftime("%Y-%m-%d") for d in inp.days) + "\n",
                                          encoding="utf-8")
    known = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(lr, "manifest_hashes", lambda: known)
        mp.setattr(cli, "load_snapshot_inputs", lambda raw_dir, version: inp)
        cli.snapshot("snap0", BEFORE, root=root, raw_dir=raw)
        cli.snapshot("snapA", REVIEW, root=root, raw_dir=raw)
    return root


@pytest.fixture
def root(template, tmp_path, monkeypatch):
    """A fresh copy of the template per test, and a clock that moves one second per call (distinct run ids)."""
    r = tmp_path / "root"
    shutil.copytree(template, r)
    ticks = iter(range(10_000))
    monkeypatch.setattr(orc, "_utc_now", lambda: T0 + timedelta(seconds=next(ticks)))
    return r


def tree(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def prompt_findings(prompt):
    """The findings JSON the Orchestrator was given."""
    return json.loads(prompt.split("JSON:\n", 1)[1].split("\n\nWrite the daily brief", 1)[0])


class Fake:
    """A fake client: each call returns the next reply, made by ``reply(findings, call_no)``."""

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def run(self, spec, prompt):
        self.calls.append((spec, prompt))
        return orc.AgentReply(text=self.reply(prompt_findings(prompt), len(self.calls)), result=RESULT,
                              model=spec.model)


def breadth(fs):
    return next(f for f in fs if f["source_url"].endswith("#/breadth/value") and not f["claim"].startswith("Alert"))


def good(fs, n=1):
    b = breadth(fs)
    # Ends with the model's own disclaimer, which the run drops (the template adds it once).
    return (f"Nifty 200 breadth is {float(b['value']) * 100:.2f}% [F{b['id']}].\n"
            f"Breadth is reported in the findings [F{b['id']}].\n{DISCLAIMER}")


BAD = {
    "uncited number": lambda fs, n: f"Nifty 200 breadth is {float(breadth(fs)['value']) * 100:.2f}%.",
    "wrong number": lambda fs, n: f"Nifty 200 breadth is 12.34% [F{breadth(fs)['id']}].",
    "banned word": lambda fs, n: f"Readers should watch breadth [F{breadth(fs)['id']}].",
    "uncited claim": lambda fs, n: f"Breadth is reported [F{breadth(fs)['id']}].\nBAM has been in cash for weeks.",
    "invented alert": lambda fs, n: f"Alert: data ends here [F{breadth(fs)['id']}].",
}


# --- dry run ------------------------------------------------------------------------------------------

def test_dry_run_end_to_end(root):
    out = orc.run_daily("snapA", root=root, dry_run=True)
    assert out.parent == root / "runs" and out.name == "agents_2016-02-29_20261103T133000Z"
    assert sorted(p.name for p in out.iterdir()) == ["agents_section.json", "brief.md", "manifest.json"]

    store, db = FindingsStore(root / "data" / "findings.db"), root / "data" / "findings.db"
    fs = store.findings_for_run(out.name)
    assert fs and all(f["verifier_status"] == "verified" for f in fs)
    assert any(f["claim"].startswith("Alert: Nifty 200 breadth rose") for f in fs)   # prev = snap0
    assert store.get_run(out.name)["status"] == "completed"

    brief = (out / "brief.md").read_text(encoding="utf-8")
    assert brief.rstrip().endswith(DISCLAIMER)
    assert all(f"[F{f['id']}]" in brief for f in fs)

    rows = UsageLog(db).usage_for_run(out.name)
    assert len(rows) == 1 and rows[0]["model"] == "dry-run" and rows[0]["status"] == "ok"
    assert rows[0]["agent"] == "orchestrator"
    assert all(rows[0][k] == 0 for k in ("input_tokens", "output_tokens", "cache_read_tokens",
                                         "cache_creation_tokens", "num_turns"))

    sec = json.loads((out / "agents_section.json").read_text(encoding="utf-8"))
    assert sec["findings"]["counts"] == {"pending": 0, "rejected": 0, "verified": len(fs)}
    assert sec["findings"]["run"]["status"] == "completed"
    assert sec["usage"]["total"]["invocations"] == 1
    assert sec["brief"] == {"attempts": 1, "problems": [], "status": "passed"}

    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["status"] == "completed" and m["failure_reason"] is None and m["dry_run"] is True
    assert m["command"] == "bam agents run --snapshot-run-id snapA --dry-run"
    assert m["snapshot"]["sha256"] == hashlib.sha256((root / "runs/snapA/snapshot.json").read_bytes()).hexdigest()
    assert m["previous_snapshot"] == "snap0"
    assert m["trading_calendar"]["path"] == "data/raw/legacy/trading_days.txt"
    assert m["models"] == {"bam_tracker": "claude-sonnet-5-5", "orchestrator": "claude-opus-5-5",
                           "verifier": "claude-opus-5-5"}
    assert m["brief_model"] == "dry-run" and m["sdk"]["package"] == "claude-agent-sdk"
    assert m["git"]["commit"] is not None and m["disclaimer"] == DISCLAIMER
    assert {o["path"]: o["sha256"] for o in m["outputs"]} == {
        p: hashlib.sha256((out / p).read_bytes()).hexdigest() for p in ("agents_section.json", "brief.md")}


def test_dry_run_writes_only_the_new_folder_and_the_database(root):
    before = {p: (root / p).read_bytes() for p in tree(root)}
    out = orc.run_daily("snapA", root=root, dry_run=True)
    new = set(tree(root)) - set(before)
    assert new == {f"runs/{out.name}/{p}" for p in ("agents_section.json", "brief.md", "manifest.json")} | {
        "data/findings.db"}
    assert {p: (root / p).read_bytes() for p in before} == before   # nothing earlier changed or went missing


def test_dry_run_brief_passes_the_gate_on_its_own(root):
    out = orc.run_daily("snapA", root=root, dry_run=True)
    store = FindingsStore(root / "data" / "findings.db")
    text = orc.dry_run_brief(store.findings_for_run(out.name))
    assert orc.check_brief(text, store, out.name) == []


def test_no_calendar_and_no_previous_snapshot_are_caveats(root):
    (root / "data/raw/legacy/trading_days.txt").unlink()
    shutil.rmtree(root / "runs" / "snap0")
    out = orc.run_daily("snapA", root=root, dry_run=True)
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["trading_calendar"] is None and m["previous_snapshot"] is None
    assert any("No trading calendar" in c for c in m["caveats"])
    assert any("No snapshot dated before 2016-02-29" in c for c in m["caveats"])
    brief = (out / "brief.md").read_text(encoding="utf-8")
    assert "No trading calendar" in brief and m["status"] == "completed"


def test_dry_run_and_a_client_together_are_refused(root):
    with pytest.raises(ValueError):
        orc.run_daily("snapA", root=root, dry_run=True, client=Fake(good))


# --- fake client: gate and retry ----------------------------------------------------------------------

def test_good_brief_passes_first_time_and_logs_reported_usage(root):
    fake = Fake(good)
    out = orc.run_daily("snapA", root=root, client=fake)
    assert len(fake.calls) == 1 and fake.calls[0][0].name == "orchestrator"
    assert (out / "brief.md").is_file() and not (out / "brief_blocked.md").exists()
    rows = UsageLog(root / "data" / "findings.db").usage_for_run(out.name)
    assert [(r["model"], r["input_tokens"], r["output_tokens"], r["cost_usd"], r["status"]) for r in rows] == [
        ("claude-opus-5-5", 1200, 300, 0.042, "ok")]


@pytest.mark.parametrize("kind", list(BAD))
def test_bad_brief_is_blocked_after_one_retry(root, kind):
    fake = Fake(BAD[kind])
    out = orc.run_daily("snapA", root=root, client=fake)
    assert len(fake.calls) == 2                                   # one retry, no more
    assert "was blocked by the Verifier's gate" in fake.calls[1][1]
    assert not (out / "brief.md").exists()
    blocked = (out / "brief_blocked.md").read_text(encoding="utf-8")
    assert "## Problems" in blocked and blocked.rstrip().endswith(DISCLAIMER)
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["brief"]["status"] == "blocked" and m["brief"]["attempts"] == 2 and m["brief"]["problems"]
    assert [o["path"] for o in m["outputs"]] == ["agents_section.json", "brief_blocked.md"]
    want = {"uncited number": "has no [F<id>] citation", "wrong number": "does not match any verified finding",
            "banned word": "banned wording: 'should'", "uncited claim": "states something with no [F<id>] citation",
            "invented alert": "reads as an alert but cites no verified BAM Tracker alert finding"}[kind]
    assert any(want in p for p in m["brief"]["problems"]) and want in blocked
    assert len(UsageLog(root / "data" / "findings.db").usage_for_run(out.name)) == 2


def test_blocked_then_fixed_on_the_retry(root):
    fake = Fake(lambda fs, n: BAD["wrong number"](fs, n) if n == 1 else good(fs))
    out = orc.run_daily("snapA", root=root, client=fake)
    assert len(fake.calls) == 2 and "does not match" in fake.calls[1][1]
    assert (out / "brief.md").is_file() and not (out / "brief_blocked.md").exists()
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["brief"] == {"attempts": 2, "problems": [], "status": "passed"}


def test_empty_brief_is_blocked(root):
    out = orc.run_daily("snapA", root=root, client=Fake(lambda fs, n: "  "))
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["brief"]["problems"] == ["brief is empty"] and m["brief"]["status"] == "blocked"


# --- failures and refusals ----------------------------------------------------------------------------

class Boom:
    def run(self, spec, prompt):
        raise RuntimeError("API unreachable")


def test_raising_client_fails_the_run_and_logs_an_error_row(root):
    out = orc.run_daily("snapA", root=root, client=Boom())
    db = root / "data" / "findings.db"
    assert FindingsStore(db).get_run(out.name)["status"] == "failed"
    rows = UsageLog(db).usage_for_run(out.name)
    assert len(rows) == 1 and rows[0]["status"] == "error" and "API unreachable" in rows[0]["error"]
    assert rows[0]["model"] == "claude-opus-5-5" and rows[0]["input_tokens"] == 0
    assert "token counts recorded as 0" in rows[0]["error"]
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["status"] == "failed" and "API unreachable" in m["failure_reason"]
    assert sorted(p.name for p in out.iterdir()) == ["agents_section.json", "manifest.json"]
    sec = json.loads((out / "agents_section.json").read_text(encoding="utf-8"))
    assert sec["findings"]["run"]["status"] == "failed" and sec["usage"]["total"]["errors"] == 1


def test_error_with_an_sdk_result_logs_its_token_counts(root):
    class Partial:
        def run(self, spec, prompt):
            raise orc.AgentCallError("error_max_turns", RESULT)

    out = orc.run_daily("snapA", root=root, client=Partial())
    rows = UsageLog(root / "data" / "findings.db").usage_for_run(out.name)
    assert rows[0]["status"] == "error" and rows[0]["input_tokens"] == 1200 and rows[0]["num_turns"] == 2


def test_existing_run_folder_is_refused(root, monkeypatch):
    monkeypatch.setattr(orc, "_utc_now", lambda: T0)
    out = orc.run_daily("snapA", root=root, dry_run=True)
    before = {p: (out / p).read_bytes() for p in ("brief.md", "manifest.json")}
    with pytest.raises(orc.RunRefusedError, match="never overwritten"):
        orc.run_daily("snapA", root=root, dry_run=True)
    assert {p: (out / p).read_bytes() for p in before} == before


def test_existing_empty_run_folder_is_refused(root, monkeypatch):
    monkeypatch.setattr(orc, "_utc_now", lambda: T0)
    (root / "runs" / "agents_2016-02-29_20261103T133000Z").mkdir()
    with pytest.raises(orc.RunRefusedError):
        orc.run_daily("snapA", root=root, dry_run=True)
    assert not (root / "data" / "findings.db").exists()


@pytest.mark.parametrize("damage", ["edit snapshot", "missing snapshot", "unknown run", "path escape"])
def test_unusable_snapshot_is_refused_before_anything_is_written(root, damage):
    snap = root / "runs" / "snapA" / "snapshot.json"
    run_id = "snapA"
    if damage == "edit snapshot":
        snap.write_text(snap.read_text(encoding="utf-8").replace('"equity"', '"cash"', 1), encoding="utf-8")
    elif damage == "missing snapshot":
        snap.unlink()
    elif damage == "unknown run":
        run_id = "snapZ"
    else:
        run_id = "../snapA"
    before = tree(root)
    with pytest.raises(orc.RunRefusedError, match="not usable"):
        orc.run_daily(run_id, root=root, dry_run=True)
    assert tree(root) == before


# --- import without the SDK ---------------------------------------------------------------------------

def test_roster_and_orchestrator_import_without_the_sdk(monkeypatch, root):
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", None)   # import claude_agent_sdk now raises
    import bam.agents
    for name in ("roster", "orchestrator", "mcp_bam_data"):    # both are restored after the test
        monkeypatch.delitem(sys.modules, f"bam.agents.{name}", raising=False)
        monkeypatch.delattr(bam.agents, name, raising=False)
    with pytest.raises(ImportError):
        import claude_agent_sdk  # noqa: F401
    roster = importlib.import_module("bam.agents.roster")
    orch = importlib.import_module("bam.agents.orchestrator")
    mcp = importlib.import_module("bam.agents.mcp_bam_data")
    assert roster.build_specs()["orchestrator"].enabled
    with pytest.raises(ImportError):
        mcp.build_server(root)
    monkeypatch.setattr(orch, "_utc_now", lambda: T0)
    out = orch.run_daily("snapA", root=root, dry_run=True)     # a dry run needs no SDK
    assert (out / "brief.md").is_file()


# --- bam-data MCP -------------------------------------------------------------------------------------

def test_mcp_tools_return_the_c3_envelope_with_root_fixed(root):
    env = mcp_bam_data.call_tool("get_bam_status", {"run_id": "snapA"}, root, None)
    assert env["ok"] and env["source_url"] == "runs/snapA/snapshot.json#" and env["as_of"] == REVIEW
    env = mcp_bam_data.call_tool("get_snapshot_value", {"run_id": "snapA", "pointer": "/breadth/value"}, root, None)
    assert env["ok"] and env["source_url"] == "runs/snapA/snapshot.json#/breadth/value"
    assert mcp_bam_data.call_tool("list_snapshots", {}, root, None)["data"][-1]["run_id"] == "snapA"
    refused = mcp_bam_data.call_tool("get_bam_status", {"run_id": "snapA", "root": "/"}, root, None)
    assert not refused["ok"] and "unexpected arguments ['root']" in refused["error"]
    assert not mcp_bam_data.call_tool("delete_run", {}, root, None)["ok"]
    res = mcp_bam_data.envelope_result(mcp_bam_data.call_tool("get_bam_status", {"run_id": "snapZ"}, root, None))
    assert res["is_error"] is True and json.loads(res["content"][0]["text"])["ok"] is False


def test_mcp_get_findings_reads_the_bound_database(root):
    out = orc.run_daily("snapA", root=root, dry_run=True)
    db = root / "data" / "findings.db"
    env = mcp_bam_data.call_tool("get_findings", {"run_id": out.name}, root, db)
    assert env["ok"] and env["data"]["counts"]["pending"] == 0
    assert set(mcp_bam_data.SCHEMAS) == set(mcp_bam_data.bam_data.TOOLS)


def test_mcp_server_builds_with_the_sdk(root):
    pytest.importorskip("claude_agent_sdk")
    server = mcp_bam_data.build_server(root)
    assert server["type"] == "sdk" and server["name"] == "bam-data"


# --- CLI ----------------------------------------------------------------------------------------------

def test_cli_agents_run_dry_run(root, monkeypatch, capsys):
    real = orc.run_daily
    monkeypatch.setattr(orc, "run_daily", lambda rid, dry_run=False: real(rid, root=root, dry_run=dry_run))
    assert cli.main(["agents", "run", "--snapshot-run-id", "snapA", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Wrote " in out and "Brief passed after 1 attempt(s)" in out and out.rstrip().endswith(DISCLAIMER)


def test_cli_agents_run_reports_a_blocked_brief(root, monkeypatch, capsys):
    real = orc.run_daily
    monkeypatch.setattr(orc, "run_daily",
                        lambda rid, dry_run=False: real(rid, root=root, client=Fake(BAD["wrong number"])))
    assert cli.main(["agents", "run", "--snapshot-run-id", "snapA"]) == 1
    assert "Brief blocked after 2 attempt(s)" in capsys.readouterr().out


def test_cli_agents_run_needs_a_snapshot_id():
    with pytest.raises(SystemExit):
        cli.main(["agents", "run"])


def test_brief_md_has_the_disclaimer_once(root):
    out = orc.run_daily("snapA", root=root, client=Fake(good))
    assert (out / "brief.md").read_text(encoding="utf-8").count(DISCLAIMER) == 1
