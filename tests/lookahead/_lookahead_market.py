"""A small synthetic market for the A10 look-ahead tests (no real data)."""
import numpy as np
import pandas as pd

from bam.analytics.lookahead import SignalInputs

N_DAYS = 760
N_SYMBOLS = 36
FIRST_REVIEW_INDEX = 420  # after the 378-session alpha window and 252-session momentum lookback


def make_inputs(seed: int = 1) -> SignalInputs:
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2014-01-01", periods=N_DAYS)
    syms = [f"S{i:02d}" for i in range(N_SYMBOLS)]
    drift = rng.normal(0.0003, 0.0008, N_SYMBOLS)
    rets = rng.normal(drift, 0.018, (N_DAYS, N_SYMBOLS))
    close = 100 * np.exp(np.cumsum(rets, axis=0))
    close[:150, 3] = np.nan          # listed later
    close[500:503, 7] = np.nan       # short gap (alpha needs a complete window; RSI restarts)
    raw_close = close.copy()
    splits = [(5, 300, 2.0), (11, 470, 5.0), (19, 650, 0.5)]  # (symbol index, ex-date index, multiplier)
    for j, k, m in splits:           # raw prices fall by the multiplier on the ex-date
        raw_close[k:, j] /= m
    frames = []
    for j, s in enumerate(syms):
        c = raw_close[:, j]
        frames.append(pd.DataFrame({"date": days, "symbol": s, "open": c * (1 + rng.normal(0, 0.002, N_DAYS)),
                                    "close": c, "volume": rng.integers(1_000, 100_000, N_DAYS).astype(float)}))
    raw = pd.concat(frames, ignore_index=True).dropna(subset=["close"]).reset_index(drop=True)
    actions = pd.DataFrame({"symbol": [syms[j] for j, _, _ in splits] + [syms[2], syms[9]],
                            "date": [days[k] for _, k, _ in splits] + [days[480], days[600]],
                            "share_multiplier": [m for _, _, m in splits] + [1.0, 1.0],
                            "cash_per_share": [0.0, 0.0, 0.0, 2.5, 1.0], "review": ""})
    bench = pd.Series(10_000 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, N_DAYS))), index=days)
    first = sorted(rng.choice(syms, 28, replace=False))
    outsiders = [s for s in syms if s not in first]
    changed = sorted(set(first[4:]) | set(outsiders[:4]))  # four members replaced on days[560]
    membership = pd.concat([pd.DataFrame({"effective_date": days[0], "symbol": first}),
                            pd.DataFrame({"effective_date": days[560], "symbol": changed})], ignore_index=True)
    return SignalInputs(raw, actions, days, bench, membership)


def first_review(inp: SignalInputs) -> pd.Timestamp:
    return inp.days[FIRST_REVIEW_INDEX]
