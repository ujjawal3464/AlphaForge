"""Alpha (frozen): OLS intercept of daily excess returns on Nifty 50 daily excess returns, 378 sessions."""
from __future__ import annotations

import pandas as pd

ALPHA_WINDOW = 378
RISK_FREE_ANNUAL = 0.065


def daily_risk_free(annual: float = RISK_FREE_ANNUAL) -> float:
    return (1 + annual) ** (1 / 252) - 1


def rolling_alpha(cl: pd.DataFrame, bench: pd.Series, window: int = ALPHA_WINDOW,
                  rf: float | None = None) -> pd.DataFrame:
    """Date x symbol daily OLS intercept, alpha = mean(y) - beta * mean(x), beta = cov(y, x) / var(x).

    Requires a complete window (``min_periods = window``): any missing return in the window gives NaN.
    """
    rf = daily_risk_free() if rf is None else rf
    y = cl.pct_change(fill_method=None) - rf
    x = bench.pct_change(fill_method=None) - rf
    roll_y = y.rolling(window, min_periods=window)
    roll_x = x.rolling(window, min_periods=window)
    beta = roll_y.cov(x).div(roll_x.var(), axis=0)
    return roll_y.mean() - beta.mul(roll_x.mean(), axis=0)
