"""Fast unit tests of the ledger on a tiny synthetic market (no market data needed)."""
import numpy as np
import pandas as pd
import pytest

from bam.engine.ledger import PriceTables, equal_weight_target_value, ledger_suffix, run_ledger

DAYS = pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"])
NO_ACTIONS = pd.DataFrame({"symbol": pd.Series(dtype=str), "date": pd.Series(dtype="datetime64[ns]"),
                           "share_multiplier": pd.Series(dtype=float), "cash_per_share": pd.Series(dtype=float),
                           "review": pd.Series(dtype=str)})


def market(open_a=(100, 100, 100, 100), close_a=(100, 110, 110, 110), vol_a=(1, 1, 1, 1)):
    t = lambda a, b: pd.DataFrame({"A": a, "B": b}, index=DAYS, dtype=float)  # noqa: E731
    return PriceTables(t(open_a, (50, 50, 50, 50)), t(close_a, (50, 50, 50, 50)), t(vol_a, (1, 1, 1, 1)))


def signals(*rows):
    return pd.DataFrame(rows, columns=["execution_date", "target"]).assign(execution_date=lambda d: pd.to_datetime(d.execution_date))


def actions(*rows):
    return pd.DataFrame(rows, columns=["symbol", "date", "share_multiplier", "cash_per_share", "review"]).assign(
        date=lambda d: pd.to_datetime(d.date))


def test_target_value_pays_costs_from_wealth():
    assert equal_weight_target_value(1000.0, {"A": 0.0}, ["A"], ["A"], 0.0) == pytest.approx(1000.0)
    # all cash -> buy: v + r v = wealth
    assert equal_weight_target_value(1000.0, {"A": 0.0}, ["A"], ["A"], 0.01) == pytest.approx(1000 / 1.01)
    assert equal_weight_target_value(1000.0, {"A": 0.0}, [], ["A"], 0.01) == 0.0


def test_buy_at_open_value_at_close_with_cost():
    r = run_ledger(market(), signals(("2024-01-01", "A|B")), NO_ACTIONS, rate=0.01)
    d0, d1 = r.daily.iloc[0], r.daily.iloc[1]
    invested = 1e6 / 1.01
    assert d0.cost == pytest.approx(invested * 0.01) and d0.turnover == pytest.approx(invested)
    assert d0.nav == pytest.approx(invested)                       # closes equal opens on day 1
    assert d1.nav == pytest.approx(invested / 2 * 1.10 + invested / 2)  # A +10%, B flat
    assert d1.regime == "equity" and d1.holdings == "A|B" and r.complete and not r.issues


def test_close_fill_and_cash_regime():
    r = run_ledger(market(), signals(("2024-01-01", "A"), ("2024-01-03", "")), NO_ACTIONS, rate=0.0, fill="close")
    assert r.daily.nav.tolist() == pytest.approx([1e6, 1.1e6, 1.1e6, 1.1e6])
    assert r.daily.regime.tolist() == ["equity", "equity", "cash", "cash"]
    assert r.trades.price.tolist() == [100.0, 110.0]  # bought and sold at closes


def test_dividend_and_split_on_ex_date():
    acts = actions(("A", "2024-01-02", 2.0, 0.0, ""), ("A", "2024-01-03", 1.0, 1.0, ""))
    r = run_ledger(market(), signals(("2024-01-01", "A")), acts, rate=0.0)
    assert r.dividends.amount.tolist() == pytest.approx([20000.0])  # 10,000 units after a 1:2 split, Rs 1 each
    assert r.daily.cash.iloc[2] == pytest.approx(20000.0)


def test_review_flag_stops_the_ledger():
    acts = actions(("A", "2024-01-03", 1.0, 0.0, "unparsed scheme of arrangement"))
    r = run_ledger(market(), signals(("2024-01-01", "A")), acts, rate=0.0)
    assert len(r.daily) == 2 and not r.complete
    assert r.issues == [{"date": "2024-01-03 00:00:00", "symbol": "A", "issue": "unparsed scheme of arrangement"}]


def test_action_on_unheld_stock_is_ignored():
    acts = actions(("B", "2024-01-02", 1.0, 0.0, "needs review"))
    assert run_ledger(market(), signals(("2024-01-01", "A")), acts, rate=0.0).complete


def test_no_fill_without_volume_or_price():
    r = run_ledger(market(vol_a=(0, 1, 1, 1)), signals(("2024-01-01", "A")), NO_ACTIONS, rate=0.0)
    assert r.daily.empty and r.issues[0]["issue"] == "missing/zero-volume execution price"
    r = run_ledger(market(close_a=(100, np.nan, 110, 110)), signals(("2024-01-01", "A")), NO_ACTIONS, rate=0.0)
    assert len(r.daily) == 1 and r.issues[0]["issue"] == "missing held closing valuation"


def test_start_date_and_bad_fill():
    r = run_ledger(market(), signals(("2024-01-01", "A"), ("2024-01-03", "B")), NO_ACTIONS, rate=0.0, start="2024-01-02")
    assert r.daily.date.iloc[0] == pd.Timestamp("2024-01-03") and r.sessions == 2
    with pytest.raises(ValueError):
        run_ledger(market(), signals(("2024-01-01", "A")), NO_ACTIONS, rate=0.0, fill="vwap")


def test_ledger_suffix():
    assert [ledger_suffix(), ledger_suffix("close"), ledger_suffix("open", "2017-01-01"),
            ledger_suffix("close", "2022-01-01")] == ["", "_close", "_2017", "_close_2022"]
