"""Fast checks of the `bam run` guards (no data needed): input hashes, run-folder rules, report text."""
import hashlib

import pytest

from bam import cli
from bam import legacy_repro as lr


def _write(p, data: bytes):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


@pytest.fixture
def fake_raw(tmp_path):
    raw = tmp_path / "data" / "raw" / "legacy"
    files = [_write(raw / f, f.encode()) for f in cli.INPUT_FILES]
    files.append(_write(raw / "prices" / "NIFTY50_2014-01-01.json", b"{}"))
    known = {p.relative_to(tmp_path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    return tmp_path, raw, known


def test_verify_inputs_accepts_matching_hashes(fake_raw):
    root, raw, known = fake_raw
    out = cli.verify_inputs(cli.input_paths(raw), known, root)
    assert len(out) == len(cli.INPUT_FILES) + 1 and all(r["matches_manifest"] for r in out)
    assert {r["path"] for r in out} == set(known)


def test_verify_inputs_refuses_changed_file(fake_raw):
    root, raw, known = fake_raw
    (raw / "membership_draft.csv").write_bytes(b"edited")
    with pytest.raises(cli.InputHashError, match="membership_draft.csv: SHA-256"):
        cli.verify_inputs(cli.input_paths(raw), known, root)


def test_verify_inputs_refuses_missing_and_unlisted(fake_raw):
    root, raw, known = fake_raw
    (raw / "trading_days.txt").unlink()
    _write(raw / "prices" / "NIFTY50_2099-01-01.json", b"[]")
    with pytest.raises(cli.InputHashError) as e:
        cli.verify_inputs(cli.input_paths(raw), known, root)
    assert "trading_days.txt: missing" in str(e.value)
    assert "NIFTY50_2099-01-01.json: not listed" in str(e.value)


def test_verify_inputs_requires_index_chunks(fake_raw):
    root, raw, known = fake_raw
    (raw / "prices" / "NIFTY50_2014-01-01.json").unlink()
    with pytest.raises(cli.InputHashError, match="no prices/NIFTY50_"):
        cli.verify_inputs(cli.input_paths(raw), known, root)


def test_input_list_covers_what_the_pipeline_reads():
    # The CLI hashes exactly the files bam.data.store opens for the pipeline.
    assert cli.INPUT_FILES == lr.INPUT_FILES
    assert cli.INDEX_GLOB == "prices/NIFTY50_*.json"


def test_new_run_dir_never_overwrites(tmp_path):
    (tmp_path / "existing").mkdir()
    with pytest.raises(SystemExit, match="never overwritten"):
        cli.new_run_dir("existing", tmp_path)
    assert cli.new_run_dir("fresh_1", tmp_path) == tmp_path / "fresh_1"
    assert not (tmp_path / "fresh_1").exists()  # validated, not created


@pytest.mark.parametrize("bad", ["../escape", "a/b", "a\\b", "", ".hidden", "x" * 101])
def test_new_run_dir_rejects_unsafe_ids(tmp_path, bad):
    with pytest.raises(SystemExit, match="invalid run id"):
        cli.new_run_dir(bad, tmp_path)


def test_run_refuses_before_computing_when_hash_differs(fake_raw, monkeypatch):
    root, raw, known = fake_raw
    (raw / "raw_nse_prices.pkl").write_bytes(b"tampered")
    monkeypatch.setattr(lr, "manifest_hashes", lambda: known)
    monkeypatch.setattr(cli, "compute", lambda *a, **k: pytest.fail("computed despite a hash mismatch"))
    with pytest.raises(cli.InputHashError):
        cli.run("r1", root=root, raw_dir=raw)
    assert not (root / "runs" / "r1").exists()


def test_report_ends_with_disclaimer():
    result = {"run_id": "r", "baseline_window": {"start": "2022-01-03", "end": "2026-10-30", "costs": "net", "fill": "open"},
              "summary": {"bam_cash_2022_2026": {"review_decisions": 1, "cash_review_decisions": 0, "cash_intervals": 0,
                                                 "cash_sessions": 0, "total_sessions": 2, "gross_cagr": 0.1,
                                                 "annual_returns": {2022: 0.1}},
                          "parking_2022_2026": [{"choice": "CASH_0", "cagr": 0.1, "max_drawdown": -0.05,
                                                 "final_wealth": 1.1e6}]},
              "baseline_check": {"passed": False, "checks": [{"check": "x", "regenerated": 1, "protected": 2,
                                                              "result": "FAIL"}]},
              "warnings": [{"kind": "known_limitation", "detail": "d"}]}
    manifest = {"git": {"commit": "abcdef1234", "dirty_files": []}, "python": "3.12.3",
                "packages": {"pandas": "3.1.0", "numpy": "2.5.4"}, "inputs": [1, 2]}
    text = cli.build_report(result, manifest)
    assert text.rstrip().endswith(cli.DISCLAIMER)
    assert "FAIL (0/1)" in text and "- FAIL x: 1 vs protected 2" in text
    assert cli.DISCLAIMER == "Research only, not investment advice. Past results don't predict future returns."


def test_build_result_and_write_outputs_smoke(tmp_path):
    """Structure smoke test of result.json, REPORT.md and the run-folder writer, fed with frames loaded from
    tests/golden (the real numeric checks are in tests/golden/). The 2022 net ledger stands in for every
    ledger slot, so only shapes and serialisation are asserted here, not values."""
    import json

    import pandas as pd

    from bam.engine.ledger import LedgerResult
    from bam.signals.select import SignalResult

    g = lr.GOLDEN
    net = pd.read_csv(g / "bam_2022_2026_step1/BAM_daily_NAV.csv", parse_dates=["date"])
    reviews = pd.read_csv(g / "bam_2022_2026_step1/BAM_review_decisions.csv", parse_dates=["signal_date", "execution_date"])
    led = {lbl: LedgerResult(net, pd.DataFrame(), pd.DataFrame(), [], len(net)) for lbl in ("gross", "net")}
    ledgers = {s: (led, {"status": "smoke"}) for s in ["", "_close", "_2017", "_close_2017", "_2022", "_close_2022"]}

    def study(folder, names):
        frames = {n: pd.read_csv(g / folder / n, parse_dates=["date"] if n == "daily_NAV.csv" else None) for n in names}
        return frames, json.loads((g / folder / "validation.json").read_text(encoding="utf-8"))

    parking = {"bam_2022_2026_parking": study("bam_2022_2026_parking", ["comparison.csv", "daily_NAV.csv",
                   "cash_interval_returns.csv", "parking_trades_and_liquidity.csv", "prelisting_cash_fallbacks.csv"]),
               "bam_2016_2020_parking": study("bam_2016_2020_parking", ["comparison.csv", "daily_NAV.csv"])}
    results = {"signals": SignalResult(reviews, pd.DataFrame({"x": [1]})), "ledgers": ledgers, "parking": parking}

    r = cli.build_result("smoke", results)
    text = json.dumps(r, default=cli._json_default)
    assert json.loads(text)["disclaimer"] == cli.DISCLAIMER
    assert len(r["review_log"]) == 116 and {x["state"] for x in r["review_log"]} == {"equity", "cash"}
    assert sum(x["state"] == "cash" for x in r["review_log"]) == 44
    assert [(c["entry"], c["re_entry"]) for c in r["cash_intervals_2022_2026"]] == lr.PROTECTED_INTERVALS
    assert sum(c["sessions_in_cash"] for c in r["cash_intervals_2022_2026"]) == 446
    assert set(r["cash_intervals_2022_2026"][0]["net_parking_return"]) >= {"CASH_0", "GOLDBEES"}
    assert {x["choice"] for x in r["summary"]["parking_2022_2026"]} >= {c for c, *_ in lr.PROTECTED_PARKING}
    assert any(w["kind"] == "prelisting_cash_fallback" for w in r["warnings"])
    assert len(r["baseline_check"]["checks"]) == 31

    run = tmp_path / "run"
    run.mkdir()
    cli.write_outputs(run, results)
    assert len(list((run / "ledgers").glob("draft_nav_*.csv"))) == 12
    assert (run / "parking/bam_2022_2026_parking/validation.json").is_file()
    manifest = {"git": {"commit": "0" * 40, "dirty_files": []}, "python": "3.12", "inputs": [],
                "packages": {"pandas": pd.__version__, "numpy": "x"}}
    assert cli.build_report(r, manifest).rstrip().endswith(cli.DISCLAIMER)
