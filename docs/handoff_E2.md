# Handoff E2: equity delivery charges calculator (dated rate table)

Branch `e2-charges`, cut from `main` at `8f1e37b`. Cloud session, 4 Nov 2026.

## What changed

New files only. No engine, rule, protected number, existing test or data file was touched.

| File | Contents |
|---|---|
| `src/bam/engine/charges.py` | `load_rates(path) -> RateTable`, `charges(side, value, trade_date, rates, *, orders=1, scrips_sold=0) -> dict`, `cost_fn(rates)`, `ChargesTableError`, `COLUMNS`, `DEFAULT_PATH` (`src/bam/data/charges/equity_delivery.csv`) |
| `src/bam/data/charges/README.md` | The CSV schema, units, the GST rule, the validation checks, limits and a placeholder-only layout |
| `tests/unit/test_charges.py` | 46 fast tests on a synthetic table built inside the test file (`syn_*` components, rates made up, sources `https://example.invalid/synthetic`) |
| `docs/handoff_E2.md` | This file |

**No real charge rate is anywhere in the repo.** `equity_delivery.csv` doesn't exist yet. The synthetic table lives
as a string inside `tests/unit/test_charges.py` and is written to `tmp_path` at test time. I kept it there rather than
as a separate CSV under `tests/` so the change stays within the listed files.

### Design choices (please confirm)

1. **Schema.** The 10 columns from the brief plus `gst_on` (`yes`/`no`), 11 in all. The header must match exactly;
   column order doesn't matter.
2. **Units.** For basis `value`, the unit is `percent`, `per_crore` or `fraction`, so the table can copy the rate
   exactly as each source states it (e.g. "₹X per crore" or "Y%"). Flat bases (`per_order`, `per_scrip_sell_day`) use
   `inr`. A unit that doesn't fit its basis is refused.
3. **GST.** The reserved component `gst` (basis `value`, `gst_on = no`) applies its rate to the sum of that day's
   `gst_on = yes` components on the same side, not to the trade value. If any row says `gst_on = yes` and there is no
   `gst` component, the table is refused.
4. **Span and gaps.** The span runs from the earliest `effective_from` to the latest `effective_to`. Every
   (component, side) that appears must cover the whole span with no gap and no overlap. A charge that didn't exist
   early on needs a rate-0 row with its source. A `both` row counts as one buy row and one sell row, so a `both` row
   overlapping a `buy` row is refused.
5. **No open end.** `effective_to` is always a date (inclusive). The local session sets the last period's end to the
   day the source was last checked, and extends it on each re-check. This means trades after that date are refused,
   never priced with a rate that may have changed since. See open question 1.
6. **No rounding.** Contract notes round per component; this returns exact rupees.
7. `charges()` returns every component that applies to the side on that date, in table order, then `gst`, then
   `total`. Zero amounts are kept.

### `cost_fn` and DP charges (for E1)

`cost_fn(rates)` returns `fn(side, value, date, symbol) -> rupees`, which equals `charges(...)["total"]`.

- `side` is `"buy"` or `"sell"`. `value` may be signed; its absolute value is used. A value of 0 means no trade and
  costs ₹0. `date` may be a `date`, a `pd.Timestamp` or an ISO string. `symbol` is accepted but doesn't change the
  result.
- Each call counts as one order, and each sell call as one scrip sold that day. So DP is charged once per sell call.
- **This is exact when the ledger sells each symbol at most once per day.** The frozen ledger does that: one trade per
  symbol per rebalance date.
- The callable is **stateless on purpose.** `equal_weight_target_value` bisects on wealth versus cost, so an E1 port
  may call the cost function many times for the same trade. A callable that remembered "DP already charged today"
  would give wrong answers inside that search.
- **What E1 would need for full accuracy:** if a variant could sell the same symbol twice in a day, E1 would have to
  call `charges(..., scrips_sold=n)` once per day with that day's count of distinct scrips sold, or skip DP on repeat
  sells. Nothing in the current E1 brief does this.
- **Caution for E1's solver:** flat charges (brokerage per order, DP) make cost not proportional to value. A solver
  that assumes `cost = rate × turnover` must call `cost_fn` per trade instead.

I did not edit any E1 file.

## What was checked

- `python -m pytest -p no:cacheprovider tests/unit/test_charges.py -q` → **46 passed**.
- `python -m pytest -p no:cacheprovider -m "not golden"` → **970 passed, 187 deselected, 1 xfailed**. The xfail is the
  existing A10 close-fill guard gap, already on `main`. Before my change, `main` gave 924 passed, 187 deselected,
  1 xfailed; the +46 are the new tests.
- The tests cover:
  - **Loader: one test per rule.** Overlap (including a `both`/`buy` overlap); a gap between periods; a late start or
    early end; a missing `source_url`, `source_name` or `checked_on`; a non-http source; `from > to`; header
    mismatch; an empty or missing file; bad side, basis, unit, `gst_on`, rate (text, negative, NaN) or date format;
    `per_scrip_sell_day` on a buy; a malformed `gst` row; `gst_on` set with no `gst` component.
  - **Hand-checked trades.** A ₹1,00,000 buy on 2020-06-15 comes to ₹139.618. A ₹1,00,000 sell on 2021-03-01 comes
    to ₹246.138. The arithmetic is in the test comments.
  - **Boundaries.** 2020-12-30, 2020-12-31 (last day of the old rate), 2021-01-01 and 2021-01-02. A single-day period
    is also tested.
  - **GST.** It applies only to `gst_on` components, follows the flag, and a GST rate change applies by date.
  - **Refusals.** Dates before or after the span, through both `charges` and `cost_fn`; bad arguments.
  - **`cost_fn`.** It matches `charges`, accepts signed values, is stateless, and charges ₹0 for a zero value.

## What wasn't checked, and why

- **Real rates.** Not available in the cloud (no web access) and forbidden from memory (hard rule 3). Nothing has been
  run against a real table.
- **The effect on BAM results.** That needs E1's `run_ledger_realistic` with `cost_fn` plugged in, on real data, after
  both branches merge.
- **Golden tests.** None were asked for in E2. There's nothing real-data-specific to test until the table exists.

## What the local session must source

Create `src/bam/data/charges/equity_delivery.csv` with the 11 columns in the README. For each component, give every
rate change across the backtest span (at least 3 Jan 2022 – 30 Oct 2026; earlier is better if longer backtests are
planned).

| Component (suggested name) | Side | Basis / unit | `gst_on` | Source to cite in `source_url` / `source_name` |
|---|---|---|---|---|
| `stt` (Securities Transaction Tax, delivery) | both | value / percent | no | Finance Act / CBDT notification, or the NSE circular quoting it |
| `stamp_duty` | buy | value / percent | no | Indian Stamp Act amendment notification effective 1 Jul 2020 (Finance Act 2019) and any later change |
| `exchange_txn` (NSE transaction charges, cash market) | both | value / percent or per_crore | yes | NSE circulars on transaction charges, one row per revision (incl. any 2024 uniform-charge change) |
| `sebi_fee` (SEBI turnover fee) | both | value / per_crore | yes | SEBI fee notification / circular |
| `dp` (depository charge per scrip per sell day; CDSL + broker part) | sell | per_scrip_sell_day / inr | yes | Zerodha charges page (and the CDSL tariff if split) |
| `brokerage` (equity delivery) | both | per_order / inr (0 if free) | yes | Zerodha charges page |
| `gst` | both | value / percent | no | CBIC GST rate notification for brokerage/financial services |

For every row fill in `rate`, `unit`, `effective_from`, `effective_to`, `source_url`, `source_name` and `checked_on`.
Where one source states the rate and another gives the effective date, cite the one that gives both, or flag it.
Things to decide while sourcing:
- **IPFT or clearing charges.** If the broker charges an Investor Protection Fund Trust fee or a clearing fee
  separately, add it as its own component.
- **Which exchange.** NSE and BSE transaction charges differ. Say which one the table uses in `source_name`.
- **Older periods.** If an earlier period can't be sourced, leave it out. The table's span then starts at the first
  sourced date, and any trade before that is refused.

## Open questions for the owner

1. **Open-ended latest period.** Is refusing every date after `effective_to` acceptable? The alternative is to allow a
   blank `effective_to` that means "current". That is convenient for daily tracking but could price trades with a
   stale rate. I chose the strict version.
2. **Rounding.** Model contract-note rounding (e.g. STT to the nearest rupee)? It would need a rounding column and a
   source for each rule.
3. **DP.** Is "one DP charge per sell call" acceptable for E1? It is exact for the frozen ledger's trade pattern.
4. **ETF parking trades.** Should they use the same table? ETF STT differs from equity delivery STT, so ETFs would
   need their own table or a segment column.

## Windows commands for the local session

```bat
cd /d "<AlphaForge folder>"
git fetch origin e2-charges
git checkout e2-charges
python -m pytest -p no:cacheprovider tests\unit\test_charges.py -q
python -m pytest -p no:cacheprovider -m "not golden"
```

After filling the real table:

```bat
python -c "from bam.engine import charges as c; t=c.load_rates(); print(t.start, t.end, t.components); print(c.charges('buy', 100000, '2024-06-03', t)); print(c.charges('sell', 100000, '2024-06-03', t, scrips_sold=1))"
```

(Run it from the repo root with `set PYTHONPATH=src` first, or after an editable install.) Check `load_rates`
accepts the table, the span covers the backtest, and both printed breakdowns match a real Zerodha contract note or
the Zerodha brokerage calculator for that date, allowing for contract-note rounding.

Research only, not investment advice. Past results don't predict future returns.
