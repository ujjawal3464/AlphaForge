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


# === E3: slippage, capacity flags, real-charges rows ======================================================

from dataclasses import replace  # noqa: E402

from bam.engine import charges as ch  # noqa: E402
from bam.engine.realism import capacity_flags, fill_price, realism_caveats, variants  # noqa: E402

# A SYNTHETIC charges table for tests only: made-up ``syn_`` components and rates, sources at example.invalid.
SYN_SRC = "https://example.invalid/synthetic,SYNTHETIC test table not a real source,2026-11-04"
SYN_ROWS = [f"syn_turnover_tax,both,value,0.1,percent,no,2014-01-01,2026-12-31,{SYN_SRC}",
            f"syn_brokerage,both,per_order,20,inr,yes,2014-01-01,2026-12-31,{SYN_SRC}",
            f"gst,both,value,18,percent,no,2014-01-01,2026-12-31,{SYN_SRC}"]


@pytest.fixture
def syn_rates(tmp_path):
    p = tmp_path / "synthetic_charges_TEST_ONLY.csv"
    p.write_text("\n".join([",".join(ch.COLUMNS), *SYN_ROWS]) + "\n", encoding="utf-8")
    return ch.load_rates(p)


E1_TABLE_COLUMNS = ["variant", "complete", "issues", "sessions", "start", "end", "cagr", "cagr_change",
                    "max_drawdown", "end_value", "trades", "total_cost", "shortfall_days", "shortfall_total",
                    "rounding_cash_total"]


def assert_same_result(a, b):
    assert_same_as_frozen(a, b)
    pd.testing.assert_frame_equal(a.settlement_log, b.settlement_log, check_exact=True)
    pd.testing.assert_frame_equal(a.effects_log, b.effects_log, check_exact=True)


# --- slippage --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fill", ["open", "close"])
@pytest.mark.parametrize("base", [Effects(), Effects(settlement=True), Effects(whole_shares=True),
                                  Effects(settlement=True, whole_shares=True),
                                  Effects(cost_fn=lambda side, v, d, s: 20.0 + 0.002 * v)],
                         ids=["off", "settlement", "whole_shares", "both", "cost_fn"])
def test_slippage_zero_equals_e1(world, base, fill):
    inp, sig, prices = world
    e1 = run_ledger_realistic(prices, sig, inp.actions, STOCK_COST_PER_SIDE, base, fill)
    for zero in (0, 0.0):
        assert_same_result(e1, run_ledger_realistic(prices, sig, inp.actions, STOCK_COST_PER_SIDE,
                                                    replace(base, slippage_bps=zero), fill))
    assert (e1.effects_log.slippage == 0).all()


def test_slippage_zero_all_off_equals_frozen_ledger(world):
    inp, sig, prices = world
    assert_same_as_frozen(run_ledger(prices, sig, inp.actions, STOCK_COST_PER_SIDE),
                          run_ledger_realistic(prices, sig, inp.actions, STOCK_COST_PER_SIDE,
                                               Effects(slippage_bps=0.0, max_volume_share=0.5)))


def test_fill_price():
    assert fill_price(100.0, 5, 0.0) == 100.0 and fill_price(100.0, -5, 0) == 100.0
    assert fill_price(100.0, 5, 10) == pytest.approx(100.1) and fill_price(100.0, -5, 10) == pytest.approx(99.9)


def test_slippage_by_hand_buy_then_switch():
    """10 bps, no costs. Day 1: buy A at 100 x 1.001 = 100.1. Size v (at 100) with v + 0.001 v = 10 L, so
    v = 10 L / 1.001, units u = v / 100 and the cash paid is u x 100.1 = 10 L (cash 0). NAV at the close
    (100) = v; slippage u x 0.1 = 10 L - v.

    Day 3: switch A -> B (B at 50). W = u x 100. Sell A at 99.9 for W (1 - b); target B at the unslipped
    price v' with v' + b v' + b W = W, so v' = W (1 - b) / (1 + b), bought at 50.05 for v' (1 + b) = W (1 - b).
    """
    b = 10 / 1e4
    r = run_ledger_realistic(market(BEFORE), signals(("2024-09-30", "A"), ("2024-10-03", "B")), NO_ACTIONS, 0.0,
                             Effects(slippage_bps=10))
    assert r.complete and not r.issues
    v = 1e6 / (1 + b)
    u = v / 100
    t = r.trades
    assert t.price.tolist() == pytest.approx([100.1, 99.9, 50.05])
    assert t.quantity_change.iloc[0] == pytest.approx(u) and t.notional.iloc[0] == pytest.approx(1e6)
    W = u * 100
    v2 = W * (1 - b) / (1 + b)
    assert t.quantity_change.iloc[1] == pytest.approx(-u) and t.notional.iloc[1] == pytest.approx(-W * (1 - b))
    assert t.quantity_change.iloc[2] == pytest.approx(v2 / 50) and t.notional.iloc[2] == pytest.approx(W * (1 - b))
    assert r.daily.cash.tolist() == pytest.approx([0.0, 0.0, 0.0, 0.0], abs=1e-6)
    assert r.daily.nav.tolist() == pytest.approx([v, v, v2, v2])
    log = r.effects_log[r.effects_log.traded]
    assert log.slippage.tolist() == pytest.approx([u * 0.1, u * 0.1, v2 / 50 * 0.05])
    assert log.price.tolist() == t.price.tolist()


def test_slippage_uses_the_close_with_close_fill():
    prices = market(BEFORE, open_a=(90, 90, 90, 90))  # open 90, close 100
    r = run_ledger_realistic(prices, signals(("2024-09-30", "A")), NO_ACTIONS, 0.0, Effects(slippage_bps=25),
                             fill="close")
    assert r.trades.price.iloc[0] == pytest.approx(100 * 1.0025)
    r = run_ledger_realistic(prices, signals(("2024-09-30", "A")), NO_ACTIONS, 0.0, Effects(slippage_bps=25))
    assert r.trades.price.iloc[0] == pytest.approx(90 * 1.0025)


def test_slippage_with_costs_and_settlement_never_overspends(world):
    inp, sig, prices = world
    for e in (Effects(slippage_bps=25), Effects(settlement=True, whole_shares=True, slippage_bps=25,
                                                cost_fn=lambda side, v, d, s: 20.0 + 0.002 * v)):
        r = run_ledger_realistic(prices, sig, inp.actions, STOCK_COST_PER_SIDE, e)
        assert r.complete and (r.daily.cash >= -1e-6).all()
        assert r.daily.nav.iloc[-1] < run_ledger_realistic(prices, sig, inp.actions, STOCK_COST_PER_SIDE,
                                                           replace(e, slippage_bps=0)).daily.nav.iloc[-1]
        t = r.trades.merge(prices.open.stack().rename("mid").reset_index(), on=["date", "symbol"])
        want = np.where(t.notional > 0, t.mid * 1.0025, t.mid * 0.9975)
        assert t.price.to_numpy() == pytest.approx(want)
        assert r.effects_log.slippage.sum() == pytest.approx((t.quantity_change.abs() * t.mid * 0.0025).sum())


def test_more_slippage_costs_more(world):
    inp, sig, prices = world
    ends = [run_ledger_realistic(prices, sig, inp.actions, STOCK_COST_PER_SIDE,
                                 Effects(slippage_bps=b)).daily.nav.iloc[-1] for b in (0, 5, 10, 25)]
    assert ends == sorted(ends, reverse=True) and len(set(ends)) == 4


@pytest.mark.parametrize("kwargs", [{"slippage_bps": -1}, {"slippage_bps": float("nan")}, {"slippage_bps": 1e4},
                                    {"slippage_bps": "5"}, {"max_volume_share": 0}, {"max_volume_share": 1.5},
                                    {"max_volume_share": float("nan")}, {"max_volume_share": -0.1}])
def test_bad_effect_values_are_refused(kwargs):
    with pytest.raises(ValueError):
        Effects(**kwargs)


# --- capacity flags --------------------------------------------------------------------------------------

def test_capacity_flags_do_not_change_the_fills():
    """10,000 A bought on a day with volume 1,00,000 (10% of volume); A trimmed to 5,000 on 2024-10-03
    (volume 2,00,000: 2.5%) and 10,000 B bought (the helper market gives B a volume of 1, always flagged)."""
    prices = market(BEFORE, vol_a=(100_000, 100_000, 200_000, 100_000))
    sig = signals(("2024-09-30", "A"), ("2024-10-03", "A|B"))
    plain = run_ledger_realistic(prices, sig, NO_ACTIONS, 0.0)
    for share, flagged in ((0.05, ["A", "B"]), (0.02, ["A", "A", "B"]), (0.2, ["B"]), (None, [])):
        r = run_ledger_realistic(prices, sig, NO_ACTIONS, 0.0, Effects(max_volume_share=share))
        assert_same_as_frozen(plain, r)  # flag only
        assert_same_as_frozen(run_ledger(prices, sig, NO_ACTIONS, 0.0), r)
        f = capacity_flags(r)
        assert f.symbol.tolist() == flagged and list(f.columns) == ["date", "symbol", "side", "quantity_change",
                                                                     "volume", "volume_share"]
    f = capacity_flags(run_ledger_realistic(prices, sig, NO_ACTIONS, 0.0, Effects(max_volume_share=0.02)))
    assert f.iloc[0].tolist() == [BEFORE[0], "A", "buy", 10_000.0, 100_000.0, 0.1]
    assert f.iloc[1].tolist() == [BEFORE[2], "A", "sell", -5_000.0, 200_000.0, 0.025]
    assert f.iloc[2].tolist() == [BEFORE[2], "B", "buy", 10_000.0, 1.0, 10_000.0]


def test_capacity_threshold_is_strictly_above():
    prices = market(BEFORE, vol_a=(200_000,) * 4)  # 10,000 A = exactly 5% of volume: not flagged
    r = run_ledger_realistic(prices, signals(("2024-09-30", "A")), NO_ACTIONS, 0.0, Effects(max_volume_share=0.05))
    assert capacity_flags(r).empty and r.effects_log.volume_share.iloc[0] == pytest.approx(0.05)


def test_zero_volume_is_still_refused_with_capacity_on():
    r = run_ledger_realistic(market(BEFORE, vol_a=(0, 1, 1, 1)), signals(("2024-09-30", "A")), NO_ACTIONS, 0.0,
                             Effects(max_volume_share=0.05, slippage_bps=10))
    assert r.daily.empty and r.trades.empty and r.issues[0]["issue"] == "missing/zero-volume execution price"
    assert capacity_flags(r).empty


# --- with_and_without: slippage and real-charges rows ----------------------------------------------------

def test_with_and_without_defaults_keep_the_e1_rows(world):
    inp, sig, prices = world
    t = with_and_without(prices, sig, inp.actions, STOCK_COST_PER_SIDE)
    assert t.variant.tolist() == ["baseline", "settlement", "whole_shares", "both"]
    assert list(t.columns[:len(E1_TABLE_COLUMNS)]) == E1_TABLE_COLUMNS
    assert (t.slippage_bps == 0).all() and (t.slippage_total == 0).all() and (t.capacity_flags == 0).all()
    assert (t.costs == "proportional rate").all()
    assert any("No charges table" in c and "left out" in c for c in t.attrs["caveats"])
    assert any("Capacity not checked" in c for c in t.attrs["caveats"])


def test_with_and_without_slippage_rows(world):
    inp, sig, prices = world
    t = with_and_without(prices, sig, inp.actions, STOCK_COST_PER_SIDE, slippage_bps=[5, 10, 25],
                         max_volume_share=0.05)
    assert t.variant.tolist() == ["baseline", "settlement", "whole_shares", "both", "slippage_5bps",
                                  "slippage_10bps", "slippage_25bps"]
    plain = with_and_without(prices, sig, inp.actions, STOCK_COST_PER_SIDE)
    pd.testing.assert_frame_equal(t.iloc[:4][E1_TABLE_COLUMNS], plain[E1_TABLE_COLUMNS])  # flags change nothing
    s = t.set_index("variant")
    assert s.slippage_bps.tolist() == [0, 0, 0, 0, 5, 10, 25]
    for b in (5, 10, 25):
        r = run_ledger_realistic(prices, sig, inp.actions, STOCK_COST_PER_SIDE, Effects(slippage_bps=b))
        assert s.loc[f"slippage_{b}bps", "end_value"] == r.daily.nav.iloc[-1]
    assert s.end_value.iloc[4:].is_monotonic_decreasing and (s.end_value.iloc[4:] < s.end_value["baseline"]).all()
    assert (s.slippage_total.iloc[4:] > 0).all() and (s.capacity_flags > 0).all()  # synthetic volumes are small
    assert any("Capacity flags mark trades above 0.05" in c for c in t.attrs["caveats"])
    assert any("Slippage is a flat assumption" in c for c in t.attrs["caveats"])


def test_with_and_without_rates_rows(world, syn_rates):
    inp, sig, prices = world
    t = with_and_without(prices, sig, inp.actions, STOCK_COST_PER_SIDE, slippage_bps=[10], rates=syn_rates)
    assert t.variant.tolist() == ["baseline", "settlement", "whole_shares", "both", "slippage_10bps",
                                  "real_charges", "all_effects", "all_effects_slippage_10bps"]
    s = t.set_index("variant")
    assert s.costs.tolist() == ["proportional rate"] * 5 + ["real charges table"] * 3
    real = ch.cost_fn(syn_rates)
    for name, e in (("real_charges", Effects(cost_fn=real)),
                    ("all_effects", Effects(settlement=True, whole_shares=True, cost_fn=real)),
                    ("all_effects_slippage_10bps", Effects(settlement=True, whole_shares=True, cost_fn=real,
                                                           slippage_bps=10))):
        r = run_ledger_realistic(prices, sig, inp.actions, STOCK_COST_PER_SIDE, e)
        assert s.loc[name, "end_value"] == r.daily.nav.iloc[-1] and s.loc[name, "total_cost"] == pytest.approx(
            sum(ch.charges("buy" if n > 0 else "sell", abs(n), d, syn_rates, orders=1,
                           scrips_sold=0 if n > 0 else 1)["total"] for n, d in zip(r.trades.notional, r.trades.date)))
    assert s.loc["all_effects", "shortfall_days"] > 0 and s.loc["all_effects", "rounding_cash_total"] > 0
    assert not any("No charges table" in c for c in t.attrs["caveats"])
    assert any("synthetic_charges_TEST_ONLY.csv" in c for c in t.attrs["caveats"])
    # The E1 rows do not change when rates are given.
    pd.testing.assert_frame_equal(t.iloc[:4][E1_TABLE_COLUMNS],
                                  with_and_without(prices, sig, inp.actions, STOCK_COST_PER_SIDE)[E1_TABLE_COLUMNS])


def test_variants_refusals(syn_rates):
    with pytest.raises(ValueError, match="not both"):
        variants(rates=syn_rates, cost_fn=lambda *a: 0.0)
    with pytest.raises(ValueError, match="repeat"):
        variants([5, 5.0])
    with pytest.raises(ValueError):
        variants([-5])
    with pytest.raises(ValueError):
        variants(max_volume_share=2)
    assert [n for n, _, _ in variants([2.5])] == ["baseline", "settlement", "whole_shares", "both", "slippage_2.5bps"]


def test_rates_outside_the_span_refuse(world, tmp_path):
    inp, sig, prices = world  # synthetic market is 2014-2016; this table starts in 2020
    p = tmp_path / "synthetic_late_TEST_ONLY.csv"
    p.write_text("\n".join([",".join(ch.COLUMNS),
                            f"syn_turnover_tax,both,value,0.1,percent,no,2020-01-01,2026-12-31,{SYN_SRC}"]) + "\n",
                 encoding="utf-8")
    with pytest.raises(ValueError, match="outside the charges table span"):
        with_and_without(prices, sig, inp.actions, STOCK_COST_PER_SIDE, rates=ch.load_rates(p))


def test_realism_caveats_say_what_is_missing(syn_rates):
    c = realism_caveats()
    assert c[0].startswith("Sensitivity only") and any("left out" in x for x in c)
    assert not any("left out" in x for x in realism_caveats(syn_rates, 0.1, [5]))
