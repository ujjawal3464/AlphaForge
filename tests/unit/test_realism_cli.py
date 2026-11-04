"""E3 ``bam realism`` on the synthetic market of tests/lookahead/_lookahead_market.py (no real data needed).

Inputs are mocked the way tests/unit/test_snapshot.py does: fake input files whose hashes are the "manifest",
and ``cli.load_realism_inputs`` returning the synthetic market. The charges table here is SYNTHETIC (``syn_``
components, made-up rates, sources at example.invalid); no real rate is used.
"""
import hashlib
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lookahead"))
from _lookahead_market import first_review, make_inputs  # noqa: E402

from bam import cli  # noqa: E402
from bam import legacy_repro as lr  # noqa: E402
from bam.analytics import lookahead as la  # noqa: E402
from bam.engine import charges as ch  # noqa: E402
from bam.engine.costs import STOCK_COST_PER_SIDE  # noqa: E402
from bam.engine.ledger import PriceTables  # noqa: E402
from bam.engine.realism import with_and_without  # noqa: E402

START = "2015-11-01"  # the synthetic market runs 2014-2016; the default 2022 start has no reviews in it
SYN_SRC = "https://example.invalid/synthetic,SYNTHETIC test table not a real source,2026-11-04"
SYN_ROWS = [f"syn_turnover_tax,both,value,0.1,percent,no,2014-01-01,2026-12-31,{SYN_SRC}",
            f"syn_brokerage,both,per_order,20,inr,yes,2014-01-01,2026-12-31,{SYN_SRC}",
            f"gst,both,value,18,percent,no,2014-01-01,2026-12-31,{SYN_SRC}"]


def write_rates(path, rows=SYN_ROWS):
    path.write_text("\n".join([",".join(ch.COLUMNS), *rows]) + "\n", encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def world():
    inp = make_inputs()
    return PriceTables.from_raw(inp.raw), la.build_from_inputs(inp, first_review(inp)).signals, inp.actions


@pytest.fixture
def fake_root(tmp_path, world, monkeypatch):
    raw = tmp_path / "data" / "raw" / "legacy"
    files = []
    for f in cli.REALISM_INPUT_FILES + ["prices/NIFTY50_2014-01-01.json"]:
        p = raw / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(f.encode())
        files.append(p)
    known = {p.relative_to(tmp_path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    monkeypatch.setattr(lr, "manifest_hashes", lambda: known)
    calls = []
    monkeypatch.setattr(cli, "load_realism_inputs", lambda raw_dir, version: calls.append(version) or world)
    return tmp_path, raw, calls


def test_realism_writes_its_folder(fake_root, world):
    root, raw, calls = fake_root
    out = cli.realism("real1", START, root=root, raw_dir=raw)
    assert out == root / "runs" / "real1" and calls == ["v2"]  # default data version
    assert sorted(p.name for p in out.iterdir()) == ["REALISM.md", "manifest.json", "realism.csv"]
    table = pd.read_csv(out / "realism.csv")
    want = with_and_without(*world, STOCK_COST_PER_SIDE, "open", START)
    assert table.variant.tolist() == ["baseline", "settlement", "whole_shares", "both"]
    assert table.end_value.tolist() == pytest.approx(want.end_value.tolist(), rel=1e-12)
    assert table.cagr.tolist() == pytest.approx(want.cagr.tolist(), rel=1e-12)
    md = (out / "REALISM.md").read_text(encoding="utf-8")
    assert md.rstrip().endswith(cli.DISCLAIMER) and "Sensitivity only" in md
    assert "| baseline | proportional rate | 0 |" in md and "No charges table was given" in md
    assert "Capacity not checked" in md and "## What each effect is" in md
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["kind"] == "bam realism" and m["data_version"] == "v2" and m["rates"] is None
    assert len(m["inputs"]) == 5 and all(i["matches_manifest"] for i in m["inputs"])
    assert m["inputs_checked_against"] == "docs/DATA_MANIFEST.md" and len(m["corrections"]) == 1
    assert {o["path"] for o in m["outputs"]} == {"REALISM.md", "realism.csv"}
    for o in m["outputs"]:
        assert o["sha256"] == lr.sha256(out / o["path"])
    assert "commit" in m["git"] and "dirty_files" in m["git"] and m["disclaimer"] == cli.DISCLAIMER
    e = m["effects"]
    assert (e["start"], e["fill"], e["stock_cost_per_side"], e["slippage_bps"], e["max_volume_share"]) == (
        START, "open", STOCK_COST_PER_SIDE, [], None)
    assert [v["variant"] for v in e["variants"]] == table.variant.tolist()
    assert e["variants"][3] == {"variant": "both", "settlement": True, "whole_shares": True,
                                "costs": "proportional rate", "slippage_bps": 0.0, "max_volume_share": None}
    assert m["caveats"] and m["caveats"][0].startswith("Sensitivity only")


def test_realism_slippage_capacity_and_rates(fake_root, world, tmp_path, monkeypatch):
    root, raw, _ = fake_root
    monkeypatch.setattr(cli, "CAPACITY_LISTED", 3)
    rates = write_rates(tmp_path / "synthetic_charges_TEST_ONLY.csv")
    out = cli.realism("real2", START, "close", [5, 10, 25], 0.05, rates, root=root, raw_dir=raw, data_version="v1")
    table = pd.read_csv(out / "realism.csv")
    assert table.variant.tolist() == ["baseline", "settlement", "whole_shares", "both", "slippage_5bps",
                                      "slippage_10bps", "slippage_25bps", "real_charges", "all_effects",
                                      "all_effects_slippage_5bps", "all_effects_slippage_10bps",
                                      "all_effects_slippage_25bps"]
    want = with_and_without(*world, STOCK_COST_PER_SIDE, "close", START, slippage_bps=[5, 10, 25],
                            max_volume_share=0.05, rates=ch.load_rates(rates))
    assert table.end_value.tolist() == pytest.approx(want.end_value.tolist(), rel=1e-12)
    assert table.capacity_flags.tolist() == want.capacity_flags.tolist() and table.capacity_flags.gt(0).all()
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["data_version"] == "v1" and m["corrections"] == []
    assert m["rates"]["sha256"] == hashlib.sha256(rates.read_bytes()).hexdigest()
    assert m["rates"]["span"] == ["2014-01-01", "2026-12-31"]
    assert m["effects"]["slippage_bps"] == [5.0, 10.0, 25.0] and m["effects"]["max_volume_share"] == 0.05
    assert m["effects"]["fill"] == "close"
    md = (out / "REALISM.md").read_text(encoding="utf-8")
    assert "## Capacity flags (baseline fills, above 0.05 x volume)" in md
    assert "| Date | Symbol | Side | Units | Volume | Units / volume |" in md
    n = int(table.capacity_flags.iloc[0])
    assert n > 3 and f"{n - 3} more flagged baseline trades not listed." in md  # synthetic volumes are small
    assert md.count(" | buy | ") + md.count(" | sell | ") == 3
    assert "No charges table" not in md and "| real_charges | real charges table | 0 |" in md
    assert md.rstrip().endswith(cli.DISCLAIMER)


def test_realism_refuses_existing_folder(fake_root):
    root, raw, calls = fake_root
    (root / "runs" / "exists").mkdir(parents=True)
    with pytest.raises(SystemExit, match="never overwritten"):
        cli.realism("exists", START, root=root, raw_dir=raw)
    assert calls == [] and list((root / "runs" / "exists").iterdir()) == []


def test_realism_refuses_a_changed_input(fake_root):
    root, raw, calls = fake_root
    (raw / "parsed_entitlements.csv").write_bytes(b"edited")
    with pytest.raises(cli.InputHashError):
        cli.realism("hash", START, root=root, raw_dir=raw)
    assert calls == [] and not (root / "runs" / "hash").exists()


def test_realism_refuses_inputs_changed_during_the_run(fake_root, monkeypatch):
    root, raw, _ = fake_root
    real = cli.verify_inputs
    seen = []

    def verify(paths, known, r):
        seen.append(1)
        if len(seen) == 2:
            (raw / "trading_days.txt").write_bytes(b"edited")
        return real(paths, known, r)
    monkeypatch.setattr(cli, "verify_inputs", verify)
    with pytest.raises(cli.InputHashError):
        cli.realism("during", START, root=root, raw_dir=raw)
    assert not (root / "runs" / "during").exists()


@pytest.mark.parametrize("case", ["bad_table", "missing_table", "outside_span", "bad_slippage", "bad_share",
                                  "repeated_slippage", "no_reviews"])
def test_realism_refusals_write_nothing(fake_root, tmp_path, case):
    root, raw, _ = fake_root
    kw = {}
    if case == "bad_table":
        kw["rates_path"] = write_rates(tmp_path / "bad.csv", ["syn_x,both,value,0.1,percent,no,2014-01-01,2026-12-31,,,"])
    elif case == "missing_table":
        kw["rates_path"] = tmp_path / "nope.csv"
    elif case == "outside_span":
        kw["rates_path"] = write_rates(tmp_path / "late.csv", [r.replace("2014-01-01", "2016-01-01") for r in SYN_ROWS])
    elif case == "bad_slippage":
        kw["slippage_bps"] = [-5]
    elif case == "bad_share":
        kw["max_volume_share"] = 1.5
    elif case == "repeated_slippage":
        kw["slippage_bps"] = [5, 5]
    start = "2030-01-01" if case == "no_reviews" else START
    with pytest.raises(SystemExit, match="Refusing to run realism"):
        cli.realism(case, start, root=root, raw_dir=raw, **kw)
    assert not (root / "runs" / case).exists()


def test_realism_argument_parsing(fake_root, monkeypatch):
    seen = {}

    def fake(run_id, start, fill, slippage_bps, max_volume_share, rates, **k):
        seen.update(run_id=run_id, start=start, fill=fill, slippage_bps=slippage_bps,
                    max_volume_share=max_volume_share, rates=rates, **k)
        pytest.skip("stop after parsing")
    monkeypatch.setattr(cli, "realism", fake)
    with pytest.raises(pytest.skip.Exception):
        cli.main(["realism"])
    assert (seen["start"], seen["fill"], seen["slippage_bps"], seen["max_volume_share"], seen["rates"],
            seen["data_version"]) == ("2022-01-01", "open", [], None, None, "v2")
    assert seen["run_id"].startswith("realism_")
    argv = ["realism", "--start", "2017-01-01", "--fill", "close", "--slippage-bps", "5", "10", "25",
            "--max-volume-share", "0.05", "--rates", "x.csv", "--data-version", "v1", "--run-id", "r1"]
    with pytest.raises(pytest.skip.Exception):
        cli.main(argv)
    assert (seen["run_id"], seen["start"], seen["fill"], seen["slippage_bps"], seen["max_volume_share"],
            seen["rates"], seen["data_version"], seen["argv"]) == (
        "r1", "2017-01-01", "close", [5.0, 10.0, 25.0], 0.05, Path("x.csv"), "v1", argv)
    for bad in (["realism", "--start", "01-01-2022"], ["realism", "--fill", "vwap"],
                ["realism", "--slippage-bps"], ["realism", "--slippage-bps", "five"],
                ["realism", "--data-version", "v3"]):
        with pytest.raises(SystemExit):
            cli.main(bad)


def test_realism_main_prints_and_returns(fake_root, monkeypatch, capsys):
    root, raw, _ = fake_root
    real = cli.realism
    monkeypatch.setattr(cli, "realism", lambda *a, **k: real(*a, **{**k, "root": root, "raw_dir": raw}))
    assert cli.main(["realism", "--start", START, "--run-id", "printed", "--slippage-bps", "10"]) == 0
    text = capsys.readouterr().out
    assert "baseline: CAGR" in text and "slippage_10bps: CAGR" in text and text.rstrip().endswith(cli.DISCLAIMER)
    m = json.loads((root / "runs" / "printed" / "manifest.json").read_text(encoding="utf-8"))
    assert m["command"] == "bam realism --start 2015-11-01 --run-id printed --slippage-bps 10"
