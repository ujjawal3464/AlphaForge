# BAM: investing only during no-stock intervals

Gold had the highest historical return among the fixed parking choices tested from 3 January 2022 to 30 October 2026. This is a conditional research result after assumed transaction costs, before personal taxes. It is not a fully settlement-constrained replication of a broker account.

## What was tested

Start with ₹10 lakh. Keep the frozen BAM stock selection, historical Nifty 200 membership and twice-monthly review rules unchanged. Review on the last trading day on or before the 15th and month-end, and act at the next session's opening price. When BAM switches to its cash regime, sell stocks and buy the selected parking ETF(s). Hold through consecutive cash reviews. When BAM returns to equities, sell parking holdings and redeploy the remaining capital into the BAM portfolio. A 50/50 choice splits only the capital available during cash intervals; it is not a permanent stock/ETF mix. Asset weights may drift between entry and exit.

There were 13 cash intervals (12 completed and one open at the endpoint), covering 446 daily closes out of 1,197 sessions. These intervals came from the breadth gate falling below 50%; the momentum/alpha shortlist itself was never empty. Reviews had 2–9 intersection candidates. Thus “BAM says hold no stocks” is accurate, but “no stock passed any selection test” is not.

The choices are fixed across intervals. We did not pick each interval's best-performing asset after seeing its return. The winner was identified after comparing the completed backtests, so it is an in-sample winner, not a forecast.

## Full-period results

CAGR is the annualized return of the entire BAM-plus-parking portfolio. Drawdown is its largest daily-close decline from an earlier peak, not the parking asset's standalone decline. Ending values are in lakh rupees.

| Parking choice | Net CAGR | Maximum drawdown | Ending ₹ lakh | Prelisting fallback legs | Volume diagnostic |
| --- | --- | --- | --- | --- | --- |
| Gold | 42.17% | 24.44% | 54.54 | 0 | No daily-volume failure |
| Gold / Silver (50/50) | 40.88% | 35.10% | 52.19 | 1 | No daily-volume failure |
| Silver | 38.74% | 45.01% | 48.49 | 1 | No daily-volume failure |
| Gold / 5-year gilt ETF (50/50) | 36.93% | 15.79% | 45.52 | 0 | Fails daily-volume check |
| Gold / Long gilt ETF (50/50) | 36.54% | 15.76% | 44.89 | 0 | Fails daily-volume check |
| Silver / 5-year gilt ETF (50/50) | 35.80% | 25.48% | 43.72 | 1 | Fails daily-volume check |
| Silver / Long gilt ETF (50/50) | 35.39% | 25.76% | 43.09 | 1 | Fails daily-volume check |
| Gold / Liquid ETF (50/50) | 35.27% | 17.26% | 42.92 | 5 | No daily-volume failure |
| Silver / Liquid ETF (50/50) | 34.22% | 25.47% | 41.33 | 6 | No daily-volume failure |
| 5-year gilt ETF | 31.61% | 22.36% | 37.59 | 0 | Fails daily-volume check |
| 5-year gilt ETF / Long gilt ETF (50/50) | 31.24% | 21.29% | 37.08 | 0 | Fails daily-volume check |
| Long gilt ETF | 30.85% | 20.22% | 36.56 | 0 | Fails daily-volume check |
| 5-year gilt ETF / Liquid ETF (50/50) | 29.96% | 23.76% | 35.38 | 5 | Fails daily-volume check |
| Long gilt ETF / Liquid ETF (50/50) | 29.59% | 22.71% | 34.90 | 5 | Fails daily-volume check |
| Uninvested cash | 28.82% | 22.75% | 33.90 | 0 | No daily-volume failure |
| Liquid ETF | 28.31% | 25.16% | 33.27 | 5 | No daily-volume failure |

Gold raises modeled CAGR from 28.82% to 42.17%, an increase of 13.35 percentage points. ₹10 lakh becomes ₹54.54 lakh rather than ₹33.90 lakh, a difference of approximately ₹20.64 lakh. Maximum drawdown increases from 22.75% to 24.44%. Silver and the gold/silver split had lower full-period returns and substantially larger drawdowns than gold alone.

Gold/liquid ETF has a smaller modeled drawdown, but the full-period result includes gold/cash before the liquid ETF became available. It is not a continuous 2022–2026 gold/liquid ETF investment.

## Gold's returns during the actual cash intervals

These are parking-only returns, after assumed ETF transaction costs. They exclude BAM stock returns. The last interval is marked to market and does not include an unexecuted final sale fee.

| Parking entry | Exit or endpoint | Gold parking return |
| --- | --- | --- |
| 2022-02-01 | 2022-04-01 | 3.42% |
| 2022-05-02 | 2022-07-18 | -1.94% |
| 2022-10-03 | 2022-11-01 | 0.02% |
| 2023-01-02 | 2023-04-17 | 8.92% |
| 2023-11-01 | 2023-11-16 | 2.02% |
| 2024-03-18 | 2024-04-01 | 4.94% |
| 2024-10-16 | 2024-12-16 | 0.23% |
| 2025-01-01 | 2025-04-01 | 16.40% |
| 2025-08-01 | 2025-09-16 | 9.28% |
| 2025-10-01 | 2025-10-16 | 7.83% |
| 2025-12-16 | 2026-01-01 | 0.71% |
| 2026-01-16 | 2026-04-16 | 6.29% |
| 2026-09-16 | 2026-10-30 (still invested) | -7.57% |

Gold gained in 11 of 12 completed intervals. However, the final still-open interval lost 7.57%. Parking can reduce the capital available for the next BAM equity purchase; liquidity does not preserve principal.

## Inception and liquidity checks

- SilverBeES was unavailable at the first parking entry on 1 February 2022. That allocation stayed in cash for the whole first interval. LIQUIDCASE was unavailable at the first five parking entries. For a pair, only the unavailable leg stays cash. No pre-inception returns were fabricated.
- In the shared metals/gilts comparison starting 2 May 2022, gold still ranked first: CAGR 42.92%, versus 42.06% for gold/silver and 29.54% for cash. All three start afresh with ₹10 lakh at this later date.
- The largest modeled GoldBeES trade was approximately 1.30% of the entire day's reported volume. That is a useful first screen, not proof that the opening quote had enough executable depth.
- Every combination containing either tested gilt ETF exceeded the entire day's reported volume on at least one modeled trade in the full-period test. Their attractive price-only results are not suitable evidence of a fully liquid parking policy at this portfolio size. Five-year and long-duration gilts also carry interest-rate risk.
- ETF volume and opening-price availability do not establish the bid/ask spread or sequential execution price. The assumed opening fills for a stock sale and subsequent ETF purchase cannot be guaranteed simultaneously.

## Cost and execution sensitivity

Stock transactions use 0.175% per side on turnover. The primary ETF assumption is 0.05% per side, including an allowance for trading friction, with 0.10% and 0.20% alternatives. These are proportional research assumptions, not a reconstruction of each contract note or all fixed charges. Fund-level expenses are reflected in traded prices; personal capital-gains taxes are excluded. The close-fill sensitivity changes both stock and ETF fills while leaving review signals unchanged.

| Parking choice | Execution price | ETF cost per side | Net CAGR | Maximum drawdown |
| --- | --- | --- | --- | --- |
| Uninvested cash | open | 0.05% | 28.82% | 22.75% |
| Gold | open | 0.05% | 42.17% | 24.44% |
| Gold / Silver (50/50) | open | 0.05% | 40.88% | 35.10% |
| Uninvested cash | open | 0.10% | 28.82% | 22.75% |
| Gold | open | 0.10% | 41.80% | 24.44% |
| Gold / Silver (50/50) | open | 0.10% | 40.53% | 35.10% |
| Uninvested cash | open | 0.20% | 28.82% | 22.75% |
| Gold | open | 0.20% | 41.07% | 24.44% |
| Gold / Silver (50/50) | open | 0.20% | 39.83% | 35.10% |
| Uninvested cash | close | 0.05% | 24.58% | 21.89% |
| Gold | close | 0.05% | 39.50% | 24.44% |
| Gold / Silver (50/50) | close | 0.05% | 35.47% | 34.97% |

Gold remains the highest-CAGR choice in the full-period close-fill comparison. Compare close-fill gold with close-fill cash, because stock execution also changes. Removing 2025 returns from the daily series also leaves gold ahead of cash; that stitched comparison is a concentration diagnostic, not a tradable alternative period.

## Important execution limitation

The model assumes all sale proceeds can be reused immediately throughout the historical period. Zerodha states that same-day availability changed from 80% to 100% on 7 October 2024; before that, the remaining 20% became available the next trading day. The earlier restriction has **not** been simulated here. Consequently, the reported 2022–2026 numbers are a hypothetical full-reinvestment comparison, not historically executable account returns with zero external funding. A settlement-aware ledger is still needed to quantify the effect of that restriction.

Source: [Zerodha's sale-proceeds availability explanation](https://support.zerodha.com/category/trading-and-markets/margins/margin-leverage-and-product-and-order-types/articles/sell-holdings-credit).

Additional approximations: fractional units; dividends credited on the ex-date rather than payment date; daily-close drawdowns rather than intraday losses; no exact opening order-book simulation; no final forced liquidation. Cash means zero interest. Historical regular Nifty 200 membership is reconstructed from official notices, rather than a certified commercial point-in-time database. Raw NSE equity prices support the stock accounting and Kite prices support ETF histories, with the saved source reconciliation explaining adjustments and gaps.

## Scope and conclusion

This comparison covers gold, silver, two government-bond ETFs, a liquid ETF, all their 50/50 pairs, and cash. It does not establish a maximum across every asset class. Crude futures, direct Treasury bills, deposits and untested mutual funds are outside this run; futures would require contract-roll and margin accounting rather than a spot-price substitute.

Gold is the strongest historical return candidate within the tested set. Gold/liquid is a lower-drawdown candidate with a shorter genuine two-ETF history. Neither is a capital guarantee. The gilt results fail the full-period volume screen. Treat these findings as asset-selection evidence pending settlement-aware execution validation.

## Saved outputs and validation

The accompanying CSVs contain all 172 cost/date/execution comparisons, daily NAV, monthly/quarterly/annual returns, cash-interval returns, individual parking trades and volume checks, and every prelisting fallback. There were zero missing-price comparison failures. Fifty-five checks passed, including exact cash-baseline reproduction and monotonic cost sensitivity. The archive includes the comparison and report scripts. No account orders were placed.
