# Fresh BAM reconstruction: rules fixed before viewing performance

This is a reconstruction, not a reproduction of an unavailable original engine. No strategy results had been computed when these rules were written.

- Universe: regular historical Nifty 200 membership on the signal date, reconstructed from NSE announcements. Preserve separate historical entities through mergers; use an alias only for continuous security identity. Temporary demerger entitlements require accounting even if the new security lacks ranking history.
- User-selected breadth universe: all contemporaneous members with sufficient observations. Breadth needs 200 valid daily closes, a valid current close, and the 55-session Nifty comparison; no retrospective liquidity screen.
- Momentum: 0.4 times 63-session price return + 0.3 times 126-session return + 0.3 times 252-session return. Split/bonus-adjusted prices. Top 10; break ties alphabetically by stable research symbol.
- Alpha: OLS intercept of stock daily excess price returns against Nifty 50 daily excess price returns over 378 sessions. Annual risk-free rate 6.5%, daily rate (1.065)^(1/252)-1. Require complete aligned return history. Top 10, same tie break.
- Breadth: mean of six binary tests across eligible members: 55-session stock return > Nifty 50 return; Wilder RSI(14)>50; close > SMA20, SMA50, SMA100, SMA200. RSI convention and missing-data rules must be documented and tested.
- Equity permitted when breadth >=50% and intersection of both top-10 lists is nonempty. Hold that intersection equally weighted. Otherwise cash.
- Schedule: last trading close on/before calendar 15th and last trading close of month. Trade at next regular session's open. This is a declared fresh-engine convention, not recovered from the handoff.
- Intended evaluation: first executable signal in 2016 through 30-Oct-2026; 2014-2015 price warmup. Exact valid starting date must be established from coverage and recorded in outputs.
- Capital INR 1,000,000. Stock trading-cost assumption 0.175% per traded side, applied to actual turnover, not full portfolio each rebalance. No personal tax. Fractional units permitted for research; note practical lot/rounding limitation.
- Account for cash dividends and corporate actions without double-adjusting Kite prices. Do not assume a predecessor's price equals its merger successor's. Suspend results where a held position cannot be valued or executed reliably.
- Freeze the stock signals for all cash-parking overlays. 50/50 splits idle cash between two alternatives. Buy equal values on cash entry, allow weights to drift until equity re-entry; no daily rebalancing. Do not re-trade unchanged parking holdings at each intermediate signal.
- Use cash-at-zero baseline and actual historical instruments. Compare asset sets over common valid histories; no silver or growth-liquid ETF history before inception, and no unlabelled substitute. Research index results must be separate from investable ETFs.
- Need documented parking-cost assumptions plus sensitivity, feasible execution/redemption/settlement timing, and total-return treatment. Do not infer LiquidBeES yield from its nearly fixed market price.
- Report interval-level returns and within-interval losses, daily combined NAV, gross/net CAGR, final wealth, drawdowns, turnover/costs, cash usage, incremental rupees, and conditional correlations. Include non-gold pairs, earlier/later comparisons, and clearly labelled sensitivity excluding 2025 (not a tradable contiguous path).
- Do not choose parking winner retrospectively per interval. No unspecified trend-picking overlay. No orders or fund movements.
