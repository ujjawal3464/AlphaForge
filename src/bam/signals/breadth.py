"""Breadth (frozen): mean of six binary tests across eligible members.

Tests: 55-session return beats Nifty 50; Wilder RSI(14) > 50; close above SMA20, SMA50, SMA100, SMA200.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

RSI_PERIOD = 14
RELATIVE_LOOKBACK = 55
SMA_WINDOWS = [20, 50, 100, 200]
HISTORY_REQUIRED = 200
N_TESTS = 2 + len(SMA_WINDOWS)


def rsi_wilder(s: pd.Series, period: int = RSI_PERIOD) -> pd.Series:
    """Wilder RSI. Seed: arithmetic mean of the first ``period`` changes; restarts after any gap.

    50 when average gain and loss are both zero; 100 when only loss is zero.
    """
    vals = s.to_numpy()
    out = np.full(len(vals), np.nan)
    gains, losses, ag, al = [], [], None, None
    for i in range(1, len(vals)):
        if not np.isfinite(vals[i]) or not np.isfinite(vals[i - 1]):
            gains, losses, ag, al = [], [], None, None
            continue
        delta = vals[i] - vals[i - 1]
        gain, loss = max(delta, 0), max(-delta, 0)
        if ag is None:
            gains.append(gain)
            losses.append(loss)
            if len(gains) < period:
                continue
            ag, al = np.mean(gains), np.mean(losses)
        else:
            ag = (ag * (period - 1) + gain) / period
            al = (al * (period - 1) + loss) / period
        out[i] = 50 if ag == al == 0 else (100 if al == 0 else 100 - 100 / (1 + ag / al))
    return pd.Series(out, index=s.index)


def breadth_tests(cl: pd.DataFrame, bench: pd.Series) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (tests passed per date x symbol, 0-6; eligibility mask).

    Eligible: 200 valid closes in the last 200 sessions, a valid current close, a valid RSI and a
    valid close 55 sessions back.
    """
    rsi = cl.apply(rsi_wilder)
    tests = (cl / cl.shift(RELATIVE_LOOKBACK)).gt(bench / bench.shift(RELATIVE_LOOKBACK), axis=0).astype(float)
    tests = tests + rsi.gt(50).astype(float)
    for window in SMA_WINDOWS:
        tests += cl.gt(cl.rolling(window, min_periods=window).mean()).astype(float)
    count = cl.rolling(HISTORY_REQUIRED, min_periods=HISTORY_REQUIRED).count()
    eligible = count.eq(HISTORY_REQUIRED) & cl.notna() & rsi.notna() & cl.shift(RELATIVE_LOOKBACK).notna()
    return tests, eligible
