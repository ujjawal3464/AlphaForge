# Earlier-period check: BAM with gold parking

The user's concern is supported: gold's standalone annualized return and its incremental contribution to BAM were lower in these earlier periods than in 2022–2026. Gold parking still improved the modeled BAM return, so the recent rally is not the only period in which it helped. This is a historical comparison, not proof of a persistent future advantage.

## Same rules, earlier dates

Each run starts with a fresh ₹10 lakh. Frozen BAM signals, historical Nifty 200 membership, 15th/month-end reviews, next-session opening execution and transaction costs are unchanged. Gold is held only during BAM's cash regime, and sold when BAM returns to stocks. Stock costs are 0.175% per side, gold ETF costs 0.05% per side, before personal taxes. Uninvested cash earns zero. These are whole-portfolio CAGRs and daily-close drawdowns.

The 2016 run starts 18 January 2016, the first saved strategy execution date, and ends 31 December 2020. The 2017 run starts 2 January 2017 and ends 31 December 2020. The 2016 label does not imply a 1 January start.

| Period | Parking | Net CAGR | Maximum drawdown | Ending ₹ lakh |
| --- | --- | --- | --- | --- |
| 2016-2020 | CASH_0 | 18.02% | 19.41% | 22.72 |
| 2016-2020 | GOLDBEES | 24.91% | 23.01% | 30.09 |
| 2017-2020 | CASH_0 | 16.77% | 19.41% | 18.58 |
| 2017-2020 | GOLDBEES | 25.42% | 16.85% | 24.71 |

For comparison, the saved 2022–2026 run returned 28.82% CAGR with cash and 42.17% with gold: a 13.35 percentage-point uplift. The earlier uplift was 6.89 points in 2016–2020 and 8.64 points in 2017–2020. Gold increased drawdown in the 2016 start but reduced it in the 2017 start; the risk result is sensitive to the starting date.

## Was gold stagnant?

This uses GoldBeES buy-and-hold from the opening price on the first date to the final closing price, charging 0.05% on entry and exit. It is a traded gold ETF proxy, not a physical-gold or spot-price return. Full-period gold returns were positive and substantial, so calling all of 2016–2020 stagnant would be inaccurate.

| Start-period label | Slice | Gold ETF CAGR | Gold ETF total return |
| --- | --- | --- | --- |
| 2016-2020 | whole_period | 12.91% | 82.49% |
| 2016-2020 | through_2018 | 5.40% | 16.79% |
| 2017-2020 | whole_period | 14.33% | 70.73% |
| 2017-2020 | through_2018 | 4.55% | 9.27% |
| 2022-2026 | whole_period | 23.22% | 173.63% |

The years through 2018 provide a quieter comparison. Here is the BAM portfolio through that endpoint, with the same original capital and signals. This is an additional diagnostic selected to examine quieter gold performance, not an independently selected out-of-sample test. Any holdings at the endpoint are marked to market, not forcibly liquidated.

| Period | Parking | BAM CAGR | Maximum drawdown |
| --- | --- | --- | --- |
| 2016–2018 | CASH_0 | 19.06% | 15.80% |
| 2016–2018 | GOLDBEES | 20.96% | 23.01% |
| 2017–2018 | CASH_0 | 17.04% | 14.55% |
| 2017–2018 | GOLDBEES | 20.07% | 15.54% |

## Actual parking intervals

The 2016 run includes 14 completed parking intervals and 522 cash-regime daily closes; gold made money in 8 of those 14 intervals. The 2017 run includes 13 completed intervals and 439 cash-regime closes; gold made money in 8 of 13. This is materially less consistent than the 11 positive completed intervals out of 12 in the saved 2022–2026 comparison. Individual interval entry/exit dates and returns are in cash_intervals.csv.

## Sensitivity to costs and execution

The close sensitivity changes both stock and gold execution while keeping signals fixed; compare against its own cash baseline. Higher ETF cost cases keep stock costs unchanged.

| Period | Parking | Execution | ETF cost/side | CAGR | Drawdown |
| --- | --- | --- | --- | --- | --- |
| 2016-2020 | CASH_0 | open | 0.05% | 18.02% | 19.41% |
| 2016-2020 | GOLDBEES | open | 0.05% | 24.91% | 23.01% |
| 2016-2020 | CASH_0 | open | 0.10% | 18.02% | 19.41% |
| 2016-2020 | GOLDBEES | open | 0.10% | 24.56% | 23.05% |
| 2016-2020 | CASH_0 | open | 0.20% | 18.02% | 19.41% |
| 2016-2020 | GOLDBEES | open | 0.20% | 23.86% | 23.12% |
| 2016-2020 | CASH_0 | close | 0.05% | 13.47% | 24.87% |
| 2016-2020 | GOLDBEES | close | 0.05% | 21.92% | 22.19% |
| 2017-2020 | CASH_0 | open | 0.05% | 16.77% | 19.41% |
| 2017-2020 | GOLDBEES | open | 0.05% | 25.42% | 16.85% |
| 2017-2020 | CASH_0 | open | 0.10% | 16.77% | 19.41% |
| 2017-2020 | GOLDBEES | open | 0.10% | 25.01% | 17.19% |
| 2017-2020 | CASH_0 | open | 0.20% | 16.77% | 19.41% |
| 2017-2020 | GOLDBEES | open | 0.20% | 24.20% | 17.85% |
| 2017-2020 | CASH_0 | close | 0.05% | 13.25% | 24.87% |
| 2017-2020 | GOLDBEES | close | 0.05% | 23.43% | 21.28% |

## Liquidity and scope

Gold trades were checked using raw NSE prices and raw volume, not adjusted-price units divided by unadjusted volume. The largest gold transaction was 10.48% of the entire day's volume in the 2016 run, and 8.61% in the 2017 run. No required gold trade exceeded a full day's volume, but these sizes do not prove enough opening liquidity or validate the assumed spread. The 2016 run's maximum is much larger than the recent-period 1.30% figure.

SilverBeES, LIQUIDCASE and the tested five-year gilt ETF do not have comparable histories covering these earlier full periods. Long-gilt and gold/long-gilt comparisons were attempted but rejected because an executable LTGILTBEES price was missing on 16 January 2017. These failures are recorded in validation.json; no opening prices were filled or invented. Therefore this earlier comparison establishes gold versus cash, not gold's superiority over every other investment category or 50/50 combination.

The original full-reinvestment assumption remains: all sale proceeds are assumed reusable immediately. Historical funding restrictions are not simulated. Fractional units, ex-date dividend credit and daily opening fills are research approximations. Taxes, exact fixed charges, opening order-book impact and dividend payment-date availability are not reconstructed. Results must not be described as exact historical broker-account performance.

## Data and validation

Existing saved Kite ETF histories and reconciled NSE stock data were reused. The 2017 BAM baseline was rerun from fresh capital; both execution modes completed without held-price or corporate-action errors. Checks confirm cash matches its corresponding BAM baseline exactly, increasing costs never improves returns, and monthly/quarterly/annual return compounding reproduces ending wealth. Outputs include daily NAV, interval returns, raw-price trade-capacity checks, period returns and standalone gold results. No live account transactions occurred.
