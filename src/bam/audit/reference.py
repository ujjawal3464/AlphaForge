"""A9 independent reference implementations of the frozen BAM formulas.

Written from the rule text in docs/STRATEGY_RULES.md section 1, deliberately using different methods
from ``bam.signals`` (point lookups instead of shifted frames, explicit least squares instead of rolling
moments, an exponential recursion instead of the hand loop), so agreement is evidence the ported code
implements the rules, not just that it matches itself. Used only by the audit; never by the engine.

Every function works on one symbol's adjusted close history (a 1-D numpy array, NaN for missing) and a
position ``k`` (the review date's row), returning NaN when the rule's data requirement is not met.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

RF_DAILY = 1.065 ** (1 / 252) - 1


def ret_over(c: np.ndarray, k: int, n: int) -> float:
    """Simple return over ``n`` sessions ending at row k."""
    if k - n < 0:
        return np.nan
    a, b = c[k - n], c[k]
    return b / a - 1 if np.isfinite(a) and np.isfinite(b) else np.nan


def momentum(c: np.ndarray, k: int) -> float:
    """0.4 x 63-session + 0.3 x 126-session + 0.3 x 252-session return."""
    return 0.4 * ret_over(c, k, 63) + 0.3 * ret_over(c, k, 126) + 0.3 * ret_over(c, k, 252)


def sma(c: np.ndarray, k: int, n: int) -> float:
    """Mean of the last ``n`` closes ending at row k; NaN unless all n are valid."""
    if k - n + 1 < 0:
        return np.nan
    w = c[k - n + 1:k + 1]
    return float(np.mean(w)) if np.isfinite(w).all() else np.nan


def alpha_ols(c: np.ndarray, b: np.ndarray, k: int, window: int = 378) -> float:
    """OLS intercept of stock daily excess returns on index daily excess returns, last ``window`` returns.

    Fitted with ``numpy.linalg.lstsq`` on [1, x]. NaN unless all ``window`` stock returns are valid.
    """
    if k - window < 0:
        return np.nan
    cs, bs = c[k - window:k + 1], b[k - window:k + 1]
    y = cs[1:] / cs[:-1] - 1 - RF_DAILY
    x = bs[1:] / bs[:-1] - 1 - RF_DAILY
    if not (np.isfinite(y).all() and np.isfinite(x).all()):
        return np.nan
    coef, *_ = np.linalg.lstsq(np.column_stack([np.ones(window), x]), y, rcond=None)
    return float(coef[0])


def rsi_wilder_series(c: np.ndarray, period: int = 14) -> np.ndarray:
    """Wilder RSI for a whole history. Each gap-free run of closes is handled separately: the first
    ``period`` changes seed the averages (simple mean), then avg = avg + (x - avg) / period.

    Same rule as the engine, different arithmetic path (incremental form of Wilder's smoothing).
    """
    out = np.full(len(c), np.nan)
    valid = np.isfinite(c)
    i = 0
    while i < len(c):
        if not valid[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(c) and valid[j + 1]:
            j += 1
        seg = c[i:j + 1]
        d = np.diff(seg)
        if len(d) >= period:
            g, l = np.clip(d, 0, None), np.clip(-d, 0, None)
            ag, al = g[:period].mean(), l[:period].mean()
            for t in range(period - 1, len(d)):
                if t >= period:
                    ag += (g[t] - ag) / period
                    al += (l[t] - al) / period
                if ag == 0 and al == 0:
                    v = 50.0
                elif al == 0:
                    v = 100.0
                else:
                    v = 100 - 100 / (1 + ag / al)
                out[i + 1 + t] = v
        i = j + 1
    return out


def breadth_components(c: np.ndarray, b: np.ndarray, rsi: np.ndarray, k: int) -> dict | None:
    """The six binary tests at row k, or None if the stock is not breadth-eligible by the written rule
    (200 valid closes ending at k, a valid current close, and the 55-session comparison)."""
    if k - 199 < 0 or not np.isfinite(c[k - 199:k + 1]).all():
        return None
    r_stock, r_index = ret_over(c, k, 55), ret_over(b, k, 55)
    if not np.isfinite(r_stock):
        return None
    return {"rel55": r_stock > r_index, "rsi": rsi[k] > 50,
            **{f"sma{n}": c[k] > sma(c, k, n) for n in (20, 50, 100, 200)}}


def top10(scores: dict[str, float], n: int = 10) -> list[str]:
    """Highest ``n`` finite scores; ties broken alphabetically by symbol."""
    ranked = sorted(((-v, s) for s, v in scores.items() if np.isfinite(v)))
    return [s for _, s in ranked[:n]]


def review_row(cl: pd.DataFrame, bench: pd.Series, rsi: dict, members: list[str], dt: pd.Timestamp) -> dict:
    """Recompute one review from scratch: breadth, eligible count, momentum/alpha top 10, intersection."""
    k = cl.index.get_loc(dt)
    b = bench.to_numpy()
    mom, alp, comps = {}, {}, []
    for s in members:
        if s not in cl:
            continue
        c = cl[s].to_numpy()
        mom[s], alp[s] = momentum(c, k), alpha_ols(c, b, k)
        t = breadth_components(c, b, rsi[s], k)
        if t is not None:
            comps.append(t)
    breadth = float(np.mean([sum(t.values()) / 6 for t in comps])) if comps else np.nan
    m, a = top10(mom), top10(alp)
    return {"breadth": breadth, "breadth_eligible": len(comps), "momentum_top10": m, "alpha_top10": a,
            "intersection": sorted(set(m) & set(a)), "momentum": mom, "alpha": alp}
