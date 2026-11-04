"""E1 on real data: the realism ledger with every effect off equals the frozen ledger on the six legacy ledger
runs, and the with/without table for the 2022-26 headline cohort (BAM + cash, open fill, net of stock costs).

Needs data/raw/legacy (not in Git), so it skips in the cloud. Run with ``-s`` to see the table.
"""
import json

import pandas as pd
import pytest

from conftest import LEDGER_CONFIGS
from bam.engine.costs import STOCK_COST_PER_SIDE
from bam.engine.ledger import ledger_suffix
from bam.engine.realism import run_ledger_realistic, with_and_without

SUFFIXES = [ledger_suffix(fill, start) for start, fill in LEDGER_CONFIGS]
RATES = {"gross": 0.0, "net": STOCK_COST_PER_SIDE}  # as bam.engine.ledger.run_gross_and_net


@pytest.fixture(scope="module")
def market():
    from bam.data import store
    from bam.engine.ledger import PriceTables
    return PriceTables.from_raw(store.load_raw_prices()), store.load_entitlements(version="v1")


@pytest.mark.golden
@pytest.mark.parametrize("label", ["gross", "net"])
@pytest.mark.parametrize("config", LEDGER_CONFIGS, ids=[s or "default" for s in SUFFIXES])
def test_all_off_equals_frozen_ledger(ported_signals, ported_ledgers, market, config, label):
    start, fill = config
    frozen = ported_ledgers[ledger_suffix(fill, start)][0][label]
    prices, actions = market
    real = run_ledger_realistic(prices, ported_signals.signals, actions, RATES[label], fill=fill, start=start)
    for kind in ("daily", "trades", "dividends"):
        assert getattr(real, kind).to_csv(index=False) == getattr(frozen, kind).to_csv(index=False), kind
    assert real.issues == frozen.issues == [] and real.complete


@pytest.mark.golden
def test_with_and_without_2022_headline(ported_signals, market):
    prices, actions = market
    table = with_and_without(prices, ported_signals.signals, actions, STOCK_COST_PER_SIDE, "open", "2022-01-01")
    with pd.option_context("display.width", 200, "display.max_columns", None, "display.float_format", "{:,.6f}".format):
        print("\nE1 with/without, BAM + cash 2022-26, open fill, stock cost 0.175% a side (pre-tax):")
        print(table.to_string(index=False))
        print("Research only, not investment advice. Past results don't predict future returns.")
    assert table.variant.tolist() == ["baseline", "settlement", "whole_shares", "both"]
    assert table.complete.all()
    base = table.iloc[0]
    assert round(base.end_value, 2) == 3390302.50                 # protected ending value
    assert round(base.cagr * 100, 2) == 28.82 and round(-base.max_drawdown * 100, 2) == 22.75


# --- E3: the bam realism command on real data ------------------------------------------------------------

def _protected_baseline(table):
    """The baseline row of a 2022-start realism run equals docs/STRATEGY_RULES.md section 3 (BAM + cash)."""
    base = table.set_index("variant").loc["baseline"]
    assert bool(base.complete) and base.start == "2022-01-03" and base.end == "2026-10-30"
    assert round(base.end_value, 2) == 3390302.50
    assert round(base.cagr * 100, 2) == 28.82 and round(-base.max_drawdown * 100, 2) == 22.75
    return base


@pytest.mark.golden
def test_bam_realism_command_baseline_is_protected():
    from conftest import _need_data
    from bam import cli
    from bam import legacy_repro as lr
    _need_data()
    out = cli.realism(lr.default_run_id("pytest_realism"))  # defaults: --start 2022-01-01, open fill, data v2
    table = pd.read_csv(out / "realism.csv")
    assert table.variant.tolist() == ["baseline", "settlement", "whole_shares", "both"]
    _protected_baseline(table)
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["data_version"] == "v2" and m["rates"] is None and all(i["matches_manifest"] for i in m["inputs"])
    assert (out / "REALISM.md").read_text(encoding="utf-8").rstrip().endswith(cli.DISCLAIMER)


@pytest.mark.golden
def test_bam_realism_command_with_slippage_and_capacity():
    from conftest import _need_data
    from bam import cli
    from bam import legacy_repro as lr
    _need_data()
    run_id = lr.default_run_id("pytest_realism_slippage")
    assert cli.main(["realism", "--slippage-bps", "5", "10", "25", "--max-volume-share", "0.05",
                     "--run-id", run_id]) == 0
    table = pd.read_csv(lr.ROOT / "runs" / run_id / "realism.csv")
    with pd.option_context("display.width", 250, "display.max_columns", None, "display.float_format", "{:,.6f}".format):
        print("\nE3 bam realism, BAM + cash 2022-26, open fill, stock cost 0.175% a side (pre-tax):")
        print(table.to_string(index=False))
        print("Research only, not investment advice. Past results don't predict future returns.")
    assert table.variant.tolist() == ["baseline", "settlement", "whole_shares", "both", "slippage_5bps",
                                      "slippage_10bps", "slippage_25bps"]
    assert table.complete.all()
    base = _protected_baseline(table)
    slip = table.set_index("variant").loc[["slippage_5bps", "slippage_10bps", "slippage_25bps"]]
    assert (slip.end_value < base.end_value).all() and (slip.slippage_total > 0).all()
