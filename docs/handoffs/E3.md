# Handoff E3 — `bam realism` command, slippage and capacity flags

Branch `e3-realism-cli`, cut from `main` at `b3e4c36`. Cloud session, 4 Nov 2026.

## What changed

| File | Change |
|---|---|
| `src/bam/engine/realism.py` | Extended only. New `Effects.slippage_bps` and `Effects.max_volume_share`, plus `fill_price`, `capacity_flags`, `variants` and `realism_caveats`. `with_and_without` gains the keyword arguments `slippage_bps`, `max_volume_share`, `rates` and `results`. `effects_log` gains 4 columns and `effects_totals` gains 2 keys. |
| `src/bam/cli.py` | Adds the `realism` subcommand only: `realism()`, `load_realism_inputs`, `realism_input_paths`, `build_realism_report`, the parser and the `main` branch. `run`, `snapshot` and `agents` are unchanged. |
| `tests/unit/test_realism.py` | Tests added only (33 new). The existing 34 are unchanged. |
| `tests/unit/test_realism_cli.py` | New. 14 fast CLI tests. |
| `tests/golden/test_realism_golden.py` | Tests added only (2 new) plus `import json`. They skip in the cloud. |
| `docs/handoff_E3.md` | This file. |

These files are unchanged: `ledger.py`, `parking.py`, `costs.py`, `charges.py`, the rules, the protected numbers, the existing tests and `requirements.txt`. No new dependencies.

**No real charge rate exists anywhere in the repo.** The only rate tables are synthetic: they have `syn_` components and `example.invalid` sources, live inside the two test files, and are written to `tmp_path` when the tests run.

### Design

**Slippage (`Effects.slippage_bps`, default 0).**
- A buy fills at `px × (1 + bps/10⁴)` and a sale at `px × (1 − bps/10⁴)`. `px` is the open, or the close with `fill="close"`.
- At 0 the code takes exactly the E1 path: `fill_price` returns `px` itself, and sizing still uses `equal_weight_target_value`. The result is bit-identical to E1, which is tested with `check_exact`, including the logs.
- **Sizing.** The target value is solved at the unslipped price, and each trade's slippage (`bps × value`) is counted as a cost. The solver is the existing `target_value_with_cost_fn` with a wrapped cost function (`_sizing_cost`). The trade's cost is then `cost_of` on the rupees actually traded at the fill price, so cash never goes negative.
- `trades.price` and `trades.notional` are at the fill price.
- Under settlement, the buy need and the sale credit are also taken at fill prices.
- `effects_log.slippage` records `|units × (fill − px)|` in rupees.
- Positions are still valued at the unslipped close. The final NAV does not deduct slippage on a sale that never happens (see open question 2).
- Negative values, NaN, and values of 10⁴ or more are refused.

**Capacity (`Effects.max_volume_share`, default None).**
- This is a flag only. Every traded row in `effects_log` now carries `volume` (that day's `prices.volume`) and `volume_share` (units / volume).
- `capacity_flag` is True when `|units| > max_volume_share × volume`. The comparison is strict, so exactly at the share is not flagged.
- `capacity_flags(result)` returns the flagged rows: date, symbol, side, units, volume and share.
- Fills are identical with any flag setting; this is tested against the frozen ledger.
- Zero or missing volume is still the frozen refusal, checked before any trade.
- The value must be in (0, 1].

**`with_and_without` rows.** The order is fixed:
1. `baseline`, `settlement`, `whole_shares`, `both` (E1, unchanged).
2. `slippage_<N>bps` for each value, in the order given.
3. With `rates` only: `real_charges` (`charges.cost_fn(rates)` in place of the proportional rate), `all_effects` (settlement, whole shares and real charges), and then `all_effects_slippage_<N>bps` for each slippage value.

More details:
- Without `rates`, the real-charges rows are left out. `table.attrs["caveats"]` says so, and `REALISM.md` and `manifest.json` carry the caveat too.
- `max_volume_share` applies to every row. It changes no number except the flag count.
- New columns are added at the end: `slippage_total`, `capacity_flags`, `costs` (the cost-model label) and `slippage_bps`. The E1 columns keep their order and values.
- Passing `rates` together with `cost_fn` is refused, and so is a repeated slippage value.
- The optional `results` dict returns each variant's `RealisticResult`.

**`bam realism`.**
- It writes `runs/<run_id>/realism.csv` (the table), `REALISM.md` and `manifest.json`.
- `REALISM.md` has the table, what each effect is, the baseline's capacity flags (the first 50 are listed and the count is always complete), the caveats and the disclaimer.
- The manifest has the git state, the inputs with their SHA-256 checked against `docs/DATA_MANIFEST.md`, the corrections file for v2, `effects` (start, fill, stock cost, slippage list, volume share, and every variant's effects), `rates` (path, SHA-256 and span, or null), the caveats and the output hashes.
- Defaults: `--start 2022-01-01`, `--fill open`, data v2, and run id `realism_<time>`.
- Inputs checked: `raw_nse_prices.pkl`, `trading_days.txt`, `parsed_entitlements.csv`, `membership_draft.csv` and `prices/NIFTY50_*.json`. These are the files the command reads, the same set as `bam snapshot`. The ETF files that `bam run` also checks are not read here, so they are not checked.

It refuses before writing anything when:
- the folder exists;
- any input hash differs, before or after the computation;
- the rates file changes during the run;
- an effect value is invalid or a slippage value repeats;
- the charges table fails `load_rates` or doesn't exist;
- the table's span doesn't cover the window's execution dates;
- no review executes on or after `--start`.

It exits with 1 if any row is incomplete.

## What was checked

On `main` before my change:

```
python -m pytest -p no:cacheprovider -m "not golden"
1069 passed, 200 deselected, 1 xfailed in 60.02s
```

On this branch:

```
python -m pytest -p no:cacheprovider -m "not golden"
1116 passed, 202 deselected, 1 xfailed in 70.15s
python -m pytest -p no:cacheprovider tests/golden/test_realism_golden.py -m golden -q -rs
15 skipped (data/raw/legacy is not present)
```

The xfail is the existing A10 close-fill parking guard gap, already on `main`. The 47 new fast tests cover:

- **Slippage 0 equals E1 exactly.** This holds for all-off, settlement, whole shares, both, and a fixed-fee `cost_fn`, with open and close fills, for both `0` and `0.0`. Every frame and both logs are compared with `check_exact`. All-off with slippage 0 and a volume share set also equals `run_ledger`.
- **Slippage checked by hand** (10 bps, no costs). The buy fills at 100.1 for exactly ₹10 L, and NAV = 10 L / 1.001. On the switch A → B, A sells at 99.9, B buys at 50.05, and the B target is `W(1 − b)/(1 + b)`. Cash stays 0, and the slippage rupees in the log match.
- Close fill uses close × (1 + b). With costs and settlement, prices are always mid × (1 ± b), cash never goes negative, and 0 < 5 < 10 < 25 bps gives strictly lower end values.
- **Capacity flags.** Volume shares are checked by hand at 10%, 2.5% and an always-flagged stock. Thresholds 0.02, 0.05, 0.2 and None give the same fills as the frozen ledger. A trade exactly at the share is not flagged. Zero volume is still refused.
- **Rows.** Defaults keep the E1 four rows and columns. Slippage rows match single runs, and the flags change nothing. The `rates` rows are present with a synthetic table and absent without one, with the caveat. `real_charges`, `all_effects` and `all_effects_slippage_10bps` equal single runs, and their costs equal `charges()` summed per trade. A table that doesn't cover the dates raises an error. `rates` with `cost_fn` and repeated slippage values are refused.
- **CLI.** Tested with inputs mocked as in `test_snapshot.py`:
  - the folder contents and every manifest field;
  - the CSV equals `with_and_without`;
  - the report ends with the disclaimer;
  - a run with slippage, capacity, rates, close fill and v1;
  - refusals that write nothing: existing folder, changed input (before and during the run), bad, missing or out-of-span table, bad slippage or share, repeated slippage, no reviews after start;
  - argument parsing, defaults and bad arguments;
  - `main` output and the exit code.

For orientation only, on synthetic data and **not a result** (close fill, 2015-11 to 2016-11): baseline 18.67%; slippage at 5, 10 and 25 bps gives −0.55, −1.09 and −2.71 pt.

## What wasn't checked and why

- **Real data.** `data/raw/legacy/` is not in Git, so the 2 new golden tests skip, and the 13 E1 golden tests skip too. No real slippage or capacity numbers exist yet.
- **Real charges.** `src/bam/data/charges/equity_delivery.csv` is still unsourced (E2 data task), so `--rates` has only been run on synthetic tables.
- **Volume units.** I assumed `prices.volume` is the stock's shares traded on that day on NSE, the same field the frozen zero-volume refusal uses. I didn't confirm whether it is NSE only or NSE + BSE; that changes how strict the flag is.

## Open questions for the owner

1. **`all_effects` with slippage.** With several slippage values, I add one `all_effects_slippage_<N>bps` row per value, plus `all_effects` without slippage. Would you prefer a single all-effects row at one named slippage value?
2. **Slippage on the final holdings.** NAV marks positions at the unslipped close, so the last day's value doesn't deduct the slippage of a sale that would close them out. Should the end value deduct it?
3. **Slippage model.** It is a flat bps on every trade, the same on buys and sales, and unrelated to trade size or liquidity. Should it later scale with `volume_share`? That would need a sourced impact model.
4. **Capacity report.** `REALISM.md` lists only the baseline's flagged trades (up to 50). Other rows show only a count. Would a `capacity_flags.csv` help? It would be a later task, since the brief lists three output files.
5. **The window default.** `--start 2022-01-01` matches the protected window. Should the command also run the 2016 and 2017 starts in one go, like `bam run`?

## Windows commands for the local session

From the AlphaForge folder:

```bat
git fetch origin e3-realism-cli
git checkout e3-realism-cli
python -m pytest -p no:cacheprovider -m "not golden"
python -m pytest -p no:cacheprovider tests/golden/test_realism_golden.py -m golden -s -rs
.venv\Scripts\python src\bam\cli.py realism --run-id e3_check
.venv\Scripts\python src\bam\cli.py realism --slippage-bps 5 10 25 --max-volume-share 0.05 --run-id e3_slippage
.venv\Scripts\python src\bam\cli.py realism --run-id e3_check
```

The last command must refuse ("exists; runs are never overwritten").

Once the real charges table is sourced and checked (E2 data):

```bat
.venv\Scripts\python src\bam\cli.py realism --slippage-bps 5 10 25 --max-volume-share 0.05 --rates src\bam\data\charges\equity_delivery.csv --run-id e3_real_charges
```

What to check:

1. The fast suite passes, and all 15 tests in `test_realism_golden.py` pass with none skipped: E1's 13 plus `test_bam_realism_command_baseline_is_protected` and `test_bam_realism_command_with_slippage_and_capacity`.
2. In `runs\e3_check\realism.csv` and `REALISM.md`, the baseline row is **28.82% CAGR, −22.75% max drawdown and ₹33,90,302.50**, from 2022-01-03 to 2026-10-30 (STRATEGY_RULES §3).
3. In the same files, the settlement, whole_shares and both rows match the E1 table in `docs/HANDOFF.md` (27.75%, 28.75% and 27.65%). That table was made on v1 entitlements; this command defaults to v2. They should agree because STRATEGY_RULES §3 says every 2022–26 number is identical under v1 and v2. If they differ, record it and rerun with `--data-version v1`.
4. In `runs\e3_slippage`:
   - the four E1 rows are identical to `e3_check` (the flags change no fill);
   - the slippage rows fall below the baseline as bps rise;
   - record the table, the `Capacity flags` counts and the listed flagged trades in `docs/HANDOFF.md`.
5. `manifest.json` shows every input with `matches_manifest: true`, `data_version: v2`, the effects, and `rates: null` (or the table's SHA-256 for the real-charges run).

Research only, not investment advice. Past results don't predict future returns.
