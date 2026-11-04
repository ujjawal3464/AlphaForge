"""E1 fast tests of the realism ledger on synthetic markets (no market data needed).

All effects off must equal the frozen ledger exactly; each effect is checked by hand on a tiny market.
"""
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lookahead"))
from _lookahead_market import first_review, make_inputs  # noqa: E402

from bam.analytics import lookahead as la  # noqa: E402
from bam.engine.costs import STOCK_COST_PER_SIDE  # noqa: E402
from bam.engine.ledger import PriceTables, run_ledger  # noqa: E402
from bam.engine.realism import (SAME_DAY_CREDIT, Effects, run_ledger_realistic, same_day_credit,  # noqa: E402
                                with_and_without)

NO_ACTIONS = pd.DataFrame({"symbol": pd.Series(dtype=str), "date": pd.Series(dtype="datetime64[ns]"),
                           "share_multiplier": pd.Series(dtype=float), "cash_per_share": pd.Series(dtype=float),
                           "review": pd.Series(dtype=str)})
BEFORE = pd.to_datetime(["2024-09-30", "2024-10-01", "2024-10-03", "2024-10-04"])  # 80% same-day credit
AFTER = pd.to_datetime(["2024-10-07", "2024-10-08", "2024-10-09", "2024-10-10"])   # 100%


def market(days, a=100.0, b=50.0, open_a=None, vol_a=(1, 1, 1, 1)):
    """Flat prices: A at ``a``, B at ``b`` (open = close unless ``open_a`` is given)."""
    t = lambda x, y: pd.DataFrame({"A": x, "B": y}, index=days, dtype=float)  # noqa: E731
    flat = lambda v: [v] * len(days)  # noqa: E731
    return PriceTables(t(open_a if open_a is not None else flat(a), flat(b)), t(flat(a), flat(b)),
                       t(vol_a, (1, 1, 1, 1)))


def signals(*rows):
    return pd.DataFrame(rows, columns=["execution_date", "target"]).assign(
        execution_date=lambda d: pd.to_datetime(d.execution_date))


def actions(*rows):
    return pd.DataFrame(rows, columns=["symbol", "date", "share_multiplier", "cash_per_share", "review"]).assign(
        date=lambda d: pd.to_datetime(d.date))


def assert_same_as_frozen(frozen, realistic):
    for kind in ("daily", "trades", "dividends"):
        a, b = getattr(frozen, kind), getattr(realistic, kind)
        pd.testing.assert_frame_equal(a, b, check_exact=True)
        assert a.to_csv(index=False) == b.to_csv(index=False)
    assert frozen.issues == realistic.issues and frozen.sessions == realistic.sessions


# --- all effects off = the frozen ledger -----------------------------------------------------------------

@pytest.fixture(scope="module")
def world():
    inp = make_inputs()
    sig = la.build_from_inputs(inp, first_review(inp)).signals
    return inp, sig, PriceTables.from_raw(inp.raw)


@pytest.mark.parametrize("fill", ["open", "close"])
@pytest.mark.parametrize("start", [None, "2015-11-01"])
@pytest.mark.parametrize("rate", [0.0, STOCK_COST_PER_SIDE, 0.01])
def test_all_off_equals_frozen_ledger(world, fill, start, rate):
    inp, sig, prices = world
    frozen = run_ledger(prices, sig, inp.actions, rate, fill, start)
    assert frozen.complete and len(frozen.trades) > 20 and frozen.daily.regime.nunique() == 2  # not trivial
    real = run_ledger_realistic(prices, sig, inp.actions, rate, Effects(), fill, start)
    assert_same_as_frozen(frozen, real)
    assert real.settlement_log.empty and (real.effects_log.rounding_value == 0).all()
    assert real.effects_log.cost.sum() == pytest.approx(frozen.trades.cost.sum())


def test_all_off_equals_frozen_ledger_with_other_capital(world):
    inp, sig, prices = world
    assert_same_as_frozen(run_ledger(prices, sig, inp.actions, 0.002, capital=123_456.0),
                          run_ledger_realistic(prices, sig, inp.actions, 0.002, capital=123_456.0))


@pytest.mark.parametrize("rate", [0.0, 0.01])
def test_all_off_equals_frozen_ledger_through_split_and_dividend(rate):
    acts = actions(("A", "2024-10-01", 2.0, 0.0, ""), ("A", "2024-10-03", 1.0, 1.5, ""), ("B", "2024-10-03", 1.0, 9.0, ""))
    sig = signals(("2024-09-30", "A"), ("2024-10-03", "A|B"))
    frozen = run_ledger(market(BEFORE), sig, acts, rate)
    assert len(frozen.dividends) == 1 and frozen.complete
    assert_same_as_frozen(frozen, run_ledger_realistic(market(BEFORE), sig, acts, rate))


@pytest.mark.parametrize("case", ["review", "no_volume", "no_close"])
def test_all_off_refuses_like_frozen_ledger(case):
    sig = signals(("2024-09-30", "A"))
    prices, acts = market(BEFORE), NO_ACTIONS
    if case == "review":
        acts = actions(("A", "2024-10-03", 1.0, 0.0, "unparsed scheme of arrangement"))
    elif case == "no_volume":
        prices = market(BEFORE, vol_a=(0, 1, 1, 1))
    else:
        prices.close.loc[BEFORE[1], "A"] = np.nan
    frozen = run_ledger(prices, sig, acts, 0.0)
    assert frozen.issues and not frozen.complete
    assert_same_as_frozen(frozen, run_ledger_realistic(prices, sig, acts, 0.0))


# --- settlement ------------------------------------------------------------------------------------------

def test_same_day_credit_table():
    assert SAME_DAY_CREDIT[-1] == ("2024-10-07", 1.00)
    assert same_day_credit("2016-01-01") == 0.80 and same_day_credit("2024-10-04") == 0.80
    assert same_day_credit("2024-10-07") == 1.00 and same_day_credit("2026-10-30") == 1.00
    with pytest.raises(ValueError):
        same_day_credit("1899-12-31")


def test_settlement_scales_buys_before_2024_10_07():
    """Hold 10,000 A at Rs 100, rebalance to A|B (B at Rs 50), no costs, 80% same-day credit.

    Sell 5,000 A = Rs 5,00,000. Usable = 0.8 x 5,00,000 = 4,00,000; B needs 5,00,000, so the buy is scaled
    by 0.8: 8,000 B. Shortfall Rs 1,00,000 stays in cash; that much sale credit waits for the next session.
    """
    r = run_ledger_realistic(market(BEFORE), signals(("2024-09-30", "A"), ("2024-10-03", "A|B")), NO_ACTIONS,
                             0.0, Effects(settlement=True))
    assert r.complete and not r.issues
    day = r.trades[r.trades.date.eq(BEFORE[2])].set_index("symbol")
    assert day.quantity_change.to_dict() == pytest.approx({"A": -5000.0, "B": 8000.0})
    st = r.settlement_log.set_index("date").loc[BEFORE[2]]
    assert (st.same_day_credit, st.sale_value, st.usable, st.buy_need, st.scale, st.shortfall,
            st.held_to_next_session) == pytest.approx((0.8, 500_000, 400_000, 500_000, 0.8, 100_000, 100_000))
    assert r.daily.cash.iloc[2] == pytest.approx(100_000) and r.daily.nav.tolist() == pytest.approx([1e6] * 4)
    # The first buy (all cash, no sale) is not scaled.
    assert r.settlement_log.scale.iloc[0] == 1.0 and r.settlement_log.shortfall.iloc[0] == 0.0
    log = r.effects_log[r.effects_log.date.eq(BEFORE[2])].set_index("symbol")
    assert log.loc["B", "settlement_scale"] == pytest.approx(0.8) and log.loc["A", "settlement_scale"] == 1.0


def test_settlement_full_credit_from_2024_10_07():
    r = run_ledger_realistic(market(AFTER), signals(("2024-10-07", "A"), ("2024-10-09", "A|B")), NO_ACTIONS,
                             0.0, Effects(settlement=True))
    day = r.trades[r.trades.date.eq(AFTER[2])].set_index("symbol")
    assert day.quantity_change.to_dict() == pytest.approx({"A": -5000.0, "B": 10000.0})
    assert (r.settlement_log.scale == 1.0).all() and (r.settlement_log.shortfall == 0).all()
    assert r.settlement_log.held_to_next_session.iloc[1] == 0.0
    assert_same_as_frozen(run_ledger(market(AFTER), signals(("2024-10-07", "A"), ("2024-10-09", "A|B")),
                                     NO_ACTIONS, 0.0), r)  # 100% credit and no costs = frozen


def test_settlement_with_costs_by_hand():
    """Switch A -> B at 1% a side. Invested I = 10,00,000 / 1.01; B target v = I (1 - r) / (1 + r).

    Usable = 0.8 I - 0.01 I = 0.79 I; buys need v (1 + r) = 0.99 I; scale 0.79 / 0.99; shortfall 0.2 I.
    """
    r = run_ledger_realistic(market(BEFORE), signals(("2024-09-30", "A"), ("2024-10-03", "B")), NO_ACTIONS,
                             0.01, Effects(settlement=True))
    inv = 1e6 / 1.01
    st = r.settlement_log.iloc[1]
    assert (st.usable, st.buy_need, st.scale, st.shortfall) == pytest.approx(
        (0.79 * inv, 0.99 * inv, 0.79 / 0.99, 0.2 * inv))
    b = r.trades[r.trades.symbol.eq("B")].iloc[0]
    assert b.notional == pytest.approx(inv * 0.99 / 1.01 * 0.79 / 0.99) and b.cost == pytest.approx(b.notional * 0.01)
    assert r.daily.cash.iloc[2] == pytest.approx(0.2 * inv)


def test_settlement_shortfall_waits_for_the_next_review():
    """The held-back credit is usable from the next session, but nothing is bought until the next review."""
    r = run_ledger_realistic(market(BEFORE), signals(("2024-09-30", "A"), ("2024-10-01", "B"), ("2024-10-03", "B")),
                             NO_ACTIONS, 0.0, Effects(settlement=True))
    assert r.settlement_log.scale.tolist() == pytest.approx([1.0, 0.8, 1.0])
    # 10-01: sell all A (10 L), buy 8 L of B; 10-03: the 2 L in cash, now usable, buys more B.
    assert r.daily.cash.tolist() == pytest.approx([0.0, 200_000, 0.0, 0.0])
    assert r.trades.quantity_change.tolist() == pytest.approx([10_000, -10_000, 16_000, 4_000])


# --- whole shares ----------------------------------------------------------------------------------------

def test_whole_shares_round_buys_down():
    """10 L into A at Rs 300 and B at Rs 70: 1,666 A (Rs 4,99,800) and 7,142 B (Rs 4,99,940); Rs 260 in cash."""
    r = run_ledger_realistic(market(BEFORE, a=300.0, b=70.0), signals(("2024-09-30", "A|B")), NO_ACTIONS, 0.0,
                             Effects(whole_shares=True))
    assert r.trades.set_index("symbol").quantity_change.to_dict() == {"A": 1666.0, "B": 7142.0}
    assert r.daily.cash.iloc[0] == pytest.approx(260.0) and r.daily.nav.iloc[0] == pytest.approx(1e6)
    assert r.effects_log.set_index("symbol").rounding_value.to_dict() == pytest.approx({"A": 200.0, "B": 60.0})


def test_whole_shares_keep_positions_whole_through_a_trim():
    r = run_ledger_realistic(market(BEFORE, a=300.0, b=70.0), signals(("2024-09-30", "A"), ("2024-10-03", "A|B")),
                             NO_ACTIONS, 0.0, Effects(whole_shares=True))
    day = r.trades[r.trades.date.eq(BEFORE[2])].set_index("symbol").quantity_change
    assert day.to_dict() == {"A": -1667.0, "B": 7142.0}  # 3,333 A -> 1,666 A (target 1,666.67)
    held = r.trades.groupby("symbol").quantity_change.sum()
    assert all(float(q).is_integer() for q in held) and (r.daily.cash >= 0).all()


def test_whole_shares_too_expensive_stays_cash():
    r = run_ledger_realistic(market(BEFORE, a=2e6), signals(("2024-09-30", "A")), NO_ACTIONS, 0.0,
                             Effects(whole_shares=True))
    assert r.trades.empty and r.daily.regime.eq("cash").all() and r.daily.nav.iloc[-1] == 1e6
    assert r.effects_log.traded.tolist() == [False] and r.effects_log.rounding_value.iloc[0] == pytest.approx(1e6)


def test_settlement_and_whole_shares_together():
    r = run_ledger_realistic(market(BEFORE, a=300.0, b=70.0), signals(("2024-09-30", "A"), ("2024-10-03", "B")),
                             NO_ACTIONS, 0.0, Effects(settlement=True, whole_shares=True))
    # 3,333 A sold for 9,99,900; usable 100 + 0.8 x 9,99,900 = 8,00,020; B intended 14,285.71, scaled then floored.
    st = r.settlement_log.iloc[1]
    assert st.usable == pytest.approx(800_020.0)
    b = r.trades[r.trades.symbol.eq("B")].quantity_change.iloc[0]
    assert b == math.floor(800_020.0 / 70.0) and b * 70.0 <= st.usable


# --- cost_fn ---------------------------------------------------------------------------------------------

def test_cost_fn_replaces_the_rate_and_gets_the_right_arguments():
    calls = []

    def cost_fn(side, value, date, symbol):
        calls.append((side, value, date, symbol))
        return 5.0 + 0.001 * value

    sig = signals(("2024-09-30", "A|B"), ("2024-10-03", "B"))
    r = run_ledger_realistic(market(BEFORE), sig, NO_ACTIONS, rate=0.5, effects=Effects(cost_fn=cost_fn))
    assert calls and all(side in ("buy", "sell") and isinstance(value, float) and value >= 0
                         and date in set(sig.execution_date) and symbol in ("A", "B")
                         for side, value, date, symbol in calls)
    # Each trade's cost is cost_fn on that trade: its side, rupee value, date and symbol (the rate is ignored).
    for t in r.trades.itertuples():
        side = "buy" if t.notional > 0 else "sell"
        assert (side, abs(t.notional), t.date, t.symbol) in calls
        assert t.cost == pytest.approx(5.0 + 0.001 * abs(t.notional))
    day1 = r.trades[r.trades.date.eq(BEFORE[0])]
    assert day1.notional.sum() + day1.cost.sum() == pytest.approx(1e6)  # fully invested, fees included
    assert r.daily.cost.sum() == pytest.approx(r.trades.cost.sum()) == pytest.approx(r.effects_log.cost.sum())


def test_proportional_cost_fn_matches_the_rate(world):
    inp, sig, prices = world
    rate = STOCK_COST_PER_SIDE
    frozen = run_ledger(prices, sig, inp.actions, rate)
    real = run_ledger_realistic(prices, sig, inp.actions, 0.0, Effects(cost_fn=lambda side, v, d, s: v * rate))
    assert real.daily.nav.to_numpy() == pytest.approx(frozen.daily.nav.to_numpy(), rel=1e-9)


def test_settlement_with_fixed_fee_cost_fn_fits_usable_cash():
    r = run_ledger_realistic(market(BEFORE), signals(("2024-09-30", "A"), ("2024-10-03", "B")), NO_ACTIONS, 0.0,
                             Effects(settlement=True, cost_fn=lambda side, v, d, s: 20.0 + 0.002 * v))
    st, b = r.settlement_log.iloc[1], r.trades[r.trades.symbol.eq("B")].iloc[0]
    assert b.notional + b.cost <= st.usable + 1e-6 and b.notional + b.cost == pytest.approx(st.usable)


# --- refusals with effects on ----------------------------------------------------------------------------

ALL_ON = Effects(settlement=True, whole_shares=True, cost_fn=lambda side, v, d, s: 0.001 * v)


def test_no_fill_on_missing_or_zero_volume_price():
    r = run_ledger_realistic(market(BEFORE, vol_a=(0, 1, 1, 1)), signals(("2024-09-30", "A")), NO_ACTIONS, 0.0, ALL_ON)
    assert r.daily.empty and r.trades.empty and r.issues[0]["issue"] == "missing/zero-volume execution price"
    r = run_ledger_realistic(market(BEFORE, open_a=(100, 100, np.nan, 100)),
                             signals(("2024-09-30", "B"), ("2024-10-03", "A")), NO_ACTIONS, 0.0, ALL_ON)
    assert len(r.daily) == 2 and set(r.trades.symbol) == {"B"} and not r.complete
    assert r.issues == [{"date": "2024-10-03 00:00:00", "symbol": "A", "issue": "missing/zero-volume execution price"}]


def test_stops_on_review_flag_and_missing_close_with_effects_on():
    acts = actions(("A", "2024-10-03", 1.0, 0.0, "unparsed scheme of arrangement"))
    r = run_ledger_realistic(market(BEFORE), signals(("2024-09-30", "A")), acts, 0.0, ALL_ON)
    assert len(r.daily) == 2 and r.issues[0]["issue"] == "unparsed scheme of arrangement"
    prices = market(BEFORE)
    prices.close.loc[BEFORE[1], "A"] = np.nan
    r = run_ledger_realistic(prices, signals(("2024-09-30", "A")), NO_ACTIONS, 0.0, ALL_ON)
    assert len(r.daily) == 1 and r.issues[0]["issue"] == "missing held closing valuation"


def test_bad_fill_is_refused():
    with pytest.raises(ValueError):
        run_ledger_realistic(market(BEFORE), signals(("2024-09-30", "A")), NO_ACTIONS, 0.0, fill="vwap")


# --- with_and_without ------------------------------------------------------------------------------------

def test_with_and_without_table(world):
    inp, sig, prices = world
    t = with_and_without(prices, sig, inp.actions, STOCK_COST_PER_SIDE)
    assert t.variant.tolist() == ["baseline", "settlement", "whole_shares", "both"]
    frozen = run_ledger(prices, sig, inp.actions, STOCK_COST_PER_SIDE)
    base = t.iloc[0]
    assert base.end_value == frozen.daily.nav.iloc[-1] and base.cagr_change == 0.0
    assert base.shortfall_total == 0 and base.rounding_cash_total == 0 and base.total_cost == pytest.approx(
        frozen.trades.cost.sum())
    assert t.complete.all() and (t.sessions == len(frozen.daily)).all()
    # Synthetic dates are before 2024-10-07, so settlement binds; whole shares leave rupees in cash.
    assert t.set_index("variant").shortfall_days[["settlement", "both"]].gt(0).all()
    assert t.set_index("variant").rounding_cash_total[["whole_shares", "both"]].gt(0).all()
    pd.testing.assert_frame_equal(t, with_and_without(prices, sig, inp.actions, STOCK_COST_PER_SIDE))  # deterministic
