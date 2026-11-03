# BAM project: research record and development handoff

Updated: 2 November 2026. Latest saved market-data endpoint: 30 October 2026.

This document summarizes completed work, user decisions, findings, limitations and proposed next steps. It is not a verbatim conversation transcript or an instruction to execute trades. Proposed development work below has not yet been implemented.

## 1. Objective and confirmed decisions

Reconstruct the BAM equity strategy using real historical data and historical Nifty 200 membership, then investigate what to do with capital during periods when BAM says to hold no stocks.

The user clarified the intended behavior:

1. Review BAM twice monthly, around the 15th and month-end.
2. When BAM switches out of equities, sell the stock portfolio and invest available capital in a liquid parking asset.
3. Hold the parking asset through consecutive no-stock reviews.
4. When BAM permits equities again, sell the parking asset and redeploy the remaining capital into BAM stocks.
5. A 50/50 split means dividing idle capital between two parking choices. It does not mean permanently holding half the portfolio in stocks.
6. Use all historical Nifty 200 members with sufficient history for breadth; do not impose a retrospective liquidity selection rule.
7. Work incrementally, with explicit assumptions and reviewable outputs.

The primary evaluation period became 2022–2026. The user subsequently requested 2016/2017–2020 to test whether the apparent benefit of gold depended on its recent rally. No orders or fund transfers were placed.

## 2. Reconstruction status

The original workbooks were unavailable. This is a fresh reconstruction with declared rules, not a verified reproduction of the original BAM engine. Earlier handoff documents were referenced as `BAM_Research_Conversation_Handoff.md` and `Kite_chat_full_record_28-31Oct2026.md`; do not assume their original Downloads paths still exist.

The old Kite plugin had repeated session-retention problems. A direct connection named `kite_bam` was subsequently verified and used for historical downloads. That past verification does not establish that the session remains valid now. Reuse saved data where possible and verify the connection before new downloads. Do not copy callback tokens or private configuration backups into handoffs or Git.

## 3. Frozen strategy specification

Canonical reference: [FROZEN_RESEARCH_RULES.md](work/FROZEN_RESEARCH_RULES.md).

| Component | Implemented research convention |
| --- | --- |
| Universe | Historical regular Nifty 200 membership reconstructed from official notices |
| Momentum | 0.4 × 63-session return + 0.3 × 126-session return + 0.3 × 252-session return; split/bonus-adjusted prices |
| Alpha | OLS intercept of daily excess stock returns against daily excess Nifty 50 returns over 378 sessions; complete aligned history |
| Risk-free assumption | 6.5% annual; daily rate `(1.065)^(1/252)-1` |
| Selection | Intersection of momentum top 10 and alpha top 10; alphabetical tie-break by stable research symbol |
| Breadth | Mean of six binary tests over eligible members: outperform Nifty 50 over 55 sessions; Wilder RSI(14)>50; close>SMA20, SMA50, SMA100 and SMA200 |
| Breadth eligibility | Sufficient valid history, including 200 valid closes and the relative-return comparison |
| Equity gate | Breadth >=50% and nonempty intersection |
| Allocation | Equal weights across qualifying stocks |
| Signal dates | Last trading close on/before the 15th and last trading close of the month |
| Execution | Next regular trading session's open; separate close-execution sensitivity |
| Starting capital | ₹10,00,000 for each fresh-start comparison |
| Stock costs | 0.175% per side on actual turnover |
| ETF costs | 0.05% per side; 0.10% and 0.20% sensitivities |
| Cash baseline | Zero interest |
| Personal taxes | Excluded |

Corporate actions and dividends are accounted for, with dividends credited on the ex-date as an approximation. Fractional units are permitted. Parking choices remain fixed across intervals; no hindsight-based choice of each interval's winner is allowed. Pair weights drift after the initial 50/50 allocation.

## 4. Data assembled and source treatment

- 3,175 NSE daily sessions were parsed, including warmup data.
- The equity dataset contains 1,036,623 rows across 385 historical research symbols after identity reconciliation.
- 353 securities were mapped to Kite; historical securities without a current mapping were retained using NSE data.
- 1,059 saved stock-history tasks yielded 971,785 unique Kite candles. Identical duplicate candles were removed; empty prelisting windows were checked against NSE observations.
- Historical membership was reconstructed from official notices, including revisions and cancellations. This is not a certified commercial point-in-time membership database.
- Raw NSE prices support equity execution and split-only signal calculations. Kite has broader corporate-action adjustments, so using its adjusted prices indiscriminately could double-count cash flows.
- Kite ETF histories were reconciled with NSE observations. Four missing GoldBeES candles were filled from actual NSE observations with a verified adjacent adjustment scale.
- Missing execution prices are not manufactured. Limited carry-forward is permitted for valuation, not for trade fills.

Key saved inputs include `work/raw_nse_prices.pkl`, `work/reconciled_etf_prices.csv`, `work/etf_nse_observations.csv`, `work/membership_draft.csv`, `work/parsed_entitlements.csv`, and `work/draft_bam_signals.csv`.

## 5. BAM-only results: 2022–2026

Period: 3 January 2022–30 October 2026. Fresh capital: ₹10 lakh.

| Metric | Result |
| --- | ---: |
| Ending portfolio value | ₹33,90,302.50 |
| Net CAGR | 28.82% |
| Gross CAGR | 31.63% |
| Maximum daily-close drawdown | 22.75% |
| Reviews | 116 |
| Cash-regime reviews | 44 |
| Cash intervals | 13 |
| Cash-regime daily closes | 446 of 1,197 |
| Full months with all daily closes in cash | 16 |

**Important correction:** every review had 2–9 momentum/alpha intersection candidates. The no-stock periods were caused by breadth falling below 50%, not by an empty intersection. Saying “BAM requires no equity holdings” is accurate; saying “no stocks passed the ranking criteria” is not.

Annual net returns were approximately 29.74% in 2022, 70.01% in 2023, 26.89% in 2024, 9.72% in 2025 and 10.41% through 30 October 2026. Monthly and quarterly returns are saved with the report.

### Cash intervals

Dates are cash-entry execution through equity-reentry execution, generally at the open.

| Cash entry | Equity reentry / endpoint |
| --- | --- |
| 2022-02-01 | 2022-04-01 |
| 2022-05-02 | 2022-07-18 |
| 2022-10-03 | 2022-11-01 |
| 2023-01-02 | 2023-04-17 |
| 2023-11-01 | 2023-11-16 |
| 2024-03-18 | 2024-04-01 |
| 2024-10-16 | 2024-12-16 |
| 2025-01-01 | 2025-04-01 |
| 2025-08-01 | 2025-09-16 |
| 2025-10-01 | 2025-10-16 |
| 2025-12-16 | 2026-01-01 |
| 2026-01-16 | 2026-04-16 |
| 2026-09-16 | Still open at 2026-10-30 |

## 6. Parking comparison: 2022–2026

Tested cash, GoldBeES, SilverBeES, GILT5YBEES, LTGILTBEES, LIQUIDCASE and all two-ETF 50/50 pairs. Results below are whole-portfolio BAM-plus-parking returns after assumed trading costs, before personal taxes.

| Parking choice | Net CAGR | Maximum drawdown | Ending ₹ lakh |
| --- | ---: | ---: | ---: |
| Cash | 28.82% | 22.75% | 33.90 |
| Gold | 42.17% | 24.44% | 54.54 |
| Silver | 38.74% | 45.01% | 48.49 |
| Gold / silver, 50/50 | 40.88% | 35.10% | 52.19 |
| Gold / liquid ETF, 50/50 | 35.28% | 17.26% | 42.92 |

Gold had the highest full-period CAGR among the tested fixed policies. Its improvement over cash was 13.35 percentage points. It gained in 11 of 12 completed parking intervals, but the final still-open interval lost 7.57%.

SilverBeES was unavailable at the first parking entry. LIQUIDCASE was unavailable at the first five parking entries. Each unavailable allocation remained cash for the entire affected interval. Thus the gold/liquid result includes an earlier gold/cash policy, not an invented liquid-ETF history.

Gold also led the shared metals/gilts comparison beginning 2 May 2022 and the full-period close-execution sensitivity. The later 2024 cohort is a different comparison and must not be substituted for the full 2022 result.

Every full-period choice containing either tested gilt ETF failed the entire-day-volume check on at least one trade. These are not evidence of an executable liquid parking strategy at the modeled capital size. Gold's maximum modeled trade was about 1.30% of a day's volume; this does not establish adequate opening order-book depth.

There were 172 valid comparisons across dates, costs and execution variants. Fifty-five checks passed, including exact cash-baseline reproduction and cost monotonicity. Full tables and interval-level results are saved.

## 7. Earlier-period check: dependence on gold's recent rally

The user questioned whether recent gold appreciation inflated the apparent benefit. Earlier fresh-start runs produced:

| Period | BAM + cash CAGR | BAM + gold CAGR | Cash drawdown | Gold-overlay drawdown |
| --- | ---: | ---: | ---: | ---: |
| 18 Jan 2016–31 Dec 2020 | 18.02% | 24.91% | 19.41% | 23.01% |
| 2 Jan 2017–31 Dec 2020 | 16.77% | 25.42% | 19.41% | 16.85% |
| 18 Jan 2016–31 Dec 2018 | 19.06% | 20.96% | 15.80% | 23.01% |
| 2 Jan 2017–31 Dec 2018 | 17.04% | 20.07% | 14.55% | 15.54% |

The 2016 start is the first saved strategy execution, not 1 January.

Standalone GoldBeES buy-and-hold CAGR, with assumed entry and exit costs:

| Period | Gold ETF CAGR |
| --- | ---: |
| 2016–2020 | 12.91% |
| 2017–2020 | 14.33% |
| 2016–2018 | 5.40% |
| 2017–2018 | 4.55% |
| 2022–30 Oct 2026 | 23.22% |

**Interpretation:** the recent rally materially boosted the result. Gold still helped in earlier samples, but the quieter 2016–2018 sample showed only a 1.90-point CAGR improvement and a worse drawdown. All of 2016–2020 should not be described as stagnant gold performance. The through-2018 slice is an additional diagnostic, not an independently selected out-of-sample test.

Gold made money in 8 of 14 completed cash intervals in the 2016 run and 8 of 13 in the 2017 run. Earlier maximum trade size was 10.48% and 8.61% of daily volume respectively, using raw NSE trade units. Adjusted historical ETF prices must not be combined with unadjusted share volume: doing so initially overstated the capacity ratios by a factor of 100. The earlier report corrects this; returns were unaffected.

Long-gilt comparisons were rejected for a missing executable quote on 16 January 2017. Other modern ETFs lacked comparable full histories. Therefore the earlier finding is gold versus cash, not proof that gold beats every asset or pair.

## 8. Material limitations and unfinished research

1. **Settlement-aware accounting remains unimplemented.** The model assumes immediate full reuse of sale proceeds. Zerodha documents a change from 80% to 100% same-day availability on 7 October 2024. These are conditional full-reinvestment results, not exact historical broker-account returns. [Source](https://support.zerodha.com/category/trading-and-markets/margins/margin-leverage-and-product-and-order-types/articles/sell-holdings-credit)
2. A stock sale followed by an ETF purchase cannot be guaranteed to obtain both recorded opening prices. Actual spreads, depth and sequential execution remain unresolved.
3. Fractional units, proportional costs and ex-date dividend credit are approximations. Exact fixed charges, payment dates and personal taxes are not modeled.
4. Drawdowns use daily closes, not intraday prices. Open final positions are marked to market rather than forcibly liquidated.
5. Gold is an in-sample winner within the tested set. Liquidity does not protect principal, and past performance does not establish a future best choice.
6. Crude futures, direct Treasury bills, deposits and true 1–3-year short-duration funds were not tested. Futures would need contract-roll and margin accounting.
7. Historical membership is reconstructed; strategy fidelity to the unavailable original workbook is unverified.
8. A fresh independent audit remains valuable even though arithmetic and data checks passed.

## 9. Saved deliverables

Paths are relative to this document at the project root.

| Deliverable | Location |
| --- | --- |
| Original broad reconstruction workbook | [BAM_15day_reconstruction.xlsx](outputs/bam_rebuild_20261101/BAM_15day_reconstruction.xlsx) |
| Broad reconstruction report | [BAM_reconstruction_report.md](outputs/bam_rebuild_20261101/BAM_reconstruction_report.md) |
| Broad research data package | [BAM_research_data.zip](outputs/bam_rebuild_20261101/BAM_research_data.zip) |
| BAM-only 2022–2026 report | [BAM_2022_2026_step1.md](outputs/bam_2022_2026_step1/BAM_2022_2026_step1.md) |
| 2022–2026 parking report | [BAM_parking_results.md](outputs/bam_2022_2026_parking/BAM_parking_results.md) |
| 2022–2026 calculations | [BAM_parking_results.zip](outputs/bam_2022_2026_parking/BAM_parking_results.zip) |
| Earlier-period report | [BAM_earlier_period_results.md](outputs/bam_2016_2020_parking/BAM_earlier_period_results.md) |
| Earlier-period calculations | [BAM_earlier_period_results.zip](outputs/bam_2016_2020_parking/BAM_earlier_period_results.zip) |
| Chronological technical checkpoint | [REBUILD_STATUS.md](work/REBUILD_STATUS.md) |

Each focused output folder contains supporting CSVs. The original workbook predates the focused follow-up reports; it is not a consolidated workbook containing every later result. Earlier chronological checkpoint entries may describe work as pending that later entries mark complete.

## 10. Implementation entry points

| Script | Purpose |
| --- | --- |
| `work/build_bam_signals.py` | Frozen strategy signals |
| `work/run_bam_ledger.py` | Stock/cash accounting; supports `--start YYYY-MM-DD` and `--close` |
| `work/summarize_bam_2022.py` | Focused BAM-only results |
| `work/bam_parking_2022.py` | Focused parking simulations |
| `work/report_parking_2022.py` | Parking report and ZIP |
| `work/parking_early_period.py` | Earlier comparisons; reuses the parking function via AST extraction |
| `work/report_early_period.py` | Earlier-period report and ZIP |
| `work/reconcile_etf_prices.py` | ETF source reconciliation |
| `work/reconcile_stock_sources.py` | Stock source comparison |
| `work/build_workbook.mjs` | Existing broad workbook builder |

The current scripts and outputs are research artifacts, not yet a clean production application. Do not overwrite earlier baseline outputs accidentally when refactoring. Some report/package refinements were made after their original generators ran; inspect the saved report and checkpoint before regenerating older deliverables.

## 11. Claude and GPT in VS Code: agreed direction, not implemented setup

The user wants both agents and short incremental tasks, covering foundation, implementation and design. The recommended starting arrangement is:

| Work | Lead | Reviewer |
| --- | --- | --- |
| Requirements and small task specifications | Claude Code | Codex |
| Data pipeline and backtest implementation | Codex | Claude Code |
| Financial correctness | Independent checks by both | Reconcile using explicit rules and evidence |
| Dashboard flows and visual proposals | Claude Code | Codex |
| Dashboard implementation and integration | Codex | Claude Code |

This is a suggested allocation, not a universal claim about which model is superior. No VS Code extension installation or shared agent configuration was performed in this conversation.

Install the official [Codex extension](https://learn.chatgpt.com/docs/codex/ide) and [Claude Code extension](https://code.claude.com/docs/en/vs-code), authenticate separately, and open the same project. Start with one agent editing at a time. Use files and Git checkpoints for handoffs; neither agent automatically shares the other's conversation.

### Proposed shared foundation

These files are proposed and have not been created by this handoff operation:

- `docs/PROJECT_BRIEF.md`: scope and intended user outcomes.
- `docs/STRATEGY_RULES.md`: one authoritative strategy specification.
- `docs/DATA_AND_LIMITATIONS.md`: sources, gaps and approximations.
- `docs/TASKS.md`: small ordered tasks with acceptance criteria.
- `docs/HANDOFF.md`: current changes, checks and next task.
- `AGENTS.md` and `CLAUDE.md`: short agent-specific entry points referring to the shared documents.

### Proposed development order

1. Inventory and consolidate existing work without changing strategy behavior.
2. Reproduce a saved result with one command and record data/configuration versions.
3. Independently audit calculations and signal/execution timing.
4. Implement settlement-aware cash accounting.
5. Improve raw-price capacity checks and execution assumptions.
6. Make date ranges, parking assets, splits and costs configurable.
7. Establish a stable result format for the interface.
8. Design overview, cash-interval and run-details screens.
9. Implement and visually review one screen at a time.

Suggested cycle: Claude specifies one task; Codex implements it; Claude reviews the changes; Codex resolves findings; save a Git checkpoint. Use separate worktrees if concurrent editing is introduced later.

### Small starting prompts

**To Codex:**

> Read BAM_PROJECT_HANDOFF.md and inspect the saved project. Create an inventory and draft the shared foundation documents from the actual code, frozen rules and reports. Separate verified behavior from assumptions and unresolved issues. Preserve data and results. Do not change strategy logic or build the UI.

**To Claude:**

> Review the foundation documents against the code and reports. Identify contradictions, missing definitions and unsupported claims. Write prioritized findings with file references. Do not modify implementation files.

**For one implementation task:**

> Implement only the selected task from docs/TASKS.md. Follow the documented rules, run meaningful acceptance checks, and update docs/HANDOFF.md with changed files, evidence and remaining limitations. Do not start the next task.

## 12. Current stopping point

The requested historical comparisons and Markdown handoff are complete. The main unresolved research issue is historically feasible settlement and execution accounting. The multi-agent development workflow and dashboard remain proposed. Existing data and outputs should be preserved and reused rather than rebuilt from scratch.
