"""G1 dashboard data builder on fake ``bam run`` folders and real ``bam snapshot`` / ``bam agents run`` folders.

The snapshot and agents folders are written by ``cli.snapshot`` and ``orchestrator.run_daily`` (dry run) on the
synthetic market, as tests/unit/test_orchestrator.py does. ``bam run`` needs the real data, so its folders are
written by hand in the shape of ``cli.build_result`` and ``cli.run``'s manifest; the numbers in them are made up
for the test and never leave ``tmp_path``.
"""
import hashlib
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lookahead"))
from _lookahead_market import make_inputs  # noqa: E402

from bam import cli  # noqa: E402
from bam import legacy_repro as lr  # noqa: E402
from bam.agents import orchestrator as orc  # noqa: E402
from bam.agents.sources import resolve_pointer  # noqa: E402
from bam.report import dashboard_data as dd  # noqa: E402

BEFORE, REVIEW = "2016-02-15", "2016-02-29"   # synthetic reviews: cash, then equity
T0 = datetime(2026, 11, 3, 13, 30, tzinfo=timezone.utc)
CHOICES = ["CASH_0", "GOLDBEES"]
USAGE = {"usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 0,
                   "cache_creation_input_tokens": 0}, "num_turns": 1, "total_cost_usd": 0.001}


class ModelLike:
    """A stand-in for the model client (no API call): it writes the dry-run brief from the findings in the
    prompt, so the run is a normal, non-dry agents run that the dashboard may pick as latest."""
    model = "fake-model"

    def run(self, spec, prompt):
        rows = json.loads(prompt.split("JSON:\n", 1)[1].split("\n\nWrite the daily brief", 1)[0])
        text = orc.dry_run_brief([{**r, "verifier_status": "verified"} for r in rows])
        return orc.AgentReply(text=text, result=USAGE, model=self.model)


# --- fake bam run folders -------------------------------------------------------------------------------

def _result(run_id: str, cagr: float) -> dict:
    """A result.json with the keys of ``cli.build_result`` (made-up numbers)."""
    row = lambda choice, k: {"choice": choice, "start": "2022-01-03", "end": "2022-01-07", "sessions": 5,  # noqa: E731
                             "final_wealth": 1_010_000.0 + k, "cagr": cagr + k / 1e6, "max_drawdown": -0.01 - k / 1e6,
                             "annual_returns": {"2022": 0.01}}
    return {
        "run_id": run_id, "kind": "bam backtest (ported engine)", "data_version": "v2",
        "baseline_window": {"start": "2022-01-03", "end": "2022-01-07", "capital": 1e6, "fill": "open",
                            "costs": "net of costs, pre-tax"},
        "summary": {
            "bam_cash_2022_2026": {"review_decisions": 2, "cash_review_decisions": 1, "cash_intervals": 1,
                                   "cash_sessions": 2, "total_sessions": 5, "net_cagr": cagr, "gross_cagr": cagr + 0.01,
                                   "max_drawdown": -0.01, "final_wealth": 1_010_000.0,
                                   "annual_returns": {"2022": 0.01}},
            "bam_cash_ledgers": {"_2022": {"cagr": cagr}},
            "parking_2022_2026": [row(c, k) for k, c in enumerate(CHOICES)],
            "parking_2016_2020": [{"period": "2016-2020", "choice": "CASH_0", "start": "2016-01-01",
                                   "end": "2020-12-31", "sessions": 9, "final_wealth": 2e6, "cagr": 0.18,
                                   "max_drawdown": -0.2}],
        },
        "review_log": [],
        "cash_intervals_2022_2026": [
            {"entry": "2022-01-04", "re_entry": "2022-01-06", "open_at_end": False, "sessions_in_cash": 2,
             "net_parking_return": {"CASH_0": 0.0, "GOLDBEES": 0.0123}},
            {"entry": "2022-01-07", "re_entry": None, "open_at_end": True, "sessions_in_cash": 1,
             "net_parking_return": {"CASH_0": 0.0, "GOLDBEES": -0.004}}],
        "warnings": [],
        "baseline_check": {"passed": True, "checks": [lr.check("g", "x", 1, 1, True)]},
        "definitions": {},
        "disclaimer": cli.DISCLAIMER,
    }


def _nav_frame() -> pd.DataFrame:
    """A daily_NAV.csv with the headline cohort plus rows the builder must skip (other cohort, close fill)."""
    rows = []
    for cohort in (dd.HEADLINE_COHORT, "2022_common_metals_and_gilts"):
        for fill in ("open", "close"):
            for k, choice in enumerate(CHOICES):
                for i, d in enumerate(pd.bdate_range("2022-01-03", periods=5)):
                    rows.append({"date": d, "nav": 1e6 * (1 + 0.001 * (i + k)) + 1 / 3, "bam_regime":
                                 "cash" if i in (1, 2) else "equity", "parking_cost": 0.0, "cohort": cohort,
                                 "fill": fill, "choice": choice, "etf_cost_per_side": cli.HEADLINE_COST})
    return pd.DataFrame(rows)


def make_bam_run(root: Path, run_id: str, started: str, cagr: float = 0.2882) -> Path:
    """A folder in the shape ``cli.run`` writes: outputs hashed by rglob, then manifest.json and REPORT.md."""
    d = root / "runs" / run_id
    (d / "parking" / "bam_2022_2026_parking").mkdir(parents=True)
    _nav_frame().to_csv(d / dd.NAV_FILE, index=False)
    (d / "result.json").write_text(json.dumps(_result(run_id, cagr), indent=2), encoding="utf-8")
    outputs = [{"path": p.relative_to(d).as_posix(), "sha256": lr.sha256(p)} for p in sorted(d.rglob("*"))
               if p.is_file()]
    manifest = {"run_id": run_id, "command": f"bam run --run-id {run_id}", "started": started,
                "finished": started, "git": {"commit": "abc1234def", "dirty_files": []}, "data_version": "v2",
                "outputs": outputs, "baseline_check_passed": True, "disclaimer": cli.DISCLAIMER}
    (d / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (d / "REPORT.md").write_text("report\n", encoding="utf-8")
    return d


# --- fixtures -------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def template(tmp_path_factory):
    """runs/ with two bam runs (one in a folder named like a snapshot), two snapshots written by
    ``cli.snapshot`` and a dry-run agents run on each, plus a stray folder and a pytest-like folder."""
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
    ticks = iter(range(10_000))
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(lr, "manifest_hashes", lambda: known)
        mp.setattr(cli, "load_snapshot_inputs", lambda raw_dir, version: inp)
        mp.setattr(orc, "_utc_now", lambda: T0 + timedelta(seconds=next(ticks)))
        cli.snapshot("snapA", REVIEW, root=root, raw_dir=raw)    # later as_of, earlier name
        cli.snapshot("snapZ", BEFORE, root=root, raw_dir=raw)
        orc.run_daily("snapZ", root=root, dry_run=True)
        orc.run_daily("snapA", root=root, dry_run=True)
        orc.run_daily("snapA", root=root, client=ModelLike())   # the latest eligible: not a dry run
    make_bam_run(root, "bam_new", "2026-11-03T10:00:00", cagr=0.30)
    make_bam_run(root, "snapshot_old", "2026-11-01T10:00:00", cagr=0.25)   # a bam run, despite its name
    (root / "runs" / ".pytest_tmp").mkdir()
    (root / "runs" / "realism_x").mkdir()
    (root / "runs" / "realism_x" / "manifest.json").write_text(json.dumps({"command": "bam realism"}))
    return root


@pytest.fixture
def root(template, tmp_path):
    r = tmp_path / "root"
    shutil.copytree(template, r)
    return r


def agents_ids(root):
    return sorted(p.name for p in (root / "runs").iterdir() if p.name.startswith("agents_"))


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def cited(obj):
    """Every dict with a ``source`` key, anywhere in ``obj``."""
    if isinstance(obj, dict):
        if "source" in obj:
            yield obj
        for v in obj.values():
            yield from cited(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from cited(v)


def numbers_without_source(obj, path="", covered=False):
    """Paths of numbers with no enclosing dict that has both ``source`` and ``as_of``."""
    if isinstance(obj, dict):
        here = covered or ("source" in obj and obj.get("as_of") is not None)
        for k, v in obj.items():
            yield from numbers_without_source(v, f"{path}/{k}", here)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from numbers_without_source(v, f"{path}/{i}", covered)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool) and not covered:
        yield path


# --- tests ----------------------------------------------------------------------------------------------

def test_headline_constants_match_cli():
    assert (dd.HEADLINE_COHORT, dd.HEADLINE_COST) == (cli.HEADLINE_COHORT, cli.HEADLINE_COST)
    assert dd.DISCLAIMER == cli.DISCLAIMER


def test_kinds_come_from_the_manifest(root):
    found, caveats = dd.scan_runs(root)
    assert [r for r, _ in found[dd.BAM_RUN]] == ["snapshot_old", "bam_new"]   # by started, not by name
    assert [r for r, _ in found[dd.SNAPSHOT]] == ["snapZ", "snapA"]           # by as_of, not by name
    assert [r for r, _ in found[dd.AGENTS]] == agents_ids(root)
    assert caveats == []   # .pytest_tmp (no manifest) and the realism run (other kind) are passed over


def test_latest_runs_selected(root):
    data = dd.build_dashboard_data(root)
    latest_agents = agents_ids(root)[-1]
    assert data["selected"] == {dd.BAM_RUN: "bam_new", dd.SNAPSHOT: "snapA", dd.AGENTS: latest_agents}
    assert data["overview"]["bam_cash_2022_2026"]["net_cagr"]["value"] == 0.30
    assert data["today"]["as_of"] == REVIEW and data["brief"]["snapshot_run_id"] == "snapA"
    assert data["caveats"] == []
    sel = {r["run_id"]: r["selected"] for r in data["runs"]}
    assert sel == {"bam_new": True, "snapshot_old": False, "snapA": True, "snapZ": False,
                   **{a: a == latest_agents for a in agents_ids(root)}}


def test_explicit_run_ids(root):
    first_agents = agents_ids(root)[0]
    data = dd.build_dashboard_data(root, "snapshot_old", "snapZ", first_agents)
    assert data["overview"]["bam_cash_2022_2026"]["net_cagr"]["value"] == 0.25
    assert data["today"]["as_of"] == BEFORE
    assert data["brief"]["snapshot_run_id"] == "snapZ" and data["caveats"] == []


def test_wrong_kind_id_gives_empty_section(root):
    data = dd.build_dashboard_data(root, bam_run_id="snapA")
    assert data["overview"] == {} and data["nav"] == {} and data["cash_intervals"] == {}
    assert "runs/snapA is not a bam run folder (by its manifest)" in data["caveats"]


def test_every_number_has_a_source_and_as_of(root):
    data = dd.build_dashboard_data(root)
    assert list(numbers_without_source(data)) == []
    assert all(c["as_of"] for c in cited(data))


def test_cited_values_equal_their_source(root):
    """Each JSON citation resolves to the same value in the cited file: nothing is computed."""
    data = dd.build_dashboard_data(root)
    n = 0
    for c in cited(data):
        path, _, pointer = c["source"].partition("#")
        if not path.endswith(".json") or pointer.startswith("cohort="):
            continue
        if pointer == "/baseline_check/checks":
            continue   # failed_checks is a list of names, checked below
        doc = json.loads((root / path).read_text(encoding="utf-8"))
        assert resolve_pointer(doc, pointer) == c["value"], c["source"]
        n += 1
    assert n > 40
    assert data["overview"]["baseline_check"]["failed_checks"] == []


def test_nav_copies_the_headline_rows(root):
    data = dd.build_dashboard_data(root)
    nav = data["nav"]["choices"]
    assert sorted(nav) == sorted(CHOICES)
    f = pd.read_csv(root / "runs" / "bam_new" / dd.NAV_FILE)
    for choice, s in nav.items():
        want = f[f.cohort.eq(dd.HEADLINE_COHORT) & f["fill"].eq("open") & f.choice.eq(choice)]
        assert s["date"] == list(want.date) and s["nav"] == list(want.nav)
        assert s["bam_regime"] == list(want.bam_regime) and s["as_of"] == want.date.iloc[-1]
        assert s["source"] == (f"runs/bam_new/{dd.NAV_FILE}#cohort={dd.HEADLINE_COHORT}&fill=open"
                               f"&etf_cost_per_side=0.0005&choice={choice}")


def test_today_and_cash_intervals(root):
    data = dd.build_dashboard_data(root)
    snap = json.loads((root / "runs" / "snapA" / "snapshot.json").read_text(encoding="utf-8"))
    t = data["today"]
    assert list(t["breadth"]["components"]) == sorted(snap["breadth"]["components"])
    assert t["breadth"]["value"]["value"] == snap["breadth"]["value"]
    assert t["state"]["value"] == snap["bam_state"]["state"] and t["candidates"]["value"] == snap["candidates"]
    assert t["next_review_date"]["source"] == "runs/snapA/snapshot.json#/next_review_date"
    iv = data["cash_intervals"]["intervals"]
    assert [i["as_of"] for i in (iv[0]["sessions_in_cash"], iv[1]["sessions_in_cash"])] == ["2022-01-06", "2022-01-07"]
    assert iv[0]["net_parking_return"]["GOLDBEES"]["value"] == 0.0123


def test_passed_brief(root):
    data = dd.build_dashboard_data(root)
    b = data["brief"]
    rid = agents_ids(root)[-1]
    assert b["status"]["value"] == "passed" and b["problems"]["value"] == []
    # The file's exact text: on Windows brief.md has CRLF line ends, which read_text would translate.
    assert b["text"]["value"] == (root / "runs" / rid / "brief.md").read_bytes().decode("utf-8")
    sec = json.loads((root / "runs" / rid / "agents_section.json").read_text(encoding="utf-8"))
    assert {k: v["value"] for k, v in b["findings_counts"].items()} == sec["findings"]["counts"]
    assert {k: v["value"] for k, v in b["usage_total"].items()} == sec["usage"]["total"]


def test_blocked_brief_shows_as_blocked(root, monkeypatch):
    class Bad:
        def run(self, spec, prompt):
            return orc.AgentReply(text="Breadth is 12.34% [F1].", result=USAGE,
                                  model=spec.model)

    monkeypatch.setattr(orc, "_utc_now", lambda: T0 + timedelta(days=1))
    out = orc.run_daily("snapA", root=root, client=Bad())
    data = dd.build_dashboard_data(root)
    b = data["brief"]
    assert data["selected"][dd.AGENTS] == out.name
    assert b["status"]["value"] == "blocked" and b["problems"]["value"] and b["text"] is None
    assert f"brief: the brief of {out.name} was blocked by the Verifier and is not shown" in data["caveats"]


@pytest.mark.parametrize("victim, empty", [
    ("bam_new/result.json", ["overview", "cash_intervals"]),
    (f"bam_new/{dd.NAV_FILE}", ["nav"]),
    ("snapA/snapshot.json", ["today"]),
    ("AGENTS/agents_section.json", ["brief"]),
])
def test_hash_mismatch_drops_the_section(root, victim, empty):
    victim = victim.replace("AGENTS", agents_ids(root)[-1])
    p = root / "runs" / victim
    p.write_bytes(p.read_bytes() + b" ")
    data = dd.build_dashboard_data(root)
    for s in ("overview", "nav", "cash_intervals", "today", "brief"):
        assert (data[s] == {}) == (s in empty), s
    assert any(f"runs/{victim} does not match the SHA-256 in its manifest" in c for c in data["caveats"])
    assert data["selected"][dd.BAM_RUN] == "bam_new"   # no silent fall-back to an older run


def test_unlisted_brief_text_left_out(root):
    rid = agents_ids(root)[-1]
    m = json.loads((root / "runs" / rid / "manifest.json").read_text(encoding="utf-8"))
    m["outputs"] = [o for o in m["outputs"] if o["path"] != "brief.md"]
    (root / "runs" / rid / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    data = dd.build_dashboard_data(root)
    assert data["brief"]["text"] is None and data["brief"]["status"]["value"] == "passed"
    assert f"brief: text left out: runs/{rid}/brief.md is not listed in its manifest's outputs" in data["caveats"]


def test_missing_kinds_give_empty_sections(tmp_path):
    (tmp_path / "runs").mkdir()
    data = dd.build_dashboard_data(tmp_path)
    assert all(data[s] == {} for s in ("overview", "nav", "cash_intervals", "today", "brief"))
    assert data["runs"] == [] and data["selected"] == {k: None for k in dd.KINDS}
    assert data["caveats"] == [f"no {k} folder under runs/" for k in dd.KINDS]


def test_bad_manifest_is_a_caveat(root):
    (root / "runs" / "broken").mkdir()
    (root / "runs" / "broken" / "manifest.json").write_text("{not json", encoding="utf-8")
    data = dd.build_dashboard_data(root)
    assert any(c.startswith("skipped runs/broken: manifest.json is not readable JSON") for c in data["caveats"])


def test_deterministic_and_disclaimer_last(root):
    a, b = dd.build_dashboard_data(root), dd.build_dashboard_data(root)
    assert a == b and dd.dumps(a) == dd.dumps(b)
    assert list(a)[-1] == "disclaimer" and a["disclaimer"] == cli.DISCLAIMER
    keys = json.loads(dd.dumps(a), object_pairs_hook=lambda kv: [k for k, _ in kv])
    assert keys[-1] == "disclaimer" and keys[:-1] == sorted(keys[:-1])
    p1 = dd.write_dashboard_data("runs/dash/one.json", a, root=root)
    p2 = dd.write_dashboard_data("runs/dash/two.json", b, root=root)
    assert p1.read_bytes() == p2.read_bytes()
    assert json.loads(p1.read_text(encoding="utf-8")) == a


def test_build_writes_nothing_and_write_writes_one_file(root):
    before = tree(root)
    data = dd.build_dashboard_data(root)
    assert tree(root) == before
    out = dd.write_dashboard_data("runs/dashboard/v2.json", data, root=root)
    after = tree(root)
    assert set(after) - set(before) == {"runs/dashboard/v2.json"}
    assert all(after[k] == v for k, v in before.items())
    assert out == (root / "runs" / "dashboard" / "v2.json").resolve()


def test_write_refusals(root):
    data = dd.build_dashboard_data(root)
    before = tree(root)
    for bad in ("dash.json", "data/dash.json", "runs/../dash.json", str(root.parent / "dash.json")):
        with pytest.raises(ValueError, match="goes under"):
            dd.write_dashboard_data(bad, data, root=root)
    for bad in ("runs/bam_new/result.json", "runs/snapA/dash.json", "runs/bam_new/parking/x.json"):
        with pytest.raises(ValueError, match="is a run folder"):
            dd.write_dashboard_data(bad, data, root=root, overwrite=True)
    assert tree(root) == before
    dd.write_dashboard_data("runs/dash.json", data, root=root)
    with pytest.raises(FileExistsError):
        dd.write_dashboard_data("runs/dash.json", data, root=root)
    dd.write_dashboard_data("runs/dash.json", data, root=root, overwrite=True)


def test_latest_passes_over_dry_runs_and_other_data_versions(root):
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(orc, "_utc_now", lambda: T0 + timedelta(hours=1))
        later_dry = orc.run_daily("snapA", root=root, dry_run=True).name   # newer, but a dry run
    make_bam_run(root, "bam_v1_later", "2026-11-04T10:00:00", cagr=0.99)
    m = root / "runs" / "bam_v1_later" / "manifest.json"
    m.write_text(json.dumps({**json.loads(m.read_text(encoding="utf-8")), "data_version": "v1"}), encoding="utf-8")
    data = dd.build_dashboard_data(root)
    assert data["selected"][dd.AGENTS] != later_dry and data["selected"][dd.BAM_RUN] == "bam_new"
    assert data["caveats"] == []
    assert dd.build_dashboard_data(root, agents_run_id=later_dry)["selected"][dd.AGENTS] == later_dry  # explicit
