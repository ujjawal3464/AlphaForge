# Handoff C4 — BAM Tracker: snapshot → findings

Branch `c4-bam-tracker`, cut from `main` at `26a8b5a`. Cloud session, 3 Nov 2026.

## What changed

Only the three listed files:

- `src/bam/agents/bam_tracker.py` (new): the deterministic part of the BAM Tracker.
  - `snapshot_findings(snapshot, run_id) -> list[dict]`
  - `state_change_alerts(prev, curr, run_id, *, trading_days=None) -> list[dict]`
  - `record(store, run_id, snapshot, snapshot_run_id, prev=None, *, trading_days=None, created_at=None) -> list[int]`
  - Constants: `AGENT = "bam_tracker"`, `TOPIC = "BAM"`, `ALERT_SESSIONS = 2`, `BANNED_WORDS`, `COMPONENT_LABELS`.
- `tests/unit/test_bam_tracker.py` (new): 27 fast tests on real snapshots of the synthetic market.
- `docs/handoff_C4.md` (this file).

The module reads no files and makes no network, engine or broker calls. It takes a snapshot dict that the caller
has already loaded and hash-checked (C3 `get_bam_status`). It uses `bam.agents.sources` without changing it.

Each item that `snapshot_findings` and `state_change_alerts` return holds the keyword arguments of
`FindingsStore.add_finding`, minus `run_id` and `created_at`:

- `agent="bam_tracker"`
- `source_name="bam snapshot"`
- `source_url=runs/<run_id>/snapshot.json#<pointer>`
- `value=canonical_value(resolve_pointer(snapshot, pointer))`
- `unit`
- `as_of=snapshot["as_of"]`
- `subject_type`/`subject`: `topic`/`BAM`, or `stock`/`<symbol>` for the rank findings.

### Every finding, with its pointer (in output order)

| # | Pointer | Unit | Claim template (example from the synthetic 2016-02-29 review) |
|---|---|---|---|
| 1 | `/breadth/value` | fraction | "Nifty 200 breadth is 50.62% on 2016-02-29, at or above the 50% gate by 0.62 points." (or "below … by"); null → "not available … no member is breadth-eligible." |
| 2–7 | `/breadth/components/<name>` for `relative_55_vs_nifty50`, `rsi14_above_50`, `close_above_sma20`, `…sma50`, `…sma100`, `…sma200` | fraction | "Breadth test '14-session RSI above 50': 51.85% of breadth-eligible members pass on 2016-02-29." |
| 8 | `/breadth/distance_to_gate_pp` | pp | "Breadth is 0.62 percentage points at or above the 50% gate on 2016-02-29." (or "… below …") |
| 9 | `/gate_if_reviewed_today` | – | "Applying the frozen BAM rule to the 2016-02-29 close gives 'equity' (2016-02-29 is a review date)." Non-review dates say "is not a review date; BAM changes positions only after review dates"; `is_review_date: null` says it is unknown. |
| 10 | `/bam_state/state` | – | "BAM state is 'equity' from the review of 2016-02-29, with 7 target stock(s): S01, …." Null → "BAM has no state yet on <date>: no review on or before that date." |
| 11 | `/next_review_date` | date | "The next BAM review date after 2016-02-29 is 2016-03-15." Null → value `"null"`, and the claim is "… is unknown: " plus the text of the snapshot caveat that starts "Next review date unknown", or "the snapshot gives no reason" if there is no such caveat. |
| 12 | `/universe/breadth_eligible` | count | "27 of 28 Nifty 200 members are breadth-eligible on 2016-02-29." |
| 13 | `/universe/members_without_close` | – | "Every Nifty 200 member has a close on <date>." or "2 Nifty 200 member(s) have no close on <date> and are left out of breadth: S03, S07. No price is carried forward." Value is the JSON list. |
| 14 | `/candidates` | – | "7 stock(s) are in both the momentum and the alpha top 10 on 2016-02-29: S01, …." or "No stock is in both …". Value is the JSON list. |
| 15… | for each candidate in snapshot order: `/momentum_top10/<i>/rank`, then `/alpha_top10/<i>/rank` | rank | stock finding: "S16 ranks 1 in the momentum top 10 on 2016-02-29." |

If a candidate is missing from a top-10 list, or appears in it twice, the snapshot is inconsistent and
`ValueError` is raised.

### Alerts (`state_change_alerts`), in this order. Each claim starts "Alert:" and cites `curr`

| Alert | Fires when | Pointer |
|---|---|---|
| Gate crossing | `prev` breadth and `curr` breadth fall on different sides of `curr.breadth.gate` (`>= gate` is "at or above", the same as the frozen rule). Not checked if either breadth is null. | `/breadth/value` |
| State change | `prev.bam_state.state != curr.bam_state.state` (null is shown as "none (no review yet)") | `/bam_state/state` |
| Candidates changed | there are symbols added or removed. The claim lists both, sorted. | `/candidates` |
| Review soon | `next_review_date` is ≤ `ALERT_SESSIONS` (2) sessions after `as_of`, counted in `trading_days`: sessions after `as_of`, up to and including the review date | `/next_review_date` |

- The first three alerts need `prev`. If `prev` is not strictly earlier than `curr`, `ValueError` is raised.
- `record` adds the snapshot findings first, then the alerts, and returns the ids in that order. It builds the whole
  list before writing anything, so a malformed snapshot adds nothing.

## What was checked

- `python -m pytest -p no:cacheprovider -q tests/unit/test_bam_tracker.py` → **27 passed**.
- `python -m pytest -p no:cacheprovider -m "not golden"` → **645 passed, 187 deselected, 1 xfailed** in 34 s. The
  xfail is the existing `test_close_fill_with_no_close_that_day_is_not_filled` on `main`.
- The tests build real snapshots with `build_snapshot(make_inputs(), date, "v2", "abc1234")` and round-trip them
  through JSON, the way `cli.snapshot` writes them. They use these dates:
  - the synthetic market's real gate crossing (review 2016-02-15 at 40.12%, cash, then review 2016-02-29 at 50.62%,
    equity)
  - a non-review date
  - the day before the first review (no state)
  - the calendar's last day (next review null)
  - another review date

  They check:
  - every finding and alert passes `FindingsStore.add_finding`
  - every `value == canonical_value(resolve_pointer(snapshot, pointer))` and `as_of` matches
  - the exact pointer list and order
  - no claim matches the banned-words list (whole words, case-insensitive)
  - running twice gives the same output
  - each alert on hand-made `prev`/`curr` pairs, including both directions, exactly 50%, nulls, and the session
    count at 1, 2 and 3 sessions out, with no calendar and with a review date missing from the calendar
  - `record` is atomic on a bad snapshot

## What wasn't checked and why

- **Real data.** `data/raw/legacy/` is not in the cloud, so the tracker was never run on a real `runs/<id>/snapshot.json`.
  No golden test was asked for, so none was added.
- **Agreement with C5's verifier.** C5 runs in parallel, so I couldn't run it on these findings. By construction
  they follow the shared rule in `sources.py`: the same `source_url` form, `canonical_value` and `as_of`. The
  banned-words tuple is the one in the brief.

## Open questions for the owner

1. **`ALERT_SESSIONS = 2`.** The "review soon" alert fires when the next review is 1 or 2 sessions after the
   snapshot date. Is 2 right?
2. **The trading calendar for "review soon".** A snapshot doesn't contain the calendar, so `state_change_alerts`
   and `record` take an optional keyword `trading_days`: the `trading_days.txt` sessions, as dates, Timestamps or
   `YYYY-MM-DD` strings.
   - Without it, or if a date isn't in it, sessions aren't counted and no alert is made. Holidays are never
     guessed.
   - This adds keyword arguments beyond the signatures in the brief. The positional signatures are unchanged.
   - C7 will need to pass the calendar, or the snapshot could carry "sessions to next review" in a later B1
     change.
3. **The state claim on a review date.** On a review date, `bam_state.state` is the new decision. The holdings at
   that close are still the earlier review's (`holdings_at_close`), and positions change at the next open. The
   claim says "from the review of <date>" but doesn't report `holdings_at_close`. Should holdings get their own
   finding?
4. **Per-stock scores.** Candidates get rank findings only, as the brief asks. Momentum and alpha scores are left
   out.

## Windows commands for the local session (real data)

From the repo root, after `git fetch origin c4-bam-tracker` and `git checkout c4-bam-tracker`:

```powershell
python -m pytest -p no:cacheprovider -m "not golden"
python -m pytest -p no:cacheprovider tests/unit/test_bam_tracker.py -v
```

Smoke test on a real snapshot. It writes only to a new temporary database under `runs\` and never changes the
snapshot folder. Replace `<RUN_ID>` with an existing `runs\` snapshot folder, for example the one from
`bam snapshot --as-of 2026-10-30`.

```powershell
$env:PYTHONPATH = "src"
python -c "import json, hashlib, pathlib; from bam.agents import bam_tracker as bt; from bam.agents.findings import FindingsStore; from bam.agents.sources import parse_snapshot_source_url, resolve_pointer, canonical_value; rid='<RUN_ID>'; d=pathlib.Path('runs')/rid; raw=(d/'snapshot.json').read_bytes(); m=json.loads((d/'manifest.json').read_text(encoding='utf-8')); assert any(o['path']=='snapshot.json' and o['sha256']==hashlib.sha256(raw).hexdigest() for o in m['outputs']), 'hash mismatch'; s=json.loads(raw); st=FindingsStore(pathlib.Path('runs')/'.c4_smoke'/(rid+'.db')); st.start_run('c4-smoke'); ids=bt.record(st, 'c4-smoke', s, rid); rows=st.findings_for_run('c4-smoke'); assert all(r['value']==canonical_value(resolve_pointer(s, parse_snapshot_source_url(r['source_url'])[1])) for r in rows); [print(r['source_url'].split('#')[1], '|', r['value'], '|', r['claim']) for r in rows]; print(len(ids), 'findings OK')"
```

Check by eye that breadth, distance to gate and candidates match `runs\<RUN_ID>\SNAPSHOT.md`. Then delete
`runs\.c4_smoke\`. If the same `<RUN_ID>` is used twice, delete the folder first, because `start_run` refuses a
run id that already exists.

Research only, not investment advice. Past results don't predict future returns.
