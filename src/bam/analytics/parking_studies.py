"""Parking comparisons on the frozen BAM path (ports of legacy ``bam_parking_2022.py`` and
``parking_early_period.py``). Output frames and validation dicts are identical to the legacy files in
``tests/golden/bam_2022_2026_parking/`` and ``tests/golden/bam_2016_2020_parking/``.

The parking choice is fixed for each whole test (no hindsight rotation, hard rule 4). A choice whose
execution price is missing is reported as unavailable, not filled.
"""
from __future__ import annotations

import json
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

from bam.engine.costs import ETF_COST_PER_SIDE, ETF_COST_SENSITIVITIES
from bam.engine.parking import INITIAL_CAPITAL, ParkingInputs, prepare_prices, simulate

ASSETS_2022 = ["GOLDBEES", "SILVERBEES", "GILT5YBEES", "LTGILTBEES", "LIQUIDCASE"]
ASSETS_EARLY = ["GOLDBEES", "LTGILTBEES"]
EARLY_END = "2020-12-31"
LEGACY_EXCLUDED_YEAR = 2025  # legacy 'return_excluding_2025' diagnostic


def _costs(fill: str) -> list[float]:
    return ETF_COST_SENSITIVITIES if fill == "open" else [ETF_COST_PER_SIDE]


def _years(start: pd.Timestamp, end: pd.Timestamp) -> float:
    return (end - start).days / 365.25


def _check_cost_monotonic(m: pd.DataFrame, keys: list[str], checks: list, label) -> None:
    """Higher ETF costs must never improve wealth (open fill, where three cost levels are run)."""
    for key, grp in m[m["fill"].eq("open")].groupby(keys):
        if not (grp.sort_values("etf_cost_per_side").final_wealth.diff().dropna() <= 0.0001).all():
            raise AssertionError(f"higher cost improved wealth for {key}")
        checks.append(label(key))


def study_2022(base_open: pd.DataFrame, base_close: pd.DataFrame, etf: pd.DataFrame) -> tuple[dict, dict]:
    """BAM 2022-26 with each single ETF and each 50/50 pair, three cohorts, open/close fills, cost levels.

    ``base_open``/``base_close``: the 2022-start net ledgers indexed by date.
    Returns ({file name: frame}, validation dict) for the ``bam_2022_2026_parking`` folder.
    """
    price, first = prepare_prices(etf, ASSETS_2022, base_open.index, stale_flag=True)
    inp = ParkingInputs(base_open, base_close, price, first)
    choices = [()] + [(s,) for s in ASSETS_2022] + list(combinations(ASSETS_2022, 2))
    cohorts = {"2022_full_with_disclosed_fallback": base_open.index[0],
               "2022_common_metals_and_gilts": pd.Timestamp("2022-05-02"),
               "2024_all_assets_available": pd.Timestamp("2024-03-18")}
    metrics, navs, periods, tradeframes, fallbackframes, errors, checks = [], [], [], [], [], [], []
    for cohort, start in cohorts.items():
        for fill in ["open", "close"]:
            for cost in _costs(fill):
                for names in choices:
                    if cohort == "2022_common_metals_and_gilts" and "LIQUIDCASE" in names:
                        continue
                    choice = "+".join(names) if names else "CASH_0"
                    key = {"cohort": cohort, "fill": fill, "choice": choice, "etf_cost_per_side": cost}
                    try:
                        d, ints, t, f = simulate(inp, names, start, fill, cost)
                    except ValueError as e:
                        errors.append(dict(key, error=str(e)))
                        continue
                    years = _years(start, d.date.iloc[-1])
                    high = np.maximum.accumulate(np.r_[INITIAL_CAPITAL, d.nav])[1:]
                    rt = d.nav.pct_change(fill_method=None)
                    rt.iloc[0] = d.nav.iloc[0] / INITIAL_CAPITAL - 1
                    without = rt[d.date.dt.year.ne(LEGACY_EXCLUDED_YEAR)]
                    metrics.append(dict(
                        key, start=start, end=d.date.iloc[-1], final_wealth=d.nav.iloc[-1],
                        cagr=(d.nav.iloc[-1] / INITIAL_CAPITAL) ** (1 / years) - 1,
                        max_drawdown=float((d.nav / high - 1).min()),
                        worst_parking_interval=ints.net_parking_return.min(),
                        positive_closed_intervals=int((ints.net_parking_return.gt(0) & ~ints.open_interval).sum()),
                        closed_intervals=int((~ints.open_interval).sum()), fallback_legs=len(f),
                        max_trade_fraction_of_daily_volume=t.day_volume_fraction.max() if len(t) else 0.0,
                        trades_above_daily_volume=int(t.day_volume_fraction.gt(1).sum()) if len(t) else 0,
                        trades_above_10pct_daily_volume=int(t.day_volume_fraction.gt(0.1).sum()) if len(t) else 0,
                        return_excluding_2025=float((1 + without).prod() - 1)))
                    if not names:
                        base = inp.base(fill)
                        expected = base.loc[d.date, "nav"].to_numpy() * (
                            1 if start == base.index[0] else INITIAL_CAPITAL / base.loc[start, "nav"])
                        if not (np.allclose(d.nav, expected, rtol=1e-10, atol=0.0001) and d.parking_cost.eq(0).all()):
                            raise AssertionError(f"cash parking does not reproduce the ledger for {key}")
                        checks.append(dict(key, check="Cash reproduces baseline exactly"))
                    if cost == ETF_COST_PER_SIDE:
                        navs.append(d.assign(**key))
                        periods.append(ints.assign(**key))
                        if len(t):
                            tradeframes.append(t.assign(**key))
                        if len(f):
                            fallbackframes.append(f.assign(**key))
    m = pd.DataFrame(metrics)
    cash = m[m.choice.eq("CASH_0")][["cohort", "fill", "etf_cost_per_side", "cagr", "final_wealth"]].rename(
        columns={"cagr": "baseline_cagr", "final_wealth": "baseline_wealth"})
    m = m.merge(cash, on=["cohort", "fill", "etf_cost_per_side"])
    m["extra_rupees"] = m.final_wealth - m.baseline_wealth
    m["cagr_uplift"] = m.cagr - m.baseline_cagr
    _check_cost_monotonic(m, ["cohort", "choice"], checks,
                          lambda k: {"cohort": k[0], "choice": k[1], "check": "Higher costs do not improve wealth"})
    frames = {
        "comparison.csv": m,
        "daily_NAV.csv": pd.concat(navs, ignore_index=True),
        "cash_interval_returns.csv": pd.concat(periods, ignore_index=True),
        "parking_trades_and_liquidity.csv": pd.concat(tradeframes, ignore_index=True),
        "prelisting_cash_fallbacks.csv": pd.concat(fallbackframes, ignore_index=True),
    }
    return frames, {"passed_checks": len(checks), "errors": errors, "checks": checks}


def _raw_capacity(t: pd.DataFrame, raw: pd.DataFrame, fill: str) -> pd.DataFrame:
    """Re-express trade units and volume share on raw NSE prices (adjusted prices with raw volume
    overstated capacity 100x; docs/STRATEGY_RULES.md section 2)."""
    t["adjusted_units"] = t["units"]
    for idx, tr in t.iterrows():
        actual = raw.loc[(tr.asset, tr.date)]
        t.loc[idx, "raw_execution_price"] = actual[fill]
        t.loc[idx, "units"] = tr.notional / actual[fill]
        t.loc[idx, "daily_volume"] = actual.volume
        t.loc[idx, "day_volume_fraction"] = tr.notional / (actual[fill] * actual.volume)
    return t


def _gold_buy_and_hold(g: pd.DataFrame, period: str, label: str, cost: float = ETF_COST_PER_SIDE) -> dict:
    q = INITIAL_CAPITAL / (g.open.iloc[0] * (1 + cost))
    nav = q * g.close
    nav.iloc[-1] *= 1 - cost
    return {"period": period, "slice": label, "start": g.index[0], "end": g.index[-1],
            "cagr": (nav.iloc[-1] / INITIAL_CAPITAL) ** (365.25 / (g.index[-1] - g.index[0]).days) - 1,
            "total_return": nav.iloc[-1] / INITIAL_CAPITAL - 1}


def study_early(bases: dict, etf: pd.DataFrame, raw: pd.DataFrame) -> tuple[dict, dict]:
    """BAM 2016-2020 and 2017-2020 with cash, gold, long gilt and the 50/50 pair.

    ``bases``: {start year: (net open ledger, net close ledger)} indexed by date, e.g. {2016: ..., 2017: ...}.
    ``raw``: raw ETF observations indexed by (symbol, date).
    Returns ({file name: frame}, validation dict) for the ``bam_2016_2020_parking`` folder.
    """
    metrics, days, intervals, trades, errors, checks, standalone = [], [], [], [], [], [], []
    for year, (base_open, base_close) in bases.items():
        base_open, base_close = base_open.loc[:EARLY_END], base_close.loc[:EARLY_END]
        start, end = base_open.index[0], base_open.index[-1]
        years = _years(start, end)
        price, first = prepare_prices(etf, ASSETS_EARLY, base_open.index)
        inp = ParkingInputs(base_open, base_close, price, first)
        for fill in ["open", "close"]:
            for cost in _costs(fill):
                for names in [(), ("GOLDBEES",), ("LTGILTBEES",), ("GOLDBEES", "LTGILTBEES")]:
                    key = {"period": f"{year}-2020", "choice": "+".join(names) or "CASH_0", "fill": fill,
                           "etf_cost_per_side": cost}
                    try:
                        d, ints, t, f = simulate(inp, names, start, fill, cost)
                    except ValueError as e:
                        errors.append(dict(key, error=str(e)))
                        continue
                    if len(t):
                        t = _raw_capacity(t, raw, fill)
                    high = np.maximum.accumulate(np.r_[INITIAL_CAPITAL, d.nav])[1:]
                    metrics.append(dict(
                        key, start=start, end=end, cagr=(d.nav.iloc[-1] / INITIAL_CAPITAL) ** (1 / years) - 1,
                        max_drawdown=(d.nav / high - 1).min(), final_wealth=d.nav.iloc[-1], intervals=len(ints),
                        cash_sessions=d.bam_regime.eq("cash").sum(),
                        positive_closed_intervals=int((ints.net_parking_return.gt(0) & ~ints.open_interval).sum()),
                        closed_intervals=int((~ints.open_interval).sum()),
                        max_daily_volume_fraction=t.day_volume_fraction.max() if len(t) else 0))
                    if not names:
                        if not np.allclose(d.nav, inp.base(fill).nav):
                            raise AssertionError(f"cash parking does not reproduce the ledger for {key}")
                        checks.append("Cash matches " + str(key))
                    if cost == ETF_COST_PER_SIDE:
                        days.append(d.assign(**key))
                        intervals.append(ints.assign(**key))
                        if len(t):
                            trades.append(t.assign(**key))
        gold = price["GOLDBEES"]
        for label, a, b in [("whole_period", start, end), ("through_2018", start, pd.Timestamp("2018-12-31"))]:
            standalone.append(_gold_buy_and_hold(gold.loc[a:b], f"{year}-2020", label))
    m = pd.DataFrame(metrics)
    d = pd.concat(days)
    _check_cost_monotonic(m, ["period", "choice"], checks, lambda k: "Cost monotonic " + str(k))
    period_returns = []
    for key, g in d[d["fill"].eq("open")].groupby(["period", "choice"]):
        g = g.set_index("date").sort_index()
        for freq in ["M", "Q", "Y"]:
            v = g.nav.groupby(g.index.to_period(freq)).last()
            rt = v.pct_change()
            rt.iloc[0] = v.iloc[0] / INITIAL_CAPITAL - 1
            if not np.isclose((1 + rt).prod(), v.iloc[-1] / INITIAL_CAPITAL):
                raise AssertionError(f"period returns do not chain for {key} {freq}")
            period_returns.extend({"period": key[0], "choice": key[1], "frequency": freq, "date": str(dt),
                                   "return": r} for dt, r in rt.items())
    g = etf[(etf.symbol == "GOLDBEES") & (etf.date >= "2022-01-03") & (etf.date <= "2026-10-30")].sort_values("date")
    c = ETF_COST_PER_SIDE
    standalone.append({"period": "2022-2026", "slice": "whole_period", "start": g.date.iloc[0], "end": g.date.iloc[-1],
                       "cagr": ((g.close.iloc[-1] * (1 - c)) / (g.open.iloc[0] * (1 + c)))
                       ** (365.25 / (g.date.iloc[-1] - g.date.iloc[0]).days) - 1,
                       "total_return": (g.close.iloc[-1] * (1 - c)) / (g.open.iloc[0] * (1 + c)) - 1})
    frames = {
        "comparison.csv": m,
        "daily_NAV.csv": d,
        "cash_intervals.csv": pd.concat(intervals),
        "parking_trades.csv": pd.concat(trades),
        "gold_buy_and_hold.csv": pd.DataFrame(standalone),
        "period_returns.csv": pd.DataFrame(period_returns),
    }
    return frames, {"passed_checks": len(checks), "checks": checks, "unavailable_comparisons": errors}


def write_study(out: Path, frames: dict, validation: dict) -> None:
    """Write a study folder; refuses to overwrite an existing folder."""
    out.mkdir(parents=True, exist_ok=False)
    for name, frame in frames.items():
        frame.to_csv(out / name, index=False)
    (out / "validation.json").write_text(json.dumps(validation, indent=2, default=str))
