"""BAM review log: universe, breadth, momentum and alpha top 10, intersection, equity gate.

Port of legacy ``build_bam_signals.py``; output columns and values are kept identical so the golden
signals file (``data/raw/legacy/draft_bam_signals.csv``) is reproduced exactly.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from bam.data import corporate_actions, store
from bam.signals import alpha as alpha_mod
from bam.signals import breadth as breadth_mod
from bam.signals import momentum as momentum_mod
from bam.signals.schedule import review_dates
from bam.universe.membership import Membership

TOP_N = 10
BREADTH_GATE = 0.5
FIRST_REVIEW = pd.Timestamp("2016-01-01")  # 2014-2015 is warm-up history
LEGACY_STATUS = "DRAFT - corporate-action and identity audit pending"


@dataclass
class SignalResult:
    signals: pd.DataFrame   # one row per review; same columns as legacy draft_bam_signals.csv
    rankings: pd.DataFrame  # one row per (review, member); same as legacy draft_signal_inputs.csv


def top_n(scores: pd.Series, members: list[str], n: int = TOP_N) -> pd.Series:
    """Highest ``n`` scores among members; ties keep alphabetical member order (stable sort)."""
    return scores.reindex(members).dropna().sort_values(ascending=False, kind="stable").head(n)


def build_signals(cl: pd.DataFrame, bench: pd.Series, days: pd.DatetimeIndex, membership: Membership,
                  first_review: pd.Timestamp = FIRST_REVIEW) -> SignalResult:
    """Compute every review from ``first_review`` that has a next session to execute on."""
    alpha = alpha_mod.rolling_alpha(cl, bench)
    momentum = momentum_mod.momentum_score(cl)
    tests, eligible = breadth_mod.breadth_tests(cl, bench)

    records, rankings = [], []
    for dt in review_dates(days):
        if dt < first_review:
            continue
        k = days.get_loc(dt)
        if k + 1 >= len(days):
            continue
        members = membership.members_on(dt)
        if members is None:
            continue
        ok = [s for s in members if s in cl and eligible.loc[dt, s]]
        breadth = float(tests.loc[dt, ok].mean() / breadth_mod.N_TESTS) if ok else np.nan
        m = top_n(momentum.loc[dt], members)
        a = top_n(alpha.loc[dt], members)
        intersection = sorted(set(m.index) & set(a.index))
        held = intersection if breadth >= BREADTH_GATE else []
        records.append({
            "signal_date": dt, "execution_date": days[k + 1], "members": len(members),
            "breadth_eligible": len(ok), "breadth": breadth, "momentum_top10": "|".join(m.index),
            "alpha_top10": "|".join(a.index), "intersection": "|".join(intersection), "target": "|".join(held),
            "status": LEGACY_STATUS,
        })
        for s in members:
            rankings.append({"date": dt, "symbol": s, "momentum": momentum.loc[dt].get(s),
                             "alpha_daily": alpha.loc[dt].get(s), "breadth_eligible": s in ok})
    return SignalResult(pd.DataFrame(records), pd.DataFrame(rankings))


def build_signals_from_store(raw_dir: Path = store.LEGACY_RAW, data_version: str = store.DATA_VERSION) -> SignalResult:
    """Load inputs from ``raw_dir`` (entitlements at ``data_version``) and build the review log."""
    days = store.load_trading_days(raw_dir)
    cl = corporate_actions.split_adjusted_closes(store.load_raw_prices(raw_dir),
                                                 store.load_entitlements(raw_dir, data_version), days)
    bench = store.load_index_close(days, "NIFTY50", raw_dir)
    return build_signals(cl, bench, days, Membership(store.load_membership(raw_dir)))
