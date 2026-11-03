"""Fast unit tests of the parking simulator on a 5-day synthetic BAM path (no market data needed)."""
import numpy as np
import pandas as pd
import pytest

from bam.engine.parking import ParkingInputs, prepare_prices, simulate

DAYS = pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])


def base(navs=(1.0e6, 1.1e6, 1.1e6, 1.1e6, 1.21e6), regimes=("equity", "cash", "cash", "equity", "equity")):
    return pd.DataFrame({"nav": navs, "regime": regimes}, index=DAYS)


def etf(symbol="GOLD", opens=(10, 10, 11, 12, 12), closes=(10, 10.5, 11.5, 12, 12), vols=(5, 5, 5, 5, 5), dates=DAYS):
    return pd.DataFrame({"symbol": symbol, "date": dates, "open": opens, "close": closes, "volume": vols})


def inputs(etf_frame, assets, b=None):
    b = base() if b is None else b
    price, first = prepare_prices(etf_frame, assets, b.index)
    return ParkingInputs(b, b, price, first)


def test_cash_choice_reproduces_ledger():
    d, ints, t, f = simulate(inputs(etf(), ["GOLD"]), (), DAYS[0], "open", 0.001)
    assert d.nav.tolist() == pytest.approx(base().nav.tolist())
    assert t.empty and f.empty and ints.exit_capital.tolist() == pytest.approx([1.1e6])


def test_buy_open_mark_close_sell_open_with_costs():
    c = 0.01
    d, ints, t, f = simulate(inputs(etf(), ["GOLD"]), ("GOLD",), DAYS[0], "open", c)
    q = 1.1e6 / (1 + c) / 10                 # bought on 01-02 at the open (10), cost paid from capital
    assert t.side.tolist() == ["buy", "sell"] and t.units.iloc[0] == pytest.approx(q)
    assert d.nav.iloc[1] == pytest.approx(q * 10.5)        # marked at the close
    assert d.nav.iloc[2] == pytest.approx(q * 11.5)
    exit_value = q * 12 * (1 - c)                           # sold 01-04 at the open (12)
    assert ints.exit_capital.iloc[0] == pytest.approx(exit_value)
    assert d.nav.iloc[3] == pytest.approx(exit_value * 1.0)  # ledger return on 01-04 is 0%
    assert d.nav.iloc[4] == pytest.approx(exit_value * 1.1)  # then BAM's +10%
    assert t.day_volume_fraction.tolist() == pytest.approx([q / 5, q / 5])


def test_fifty_fifty_and_prelisting_fallback():
    two = pd.concat([etf("GOLD"), etf("SILV", dates=DAYS + pd.Timedelta(days=2))])  # SILV lists on 01-03
    d, ints, t, f = simulate(inputs(two, ["GOLD", "SILV"]), ("GOLD", "SILV"), DAYS[0], "open", 0.0)
    assert f.asset.tolist() == ["SILV"] and f.allocation.iloc[0] == pytest.approx(0.55e6)
    assert t[t.side.eq("buy")].asset.tolist() == ["GOLD"]  # SILV's half stays cash, no substitute
    assert d.nav.iloc[2] == pytest.approx(0.55e6 + 0.055e6 * 11.5)


def test_missing_entry_price_makes_choice_unavailable():
    with pytest.raises(ValueError, match="missing entry open"):
        simulate(inputs(etf(vols=(5, 0, 5, 5, 5)), ["GOLD"]), ("GOLD",), DAYS[0], "open", 0.0)


def test_marks_carry_forward_but_fills_do_not():
    closes = (10, 10.5, np.nan, 12, 12)
    d, *_ = simulate(inputs(etf(closes=closes), ["GOLD"]), ("GOLD",), DAYS[0], "open", 0.0)
    assert d.nav.iloc[2] == pytest.approx(d.nav.iloc[1])  # 01-03 marked at 01-02's close
    opens = (10, 10, 11, np.nan, 12)
    with pytest.raises(ValueError, match="missing open"):
        simulate(inputs(etf(opens=opens), ["GOLD"]), ("GOLD",), DAYS[0], "open", 0.0)


def test_open_interval_at_end():
    b = base(regimes=("equity", "equity", "equity", "cash", "cash"))
    d, ints, t, f = simulate(inputs(etf(), ["GOLD"], b), ("GOLD",), DAYS[0], "open", 0.0)
    assert ints.open_interval.tolist() == [True] and ints.exit.iloc[0] == DAYS[-1]
