"""A8 port check: src/bam/signals must reproduce the legacy signal outputs byte for byte."""
import pytest

import bam.legacy_repro as lr


@pytest.mark.golden
def test_ported_signals_match_golden_file(ported_signals):
    gold = (lr.RAW / "draft_bam_signals.csv").read_bytes()
    assert ported_signals.signals.to_csv(index=False).encode() == gold


@pytest.mark.golden
def test_ported_rankings_match_legacy_run(ported_signals, repro):
    legacy = (lr.ROOT / "runs" / repro["run_id"] / "work" / "draft_signal_inputs.csv").read_bytes()
    assert ported_signals.rankings.to_csv(index=False).encode() == legacy
