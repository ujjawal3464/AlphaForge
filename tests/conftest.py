"""Shared fixtures. Fixtures that need data/raw/legacy skip when it is absent (it is not in Git)."""
import pytest

import bam.legacy_repro as lr


def _need_data():
    if not (lr.RAW / "raw_nse_prices.pkl").exists():
        pytest.skip("data/raw/legacy is not present (not in Git); see docs/DATA_MANIFEST.md")


@pytest.fixture(scope="session")
def repro():
    """One full legacy reproduction per session, in a new runs/pytest_golden_<time>/ folder."""
    _need_data()
    return lr.reproduce(lr.default_run_id("pytest_golden"))


@pytest.fixture(scope="session")
def ported_signals():
    """Review log and rankings from the ported src/bam/signals code."""
    _need_data()
    from bam.signals.select import build_signals_from_store
    return build_signals_from_store()
