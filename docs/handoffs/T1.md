# Handoff T1 — Faster snapshot golden test (same coverage)

Branch `t1-fast-snapshot-golden`, cut from `main` at `b4bc761`. Cloud session, 4–5 Nov 2026.

## What changed

| File | Change |
|---|---|
| `src/bam/analytics/snapshot.py` | Helpers appended: `build_snapshots`, `_FullFrames`, `_full_frames`, `_snapshot_from_frames`, `_snapshot_dict`. One import line changed (`dataclass` added). **`build_snapshot` and every existing helper are untouched** (`git diff -U0` shows only the import line and the appended block). |
| `tests/golden/test_snapshot_golden.py` | Rewritten to use `build_snapshots` for all dates. Same checks plus a slow-reference sample (below). |
| `tests/unit/test_snapshot.py` | 6 tests added (5 functions, one with 2 seeds). Existing tests and fixtures unchanged. |
| `docs/handoff_T1.md` | This file. |

Nothing else was touched. No new dependencies.

## Where the time went (profile, synthetic market)

`build_snapshot` on the 21 synthetic review dates took 8.5 s (cProfile). Per snapshot, it recomputes every indicator over the full history up to `as_of`:

| Part of `build_snapshot` | Share |
|---|---|
| Wilder RSI (pure-Python loop, run twice: in `breadth_tests` and in `breadth_components`) | ~40% |
| other `breadth_tests` and `breadth_components` rolling work | ~15% |
| `review_dates`, called twice (cut calendar and full calendar) | ~19% |
| `rolling_alpha` (rolling cov/var) | ~12% |
| the rest (cutting inputs, pivot, assembly) | ~14% |

So almost all the cost is the indicator frames, recomputed 520 times on nearly the same history.

## Approach

`build_snapshots(inputs, dates, data_version=None, git_commit=None) -> {as_of: snapshot}` computes the frozen frames **once** on the full inputs, then reads them at the rows each snapshot needs (`as_of`, the last review, the last executed review). It is exact, not approximate, because each step of the cut-input computation is reproduced:

1. **Split adjustment is the one non-causal step.** A split dated after `as_of` divides the history before it, so one fully adjusted table would rescale the past (last-bit float differences, possible tie flips). Each symbol gets **one column per epoch**: the set of its share-multiplier actions dated on or before `as_of`. Each epoch column is built by `corporate_actions.split_adjusted_closes` itself, on that subset in file order, so the divisions happen in the same order as in `build_snapshot`. A date reads each symbol's epoch column for that date.
2. **The frozen formulas are per column and run forward in time.** That covers `shift`, `pct_change`, rolling mean/var/cov/count and Wilder RSI. A row's value depends only on its column's earlier rows, so rows after `as_of` cannot change it, scrambled or not. They are called unchanged: `breadth.breadth_tests`, `momentum.momentum_score`, `alpha.rolling_alpha`, and the existing `snapshot.breadth_components`.
3. **Review dates.** `known_review_dates` on the cut calendar equals the full calendar's review dates before the cut calendar's last day. Only the last, unfinished month can differ, and `known_review_dates` drops its candidates there. Reading from a full-calendar list computed once removes the two `review_dates` calls per date.
4. **Only symbols that are ever members get columns.** A snapshot never reads any other symbol. The columns a date reads mirror `build_snapshot`'s `cl`: members of `as_of`, the last review and the last executed review, restricted to symbols with a raw row on or before `as_of`, in sorted order.
5. **The per-date assembly (refusals, review rows, caveats, output dict) mirrors `build_snapshot` line for line.** It reuses `_review_row`, `_ranked` and `_d`. The breadth-component sum check is kept. `build_snapshots` raises the same `SnapshotDateError`s.

**Duplication, flagged.** The ~45 lines of caveats and the output dict are in both `build_snapshot` and `_snapshot_dict`. The brief allowed adding helpers only, so I did not refactor `build_snapshot` to share them. The unit test compares the two on every session, so any future drift fails the fast suite. If the owner agrees, a later task can have `build_snapshot` call `_snapshot_dict`.

## Golden test, now

`tests/golden/test_snapshot_golden.py`, per data version v1 and v2:

- `build_snapshots` once, on all 259 review dates, the 10 non-review picks, 2017-02-15 and the calendar's last session.
- `test_every_review_date_matches_the_review_log`: **all 259 review dates**, same fields and tolerances as before (breadth ≤ 1e-12; eligible, members, both top 10s, intersection, gate, last review, execution date, target, components average).
- `test_a_sample_through_the_slow_reference_is_identical` (new): **12 review dates** (every 24th from the first, plus the last) go through the slow `build_snapshot` on cut inputs. Each must give **byte-identical JSON** to `build_snapshots` and agree with the review log.
- `test_non_review_dates_carry_the_last_review`, `test_last_session_of_the_calendar`, `test_v1_and_v2_differ_only_where_the_corrections_reach`: unchanged checks, now read from the fast dict.

One small fix carried over: the components-average check now runs only when breadth is not `None`. Before, a `None` breadth would have crashed with a `TypeError` instead of reporting the diff.

## What was checked

```
python -m pytest -p no:cacheprovider -m "not golden" -q
1075 passed, 202 deselected, 1 xfailed in 226.77s
```

- Before my change, on `main`: `1069 passed, 200 deselected, 1 xfailed in 78.94s`.
- The xfail is the existing A10 parking guard gap, unrelated.
- The 2 extra deselected tests are the new golden test (it has one more test function, × 2 versions).
- That full run started a moment before my last code edit, which limited the frames to symbols that are ever members. I re-ran `tests/unit/test_snapshot.py` on the final code: `29 passed in 159.68s`.

New unit tests (synthetic market):

- `test_build_snapshots_equals_build_snapshot_on_every_session`: **all 760 sessions**, byte-identical JSON. Covered: reviews in both gate states, the three split ex-dates, the 3-day gap, the membership change, a member without a close, and the calendar's last day.
- `test_build_snapshots_ignores_planted_future[0, 1]`: `plant_future_signal_inputs` (scrambled prices and index, bogus future splits and dividends, a future-only symbol, a new membership) at 13 dates each, including the day before and the day of every split. `build_snapshots` on the planted inputs equals `build_snapshot` on the clean inputs.
- `test_build_snapshots_keeps_one_column_per_split_epoch`: the epoch columns differ by exactly the split multiplier before the ex-date, and the right one is picked.
- `test_build_snapshots_refuses_like_build_snapshot`: not a session, no stock closes, no NIFTY50 close, no membership, and empty dates.
- `test_build_snapshots_with_a_member_gap`: a member with no close is disclosed, never carried forward, and equals the slow path.

The golden test bodies also ran once on the synthetic market via a scratch harness. The harness only loosened the 259-review count and the sample size; all 5 passed.

### Timing (cloud VM; its speed varied up to ~8× between runs, so use the ratios)

| Workload | Before (`build_snapshot` per date) | After (`build_snapshots`) |
|---|---|---|
| Synthetic market, 28 dates in the golden test's shape (21 reviews + picks + last day) | 6.9 s / 6.6 s | 0.67 s / 0.70 s |
| Synthetic market, all 760 sessions | 120.5 s | 15.6 s |
| Scaled synthetic, near real size (3,100 sessions, 450 symbols, 200 members, 150 splits), 248 dates, one version | ~115 min (extrapolated from 11 slow snapshots at 27.8 s each) | 176 s, of which frames 147 s; 11 slow-reference dates identical |

**What I expect on real data.** On the scaled market, building the frames once cost about 5.3 slow snapshots. All ~270 per-date reads together cost about 1 slow snapshot. The 12-date slow sample costs 12. So one version costs about 18 slow snapshots instead of ~270.

The owner's PC did ~520 snapshots in ~46 min, about 5.3 s each. That gives about 18 × 5.3 s ≈ 95 s per version, **about 3–3.5 minutes for v1 + v2**, plus data loading and `build_signals_from_store`, which the old test also paid. The 12-date slow sample is about two-thirds of that. Peak traced memory on the scaled market was ~200 MB.

## What wasn't checked and why

- **The golden test did not run.** `data/raw/legacy/` is not in Git, so it skips in the cloud. Real-data equality of the fast path on all 259 × 2 reviews, and the real timing, are for the local session.
- The real number of ever-member symbols and splits is unknown here. Frame cost grows with columns = ever-members + number of split ex-dates. If real data has far more than the ~600 columns of the scaled test, the frames take proportionally longer.

## Open questions for the owner

1. **Fast suite runtime.** The every-session unit test calls the slow `build_snapshot` 760 times, which added ~2 minutes to the fast suite here (79 s → 227 s). This matters for T2's CI too. Keep it, or check every 3rd session plus all review, split and gap dates?
2. Should a later task let `build_snapshot` call `_snapshot_dict`, to remove the duplicated caveat and output code? Its output would not change, and the every-session test proves it.
3. Could `bam snapshot` (the CLI) use `build_snapshots` for date ranges later? Not done; `cli.py` was outside this task.

## Windows commands for the local session

Fetch and run (from the AlphaForge folder):

```
git fetch origin t1-fast-snapshot-golden
git checkout t1-fast-snapshot-golden
python -m pytest -p no:cacheprovider -m "not golden"
python -m pytest -p no:cacheprovider tests/golden/test_snapshot_golden.py -m golden -s -rs --durations=10
```

What to check:

1. All 10 golden tests pass (5 tests × v1, v2); none may skip.
2. `test_every_review_date_matches_the_review_log` prints `259 reviews checked, 0 differ` for v1 and for v2.
3. `test_a_sample_through_the_slow_reference_is_identical` prints `12/12 identical` for each version.
4. Record the total wall time and the `--durations` lines in `docs/HANDOFF.md`, against the ~46 min before. Target: under 5 minutes.
5. The existing golden suite (`python -m pytest -p no:cacheprovider -m golden`) still passes otherwise unchanged.

Research only, not investment advice. Past results don't predict future returns.
