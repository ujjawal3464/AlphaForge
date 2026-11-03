"""A10 look-ahead checks: does any stage use information dated after what it is supposed to know?

Test helpers only. Nothing here changes a rule or feeds a result; the pipeline modules are called
unchanged (``bam.signals.select.build_signals``, ``bam.engine.ledger.run_ledger``,
``bam.engine.parking.simulate``).

Three kinds of check:

1. **Truncation.** Rebuild the review for signal date ``t`` from inputs cut at ``t``: prices, NIFTY50
   closes and entitlements dated on or before ``t``, membership snapshots effective on or before ``t``,
   and the trading calendar up to the next session (only its *date*, so the execution date exists).
   The row must equal the full run's row.
2. **Planted future.** Keep the full history but scramble everything after ``t``: random price and index
   multipliers, missing closes, a symbol that only exists in the future, bogus splits and dividends, and
   a different membership snapshot from the next session. The row for ``t`` must not change.
3. **Replay.** Ledger and parking trades are checked against that session's own prices, and ledger
   valuations are rebuilt from units times that day's close.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd

from bam.data import corporate_actions, store
from bam.engine.ledger import PriceTables
from bam.signals.select import SignalResult, build_signals
from bam.universe.membership import Membership

EXACT_FIELDS = ["execution_date", "members", "breadth_eligible", "momentum_top10", "alpha_top10", "intersection",
                "target"]
BREADTH_TOL = 1e-12
SCORE_RTOL = 1e-9   # momentum / alpha values: a dropped future split rescales history, so last-bit noise only
SCORE_ATOL = 1e-15
FUTURE_SYMBOL = "ZZFUTUREONLY"


# --- signals -------------------------------------------------------------------------------------------

@dataclass
class SignalInputs:
    """Everything ``build_signals`` sees, before split adjustment."""
    raw: pd.DataFrame          # unadjusted bars: date, symbol, close, ...
    actions: pd.DataFrame      # entitlements: date (ex-date), symbol, share_multiplier, cash_per_share, review
    days: pd.DatetimeIndex     # trading calendar
    bench: pd.Series           # NIFTY50 close on ``days`` (NaN allowed after a truncation point)
    membership: pd.DataFrame   # (effective_date, symbol)


def load_signal_inputs(raw_dir: Path = store.LEGACY_RAW, data_version: str = store.DATA_VERSION) -> SignalInputs:
    days = store.load_trading_days(raw_dir)
    return SignalInputs(store.load_raw_prices(raw_dir), store.load_entitlements(raw_dir, data_version), days,
                        store.load_index_close(days, "NIFTY50", raw_dir), store.load_membership(raw_dir))


def build_from_inputs(inp: SignalInputs, first_review: pd.Timestamp, columns: list[str] | None = None) -> SignalResult:
    """``build_signals`` on these inputs, from ``first_review`` on. ``columns`` optionally restricts the
    adjusted close table to those symbols (each signal formula is per symbol, and breadth averages over
    members only, so restricting to the members of the review date cannot change that review)."""
    cl = corporate_actions.split_adjusted_closes(inp.raw, inp.actions, inp.days)
    if columns is not None:
        cl = cl[[c for c in cl.columns if c in set(columns)]]
    return build_signals(cl, inp.bench, inp.days, Membership(inp.membership), first_review)


def next_session(days: pd.DatetimeIndex, t) -> pd.Timestamp:
    k = days.get_loc(pd.Timestamp(t))
    if k + 1 >= len(days):
        raise ValueError(f"{t} has no next session")
    return days[k + 1]


def truncate_signal_inputs(inp: SignalInputs, t) -> SignalInputs:
    """Inputs as known at the close of ``t``. The calendar keeps the next session's date (the execution
    date), but no price, index close, entitlement or membership change dated after ``t``."""
    t = pd.Timestamp(t)
    days = inp.days[inp.days <= next_session(inp.days, t)]
    return SignalInputs(raw=inp.raw[inp.raw.date <= t], actions=inp.actions[inp.actions.date <= t], days=days,
                        bench=inp.bench.reindex(days).where(days <= t),
                        membership=inp.membership[inp.membership.effective_date <= t])


def plant_future_signal_inputs(inp: SignalInputs, t, seed: int = 0) -> SignalInputs:
    """Full history with everything after ``t`` scrambled (see module docstring)."""
    t = pd.Timestamp(t)
    rng = np.random.default_rng(seed)
    nxt = next_session(inp.days, t)
    future_days = inp.days[inp.days > t]

    raw = inp.raw.copy()
    fut = raw.date > t
    price_cols = [c for c in ("open", "high", "low", "close", "prev_close", "last") if c in raw]
    factor = np.exp(rng.uniform(np.log(0.01), np.log(100), fut.sum()))
    for c in price_cols:
        raw[c] = raw[c].astype(float)
        raw.loc[fut, c] = raw.loc[fut, c].to_numpy() * factor
    raw.loc[fut & (rng.random(len(raw)) < 0.05), "close"] = np.nan
    members_t = sorted(Membership(inp.membership).members_on(t) or [])
    new = pd.DataFrame({"date": future_days, "symbol": FUTURE_SYMBOL})
    for c in price_cols:
        new[c] = rng.uniform(1, 1000, len(new))
    for c in raw.columns.difference(new.columns):
        new[c] = raw[c].iloc[0] if c in ("series",) else (1e6 if c == "volume" else np.nan)
    raw = pd.concat([raw, new[raw.columns]], ignore_index=True)

    bench = inp.bench.copy()
    bench[bench.index > t] *= np.exp(rng.uniform(np.log(0.2), np.log(5), (bench.index > t).sum()))

    n_fut = max(len(future_days), 1)
    split_syms = members_t + [FUTURE_SYMBOL]
    planted = pd.DataFrame({
        "date": future_days[rng.integers(0, n_fut, len(split_syms))] if len(future_days) else nxt,
        "symbol": split_syms,
        "share_multiplier": rng.choice([0.1, 0.5, 2.0, 3.0, 10.0], len(split_syms)),
        "cash_per_share": 5.0, "review": "",
    })
    for c in inp.actions.columns.difference(planted.columns):
        planted[c] = np.nan
    actions = pd.concat([inp.actions, planted[inp.actions.columns]], ignore_index=True)

    everyone = sorted(set(inp.membership.symbol))
    keep = [s for s in members_t if rng.random() < 0.5]
    outsiders = [s for s in everyone if s not in set(members_t)]
    future_members = keep + list(rng.choice(outsiders, max(0, min(len(outsiders), 200 - len(keep))), replace=False)) + [FUTURE_SYMBOL]
    membership = pd.concat([inp.membership, pd.DataFrame({"effective_date": nxt, "symbol": future_members})],
                           ignore_index=True)
    return SignalInputs(raw, actions, inp.days, bench, membership)


def drop_future_actions(inp: SignalInputs, t) -> SignalInputs:
    """Full history, but no entitlement with an ex-date after ``t`` (isolates the corporate-action check)."""
    return replace(inp, actions=inp.actions[inp.actions.date <= pd.Timestamp(t)])


def signal_at(inp: SignalInputs, t, restrict_to_members: bool = True) -> tuple[pd.Series, pd.DataFrame]:
    """(review row, rankings rows) for signal date ``t``, built only from ``t`` onwards."""
    t = pd.Timestamp(t)
    cols = None
    if restrict_to_members:
        cols = Membership(inp.membership[inp.membership.effective_date <= t]).members_on(t) or []
    res = build_from_inputs(inp, t, cols)
    rows = res.signals[res.signals.signal_date.eq(t)]
    if len(rows) != 1:
        raise ValueError(f"no review row for {t.date()}")
    return rows.iloc[0], res.rankings[res.rankings.date.eq(t)].reset_index(drop=True)


def compare_signal_rows(full_row: pd.Series, other_row: pd.Series, full_rank: pd.DataFrame | None = None,
                        other_rank: pd.DataFrame | None = None) -> list[str]:
    """Differences between two builds of the same review; empty list means identical."""
    diffs = []
    for f in EXACT_FIELDS:
        a, b = full_row[f], other_row[f]
        if not (a == b or (pd.isna(a) and pd.isna(b))):
            diffs.append(f"{f}: {a!r} vs {b!r}")
    a, b = full_row["breadth"], other_row["breadth"]
    if not ((pd.isna(a) and pd.isna(b)) or abs(a - b) <= BREADTH_TOL):
        diffs.append(f"breadth: {a!r} vs {b!r}")
    if full_rank is not None and other_rank is not None:
        x = full_rank.set_index("symbol").sort_index()
        y = other_rank.set_index("symbol").sort_index()
        if list(x.index) != list(y.index):
            diffs.append("rankings: member lists differ")
            return diffs
        if not x.breadth_eligible.equals(y.breadth_eligible):
            diffs.append("rankings: breadth_eligible differs")
        for c in ("momentum", "alpha_daily"):
            xv, yv = x[c].to_numpy(float), y[c].to_numpy(float)
            if not np.array_equal(np.isnan(xv), np.isnan(yv)):
                diffs.append(f"rankings: {c} missing pattern differs")
            elif not np.allclose(xv, yv, rtol=SCORE_RTOL, atol=SCORE_ATOL, equal_nan=True):
                i = int(np.nanargmax(np.abs(xv - yv)))
                diffs.append(f"rankings: {c} {x.index[i]} {xv[i]!r} vs {yv[i]!r}")
    return diffs


def pick_review_dates(signals: pd.DataFrame, switch_years=range(2016, 2022),
                      known_switch_executions=("2022-02-01", "2022-04-01", "2024-10-16", "2026-09-16")) -> list:
    """About 12 review dates across 2016-2026: the first and last reviews, the first cash/equity switch
    of each year in ``switch_years``, and the reviews executed on the given 2022-26 interval boundaries
    (docs/STRATEGY_RULES.md section 3). Deterministic for a given review log."""
    s = signals.sort_values("signal_date").reset_index(drop=True)
    state = s.target.fillna("").ne("")
    switch = state.ne(state.shift())
    switch.iloc[0] = False
    picks = [s.signal_date.iloc[0], s.signal_date.iloc[-1]]
    for y in switch_years:
        hit = s[switch & s.signal_date.dt.year.eq(y)]
        if len(hit):
            picks.append(hit.signal_date.iloc[0])
    for e in known_switch_executions:
        hit = s[s.execution_date.eq(pd.Timestamp(e))]
        if len(hit):
            picks.append(hit.signal_date.iloc[0])
    return sorted(set(picks))


def membership_timing(membership: pd.DataFrame, signals: pd.DataFrame) -> pd.DataFrame:
    """For each membership snapshot: its effective date and the first review that uses it. A review on
    the effective date itself uses the new list (the change is effective from that session)."""
    rows = []
    sig = signals.sort_values("signal_date")
    for eff in sorted(membership.effective_date.unique()):
        eff = pd.Timestamp(eff)
        later = sig[sig.signal_date >= eff]
        rows.append({"effective_date": eff, "first_review_using_it": later.signal_date.iloc[0] if len(later) else pd.NaT,
                     "review_on_effective_date": bool(len(later)) and later.signal_date.iloc[0] == eff})
    return pd.DataFrame(rows)


# --- ledger --------------------------------------------------------------------------------------------

def scramble_prices_after(prices: PriceTables, d, seed: int = 0) -> PriceTables:
    """Copy of the price tables with every open/close after ``d`` multiplied by a random factor and some
    volumes zeroed."""
    rng = np.random.default_rng(seed)
    d = pd.Timestamp(d)
    fut = prices.close.index > d
    shape = (fut.sum(), prices.close.shape[1])
    o, c, v = prices.open.copy(), prices.close.copy(), prices.volume.copy()
    o.loc[fut] = o.loc[fut].to_numpy() * np.exp(rng.uniform(-2, 2, shape))
    c.loc[fut] = c.loc[fut].to_numpy() * np.exp(rng.uniform(-2, 2, shape))
    v.loc[fut] = v.loc[fut].to_numpy() * (rng.random(shape) > 0.1)
    return PriceTables(o, c, v)


def scramble_signals_after(signals: pd.DataFrame, d, symbols: list[str], seed: int = 0) -> pd.DataFrame:
    """Reviews executed after ``d`` get random targets (including cash); earlier rows unchanged."""
    rng = np.random.default_rng(seed)
    s = signals.copy()
    fut = s.execution_date > pd.Timestamp(d)
    s.loc[fut, "target"] = ["|".join(sorted(rng.choice(symbols, rng.integers(0, min(4, len(symbols)) + 1),
                                                      replace=False))) for _ in range(fut.sum())]
    return s


def plant_future_actions(actions: pd.DataFrame, d, symbols: list[str], days: pd.DatetimeIndex, seed: int = 0):
    rng = np.random.default_rng(seed)
    fut = days[days > pd.Timestamp(d)]
    if not len(fut):
        return actions
    rows = pd.DataFrame({"symbol": symbols, "date": fut[rng.integers(0, len(fut), len(symbols))],
                         "share_multiplier": rng.choice([0.5, 2.0, 5.0], len(symbols)), "cash_per_share": 3.0,
                         "review": ""})
    for c in actions.columns.difference(rows.columns):
        rows[c] = np.nan
    return pd.concat([actions, rows[actions.columns]], ignore_index=True)


def prefix_differences(full: pd.DataFrame, other: pd.DataFrame, d, date_col: str = "date") -> list[str]:
    """Rows dated on or before ``d`` must be identical (values and order)."""
    d = pd.Timestamp(d)
    a = full[pd.to_datetime(full[date_col]) <= d].reset_index(drop=True) if len(full) else full
    b = other[pd.to_datetime(other[date_col]) <= d].reset_index(drop=True) if len(other) else other
    if len(a) == 0 and len(b) == 0:
        return []
    if a.shape != b.shape or list(a.columns) != list(b.columns):
        return [f"shape {a.shape} vs {b.shape}"]
    if a.equals(b):
        return []
    bad = (a != b) & ~(a.isna() & b.isna())
    i, j = np.argwhere(bad.to_numpy())[0]
    return [f"row {i} {a.columns[j]}: {a.iat[i, j]!r} vs {b.iat[i, j]!r}"]


def signal_dates_by_execution(signals: pd.DataFrame) -> dict[pd.Timestamp, pd.Timestamp]:
    return {pd.Timestamp(e): pd.Timestamp(s) for e, s in zip(signals.execution_date, signals.signal_date)}


def ledger_trade_problems(trades: pd.DataFrame, signals: pd.DataFrame, prices: PriceTables, fill: str) -> list[str]:
    """Each trade: on the execution date of a review whose signal date is strictly earlier, at that
    session's own open (or close for the close-fill sensitivity), with positive volume that day."""
    exec_px = prices.open if fill == "open" else prices.close
    by_exec = signal_dates_by_execution(signals)
    out = []
    for r in trades.itertuples():
        dt = pd.Timestamp(r.date)
        if dt not in by_exec:
            out.append(f"{dt.date()} {r.symbol}: not an execution date")
        elif not by_exec[dt] < dt:
            out.append(f"{dt.date()} {r.symbol}: signal date {by_exec[dt].date()} is not before the trade")
        px = exec_px.at[dt, r.symbol]
        if not (np.isfinite(px) and r.price == px):
            out.append(f"{dt.date()} {r.symbol}: price {r.price!r} is not that session's {fill} {px!r}")
        if not prices.volume.at[dt, r.symbol] > 0:
            out.append(f"{dt.date()} {r.symbol}: no volume on the fill day")
    return out


def ledger_valuation_problems(daily: pd.DataFrame, trades: pd.DataFrame, actions: pd.DataFrame,
                              prices: PriceTables, rtol: float = 1e-9) -> list[str]:
    """Rebuild units from trades and split multipliers (applied at the ex-date, before trading, as the
    ledger does) and check each day's equity value equals units x *that day's* raw close."""
    acts = actions[actions.share_multiplier.ne(1)]
    acts_by_date = {d: g for d, g in acts.groupby("date")}
    trades_by_date = {d: g for d, g in trades.groupby("date")} if len(trades) else {}
    units: dict[str, float] = {}
    out = []
    for r in daily.itertuples():
        dt = pd.Timestamp(r.date)
        if dt in acts_by_date:
            for a in acts_by_date[dt].itertuples():
                if units.get(a.symbol, 0.0):
                    units[a.symbol] *= a.share_multiplier
        if dt in trades_by_date:
            for t in trades_by_date[dt].itertuples():
                units[t.symbol] = units.get(t.symbol, 0.0) + t.quantity_change
        held = set(r.holdings.split("|")) if isinstance(r.holdings, str) and r.holdings else set()
        units = {s: q for s, q in units.items() if s in held or abs(q) > 1e-6}
        if set(units) != held:
            out.append(f"{dt.date()}: rebuilt holdings {sorted(units)} vs ledger {sorted(held)}")
            break
        closes = prices.close.loc[dt].reindex(sorted(held))
        if not np.isfinite(closes.to_numpy(float)).all():
            out.append(f"{dt.date()}: a held stock has no close that day")
            continue
        value = float(sum(units[s] * closes[s] for s in held))
        if not np.isclose(value, r.equity_value, rtol=rtol, atol=1e-6):
            out.append(f"{dt.date()}: equity value {r.equity_value!r} vs units x close {value!r}")
    return out


# --- parking -------------------------------------------------------------------------------------------

def parking_trade_problems(trades: pd.DataFrame, base: pd.DataFrame, etf: pd.DataFrame, signals: pd.DataFrame,
                           fill: str, start=None) -> list[str]:
    """Each parking trade: a buy on the first cash session of an interval (or the cohort start), a sell on
    the first equity session after it; that session is the execution date of a review whose signal date
    is strictly earlier; the price is that session's own (not carried-forward) ``fill`` price with volume.

    ``base``: the BAM ledger daily frame indexed by date (``regime``). ``etf``: raw ETF bars
    (symbol, date, open, close, volume) as passed to ``prepare_prices``.
    """
    bars = etf.set_index(["symbol", "date"]).sort_index()
    regime = base.regime
    prev = regime.shift()
    by_exec = signal_dates_by_execution(signals)
    start = None if start is None else pd.Timestamp(start)
    out = []
    for r in trades.itertuples():
        dt = pd.Timestamp(r.date)
        if r.side == "buy":
            ok = regime.get(dt) == "cash" and (prev.get(dt) != "cash" or dt == start)
        else:
            ok = regime.get(dt) == "equity" and prev.get(dt) == "cash"
        if not ok:
            out.append(f"{dt.date()} {r.asset} {r.side}: not a regime switch session")
        if dt not in by_exec or not by_exec[dt] < dt:
            out.append(f"{dt.date()} {r.asset} {r.side}: not the execution date of an earlier review")
        if (r.asset, dt) not in bars.index:
            out.append(f"{dt.date()} {r.asset} {r.side}: no bar that day (carried-forward fill)")
            continue
        bar = bars.loc[(r.asset, dt)]
        px = bar[fill]
        if not (np.isfinite(px) and r.price == px):
            out.append(f"{dt.date()} {r.asset} {r.side}: price {r.price!r} is not that session's {fill} {px!r}")
        if not bar.volume > 0:
            out.append(f"{dt.date()} {r.asset} {r.side}: no volume on the fill day")
    return out


def scramble_etf_after(etf: pd.DataFrame, d, seed: int = 0) -> pd.DataFrame:
    """ETF bars after ``d`` multiplied by random factors and a few closes missing (volumes are kept, so
    later fills stay possible and the run reaches its end)."""
    rng = np.random.default_rng(seed)
    e = etf.copy()
    fut = (e.date > pd.Timestamp(d)).to_numpy()
    n = int(fut.sum())
    for c in ("open", "close"):
        e.loc[fut, c] = e.loc[fut, c].to_numpy() * np.exp(rng.uniform(-1.5, 1.5, n))
    e.loc[fut & (rng.random(len(e)) < 0.02), "close"] = np.nan
    return e


def scramble_base_after(base: pd.DataFrame, d, seed: int = 0, tradable: pd.Index | None = None) -> pd.DataFrame:
    """BAM ledger path (indexed by date) with NAV moves and regimes after ``d`` randomised.

    ``tradable``: if given, the regime may only switch on these dates (sessions where every parking asset
    has a bar with volume), so the scrambled run reaches its end instead of stopping at an unavailable fill.
    """
    rng = np.random.default_rng(seed)
    b = base.copy()
    fut = b.index > pd.Timestamp(d)
    n = int(fut.sum())
    if n:
        anchor = b.nav[~fut].iloc[-1]
        b.loc[fut, "nav"] = anchor * np.cumprod(np.exp(rng.normal(0, 0.03, n)))
        regime = b.regime.to_numpy().copy()
        wanted = rng.choice(["cash", "equity"], n)
        ok = np.ones(len(b), bool) if tradable is None else b.index.isin(tradable)
        for i, j in enumerate(np.flatnonzero(fut)):
            regime[j] = wanted[i] if ok[j] else regime[j - 1]
        b["regime"] = regime
    return b


def parking_stale_marks(daily: pd.DataFrame, trades: pd.DataFrame, etf: pd.DataFrame) -> pd.DataFrame:
    """Sessions on which a held parking asset had no close of its own, so its mark was a close carried
    forward (up to 5 sessions, engine.parking.MARK_FFILL_LIMIT). Past data, not look-ahead; reported."""
    closes = etf.pivot(index="date", columns="symbol", values="close")
    rows = []
    buys = trades[trades.side.eq("buy")].sort_values("date")
    sells = trades[trades.side.eq("sell")].sort_values("date")
    dates = pd.to_datetime(daily.date)
    for b in buys.itertuples():
        later = sells[(sells.asset == b.asset) & (pd.to_datetime(sells.date) > pd.Timestamp(b.date))]
        end = pd.Timestamp(later.date.iloc[0]) if len(later) else dates.iloc[-1] + pd.Timedelta(days=1)
        held = dates[(dates >= pd.Timestamp(b.date)) & (dates < end)]
        c = closes[b.asset].reindex(held) if b.asset in closes else pd.Series(np.nan, index=held)
        rows += [{"date": d, "asset": b.asset} for d in c[c.isna()].index]
    return pd.DataFrame(rows, columns=["date", "asset"])
