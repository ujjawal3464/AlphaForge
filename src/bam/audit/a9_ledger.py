"""A9c: audit costs, cash dividends, split/bonus handling and symbol identity, on real data.

Independent checks (no engine code reused for the expected values):

1. Entitlements: re-parse every subject in ``relevant_corporate_actions.csv`` with a separate parser and compare
   with ``parsed_entitlements.csv`` (rows missing, multiplier or cash amount different).
2. Multipliers vs the market: on each split/bonus ex-date the raw overnight gap (previous close / ex-date open)
   should be close to the multiplier; large raw gaps with no entitlement row are listed.
3. Ledgers (all 12): cost = |notional| x rate per trade; daily cost and turnover; cash continuity
   (cash = previous cash + dividends - notional - cost); units rebuilt from trades and multipliers; equity value =
   units x raw close; dividend receipts = units held x cash per share on every held ex-date; full investment and
   equal weight after each equity rebalance.
4. Identity aliases: at each switch of NSE symbol inside one research symbol, sessions are consecutive, the ISIN
   is unchanged (or the change is explained) and the price is continuous.
5. Effect estimate: rebuild signals and ledgers with the corrected entitlements, in memory, and compare with the
   baseline. Nothing in data/raw or the baseline is changed (hard rules 3, 4 and 10).

Usage:  .venv/Scripts/python src/bam/audit/a9_ledger.py [--run-id NAME] [--skip-effect]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd

from bam import legacy_repro as lr
from bam.analytics import metrics
from bam.data import corporate_actions, store
from bam.engine.costs import STOCK_COST_PER_SIDE
from bam.engine.ledger import PriceTables, ledger_suffix, run_gross_and_net
from bam.signals.select import build_signals
from bam.universe.membership import Membership

LEDGER_CONFIGS = [(None, "open"), (None, "close"), ("2017-01-01", "open"), ("2017-01-01", "close"),
                  ("2022-01-01", "open"), ("2022-01-01", "close")]
GAP_TOLERANCE = np.log(1.15)  # overnight gap within 15% of the multiplier counts as consistent
UNEXPLAINED_GAP = np.log(1.35)  # raw overnight moves beyond 35% must have an entitlement row

# --- 1. independent subject parser --------------------------------------------------------------------------
AMOUNT = r"(?:rs|re|inr)?\.?\s*-?\s*(\d+(?:\.\d+)?)"
DIV_WORD = re.compile(r"(?i)\b(?:div\w*|ividend|divided|dividned)\b")
DIV_AMOUNT = re.compile(r"(?i)(?:div\w*|ividend|divided|dividned)\s*(?:-|:|/)?\s*(?:of\s+)?" + AMOUNT)
SPLIT = re.compile(r"(?i)(?:split|splt|sub-?division).*?(?:from|frm)\s*(?:rs|re)\.?\s*(\d+(?:\.\d+)?)"
                   r".*?to\s*(?:rs|re)\.?\s*(\d+(?:\.\d+)?)")
# Bonus debentures and preference shares (incl. NCRPS) are not equity shares: no share multiplier.
BONUS = re.compile(r"(?i)bonus(?!\s*(?:debenture|preference|pref|ncrps))\D{0,15}?(\d+)\s*:\s*(\d+)")
DEMERGER = re.compile(r"(?i)demerger")


def parse_subject(subject: str) -> tuple[float, float]:
    """(share multiplier, cash per share) read from an NSE corporate-action subject."""
    s = re.sub(r"(\d)\.\.(\d)", r"\1.\2", str(subject))  # "Rs 62..50" is Rs 62.50
    mult = 1.0
    for a, b in SPLIT.findall(s):
        mult *= float(a) / float(b)
    for a, b in BONUS.findall(s):
        mult *= (float(a) + float(b)) / float(b)
    cash = sum(float(x) for x in DIV_AMOUNT.findall(s)) if DIV_WORD.search(s) else 0.0
    return mult, cash


def entitlement_check(raw_dir: Path) -> tuple[dict, pd.DataFrame]:
    rel = pd.read_csv(raw_dir / "relevant_corporate_actions.csv", parse_dates=["date"])
    ent = store.load_entitlements(raw_dir, "v1")  # the audit examines the legacy file
    rel[["mult", "cash"]] = [parse_subject(s) for s in rel.subject]
    key = ["symbol", "date", "subject"]
    m = rel.merge(ent.drop_duplicates(key), on=key, how="left", indicator=True)
    relevant = m[(m.mult != 1) | (m.cash > 0)]
    missing = relevant[relevant._merge == "left_only"]
    both = relevant[relevant._merge == "both"]
    mult_diff = both[~np.isclose(both.mult, both.share_multiplier, rtol=1e-6)]
    cash_diff = both[~np.isclose(both.cash, both.cash_per_share, rtol=1e-6, atol=1e-9)]
    cols = ["symbol", "date", "subject"]
    out = {
        "relevant_rows": len(rel), "entitlement_rows": len(ent),
        "missing_from_entitlements": missing[cols + ["category", "mult", "cash"]],
        "multiplier_differs": mult_diff[cols + ["mult", "share_multiplier"]],
        "cash_differs": cash_diff[cols + ["cash", "cash_per_share"]],
    }
    # Corrected copy (in memory only): add the missing rows; take the re-parsed cash where the file has none.
    fix = cash_diff[cash_diff.cash_per_share.eq(0)]
    out["cash_corrected"] = fix[cols + ["cash"]]
    patched = ent.copy()
    for r in fix.itertuples():
        hit = patched.symbol.eq(r.symbol) & patched.date.eq(r.date) & patched.subject.eq(r.subject)
        patched.loc[hit, "cash_per_share"] = r.cash
        patched.loc[hit & patched.review.str.startswith("unparsed dividend"), "review"] = ""
    added = missing.assign(share_multiplier=missing.mult, cash_per_share=missing.cash, review="")[ent.columns]
    corrected = pd.concat([patched, added], ignore_index=True).sort_values("date", kind="stable")
    # Actions the ledger would have missed: new rows, plus the cash it did not credit on patched rows.
    out["_missed"] = pd.concat([added, fix.assign(share_multiplier=1.0, cash_per_share=fix.cash)[ent.columns]],
                               ignore_index=True)
    return out, corrected.reset_index(drop=True)


# --- 2. multipliers vs the market ---------------------------------------------------------------------------
def market_check(raw: pd.DataFrame, ent: pd.DataFrame) -> dict:
    r = raw.sort_values(["symbol", "date"])[["symbol", "date", "open", "close"]].copy()
    r["gap"] = r.groupby("symbol").close.shift() / r.open
    mult = ent[ent.share_multiplier.ne(1)].groupby(["symbol", "date"]).share_multiplier.prod().rename("mult")
    m = mult.reset_index().merge(r, on=["symbol", "date"], how="left")
    m["log_dev"] = np.log(m.gap / m.mult)
    keyed = set(zip(ent.symbol, ent.date))
    big = r[np.log(r.gap).abs() > UNEXPLAINED_GAP]
    big = big[[(s, d) not in keyed for s, d in zip(big.symbol, big.date)]]
    return {"split_bonus_dates": len(m), "no_price_on_ex_date": m[m.gap.isna()][["symbol", "date"]],
            "median_abs_log_dev": float(m.log_dev.abs().median()),
            "inconsistent": m[m.log_dev.abs() > GAP_TOLERANCE][["symbol", "date", "mult", "gap"]],
            "unexplained_raw_gaps": big[["symbol", "date", "gap"]]}


# --- 3. ledger arithmetic -----------------------------------------------------------------------------------
def ledger_check(res, rate: float, prices: PriceTables, ent: pd.DataFrame, extra: pd.DataFrame) -> dict:
    """Recompute cash, units, valuations and dividends from the ledger's own trades, independently.

    ``extra`` holds corporate actions missing from the entitlements: any that hits a held position is listed.
    """
    d = res.daily.set_index("date")
    t = res.trades
    dv = res.dividends
    tol = 1e-6
    prob = []
    if len(t):
        bad = t[~np.isclose(t.cost, t.notional.abs() * rate, rtol=1e-12, atol=1e-9)]
        prob += [f"cost != |notional| x rate on {len(bad)} trades"] if len(bad) else []
        g = t.groupby("date")
        dc = g.cost.sum().reindex(d.index, fill_value=0)
        to = g.notional.apply(lambda x: x.abs().sum()).reindex(d.index, fill_value=0)
        if not np.allclose(dc, d.cost, atol=tol):
            prob.append("daily cost != sum of trade costs")
        if not np.allclose(to, d.turnover, atol=tol):
            prob.append("daily turnover != sum of |notional|")
        flows = (g.notional.sum() + g.cost.sum()).reindex(d.index, fill_value=0)
    else:
        flows = pd.Series(0.0, d.index)
    divs = dv.groupby("date").amount.sum().reindex(d.index, fill_value=0) if len(dv) else pd.Series(0.0, d.index)
    cash_prev = d.cash.shift().fillna(lr_capital(d, flows, divs))
    cash_err = (cash_prev + divs - flows - d.cash).abs().max()
    if cash_err > 1e-4:
        prob.append(f"cash continuity error up to {cash_err:.6f}")

    mult = ent[ent.share_multiplier.ne(1)].groupby(["date", "symbol"]).share_multiplier.prod()
    cps = ent[ent.cash_per_share.gt(0)].groupby(["date", "symbol"]).cash_per_share.sum()
    trades_by = {k: g for k, g in t.groupby("date")} if len(t) else {}
    divs_by = dv.set_index(["date", "symbol"]).amount if len(dv) else pd.Series(dtype=float)
    extra_by = {k: g for k, g in extra.groupby("date")}
    units: dict[str, float] = {}
    val_err = div_err = 0.0
    div_checked = 0
    hits, invest = [], []
    for dt in d.index:
        for s in list(units):
            if (dt, s) in cps.index:
                want = units[s] * cps[(dt, s)]
                got = divs_by.get((dt, s), 0.0)
                div_err = max(div_err, abs(want - got))
                div_checked += 1
            if (dt, s) in mult.index:
                units[s] *= mult[(dt, s)]
        for a in extra_by.get(dt, pd.DataFrame()).itertuples():
            if units.get(a.symbol, 0) > 0:
                hits.append({"date": dt, "symbol": a.symbol, "subject": a.subject, "units": units[a.symbol],
                             "missed_cash": units[a.symbol] * a.cash_per_share,
                             "missed_multiplier": a.share_multiplier})
        if dt in trades_by:
            for r in trades_by[dt].itertuples():
                units[r.symbol] = units.get(r.symbol, 0.0) + r.quantity_change
            units = {s: q for s, q in units.items() if abs(q) > 1e-12}
            if units:
                px = trades_by[dt].set_index("symbol").price
                held = {s: q * px[s] for s, q in units.items() if s in px.index}
                if len(held) == len(units):
                    v = np.array(list(held.values()))
                    invest.append({"date": dt, "cash_after": d.cash[dt],
                                   "weight_spread": float(v.max() / v.min() - 1)})
        ev = sum(q * prices.close.at[dt, s] for s, q in units.items())
        val_err = max(val_err, abs(ev - d.equity_value[dt]) / max(1.0, d.nav[dt]))
    if val_err > 1e-9:
        prob.append(f"equity value != rebuilt units x close (rel {val_err:.2e})")
    if div_err > 1e-6:
        prob.append(f"dividend receipt != units x cash per share (up to {div_err:.6f})")
    if len(dv) != div_checked:
        prob.append(f"{len(dv)} dividend rows but {div_checked} held ex-dates with cash")
    if abs(d.nav - d.cash - d.equity_value).max() > 1e-6:
        prob.append("nav != cash + equity value")
    inv = pd.DataFrame(invest)
    return {"sessions": len(d), "trades": len(t), "dividend_rows": len(dv), "dividends_checked": div_checked,
            "dividend_total": float(dv.amount.sum()) if len(dv) else 0.0, "cost_total": float(d.cost.sum()),
            "max_cash_after_equity_rebalance": float(inv.cash_after.abs().max()) if len(inv) else 0.0,
            "max_weight_spread_after_rebalance": float(inv.weight_spread.max()) if len(inv) else 0.0,
            "problems": prob, "missing_actions_on_held_positions": hits}


def lr_capital(d: pd.DataFrame, flows: pd.Series, divs: pd.Series) -> float:
    """Starting capital implied by the first row (cash before the first day's flows)."""
    return float(d.cash.iloc[0] + flows.iloc[0] - divs.iloc[0])


def parking_cost_check(base_open: pd.DataFrame, base_close: pd.DataFrame, etf: pd.DataFrame) -> dict:
    """ETF fees in the 2022-26 study: fee = notional x rate on every trade, at every cost level; each buy leg
    plus its fee uses exactly its equal share of the parked capital; cash parking pays nothing."""
    from itertools import combinations

    from bam.analytics.parking_studies import ASSETS_2022
    from bam.engine.costs import ETF_COST_SENSITIVITIES
    from bam.engine.parking import ParkingInputs, prepare_prices, simulate
    price, first = prepare_prices(etf, ASSETS_2022, base_open.index, stale_flag=True)
    inp = ParkingInputs(base_open, base_close, price, first)
    choices = [(s,) for s in ASSETS_2022] + list(combinations(ASSETS_2022, 2))
    runs, trades, worst_fee, worst_leg = 0, 0, 0.0, 0.0
    for fill in ("open", "close"):
        for rate in ETF_COST_SENSITIVITIES:
            for names in choices:
                try:
                    d, ints, t, _ = simulate(inp, names, base_open.index[0], fill, rate)
                except ValueError:
                    continue  # unavailable inputs are reported by the study itself
                runs += 1
                if not len(t):
                    continue
                trades += len(t)
                worst_fee = max(worst_fee, float((t.cost - t.notional.abs() * rate).abs().max()))
                buys = t[t.side.eq("buy")].groupby("date")
                legs = (buys.notional.sum() + buys.cost.sum())
                parked = ints.set_index("entry").entry_capital.reindex(legs.index)
                n_listed = buys.size()
                share = parked / len(names) * n_listed
                worst_leg = max(worst_leg, float(((legs - share) / share).abs().max()))
    return {"runs": runs, "trades": trades, "max_fee_error_rupees": worst_fee,
            "max_relative_buy_allocation_error": worst_leg,
            "passed": worst_fee < 1e-6 and worst_leg < 1e-12}


# --- 4. identity aliases ------------------------------------------------------------------------------------
def alias_check(raw: pd.DataFrame, ent: pd.DataFrame, days: pd.DatetimeIndex) -> pd.DataFrame:
    rows = []
    pos = {d: i for i, d in enumerate(days)}
    keyed = set(zip(ent.symbol, ent.date))
    for sym, g in raw[raw.symbol.isin(raw.loc[raw.symbol.ne(raw.original_symbol), "symbol"])].groupby("symbol"):
        g = g.sort_values("date")
        sw = g.original_symbol.ne(g.original_symbol.shift())
        for i in np.flatnonzero(sw.to_numpy())[1:]:
            a, b = g.iloc[i - 1], g.iloc[i]
            rows.append({"symbol": sym, "from": a.original_symbol, "to": b.original_symbol, "switch_date": b.date,
                         "sessions_between": pos.get(b.date, -1) - pos.get(a.date, -1),
                         "isin_from": a["isin"], "isin_to": b["isin"], "same_isin": a["isin"] == b["isin"],
                         "gap": a.close / b.open, "action_on_switch": (sym, b.date) in keyed})
    return pd.DataFrame(rows)


def isin_changes(raw: pd.DataFrame, ent: pd.DataFrame) -> pd.DataFrame:
    r = raw.sort_values(["symbol", "date"])
    prev = r.groupby("symbol")["isin"].shift()
    ch = r[r["isin"].ne(prev) & r.groupby("symbol").cumcount().gt(0)]
    # A face-value split or bonus gives a new ISIN, usually within a few sessions of the ex-date.
    sp = ent[ent.share_multiplier.ne(1)]
    near = [bool(((sp.symbol == s) & ((sp.date - d).abs() <= pd.Timedelta(days=7))).any())
            for s, d in zip(ch.symbol, ch.date)]
    ch = ch.assign(prev_isin=prev.loc[ch.index], split_or_bonus_within_7_days=near)
    return ch[["symbol", "original_symbol", "date", "prev_isin", "isin", "split_or_bonus_within_7_days"]]


def demerger_sensitivity_rows(raw: pd.DataFrame, ent: pd.DataFrame) -> pd.DataFrame:
    """SENSITIVITY ONLY, not data: demerger ex-dates with the raw overnight gap used as a proxy price factor.

    The true factor needs the scheme terms and the new entity's value; the gap also contains that day's market
    move. Used only to size how much unadjusted demerger drops matter to the signals.
    """
    r = raw.sort_values(["symbol", "date"])[["symbol", "date", "open", "close"]].copy()
    r["gap"] = r.groupby("symbol").close.shift() / r.open
    d = ent[ent.subject.str.contains(DEMERGER)].drop_duplicates(["symbol", "date"])
    d = d.merge(r[["symbol", "date", "gap"]], on=["symbol", "date"], how="inner")
    d = d[d.gap > 1]
    return d.assign(share_multiplier=d.gap, cash_per_share=0.0)[ent.columns]


# --- 5. effect of the corrections ---------------------------------------------------------------------------
def effect_estimate(raw, prices, days, bench, membership, ent, corrected, base_sig, signal_actions=None) -> dict:
    """Signals and the six net ledgers with ``corrected`` entitlements vs the baseline.

    ``signal_actions`` (default ``corrected``) adjusts the signal prices only; the ledger always uses ``corrected``.
    """
    cl = corporate_actions.split_adjusted_closes(raw, corrected if signal_actions is None else signal_actions, days)
    sig = build_signals(cl, bench, days, membership)
    a, b = base_sig.signals.set_index("signal_date"), sig.signals.set_index("signal_date")
    changed = a.index[(a.target.fillna("") != b.target.fillna("")) | (a.breadth != b.breadth).to_numpy()]
    target_changed = a.index[a.target.fillna("") != b.target.fillna("")]
    rows = [{"signal_date": str(dt.date()), "baseline": a.target.get(dt), "corrected": b.target.get(dt),
             "breadth_baseline": float(a.breadth[dt]), "breadth_corrected": float(b.breadth[dt])}
            for dt in target_changed]
    ledgers = {}
    for start, fill in LEDGER_CONFIGS:
        base, _ = run_gross_and_net(prices, base_sig.signals, ent, fill, start)
        corr, _ = run_gross_and_net(prices, sig.signals, corrected, fill, start)
        ledgers["net" + (ledger_suffix(fill, start) or "_2016")] = {
            "baseline": metrics.nav_summary(base["net"].daily), "corrected": metrics.nav_summary(corr["net"].daily),
            "corrected_complete": corr["net"].complete, "corrected_issues": corr["net"].issues}
    return {"reviews": len(a), "reviews_with_breadth_or_target_change": len(changed),
            "reviews_with_target_change": rows, "max_breadth_change": float((a.breadth - b.breadth).abs().max()),
            "ledgers": ledgers}


def run_ledger_audit(raw_dir: Path = store.LEGACY_RAW, effect: bool = True) -> dict:
    from bam.signals.select import build_signals_from_store
    raw = store.load_raw_prices(raw_dir)
    ent = store.load_entitlements(raw_dir, "v1")
    days = store.load_trading_days(raw_dir)
    ents, corrected = entitlement_check(raw_dir)
    missing = ents.pop("_missed")
    market = market_check(raw, ent)
    market_corrected = market_check(raw, corrected)
    prices = PriceTables.from_raw(raw)
    sig = build_signals_from_store(raw_dir, "v1")
    ledgers = {}
    for start, fill in LEDGER_CONFIGS:
        results, _ = run_gross_and_net(prices, sig.signals, ent, fill, start)
        for label, rate in (("gross", 0.0), ("net", STOCK_COST_PER_SIDE)):
            ledgers[label + (ledger_suffix(fill, start) or "_2016")] = ledger_check(results[label], rate, prices,
                                                                                     ent, missing)
    led22 = run_gross_and_net(prices, sig.signals, ent, "open", "2022-01-01")[0]["net"].daily.set_index("date")
    led22c = run_gross_and_net(prices, sig.signals, ent, "close", "2022-01-01")[0]["net"].daily.set_index("date")
    out = {"parking_costs": parking_cost_check(led22, led22c, store.load_etf_prices(raw_dir)),
           "entitlements": ents, "market": market,
           "market_after_correction": {k: market_corrected[k] for k in ("inconsistent", "unexplained_raw_gaps")},
           "ledgers": ledgers, "aliases": alias_check(raw, ent, days), "isin_changes": isin_changes(raw, ent)}
    if effect:
        bench = store.load_index_close(days, "NIFTY50", raw_dir)
        mem = Membership(store.load_membership(raw_dir))
        out["effect"] = effect_estimate(raw, prices, days, bench, mem, ent, corrected, sig)
        dem = demerger_sensitivity_rows(raw, ent)
        with_dem = pd.concat([corrected, dem], ignore_index=True).sort_values("date", kind="stable")
        out["demerger_sensitivity"] = {"rows": dem[["symbol", "date", "subject", "share_multiplier"]],
                                       **effect_estimate(raw, prices, days, bench, mem, ent, corrected, sig,
                                                         signal_actions=with_dem)}
    return out


def _json(o):
    if isinstance(o, pd.DataFrame):
        return json.loads(o.to_json(orient="records", date_format="iso"))
    if isinstance(o, (pd.Timestamp, np.datetime64)):
        return str(pd.Timestamp(o).date())
    if isinstance(o, (np.integer, np.floating, np.bool_)):
        return o.item()
    raise TypeError(type(o))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-id", default=lr.default_run_id("audit_a9_ledger"))
    ap.add_argument("--skip-effect", action="store_true")
    args = ap.parse_args()
    run = lr.ROOT / "runs" / args.run_id
    if run.exists():
        raise SystemExit(f"{run} exists; runs are never overwritten")
    res = run_ledger_audit(effect=not args.skip_effect)
    run.mkdir(parents=True)
    (run / "a9_ledger.json").write_text(json.dumps(res, indent=2, default=_json), encoding="utf-8")
    e, m = res["entitlements"], res["market"]
    print(json.dumps({
        "parking_costs": res["parking_costs"],
        "missing_from_entitlements": len(e["missing_from_entitlements"]),
        "multiplier_differs": len(e["multiplier_differs"]), "cash_differs": len(e["cash_differs"]),
        "split_bonus_dates": m["split_bonus_dates"], "inconsistent_with_market": len(m["inconsistent"]),
        "unexplained_raw_gaps": len(m["unexplained_raw_gaps"]),
        "unexplained_after_correction": len(res["market_after_correction"]["unexplained_raw_gaps"]),
        "ledger_problems": {k: v["problems"] for k, v in res["ledgers"].items() if v["problems"]},
        "missing_actions_on_held_positions": sum(len(v["missing_actions_on_held_positions"])
                                                 for v in res["ledgers"].values()),
        "aliases": len(res["aliases"]), "alias_isin_changes": int((~res["aliases"].same_isin).sum())
        if len(res["aliases"]) else 0,
    }, indent=2, default=_json))
    for name in ("effect", "demerger_sensitivity"):
        if name in res:
            x = res[name]
            print(name, "- reviews with a different target:", len(x["reviews_with_target_change"]),
                  "of", x["reviews"], "; max breadth change", round(x["max_breadth_change"], 4))
            for k, v in x["ledgers"].items():
                print(f"  {k}: CAGR {v['baseline'].get('cagr')} -> {v['corrected'].get('cagr')}"
                      f"{'' if v['corrected_complete'] else '  INCOMPLETE ' + str(v['corrected_issues'])}")
    print(run / "a9_ledger.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
