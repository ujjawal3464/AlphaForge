# A10 look-ahead test

3 Nov 2026, branch `a10-lookahead` (from `main` at `f9c8a97`). Written in a cloud session **without `data/raw/legacy/`**. The real-data (golden) tests were then run on the owner's PC (next section), and the branch was merged into `main`. No rule, protected number or existing module changed.

## Real-data verification on the owner's PC (3 Nov 2026)

Windows, Python 3.12.10, pandas 3.1.0, numpy 2.5.4, `data/raw/legacy/` present. Logs: `runs/a10_check/`.

| Command | Result |
|---|---|
| `pytest -p no:cacheprovider tests/lookahead -s` (branch at `ed15c61`) | **125 passed, 1 xfailed** (the recorded guard gap), 8 skipped by design (6: only 12 review dates picked; 2: cut date before the ledger starts). 2 min 52 s |
| Whole suite on `main` after the merge (`674e82a`, includes A9a/A9b) | **304 passed, 1 xfailed**, 8 skipped (same). 4 min 42 s |

- **No look-ahead on the real data.** At all 12 review dates the truncated, planted-future and no-later-entitlements runs equal the full run exactly; all 12 ledgers and every parking trade pass the timing, price and valuation checks; future scrambles change no earlier row.
- Review dates used: 2016-01-15, 2016-03-31, 2017-01-13, 2018-01-31, 2019-01-15, 2020-02-14, 2021-10-29, 2022-01-31, 2022-03-31, 2024-10-15, 2026-09-15, 2026-10-15. Later split/bonus rows removed per date: 178 at the start, falling to 0 in 2026.
- **Close-fill guard gap does not occur in the saved data**: the real-data parking trade test passes, so no close fill used a carried-forward close. The gap matters only for future data.
- **Parking stale marks (2022–26 study): none.** No held ETF was ever marked on a carried-forward close.
- **Membership timing:** 39 snapshots; on 25 a review falls on the effective date itself and uses the new list. A9b settles this: NSE notices say "effective from X (close of X−1)", so the new list is in force for the whole session X, and a review signalled at X's close correctly uses it. Not one session early. Each effective date also matches its notice (A9b, `docs/AUDIT_A9.md`).

## Result in one paragraph

On synthetic data, no stage uses information dated after what it is supposed to know. Signals at t are unchanged when every input is cut at t or scrambled after t. Splits after t cannot change a signal at t (proved per formula, not assumed). Ledger and parking trades fall only on the execution date of an earlier review, at that session's own price, and nothing after a date changes the path up to it. **No look-ahead leak was found.** One **guard gap** (not look-ahead) is recorded as a strict `xfail`: in the close-fill *sensitivity*, a parking fill can use a carried-forward close. One latent hazard is guarded by a real-data assertion. The timing assumptions that are not strictly point in time are listed below.

## What changed

Only new files:

| File | Contents |
|---|---|
| `src/bam/analytics/lookahead.py` | Test helpers. `SignalInputs`, `load_signal_inputs`, `truncate_signal_inputs(inp, t)` (prices, NIFTY50 closes and entitlements ≤ t; membership snapshots effective ≤ t; calendar to the next session only, whose index close is left missing), `plant_future_signal_inputs(inp, t, seed)` (every price after t × random 0.01–100, 5% of later closes missing, a future-only symbol, index × random 0.2–5, a bogus split and dividend for every member after t, a different membership snapshot from the next session), `drop_future_actions`, `signal_at(inp, t)` (builds only from t), `compare_signal_rows` (exact on execution_date, members, breadth_eligible, momentum_top10, alpha_top10, intersection, target; breadth ≤ 1e-12; per-member momentum/alpha rel 1e-9 and eligibility exact), `pick_review_dates`, `membership_timing`; ledger `scramble_prices_after`, `scramble_signals_after`, `plant_future_actions`, `prefix_differences`, `ledger_trade_problems`, `ledger_valuation_problems` (rebuilds units from trades and split multipliers, checks equity value = units × that day's raw close); parking `parking_trade_problems`, `scramble_etf_after`, `scramble_base_after`, `parking_stale_marks` |
| `tests/lookahead/_lookahead_market.py` | Synthetic market: 36 symbols × 760 sessions, a late listing, a 3-day gap, three splits (×2, ×5, ×0.5) with raw prices that drop on the ex-date, two dividends, a membership change replacing four members |
| `tests/lookahead/test_lookahead_signals.py` | Truncation (all columns and member columns), planted future (3 seeds), the plant really changes later reviews, negative control (momentum shifted one session ahead is caught on every date), comparator, calendar, membership timing |
| `tests/lookahead/test_lookahead_corporate_actions.py` | Per-formula scale invariance of momentum, alpha, Wilder RSI and the six breadth tests and eligibility, for 6 factors; a split after t for every member leaves the review unchanged end to end; dropping later entitlements changes nothing; a *missing past* split does change signals (contrast); NaN multiplier hazard |
| `tests/lookahead/test_lookahead_ledger.py` | Open and close fill: trades only on execution dates of earlier reviews at that session's own price with volume; valuations = units × that day's close; scrambled future prices, signals and actions leave earlier daily/trade/dividend rows identical (4 cut dates); negative controls (next-day close valuation, next-day open fill are flagged); missing price or zero volume stops the ledger instead of carrying a price forward |
| `tests/lookahead/test_lookahead_parking.py` | Cash, single, late-listed and pair choices × open/close: trades only on switch sessions that are execution dates of earlier reviews, at that session's price; future scramble leaves earlier rows unchanged; negative control; missing entry open not filled; ETF history rescaling leaves NAV unchanged; **strict xfail** for the close-fill gap; stale-mark report |
| `tests/lookahead/test_lookahead_golden.py` | Real-data versions, all `@pytest.mark.golden` (details below) |
| `docs/A10_LOOKAHEAD.md` | This report (was `docs/handoff_A10.md`) |

## What was checked (here: Linux, Python 3.12.3, pandas 3.1.0, numpy 2.5.4, no `data/raw/legacy/`)

| Command | Result |
|---|---|
| `.venv/bin/python -m pytest -p no:cacheprovider -m "not golden" tests/lookahead` | **65 passed, 1 xfailed** (the recorded guard gap), ~25 s |
| `.venv/bin/python -m pytest -p no:cacheprovider` (whole suite) | 129 passed, 1 xfailed, 176 skipped (all skips need `data/raw/legacy/`) |

## Not checked here, and why

`data/raw/legacy/` (≈1 GB) is not in the repository, so the 68 tests in `tests/lookahead/test_lookahead_golden.py` were skipped. They must be run on the owner's PC:

- **Review dates:** `pick_review_dates` picks the first and last reviews, the first cash/equity switch of each year 2016–2021, and the reviews executed on 2022-02-01, 2022-04-01, 2024-10-16 and 2026-09-16 (interval boundaries in `docs/STRATEGY_RULES.md` §3). That makes about 12 dates; `-s` prints them.
- **Per date:** truncated inputs; planted future (seed = date index); full history without later entitlements. Each must equal the ported full run's row and rankings. Truncated and planted are also run on two dates with all columns.
- **Data checks:** every `share_multiplier` is finite and > 0; every execution date is the next session after its signal date; a membership-timing table is printed.
- **Ledgers:** all 12 (6 configurations × gross/net) are checked for trade timing and price, and for valuations against that day's close. Future scrambles at 4 cut dates are run on the 2016 close-fill and 2022 open-fill net ledgers.
- **Parking:** every trade in both studies (all cohorts, fills and choices) is checked against the reconciled ETF bar of that session. A real-data **close-fill stale fill would show up here** as a price mismatch. Future scrambles at 3 cut dates run on GOLDBEES+SILVERBEES, open and close. A stale-mark table is printed.

Run time is not measured. Expect several minutes, mostly building ~46 signal sets.

## Findings

### Leaks

None found on synthetic data. Whether that holds on the real data depends on the golden run above.

### Guard gap (strict `xfail`, not fixed — rules are frozen)

`engine/parking.py`: `prepare_prices` carries ETF closes forward up to 5 sessions **for marking**. `simulate` then reads `bar[fill]` for entries and exits. With `fill="close"` (a sensitivity test, not the frozen rule), a session that has volume but no close is **filled at an earlier close** instead of being reported unavailable, against hard rule 3.

- Open fills (the frozen rule and every protected number) are not affected.
- It is not look-ahead (the price is from the past).
- Likely effect: none on the saved data if `test_parking_trades_on_switch_sessions_at_that_sessions_price` passes. Otherwise it is limited to close-fill rows of the parking comparisons.
- Test: `tests/lookahead/test_lookahead_parking.py::test_close_fill_with_no_close_that_day_is_not_filled`.

### Latent hazard (guarded, not a leak)

`data/corporate_actions.split_adjusted_closes` selects rows with `share_multiplier != 1`. A missing (NaN) multiplier also passes that filter, so all earlier history of that symbol would become NaN, even for an ex-date after t. The real-data test asserts there are none.

## Timing assumptions that are not strictly point in time (not changed)

1. **Trading calendar.** To know on day t that it is the last session on/before the 15th, or the last of the month, you need the next session's date. Without it, every day looks like the last of its month (shown by a test). Also, the execution date is the next session.
   - In practice NSE publishes its holiday list in advance, so this is knowable.
   - An unscheduled closure, or a special session in `trading_days.txt` (e.g. a Muhurat session), could move a review date in a way that was not knowable on t.
   - `trading_days.txt` is a historical file, not a calendar as published at the time.
2. **Membership effective dates.**
   - `members_on(t)` uses the latest snapshot effective on/before t, so a review *on* an effective date already uses the new list. NSE semi-annual changes are announced about 4 weeks before they take effect, so the list is known in advance. If a notice actually meant "after the close of" that date, the review that day would use the new list one session early. The golden test prints each effective date and the first review using it so these can be checked.
   - The list is reconstructed backward from today's Nifty 200 (`current200.csv`) by undoing notices (`legacy_ref/build_membership.py`). An omitted or misread notice therefore propagates backward.
   - A few manual corrections (IRCTC line wrap; IREDA→BSE; IDEA/CENTRALBK; the scanned 23-Aug-2021 notice) were made with later knowledge of what the notices meant.
   - Identity aliases map old symbols to today's names (e.g. TATAMOTORS→TMPV, ZOMATO→ETERNAL). This is identity only, not information. A9 should confirm each alias is a continuous security (TMPV follows a 2025 demerger).
3. **Split adjustment uses later splits.** In the full run, closes up to t are divided by splits whose ex-date is after t, so the adjusted prices at t are not the prices seen on t. The tests prove the signals are scale-invariant, so this changes floats only in the last bits and no review. A split with ex-date ≤ t is known at t, because ex-dates are announced in advance.
4. **Reconciled ETF prices are split-adjusted, including for later splits.** Parking returns are ratios within an interval, so a constant rescaling does not change them (tested). The `price` column of parking trades is therefore the adjusted price. The raw exchange price is in `raw_execution_price` (2016–20 study), and capacity is computed on raw prices.
5. **Dividends credited on the ex-date.** The cash actually arrives weeks later. This is a money-timing approximation (already in `docs/STRATEGY_RULES.md` §4), not information look-ahead. The amounts come from entitlement records collected later.
6. **Parking marks on carried-forward closes.** A held ETF with no close that session is marked at its last close, up to 5 sessions back. This uses past data, by design. The golden test prints how often it happens.
7. **Listing date in parking.** `first` is the first valid open over the whole ETF history. It is used only to ask "is this asset listed by the entry date?", which was knowable then. However, `simulate` would raise if `first` were missing, i.e. inputs cut before an ETF ever traded. That path is not reachable from the pipeline.
8. **Data vintage.** Prices are final bhavcopy values, and index closes were downloaded later from Kite. Later exchange corrections are not modelled as of each date.

## What remains

1. Owner, on the PC:
   ```
   git fetch origin
   git checkout a10-lookahead
   .venv\Scripts\python -m pytest -p no:cacheprovider tests\lookahead -s
   .venv\Scripts\python -m pytest -p no:cacheprovider --basetemp runs\pytest_tmp_a10
   ```
   - First command: expect all passed plus 1 xfailed. Keep the printed review dates, membership-timing table and stale-mark table for the HANDOFF entry.
   - Second command: the whole suite. `--basetemp` avoids the unwritable `%TEMP%\pytest-of-hp`. It creates new `runs/` folders (`pytest_golden_*`, `pytest_tmp_a10`).
2. If any golden look-ahead test fails, do not change the engine. Record the date and field, mark the test `xfail` with the reason, and estimate the effect (rules are frozen; a fix would need the owner's re-test approval).
3. Merge this note into `docs/HANDOFF.md` and mark A10 in `docs/TASKS.md` (another session is editing those files for A9).
4. Decide whether to close the close-fill parking gap in a future, owner-approved change (it would only affect close-fill sensitivity rows).

Research only, not investment advice. Past results don't predict future returns.
