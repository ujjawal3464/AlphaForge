# Handoff E1 — Realism ledger: settlement and whole shares (sensitivity only)

Branch `e1-realism-ledger`, cut from `main` at `8f1e37b`. Cloud session, 4 Nov 2026.

## What changed

| File | Change |
|---|---|
| `src/bam/engine/realism.py` | New. `Effects`, `RealisticResult`, `SAME_DAY_CREDIT`, `same_day_credit`, `run_ledger_realistic`, `with_and_without`, plus helpers (`settlement_scale`, `target_value_with_cost_fn`, `effects_totals`). |
| `tests/unit/test_realism.py` | New. 34 fast tests on `make_inputs` and hand-made 2-stock markets. |
| `tests/golden/test_realism_golden.py` | New. 13 `@pytest.mark.golden` tests (skip in the cloud). |
| `docs/handoff_E1.md` | This file. |

Nothing else was touched: `ledger.py`, `parking.py`, `costs.py`, `cli.py`, rules, protected numbers, existing tests and `requirements.txt` are unchanged. No new dependencies. Not wired into the CLI (`cli.py` was off-limits); see open questions.

## Design

**Reuse vs copy.** The day loop of `ledger.run_ledger` is **copied** into `run_ledger_realistic`, because the effects act inside it (between sizing and filling). Corporate actions, refusals, the target-value bisection call, the trade arithmetic and the daily row are kept line for line. Reused from `ledger.py`: `PriceTables`, `LedgerResult`, `targets_by_execution_date`, `equal_weight_target_value`, `INITIAL_CAPITAL`, `DUST`, `BISECTION_STEPS`. Effects only modify the per-symbol target units where they act, so all-off keeps the frozen values bit for bit (tested with `assert_frame_equal(check_exact=True)` and CSV text equality).

**`Effects` (frozen dataclass, all off by default).**

- `settlement`. On each execution date: usable cash = cash before the rebalance + `same_day_credit(date)` × sale value − the sales' costs. If the buys plus their costs need more, every buy is scaled by the same factor `k` (exact `usable / need` for proportional costs; bisection for a `cost_fn` with fixed fees, taking the largest `k` that fits). The shortfall stays in cash and is only redeployed at the next review. The held-back `(1 − credit)` × sale value counts as usable from the next session: since the ledger trades at most once a session, all cash held before a rebalance is treated as usable.
  - `SAME_DAY_CREDIT = (("1900-01-01", 0.80), ("2024-10-07", 1.00))`, from STRATEGY_RULES §4.1. A date before 1900 raises.
  - Assumption: dividends credited on the ex-date are usable (same approximation as the frozen ledger).
  - Assumption: sale costs come out of the usable amount; the credit applies to the gross sale value.
- `whole_shares`. A buy's quantity is rounded down to whole shares (after any settlement scaling). A partial sale rounds the remaining position down to whole shares, so positions stay whole (brief only names buys; this is how I kept positions whole — please confirm). Full exits sell everything. If a corporate action leaves a fractional position (e.g. a 0.5 multiplier on an odd holding), it stays fractional until the next trade in that stock. A stock whose single share costs more than its allotment is not bought and stays cash.
- `cost_fn(side, value, date, symbol) -> rupees`. `side` is `'buy'`/`'sell'`, `value` the absolute traded rupees (float), `date` the execution `pd.Timestamp`, `symbol` the research symbol. When given, `rate` is ignored, and sizing uses a bisection that costs each trade with `cost_fn` (`target_value_with_cost_fn`). Trades below `DUST` are not costed. E2's per-scrip-per-sell-day DP charge would need either the callable to keep its own per-day state or a day-level hook; nothing for that is in E1.

**Outputs.** `RealisticResult` is a `LedgerResult` (same `daily`, `trades`, `dividends`, `issues`, `sessions`, `complete`) plus two separate frames:

- `effects_log`: one row per symbol the rebalance meant to change: `date, symbol, side, intended_change, quantity_change, price, notional, cost, settlement_scale, rounding_value, traded`. `rounding_value` is the rupees left in (buy) or added to (sale) cash by whole-share rounding; a buy rounded to zero shares appears with `traded=False`.
- `settlement_log` (settlement on only): one row per execution date: `date, same_day_credit, sale_value, usable, buy_need, scale, shortfall, held_to_next_session`.

**`with_and_without(prices, signals, actions, rate, fill="open", start=None, *, cost_fn=None, capital=...)`.** Rows in fixed order `baseline, settlement, whole_shares, both`. Columns: `variant, complete, issues, sessions, start, end, cagr, cagr_change` (vs baseline), `max_drawdown` (negative fraction, as `metrics.max_drawdown`), `end_value`, then the effects-log totals `trades, total_cost, shortfall_days, shortfall_total, rounding_cash_total`. Metrics come from `bam.analytics.metrics.nav_summary`. `shortfall_total` and `rounding_cash_total` are sums over all rebalances (gross amounts, not a running balance).

**Refusals.** Same as the frozen ledger, effects on or off: a missing/zero/NaN execution price or zero volume stops with `missing/zero-volume execution price`; a held stock's flagged corporate action stops with its review text; a missing held close stops with `missing held closing valuation`. Never fills on a carried-forward price. Tested with all effects on.

## What was checked

```
python -m pytest -p no:cacheprovider -m "not golden"
958 passed, 200 deselected, 1 xfailed in 48.27s
```

Before my change, on `main` (`8f1e37b`): `924 passed, 187 deselected, 1 xfailed`. The xfail is the existing A10 parking guard gap, unrelated. The 34 new fast tests:

- **All-off = `run_ledger` exactly** on `make_inputs`: fills open/close × start None/2015-11-01 × rates 0, 0.175%, 1% (12 cases), another capital, a split + dividend case, and the three refusal cases (review flag, zero volume, missing close).
- **Settlement by hand:** 10,000 A at ₹100 → A|B (B ₹50), no costs. Before 2024-10-07: sell 5,000 A (₹5 L), usable ₹4 L, scale 0.8, 8,000 B, shortfall ₹1 L in cash. From 2024-10-07: 10,000 B, no shortfall, equals the frozen ledger. With 1% costs (A → B): usable 0.79 I, need 0.99 I, scale 0.79/0.99, shortfall 0.2 I, where I = 10 L / 1.01. The shortfall is redeployed at the next review. Credit table boundary dates checked.
- **Whole shares by hand:** ₹10 L into A ₹300 and B ₹70 → 1,666 A + 7,142 B, ₹260 in cash (₹200 + ₹60 logged). A trim keeps positions whole; an unaffordable share stays cash. Settlement + whole shares together.
- **`cost_fn`:** every call gets `(side, float value, execution date, symbol)`; each trade's cost is `cost_fn` on that trade; the rate is ignored; fees are paid from wealth. A proportional `cost_fn` matches the rate to 1e-9 relative. A fixed-fee `cost_fn` under settlement fits usable cash.
- **`with_and_without`** on `make_inputs`: row order, baseline = frozen end value and cost, zero baseline effects, settlement and rounding effects show up, deterministic on rerun.

For orientation only (synthetic data, **not a result**): on `make_inputs` with 0.175% costs, CAGR baseline 11.78%, settlement −0.49 pt, whole shares −0.01 pt, both −0.52 pt.

## What wasn't checked and why

- **The golden tests did not run**: `data/raw/legacy/` is not in Git, so all 13 skip in the cloud (`13 skipped`, reason "data/raw/legacy is not present").
- No real 2022–26 with/without numbers exist yet; the local session produces them.
- `SAME_DAY_CREDIT` comes from STRATEGY_RULES §4.1 only; I had no web access to add an official source link.

## Open questions for the owner

1. **Partial sales under `whole_shares`:** I round the remaining position down (sell slightly more). Alternative: round the sale quantity down (keep slightly more). Which do you prefer?
2. **Settlement credit base:** I apply 80% to the gross sale value and take sale charges from usable cash. If the broker applies it to net proceeds usable cash differs by 0.2 × the sale cost (0.035% of the sale value at 0.175% costs).
3. **Source for the 7 Oct 2024 change:** should `SAME_DAY_CREDIT` carry a source URL and checked-on date, as E2's table will?
4. **CLI:** do you want a `bam realism` command later? It would need a `cli.py` change in a separate task.
5. **DP charges (E2):** per scrip per sell day. Should E1 later pass a day-level hook, or should E2's callable keep per-day state?

## Windows commands for the local session

Fetch and run (from the AlphaForge folder):

```
git fetch origin e1-realism-ledger
git checkout e1-realism-ledger
python -m pytest -p no:cacheprovider -m "not golden"
python -m pytest -p no:cacheprovider tests/golden/test_realism_golden.py -m golden -s -rs
```

What to check:

1. All 12 `test_all_off_equals_frozen_ledger[...]` pass: with every effect off, `daily`, `trades` and `dividends` CSV text equals the frozen ledger's for each of the six `LEDGER_CONFIGS`, gross and net, with no issues. None may skip.
2. `test_with_and_without_2022_headline` passes: the baseline row is ₹33,90,302.50, 28.82% CAGR, 22.75% drawdown (protected numbers).
3. Record the printed table (settlement, whole_shares, both rows: CAGR, change vs baseline, drawdown, end value, shortfall days and total, rounding total) in `docs/HANDOFF.md`. Sanity: from 2024-10-07 the settlement shortfalls should stop (100% credit), so all `shortfall_days` fall on earlier execution dates (`settlement_log` shows the dates).
4. The fast suite still passes, and the existing golden suite (`python -m pytest -p no:cacheprovider -m golden`) is unchanged.

Research only, not investment advice. Past results don't predict future returns.
