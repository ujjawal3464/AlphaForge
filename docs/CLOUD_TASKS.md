# Cloud task queue

Tasks for Claude cloud sessions. The local session on the owner's PC keeps this file: it starts the cloud sessions,
then fetches, reviews, verifies on real data, merges and pushes. A cloud session needs only one line:

> Read docs/CLOUD_TASKS.md and do task <ID>.

## Standing rules for every cloud task

1. Read `CLAUDE.md` in full first, then the docs the task names. The hard rules (CLAUDE.md §2) override anything here.
2. Work on a new branch named in the task, cut from `main`. Commit there and push the branch. **Never push to `main`,
   never merge, never force-push.**
3. Touch only the files the task lists. If something outside them seems to need changing (engine code, rules,
   protected numbers, existing tests, `data/`, `legacy_ref/`, `tests/golden/` files that already exist), stop and
   describe it in the handoff instead.
4. `data/raw/legacy/` is not in Git, so real-data (`@pytest.mark.golden`) tests skip in the cloud. Write them anyway
   when the task asks, but never fake or weaken them. Test everything you can on synthetic data.
5. No network downloads and no broker calls. Kite is never called from the cloud.
6. Run `python -m pytest -p no:cacheprovider -m "not golden"`. It must pass before you push. If a test already fails
   on `main` without your change, say so in the handoff and give the command that shows it.
7. Don't edit `docs/HANDOFF.md`, `docs/TASKS.md` or this file: other work may be editing them. Write
   `docs/handoff_<ID>.md` instead (the local session moves it to `docs/handoffs/<ID>.md` on merge), covering:
   - what changed
   - what was checked (exact commands and results)
   - what wasn't checked and why
   - open questions for the owner
   - the exact Windows commands the local session must run to verify on real data
8. Research only. No buy/sell wording anywhere. Reports end with "Research only, not investment advice. Past results
   don't predict future returns."
9. Match the existing code style (`src/bam/cli.py`, `src/bam/analytics/lookahead.py`, `src/bam/agents/findings.py`):
   comment density, naming, docstrings. Add pinned dependencies to `requirements.txt` only if the task allows it.

## Queue

| ID | Task | Status | Branch |
|---|---|---|---|
| B1 | `bam snapshot --as-of DATE` | Done (merged 3 Nov 2026) | `b1-snapshot` |
| C1 | Read-only Kite tool allowlist and safety tests | Done (merged 3 Nov 2026) | `c1-readonly-allowlist` |
| C2 | Findings store (SQLite) for agent findings | Done (merged 3 Nov 2026) | `c2-findings-store` |
| C3 | `bam-data` tool functions (read-only, sourced results) | Done (merged 3 Nov 2026) | `c3-bam-data-tools` |
| C4 | BAM Tracker: snapshot → findings | Done (merged 3 Nov 2026) | `c4-bam-tracker` |
| C5 | Verifier: deterministic checks of findings | Done (merged 3 Nov 2026) | `c5-verifier` |
| C6 | Agent usage and token log | Done (merged 3 Nov 2026) | `c6-usage-log` |
| C7 | Agent SDK wiring and dry-run orchestrator | Done (merged 3 Nov 2026) | `c7-agent-sdk` |
| E1 | Realism ledger: settlement and whole shares (sensitivity only) | Done (merged 4 Nov 2026) | `e1-realism-ledger` |
| E2 | Equity delivery charges calculator (dated rate table) | Done (merged 4 Nov 2026) | `e2-charges` |
| D1 | Portfolio agent, deterministic part | Done (merged 4 Nov 2026) | `d1-portfolio` |
| E3 | `bam realism` command, slippage and capacity flags | Done (merged 4 Nov 2026) | `e3-realism-cli` |
| G1 | Dashboard v2 data builder (backtest pages) | Done (merged 4 Nov 2026) | `g1-dashboard-data` |
| T1 | Faster snapshot golden test (same coverage) | Done (merged 5 Nov 2026) | `t1-fast-snapshot-golden` |
| T2 | GitHub Actions: fast suite on every push | Done (merged 4 Nov 2026) | `t2-ci` |

Statuses: Ready → In progress (cloud) → Review (local verification) → Done (merged), or Blocked (reason given).

Some tasks run on the owner's PC instead, because they need live data, claude.ai tools or the owner's login:
- B2: daily NSE refresh
- B3: artifact dashboard
- C8: daily run schedule and first live run
- E2 data: the real dated charges table, from official sources
- D1 live: reading holdings from Kite (needs the owner's login)

Briefs of done tasks are in Git history. Their handoffs are in `docs/handoffs/`.

### Shared pieces already on `main`

- **`src/bam/agents/tools.py` (C1):** `filter_agent_tools`, `assert_readonly`.
- **`src/bam/agents/findings.py` (C2):** `FindingsStore`, `AGENTS`, `InvalidFindingError`.
- **`src/bam/agents/sources.py`:** `snapshot_source_url(run_id, pointer)`, `parse_snapshot_source_url`,
  `resolve_pointer` (RFC 6901), `canonical_value`, and `SNAPSHOT_SOURCE_NAME = "bam snapshot"`.
  - A finding taken from a snapshot cites `runs/<run_id>/snapshot.json#<pointer>`.
  - Its `value` is `canonical_value(<value at that pointer>)`.
  - C4 writes findings this way and C5 checks them this way.
  - Don't change this module. If a task needs it changed, describe that in the handoff.
- **`bam snapshot` (B1):** writes `runs/<run_id>/snapshot.json`, `SNAPSHOT.md` and `manifest.json`. The manifest's
  `outputs` list has the SHA-256 of `snapshot.json`.
- **C3–C6:** `bam_data.py` (`TOOLS`, `sourced`, `no_data`), `bam_tracker.py` (`snapshot_findings`,
  `state_change_alerts`, `record`), `verifier.py` (`verify_run`, `brief_numbers_supported`, `banned_words_in`),
  `usage.py` (`UsageLog`, `from_sdk_result`). Handoffs: `docs/handoffs/C3.md`–`C6.md`.
- **Synthetic test data:** `make_inputs` in `tests/lookahead/_lookahead_market.py`, used by
  `tests/unit/test_snapshot.py`.
  - To get a real `snapshot.json` in a test, build it with
    `bam.analytics.snapshot.build_snapshot(make_inputs(), date, "v2", "abc1234")`.
  - Write it out the way `tests/unit/test_snapshot.py` does.

---

## E1 — Realism ledger: settlement and whole shares (sensitivity only)

Read `docs/STRATEGY_RULES.md` (§1 frozen rules, §3 protected numbers, §4 known limitations 1 and 3) and
`src/bam/engine/ledger.py`. Phase E measures how much each simplification flatters the results.

**The frozen ledger and every protected number stay exactly as they are.** This task adds a *separate* ledger
that can switch effects on one at a time.

**Files:** `src/bam/engine/realism.py`, `tests/unit/test_realism.py`, `tests/golden/test_realism_golden.py`,
`docs/handoff_E1.md`. Don't edit `ledger.py`, `parking.py`, `costs.py` or `cli.py`.

**Build:**

1. **An `Effects` dataclass.** Every field is off by default.
   - **`settlement: bool`.** Sale proceeds are not all usable on the day of the sale.
     - The share usable on the sale day is `SAME_DAY_CREDIT`: 80% before 2024-10-07 and 100% from 2024-10-07
       (STRATEGY_RULES §4.1). Keep this as a dated constant table.
     - The rest becomes usable on the next session (T+1).
     - Buys that would exceed usable cash are scaled down pro rata, and the shortfall stays in cash. Record each
       shortfall.
   - **`whole_shares: bool`.** Round units down to whole shares at each buy. Leftover rupees stay in cash.
   - **`cost_fn: Callable | None`.** When given, it replaces the proportional rate: `cost_fn(side, value, date,
     symbol)` returns rupees. E2 provides one; for this task, test with simple lambdas.
2. **`run_ledger_realistic(prices, signals, actions, rate, effects=Effects(), fill="open", start=None,
   capital=INITIAL_CAPITAL) -> LedgerResult`.**
   - With `Effects()` (all off), it must give **exactly** the same `daily`, `trades`, `dividends` and `issues` as
     `ledger.run_ledger`.
   - Reuse `ledger.py`'s helpers where you can rather than copying them. If an exact match needs the loop copied,
     copy it and say so.
   - Refuse the same cases as the frozen ledger: never fill on a carried-forward price, and stop on an issue it
     can't handle.
   - Extra columns go only in a separate `effects_log` attribute or frame (shortfalls, rounding leftovers, cost per
     trade), so the four frames stay comparable.
3. **`with_and_without(prices, signals, actions, rate, fill="open", start=None) -> pd.DataFrame`.**
   - One row per variant: baseline, settlement only, whole shares only, both.
   - Columns: CAGR, max drawdown and end value, computed with `bam.analytics.metrics`, plus each variant's
     effects-log totals.
   - The row order is deterministic.

**Tests:**

- **Fast, synthetic** (`make_inputs` and hand-made price tables):
  - All-off equals `run_ledger` exactly, across fills, start dates and cost rates.
  - Settlement scaling on a two-stock example checked by hand, before and after 2024-10-07.
  - Whole-share rounding.
  - `cost_fn` is called with the right arguments.
  - No fill on missing prices.
- **Golden** (`@pytest.mark.golden`, real data; it skips in the cloud):
  - All-off equals the frozen ledger on each of the six `LEDGER_CONFIGS` in `tests/conftest.py`.
  - It prints the `with_and_without` table for the 2022–26 headline cohort.

**Done when:** the fast suite passes and the handoff gives:
- the exact Windows command for the golden test;
- what the local session must check: all-off is identical, and the numbers in the table.

---

## E2 — Equity delivery charges calculator (dated rate table)

Read `docs/STRATEGY_RULES.md` (costs, §4) and CLAUDE.md hard rules 3 and 8.

The real charges are STT, stamp duty, exchange transaction charges, the SEBI fee, GST and DP charges. Their rates
have changed over time, so they come from a **dated, sourced table**, never from memory.

**Files:** `src/bam/engine/charges.py`, `src/bam/data/charges/README.md`, `tests/unit/test_charges.py`,
`docs/handoff_E2.md`.

**Build:**

1. **The rate table format.** A CSV schema, documented in the README, with these columns: `component`,
   `side` (buy|sell|both), `basis` (value|per_order|per_scrip_sell_day), `rate`, `unit`, `effective_from`,
   `effective_to`, `source_url`, `source_name`, `checked_on`.
   - **Don't fill in real rates.** The cloud has no web access, and hard rule 3 forbids remembered numbers.
   - Ship only the schema, plus a clearly named synthetic test table under `tests/`.
   - The local session will fill `src/bam/data/charges/equity_delivery.csv` from official sources, with links and
     dates: NSE, SEBI, the stamp-duty notification and Zerodha's charges page.
2. **`load_rates(path) -> RateTable`.** It validates the file and raises a clear error if any check fails:
   - no overlapping periods for the same component and side;
   - no gaps inside the covered span;
   - every row has its sources;
   - `effective_from <= effective_to`.
3. **`charges(side, value, trade_date, rates, *, orders=1, scrips_sold=0) -> dict`.** It returns rupees per
   component plus the total.
   - GST applies to the components the table marks as GST-able. Add a `gst_on` column or rule, and document it.
   - A date outside the table's span raises an error. Never fall back to another period.
4. **`cost_fn(rates)`.** It returns a callable with E1's signature, `(side, value, date, symbol) -> rupees`.
   - DP charges are per scrip per sell day, so they depend on the other sales that day. Document how the callable
     approximates this, or what E1 would need to pass.
   - Put this in the handoff. Don't edit E1's files.

**Tests (fast):**

- Loader validation: one test per rule.
- A trade checked by hand on the synthetic table, buy and sell.
- Period boundaries: the day before, on and after a change.
- GST.
- Refusal outside the span.

**Done when:** the fast suite passes and the handoff lists what the local session must source, with the field for
each.

---

## D1 — Portfolio agent, deterministic part (synthetic holdings only)

Read ARCHITECTURE §5.1 (Portfolio: value, P&L, concentration, sectors, overlap with BAM candidates), CLAUDE.md hard
rules 1, 5 and 9, and `src/bam/agents/sources.py`, `bam_tracker.py` and `verifier.py`.

The owner's holdings are private. **No real holdings go anywhere in Git**; tests use synthetic holdings only. Live
Kite reads happen later, on the owner's PC.

**Files:**

- `src/bam/agents/portfolio.py`
- `src/bam/agents/sources.py`: extend only (see step 3)
- `src/bam/agents/verifier.py`: only to accept the new source kind
- `tests/unit/test_portfolio.py`
- `tests/unit/test_sources.py`: add tests only
- `docs/handoff_D1.md`

**Build:**

1. **`holdings_snapshot(holdings: list[dict], as_of, bam_snapshot: dict | None) -> dict`.**
   - The input has the shape of Kite `get_holdings` rows: `tradingsymbol`, `exchange`, `isin`, `quantity`,
     `average_price`, `last_price`, `close_price`, `pnl`, `day_change`. Keep the expected keys in a constant; the C1
     handoff has the tool list.
   - It returns a JSON-ready dict with:
     - per holding: value, P&L, P&L % and weight;
     - totals;
     - concentration: the largest weight, the top-5 weight and the Herfindahl index;
     - overlap: holdings that are BAM candidates or in the momentum/alpha top 10 of the given BAM snapshot;
     - caveats.
   - These fields contain no sector data. Say so in a caveat, and never guess sectors.
   - A holding with a missing or zero `last_price` gets no value. List it in caveats, and never carry a price
     forward.
2. **`write_holdings_run(run_dir, snapshot)`.**
   - It writes `holdings.json` plus a `manifest.json` with the SHA-256 of `holdings.json` in `outputs`, the same
     way `bam snapshot` does.
   - `runs/` is git-ignored. Refuse to write anywhere outside `runs/`.
3. **Sources.** Generalise `sources.py` so a finding may cite `runs/<id>/holdings.json#<pointer>` as well as
   `snapshot.json`.
   - Allow exactly these two file names.
   - Keep every existing function's behaviour and signature.
   - Add `holdings_source_url` and `HOLDINGS_SOURCE_NAME = "kite holdings snapshot"`.
   - The Verifier checks both kinds the same way: hash, pointer, value and as_of. Existing tests must still pass
     unchanged.
4. **`holdings_findings(holdings_snap, run_id) -> list[dict]`.** Findings with `agent="portfolio"`, in the C4
   style:
   - one finding each for total value, total P&L, largest weight, top-5 weight and the overlap count;
   - per-stock findings for overlap names only.
   - No buy/sell wording; use `wording.BANNED_WORDS`.

**Tests (fast, synthetic holdings):**

- The arithmetic, checked by hand on a 3-stock example.
- Concentration.
- Overlap with a `make_inputs` snapshot.
- A missing price.
- Findings verified by `verify_run`.
- A tampered `holdings.json` is rejected.
- The old snapshot-source tests pass unchanged.
- Nothing is written outside `tmp_path`.

**Done when:** the fast suite passes and the handoff says what the local session needs for a live read: a Kite login,
and the `get_holdings` call through the read-only allowlist.

---

## E3 — `bam realism` command, slippage and capacity flags

Read `docs/handoffs/E1.md`, `docs/handoffs/E2.md`, `src/bam/engine/realism.py`, `src/bam/engine/charges.py` and
`src/bam/cli.py` (`run`, `snapshot`). E1 measured settlement and whole shares. This task makes the measurement a
reproducible run, and adds two more effects.

**The frozen baseline stays untouched.**

**Files:** `src/bam/engine/realism.py` (extend only; keep every existing behaviour and test),
`src/bam/cli.py` (add the `realism` subcommand only), `tests/unit/test_realism.py` (add tests only),
`tests/unit/test_realism_cli.py`, `tests/golden/test_realism_golden.py` (add tests only), `docs/handoff_E3.md`.

**Build:**

1. **Slippage.** Add `Effects.slippage_bps: float = 0.0`. Buys fill at `open × (1 + bps/10⁴)` and sells at
   `open × (1 − bps/10⁴)`. Use close instead of open when `fill="close"`. 0 must equal E1 exactly. Record the
   slippage in rupees in `effects_log`.
2. **Capacity flag.** Add `Effects.max_volume_share: float | None = None`.
   - When it is set, flag every trade whose units exceed `max_volume_share ×` that day's volume (from
     `prices.volume`).
   - **Flag only.** Never change the fill. The flags go to `effects_log` with symbol, date, units and volume.
   - Missing or zero volume is already a refusal in the frozen ledger; keep it that way.
3. **Charges.** `with_and_without` takes an optional `rates` (an E2 `RateTable`). When it is given, add the
   variants "real charges" and "all effects" using `charges.cost_fn(rates)`. Without it, those rows are left out
   and the table says so in a caveat. **Never use a made-up rate table outside the tests.**
4. **`bam realism [--start 2022-01-01] [--fill open] [--slippage-bps N ...] [--max-volume-share X] [--rates PATH]
   [--run-id NAME]`.** It writes `runs/<run_id>/`:
   - `realism.csv`: the `with_and_without` table, with the slippage values given as separate rows;
   - `REALISM.md`: the table, what each effect is, and the caveats, ending with the disclaimer;
   - `manifest.json`: the same input-hash checks against `docs/DATA_MANIFEST.md` as `bam run`, plus the git state,
     the effects and the rates file's SHA-256.

   Refuse an existing folder and any input-hash mismatch, before writing anything. Default data version: v2.

**Tests:**

- Fast, synthetic:
  - slippage 0 equals E1, and a non-zero value is checked by hand;
  - capacity flags with no change to the fills;
  - the `rates` rows present or absent;
  - the CLI's folder contents, an existing-folder refusal and argument parsing, with the inputs mocked the way
    `tests/unit/test_snapshot.py` does.
- Golden (it skips in the cloud): `bam realism --run-id <tmp>` on real data, where the baseline row equals the
  protected 28.82% / −22.75% / ₹33,90,302.50 (STRATEGY_RULES §3).

**Done when:** the fast suite passes and the handoff gives the exact Windows commands, including one with
`--slippage-bps 5 10 25 --max-volume-share 0.05`.

---

## G1 — Dashboard v2 data builder (backtest pages)

Read `docs/ARCHITECTURE.md` §4 (result formats), `docs/TASKS.md` Phase G, `src/bam/cli.py` (`run`, `snapshot`,
`agents`), and `docs/handoffs/C7.md`.

The dashboard itself is a claude.ai artifact that the local session publishes. **This task builds only the data it
reads:** one deterministic JSON file built from existing run folders. No HTML, no network, and no new numbers: every
value is copied from a run output, with its source.

**Files:** `src/bam/report/dashboard_data.py`, `tests/unit/test_dashboard_data.py`, `docs/handoff_G1.md`.

**Build:**

1. **`build_dashboard_data(root=ROOT, bam_run_id=None, snapshot_run_id=None, agents_run_id=None) -> dict`.** Each
   `None` means the latest run of that kind.
   - Kinds are told apart by `manifest.json` `kind` or `command`, never by folder name alone. Check how each command
     writes its manifest.
   - Every input file is hash-checked against its manifest's `outputs`. A mismatch leaves that section out, with a
     caveat; it is never silently included.
2. **Sections:**
   - `overview`: the protected headline numbers from `bam run`'s `result.json`, with their pointers.
   - `nav`: the daily NAV series for the headline cohort.
   - `cash_intervals`: entry and re-entry dates, each interval's parking return.
   - `runs`: run id, kind, as_of or date range, git commit, data version.
   - `today`: from the latest snapshot. Breadth, its six components, gate, state, next review, candidates.
   - `brief`: from the latest agents run. Brief text, status, findings counts and usage totals. A blocked brief shows
     as blocked, with its problems.

   Every number is accompanied by `source` (`runs/<id>/<file>#<pointer>`) and `as_of`.
3. **`write_dashboard_data(path, data)`** writes sorted-key JSON. It refuses to overwrite unless `overwrite=True`, and
   refuses to write outside `runs/`.
4. **The disclaimer is the last field.**

**Tests (fast, synthetic):**

- Build fake run folders in `tmp_path` that copy the real manifest and result shapes. Read the code to get them
  right.
- Latest-run selection.
- A hash mismatch drops the section and adds a caveat.
- A missing kind gives an empty section and a caveat.
- Every number has a source and an as_of.
- The output is deterministic.
- Nothing outside the output file is written.

**Done when:** the fast suite passes and the handoff shows the JSON's shape plus the exact local command to build it
from the real `runs/`.

---

## T1 — Faster snapshot golden test (same coverage)

`tests/golden/test_snapshot_golden.py` takes about 46 minutes on the owner's PC (8 tests, 259 reviews × v1/v2), so
it's rarely run. Make it fast **without weakening it**: every review date must still be checked in both data versions,
against `build_signals_from_store`.

**Files:** `tests/golden/test_snapshot_golden.py`, `src/bam/analytics/snapshot.py` (add helpers only;
`build_snapshot`'s output must not change for any input), `tests/unit/test_snapshot.py` (add tests only),
`docs/handoff_T1.md`.

**Approach (your choice; explain it):**

- Profile where the time goes, using the synthetic market, and report it.
- A likely route: compute the frozen indicator frames once per data version on the full inputs, then cut them per
  date.
  - That is only valid where the indicators are causal. A10 proved they are for the real data, but **a snapshot built
    from cut inputs is still the reference.**
  - So:
    - add a fast path such as `build_snapshots(inputs, dates, …)`;
    - add a unit test showing it equals `build_snapshot` for every date of the synthetic market, including planted
      future data;
    - keep a sample of real dates, at least 12, going through the slow `build_snapshot` in the golden test.
- Target: under 5 minutes locally. The cloud can only time the synthetic market, so say what you expect on real data.

**Done when:** the fast suite passes. The handoff gives the Windows command and the before/after timing on synthetic
data. The local session will time it on real data.

---

## T2 — GitHub Actions: run the fast suite on every push

There is no CI. Add a workflow that runs the fast suite on pushes to any branch and on pull requests to `main`.

**Files:** `.github/workflows/tests.yml`, `docs/handoff_T2.md`.

**Build:**

1. **Runner and Python:** `ubuntu-latest`, Python 3.12. `pip install -r requirements.txt`. Use the pip cache keyed
   on `requirements.txt`.
2. **Command:** `python -m pytest -p no:cacheprovider -m "not golden" -q`.
   - `tests/conftest.py` already creates `runs/`.
   - Golden tests skip without `data/raw/legacy`, which is not in Git and must never be uploaded.
3. **Permissions and secrets:** `permissions: contents: read`. No secrets. No Kite, no API keys, no network steps
   beyond pip.
4. **Supply chain:** pin the actions to full commit SHAs, with the version in a comment.
5. **Cancellation:** cancel superseded runs on the same branch.

**Checks:** run the same command locally in the cloud session. The workflow itself only runs once the branch is
pushed, so report the result of that first run if you can see it.

**Done when:** the branch's first workflow run is green, or the handoff says why it couldn't be observed.
