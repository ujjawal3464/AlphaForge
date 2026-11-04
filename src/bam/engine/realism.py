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
- ``slippage_bps`` (limitation 2, E3): buys fill at the execution price x (1 + bps / 10^4) and sales at
  x (1 - bps / 10^4); the execution price is the open, or the close with ``fill="close"``. Sizing pays for
  the slippage, so cash never goes negative. Positions are still valued at the unslipped price.
- ``max_volume_share`` (limitation 2, E3): flag only. A trade whose units exceed this share of that day's
  volume is flagged in ``effects_log``; the fill is never changed.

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
from bam.engine import charges
from bam.engine.ledger import (BISECTION_STEPS, DUST, INITIAL_CAPITAL, LedgerResult, PriceTables,
                               equal_weight_target_value, targets_by_execution_date)

# Share of a sale's value usable on the sale day, by effective date (docs/STRATEGY_RULES.md section 4.1:
# Zerodha moved from 80% to 100% same-day credit on 7 Oct 2024). The rest is usable from the next session.
SAME_DAY_CREDIT = (("1900-01-01", 0.80), ("2024-10-07", 1.00))
SHORTFALL_TOL = 1e-6  # rupees; a buy need above usable cash by less than this is not scaled

BPS = 1e4  # basis points per unit
# E1 columns, then E3's: rupees lost to slippage, that day's volume, units / volume and the capacity flag.
# ``price`` is the fill price (after slippage) for a trade, the unslipped execution price otherwise.
EFFECTS_LOG_COLUMNS = ["date", "symbol", "side", "intended_change", "quantity_change", "price", "notional",
                       "cost", "settlement_scale", "rounding_value", "traded", "slippage", "volume",
                       "volume_share", "capacity_flag"]
CAPACITY_COLUMNS = ["date", "symbol", "side", "quantity_change", "volume", "volume_share"]
SETTLEMENT_LOG_COLUMNS = ["date", "same_day_credit", "sale_value", "usable", "buy_need", "scale", "shortfall",
                          "held_to_next_session"]

CostFn = Callable[[str, float, pd.Timestamp, str], float]


@dataclass(frozen=True)
class Effects:
    """Which simplifications to switch off. Every field is off by default (= the frozen ledger)."""
    settlement: bool = False
    whole_shares: bool = False
    cost_fn: CostFn | None = None
    slippage_bps: float = 0.0                # >= 0; 0 = fill at the execution price (E1)
    max_volume_share: float | None = None    # in (0, 1]; None = no capacity flags

    def __post_init__(self):
        bps = self.slippage_bps
        if isinstance(bps, bool) or not isinstance(bps, (int, float)) or not 0 <= bps < BPS:
            raise ValueError(f"slippage_bps must be a number in [0, {BPS:g}), not {bps!r}")
        share = self.max_volume_share
        if share is not None and (isinstance(share, bool) or not isinstance(share, (int, float))
                                  or not 0 < share <= 1):
            raise ValueError(f"max_volume_share must be None or a number in (0, 1], not {share!r}")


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


def fill_price(px: float, change: float, slippage_bps: float) -> float:
    """Execution price after slippage: a buy (``change > 0``) pays ``bps`` more, a sale gets ``bps`` less.
    Exactly ``px`` when ``slippage_bps`` is 0, so E1 results are unchanged."""
    if not slippage_bps:
        return px
    return px * (1 + slippage_bps / BPS) if change > 0 else px * (1 - slippage_bps / BPS)


def _sizing_cost(cost_of: CostFn, slippage_bps: float) -> CostFn:
    """Cost of a trade of ``value`` rupees at the unslipped price: its slippage plus ``cost_of`` on the
    rupees actually traded at the fill price (used to size the rebalance so slippage is paid from wealth)."""
    if not slippage_bps:
        return cost_of
    b = slippage_bps / BPS

    def cost(side, value, dt, symbol):
        filled = value * (1 + b) if side == "buy" else value * (1 - b)
        return value * b + cost_of(side, filled, dt, symbol)
    return cost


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

    With ``slippage_bps`` the rebalance is sized at the unslipped price with each trade's slippage counted
    as a cost (``_sizing_cost``); the trade then fills at ``fill_price``, and ``trades.price`` and
    ``notional`` are at that price. ``max_volume_share`` only sets ``effects_log.capacity_flag``.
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
    bps, max_share = effects.slippage_bps, effects.max_volume_share
    sizing_cost = _sizing_cost(cost_of, bps)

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
            if effects.cost_fn is None and not bps:
                target_value = equal_weight_target_value(wealth, old, selected, symbols, rate)
            else:
                target_value = target_value_with_cost_fn(wealth, old, selected, symbols, sizing_cost, dt)
            new = {s: target_value / len(selected) / px[s] for s in selected}
            intended = {s: new.get(s, 0) - units.get(s, 0) for s in symbols}

            scale = 1.0
            if effects.settlement:  # cash needed and credited at the fill price (after slippage)
                buys = {s: c * fill_price(px[s], c, bps) for s, c in intended.items() if c * px[s] >= DUST}
                sales = {s: -c * fill_price(px[s], c, bps) for s, c in intended.items() if -c * px[s] >= DUST}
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
                return (abs(planned[s] - change) * fill_price(px[s], intended[s], bps)
                        if effects.whole_shares else 0.0)

            for s in symbols:
                change = new.get(s, 0) - units.get(s, 0)
                logged = abs(intended[s] * px[s]) >= DUST
                volume = float(vol.loc[dt, s])
                if abs(change * px[s]) < DUST:
                    if logged:
                        effects_log.append({"date": dt, "symbol": s, "side": _side(intended[s]),
                                            "intended_change": intended[s], "quantity_change": 0.0, "price": px[s],
                                            "notional": 0.0, "cost": 0.0,
                                            "settlement_scale": scale if intended[s] > 0 else 1.0,
                                            "rounding_value": rounding(s, change), "traded": False,
                                            "slippage": 0.0, "volume": volume, "volume_share": 0.0,
                                            "capacity_flag": False})
                    continue
                price = fill_price(px[s], change, bps)
                notional = change * price
                cost = cost_of(_side(notional), abs(notional), dt, s)
                cash -= notional + cost
                day_cost += cost
                turnover += abs(notional)
                trades.append({"date": dt, "symbol": s, "quantity_change": change, "price": price,
                               "notional": notional, "cost": cost})
                # Capacity: flag only, the fill above is never changed (volume > 0 is checked before trading).
                share = abs(change) / volume
                effects_log.append({"date": dt, "symbol": s, "side": _side(notional), "intended_change": intended[s],
                                    "quantity_change": change, "price": price, "notional": notional, "cost": cost,
                                    "settlement_scale": scale if intended[s] > 0 else 1.0,
                                    "rounding_value": rounding(s, change), "traded": True,
                                    "slippage": abs(change * (price - px[s])), "volume": volume,
                                    "volume_share": share,
                                    "capacity_flag": max_share is not None and abs(change) > max_share * volume})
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
    """Totals of one run's effects logs: costs, settlement shortfalls, rounding leftovers, slippage and
    capacity flags."""
    log, st = result.effects_log, result.settlement_log
    return {"trades": int(log.traded.sum()) if len(log) else 0,
            "total_cost": float(log.cost.sum()) if len(log) else 0.0,
            "shortfall_days": int((st.scale < 1.0).sum()) if len(st) else 0,
            "shortfall_total": float(st.shortfall.sum()) if len(st) else 0.0,
            "rounding_cash_total": float(log.rounding_value.sum()) if len(log) else 0.0,
            "slippage_total": float(log.slippage.sum()) if len(log) else 0.0,
            "capacity_flags": int(log.capacity_flag.sum()) if len(log) else 0}


def capacity_flags(result: RealisticResult) -> pd.DataFrame:
    """The trades ``max_volume_share`` flagged: date, symbol, side, units (``quantity_change``), that day's
    volume and units / volume. Empty when the flag was off or nothing exceeded it."""
    log = result.effects_log
    if not len(log):
        return pd.DataFrame(columns=CAPACITY_COLUMNS)
    return log.loc[log.capacity_flag.astype(bool), CAPACITY_COLUMNS].reset_index(drop=True)


def _bps_label(bps: float) -> str:
    return f"{float(bps):g}bps"


def variants(slippage_bps=(), rates: charges.RateTable | None = None, cost_fn: CostFn | None = None,
             max_volume_share: float | None = None) -> list[tuple[str, Effects, str]]:
    """The ``with_and_without`` rows in their fixed order, as ``(name, effects, costs label)``:

    - ``baseline``, ``settlement``, ``whole_shares``, ``both`` (E1);
    - ``slippage_<N>bps`` for each value of ``slippage_bps``, in the order given;
    - with ``rates`` (an E2 ``RateTable``): ``real_charges`` (``charges.cost_fn(rates)`` in place of the
      proportional rate) and ``all_effects`` (settlement, whole shares and real charges), then
      ``all_effects_slippage_<N>bps`` for each slippage value.

    ``cost_fn`` applies to every row without ``real`` in its costs label; ``max_volume_share`` to every row
    (flag only). ``rates`` and ``cost_fn`` together are refused: the rows would mix two cost models.
    """
    if rates is not None and cost_fn is not None:
        raise ValueError("give rates or cost_fn, not both")
    slippage_bps = list(slippage_bps)
    labels = [_bps_label(b) for b in slippage_bps]
    if len(set(labels)) != len(labels):
        raise ValueError(f"slippage values repeat: {slippage_bps}")
    costs = "proportional rate" if cost_fn is None else "cost_fn"
    base = Effects(cost_fn=cost_fn, max_volume_share=max_volume_share)
    out = [(name, replace(e, cost_fn=cost_fn, max_volume_share=max_volume_share), costs) for name, e in VARIANTS]
    out += [(f"slippage_{label}", replace(base, slippage_bps=b), costs) for b, label in zip(slippage_bps, labels)]
    if rates is not None:
        real = charges.cost_fn(rates)
        out.append(("real_charges", replace(base, cost_fn=real), "real charges table"))
        every = replace(base, settlement=True, whole_shares=True, cost_fn=real)
        out.append(("all_effects", every, "real charges table"))
        out += [(f"all_effects_slippage_{label}", replace(every, slippage_bps=b), "real charges table")
                for b, label in zip(slippage_bps, labels)]
    return out


def realism_caveats(rates: charges.RateTable | None = None, max_volume_share: float | None = None,
                    slippage_bps=()) -> list[str]:
    """Caveats for a ``with_and_without`` table with these options."""
    out = ["Sensitivity only: the baseline row is the frozen rules, and the protected numbers are unchanged. "
           "Each other row switches simplifications off (docs/STRATEGY_RULES.md section 4).",
           "Cash dividends are credited on the ex-date in every row."]
    if rates is None:
        out.append("No charges table was given (--rates), so the 'real_charges' and 'all_effects' rows are left "
                   "out; every row uses the proportional stock cost.")
    else:
        out.append(f"Real charges from {rates.path.name} ({rates.start}..{rates.end}); exact rupees, no "
                   "contract-note rounding; DP charged once per sell trade (bam.engine.charges.cost_fn).")
    if slippage_bps:
        out.append("Slippage is a flat assumption in basis points on every trade (buys pay more, sales get less), "
                   "not measured from order books.")
    if max_volume_share is None:
        out.append("Capacity not checked: no --max-volume-share given.")
    else:
        out.append(f"Capacity flags mark trades above {max_volume_share:g} x that day's volume. Flags only: the "
                   "fills are not changed, so a flagged trade may not have been fillable at that price.")
    return out


def with_and_without(prices: PriceTables, signals: pd.DataFrame, actions: pd.DataFrame, rate: float,
                     fill: str = "open", start: str | pd.Timestamp | None = None, *,
                     cost_fn: CostFn | None = None, capital: float = INITIAL_CAPITAL,
                     slippage_bps=(), max_volume_share: float | None = None,
                     rates: charges.RateTable | None = None, results: dict | None = None) -> pd.DataFrame:
    """One row per variant, in the fixed order of ``variants``: baseline, settlement, whole_shares, both,
    then the slippage rows, then (with ``rates``) the real-charges rows.

    Columns: CAGR, max drawdown and end value from ``bam.analytics.metrics``, the change in CAGR against the
    baseline row, completeness, each variant's effects-log totals, its costs label and slippage. ``cost_fn``,
    when given, applies to every row (the baseline row is then the frozen ledger with that cost function).
    ``table.attrs["caveats"]`` holds ``realism_caveats``. Pass a dict as ``results`` to get each variant's
    ``RealisticResult`` by name.
    """
    rows = []
    for name, effects, costs in variants(slippage_bps, rates, cost_fn, max_volume_share):
        r = run_ledger_realistic(prices, signals, actions, rate, effects, fill, start, capital)
        if results is not None:
            results[name] = r
        row = {"variant": name, "complete": r.complete, "issues": len(r.issues), "sessions": len(r.daily)}
        if len(r.daily):
            s = metrics.nav_summary(r.daily, capital)
            row.update(start=s["start"], end=s["end"], cagr=s["cagr"], max_drawdown=s["max_drawdown"],
                       end_value=s["final_wealth"])
        else:
            row.update(start=None, end=None, cagr=np.nan, max_drawdown=np.nan, end_value=np.nan)
        rows.append({**row, **effects_totals(r), "costs": costs, "slippage_bps": float(effects.slippage_bps)})
    table = pd.DataFrame(rows)
    table.insert(table.columns.get_loc("cagr") + 1, "cagr_change", table.cagr - table.cagr.iloc[0])
    table.attrs["caveats"] = realism_caveats(rates, max_volume_share, slippage_bps)
    return table
