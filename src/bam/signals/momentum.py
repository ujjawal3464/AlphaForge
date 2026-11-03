"""Momentum score (frozen): 0.4 x 63-session + 0.3 x 126-session + 0.3 x 252-session return."""
from __future__ import annotations

import pandas as pd

MOMENTUM_WEIGHTS = [(0.4, 63), (0.3, 126), (0.3, 252)]  # (weight, sessions)


def momentum_score(cl: pd.DataFrame) -> pd.DataFrame:
    """Date x symbol score on split/bonus-adjusted closes; missing where any lookback close is missing."""
    return sum(w * (cl / cl.shift(n) - 1) for w, n in MOMENTUM_WEIGHTS)
