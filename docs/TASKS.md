# Tasks

Phases moved from CLAUDE.md §9. Work one small task at a time; each ends with a Git commit and a `docs/HANDOFF.md` entry.

## Phases

| Phase | Work | Done when |
|---|---|---|
| **A. Foundation and engine** | Git init and `.gitignore`; docs split from CLAUDE.md; copy only the needed legacy scripts, frozen rules and data; one-command reproduction; port into `src/bam/`; independent audit (Wilder RSI, OLS alpha, SMAs, membership samples, costs, dividends); look-ahead test | Golden tests reproduce `STRATEGY_RULES.md` §3 exactly |
| **B. Daily snapshot** | Daily NSE refresh, `bam snapshot`, `snapshot.json`, first artifact dashboard (BAM status) | Snapshot for a past date matches the backtest review log |
| **C. Agent framework** | Agent SDK setup, `bam-data` MCP, findings store, Orchestrator, BAM Tracker, Verifier, read-only allowlist test, token logging, scheduled run | One full daily run end to end; Verifier passes |
| **D. Specialists** | Portfolio → Fixed income → News → Fundamentals → Macro, one at a time | Each produces sourced findings for a week without failures |
| **E. Research realism** | Settlement (T+1, 80%→100% credit), real charges (STT, stamp duty, exchange, SEBI, GST, DP), whole shares, capacity, slippage | Results with and without each effect, explained |
| **F. New parking assets** | T-bills (RBI auction history), debt funds (AMFI NAVs), fixed deposits (historical rates if available) | Added to parking comparison over common histories |
| **G. Dashboard v2** | Backtest pages (overview, cash intervals, runs); later a local web app | Dashboard numbers match reports |

## Phase A — first session (bootstrapping from legacy)

| # | Task | Status |
|---|---|---|
| A1 | `git init`; `.gitignore`; create folder layout | Done 3 Nov 2026 |
| A2 | Copy frozen rules → `docs/`, scripts → `legacy_ref/`, key data → `data/raw/legacy/`, golden outputs → `tests/golden/`; record in `docs/DATA_MANIFEST.md` | Done 3 Nov 2026 |
| A3 | Copy raw source archives into `data/raw/legacy/`; verify each hash | Done 3 Nov 2026 |
| A4 | Split CLAUDE.md into `docs/` | Done 3 Nov 2026 |
| A5 | First commit, then first `docs/HANDOFF.md` entry | Done 3 Nov 2026 |
| A5b | Copy extra inputs the legacy scripts read (owner-approved) | Done 3 Nov 2026 |
| A6 | One-command reproduction: `src/bam/legacy_repro.py` | Done 3 Nov 2026; 15/15 golden, 31/31 protected (after owner-approved 35.28%→35.27% rounding fix) |
| A7 | Golden test harness: `tests/golden/test_golden.py`, `pytest.ini` | Done 3 Nov 2026; 27 tests pass |

## Phase A — A8 to A10 (done)

- A8 Port into `src/bam/` module by module, golden tests green after each:
  - A8a data loaders, membership, signals — done 3 Nov 2026 (byte-identical signals and rankings; 40 tests pass)
  - A8b ledger (stock/cash accounting, costs, dividends, open/close fills, start dates) — done 3 Nov 2026 (42/42 outputs byte-identical; 92 tests pass)
  - A8c parking simulation vs golden parking folders — done 3 Nov 2026 (13/13 outputs identical; 124 tests pass)
  - A8d metrics and summaries (CAGR, drawdown, intervals, annual returns) vs protected numbers; `bam run` CLI — done 3 Nov 2026 (written on branch `a8d-metrics-cli`; verified on the owner's PC: 172 tests pass, `bam run` baseline check 31/31; merged into `main`)
- A9 Independent audit: Wilder RSI, OLS alpha, SMAs, membership samples, costs, dividends. Report: `docs/AUDIT_A9.md`.
  - A9a signal formulas vs independent reference code — done 3 Nov 2026 (0 mismatches in 259 reviews)
  - A9b membership samples vs NSE notices; 201-member snapshots; effective-date timing — done 3 Nov 2026 (36 of 38 changes match their notices on the exact date; 0 mismatches; 2021-09-30 not verifiable, image-only PDF)
  - A9c costs, dividends, splits/bonuses in the ledger; symbol identity — done 3 Nov 2026 (ledger and parking arithmetic exact; 21 entitlements missing from the input, none on a held stock, 2016/17 CAGR +0.05 pt, 2022–26 unchanged; demergers unadjusted in signals, sensitivity −0.5 to −0.9 pt; owner decisions open)
  - A9c fix: data version v2 with the 21 entitlement corrections; `bam run` defaults to v2; early-period baseline re-set — done 3 Nov 2026 (v2 31/31; 2022–26 unchanged)
- A10 Look-ahead test — done 3 Nov 2026 (written in a cloud session on branch `a10-lookahead`; verified on the owner's PC: real-data look-ahead tests 125 passed, 1 strict xfail (close-fill parking guard gap); full suite 304 passed; merged into `main`). Report: `docs/A10_LOOKAHEAD.md`

## Phase B — daily snapshot

| # | Task | Status |
|---|---|---|
| B1 | `bam snapshot --as-of DATE`: `src/bam/analytics/snapshot.py`, `snapshot.json` / `SNAPSHOT.md` / `manifest.json` in a new run folder; acceptance = snapshot equals the ported review log on every review date (v1 and v2) | Done 3 Nov 2026 (cloud, branch `b1-snapshot`; golden acceptance 8/8 on the owner's PC, all 259 reviews in v1 and v2; merged) |
| B2 | Daily NSE refresh (bhavcopy, index closes, calendar) | Not started |
| B3 | First artifact dashboard (BAM status) from `snapshot.json` | Done 4 Nov 2026 (private claude.ai Dashboard artifact, built from the G1 data file) |

## Phase C — agent framework

Cloud tasks: briefs and status in `docs/CLOUD_TASKS.md`. Live-data and scheduling steps stay on the owner's PC.

| # | Task | Status |
|---|---|---|
| C1 | Read-only Kite tool allowlist and safety tests (`src/bam/agents/tools.py`) | Done 3 Nov 2026 (cloud; 317 safety tests; merged; 3 owner questions open) |
| C2 | Findings store, SQLite (`src/bam/agents/findings.py`) | Done 3 Nov 2026 (cloud; 95 tests; merged; 6 owner questions open) |
| C3 | `bam-data` tool functions (sourced, read-only results) | Done 3 Nov 2026 (cloud; merged after a real-data end-to-end check) |
| C4 | BAM Tracker: snapshot → findings (deterministic) | Done 3 Nov 2026 (cloud; merged after a real-data end-to-end check) |
| C5 | Verifier: deterministic checks of findings against their sources | Done 3 Nov 2026 (cloud; merged after a real-data end-to-end check) |
| C6 | Agent usage and token log (SQLite) | Done 3 Nov 2026 (cloud; merged after a real-data end-to-end check) |
| C7 | Agent SDK wiring: roster, models, tool allowlists, `bam-data` as SDK MCP server, dry-run orchestrator | Done 3 Nov 2026 (cloud; real-data dry run passed; merged; SDK installed; all live-client safety tests pass; first live run passed 3 Nov 2026, cost reported $0.074) |
| C8 | Daily run command and schedule; first live end-to-end run | After C7 (owner's PC) |

## Phase D — specialists (deterministic parts in the cloud, live reads on the owner's PC)

| # | Task | Status |
|---|---|---|
| D1 | Portfolio agent: holdings analytics, holdings source kind, findings (synthetic) | Done 4 Nov 2026 (cloud; merged). Live Kite read still to do (owner's PC) |

## Phase E — research realism (sensitivities; frozen baseline unchanged)

| # | Task | Status |
|---|---|---|
| E1 | Realism ledger: settlement (80%→100% same-day credit, T+1), whole shares, cost hook; all-off = frozen ledger | Done 4 Nov 2026 (cloud; real-data golden 13/13; merged). Not yet in the CLI |
| E2 | Charges calculator with a dated, sourced rate table (mechanism in the cloud; real rates sourced locally) | Mechanism done 4 Nov 2026 (cloud; merged). Real rate table not yet sourced |
| E3 | `bam realism` run (with/without table, report, manifest); slippage; capacity flags | Done 4 Nov 2026 (cloud; real-data golden 15/15; merged). Real charges rows wait for the sourced rate table |

## Phase G — dashboard v2

| # | Task | Status |
|---|---|---|
| G1 | Dashboard data builder: one hash-checked JSON from run folders (cloud); artifact page published locally | Data builder done 4 Nov 2026 (cloud; merged). Artifact page published 4 Nov 2026 (private) |

## Test and tooling

| # | Task | Status |
|---|---|---|
| T1 | Snapshot golden test from ~46 min to under 5, same 259 × v1/v2 coverage | Done 5 Nov 2026 (cloud; real-data golden 10/10 in 1 min 50 s; merged) |
| T2 | GitHub Actions running the fast suite on every push (no data, no secrets) | Done 4 Nov 2026 (cloud; first run green; merged) |
