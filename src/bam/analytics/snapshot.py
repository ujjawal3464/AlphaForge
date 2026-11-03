"""B1: deterministic snapshot of BAM's state at the close of one date (docs/ARCHITECTURE.md section 4).

``build_snapshot(inputs, as_of)`` sees only what was known at the close of ``as_of``: the inputs are cut with
``bam.analytics.lookahead.truncate_signal_inputs`` (prices, NIFTY50 closes and entitlements dated on or before
``as_of``; membership snapshots effective on or before it; the calendar to the next session's *date* only).
Every number comes from the frozen signal code (``bam.signals``); nothing is re-derived except the per-test
breadth shares, which ``breadth.breadth_tests`` does not expose: they are rebuilt from the same expressions and
constants and checked to sum exactly to ``breadth_tests`` for every eligible member, or the snapshot refuses.

Research only: the snapshot reports the rule's state; it is not a recommendation.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

from bam.analytics.lookahead import SignalInputs, truncate_signal_inputs
from bam.data import corporate_actions
from bam.signals import alpha as alpha_mod
from bam.signals import breadth as breadth_mod
from bam.signals import momentum as momentum_mod
from bam.signals.schedule import review_dates
from bam.signals.select import BREADTH_GATE, FIRST_REVIEW, top_n
from bam.universe.membership import Membership

DISCLAIMER = "Research only, not investment advice. Past results don't predict future returns."
COMPONENTS = ["relative_55_vs_nifty50", "rsi14_above_50"] + [f"close_above_sma{w}" for w in breadth_mod.SMA_WINDOWS]
STANDING_CAVEATS = [
    "Nifty 200 membership is reconstructed from NSE notices, not certified (docs/STRATEGY_RULES.md section 4).",
    "Demergers and rights issues are not adjusted in signal prices (A9c rule gap; owner decision open).",
    "Signals use split/bonus-adjusted closes up to the as-of close; positions change only at the next session's "
    "open after a review.",
]


class SnapshotDateError(ValueError):
    """The as-of date cannot be snapshotted from the data (not a session, no closes, no membership)."""


def _d(x) -> str | None:
    return None if x is None or pd.isna(x) else pd.Timestamp(x).strftime("%Y-%m-%d")


def _known_inputs(inp: SignalInputs, as_of: pd.Timestamp) -> tuple[SignalInputs, bool]:
    """Inputs as known at the close of ``as_of`` and whether the next session's date is known.

    With a next session in the calendar this is ``truncate_signal_inputs``. On the calendar's last day there is
    no next session; the same cut is made with the calendar ending at ``as_of``."""
    if inp.days.get_loc(as_of) + 1 < len(inp.days):
        return truncate_signal_inputs(inp, as_of), True
    days = inp.days[inp.days <= as_of]
    return replace(inp, raw=inp.raw[inp.raw.date <= as_of], actions=inp.actions[inp.actions.date <= as_of], days=days,
                   bench=inp.bench.reindex(days), membership=inp.membership[inp.membership.effective_date <= as_of]), False


def breadth_components(cl: pd.DataFrame, bench: pd.Series) -> dict[str, pd.DataFrame]:
    """The six binary breadth tests separately (date x symbol, 1.0 = pass), with the expressions and constants of
    ``breadth.breadth_tests``; their sum is checked against it in ``build_snapshot``."""
    rsi = cl.apply(breadth_mod.rsi_wilder)
    n = breadth_mod.RELATIVE_LOOKBACK
    comps = {COMPONENTS[0]: (cl / cl.shift(n)).gt(bench / bench.shift(n), axis=0).astype(float),
             COMPONENTS[1]: rsi.gt(50).astype(float)}
    for w, name in zip(breadth_mod.SMA_WINDOWS, COMPONENTS[2:]):
        comps[name] = cl.gt(cl.rolling(w, min_periods=w).mean()).astype(float)
    return comps


def _review_row(dt, members, momentum, alpha, tests, eligible, cl) -> dict:
    """One review on precomputed frames, assembled as ``select.build_signals`` does."""
    ok = [s for s in members if s in cl and eligible.loc[dt, s]]
    breadth = float(tests.loc[dt, ok].mean() / breadth_mod.N_TESTS) if ok else np.nan
    m = top_n(momentum.loc[dt], members)
    a = top_n(alpha.loc[dt], members)
    intersection = sorted(set(m.index) & set(a.index))
    held = intersection if breadth >= BREADTH_GATE else []
    return {"date": dt, "members": members, "eligible": ok, "breadth": breadth, "momentum": m, "alpha": a,
            "intersection": intersection, "target": held}


def known_review_dates(days_known: pd.DatetimeIndex) -> list[pd.Timestamp]:
    """Review dates (``schedule.review_dates``, from FIRST_REVIEW) that are certain on this calendar: each needs
    its next session in the calendar, or it could still be a mid-month day of an unfinished month."""
    last = days_known[-1]
    return [d for d in review_dates(days_known) if d >= FIRST_REVIEW and d < last]


def next_review_date(days: pd.DatetimeIndex, as_of: pd.Timestamp) -> pd.Timestamp | None:
    """First review date after ``as_of`` that the calendar file confirms (its next session is in the file)."""
    later = [d for d in known_review_dates(days) if d > as_of]
    return later[0] if later else None


def _ranked(s: pd.Series) -> list[dict]:
    return [{"rank": i + 1, "symbol": sym, "score": float(v)} for i, (sym, v) in enumerate(s.items())]


def build_snapshot(inputs: SignalInputs, as_of, data_version: str | None = None, git_commit: str | None = None) -> dict:
    """BAM state at the close of ``as_of`` (see module docstring). Raises ``SnapshotDateError`` if the date is not a
    session in the calendar, has no stock or NIFTY50 close, or has no membership snapshot."""
    as_of = pd.Timestamp(as_of)
    if as_of not in inputs.days:
        raise SnapshotDateError(f"{as_of.date()} is not a session in trading_days.txt")
    if not (inputs.raw.date == as_of).any():
        raise SnapshotDateError(f"no stock closes dated {as_of.date()} in the data; no carried-forward prices are used")
    if not np.isfinite(inputs.bench.get(as_of, np.nan)):
        raise SnapshotDateError(f"no NIFTY50 close on {as_of.date()}")
    known, next_known = _known_inputs(inputs, as_of)
    membership = Membership(known.membership)
    members = membership.members_on(as_of)
    if members is None:
        raise SnapshotDateError(f"no membership snapshot effective on or before {as_of.date()}")

    # Reviews known at the close of as_of; the last one, and the last one already executed by as_of.
    reviews = [d for d in known_review_dates(known.days) if d <= as_of]
    is_review = as_of in reviews if next_known else None
    last = reviews[-1] if reviews else None
    executed = [d for d in reviews if known.days[known.days.get_loc(d) + 1] <= as_of]
    last_executed = executed[-1] if executed else None

    # Frozen formulas on the members' columns only (each formula is per symbol; A10 tests this restriction).
    cols = set(members)
    for d in (last, last_executed):
        if d is not None:
            cols |= set(membership.members_on(d) or [])
    raw = known.raw[known.raw.symbol.isin(cols)]
    cl = corporate_actions.split_adjusted_closes(raw, known.actions[known.actions.symbol.isin(cols)], known.days)
    momentum = momentum_mod.momentum_score(cl)
    alpha = alpha_mod.rolling_alpha(cl, known.bench)
    tests, eligible = breadth_mod.breadth_tests(cl, known.bench)

    now = _review_row(as_of, members, momentum, alpha, tests, eligible, cl)
    comps = breadth_components(cl[now["eligible"]], known.bench)
    total = sum(c.loc[as_of] for c in comps.values()) if now["eligible"] else pd.Series(dtype=float)
    if not total.equals(tests.loc[as_of, now["eligible"]]):
        raise AssertionError("breadth components do not add up to breadth.breadth_tests; refusing")
    shares = {k: (float(c.loc[as_of].mean()) if now["eligible"] else None) for k, c in comps.items()}

    def review_summary(d):
        if d is None:
            return None
        r = now if d == as_of else _review_row(d, membership.members_on(d), momentum, alpha, tests, eligible, cl)
        k = known.days.get_loc(d)
        return {"signal_date": _d(d), "execution_date": _d(known.days[k + 1]),
                "decision": "equity" if r["target"] else "cash", "target": r["target"],
                "candidates": r["intersection"], "breadth": None if pd.isna(r["breadth"]) else r["breadth"]}

    last_review = review_summary(last)
    held = review_summary(last_executed)
    nxt = next_review_date(inputs.days, as_of)
    no_close = sorted(s for s in members if not (s in cl and np.isfinite(cl.at[as_of, s])))

    caveats = list(STANDING_CAVEATS)
    if data_version == "v2":
        caveats.append("Data version v2: legacy entitlements plus 21 reviewed A9c corrections.")
    if nxt is None:
        caveats.append("Next review date unknown: trading_days.txt is a historical file and ends on "
                       f"{_d(inputs.days[-1])}; holidays are never guessed.")
    if not next_known:
        caveats.append(f"{as_of.date()} is the last session in trading_days.txt, so whether it is itself a review "
                       "date (and its execution date) is unknown.")
    if is_review is False:
        caveats.append("Not a review date: gate_if_reviewed_today applies the frozen rule to this close for "
                       "information; BAM changes positions only after review dates.")
    if last is None:
        caveats.append(f"No review on or before {as_of.date()} (reviews start {FIRST_REVIEW.date()}).")
    if no_close:
        caveats.append(f"{len(no_close)} member(s) have no close on {as_of.date()} and are not breadth-eligible: "
                       + ", ".join(no_close) + ". No price is carried forward.")
    excluded = len(members) - len(now["eligible"]) - len(no_close)
    if excluded:
        caveats.append(f"{excluded} member(s) lack the 200-session history (or 55-session comparison) required for "
                       "breadth eligibility.")
    for name, s in (("momentum", now["momentum"]), ("alpha", now["alpha"])):
        if len(s) < 10:
            caveats.append(f"Only {len(s)} members have a {name} score on {as_of.date()}.")

    b = now["breadth"]
    return {
        "kind": "bam snapshot", "as_of": _d(as_of), "data_version": data_version, "git_commit": git_commit,
        "is_review_date": is_review,
        "universe": {"members": len(members), "breadth_eligible": len(now["eligible"]),
                     "members_without_close": no_close},
        "breadth": {"value": None if pd.isna(b) else b, "gate": BREADTH_GATE,
                    "distance_to_gate_pp": None if pd.isna(b) else (b - BREADTH_GATE) * 100,
                    "components": shares},
        "momentum_top10": _ranked(now["momentum"]),
        "alpha_top10": _ranked(now["alpha"]),
        "candidates": now["intersection"],
        "gate_if_reviewed_today": "equity" if now["target"] else "cash",
        "last_review": last_review,
        "bam_state": {"state": last_review["decision"] if last_review else None,
                      "target": last_review["target"] if last_review else [],
                      "from_review": last_review["signal_date"] if last_review else None,
                      "holdings_at_close": held["target"] if held else [],
                      "holdings_from_review": held["signal_date"] if held else None},
        "next_review_date": _d(nxt),
        "caveats": caveats,
        "agents": {},
        "disclaimer": DISCLAIMER,
    }
