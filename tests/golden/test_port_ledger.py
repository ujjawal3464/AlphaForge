"""A8b port check: src/bam/engine/ledger.py must reproduce the legacy ledger outputs byte for byte."""
import json

import pandas as pd
import pytest

import bam.legacy_repro as lr
from conftest import LEDGER_CONFIGS
from bam.engine.ledger import ledger_suffix

SUFFIXES = [ledger_suffix(fill, start) for start, fill in LEDGER_CONFIGS]


def _legacy(repro, name):
    return (lr.ROOT / "runs" / repro["run_id"] / "work" / name).read_bytes()


@pytest.mark.golden
@pytest.mark.parametrize("suffix", SUFFIXES, ids=[s or "default" for s in SUFFIXES])
@pytest.mark.parametrize("label", ["gross", "net"])
@pytest.mark.parametrize("kind", ["nav", "trades", "dividends"])
def test_ported_ledger_file(ported_ledgers, repro, suffix, label, kind):
    result = ported_ledgers[suffix][0][label]
    frame = {"nav": result.daily, "trades": result.trades, "dividends": result.dividends}[kind]
    assert frame.to_csv(index=False).encode() == _legacy(repro, f"draft_{kind}_{label}{suffix}.csv")


@pytest.mark.golden
@pytest.mark.parametrize("suffix", SUFFIXES, ids=[s or "default" for s in SUFFIXES])
def test_ported_ledger_audit(ported_ledgers, repro, suffix):
    summary = ported_ledgers[suffix][1]
    # Text compare: the legacy script's Path.write_text turns "\n" into the OS line ending ("\r\n" on Windows).
    legacy = _legacy(repro, f"draft_ledger_audit{suffix}.json").decode().replace("\r\n", "\n")
    assert json.dumps(summary, indent=2) == legacy
    assert all(not summary[k]["issues"] and summary[k]["complete_price_path"] for k in ("gross", "net"))


@pytest.mark.golden
def test_ported_2022_nav_matches_golden_step1(ported_ledgers):
    """Directly against tests/golden (not via a legacy run): the BAM + cash 2022-26 daily NAV."""
    net = ported_ledgers["_2022"][0]["net"].daily
    gold = pd.read_csv(lr.GOLDEN / "bam_2022_2026_step1" / "BAM_daily_NAV.csv")
    ok, why = lr.compare_frames(pd.read_csv(pd.io.common.StringIO(net.to_csv(index=False))), gold)
    assert ok, why
    assert round(net.nav.iloc[-1], 2) == 3390302.50  # protected ending value
