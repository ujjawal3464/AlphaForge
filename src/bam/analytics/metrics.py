"""Deterministic performance metrics for BAM ledgers and parking runs.

Each function reproduces a formula already used to produce the protected baseline numbers
(docs/STRATEGY_RULES.md section 3), with the same arithmetic order, so a value computed here equals
the legacy value bit for bit:

- CAGR and max drawdown: as in ``bam.analytics.parking_studies`` (legacy ``bam_parking_2022.py``).
- Review counts, cash intervals, sessions in cash, annual returns and gross CAGR: as in
  ``bam.legacy_repro.check_protected``.

No new definitions are introduced. Drawdowns use daily closes only (docs/STRATEGY_RULES.md section 4).
All functions are pure: they read the frames passed in and return plain numbers or lists.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

INITIAL_CAPITAL = 1e6
DAYS_PER_YEAR = 365.25


def years_between(start, end) -> float:
    """Calendar years from ``start`` to ``end``: days / 365.25."""
    return (pd.Timestamp(end) - pd.Timestamp(start)).days / DAYS_PER_YEAR


def cagr(final_wealth: float, start, end, capital: float = INITIAL_CAPITAL) -> float:
    """Compound annual growth rate: (final / capital) ** (1 / years) - 1, years = days / 365.25.

    ``start`` is the first session of the run (the day capital is deployed), ``end`` the last close.
    """
    return (final_wealth / capital) ** (1 / years_between(start, end)) - 1


def nav_cagr(dates: pd.Series, nav: pd.Series, capital: float = INITIAL_CAPITAL) -> float:
    """CAGR of a daily NAV path from its first to its last date."""
    return cagr(nav.iloc[-1], dates.iloc[0], dates.iloc[-1], capital)


def max_drawdown(nav: pd.Series, capital: float = INITIAL_CAPITAL) -> float:
    """Largest fall from a running high of daily closing NAV, as a negative fraction (0.0 if none).

    The running high starts at ``capital``, so a loss on day one counts as drawdown.
    """
    high = np.maximum.accumulate(np.r_[capital, nav])[1:]
    return float((nav / high - 1).min())


def cash_mask(regime: pd.Series) -> pd.Series:
    """True on sessions the BAM ledger holds no stocks (``regime == 'cash'``)."""
    return regime.eq("cash")


def sessions_in_cash(regime: pd.Series) -> int:
    """Number of daily closes on which BAM holds no stocks."""
    return int(cash_mask(regime).sum())


def cash_intervals(dates: pd.Series, regime: pd.Series) -> list[tuple[str, str | None]]:
    """Cash intervals as (entry, re-entry) dates 'YYYY-MM-DD'.

    Entry is the first cash session (stocks sold at that session's fill); re-entry is the first session
    back in equity. An interval still open on the last date has re-entry ``None``.
    ``dates`` and ``regime`` are aligned columns of a ledger's daily NAV frame.
    """
    dates = pd.Series(pd.to_datetime(dates.to_numpy()))
    cash = pd.Series(cash_mask(regime).to_numpy())
    starts = dates[cash & ~cash.shift(fill_value=False)].dt.strftime("%Y-%m-%d").tolist()
    ends = dates[~cash & cash.shift(fill_value=False)].dt.strftime("%Y-%m-%d").tolist()
    return list(zip(starts, ends + [None] * (len(starts) - len(ends))))


def reviews_in_window(signals: pd.DataFrame, start, end) -> pd.DataFrame:
    """Reviews whose execution date falls within [start, end] (both inclusive)."""
    sig = signals.assign(execution_date=pd.to_datetime(signals.execution_date)).fillna({"target": ""})
    return sig[sig.execution_date.between(pd.Timestamp(start), pd.Timestamp(end))]


def review_counts(signals: pd.DataFrame, start, end) -> dict[str, int]:
    """Review decisions and cash review decisions (empty target) executed within [start, end]."""
    sig = reviews_in_window(signals, start, end)
    return {"review_decisions": len(sig), "cash_review_decisions": int(sig.target.eq("").sum())}


def annual_returns(dates: pd.Series, nav: pd.Series, capital: float = INITIAL_CAPITAL) -> dict[int, float]:
    """Calendar-year returns from year-end closing NAV; the first year is measured from ``capital``.

    The last year is year-to-date if the path ends before 31 December.
    """
    s = pd.Series(nav.to_numpy(), index=pd.to_datetime(dates.to_numpy()))
    yearly = s.groupby(s.index.year).last()
    yr = yearly.pct_change()
    yr.iloc[0] = yearly.iloc[0] / capital - 1
    return {int(y): float(r) for y, r in yr.items()}


def nav_summary(daily: pd.DataFrame, capital: float = INITIAL_CAPITAL) -> dict:
    """Start, end, final wealth, CAGR and max drawdown of a daily NAV frame (columns ``date``, ``nav``)."""
    return {"start": pd.Timestamp(daily.date.iloc[0]).strftime("%Y-%m-%d"),
            "end": pd.Timestamp(daily.date.iloc[-1]).strftime("%Y-%m-%d"),
            "sessions": len(daily), "final_wealth": float(daily.nav.iloc[-1]),
            "cagr": nav_cagr(daily.date, daily.nav, capital), "max_drawdown": max_drawdown(daily.nav, capital)}


def bam_cash_facts(net: pd.DataFrame, gross: pd.DataFrame, signals: pd.DataFrame,
                   capital: float = INITIAL_CAPITAL) -> dict:
    """The BAM + cash facts of docs/STRATEGY_RULES.md section 3 for one ledger window.

    ``net``/``gross``: ledger daily frames (``date``, ``nav``, ``regime``) over the same sessions.
    Gross CAGR uses the net path's dates, as the legacy check does.
    """
    first, last = net.date.iloc[0], net.date.iloc[-1]
    intervals = cash_intervals(net.date, net.regime)
    return {**review_counts(signals, first, last), "cash_intervals": len(intervals),
            "cash_sessions": sessions_in_cash(net.regime), "total_sessions": len(net),
            "net_cagr": nav_cagr(net.date, net.nav, capital),
            "gross_cagr": cagr(gross.nav.iloc[-1], first, last, capital),
            "max_drawdown": max_drawdown(net.nav, capital), "final_wealth": float(net.nav.iloc[-1])}
