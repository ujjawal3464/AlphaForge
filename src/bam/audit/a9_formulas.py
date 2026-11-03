"""A9a: audit the ported signal formulas against the independent reference implementations, on real data.

For every review (259) and every member, recompute momentum, alpha, the six breadth tests, eligibility,
the top-10 lists and the intersection with ``bam.audit.reference`` and compare them with the ported
``bam.signals`` results. Writes ``runs/<run_id>/a9_formulas.json`` and prints a summary.

Usage:  .venv/Scripts/python src/bam/audit/a9_formulas.py [--run-id NAME]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd

from bam import legacy_repro as lr
from bam.audit import reference as ref
from bam.data import corporate_actions, store
from bam.signals import breadth as breadth_mod
from bam.signals.select import build_signals
from bam.universe.membership import Membership

TOL_REL = 1e-9   # momentum and alpha: relative difference allowed between two float paths
TOL_BREADTH = 1e-12


def _split(s) -> list[str]:
    return [x for x in str(s).split("|") if x and x != "nan"]


def run_formula_audit(raw_dir: Path = store.LEGACY_RAW) -> dict:
    days = store.load_trading_days(raw_dir)
    cl = corporate_actions.split_adjusted_closes(store.load_raw_prices(raw_dir), store.load_entitlements(raw_dir, "v1"), days)
    bench = store.load_index_close(days, "NIFTY50", raw_dir)
    membership = Membership(store.load_membership(raw_dir))
    ported = build_signals(cl, bench, days, membership)
    sig = ported.signals
    rank = ported.rankings.set_index(["date", "symbol"])

    rsi_ref = {s: ref.rsi_wilder_series(cl[s].to_numpy()) for s in cl.columns}
    rsi_engine = cl.apply(breadth_mod.rsi_wilder)

    rows, worst = [], {"momentum": 0.0, "alpha": 0.0, "breadth": 0.0, "rsi": 0.0}
    mismatches = []
    rsi_binding = []   # written-rule eligible but engine-ineligible because RSI is missing
    ties = []
    for r in sig.itertuples():
        dt = r.signal_date
        members = membership.members_on(dt)
        got = ref.review_row(cl, bench, rsi_ref, members, dt)
        k = cl.index.get_loc(dt)
        for s in members:
            if s not in cl:
                continue
            e_m, e_a = rank.loc[(dt, s), "momentum"], rank.loc[(dt, s), "alpha_daily"]
            for name, e, g in (("momentum", e_m, got["momentum"][s]), ("alpha", e_a, got["alpha"][s])):
                if np.isnan(e) != np.isnan(g):
                    mismatches.append({"date": str(dt.date()), "symbol": s, "what": f"{name} missing in one only",
                                       "engine": e, "reference": g})
                elif np.isfinite(e):
                    worst[name] = max(worst[name], abs(e - g) / max(abs(g), 1e-12))
            re_, rr_ = rsi_engine[s].iloc[k], rsi_ref[s][k]
            if np.isnan(re_) != np.isnan(rr_):
                mismatches.append({"date": str(dt.date()), "symbol": s, "what": "RSI missing in one only"})
            elif np.isfinite(re_):
                worst["rsi"] = max(worst["rsi"], abs(re_ - rr_))
            c = cl[s].to_numpy()
            if ref.breadth_components(c, bench.to_numpy(), rsi_ref[s], k) is not None and np.isnan(rsi_engine[s].iloc[k]):
                rsi_binding.append({"date": str(dt.date()), "symbol": s})
        # tie check among the top-10 boundary (exactly equal scores)
        for name in ("momentum", "alpha"):
            v = pd.Series(got[name]).dropna()
            dup = v[v.duplicated(keep=False)]
            if len(dup):
                ties.append({"date": str(dt.date()), "score": name, "symbols": sorted(dup.index)})
        checks = {
            "breadth_eligible": (r.breadth_eligible, got["breadth_eligible"]),
            "momentum_top10": (_split(r.momentum_top10), got["momentum_top10"]),
            "alpha_top10": (_split(r.alpha_top10), got["alpha_top10"]),
            "intersection": (_split(r.intersection), got["intersection"]),
        }
        b_e, b_r = r.breadth, got["breadth"]
        if not (np.isnan(b_e) and np.isnan(b_r)):
            worst["breadth"] = max(worst["breadth"], abs(b_e - b_r))
        for k_, (e, g) in checks.items():
            if e != g:
                mismatches.append({"date": str(dt.date()), "what": k_, "engine": e, "reference": g})
        gate = "equity" if (b_r >= 0.5 and got["intersection"]) else "cash"
        if gate != ("equity" if _split(r.target) else "cash"):
            mismatches.append({"date": str(dt.date()), "what": "equity gate", "engine": r.target, "reference": gate})
        rows.append({"date": str(dt.date()), "breadth_engine": b_e, "breadth_reference": b_r})

    passed = bool(not mismatches and worst["momentum"] <= TOL_REL and worst["alpha"] <= TOL_REL
                  and worst["breadth"] <= TOL_BREADTH and worst["rsi"] <= 1e-9)
    return {"reviews": len(sig), "member_checks": int(sum(len(membership.members_on(d)) for d in sig.signal_date)),
            "worst_differences": worst, "tolerances": {"momentum_alpha_relative": TOL_REL, "breadth": TOL_BREADTH,
                                                       "rsi_points": 1e-9},
            "mismatches": mismatches, "rsi_eligibility_binding_cases": rsi_binding, "exact_score_ties": ties,
            "passed": passed}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-id", default=lr.default_run_id("audit_a9_formulas"))
    run = lr.ROOT / "runs" / ap.parse_args().run_id
    if run.exists():
        raise SystemExit(f"{run} exists; runs are never overwritten")
    res = run_formula_audit()
    run.mkdir(parents=True)
    (run / "a9_formulas.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k not in ("mismatches",)} | {"mismatches": len(res["mismatches"])},
                     indent=2, default=str)[:3000])
    print(f"{'PASS' if res['passed'] else 'FAIL'} - {run / 'a9_formulas.json'}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
