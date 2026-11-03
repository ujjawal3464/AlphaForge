"""Park idle capital in fixed ETF choices while BAM is in cash (docs/STRATEGY_RULES.md: parking rules).

Port of ``simulate`` in legacy ``bam_parking_2022.py``; arithmetic order is kept identical.

- On the first cash session, buy the parking asset(s) at the execution price (open, or close as a
  sensitivity), splitting idle capital equally; weights then drift, no rebalancing.
- Hold through consecutive cash reviews; mark at the close.
- On the first equity session, sell at the execution price, then take BAM's stock return for that day.
- An asset not yet listed at entry keeps its share in cash for the whole interval (disclosed as a fallback).
- A missing execution price or zero volume raises ``ValueError``: the comparison is reported as unavailable.
  Marks (not fills) may use a close carried forward up to 5 sessions.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

INITIAL_CAPITAL = 1e6
MARK_FFILL_LIMIT = 5


@dataclass
class ParkingInputs:
    base_open: pd.DataFrame   # BAM + cash ledger, open fill, indexed by date (needs nav, regime)
    base_close: pd.DataFrame  # same with close fill
    price: dict               # asset -> bars reindexed to base_open.index
    first: dict               # asset -> first date with a valid open (listing)

    def base(self, fill: str) -> pd.DataFrame:
        return self.base_open if fill == "open" else self.base_close


def prepare_prices(etf: pd.DataFrame, assets: list[str], index: pd.Index, stale_flag: bool = False) -> tuple[dict, dict]:
    """Per-asset bars on the ledger's dates; closes carried forward up to 5 sessions for marking only."""
    price = {s: etf[etf.symbol.eq(s)].set_index("date").sort_index().reindex(index) for s in assets}
    for d in price.values():
        if stale_flag:
            d["stale_mark"] = d.close.isna()
        d["close"] = d.close.ffill(limit=MARK_FFILL_LIMIT)
    first = {s: price[s].open.first_valid_index() for s in assets}
    return price, first


def simulate(inp: ParkingInputs, names: tuple, start: pd.Timestamp, fill: str, cost: float):
    """Run one fixed parking choice from ``start``.

    Returns (daily, intervals, trades, fallbacks) DataFrames. ``names`` empty = stay in cash (0%).
    A run that starts on the ledger's first day includes the initial stock purchase; later cohorts
    start from the ledger's NAV path rebased to the starting capital.
    """
    base = inp.base(fill)
    price, first = inp.price, inp.first
    rr = base.nav.pct_change(fill_method=None)
    rr.iloc[0] = base.nav.iloc[0] / INITIAL_CAPITAL - 1
    nav = INITIAL_CAPITAL
    units, reserve, in_cash = {}, 0.0, False
    daily, intervals, trades, fallbacks = [], [], [], []
    entry, entry_nav, peak, worst, dd = None, 0.0, 0.0, 0.0, 0.0
    for dt, row in base.loc[start:].iterrows():
        wanted = row.regime == "cash"
        fees = 0.0
        if in_cash:
            column = "close" if wanted else fill
            nav = reserve
            for s, q in units.items():
                bar = price[s].loc[dt]
                mark = bar[column]
                if not np.isfinite(mark) or mark <= 0 or (not wanted and not bar.volume > 0):
                    raise ValueError(f"{s}: missing {column} on {dt.date()}")
                nav += q * mark
                if not wanted:
                    fee = q * mark * cost
                    fees += fee
                    nav -= fee
                    trades.append({"date": dt, "asset": s, "side": "sell", "units": q, "price": mark,
                                   "notional": q * mark, "cost": fee, "daily_volume": bar.volume,
                                   "day_volume_fraction": q / bar.volume})
            if not wanted:
                worst = min(worst, nav / entry_nav - 1)
                dd = min(dd, nav / peak - 1)
                intervals.append({"entry": entry, "exit": dt, "entry_capital": entry_nav, "exit_capital": nav,
                                  "net_parking_return": nav / entry_nav - 1, "worst_loss_from_entry": worst,
                                  "max_interval_drawdown": dd, "open_interval": False})
                units, reserve, in_cash = {}, 0.0, False
        if not wanted or not in_cash:
            # Full-period run includes the initial stock purchase. Later cohorts start in cash.
            if dt != start or start == base.index[0]:
                nav *= 1 + rr.loc[dt]
        if wanted and not in_cash:
            entry, entry_nav = dt, nav
            reserve = nav if not names else 0.0
            units = {}
            for s in names:
                allocation = entry_nav / len(names)
                if dt < first[s]:
                    reserve += allocation
                    fallbacks.append({"entry": dt, "asset": s, "allocation": allocation,
                                      "reason": "Not yet listed; this leg remains cash for the entire interval"})
                    continue
                bar = price[s].loc[dt]
                mark = bar[fill]
                if not np.isfinite(mark) or mark <= 0 or not bar.volume > 0:
                    raise ValueError(f"{s}: missing entry {fill} on {dt.date()}")
                invested = allocation / (1 + cost)
                q = invested / mark
                units[s] = q
                fee = allocation - invested
                fees += fee
                trades.append({"date": dt, "asset": s, "side": "buy", "units": q, "price": mark, "notional": invested,
                               "cost": fee, "daily_volume": bar.volume, "day_volume_fraction": q / bar.volume})
            nav = reserve + sum(q * price[s].loc[dt, "close"] for s, q in units.items())
            peak = max(entry_nav, nav)
            worst = min(0.0, nav / entry_nav - 1)
            dd = worst
            in_cash = True
        if wanted:
            peak = max(peak, nav)
            worst = min(worst, nav / entry_nav - 1)
            dd = min(dd, nav / peak - 1)
        daily.append({"date": dt, "nav": nav, "bam_regime": row.regime, "parking_cost": fees})
    if in_cash:
        intervals.append({"entry": entry, "exit": base.index[-1], "entry_capital": entry_nav, "exit_capital": nav,
                          "net_parking_return": nav / entry_nav - 1, "worst_loss_from_entry": worst,
                          "max_interval_drawdown": dd, "open_interval": True})
    return pd.DataFrame(daily), pd.DataFrame(intervals), pd.DataFrame(trades), pd.DataFrame(fallbacks)
