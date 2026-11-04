"""Realism ledger: the BAM stock/cash ledger with simplifications switched off one at a time (Phase E).

Sensitivity only. The frozen ledger (``bam.engine.ledger.run_ledger``) and every protected number stay as
they are; this module measures how much each simplification of docs/STRATEGY_RULES.md section 4 flatters
the results. Each effect is off by default, and with every effect off ``run_ledger_realistic`` gives
exactly the frozen ledger's ``daily``, ``trades``, ``dividends`` and ``issues``.

Effects:

- ``settlement`` (limitation 1): only ``same_day_credit(date)`` of a sale's value is usable on the sale day
  (80% before 2024-10-07, 100% from then); the rest is usable from the next session (T+1). Buys that would
  need more than the usable cash are scaled down pro rata and the shortfall stays in cash.
- ``whole_shares`` (limitation 3): a buy rounds its quantity down to whole shares; a partial sale rounds
  the remaining position down to whole shares, so positions stay whole. Leftover rupees stay in cash.
- ``cost_fn`` (limitation 3): ``cost_fn(side, value, date, symbol)`` returns the rupee cost of one trade
  and replaces the proportional ``rate`` (side is 'buy' or 'sell', value the traded rupees).

Copied, not reused: the day loop of ``run_ledger``, because the effects act inside it (between sizing and
filling, and on cash between sessions). Corporate actions, refusals and arithmetic order are kept line for
line; the tests check all-off equals the frozen ledger exactly. Reused: ``PriceTables``, ``LedgerResult``,
``targets_by_execution_date``, ``equal_weight_target_value`` and the constants.

The ledger refuses what the frozen ledger refuses: it never fills on a missing or zero-volume price and it
stops at a corporate action flagged for review or a missing closing valuation (hard rule 3).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Callable

import numpy as np
import pandas as pd

from bam.analytics import metrics
from bam.engine.ledger import (BISECTION_STEPS, DUST, INITIAL_CAPITAL, LedgerResult, PriceTables,
                               equal_weight_target_value, targets_by_execution_date)

# Share of a sale's value usable on the sale day, by effective date (docs/STRATEGY_RULES.md section 4.1:
# Zerodha moved from 80% to 100% same-day credit on 7 Oct 2024). The rest is usable from the next session.
SAME_DAY_CREDIT = (("1900-01-01", 0.80), ("2024-10-07", 1.00))
SHORTFALL_TOL = 1e-6  # rupees; a buy need above usable cash by less than this is not scaled

EFFECTS_LOG_COLUMNS = ["date", "symbol", "side", "intended_change", "quantity_change", "price", "notional",
                       "cost", "settlement_scale", "rounding_value", "traded"]
SETTLEMENT_LOG_COLUMNS = ["date", "same_day_credit", "sale_value", "usable", "buy_need", "scale", "shortfall",
                          "held_to_next_session"]

CostFn = Callable[[str, float, pd.Timestamp, str], float]


@dataclass(frozen=True)
class Effects:
    """Which simplifications to switch off. Every field is off by default (= the frozen ledger)."""
    settlement: bool = False
    whole_shares: bool = False
    cost_fn: CostFn | None = None


@dataclass
class RealisticResult(LedgerResult):
    """``LedgerResult`` plus what the effects did, kept out of the four comparable frames.

    ``effects_log``: one row per symbol whose position the rebalance meant to change (intended and actual
    quantity change, cost, settlement scale, rupees left in cash by rounding, whether it traded).
    ``settlement_log``: one row per execution date when ``settlement`` is on (usable cash, buy need,
    scale, shortfall, sale credit held to the next session).
    """
    effects_log: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=EFFECTS_LOG_COLUMNS))
    settlement_log: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=SETTLEMENT_LOG_COLUMNS))


def same_day_credit(date) -> float:
    """Share of a sale's value usable on the sale day, from the dated ``SAME_DAY_CREDIT`` table."""
    date = pd.Timestamp(date)
    applicable = [credit for start, credit in SAME_DAY_CREDIT if pd.Timestamp(start) <= date]
    if not applicable:
        raise ValueError(f"no same-day credit rate for {date.date()}")
    return applicable[-1]


def _cost_of(rate: float, cost_fn: CostFn | None) -> CostFn:
    """The trade-cost function: ``cost_fn`` when given, else the frozen ``value * rate``."""
    if cost_fn is not None:
        return lambda side, value, dt, symbol: float(cost_fn(side, value, dt, symbol))
    return lambda side, value, dt, symbol: value * rate


def _side(change: float) -> str:
    return "buy" if change > 0 else "sell"


def target_value_with_cost_fn(wealth: float, old: dict[str, float], selected: list[str], symbols: list[str],
                              cost_of: CostFn, dt: pd.Timestamp) -> float:
    """``equal_weight_target_value`` with each trade costed by ``cost_of`` instead of a flat rate.

    Bisection on the total target value; trades below ``DUST`` rupees are not costed (they are not made).
    """
    if not selected:
        return 0.0

    def cost(v):
        deltas = {s: (v / len(selected) if s in selected else 0) - old[s] for s in symbols}
        return sum(cost_of(_side(d), abs(d), dt, s) for s, d in deltas.items() if abs(d) >= DUST)

    lo, hi = 0.0, wealth
    for _ in range(BISECTION_STEPS):
        mid = (lo + hi) / 2
        if mid + cost(mid) > wealth:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def settlement_scale(cash: float, buys: dict[str, float], sales: dict[str, float], credit: float,
                     cost_of: CostFn, dt: pd.Timestamp) -> dict:
    """Pro-rata scale for the day's buys so that buys plus their costs fit in usable cash.

    ``buys``/``sales``: rupee value per symbol. Usable cash is the cash held before the rebalance plus
    ``credit`` x the sale value, less the sales' costs. All cash held before the rebalance counts as usable:
    sale credit held back on an earlier session became usable on the session after it (T+1), and the ledger
    trades at most once a session. Returns the settlement-log fields.
    """
    sale_value = sum(sales.values())
    usable = cash + credit * sale_value - sum(cost_of("sell", v, dt, s) for s, v in sales.items())

    def need(k):
        return sum(k * v + cost_of("buy", k * v, dt, s) for s, v in buys.items())

    full = need(1.0)
    scale = 1.0
    if full > usable + SHORTFALL_TOL:
        scale = max(usable, 0.0) / full  # exact when costs are proportional (need is linear in k)
        if need(scale) > usable:         # e.g. a cost_fn with fixed fees: largest k with need(k) <= usable
            lo, hi = 0.0, scale
            for _ in range(BISECTION_STEPS):
                mid = (lo + hi) / 2
                if need(mid) > usable:
                    hi = mid
                else:
                    lo = mid
            scale = lo
    return {"same_day_credit": credit, "sale_value": sale_value, "usable": usable, "buy_need": full,
            "scale": scale, "shortfall": max(full - usable, 0.0) if scale < 1.0 else 0.0,
            "held_to_next_session": (1 - credit) * sale_value}


def run_ledger_realistic(prices: PriceTables, signals: pd.DataFrame, actions: pd.DataFrame, rate: float,
                         effects: Effects = Effects(), fill: str = "open", start: str | pd.Timestamp | None = None,
                         capital: float = INITIAL_CAPITAL) -> RealisticResult:
    """``run_ledger`` with the given effects. Arguments as for ``run_ledger``; ``rate`` is ignored for costs
    when ``effects.cost_fn`` is given. With ``Effects()`` the four frames and issues equal ``run_ledger``'s.
    """
    if fill not in ("open", "close"):
        raise ValueError(f"fill must be 'open' or 'close', not {fill!r}")
    if start is not None:
        signals = signals[signals.execution_date >= pd.Timestamp(start)]
    exec_px = prices.open if fill == "open" else prices.close
    cl, vol = prices.close, prices.volume
    targets = targets_by_execution_date(signals)
    actions_by_date = {d: g for d, g in actions.groupby("date")}
    days = cl.index[cl.index >= signals.execution_date.min()]
    cost_of = _cost_of(rate, effects.cost_fn)

    cash = capital
    units: dict[str, float] = {}
    daily, trades, divs, issues = [], [], [], []
    effects_log, settlement_log = [], []
    for dt in days:
        # 1. Corporate actions on held units, at the ex-date (before any trade that day). As run_ledger.
        if dt in actions_by_date:
            opening_units = units.copy()
            for a in actions_by_date[dt].itertuples():
                qty = opening_units.get(a.symbol, 0.0)
                if qty == 0:
                    continue
                if a.review:
                    issues.append({"date": str(dt), "symbol": a.symbol, "issue": a.review})
                    break
                if a.cash_per_share:
                    receipt = qty * a.cash_per_share
                    cash += receipt
                    divs.append({"date": dt, "symbol": a.symbol, "amount": receipt})
                units[a.symbol] = units.get(a.symbol, 0.0) * a.share_multiplier
            if issues:
                break

        # 2. Rebalance to the equal-weight target on execution dates, then apply the effects.
        day_cost = 0.0
        turnover = 0.0
        if dt in targets:
            selected = targets[dt]
            symbols = sorted(set(units) | set(selected))
            px = exec_px.loc[dt].reindex(symbols)
            bad = [s for s in symbols if not np.isfinite(px[s]) or px[s] <= 0 or not vol.loc[dt, s] > 0]
            if bad:
                issues.append({"date": str(dt), "symbol": "|".join(bad), "issue": "missing/zero-volume execution price"})
                break
            old = {s: units.get(s, 0.0) * px[s] for s in symbols}
            wealth = cash + sum(old.values())
            if effects.cost_fn is None:
                target_value = equal_weight_target_value(wealth, old, selected, symbols, rate)
            else:
                target_value = target_value_with_cost_fn(wealth, old, selected, symbols, cost_of, dt)
            new = {s: target_value / len(selected) / px[s] for s in selected}
            intended = {s: new.get(s, 0) - units.get(s, 0) for s in symbols}

            scale = 1.0
            if effects.settlement:
                buys = {s: c * px[s] for s, c in intended.items() if c * px[s] >= DUST}
                sales = {s: -c * px[s] for s, c in intended.items() if -c * px[s] >= DUST}
                info = settlement_scale(cash, buys, sales, same_day_credit(dt), cost_of, dt)
                settlement_log.append({"date": dt, **info})
                scale = info["scale"]

            # Effects change ``new`` only where they act, so all-off keeps the frozen values bit for bit.
            planned = {}
            for s in symbols:
                c = intended[s]
                if c > 0 and scale != 1.0:
                    c = c * scale
                    new[s] = units.get(s, 0.0) + c
                planned[s] = c
                if effects.whole_shares and s in new:
                    if c > 0:
                        new[s] = units.get(s, 0.0) + math.floor(c)
                    elif c < 0:
                        new[s] = float(math.floor(new[s]))

            def rounding(s, change):  # rupees left in (or added to) cash by whole-share rounding
                return abs(planned[s] - change) * px[s] if effects.whole_shares else 0.0

            for s in symbols:
                change = new.get(s, 0) - units.get(s, 0)
                logged = abs(intended[s] * px[s]) >= DUST
                if abs(change * px[s]) < DUST:
                    if logged:
                        effects_log.append({"date": dt, "symbol": s, "side": _side(intended[s]),
                                            "intended_change": intended[s], "quantity_change": 0.0, "price": px[s],
                                            "notional": 0.0, "cost": 0.0,
                                            "settlement_scale": scale if intended[s] > 0 else 1.0,
                                            "rounding_value": rounding(s, change), "traded": False})
                    continue
                notional = change * px[s]
                cost = cost_of(_side(notional), abs(notional), dt, s)
                cash -= notional + cost
                day_cost += cost
                turnover += abs(notional)
                trades.append({"date": dt, "symbol": s, "quantity_change": change, "price": px[s],
                               "notional": notional, "cost": cost})
                effects_log.append({"date": dt, "symbol": s, "side": _side(notional), "intended_change": intended[s],
                                    "quantity_change": change, "price": px[s], "notional": notional, "cost": cost,
                                    "settlement_scale": scale if intended[s] > 0 else 1.0,
                                    "rounding_value": rounding(s, change), "traded": True})
            units = {s: q for s, q in new.items() if q != 0}

        # 3. Value at the close. As run_ledger.
        value = 0.0
        for s, q in units.items():
            mark = cl.loc[dt, s]
            if not np.isfinite(mark) or mark <= 0:
                issues.append({"date": str(dt), "symbol": s, "issue": "missing held closing valuation"})
                break
            value += q * mark
        if issues:
            break
        if cash < -0.01:
            raise RuntimeError("negative cash")
        daily.append({"date": dt, "nav": cash + value, "cash": cash, "equity_value": value, "cost": day_cost,
                      "turnover": turnover, "holdings": "|".join(sorted(units)),
                      "regime": "equity" if units else "cash"})
    return RealisticResult(pd.DataFrame(daily), pd.DataFrame(trades), pd.DataFrame(divs), issues, len(days),
                           pd.DataFrame(effects_log, columns=EFFECTS_LOG_COLUMNS),
                           pd.DataFrame(settlement_log, columns=SETTLEMENT_LOG_COLUMNS))


VARIANTS = (("baseline", Effects()), ("settlement", Effects(settlement=True)),
            ("whole_shares", Effects(whole_shares=True)), ("both", Effects(settlement=True, whole_shares=True)))


def effects_totals(result: RealisticResult) -> dict:
    """Totals of one run's effects logs: costs, settlement shortfalls and rounding leftovers."""
    log, st = result.effects_log, result.settlement_log
    return {"trades": int(log.traded.sum()) if len(log) else 0,
            "total_cost": float(log.cost.sum()) if len(log) else 0.0,
            "shortfall_days": int((st.scale < 1.0).sum()) if len(st) else 0,
            "shortfall_total": float(st.shortfall.sum()) if len(st) else 0.0,
            "rounding_cash_total": float(log.rounding_value.sum()) if len(log) else 0.0}


def with_and_without(prices: PriceTables, signals: pd.DataFrame, actions: pd.DataFrame, rate: float,
                     fill: str = "open", start: str | pd.Timestamp | None = None, *,
                     cost_fn: CostFn | None = None, capital: float = INITIAL_CAPITAL) -> pd.DataFrame:
    """One row per variant (baseline, settlement, whole_shares, both), in that order.

    Columns: CAGR, max drawdown and end value from ``bam.analytics.metrics``, the change in CAGR against the
    baseline row, completeness, and each variant's effects-log totals. ``cost_fn``, when given, applies to
    every row (the baseline row is then the frozen ledger with that cost function).
    """
    rows = []
    for name, effects in VARIANTS:
        r = run_ledger_realistic(prices, signals, actions, rate, replace(effects, cost_fn=cost_fn), fill, start,
                                 capital)
        row = {"variant": name, "complete": r.complete, "issues": len(r.issues), "sessions": len(r.daily)}
        if len(r.daily):
            s = metrics.nav_summary(r.daily, capital)
            row.update(start=s["start"], end=s["end"], cagr=s["cagr"], max_drawdown=s["max_drawdown"],
                       end_value=s["final_wealth"])
        else:
            row.update(start=None, end=None, cagr=np.nan, max_drawdown=np.nan, end_value=np.nan)
        rows.append({**row, **effects_totals(r)})
    table = pd.DataFrame(rows)
    table.insert(table.columns.get_loc("cagr") + 1, "cagr_change", table.cagr - table.cagr.iloc[0])
    return table
