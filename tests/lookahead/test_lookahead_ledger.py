"""A10, ledger (synthetic, fast): trades happen only on the execution date of an earlier review, at that
session's own open (or close in the close-fill sensitivity); each valuation is units x that day's close;
nothing after a date changes the ledger up to that date; no fill uses a carried-forward price."""
import numpy as np
import pandas as pd
import pytest

from _lookahead_market import first_review, make_inputs
from bam.analytics import lookahead as la
from bam.engine.costs import STOCK_COST_PER_SIDE
from bam.engine.ledger import PriceTables, run_ledger


@pytest.fixture(scope="module")
def world():
    inp = make_inputs()
    sig = la.build_from_inputs(inp, first_review(inp)).signals
    return inp, sig, PriceTables.from_raw(inp.raw)


@pytest.fixture(scope="module", params=["open", "close"])
def ledger(request, world):
    inp, sig, prices = world
    r = run_ledger(prices, sig, inp.actions, STOCK_COST_PER_SIDE, request.param)
    assert r.complete and not r.issues and len(r.trades) > 50 and r.daily.regime.nunique() == 2
    return request.param, r


def test_trades_on_execution_dates_at_that_sessions_price(world, ledger):
    inp, sig, prices = world
    fill, r = ledger
    assert la.ledger_trade_problems(r.trades, sig, prices, fill) == []
    assert set(r.trades.date) <= set(sig.execution_date)
    assert (sig.signal_date < sig.execution_date).all()


def test_valuations_use_that_days_close(world, ledger):
    inp, sig, prices = world
    assert la.ledger_valuation_problems(ledger[1].daily, ledger[1].trades, inp.actions, prices) == []


@pytest.mark.parametrize("cut", [430, 520, 600, 700])
def test_future_changes_leave_the_past_unchanged(world, ledger, cut):
    inp, sig, prices = world
    fill, r = ledger
    d = inp.days[cut]
    syms = list(prices.close.columns)
    other = run_ledger(la.scramble_prices_after(prices, d, cut), la.scramble_signals_after(sig, d, syms, cut),
                       la.plant_future_actions(inp.actions, d, syms, inp.days, cut), STOCK_COST_PER_SIDE, fill)
    for a, b in [(r.daily, other.daily), (r.trades, other.trades), (r.dividends, other.dividends)]:
        assert la.prefix_differences(a, b, d) == []
    # ...and the scramble does change what follows.
    assert la.prefix_differences(r.daily, other.daily, inp.days[-1]) != []


def test_check_catches_next_day_valuation(world):
    """Negative control: a ledger valued at the next session's close is flagged."""
    inp, sig, prices = world
    leaky = run_ledger(PriceTables(prices.open, prices.close.shift(-1), prices.volume), sig, inp.actions,
                       STOCK_COST_PER_SIDE, "open")
    assert la.ledger_valuation_problems(leaky.daily, leaky.trades, inp.actions, prices) != []


def test_check_catches_next_day_fill(world):
    """Negative control: fills at the next session's open are flagged."""
    inp, sig, prices = world
    leaky = run_ledger(PriceTables(prices.open.shift(-1), prices.close, prices.volume), sig, inp.actions,
                       STOCK_COST_PER_SIDE, "open")
    assert la.ledger_trade_problems(leaky.trades, sig, prices, "open")


@pytest.mark.parametrize("fill", ["open", "close"])
def test_missing_execution_price_stops_instead_of_carrying_forward(world, fill):
    inp, sig, prices = world
    e = sig[sig.target.ne("")].execution_date.iloc[3]
    sym = sig[sig.execution_date.eq(e)].target.iloc[0].split("|")[0]
    tables = {"open": prices.open.copy(), "close": prices.close.copy()}
    tables[fill].loc[e, sym] = np.nan
    r = run_ledger(PriceTables(tables["open"], tables["close"], prices.volume), sig, inp.actions,
                   STOCK_COST_PER_SIDE, fill)
    assert not r.complete and r.issues[0]["date"] == str(e) and sym in r.issues[0]["symbol"]
    assert pd.to_datetime(r.trades.date).max() < e if len(r.trades) else True


def test_zero_volume_stops_instead_of_filling(world):
    inp, sig, prices = world
    e = sig[sig.target.ne("")].execution_date.iloc[2]
    sym = sig[sig.execution_date.eq(e)].target.iloc[0].split("|")[0]
    vol = prices.volume.copy()
    vol.loc[e, sym] = 0
    r = run_ledger(PriceTables(prices.open, prices.close, vol), sig, inp.actions, STOCK_COST_PER_SIDE, "open")
    assert r.issues and r.issues[0]["issue"] == "missing/zero-volume execution price"
