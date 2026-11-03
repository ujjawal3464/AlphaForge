"""Split/bonus adjustment for signal prices (docs/STRATEGY_RULES.md: corporate actions).

Signals use split/bonus-adjusted closes; execution and valuation use raw exchange prices.
Cash dividends are not adjusted here (they are credited by the ledger on ex-date).
"""
from __future__ import annotations

import pandas as pd


def split_adjusted_closes(raw: pd.DataFrame, actions: pd.DataFrame, days: pd.DatetimeIndex) -> pd.DataFrame:
    """Date x symbol closes on ``days``, with history before each ex-date divided by its share multiplier.

    Actions are applied in file order. Non-positive closes become missing.
    """
    cl = raw.pivot(index="date", columns="symbol", values="close").reindex(days)
    for a in actions[actions.share_multiplier.ne(1)].itertuples():
        if a.symbol in cl:
            cl.loc[cl.index < a.date, a.symbol] /= a.share_multiplier
    return cl.where(cl.gt(0))
