"""Point-in-time Nifty 200 membership (hard rule 2: no survivorship bias)."""
from __future__ import annotations

import pandas as pd


class Membership:
    """Snapshots keyed by effective date; ``members_on(dt)`` uses the latest snapshot effective on/before ``dt``."""

    def __init__(self, table: pd.DataFrame):
        self.snapshots = {d: set(g.symbol) for d, g in table.groupby("effective_date")}
        self.effective = sorted(self.snapshots)

    def members_on(self, dt: pd.Timestamp) -> list[str] | None:
        """Sorted members on ``dt``, or None if no snapshot is effective yet."""
        past = [d for d in self.effective if d <= dt]
        return sorted(self.snapshots[max(past)]) if past else None
