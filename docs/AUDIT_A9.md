# A9 independent audit

Started 3 Nov 2026. Checks the ported engine (`src/bam/`) against the written rules in `docs/STRATEGY_RULES.md` §1, using independent code paths and real data. **Audit only: no rule, engine code or protected number is changed.** Findings that would need a rule change are listed for the owner to decide.

| Part | Scope | Status |
|---|---|---|
| A9a | Formulas: momentum, OLS alpha, Wilder RSI, SMAs, breadth tests and eligibility, top-10 ranking and ties, intersection, equity gate | Done |
| A9b | Membership samples vs NSE index notices; 201-member snapshots; effective-date timing | Done |
| A9c | Costs, cash dividends and split/bonus handling in the ledger; symbol identity | Done (missing entitlements fixed in data v2; demerger rule open) |

---

## A9a — signal formulas (done)

### Method

`src/bam/audit/reference.py` re-implements each rule from the rule text, using deliberately different methods from `bam.signals`:

| Rule | Engine (`bam.signals`) | Reference (`bam.audit.reference`) |
|---|---|---|
| Momentum 0.4 × 63 + 0.3 × 126 + 0.3 × 252 sessions | Shifted whole frames | Point lookups by row |
| Alpha: OLS intercept, 378 excess returns, rf 6.5%/yr | Rolling mean/cov/var moments | `numpy.linalg.lstsq` on [1, x] per window |
| Wilder RSI(14), seed = mean of first 14 changes, restart after gaps | Hand loop, `(avg·13 + x)/14` | Gap-free runs, incremental form `avg += (x − avg)/14` |
| SMA20/50/100/200 | Rolling means | Window means |
| Breadth eligibility | 200 valid closes, current close, valid RSI, close 55 back | **Written rule only** (no RSI condition) |
| Top 10, ties alphabetical | Stable sort of the sorted member list | Sort by (−score, symbol) |

`src/bam/audit/a9_formulas.py` recomputes every review from scratch with the reference code and compares it with the ported engine.

### Results (run `audit_a9_formulas_1`, real data, 259 reviews 2016-01-15 → 2026-10-15)

| Check | Result |
|---|---|
| Member-level comparisons | 51,923 (every member at every review) |
| Momentum | Identical (max relative difference 0) |
| Alpha | Max relative difference 4.4e-10 (least squares vs rolling moments; well within float noise for values ~1e-3) |
| Wilder RSI | Max difference 4.3e-14 RSI points |
| Breadth | Max difference 2.2e-16 |
| Breadth-eligible counts, momentum top 10, alpha top 10, intersection, equity gate | **0 mismatches** in 259 reviews |
| Exact score ties in any review | None, so the alphabetical tie rule never decided a selection |
| Cases where the engine's extra "valid RSI" condition excluded a stock the written rule would include | **0.** It is implied: with 200 consecutive valid closes, RSI is always seeded |
| Members with no price series, or no close on the review date | 0 at every review |
| Breadth-ineligible members per review | Mean 1.7, max 8 (Mar–Jun 2025), consistent with recent listings lacking 200 sessions |

Fast regression test: `tests/unit/test_audit_reference.py` (reference vs engine on random data with gaps, including written-rule vs engine eligibility).

### Findings

1. **The ported formulas implement the written rules.** No discrepancy beyond floating-point noise.
2. The open question from A8a (the RSI condition in eligibility) is settled: never binding in the data, and implied by the 200-close requirement. The rule text can stay as written.
3. Index (Nifty 50) history is complete for every trading day; the loader raises otherwise.

### Not covered by A9a

- Correctness of the **inputs** (adjusted prices, membership, corporate actions): A9b and A9c.
- Point-in-time timing (look-ahead): A10, being done in a separate cloud session.

---

## A9b — Nifty 200 membership vs NSE notices (done)

### Method

`src/bam/audit/a9_membership.py` reads every NSE index press release in `data/raw/legacy/official_notices/` (text extracted from the PDFs). For each notice with a regular "Nifty 200" section it extracts the effective date and the excluded and included symbols, maps old NSE symbols to research symbols (`original_symbol` → `symbol` in the raw price file, 47 aliases, e.g. LTI → LTM, ADANIGAS → ATGL, NIITTECH → COFORGE), and compares them with the change between consecutive snapshots in `membership_draft.csv` on **exactly** that effective date. Notices sharing one date are combined. A residual difference is accepted only if a later notice explains it and the residual equals the expected one exactly; the explanations are written in the script with their source file.

Fast test: `tests/unit/test_audit_membership.py` (parser on synthetic notice text: section boundaries, page-break headers, footnote markers, names like "H.E.G. Ltd.", symbols starting with digits).

### Results (run `audit_a9_membership_7`)

The membership file has 39 snapshots (first 2016-01-01), so 38 changes.

| Outcome | Count | Detail |
|---|---|---|
| Notice lists match the snapshot change exactly, same date | **34** effective dates (38 notices) | Every excluded and included symbol, nothing extra |
| Matches after a later revocation notice | 2 | 2024-03-28: IREDA inclusion revoked, BSE included instead (`ind_prs19032024`). 2024-09-30: IDEA exclusion and CENTRALBK inclusion both revoked (`ind_prs25092024`) |
| Announced but correctly **not** applied | 1 | 2020-03-27 changes were deferred on 23 Mar 2020 (COVID volatility) and then withdrawn (`ind_prs13052020`); a fresh review took effect 2020-06-26, which matches |
| Snapshot change with a notice that is not a Nifty 200 section | 1 | 2024-08-30: TATAMTRDVR excluded (DVR shares cancelled, `ind_prs23082024_1`) |
| Snapshot change **not verifiable** from the archive | 1 | 2021-09-30 (6 in, 6 out): the semi-annual notice `ind_prs23082021.pdf` is an image PDF with no text layer. Needs OCR or the NSE constituent file for that date |

Unmatched mismatches: **0**. Every change happens on the notice's effective date, never earlier, so the membership has no look-ahead from announcements (announcements come 2–6 weeks before the effective date).

### 201-member snapshots

19 of 39 snapshots have 201 members, exactly the periods Tata Motors DVR (TATAMTRDVR) was in the index alongside TATAMOTORS: 2016-04-01 to 2020-06-25 (excluded 2020-06-26) and 2023-09-29 to 2024-08-29 (excluded 2024-08-30). NSE counts companies, not share classes: the 22 Feb 2016 notice says the Nifty 100 "shall have 101 securities" on account of the DVR inclusion. **201 is correct, not a data error.**

### Demerger dummies

Four notices (`ind_prs19052025`, `ind_prs28112025`, `ind_prs20022026_1`, `ind_prs23042026`) add a temporary dummy entry at zero price for a demerged company (ABLBL, Kwality Wall's, Vedanta's demerged units) and remove it after listing. The membership file does not include these; this matches the rule's "regular" membership, since a dummy cannot be priced or traded. A later regular inclusion (e.g. VAML on 2026-09-30) does appear and matches its notice.

### Findings

1. **The reconstructed membership matches the NSE notices** on every change that can be checked (36 of 38), with the right effective dates, alias mapping, revocations and the 2020 deferral.
2. 201-member snapshots are correct (DVR share class).
3. Open: 2021-09-30 cannot be checked from the archive. Low risk (the snapshots on either side match their notices), but worth confirming with OCR or NSE's historical constituent list. No engine or rule change is needed.
4. The first snapshot (2016-01-01) is the starting list and has no notice to compare with.

---

## A9c — costs, dividends, splits/bonuses and symbol identity (done)

### Method

`src/bam/audit/a9_ledger.py` (about 75 s) checks the inputs and the ledger arithmetic with independent code, then estimates the effect of what it finds. The estimates run **in memory only**: `data/raw/`, the engine and the protected baseline are unchanged.

1. **Entitlements vs the NSE source.** A separate parser re-reads every subject in `relevant_corporate_actions.csv` (6,447 rows): dividends, splits ("from Rs A to Rs B"), bonuses (a:b) and combinations. Its results are compared with `parsed_entitlements.csv` (5,466 rows).
2. **Multipliers vs the market.** On each split/bonus ex-date, the raw overnight gap (previous close ÷ ex-date open) is compared with the multiplier. Every raw overnight move over 35% must have an entitlement row.
3. **Ledger arithmetic, all 12 ledgers.** The audit rebuilds units from the ledger's own trades and the multipliers, without the engine. It then checks:
   - cost = |notional| × rate on every trade, plus the daily cost and turnover totals
   - cash continuity (previous cash + dividends − notional − cost)
   - equity value = units × raw close, and NAV = cash + equity value
   - every dividend receipt = units held × cash per share, on every held ex-date
   - full investment and equal weight after each rebalance
4. **Parking ETF costs.** The 2022–26 study is re-simulated for every single ETF and pair, both fills and all three cost levels. It checks that fee = notional × rate and that each buy leg plus its fee uses exactly its share of the parked capital.
5. **Symbol identity.** At every switch of NSE symbol inside one research symbol, the audit checks the ISIN, consecutive sessions and price continuity. ISIN changes inside a symbol are also checked against splits.

Fast tests: `tests/unit/test_audit_ledger.py` (parser cases, including the misspelt subjects found here, and the market check).

### Results (run `audit_a9_ledger_4`)

| Check | Result |
|---|---|
| Stock costs, 12 ledgers | **Exact**: 0.175% per side (net) and 0 (gross) on actual turnover; daily totals, cash continuity and NAV identity hold to rounding |
| Dividends credited by the ledger | **All exact**: 40 receipts (2016 open net ₹2.41 L), each = units × cash per share on the ex-date; none missing for a held stock with an entitlement row |
| Splits/bonuses on held units | **Exact**: equity value = rebuilt units × raw close every day (relative error < 1e-9) |
| After each equity rebalance | Cash 0 and equal weights (spread 0) |
| Parking ETF costs (90 runs, 3,390 trades) | **Exact**: max fee error ₹1e-9; buy legs use exactly their equal share |
| Split/bonus multipliers vs market (210 ex-dates) | **All consistent**; median gap error 1.2%. The 3 same-day split+bonus pairs (BAJAJFINSV 2022, 360ONE 2023, BAJFINANCE 2025) are combined correctly |
| Symbol aliases (47 switches) | **All continuous**: same ISIN on both sides, price within 3.5%, consecutive sessions (AVANTI → AVANTIFEED 2015 has a 50-session trading gap, same ISIN and price). TATAMOTORS → TMPV keeps its ISIN; the 14 Oct 2025 demerger is a separate event (below) |

### Findings needing the owner

**1. Missing entitlements (input error).** The legacy parser skipped 21 actions whose NSE subjects are abbreviated or misspelt ("Fv Splt Frm", "Int Div", "Divided", "Dividned", "Ividend", "Rs 62..50").

- **3 face-value splits are missing:**
  - SOLARINDS, 13 Jul 2016 (×5)
  - KARURVYSYA, 17 Nov 2016 (×5)
  - JSWSTEEL, 4 Jan 2017 (×10)

  Each shows as an unexplained 80–90% overnight drop in raw prices, and NSE issued a new ISIN the next day, which confirms the split. The signals therefore treat these as real crashes, for up to 378 sessions.
- **18 cash dividends are missing** (2014–2020; NESTLEIND ₹135, ABBOTINDIA ₹35, GLAXO ₹62.50, WELSPUNIND ₹6 and others).
- **No held position was affected.** The ledger never held any of these stocks on those ex-dates, so no ledger number is wrong.
- **Effect on results, with the corrections applied in memory:**
  - One review changes: 2017-02-15 drops HINDALCO (5 stocks instead of 6).
  - The 2016 and 2017 net CAGRs rise by about 0.05 points (30.68% → 30.73%, 31.42% → 31.47%).
  - The close-fill versions fall by 0.01–0.02 points.
  - Max drawdowns are unchanged.
  - **The protected 2022–26 numbers are unchanged** (28.82%), as are all reviews after 2017-02-15.
- **Fixed (3 Nov 2026, owner-approved):** data version v2 applies the 21 corrections from `src/bam/data/corrections/entitlements_v2.csv` in memory; `data/raw/` is unchanged. `bam run` now uses v2 and checks the re-baselined early-period numbers (`docs/STRATEGY_RULES.md` §3). This audit and the golden tests still run on v1.

**2. Demergers and rights issues are not adjusted in the signal prices (rule gap).** The rule adjusts signal prices for splits and bonuses only. 101 entitlement rows are flagged for review: demergers, schemes of arrangement and rights issues. The ledger stops if one hits a held stock, and that never happens.

- **The signals still see the price drop as a loss.** For example, TATAMOTORS (TMPV) fell 39% overnight on its 14 Oct 2025 demerger, and VEDL, SIEMENS, RAYMOND and others show 40–70% drops.
- **Sensitivity, not data.** Each demerger was adjusted using its raw ex-date gap as a stand-in factor (34 demergers). This stand-in includes that day's market move.
  - 6 reviews change (2017-02, 2021-02/03, 2026-05/06). The demerged stocks (TATACHEM, VEDL) get selected more often.
  - Net CAGRs fall by about 0.5–0.9 points: 2016 30.68% → 29.99%, 2022–26 28.82% → 28.29%.
- **Decision for the owner:** whether to add a demerger adjustment rule. The proper factor needs the scheme terms and the new entity's listed value. That is a rule change and needs a re-test.

**3. Minor.** The NSE source lists the IDFC demerger (29 Sep 2015) 14 times; it is one event. Rights issues are not adjusted either, but their ex-date drops are smaller (5–40%). Buybacks are voluntary and correctly ignored.

### Conclusion of A9

- **The formulas (A9a), the membership (A9b) and the ledger arithmetic (A9c) are all correct.**
- The open items are input-data issues: missing entitlements, the unadjusted demergers and one unverifiable membership date.
- All are within ±0.9 CAGR points, and none changes the protected 2022–26 numbers, except the demerger sensitivity (−0.5 points), which would need a rule change.
