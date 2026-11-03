"""Review dates (frozen): last trading close on/before the 15th, and last trading close of each month."""
from __future__ import annotations

import pandas as pd


def review_dates(days: pd.DatetimeIndex) -> list[pd.Timestamp]:
    """Sorted unique review dates over ``days`` (a short month can make both dates the same day)."""
    out = []
    for _, group in pd.Series(days, index=days).groupby(days.to_period("M")):
        for subset in (group[group.dt.day <= 15], group):
            if len(subset):
                out.append(subset.iloc[-1])
    return sorted(set(out))
