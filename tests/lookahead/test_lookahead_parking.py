"""A10, parking (synthetic, fast): ETF trades only on the first cash / first equity session (the execution
date of an earlier review), at that session's own price with volume; nothing after a date changes the
parking path up to it."""
import numpy as np
import pandas as pd
import pytest

from _lookahead_market import first_review, make_inputs
from bam.analytics import lookahead as la
from bam.engine.costs import STOCK_COST_PER_SIDE
from bam.engine.ledger import PriceTables, run_ledger
from bam.engine.parking import ParkingInputs, prepare_prices, simulate

CHOICES = [(), ("GOLD",), ("LATE",), ("GOLD", "LATE")]


@pytest.fixture(scope="module")
def world():
    inp = make_inputs()
    sig = la.build_from_inputs(inp, first_review(inp)).signals
    prices = PriceTables.from_raw(inp.raw)
    bases = {f: run_ledger(prices, sig, inp.actions, STOCK_COST_PER_SIDE, f).daily.set_index("date")
             for f in ("open", "close")}
    days = bases["open"].index
    rng = np.random.default_rng(5)
    frames = []
    for sym, listed in [("GOLD", 0), ("LATE", len(days) // 2)]:  # LATE lists halfway: earlier legs stay cash
        c = 50 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, len(days))))
        frames.append(pd.DataFrame({"symbol": sym, "date": days, "open": c * (1 + rng.normal(0, 0.003, len(days))),
                                    "close": c, "volume": 1e5}).iloc[listed:])
    etf = pd.concat(frames, ignore_index=True)
    return sig, bases, etf


def _run(bases, etf, names, fill, base=None):
    base_open = bases["open"] if base is None else base
    base_close = bases["close"] if base is None else base
    price, first = prepare_prices(etf, ["GOLD", "LATE"], base_open.index)
    return simulate(ParkingInputs(base_open, base_close, price, first), names, base_open.index[0], fill, 0.0005)


@pytest.mark.parametrize("fill", ["open", "close"])
@pytest.mark.parametrize("names", CHOICES, ids=["cash", "gold", "late", "pair"])
def test_trades_only_on_switch_sessions_at_that_sessions_price(world, fill, names):
    sig, bases, etf = world
    d, ints, t, f = _run(bases, etf, names, fill)
    if names:
        assert len(t) >= 2 and t.side.eq("sell").any()
    assert la.parking_trade_problems(t, bases[fill], etf, sig, fill, start=bases[fill].index[0]) == []


@pytest.mark.parametrize("cut", [0.3, 0.5, 0.8])
@pytest.mark.parametrize("fill", ["open", "close"])
def test_future_changes_leave_the_past_unchanged(world, fill, cut):
    sig, bases, etf = world
    base = bases[fill]
    d = base.index[int(len(base) * cut)]
    a = _run(bases, etf, ("GOLD", "LATE"), fill, base)
    b = _run(bases, la.scramble_etf_after(etf, d, 3), ("GOLD", "LATE"), fill, la.scramble_base_after(base, d, 3))
    assert la.prefix_differences(a[0], b[0], d) == []       # daily NAV
    assert la.prefix_differences(a[2], b[2], d) == []       # trades
    assert la.prefix_differences(a[0], b[0], base.index[-1]) != []


def test_check_catches_a_trade_at_the_wrong_price(world):
    sig, bases, etf = world
    _, _, t, _ = _run(bases, etf, ("GOLD",), "open")
    bad = t.copy()
    bad.loc[0, "price"] = bad.price.iloc[0] * 1.01
    assert len(la.parking_trade_problems(bad, bases["open"], etf, sig, "open", bases["open"].index[0])) == 1


def test_missing_entry_open_is_not_filled(world):
    sig, bases, etf = world
    _, _, t, _ = _run(bases, etf, ("GOLD",), "open")
    entry = t[t.side.eq("buy")].date.iloc[1]
    e = etf.copy()
    e.loc[e.symbol.eq("GOLD") & e.date.eq(entry), "open"] = np.nan
    with pytest.raises(ValueError, match="missing entry open"):
        _run(bases, e, ("GOLD",), "open")


@pytest.mark.xfail(strict=True, reason=(
    "Guard gap (not look-ahead): with the close-fill sensitivity, parking fills read the close column after "
    "prepare_prices has carried closes forward up to 5 sessions for marking. A session with volume but no "
    "close is therefore filled at an earlier close instead of being reported unavailable (hard rule 3). "
    "Open fills, the frozen rule, are not affected. The real-data test checks no such fill happens in the "
    "saved data. Not fixed: rules frozen; see docs/A10_LOOKAHEAD.md."))
def test_close_fill_with_no_close_that_day_is_not_filled(world):
    sig, bases, etf = world
    _, _, t, _ = _run(bases, etf, ("GOLD",), "close")
    entry = t[t.side.eq("buy")].date.iloc[1]
    e = etf.copy()
    e.loc[e.symbol.eq("GOLD") & e.date.eq(entry), "close"] = np.nan  # volume still > 0
    with pytest.raises(ValueError):
        _run(bases, e, ("GOLD",), "close")


def test_stale_marks_are_reported(world):
    sig, bases, etf = world
    _, _, t, _ = _run(bases, etf, ("GOLD",), "open")
    entry = t[t.side.eq("buy")].date.iloc[0]
    held = bases["open"].index[bases["open"].index.get_loc(entry) + 1]
    e = etf.copy()
    e.loc[e.symbol.eq("GOLD") & e.date.eq(held), "close"] = np.nan
    d, _, t2, _ = _run(bases, e, ("GOLD",), "open")
    stale = la.parking_stale_marks(d, t2, e)
    assert stale.date.tolist() == [held] and stale.asset.tolist() == ["GOLD"]


@pytest.mark.parametrize("factor", [0.01, 3.0, 100.0])
def test_rescaled_etf_history_leaves_parking_nav_unchanged(world, factor):
    """reconciled_etf_prices.csv is adjusted for ETF splits, including splits after a given date. A constant
    rescaling of an ETF's history (what a later split does) must not change the parking NAV path."""
    sig, bases, etf = world
    a = _run(bases, etf, ("GOLD", "LATE"), "open")
    e = etf.copy()
    e.loc[e.symbol.eq("GOLD"), ["open", "close"]] *= factor
    b = _run(bases, e, ("GOLD", "LATE"), "open")
    assert np.allclose(a[0].nav, b[0].nav, rtol=1e-12, atol=1e-6)
    assert a[2].date.tolist() == b[2].date.tolist()
