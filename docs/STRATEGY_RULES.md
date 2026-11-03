# BAM strategy rules, lessons and protected baseline

Moved verbatim from CLAUDE.md §3–§6 on 3 Nov 2026. The legacy rules text is kept unchanged in `docs/FROZEN_RESEARCH_RULES.md`. These rules are **frozen** (CLAUDE.md hard rule 4).

## 1. BAM strategy specification (frozen)

A declared fresh reconstruction; the original BAM workbooks were never recovered.

| Component | Rule |
|---|---|
| Universe | Regular Nifty 200 membership on the signal date, reconstructed from NSE index notices (including revisions and cancellations). Merged entities stay separate; aliases only for continuous security identity |
| Momentum score | 0.4 × 63-session return + 0.3 × 126-session + 0.3 × 252-session, on split/bonus-adjusted prices. Top 10 |
| Alpha | OLS intercept of the stock's daily excess returns on Nifty 50 daily excess returns over 378 sessions. Risk-free 6.5%/yr, daily `(1.065)^(1/252) − 1`. Requires complete aligned history. Top 10 |
| Ties | Alphabetical by stable research symbol |
| Selection | Intersection of the momentum top 10 and alpha top 10, equal weight (usually 2–9 stocks) |
| Breadth | Mean of six binary tests across eligible members: 55-session return beats Nifty 50; Wilder RSI(14) > 50; close > SMA20; > SMA50; > SMA100; > SMA200 |
| Breadth eligibility | All contemporaneous members with 200 valid closes, a valid current close and the 55-session comparison. No liquidity screen |
| Equity gate | Hold stocks only if breadth ≥ 50% **and** the intersection is non-empty; otherwise go to parking |
| Review dates | Last trading close on/before the 15th, and last trading close of each month |
| Execution | Next regular session's open. Close execution is a sensitivity test only |
| Capital | ₹10,00,000 per fresh-start comparison; fractional units allowed (research approximation) |
| Costs | Stocks 0.175% per side on actual turnover; ETFs 0.05% per side (0.10% and 0.20% sensitivities) |
| Corporate actions | Accounted for without double-adjusting Kite prices; cash dividends credited on ex-date (approximation). A merged predecessor's price is never assumed equal to its successor's |
| Cash baseline | Zero interest |

### Parking rules

- On a cash signal, sell stocks and buy the parking asset(s) at the next open. Hold through consecutive cash reviews without re-trading. On equity re-entry, sell parking and buy BAM stocks.
- **50/50** means idle cash split equally between two parking assets at entry; weights drift until exit; no rebalancing. It does **not** mean half the portfolio in stocks.
- Parking choice is fixed for the whole test. An asset that didn't exist yet at an entry date stays cash for that interval (no substitutes).
- Compare assets only over common valid histories. Research indices (e.g. G-sec TRI) are reported separately from investable ETFs. Never infer LiquidBeES yield from its near-fixed price.

## 2. Lessons already learned (don't repeat)

- Using today's lists inflated returns by 8–18 points a year. That's why hard rule 2 exists.
- An earlier "BAM monthly 35.8%" was wrong because of membership errors; corrected to 23.7%.
- Mixing adjusted ETF prices with unadjusted volume overstated trade capacity 100×.
- Kite-adjusted prices plus separately credited dividends double-count cash flows. Use raw NSE prices for execution and split-only adjustment for signals.
- The no-stock periods are caused by **breadth < 50%**, not an empty intersection (every 2022–26 review had 2–9 candidates).
- Older "32% gold parking" figures from the Oct-2026 chats are unverified and superseded.

## 3. Protected baseline results

From the legacy reconstruction, 3 Jan 2022 – 30 Oct 2026, ₹10 L start, net of costs, pre-tax. Phase A must reproduce these exactly. Golden source files: `tests/golden/`.

| Parking | Net CAGR | Max drawdown | Ending value |
|---|---:|---:|---:|
| Cash (0%) | 28.82% (gross 31.63%) | 22.75% | ₹33,90,302.50 |
| Gold (GOLDBEES) | 42.17% | 24.44% | ₹54.54 L |
| Silver (SILVERBEES) | 38.74% | 45.01% | ₹48.49 L |
| Gold / Silver 50/50 | 40.88% | 35.10% | ₹52.19 L |
| Gold / Liquid 50/50 | 35.27%¹ | 17.26% | ₹42.92 L |

¹ Corrected from 35.28% on 3 Nov 2026 with the owner's approval (hard rule 10). The exact legacy value is 35.274991%, and the legacy golden report prints 35.27%; 35.28% came from rounding 35.275% again. No result changed. See `docs/HANDOFF.md`, A6 entry.

BAM + cash facts: 116 reviews, 44 cash reviews, 13 cash intervals, 446 of 1,197 daily closes in cash. Annual net: 2022 29.74%, 2023 70.01%, 2024 26.89%, 2025 9.72%, 2026 YTD 10.41%.

Cash intervals (entry → re-entry, at the open): 2022-02-01→04-01; 2022-05-02→07-18; 2022-10-03→11-01; 2023-01-02→04-17; 2023-11-01→11-16; 2024-03-18→04-01; 2024-10-16→12-16; 2025-01-01→04-01; 2025-08-01→09-16; 2025-10-01→10-16; 2025-12-16→2026-01-01; 2026-01-16→04-16; 2026-09-16→open on 2026-10-30.

Earlier periods (BAM + cash → BAM + gold CAGR), data v2²: 2016–2020 18.11% → 25.00%; 2017–2020 16.88% → 25.53%. Legacy (v1): 2016–2020 18.02% → 24.91%; 2017–2020 16.77% → 25.42%; 2016–2018 19.06% → 20.96% (worse drawdown; legacy figure, not recomputed). Gold's recent rally inflates the 2022–26 gain.

² Data v2 (3 Nov 2026, owner-approved re-baseline, hard rule 10) adds 21 corporate actions the legacy parser skipped (3 splits, 18 dividends; A9c, `docs/AUDIT_A9.md`). It changes one review (2017-02-15 drops HINDALCO) and only these four early numbers; every 2022–26 number above is identical under v1 and v2. `bam run` checks v2; `bam run --data-version v1` reproduces the legacy values. See `docs/HANDOFF.md`.

Other findings: gilt ETFs failed volume checks; SilverBeES and LIQUIDCASE missing for early intervals (held as cash).

## 4. Known limitations (to fix in Phases E–F)

1. Settlement not modelled: sale proceeds reused instantly. Zerodha moved from 80% to 100% same-day credit on 7 Oct 2024.
2. Opening-price fills for a stock sale followed by an ETF buy are assumed; order-book depth unverified.
3. Fractional units, proportional costs and ex-date dividends are approximations; drawdowns use daily closes.
4. Membership is reconstructed, not certified; some delisted/merged stocks lack prices.
5. Not yet tested: T-bills, debt funds, fixed deposits.
