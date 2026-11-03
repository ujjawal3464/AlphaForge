"""A8c port check: src/bam parking studies must reproduce the legacy parking folders.

Byte-identical against the legacy run made in this session, and numerically equal against tests/golden.
"""
import io
import json

import pandas as pd
import pytest

import bam.legacy_repro as lr

FILES = [(g.split("/")[2], g.split("/")[3]) for g, _ in lr.GOLDEN_PAIRS if "_parking/" in g]


def _ported(ported_parking, folder, name):
    frames, validation = ported_parking[folder]
    if name == "validation.json":
        return json.dumps(validation, indent=2, default=str)
    return frames[name].to_csv(index=False)


@pytest.mark.golden
@pytest.mark.parametrize("folder,name", FILES, ids=[f"{f}/{n}" for f, n in FILES])
def test_ported_parking_matches_legacy_run(ported_parking, repro, folder, name):
    legacy = (lr.ROOT / "runs" / repro["run_id"] / "outputs" / folder / name).read_bytes()
    ported = _ported(ported_parking, folder, name)
    if name.endswith(".json"):  # legacy Path.write_text uses the OS line ending
        assert ported == legacy.decode().replace("\r\n", "\n")
    else:
        assert ported.encode() == legacy


@pytest.mark.golden
@pytest.mark.parametrize("folder,name", FILES, ids=[f"{f}/{n}" for f, n in FILES])
def test_ported_parking_matches_golden(ported_parking, folder, name):
    gold = lr.GOLDEN / folder / name
    ported = _ported(ported_parking, folder, name)
    if name.endswith(".json"):
        ok, why = lr.compare_json(json.loads(ported), json.loads(gold.read_text()))
    else:
        ok, why = lr.compare_frames(pd.read_csv(io.StringIO(ported), low_memory=False), pd.read_csv(gold, low_memory=False))
    assert ok, why
