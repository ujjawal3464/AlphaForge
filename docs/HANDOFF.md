# Handoff log

Newest entry first. Each entry: what changed, what was checked, what remains.

---

## 5 Nov 2026 — T1 verified and merged: snapshot golden test from 46 min to under 2 min

Cloud branch `t1-fast-snapshot-golden` (`91b0d6e`) merged into `main`. The full handoff, with the approach and the profile, is in `docs/handoffs/T1.md`.

### What it added

- **`snapshot.build_snapshots(inputs, dates)`:**
  - Computes the frozen indicator frames once, then reads each date from them.
  - Exact by design: one split-adjusted column per split epoch, causal per-column formulas, and review dates read from the full calendar.
- **`build_snapshot` is unchanged.** Checked here: `main`'s file is an exact prefix of the merged file, apart from one added import name.
- **The golden test:**
  - Uses the fast path for all 259 review dates per version.
  - New check: 12 review dates per version also go through the slow `build_snapshot`, and their JSON must be byte-identical.
- **Unit tests:**
  - The fast path equals the slow path on every synthetic session.
  - Planted future data has no effect.
  - Split epochs, refusals and member gaps are covered.

### What was checked (owner's PC, real data)

| Check | Result |
|---|---|
| `tests/golden/test_snapshot_golden.py` | **10 passed in 1 min 50 s** (before: about 46 min). v1 and v2: 259 reviews checked, 0 differ; slow reference 12 of 12 identical |
| Slowest steps | frames setup 28.8 s (v2) and 28.1 s (v1); slow-reference sample 26.5 s per version |
| Fast suite on the merged tree | 1,143 passed, 1 skipped (Windows symlink), 1 xfail (known), in 2 min 43 s |

### Owner decisions open (from T1)

1. The every-session unit test calls the slow path 760 times. It adds about 1 to 2 minutes to the fast suite and to CI. Keep it, or thin it to every third session plus every review, split and gap date? Default: keep.
2. Remove the duplicated caveat and output code by having `build_snapshot` call `_snapshot_dict`? Default: not now.
3. Use `build_snapshots` in the `bam snapshot` CLI for date ranges? Default: later, if needed.

---

## 4 Nov 2026 — B3 / G1 page: BAM Dashboard published as a private claude.ai artifact

The page is at https://claude.ai/artifact/Es9jToSUZWA4XhT3DqBRAg. It is private: only the owner can open it until they share it from the page's Share menu. It uses the claude.ai Dashboard artifact type.

### What changed

- `dashboard/export_tables.py`:
  - Splits the G1 file (`runs/dashboard/dashboard_v2_2026-11-04.json`) into 12 CSV tables.
  - Values are copied, never computed or rounded. Each row keeps its `runs/<id>/<file>#<pointer>` source.
  - The tables are `headline`, `annual`, `nav`, `parking`, `cash_intervals`, `today`, `breadth_tests`, `candidates`, `caveats`, `brief`, `agents_run` and `runs`.
  - Usage: `python dashboard/export_tables.py <G1 json> <new folder>`. It refuses to write into a folder that already exists.
  - This run wrote to `runs/dashboard/artifact_tables_2026-11-04/`, which is not in Git.
- `dashboard/bam_dashboard_page.html`:
  - The page source as stored in the artifact.
  - It holds no numbers: every figure is drawn from a table, and the Sources panel names the table.
- The 12 CSVs were uploaded to the artifact as fixed files.
- No holdings or other private data is on the page.

### What the page shows

| Section | What it shows |
|---|---|
| Header | State at the latest close (30 Oct 2026), and breadth against the gate |
| Today | State, gate if reviewed at this close, last review, next review (unknown); the six breadth tests against the gate; the names on both top lists, marked "not a suggestion to buy" |
| Backtest 2022–26 | Net and gross CAGR, max drawdown, end value, time in cash; daily value with cash bands shaded; net return by year |
| Where cash was parked | The 16 parking choices (2022–26) and 4 (2016–20) as fixed side-by-side alternatives, labelled as not a rule (no hindsight); each of the 13 cash intervals by single asset |
| Agents' brief | The first live Opus run: brief check, 24 verified findings, cost $0.0743, and the sentences. A note says the brief predates the stricter citation check. |
| Caveats, runs | The snapshot's 7 caveats; every run found, and which ones were selected |
| Footer | The standard disclaimer |

### What was checked

| Check | Result |
|---|---|
| Exported values against STRATEGY_RULES §3 | Copied unchanged from G1, which was already checked: 28.82% net, 31.63% gross, −22.75% drawdown, ₹33,90,302.50, 116 / 44 / 13 / 446 of 1,197 |
| The dashboard type's own page check | **Did not finish.** It showed "checking" on 4 reads, then no result on the 5th (the type allows 5 reads). The page has not been viewed in a browser. |

### Not done

- The owner should open the page once and report anything that's broken.
- Refreshing the data is manual for now:
  1. Re-run G1.
  2. Run `export_tables.py` into a new folder.
  3. Upload the CSVs and update each table's file link.
- C8, the daily schedule, should automate these steps.

---

## 4 Nov 2026 — T2 CI verified and merged: fast suite on every push

Cloud branch `t2-ci` (`7c509fe`) merged into `main`. The full handoff is in `docs/handoffs/T2.md`. The branch added only `.github/workflows/tests.yml` and its handoff.

### The workflow (`.github/workflows/tests.yml`)

| Setting | Value |
|---|---|
| Triggers | push to any branch; pull requests to `main` |
| Runner | `ubuntu-latest`, Python 3.12 |
| Install | pip cache keyed on `requirements.txt` |
| Command | `python -m pytest -p no:cacheprovider -m "not golden" -q` |
| Permissions | `contents: read`; checkout with `persist-credentials: false` |
| Secrets, Kite, API keys | none |
| Action versions | pinned to full commit SHAs (checkout v7.0.1, setup-python v7.1.0) |
| Superseded runs | cancelled |
| Time limit | 30 minutes |

Golden tests skip because `data/raw/legacy` is not in Git and is never uploaded.

### What was checked

| Check | Result |
|---|---|
| Review: secrets, data uploads, write permissions, network steps other than pip | none |
| First run on the branch, reported by the cloud session | run 41936202957 on `5e00732`: `success`, 1 min 32 s |
| Action SHAs | they resolved and ran on GitHub. Not checked against the release tags from this PC, because `gh` is not installed. |

### Owner decisions open

- Should Dependabot keep the pinned action SHAs up to date?
- Should `main` require this check (branch protection, a GitHub setting)?

---

## 4 Nov 2026 — G1 dashboard data builder verified and merged

Cloud branch `g1-dashboard-data` (`c34b035`) merged into `main`. The full handoff is in `docs/handoffs/G1.md`.

### What it added

- `src/bam/report/dashboard_data.py`:
  - `build_dashboard_data(root, bam_run_id=None, snapshot_run_id=None, agents_run_id=None)` builds these sections: `overview`, `nav`, `cash_intervals`, `runs`, `today` and `brief`.
  - Every value is copied from a run output. Each carries a `source` (`runs/<id>/<file>#<pointer>`) and an `as_of`.
  - Every file it reads is first checked against its manifest's SHA-256. A file that fails leaves its section out, with a caveat.
  - `write_dashboard_data` writes only under `runs/` and never overwrites unless asked.
  - It also runs as a script: `python src/bam/report/dashboard_data.py --out runs/dashboard/<name>.json`.

### Changes made locally

1. **How "latest" is chosen.**
   - The first build on real data picked the wrong runs:
     - `pytest_bam_run_…`: a data-v1 run left behind by the golden test fixture.
     - `agents_…231823Z`: a dry run, whose brief is written by code, not the model.
   - New `default_eligible`: when no run id is given, "latest" now skips any `bam run` not on the default data version (`store.DATA_VERSION`, v2) and any agents run with `dry_run: true`.
   - An explicit run id can still name either.
   - If no run is eligible, the latest run of any type is used, with a caveat.
   - Tests:
     - The test fixture now adds one non-dry agents run, made by a stand-in client with no API call.
     - New test: a newer dry run and a newer v1 run are both skipped, and an explicit run id still works.
2. **`test_passed_brief` failed on Windows only.** `brief.md` has CRLF line endings on Windows, and `read_text` changed them, so the test now compares the exact bytes.

### What was checked (owner's PC)

| Check | Result |
|---|---|
| `tests/unit/test_dashboard_data.py` | 22 passed |
| Fast suite on the merged tree | see the commit; 1,137 tests including these |
| Real build: `runs/dashboard/dashboard_v2_2026-11-04.json` | Selected `bam_run_v2_20261103`, `snapshot_2026-10-30_check` and `agents_2026-10-30_20261103T213459Z` (the live Opus run). No caveats. |
| Numbers against STRATEGY_RULES §3 | net CAGR 28.82%, gross 31.63%, max drawdown −22.75%, end value ₹33,90,302.50, 116 reviews, 44 cash reviews, 13 cash intervals, 446 of 1,197 sessions in cash: all equal |

### Not done

- The dashboard v2 artifact page itself: this is local work with the claude.ai artifact tools.
- G1's open questions:
  - NAV source: the parking study's `daily_NAV.csv`, or the ledger file?
  - Should agents "latest" be ordered by the snapshot's `as_of`?
  - A `bam dashboard-data` subcommand.

---

## 4 Nov 2026 — E3 verified and merged: `bam realism`, slippage, capacity flags

Cloud branch `e3-realism-cli` (`91d7e9e`) merged into `main` without conflicts. The full handoff is in `docs/handoffs/E3.md`.

- `realism.py` was extended: 22 existing lines were reworked, but no existing test changed.
- `cli.py` gained only the `realism` subcommand.
- No frozen engine file changed.

### What it added

- **`Effects.slippage_bps`:**
  - Buys fill at the execution price × (1 + bps/10⁴), sells at × (1 − bps/10⁴).
  - Holdings are still valued at the unslipped close.
- **`Effects.max_volume_share`:**
  - Flags only. A trade is flagged when its units exceed that share of the day's volume.
  - Fills never change.
- **`with_and_without`:**
  - New rows: `slippage_<N>bps`.
  - With a rates table, also `real_charges` and `all_effects`. Without one, those rows are left out, with a caveat.
- **`bam realism [--start] [--fill] [--slippage-bps N …] [--max-volume-share X] [--rates PATH] [--run-id]`:**
  - Writes `realism.csv`, `REALISM.md` (ends with the disclaimer) and `manifest.json` (input hashes checked against `docs/DATA_MANIFEST.md`).
  - Refuses before writing anything if the folder already exists or an input hash differs.

### What was checked (owner's PC)

| Check | Result |
|---|---|
| Fast suite on the merged tree | 1,115 passed, 1 skipped (Windows symlink), 1 xfail (known) |
| Golden, real data: `tests/golden/test_realism_golden.py` | 15 passed. All effects off still equals the frozen ledger, and the `bam realism` baseline equals the protected numbers. |
| `bam realism --slippage-bps 5 10 25 --max-volume-share 0.05 --run-id realism_e3_check_20261104` | Written. The E1 rows are identical to the E1 check. The table is below. |

### With and without: BAM + cash 2022–26, open fill, 0.175% stock cost a side, pre-tax

| Variant | CAGR | Change | Max drawdown | End value | Slippage paid |
|---|---|---|---|---|---|
| Baseline (frozen rules) | 28.82% | — | −22.75% | ₹33,90,302 | — |
| Settlement | 27.75% | −1.07 pt | −22.75% | ₹32,56,298 | — |
| Whole shares | 28.75% | −0.06 pt | −22.68% | ₹33,82,237 | — |
| Settlement + whole shares | 27.65% | −1.17 pt | −22.68% | ₹32,44,972 | — |
| Slippage 5 bps | 28.02% | −0.79 pt | −23.00% | ₹32,90,829 | ₹67,519 |
| Slippage 10 bps | 27.24% | −1.58 pt | −23.24% | ₹31,94,273 | ₹1,32,641 |
| Slippage 25 bps | 24.90% | −3.92 pt | −23.97% | ₹29,21,265 | ₹3,14,371 |

How to read it:
- **Capacity:** no trade exceeded 5% of that day's volume. That is expected at ₹10 lakh.
- **Slippage:** each 5 bps of slippage costs about 0.8 points a year over 546 trades. The real size of the slippage is unknown; these values are sensitivities, not estimates.
- **Real charges:** those rows are not in the table yet. They wait for the sourced rate table (E2).

---

## 4 Nov 2026 — E1 realism ledger verified and merged (settlement, whole shares)

Cloud branch `e1-realism-ledger` (`f02c23e`) merged into `main` without conflicts. The full handoff is in `docs/handoffs/E1.md`.

**No frozen file changed:** `ledger.py`, `parking.py`, `costs.py`, `cli.py`, the rules, the protected numbers and the existing tests are all untouched.

### What it added

- `src/bam/engine/realism.py`:
  - An `Effects` dataclass: `settlement`, `whole_shares` and `cost_fn`, all off by default.
  - `run_ledger_realistic`: with every effect off it equals `ledger.run_ledger`. Extra detail goes to an `effects_log`.
  - `with_and_without`.
- Settlement uses `SAME_DAY_CREDIT`: 80% of the sale value is usable on the sale day before 2024-10-07, and 100% from then on (STRATEGY_RULES §4.1). The rest is usable at T+1. Buys that need cash not yet usable are scaled down pro rata.
- Whole shares rounds units down, and leftover rupees stay in cash.

### What was checked (owner's PC)

| Check | Result |
|---|---|
| Fast suite on the merged tree | 1,068 passed, 1 skipped (Windows symlink), 1 xfail (known) |
| Golden, real data: `tests/golden/test_realism_golden.py` | **13 passed.** With all effects off, the result equals the frozen ledger on all six `LEDGER_CONFIGS`. Log: `runs/e1_check/golden.txt` |
| Baseline row against the protected numbers (STRATEGY_RULES §3, BAM + cash 2022–26) | Exact match: CAGR 28.82%, max drawdown −22.75%, end value ₹33,90,302.50 |

### With and without each effect: BAM + cash 2022–26, open fill, 0.175% stock cost a side, pre-tax

| Variant | CAGR | Change | Max drawdown | End value | Trades | Days with a cash shortfall |
|---|---|---|---|---|---|---|
| Baseline (frozen rules) | 28.82% | — | −22.75% | ₹33,90,302 | 546 | 0 |
| Settlement only | 27.75% | **−1.07 pt** | −22.75% | ₹32,56,298 | 546 | 40 |
| Whole shares only | 28.75% | −0.06 pt | −22.68% | ₹33,82,237 | 542 | 0 |
| Both | 27.65% | **−1.17 pt** | −22.68% | ₹32,44,972 | 543 | 40 |

How to read it:
- **Settlement is the larger effect, about 1.1 points a year.** On 40 rebalance days, part of the sale value was not yet usable, so that part of the new buys waited a day.
- **Whole shares costs very little.** The ₹10 lakh start leaves small rounding cash.
- These variants are sensitivities. **The frozen baseline is unchanged.**

### Not checked or not done

- Settlement before 7 Oct 2024 assumes 80% same-day credit for the whole period. The date and both percentages come from STRATEGY_RULES §4.1, but no source link is attached yet (E1 open question 3).
- `cost_fn` is not yet fed the real charges: the E2 rate table hasn't been sourced.
- There is no `bam realism` CLI command and no report file yet.

### Owner decisions open (E1)

- With whole shares, a partial sale rounds the remaining position down. Should the sale quantity be rounded instead?
- Is the 80% credit applied to the gross sale value or to net proceeds? The difference is 0.035% of the sale value.
- Should `SAME_DAY_CREDIT` carry a source link?
- Add a `bam realism` command?
- DP charges: should E2's charges function receive each day's sales together (a day-level hook), or keep track of them itself?

---

## 4 Nov 2026 — E2 (charges calculator) and D1 (Portfolio agent, deterministic) verified and merged

Two cloud branches were merged into `main` without conflicts: `e2-charges` (`a9bbaa2`) and `d1-portfolio` (`3d5c670`). The full handoffs are in `docs/handoffs/E2.md` and `docs/handoffs/D1.md`. E1 (realism ledger) is still running in the cloud.

### What they added

- **E2:**
  - `src/bam/engine/charges.py`:
    - `load_rates`: validates the table; no overlapping periods, no gaps, sources present.
    - `charges(side, value, date, rates, …)`: rupees per component, then GST, then the total. A date outside the table raises an error.
    - `cost_fn(rates)`: E1's signature, stateless. DP is charged once per sell call, which is exact for the frozen ledger's one-trade-per-symbol pattern.
  - `src/bam/data/charges/README.md`: the CSV schema.
  - **No real rates are in the repo.** The tests use a table labelled SYNTHETIC.
- **D1:**
  - `src/bam/agents/portfolio.py`:
    - `holdings_snapshot`: from Kite `get_holdings`-shaped rows, gives value, P&L, weights, concentration (largest weight, top-5 weight, Herfindahl) and overlap with BAM candidates and top-10 lists. A missing price gets no value and a caveat. Sectors aren't available and aren't guessed.
    - `write_holdings_run`: writes `holdings.json` plus a hashed manifest, only under `runs/`.
    - `holdings_findings`: findings with `agent="portfolio"`.
  - `sources.py` gains `holdings_source_url` and `parse_run_source_url`. Only `snapshot.json` and `holdings.json` may be cited.
  - `verifier.py` now checks holdings findings the same way as snapshot findings.
  - Tests use synthetic holdings only.

### What was checked (owner's PC)

| Check | Result |
|---|---|
| File scope | Each branch touched only its listed files |
| E2 real-rate check | No rate-like numbers in `charges.py`, and no charges CSV in the tree. The only table is the synthetic test one. |
| D1 effect on existing tests | `test_sources.py` and `test_verifier.py`: 0 lines removed or changed. Only additions. |
| Fast suite on the merged tree | 1,034 passed, 1 skipped (Windows symlink), 1 xfail (known) |
| Real snapshot pipeline after D1's Verifier change | Dry run on `snapshot_2026-10-30_check`, scratch database: 24 verified, 0 pending, 0 rejected; brief passed |

### Still to do on the owner's PC

- **E2 data:** fill `src/bam/data/charges/equity_delivery.csv` from official sources (NSE, SEBI, the stamp-duty notification, Zerodha's charges page), each row with its link and checked date, covering 2016 to today.
- **D1 live:** a Kite login, then one read-only `get_holdings` call through the allowlist, then `holdings_snapshot` and `write_holdings_run`, then verify. The holdings stay in the ignored `runs/` folder.

### Owner decisions open

- **E2:**
  - Strict end date, or a blank meaning "current"?
  - Model contract-note rounding?
  - Is one DP charge per sell call acceptable?
  - A separate table for ETF parking trades? Their STT differs.
- **D1:**
  - Should T+1 quantity count towards value?
  - Exact-symbol overlap, or an ISIN map?
  - Is ₹1 the right P&L-mismatch tolerance?
  - Record the git state in the holdings manifest?
  - A dated, sourced sector map, so the sector item can be done.

---

## 4 Nov 2026 — Brief gate: every claim cited, no invented alerts, one disclaimer

Fixes the three gaps found in the first live run (entry below).

### What changed

- `verifier.py`:
  - New `brief_claims_cited(brief_text, store, run_id)`. It flags:
    - a sentence with no number and no `[F<id>]`: "states something with no [F<id>] citation";
    - a sentence that starts with the word "alert" but cites no verified finding of the run whose claim starts `Alert:`. Only the BAM Tracker makes alerts.
  - New `strip_disclaimer(text)`.
  - `brief_numbers_supported` is unchanged.
- `orchestrator.py`:
  - The model's reply goes through `strip_disclaimer` before the gate and the template, so `brief.md` has the disclaimer once.
  - `check_brief` adds `brief_claims_cited`.
  - The brief prompt now says:
    - every sentence cites its findings, with or without numbers;
    - "Alert" only reports a finding whose claim starts "Alert:";
    - leave out the closing disclaimer the system prompt mentions.
- Tests:
  - `tests/unit/test_orchestrator.py`: the fake "good" brief now cites both sentences and ends with the model's own disclaimer. Two new blocked cases: an uncited claim and an invented alert. New test: the disclaimer appears once.
  - `tests/unit/test_verifier.py`: 4 new tests.

### What was checked

| Check | Result |
|---|---|
| Yesterday's live brief (`runs/agents_2026-10-30_20261103T213459Z`) through the new `check_brief` | Blocked, with exactly the gaps found by hand: sentences 3, 4, 6 and 7 uncited; sentence 7 an invented alert |
| `tests/unit/test_orchestrator.py` + `tests/unit/test_verifier.py` | 72 passed |
| Fast suite | 923 passed, 1 skipped (Windows symlink), 1 xfail (known) |

### Not checked

- No new live run was made, so the new prompt has not been tried on the model. The next live run (owner's go-ahead, about $0.07) will show whether it passes first time or needs the retry.

---

## 3 Nov 2026 — C7 verified and merged: Agent SDK wiring and dry-run orchestrator

Cloud branch `c7-agent-sdk` (`4922637`) merged into `main` without conflicts. Full handoff: `docs/handoffs/C7.md` (prompts, models, tool lists, live-client options).

### What C7 added

- `wording.py`: one banned-word list, now imported by `bam_tracker.py` and `verifier.py` (their only change).
- `roster.py`: one spec per agent, with model ids in one place. Only the Orchestrator, BAM Tracker and Verifier are enabled. No spec has a Kite tool, and every tool list passes `assert_readonly`.
- `mcp_bam_data.py`: the C3 tools as an in-process `bam-data` MCP server. The SDK is imported only when a live call is made.
- `orchestrator.py`, `run_daily`:
  - The BAM Tracker and Verifier steps are deterministic Python.
  - The Orchestrator writes the brief, the only LLM call.
  - The brief is checked for cited numbers and banned words, with one retry. If it still fails, it is blocked, and `brief_blocked.md` is written instead.
  - Writes `runs/agents_<as_of>_<time>/`.
- Live client options:
  - no built-in tools
  - only the `bam-data` server, with `strict_mcp_config` (the owner's Kite connector is not loaded)
  - `permission_mode="dontAsk"`
  - forbidden Kite names disallowed
  - `assert_readonly` before every call
- `bam agents run --snapshot-run-id ID [--dry-run]`.
- `requirements.txt`: `claude-agent-sdk==0.2.172`.

### What was checked (owner's PC)

| Check | Result |
|---|---|
| Fast suite on the merged tree | 912 passed, 5 skipped, 1 xfail (known) |
| Skips | 4 SDK-dependent tests (one in `test_orchestrator.py`, three in `tests/safety/test_agent_tools.py`), because `claude-agent-sdk` is **not installed** in `.venv` yet. The fifth is C3's Windows symlink test. |
| Dry run on real data: `run_daily("snapshot_2026-10-30_check", dry_run=True)`, scratch database | `completed`. 24 findings: 24 verified, 0 pending, 0 rejected. Brief passed on attempt 1. Previous snapshot `snapshot_2026-10-15_check`, trading calendar 3,175 sessions (hash recorded). Brief numbers match the snapshot (breadth 29.90%, cash, 199 eligible). Output folder `runs/agents_2026-10-30_20261103T205239Z`. |

### SDK installed (owner approved, 3 Nov 2026)

- `pip install claude-agent-sdk==0.2.172` into `.venv`. It pulled in these direct dependencies: anyio==4.16.0, jsonschema==4.26.0, mcp==2.3.0, sniffio==1.3.1. They are not pinned in `requirements.txt`; only the SDK is.
- The 4 previously skipped tests now pass: C7 tests 66 passed. The fast suite: 916 passed, 1 skipped (Windows symlink), 1 xfail (known).

### First live run (owner approved, 3 Nov 2026)

`bam agents run --snapshot-run-id snapshot_2026-10-30_check` wrote `runs/agents_2026-10-30_20261103T213459Z` and exited 0.

| Item | Result |
|---|---|
| Run status | `completed`; the brief passed on attempt 1 |
| Findings | 24 verified, 0 pending, 0 rejected |
| Model | `claude-opus-5-5`; SDK 0.2.172 recorded in the manifest |
| Usage (as reported by the SDK) | 1 call, 1 turn; 2 input, 6,189 cache-creation and 1,240 output tokens; **cost_usd 0.07432** |
| Brief numbers | All correct against the snapshot: breadth 30% [F1]; −20 pp from the gate [F8]; strongest test 39% [F4] (close > SMA20, 39.20%); weakest 22% [F6] (close > SMA100, 21.61%); LAURUSLABS ranks 1 on both lists [F17][F18] |

Gaps the gate did not catch (follow-up):

1. **Sentences without numbers need no citation.** Two factual sentences have none:
   - "BAM has been in cash since the 2026-10-15 review…"
   - "APARINDS, LAURUSLABS, MCX, MOTHERSON and PAYTM appear in both the momentum and alpha top lists"

   Both are true (findings F10 and F14), but the brief doesn't cite them.
2. **The model wrote its own "Alert:" sentence.** It said: "Alert: these findings stop at 2026-10-30…". This isn't a BAM Tracker alert, but it looks like one.
3. **The disclaimer appears twice in `brief.md`:** once from the model, once from the template.
4. **Wording.** "−20 pp from the gate" would read better as "20.10 points below the gate". This needs the C5 sign/magnitude decision.

### Owner decisions open (C7)

- Should a blocked brief count as a `completed` run?
- Error rows with zero tokens when the SDK reported no usage.
- Should dry runs write to `data/findings.db`? (Add `--db-path`?)
- Should blocked drafts be kept?
- Should the Orchestrator have tools for writing the brief?
- The BAM Tracker and Verifier model ids are recorded but not used, since both run as Python.

---

## 3 Nov 2026 — C3–C6 verified and merged (bam-data tools, BAM Tracker, Verifier, usage log)

Four cloud sessions ran in parallel from `docs/CLOUD_TASKS.md`. Each touched only its own three files. All four were merged into `main` without conflicts:
- `c3-bam-data-tools` (`eae984a`)
- `c4-bam-tracker` (`50e32bf`)
- `c5-verifier` (`0399291`)
- `c6-usage-log` (`0f57f7a`)

The full handoffs are in `docs/handoffs/C3.md` to `C6.md`.

### What changed in this merge (local session)

- **`tests/unit/test_verifier.py::test_fixture_folders_are_real_snapshots`** failed on Windows only.
  - The test expected the manifest's `outputs` in Linux order. `bam snapshot` lists them in `sorted(Path)` order, which ignores case on Windows.
  - The test now compares the names without regard to order. The Verifier and `bam_data` look files up by name, so the code needed no change.

### What was checked (owner's PC, Python 3.12.10)

| Check | Result |
|---|---|
| Fast suite on the merged tree | 849 passed, 1 skipped, 1 xfail (known) after the fix above. The skip is a C3 symlink test, which needs extra rights on Windows. |
| Agent tests: C1–C6 plus `tests/safety` | 644 passed |
| **Real-data end to end:** two real snapshots (`snapshot_2026-10-15_check` and `snapshot_2026-10-30_check`) through `bam_data`, then BAM Tracker `record`, then `verify_run`, then `brief_numbers_supported`, using a scratch database | See the rows below |
| `bam_data` tools on real snapshots | `list_snapshots` lists both, with no caveats. `get_bam_status()` picks 2026-10-30, and its hash check passes. `get_snapshot_value(.../breadth/value)` returns `0.29564489112227804` exactly. |
| BAM Tracker findings | 48 findings recorded. No alerts, which is correct: state cash both days, the same 5 candidates, and the next review unknown. |
| Verifier on those findings | `verify_run`: 48 verified, 0 rejected. A second run changed nothing. |
| Brief check | Passes a correct sentence (`29.56% … [F1]`). Flags a wrong number (`31.00%`) and an uncited one (`45%`). |
| Side effects | `git status` showed no change under `runs/` or `data/` |

### Owner decisions still open (18; none blocks C7)

Defaults stay as built unless the owner says otherwise.

**C3:**
- Should `get_findings` accept a `db_path`, or should the path be fixed?
- Should the envelope's `as_of` be the run's start?
- Should a manifest whose `as_of` differs from the snapshot's be refused?
- Should `list_snapshots` hash-check every folder?

**C4:**
- `ALERT_SESSIONS = 2`: is 2 right?
- How should the trading calendar be passed in for "review soon"?
- Should holdings at the close get their own finding?
- Should candidates' scores be findings, as well as their ranks?

**C5:**
- The banned-word list is duplicated. C7 makes it one shared list.
- Should inflections such as "buying" and "exits" be caught?
- Sign or magnitude: should "20.44 points below the gate" match the finding's value of `-20.44…`?
- Which rule constants are exempt from citation?
- Should `[F1, F2]` count as a citation?

**C6:**
- Should a usage row need an existing findings run?
- Error-row strictness.
- Timestamps in microseconds or seconds?
- `usage.py` imports `findings._Txn`, a private helper; make it public?
- Label the cost "cost reported by the SDK".

### What remains

- C7: Agent SDK wiring and a dry-run orchestrator (cloud).
- C8: daily schedule and the first live run (owner's PC).

---

## 3 Nov 2026 — B1, C1, C2 verified and merged; `main` test fix

Three cloud branches were verified on the owner's PC and merged into `main`: `b1-snapshot` (`66327a9`), `c1-readonly-allowlist` (`bda6511`) and `c2-findings-store` (`d378e2e`). They merged without conflicts and each touched only the files its task listed. The full cloud handoffs for C1 and C2 are in `docs/handoffs/C1.md` and `docs/handoffs/C2.md`; B1's is the entry below.

### What changed in this merge (local session)

- **Fixed a broken fast test on `main`.** Both cloud sessions reported that `tests/golden/test_golden.py::test_protected_facts_match_runner` failed on `main`. The cause was commit `902dafd`: it added the v2 early-period line to `STRATEGY_RULES.md` §3, and the test's regex then read the v2 and v1 numbers together. The test now splits the line at "Legacy (v1):" and checks the v1 part against `legacy_repro.PROTECTED_EARLY` and the v2 part against `cli.PROTECTED_EARLY_BY_VERSION["v2"]`. No protected number changed. This failure was missed when v2 was committed.
- **Fresh clones.** `tests/conftest.py` now creates `runs/`, which `--basetemp` needs. Before this, 17 `tmp_path` tests errored in a fresh clone (cloud sessions, CI).
- Cloud handoff files now live in `docs/handoffs/<ID>.md`.

### What was checked (owner's PC, Python 3.12.10)

| Check | Result |
|---|---|
| B1 golden acceptance, `tests/golden/test_snapshot_golden.py -s` on `b1-snapshot` | **8 passed** in 46 min: all 259 review dates match the review log in v1 and v2; non-review dates, the calendar's last session and the 2017-02-15 v2 review also match |
| B1 unit tests, `tests/unit/test_snapshot.py` | 23 passed |
| `bam snapshot --as-of 2026-10-15` | Matches the review log exactly (breadth 0.29564489112227804, 199 eligible) |
| `bam snapshot --as-of 2026-10-30` | Breadth 29.90%, gate and state cash, next review null (end of the calendar) with a caveat |
| C1 + C2 + fixed test, on the merged tree | `tests/safety` 317 passed and `tests/unit/test_findings.py` 95 passed, plus the fixed test passed (413 in all) |
| Full suite on the merged tree (in a worktree), excluding the 46-minute snapshot golden file (already run above on the identical B1 code) | 757 passed, 8 skipped (look-ahead date picks, as before), 1 strict xfail (known close-fill guard gap). 5 errors in `test_port_metrics.py` came from the worktree setup: `data/` was a junction to `D:\AlphaForge\data`, which `bam run` correctly refuses as outside the repo |
| `tests/golden/test_port_metrics.py` plus the fixed test, rerun in `D:\AlphaForge` on `main` | 15 passed |

### Owner decisions still open (from the cloud handoffs)

- **C1:**
  - Should `fund` be added to `RISKY_WORDS`, with `get_fund_nav` as a non-Kite exception?
  - Case-insensitive acceptance of allowed names (`GET_LTP`): accept, or require exact case?
  - Should `get_margins` and `get_profile` be given to the Portfolio agent only? That needs a per-agent allowlist.
- **C2:**
  - Snake_case agent ids: list them in ARCHITECTURE §5.1?
  - Should the IST calendar be used for "as_of in the future"?
  - Keep the extra rules? They are "a finding needs a running run" and "value refuses booleans, NaN and infinity".
  - Should every rejection need a note?
  - Should note history go in a `verifier_log` table?
  - What format should `source_url` take?

### What remains

- Phase C continues in the cloud. Queue: `docs/CLOUD_TASKS.md`.

---

## 3 Nov 2026 — B1: `bam snapshot --as-of DATE` (branch `b1-snapshot`, merged — see entry above)

Written in a cloud session **without `data/raw/legacy/`**: the golden acceptance test was written but **not run**. No rule, signal or engine code, protected number, data file or existing golden file changed; the only edited source file is `src/bam/cli.py`.

### What changed

- New `src/bam/analytics/snapshot.py`: `build_snapshot(inputs, as_of, data_version, git_commit) -> dict`.
  - **Point in time.** Inputs are cut with `lookahead.truncate_signal_inputs`: prices, NIFTY50 closes and entitlements ≤ as_of, membership effective ≤ as_of, and the calendar to the next session's date only. On the calendar's last day there is no next session, so the same cut is made with the calendar ending at as_of.
  - **Frozen code reused.** `split_adjusted_closes`, `momentum_score`, `rolling_alpha`, `breadth_tests`, `review_dates`, `top_n`, `BREADTH_GATE`, `FIRST_REVIEW`, `Membership`. The formulas run on the members' columns only, a restriction A10 tested. The review assembly (eligible list, breadth mean, intersection, gate) copies `select.build_signals` line for line; the golden test compares it with the review log on every review.
  - **Breadth components.** `breadth_tests` returns only the sum of the six tests, so `breadth_components` rebuilds them from the same expressions and constants. Every snapshot checks that they add up exactly to `breadth_tests` for every eligible member, and refuses otherwise. *Suggested later engine change (not made):* expose the six components from `bam/signals/breadth.py` so this duplicate can go.
  - **Contents.** as_of, data_version, git commit, review-date flag; members, eligible count, members without a close; breadth, gate, distance in points, six component shares; momentum and alpha top 10 with scores; candidates; `gate_if_reviewed_today`; last review (signal and execution date, decision, target, candidates, breadth); BAM state (from the last review), plus the holdings at the close (the last review already executed, i.e. the previous one on a review date); next review date; caveats; `agents: {}`; disclaimer last.
  - **Next review.** The first `schedule.review_dates` date after as_of whose next session is in `trading_days.txt`. Otherwise it is `null` with a caveat; holidays are never guessed. A date counts as a review only if its next session is known, so the calendar's last day (and a final 15th) stays unknown.
  - **Refusals** (`SnapshotDateError`): not a session in the calendar, no stock closes that day, no NIFTY50 close, or no membership snapshot. A member without a close that day is listed and excluded from eligibility; no price is carried forward.
- `src/bam/cli.py`: `bam snapshot --as-of YYYY-MM-DD [--data-version v2|v1] [--run-id NAME]`.
  - Writes `runs/<run_id>/snapshot.json`, `SNAPSHOT.md` (ends with the disclaimer) and `manifest.json` (command, git state, Python and packages, input SHA-256s checked against `docs/DATA_MANIFEST.md`, data version, corrections file SHA-256, output hashes).
  - Refuses an existing folder, any input hash mismatch (checked before and after computing), a bad date format and any `SnapshotDateError`, all before writing anything.
  - It hashes only the inputs it reads: 4 files plus `prices/NIFTY50_*.json`.
- Tests:
  - `tests/unit/test_snapshot.py` (23, synthetic market from `tests/lookahead/_lookahead_market.py`) covers:
    - the review log on every review
    - components averaging to breadth, distance to the gate and ranking
    - the gate: exactly 50%, below 50%, ineligible members, empty intersection
    - the last and next review, holdings at the close, before the first review
    - a null next review at the calendar's end and for an unconfirmed 15th
    - planted future data (two seeds) leaving the JSON identical
    - date refusals, and a member without a close
    - the CLI: folder contents, existing folder, no-data date, changed input, argument parsing
  - `tests/golden/test_snapshot_golden.py` (4 tests × v1/v2, golden): every one of the 259 review dates against `build_signals_from_store(data_version=…)`; 10 non-review dates against the last review; the calendar's last session; the 2017-02-15 review that v2 changes.

### What was checked (cloud, Python 3.12.3, pandas 3.1.0, numpy 2.5.4)

| Command | Result |
|---|---|
| `pytest -p no:cacheprovider tests/unit/test_snapshot.py` | **23 passed** |
| `pytest -p no:cacheprovider -m "not golden"` | 178 passed, 1 xfailed (A10 guard gap), **1 failed, pre-existing on `main`** (below) |
| `src/bam/cli.py snapshot --as-of 2026-10-30` without data | Refuses: inputs missing; exit 1; no folder |

### Not checked, and why

- `tests/golden/test_snapshot_golden.py`, and a real snapshot, because `data/raw/legacy/` is not in the repository.
- Run time of the golden test is unmeasured. Each snapshot recomputes the formulas from 2014 for about 200 members. Expect a few seconds per snapshot, so roughly 520 snapshots may take 20–40 minutes.

### Problems found (not fixed: outside this task's allowed files)

1. **Fast test already failing on `main` (902dafd):** `tests/golden/test_golden.py::test_protected_facts_match_runner`. The v2 edit to `docs/STRATEGY_RULES.md` §3 puts v2 and v1 earlier-period numbers on one line. The test's regex now finds both sets and compares them with the v1-only `lr.PROTECTED_EARLY`. The numbers themselves are fine. The test (or the doc's wording) needs an owner-approved update, e.g. compare with `cli.PROTECTED_EARLY_BY_VERSION`.
2. **`pytest.ini` basetemp on a fresh clone:** `--basetemp=runs/.pytest_tmp` fails with `FileNotFoundError` when `runs/` does not exist (it is ignored by Git). Every test that uses `tmp_path` errors, including `tests/unit/test_cli.py`. Here, `mkdir runs` fixed it. A permanent fix needs a small `pytest.ini` or conftest change.

### What remains

1. Owner, on the PC:
   - the golden acceptance test (v1 and v2)
   - one real snapshot (`--as-of 2026-10-30` exercises the end-of-calendar caveat; a mid-period date such as `2026-10-15` exercises a review date)
2. Decide on the two problems above.
3. B2 daily NSE refresh (extends the calendar and prices; no network in B1), then the B3 dashboard.

---

## 3 Nov 2026 — A9c fix: data version v2 with the missing entitlements (owner-approved re-baseline)

The owner approved fixing the 21 entitlements A9c found missing ("Yes, fix them").

### What changed

- New `src/bam/data/corrections/entitlements_v2.csv` (in Git, `-text`). It has 21 reviewed rows, each naming its exact NSE subject in `relevant_corporate_actions.csv`:
  - 19 `add`: the 3 face-value splits (SOLARINDS 2016-07-13 ×5, KARURVYSYA 2016-11-17 ×5, JSWSTEEL 2017-01-04 ×10) and 16 cash dividends.
  - 2 `set_cash`: GLAXO 2015-07-23 ₹62.50 and WELSPUNIND 2016-03-21 ₹6.
- `store.load_entitlements(raw_dir, version)`: `v1` = legacy file unchanged, `v2` (default) = v1 + corrections, applied in memory. It refuses corrections that no longer fit. `data/raw/` is untouched.
- The data version is threaded through `build_signals_from_store`, `lookahead.load_signal_inputs` and `cli.compute`.
- `bam run --data-version v2|v1`, default v2: the run manifest records the version and the corrections file's SHA-256, and REPORT.md states the version. The protected early-period numbers per version are in `cli.PROTECTED_EARLY_BY_VERSION`.
- Pinned to v1 because they compare with legacy outputs or audit the legacy file: `tests/conftest.py` fixtures, the `bam_run` fixture in `test_port_metrics.py`, the look-ahead golden fixture, `a9_formulas.py`, `a9_ledger.py`.
- Docs: `STRATEGY_RULES.md` §3 (v2 early numbers, v1 kept, footnote ²), `DECISIONS.md`, `DATA_SOURCES.md` §3, `AUDIT_A9.md`, `TASKS.md`.
- Tests: `tests/unit/test_data_versions.py` (5) and `tests/golden/test_data_v2.py` (3).

### Protected numbers: reason for the change (hard rule 10)

| Number | v1 (legacy) | v2 |
|---|---:|---:|
| 2016–2020 BAM + cash CAGR | 18.02% | 18.11% |
| 2016–2020 BAM + gold CAGR | 24.91% | 25.00% |
| 2017–2020 BAM + cash CAGR | 16.77% | 16.88% |
| 2017–2020 BAM + gold CAGR | 25.42% | 25.53% |

- **Cause:** with JSWSTEEL's 2017 split restored, the 2017-02-15 review drops HINDALCO and holds 5 stocks instead of 6. It is the only review that changes, out of 259.
- **No effect from the dividends:** no added dividend falls on a held stock, so none is credited.
- **Unchanged:** all 27 other protected numbers, including every 2022–26 number, plus max drawdowns and cash intervals.
- **Not recomputed:** the legacy 2016–2018 figure, which no current study produces.

### What was checked

- Full suite with the v1 pins: 326 passed, 1 failed, 8 skipped, 1 xfailed. The failure was the `bam_run` golden fixture, which ran the new v2 default against legacy files; it is now pinned to v1, and that file passes 14/14.
- `bam run --run-id bam_run_v2_20261103`: **baseline check PASS 31/31 (v2)**; the 2022–26 table is identical to §3.
- v1 still reproduces the legacy baseline 31/31 (`compute(data_version="v1")`).

### What remains

- Owner decisions still open: a demerger adjustment rule (A9c sensitivity −0.5 to −0.9 points); the 2021-09-30 membership change (A9b); the close-fill parking guard gap (A10).
- Not pushed.

---

## 3 Nov 2026 — A9c audit: costs, dividends, splits/bonuses, symbol identity (A9 complete)

### What changed

- `src/bam/audit/a9_ledger.py`: independent checks of the entitlements against the NSE subjects and the market, the arithmetic of all 12 ledgers, the parking ETF costs and the 47 symbol aliases, plus in-memory effect estimates. Writes `runs/<run_id>/a9_ledger.json`. About 75 s.
- `tests/unit/test_audit_ledger.py` (15 fast tests).
- `docs/AUDIT_A9.md`: A9c section and A9 conclusion.

### What was checked

- Run `audit_a9_ledger_4`:
  - Stock costs, cash continuity, NAV, valuations, the 40 dividend receipts and the split/bonus units are exact in all 12 ledgers.
  - Parking fees are exact (90 runs, 3,390 trades).
  - All 210 split/bonus multipliers agree with the market.
  - All 47 aliases keep the same ISIN, prices and sessions.
- **Input gaps found:**
  - 3 splits and 18 dividends are missing from `parsed_entitlements.csv` (misspelt NSE subjects). None was on a held stock.
  - Correcting them changes 1 review (2017-02-15) and the 2016/2017 net CAGR by about +0.05 points.
  - The protected 2022–26 numbers are unchanged; the effect-estimate baseline reproduces 28.82%.
- **Rule gap found:** demergers and rights issues are not adjusted in the signal prices. A sensitivity using the ex-date gap as the factor changes 6 reviews and lowers net CAGR by 0.5–0.9 points (2022–26: 28.82% → 28.29%). This is a sensitivity, not data.
- Unit suite: 75 passed. No engine code, rule, data file or protected number changed.

### What remains (owner decisions)

1. Correct the 21 missing entitlements in a new data version and re-baseline the 2016/2017 figures (protected 2022–26 numbers unaffected), or keep them as a disclosed limitation.
2. Whether to add a demerger adjustment to the signal rule (needs scheme terms and a re-test; rule change).
3. 2021-09-30 membership change (A9b): needs OCR or NSE's constituent list.
4. Close-fill parking guard gap (A10): fix or keep.

---

## 3 Nov 2026 — A10 look-ahead test: verified on the owner's PC and merged

Written in a cloud session on branch `a10-lookahead` (`ed15c61`). Checked here with `data/raw/legacy/` and merged into `main` (`674e82a`). The full report is `docs/A10_LOOKAHEAD.md`, which was `docs/handoff_A10.md` on the branch.

### What changed

- New: `src/bam/analytics/lookahead.py` (test helpers) and `tests/lookahead/` (signals, corporate actions, ledger, parking; synthetic and real-data versions). No existing module, rule or protected number changed.
- On merge: `docs/handoff_A10.md` renamed to `docs/A10_LOOKAHEAD.md` and a real-data section added; three test comments now point to the new name.

### What was checked

- Diff review before running: only the allowed new files. No writes outside `runs/`, no network calls, no deletions.
- `pytest tests/lookahead -s` on the branch: **125 passed, 1 strict xfail, 8 skipped by design**. No look-ahead on the real data at 12 review dates, in 12 ledgers or in any parking trade. No parking stale marks. The close-fill guard gap never occurs in the saved data.
- Whole suite on merged `main`: **304 passed, 1 xfailed, 8 skipped**.
- Membership timing: reviews on an effective date use the new list. This is correct given A9b ("effective from X (close of X−1)").

### What remains

- Owner decision (non-blocking): close the close-fill parking guard gap in `engine/parking.py`. Affects only close-fill sensitivity rows, never the frozen open-fill results.
- A9 should still confirm that each identity alias is one continuous security (e.g. TATAMOTORS→TMPV after the 2025 demerger). Belongs in A9c.
- A9c costs, dividends, splits/bonuses.
- Branch `a10-lookahead` can be deleted; `main` is not pushed.

---

## 3 Nov 2026 — A9b audit: Nifty 200 membership vs NSE notices

### What changed

- `src/bam/audit/a9_membership.py`: parses the Nifty 200 section of every NSE press release in the archive, maps old symbols to research symbols, and compares with the snapshot changes in `membership_draft.csv` on the exact effective date; writes `runs/<run_id>/a9_membership.json`. Three residuals explained by later notices (revocations, the 2020 deferral) are written in the script with their source and accepted only if they match exactly. Takes a few seconds.
- `tests/unit/test_audit_membership.py` (3 fast tests): parser on synthetic notice text.
- `docs/AUDIT_A9.md`: A9b section.

### What was checked

- Run `audit_a9_membership_7`: 38 notices with a Nifty 200 section; 34 effective dates match exactly, 3 match after the later notice is applied; 2 snapshot changes have no Nifty 200 section (2024-08-30 DVR exclusion, confirmed in its notice; 2021-09-30, notice is an image PDF, **not verified**). 0 unexplained mismatches.
- The 19 snapshots with 201 members are the TATAMTRDVR periods; confirmed by the 2016 notice.
- Unit suite: 60 passed. No engine, rule or protected number changed.

### What remains

- 2021-09-30 membership change: confirm with OCR of `ind_prs23082021.pdf` or NSE's constituent list (owner's choice; non-blocking).
- A9c costs, dividends, splits/bonuses.
- A10 in the cloud on branch `a10-lookahead`.

---

## 3 Nov 2026 — A9a audit: signal formulas

### What changed

- `src/bam/audit/reference.py`: independent reference implementations from the rule text (point lookups, `lstsq` OLS, incremental Wilder RSI, written-rule eligibility, (−score, symbol) ranking). Audit only; the engine never imports it.
- `src/bam/audit/a9_formulas.py`: recomputes all 259 reviews with the reference code and compares with the ported engine; writes `runs/<run_id>/a9_formulas.json`. About 3 minutes.
- `tests/unit/test_audit_reference.py` (4 fast tests): reference vs engine on random data with gaps.
- `docs/AUDIT_A9.md`: audit report (A9a section done; A9b, A9c pending).

### What was checked

- Run `audit_a9_formulas_1` on real data: 51,923 member checks; momentum identical, alpha within 4.4e-10 relative, RSI within 4e-14 points, breadth within 2e-16; **0 mismatches** in eligible counts, both top-10 lists, intersections and the equity gate. No exact score ties. The extra RSI eligibility condition never binds (0 cases). Every member is priced at every review.
- New unit tests: 4 passed.

### What remains

- A9b membership samples vs NSE notices, including snapshots with 201 members and effective-date timing.
- A9c costs, dividends, splits/bonuses.
- A10 look-ahead runs in a cloud session on branch `a10-lookahead`, touching only `tests/lookahead/`, `src/bam/analytics/lookahead.py` and `docs/handoff_A10.md`.

---

## 3 Nov 2026 — A8d verified on the owner's PC and merged

Branch `a8d-metrics-cli` (commit `8e6883f`) checked on Windows with `data/raw/legacy/` present, then fast-forwarded into `main` with the owner's approval. No code changed.

### What was checked (Windows, Python 3.12.10, pandas 3.1.0, numpy 2.5.4)

| Check | Result |
|---|---|
| Diff review before running | Only additions (`metrics.py`, `cli.py`, 4 test files) plus the HANDOFF/TASKS edits; no change to `legacy_ref/`, golden data, rules, `.gitignore` or existing engine code; the CLI writes only to a new `runs/<run_id>/`, no network or deletions |
| Full suite `pytest -p no:cacheprovider` | **159 passed**, 13 errors: all in `tests/unit/test_cli.py`, all `PermissionError` creating pytest's default temp folder (`%TEMP%\pytest-of-hp`, same environment issue as in A7) |
| `tests/unit/test_cli.py` again with `--basetemp` in a writable folder | **15 passed**, so the whole suite is 172 passed |
| `src/bam/cli.py run` | **Baseline check: PASS (31/31)**, exit 0; `runs/bam_run_20261103_120508/` with 58 outputs; manifest commit `8e6883f`, clean tree, 11 inputs matching `docs/DATA_MANIFEST.md` |

`REPORT.md` of that run shows the protected values: cash 28.82% / 22.75% / ₹33,90,302.50; gold 42.17%; silver 38.74%; gold/silver 40.88%; gold/liquid 35.27%; 116 reviews, 44 cash reviews, 13 intervals, 446 of 1,197 closes in cash; gross 31.63%; annual 29.74 / 70.01 / 26.89 / 9.72 / 10.41%.

### Follow-ups (not blocking)

1. `REPORT.md` lists all 16 parking choices side by side. Gilt ETFs failed volume checks, and LIQUIDCASE legs sat in cash before listing. The warnings are only counted at the bottom (16 unavailable comparisons, 30 prelisting fallbacks); a per-row note would prevent misreading.
2. pytest's default temp folder is not writable on this PC; set a dedicated `--basetemp` (e.g. under `runs/`) so `tests/unit/test_cli.py` runs with the plain command.
3. Packaging for an installed `bam` command (see the entry below), then A9 and A10.

---

## 3 Nov 2026 — A8d: metrics and `bam run` CLI (branch `a8d-metrics-cli`, verified and merged — see entry above)

Done in a cloud session **without `data/raw/legacy/`**, so the data-dependent golden checks were written but **not run**. They must be run on the owner's PC before merging (see "What remains").

### What changed

- `src/bam/analytics/metrics.py`: pure functions with the same formulas and arithmetic order as `legacy_repro.check_protected` and `parking_studies`: `years_between` (days / 365.25), `cagr` ((final / 1e6) ** (1 / years) − 1), `nav_cagr`, `max_drawdown` (daily closes, running high starts at the capital, negative fraction), `cash_intervals` (entry → re-entry, `None` if open at the end), `sessions_in_cash`, `review_counts` (reviews and cash reviews executed in a window), `annual_returns` (first year from capital, last year YTD), `nav_summary`, `bam_cash_facts`. No new definitions.
- `src/bam/cli.py`: `bam run [--run-id NAME]`. Order: validate the run id (no path separators) and refuse an existing `runs/<run_id>/` → SHA-256 of every input the ported pipeline reads (6 files + `prices/NIFTY50_*.json`) checked against `docs/DATA_MANIFEST.md`, refusing on any missing, unlisted or changed file **before computing** → signals, six ledgers, both parking studies on ported code → inputs re-hashed → writes `signals/`, `ledgers/` (NAV/trades/dividends gross and net, audit JSON, legacy file names), `parking/<study>/`, `result.json` (baseline window, summary metrics, 2016/2017/2022 ledger summaries, parking tables, review log of 259 reviews, 2022–26 cash intervals with per-choice parking returns, warnings, 31-check baseline check, definitions, disclaimer), `manifest.json` (command, git commit and dirty files, Python/platform, pandas/numpy versions, input hashes, output hashes) and `REPORT.md` ending with the disclaimer. Exit code 0 only if the baseline check passes.
  - `protected_checks_from(...)` recomputes all 31 protected numbers through `metrics.py` from ported frames; it reuses the constants in `legacy_repro` (`PROTECTED_PARKING`, `PROTECTED_EARLY`, `PROTECTED_CASH_FACTS`, `PROTECTED_INTERVALS`, `PROTECTED_ANNUAL`).
  - No installed `bam` command yet: run `.venv/Scripts/python src/bam/cli.py run` (Windows) or `.venv/bin/python src/bam/cli.py run`. A `pyproject.toml` entry point is blocked because `.gitignore` excludes `*.toml` (to keep Kite configs out); see "What remains".
- Tests:
  - `tests/unit/test_metrics.py` (12): hand-worked CAGR, 365.25-day years, legacy arithmetic order, drawdown incl. day-one loss, cash intervals (open at end, starting in cash, none, non-default index), sessions in cash, review window and NaN target, annual returns with YTD, summaries.
  - `tests/unit/test_cli.py` (15): hash refusal (changed, missing, unlisted, no index chunks), refusal happens before any computation and leaves no folder, never overwrite, unsafe run ids, report ends with the disclaimer, and a structure smoke test of `result.json`/`REPORT.md`/folder writer fed with frames from `tests/golden/`.
  - `tests/golden/test_metrics_on_golden_files.py` (7, **fast, no raw data**): `metrics.py` on the golden daily NAV and review files that are in Git.
  - `tests/golden/test_port_metrics.py` (golden, needs data): the 31 protected checks from the ported fixtures; metrics equal the ported studies' `comparison.csv` floats exactly; ported 2022 ledgers vs `BAM_summary.json` incl. gross CAGR; negative control; and `bam run` end to end (folder contents, `result.json`, outputs vs golden, manifest hashes, refusal to reuse a run id).
- No change to `legacy_ref/`, `tests/golden/` data, `docs/legacy/`, `data/`, any rule or any protected number. `conftest.py` unchanged.

### What was checked (here, Linux, Python 3.12.3, pandas 3.1.0, numpy 2.5.4)

| Check | Result |
|---|---|
| Fast suite `pytest -p no:cacheprovider -m "not golden"` | **63 passed**, 0 failed |
| 30 of 31 protected numbers recomputed through `metrics.py` from golden files in Git (2022–26 parking table 15, earlier period 4, cash facts 5, intervals 1, annual 5) | All PASS |
| Same on golden files: step-1 summary (net CAGR, max drawdown, final wealth, counts), yearly returns, cash periods; every 0.05%-cost row of both golden `comparison.csv` files | Equal (rel 1e-12; final wealth exact) |
| Negative control on golden files: +0.1% on Gold's last NAV | Exactly Gold's CAGR and ending value fail |
| `src/bam/cli.py run` with no data | Refuses, lists the missing inputs, exit 1, no `runs/` folder created; `../x` run id rejected |

### Not checked, and why

- **All `-m golden` tests (108 skipped here)**, including the new `test_port_metrics.py`: `data/raw/legacy/` is not in this checkout (≈1 GB, local by design). So these are unverified: the protected numbers computed from the *ported* results, gross CAGR 31.63% through `metrics.py` (no gross NAV in `tests/golden/`), and an actual `bam run` end to end (run time, memory, output files, manifest hashes on Windows paths).
- Windows specifics of the CLI (path handling in `verify_inputs`, line endings of written JSON) were not exercised.

### What remains

1. Owner, on the PC: `git fetch origin && git checkout a8d-metrics-cli`, then
   `.venv\Scripts\python -m pytest -p no:cacheprovider` (expect everything to pass, including `tests/golden/test_port_metrics.py`) and
   `.venv\Scripts\python src\bam\cli.py run` (expect "Baseline check: PASS (31/31)"). Each creates new folders in `runs/` (`pytest_golden_*`, `pytest_bam_run_*`, `bam_run_*`).
2. Merge to `main` only after (1) passes.
3. `bam` console command: needs a packaging decision (e.g. allow `pyproject.toml` in `.gitignore` with `!/pyproject.toml`, which keeps other `*.toml` excluded).
4. Then A9 audit and A10 look-ahead test.

---

## 3 Nov 2026 — A8c port: parking

### What changed

- `src/bam/engine/parking.py`: port of the legacy `simulate`. `prepare_prices` (ETF bars on the ledger's dates; closes carried forward up to 5 sessions **for marks only**), `ParkingInputs`, `simulate(inputs, names, start, fill, cost)` → daily NAV, intervals, trades, prelisting fallbacks. Takes its inputs as arguments (the legacy version read script globals, and the early-period script pulled it in by parsing the other script's source).
- `src/bam/analytics/parking_studies.py`: `study_2022` (3 cohorts × open/close × cost levels × cash, 5 single ETFs, 10 pairs) and `study_early` (2016 and 2017 starts to 2020; cash, gold, long gilt, pair; raw-price capacity check; gold buy-and-hold; monthly/quarterly/yearly returns), plus `write_study` (refuses to overwrite). The legacy built-in checks are kept and raise if broken: cash parking reproduces the ledger exactly, higher ETF cost never improves wealth, period returns chain to the total.
- `src/bam/data/store.py`: `load_etf_prices`, `load_etf_observations`.
- `tests/conftest.py`: `ported_parking` fixture, which runs the studies on the ported 2016/2017/2022 net ledgers (open and close).

### What was checked

- **13/13 parking outputs identical to the legacy run**: all 6 files of `bam_2022_2026_parking` and all 7 of `bam_2016_2020_parking` (CSVs byte-identical; `validation.json` as text, line endings normalised).
- The same 13 outputs vs `tests/golden/` directly: numerically equal.
- So the full chain (signals → ledgers → parking) now runs on ported code and reproduces the golden results.
- 6 new unit tests on a 5-day synthetic path: cash choice reproduces the ledger; buy at the open with cost, mark at the close, sell at the open, then BAM's return; 50/50 with a not-yet-listed leg kept as cash; missing entry volume makes a choice unavailable; a stale close is used for marking but a missing open is never filled; an interval still open at the end.
- Full suite: **124 passed** (156 s).

### What remains

- A8d: metrics and summaries (protected numbers computed from ported results, not via the legacy runner), and a `bam run` CLI writing a run folder with manifest.

---

## 3 Nov 2026 — A8b port: ledger

### What changed

- `src/bam/engine/costs.py`: stock 0.175% and ETF 0.05% per side, ETF sensitivities 0.10% / 0.20%.
- `src/bam/engine/ledger.py`: port of `run_bam_ledger.py`. `PriceTables.from_raw`, `run_ledger(prices, signals, actions, rate, fill, start)` → `LedgerResult` (daily NAV, trades, dividends, issues, `complete`), `equal_weight_target_value` (bisection so holdings + costs = wealth), `run_gross_and_net` (+ legacy audit summary), `ledger_suffix`. Order of operations per day: corporate actions at ex-date → rebalance at the open (or close) on execution dates → value at the close. Stops and reports on a review-flagged action for a held stock, a missing/zero-volume execution price, or a missing closing valuation; never fills on carried-forward prices.
- `tests/conftest.py`: `ported_ledgers` fixture (the same six configurations as the legacy run, on the *ported* signals).

### What was checked

- **42/42 ledger outputs byte-identical** to the legacy run: NAV, trades and dividends for gross and net × 6 configurations (2016/2017/2022 starts × open/close fill); the 6 audit summaries match as text, with no issues and complete price paths. (On Windows the legacy `write_text` writes CRLF line endings, so the audit JSON is compared after normalising them.)
- Ported 2022 net NAV vs `tests/golden/bam_2022_2026_step1/BAM_daily_NAV.csv`: numerically equal; ending value ₹33,90,302.50.
- 9 new unit tests on a 4-day synthetic market: target value pays costs from wealth; open-fill buy with cost and close valuation; close fill and cash regime; split then dividend on ex-dates; review flag stops the ledger; actions on unheld stocks ignored; no fill without volume, stop on missing close; start date; suffixes.
- Full suite: **92 passed** (104 s).

### Notes

- Each full test run creates a ~116 MB `runs/pytest_golden_<time>/` folder; six exist now (~700 MB). Not deleted (earlier run outputs are kept); prune by hand or decide a retention rule.

### What remains

- A8c parking simulation; A8d metrics, summaries and a `bam run` CLI.

---

## 3 Nov 2026 — A8a port: data loaders, membership, signals

A8 is split into small slices (see `docs/TASKS.md`); this is the first.

### What changed

| Module | Contents |
|---|---|
| `src/bam/data/store.py` | Read-only loaders for `data/raw/legacy/`: raw NSE prices, trading days, entitlements, membership, index closes from Kite JSON chunks (raises on a missing close) |
| `src/bam/data/corporate_actions.py` | `split_adjusted_closes`: divides history before each ex-date by the share multiplier |
| `src/bam/universe/membership.py` | `Membership.members_on(dt)`: latest snapshot effective on/before the date |
| `src/bam/signals/momentum.py` | 0.4 × 63 + 0.3 × 126 + 0.3 × 252-session score |
| `src/bam/signals/alpha.py` | 378-session OLS intercept, risk-free 6.5%/yr |
| `src/bam/signals/breadth.py` | Wilder RSI(14), six tests, eligibility |
| `src/bam/signals/schedule.py` | Review dates (≤15th and month-end) |
| `src/bam/signals/select.py` | Top-10 ranking (stable, alphabetical ties), intersection, 50% breadth gate; `build_signals_from_store()` |

Frozen parameters are named constants at the top of each module. Arithmetic order follows the legacy script exactly so floats match bit for bit. `tests/conftest.py` now holds the shared `repro` and `ported_signals` fixtures.

### What was checked

- Ported review log (259 reviews) is **byte-identical** to `data/raw/legacy/draft_bam_signals.csv`.
- Ported per-member rankings (51,923 rows) are **byte-identical** to the legacy run's `draft_signal_inputs.csv`.
- 11 new unit tests on synthetic data: RSI seed, flat, rising, a hand-computed Wilder step and restart after a gap; momentum weights; alpha recovers a known intercept and is NaN with a gap in the window; breadth tests and eligibility; split adjustment; review dates; alphabetical ties; point-in-time membership.
- Full suite: **40 passed** (73 s).
- **`.gitignore` fix (commit `4e84c57`):** the unanchored `data/` rule also ignored `src/bam/data/`, so `store.py`, `corporate_actions.py` and `__init__.py` were missing from commit `0918a4d`. Rules are now `/data/` and `/runs/`. A fresh clone runs the fast tests (15 passed, 25 data-dependent skipped).

### Observations for the A9 audit (not changed; rules are frozen)

- Breadth eligibility in code also requires a valid RSI; the written rule lists 200 valid closes, a valid current close and the 55-session comparison. With 200 consecutive valid closes RSI is always seeded, so this is probably never binding. A9 should confirm.
- The written rule says alpha "requires complete aligned history". The code enforces it on the stock's 378 returns; the Nifty 50 series is required to be complete for all days (the loader raises otherwise).

### Not ported (diagnostics only)

- `draft_held_action_blockers.csv` and `draft_signal_summary.json` from the legacy signals script. Nothing downstream reads them; port with the ledger if needed.

### What remains

- A8b ledger (`src/bam/engine/`), A8c parking, A8d metrics and summaries, each with byte- or golden-level checks.

---

## 3 Nov 2026 — A7 golden test harness

### What changed

- `tests/golden/test_golden.py` (27 tests) and `pytest.ini` (`pythonpath = src`, marker `golden`).
  ```
  .venv/Scripts/python -m pytest                  # everything, ~77 s
  .venv/Scripts/python -m pytest -m "not golden"  # fast checks only, <1 s, no data needed
  ```
- `src/bam/legacy_repro.py`: `main()` split into `reproduce(run_id)` (returns the manifest) so tests can call it; protected checks now carry a `group`. No change to what is computed or compared.

### Tests

| Test | What it guards |
|---|---|
| 3 doc-drift tests (fast) | The protected table, facts, annual returns, earlier-period CAGRs and 13 cash intervals parsed from `docs/STRATEGY_RULES.md` §3 equal the runner's constants, so a doc edit can't silently diverge from what is tested |
| Comparator test (fast) | Last-digit noise (1e-13) passes; a 1e-6 change, a changed string, a missing row or a JSON value change fail |
| All 9 steps succeed | Signals, 6 ledgers, 2 parking studies exit 0 |
| 15 golden-file tests | One per golden file (see A6 entry) |
| 5 protected-number groups | 2022–26 parking (15), earlier period (4), BAM + cash facts (6), cash intervals (1), annual returns (5); counts asserted so a dropped check fails |
| Sources unchanged | After the run, every staged input plus all of `legacy_ref/` and `tests/golden/` still match `docs/DATA_MANIFEST.md` hashes |
| Negative control | Adds 0.01 point to Gold's CAGR in a copy of the outputs; exactly "GOLDBEES net CAGR %" must fail |

### What was checked

- Full suite: **27 passed** (76.6 s). Fast subset: 4 passed, 23 deselected.
- CLI still works after the refactor: run `legacy_repro_a7_cli_check`, 15/15 golden, 31/31 protected, exit 0.

### Notes

- Golden tests skip (not fail) when `data/raw/legacy/` is absent, e.g. on a fresh clone, since data is not in Git.
- pytest's default temp folder (`%TEMP%\pytest-of-hp`) was not accessible in this environment, so the negative control writes its copy to `runs/<run_id>/negative_control/` instead of `tmp_path`.
- Each full test run creates a new `runs/pytest_golden_<time>/` folder (~116 MB, mostly the staged input copy); prune old ones by hand when needed.

### What remains

- A8: port into `src/bam/` module by module, with these golden tests green after each step.

---

## 3 Nov 2026 — A6 one-command legacy reproduction

### What changed

- `src/bam/legacy_repro.py`: one command reproduces the legacy baseline from AlphaForge's own copies:
  ```
  .venv/Scripts/python src/bam/legacy_repro.py [--run-id NAME]
  ```
  It (1) checks every input's SHA-256 against `docs/DATA_MANIFEST.md` and refuses to run on a mismatch; (2) copies the unchanged `legacy_ref/` scripts and their inputs into `runs/<run_id>/work/`, because the scripts resolve paths from their own folder; (3) runs 9 steps: signals, 6 ledgers (2016/2017/2022 starts × open/close fills), 2022–26 parking, 2016–20 parking; (4) compares 15 golden files and 31 protected numbers; (5) writes `manifest.json` (Git commit, versions, input hashes, step timings, every result) and `REPORT.md`. It never writes to `legacy_ref/`, `data/raw/` or `tests/golden/`, and refuses to reuse a run folder.
- `requirements.txt`: Python 3.12.10, pandas 3.1.0, numpy 2.5.4, pytest 9.2.0 (+ dependencies), in `.venv/` (ignored by Git). The legacy pandas version wasn't recorded. The pickle holds numpy-2 objects and pandas-3 string and datetime dtypes, and this environment reproduces the outputs, so it is taken as compatible.

### What was checked (run `legacy_repro_a6_first`, ~73 s)

| Check | Result |
|---|---|
| Staged inputs vs manifest hashes | 39/39 match |
| Golden files | 15/15 pass: 4 byte-identical (`draft_bam_signals.csv`, both `validation.json`, `gold_buy_and_hold.csv`); 11 numerically equal, max relative difference 3.9e-12 (last-digit float differences, consistent with a different pandas/numpy version) |
| Protected numbers (STRATEGY_RULES §3) at published precision | 30/31 pass: all CAGR, drawdown and ending values except one; 116 reviews, 44 cash reviews, 13 cash intervals with exact dates, 446/1,197 cash sessions, gross CAGR 31.63%, all 5 annual returns, 4 earlier-period CAGRs |
| **Gold/Liquid 50/50 net CAGR** | **Regenerated 35.27%, protected table 35.28%.** Exact value 35.274991% (identical in the golden `comparison.csv`). The legacy golden report `BAM_parking_results.md` prints 35.27%; `BAM_PROJECT_HANDOFF.md` printed 35.28%, apparently 35.275% rounded again. The reproduction is exact; the protected table looks like a double-rounding slip |

### Not reproduced (scripts never copied)

- `bam_2022_2026_step1/` report files (`summarize_bam_2022.py`): its daily NAV is checked against the regenerated 2022 ledger instead, and its summary facts via the protected checks.
- `.md`, `.zip` and monthly/quarterly/annual returns files of both parking folders (`report_parking_2022.py`, `report_early_period.py`).
- 2016–2018 earlier-period figures (19.06% → 20.96%): not in the copied scripts' outputs.
- Deeper rebuild from raw archives (reconcile scripts → `reconciled_etf_prices.csv`, membership from notices) not attempted; the run starts from the copied key data files.

### Protected-number correction (owner-approved, same day)

- **Owner approved** changing Gold/Liquid 50/50 net CAGR in `docs/STRATEGY_RULES.md` §3 from 35.28% to **35.27%** (hard rule 10). Reason: the exact legacy value is 35.274991% (golden `comparison.csv`, reproduced here), and the legacy golden report prints 35.27%; 35.28% was a double rounding (35.274991 → 35.275 → 35.28). **No computed result changed**; only the printed figure. `docs/legacy/BAM_PROJECT_HANDOFF.md` is a hash-locked legacy copy and still shows 35.28%.
- Runner constant updated to match. Re-run `legacy_repro_a6_after_fix`: 39/39 inputs, 15/15 golden files, **31/31 protected checks, PASS (exit 0)**.

### What remains

1. A7: turn these comparisons into pytest golden tests.

---

## 3 Nov 2026 — Extra legacy inputs copied (owner decision on A6 blocker)

Owner chose to copy the missing inputs rather than rebuild them.

### What changed

- `data/raw/legacy/` (+8): `relevant_corporate_actions.csv`, `isin_identity_map.json`, `draft_parking_nav{,_close,_gross}.csv`, `draft_parking_metrics{,_close,_gross}.csv`.
- `legacy_ref/` (+4): `audit_price_actions.py` (makes `relevant_corporate_actions.csv`), `compare_parking.py` (makes `draft_parking_*`), `parking_robustness.py` (rewrites `draft_parking_metrics.csv`), `build_membership.py` (its source is parsed by `audit_price_actions.py`; not run).
- `docs/DATA_MANIFEST.md`: new "Extras" section; totals now 22,273 files.
- `.gitattributes` already covers `legacy_ref/**`, so the new scripts are committed byte-exact.

### What was checked

- SHA-256 and size of all 12 copies match the source; 0 failures; no overwrite of existing files.
- Inputs of the 4 new scripts traced: all are now in AlphaForge (`raw_nse_prices.pkl`, `corporate_actions.json`, `isin_identity_map.json`, `reconciled_etf_prices.csv`, `prices/`, `draft_nav_*` from `run_bam_ledger.py`) except `build_membership.py`'s own inputs, which are not needed because it is not run.
- Secrets scan of the 4 new scripts: none.

### Caveat

- `build_membership.py` reads `current200.csv` (today's Nifty 200 list). It is kept only as reference text. Do not run it in a backtest path without checking it against hard rule 2 (no survivorship bias).

### What remains

- A6: a runner that points the unchanged `legacy_ref/` scripts at `data/raw/legacy/` and writes to `runs/<run_id>/` (legacy scripts resolve paths from their own folder). Then A7–A10.

---

## 3 Nov 2026 — Phase A bootstrap (tasks A1–A5)

Commit: `d36af39` "Phase A bootstrap: repo layout, legacy copies, docs split".

### What changed

- `git init` (branch `main`); `.gitignore` excludes `data/`, `runs/`, `*.toml`, `.env`, Kite token files, holdings exports, Python caches, `node_modules/`.
- Folder layout per `docs/ARCHITECTURE.md` §2: empty `src/bam/` packages (`__init__.py` only), `tests/{unit,golden,lookahead,safety}`, `configs/`, `dashboard/`, `legacy_ref/`, `data/raw/legacy/`, `data/processed/`, `runs/`.
- Copied (never moved) from `D:\Zerodha connect\bam-project`, per CLAUDE.md first-session steps 2–3:
  - frozen rules → `docs/FROZEN_RESEARCH_RULES.md`; status history → `docs/legacy/`
  - 7 scripts → `legacy_ref/` (unchanged)
  - 8 key data files and 10 raw archive folders → `data/raw/legacy/` (not in Git)
  - 3 golden output folders → `tests/golden/` (in Git, ~11.6 MB)
- `docs/DATA_MANIFEST.md`: every copied file with size and SHA-256.
- `.gitattributes`: copied files committed with `-text` so Windows EOL conversion can't change their bytes.
- CLAUDE.md shortened; long sections moved verbatim to `docs/STRATEGY_RULES.md`, `ARCHITECTURE.md`, `DATA_SOURCES.md`, `DECISIONS.md`, `TASKS.md`.

### What was checked

| Check | Result |
|---|---|
| Copies vs source: SHA-256 and byte size | 22,261 files, 1,067,167,790 bytes, 0 mismatches |
| Committed blobs of copied files vs manifest hashes | 38 files, 0 mismatches |
| Skipped by rule | 2 files: `work/membership/docs/churn.png`, `work/membership/docs/social/social-preview.png`. No `config*.toml`, `__pycache__/`, `node_modules/` under copied paths |
| `work/config.before-kite-reset.toml` | Not copied |
| Secrets scan of committed docs and scripts (keys, tokens, callback URLs, passwords) | None found |
| `data/` ignored by Git | Confirmed (`git check-ignore`) |
| Legacy folder modified | No (read and copy only) |

Not checked: no code was run, and no baseline number was reproduced yet.

### Notes and assumptions

- Status history (`BAM_PROJECT_HANDOFF.md`, `REBUILD_STATUS.md`) is listed only in CLAUDE.md §10's reference table, not in the step-2 copy list; copied to `docs/legacy/` as reference. Remove if unwanted.
- `data/raw/legacy/membership/` and `index-history/` are cloned third-party Git repositories; their `.git/` internals were copied as plain files.
- `tests/golden/` includes two zip bundles that duplicate the CSV/MD results beside them.

### What remains — open issues for A6 (one-command reproduction)

1. **Inputs the legacy scripts read that were not on the copy list.** Files each script *writes* itself are excluded below (e.g. `draft_nav_*` from `run_bam_ledger.py`, `kite_*` from `reconcile_stock_sources.py`).

   | Script | Reads | Produced by (legacy) | Copied? |
   |---|---|---|---|
   | `reconcile_stock_sources.py` | `relevant_corporate_actions.csv` | `work/audit_price_actions.py` (not copied) | No |
   | `validate_research.py` | `draft_parking_nav.csv`, `draft_parking_nav_close.csv`, `draft_parking_metrics.csv`, `draft_parking_metrics_gross.csv` | `work/compare_parking.py`, then rewritten in place by `work/parking_robustness.py` (neither copied) | No |
   | `parking_early_period.py` | `bam_parking_2022.py` (reads its source text) | — | Yes, in `legacy_ref/` |

   Resolved the same day: the owner chose to copy them (see the entry above).
2. **Paths.** Legacy scripts use `R = Path(__file__).parent` for inputs and outputs, and `R.parent/'outputs'` for results. Run unchanged from `legacy_ref/`, they would look for data next to themselves and write into the repo. A6 needs a runner that points them at `data/raw/legacy/` and writes to `runs/<run_id>/`, without editing `legacy_ref/`.
3. Then A7–A10 in `docs/TASKS.md`.
