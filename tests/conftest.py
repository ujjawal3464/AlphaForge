"""Shared fixtures. Fixtures that need data/raw/legacy skip when it is absent (it is not in Git)."""
import pytest

import bam.legacy_repro as lr


def pytest_configure(config):
    # pytest.ini's --basetemp lives in the ignored runs/ folder, which a fresh clone (cloud session, CI) lacks.
    (lr.ROOT / "runs").mkdir(exist_ok=True)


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
    """Review log and rankings from the ported src/bam/signals code, on the legacy (v1) inputs the golden
    outputs were made from."""
    _need_data()
    from bam.signals.select import build_signals_from_store
    return build_signals_from_store(data_version="v1")


LEDGER_CONFIGS = [(None, "open"), (None, "close"), ("2017-01-01", "open"), ("2017-01-01", "close"),
                  ("2022-01-01", "open"), ("2022-01-01", "close")]  # same six runs as legacy_repro.STEPS


@pytest.fixture(scope="session")
def ported_ledgers(ported_signals):
    """{legacy suffix: (results by 'gross'/'net', audit summary)} from the ported engine, on ported signals."""
    from bam.data import store
    from bam.engine.ledger import PriceTables, ledger_suffix, run_gross_and_net
    prices = PriceTables.from_raw(store.load_raw_prices())
    actions = store.load_entitlements(version="v1")
    return {ledger_suffix(fill, start): run_gross_and_net(prices, ported_signals.signals, actions, fill, start)
            for start, fill in LEDGER_CONFIGS}


@pytest.fixture(scope="session")
def ported_parking(ported_ledgers):
    """{golden folder name: (frames, validation)} from the ported parking studies on the ported ledgers."""
    from bam.analytics.parking_studies import study_2022, study_early
    from bam.data import store

    def net(suffix):
        return ported_ledgers[suffix][0]["net"].daily.set_index("date")

    etf = store.load_etf_prices()
    return {
        "bam_2022_2026_parking": study_2022(net("_2022"), net("_close_2022"), etf),
        "bam_2016_2020_parking": study_early({2016: (net(""), net("_close")), 2017: (net("_2017"), net("_close_2017"))},
                                             etf, store.load_etf_observations()),
    }
