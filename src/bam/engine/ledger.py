"""BAM stock/cash ledger on unadjusted exchange prices.

Port of legacy ``run_bam_ledger.py``. Arithmetic order is kept identical so outputs match the legacy
``draft_nav_*``, ``draft_trades_*``, ``draft_dividends_*`` and ``draft_ledger_audit*`` files byte for byte.

Rules (docs/STRATEGY_RULES.md): trade at the next session's open (close fill is a sensitivity), equal
weight across the target list, proportional cost on actual turnover, fractional units, cash at 0%
interest, cash dividends credited on ex-date, split/bonus multipliers applied to held units on ex-date.
Known approximations (docs/STRATEGY_RULES.md section 4): sale proceeds are reused the same day.

The ledger stops at the first problem it cannot handle and reports it in ``issues``:
a held stock with a corporate action flagged for review, a missing or zero-volume execution price,
or a missing closing valuation. It never fills on carried-forward prices (hard rule 3).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from bam.engine.costs import STOCK_COST_PER_SIDE

INITIAL_CAPITAL = 1_000_000.0
BISECTION_STEPS = 60
DUST = 1e-7  # rupee value below which a position change is not traded
LEGACY_STATUS = ("Research model with idealized funding and ex-date dividend credit, before tax. "
                 "See Method for source reconciliation and execution limitations.")


@dataclass
class PriceTables:
    """Date x symbol tables of unadjusted open, close and volume."""
    open: pd.DataFrame
    close: pd.DataFrame
    volume: pd.DataFrame

    @classmethod
    def from_raw(cls, raw: pd.DataFrame) -> "PriceTables":
        return cls(*(raw.pivot(index="date", columns="symbol", values=v) for v in ("open", "close", "volume")))


@dataclass
class LedgerResult:
    daily: pd.DataFrame
    trades: pd.DataFrame
    dividends: pd.DataFrame
    issues: list = field(default_factory=list)
    sessions: int = 0  # sessions the ledger should have covered

    @property
    def complete(self) -> bool:
        return len(self.daily) == self.sessions


def targets_by_execution_date(signals: pd.DataFrame) -> dict[pd.Timestamp, list[str]]:
    target = signals.target.fillna("")
    return {d: t.split("|") if t else [] for d, t in zip(signals.execution_date, target)}


def equal_weight_target_value(wealth: float, old: dict[str, float], selected: list[str], symbols: list[str],
                              rate: float) -> float:
    """Total rupees to hold in ``selected`` so that holdings + costs on the resulting turnover = wealth.

    Solved by bisection because turnover depends on the target value.
    """
    if not selected:
        return 0.0

    def traded(v):
        return sum(abs((v / len(selected) if s in selected else 0) - old[s]) for s in symbols)

    lo, hi = 0.0, wealth
    for _ in range(BISECTION_STEPS):
        mid = (lo + hi) / 2
        if mid + rate * traded(mid) > wealth:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def run_ledger(prices: PriceTables, signals: pd.DataFrame, actions: pd.DataFrame, rate: float,
               fill: str = "open", start: str | pd.Timestamp | None = None,
               capital: float = INITIAL_CAPITAL) -> LedgerResult:
    """Simulate from the first execution date on/after ``start`` to the last price date.

    ``signals`` needs ``execution_date`` and ``target`` ('|'-joined symbols, empty = cash).
    ``fill`` is 'open' (frozen rule) or 'close' (sensitivity).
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

    cash = capital
    units: dict[str, float] = {}
    daily, trades, divs, issues = [], [], [], []
    for dt in days:
        # 1. Corporate actions on held units, at the ex-date (before any trade that day).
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

        # 2. Rebalance to the equal-weight target on execution dates.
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
            target_value = equal_weight_target_value(wealth, old, selected, symbols, rate)
            new = {s: target_value / len(selected) / px[s] for s in selected}
            for s in symbols:
                change = new.get(s, 0) - units.get(s, 0)
                if abs(change * px[s]) < DUST:
                    continue
                notional = change * px[s]
                cost = abs(notional) * rate
                cash -= notional + cost
                day_cost += cost
                turnover += abs(notional)
                trades.append({"date": dt, "symbol": s, "quantity_change": change, "price": px[s],
                               "notional": notional, "cost": cost})
            units = new

        # 3. Value at the close.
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
    return LedgerResult(pd.DataFrame(daily), pd.DataFrame(trades), pd.DataFrame(divs), issues, len(days))


def ledger_suffix(fill: str = "open", start: str | None = None) -> str:
    """Legacy file-name suffix: '' | '_close', then '_<start year>' when a start date is given."""
    return ("_close" if fill == "close" else "") + (f"_{str(start)[:4]}" if start else "")


def run_gross_and_net(prices: PriceTables, signals: pd.DataFrame, actions: pd.DataFrame, fill: str = "open",
                      start: str | None = None) -> tuple[dict[str, LedgerResult], dict]:
    """Gross (no cost) and net (stock cost) ledgers plus the legacy audit summary."""
    results, summary = {}, {}
    for label, rate in (("gross", 0.0), ("net", STOCK_COST_PER_SIDE)):
        r = run_ledger(prices, signals, actions, rate, fill, start)
        results[label] = r
        summary[label] = {"days_completed": len(r.daily), "issues": r.issues, "complete_price_path": r.complete}
    summary["status"] = LEGACY_STATUS
    return results, summary
