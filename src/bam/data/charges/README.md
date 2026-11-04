# Equity delivery charges table (E2)

`bam.engine.charges` reads the charges on Indian equity delivery trades from a dated, sourced CSV. It never knows a
rate itself (CLAUDE.md hard rule 3). The real table is `equity_delivery.csv` in this folder. It is filled on the
owner's PC from official sources and **is not in Git yet**. No real rate appears anywhere in this repository until
then. The only table in the repo is the synthetic one in `tests/unit/test_charges.py`, and its rates are made up.

This is a Phase E sensitivity input. The frozen ledger and the protected numbers keep their proportional costs
(`bam.engine.costs`). Pre-tax only (hard rule 8): STT and stamp duty are transaction charges here, not income tax.

## Columns

One row = one rate for one component, one side and one period. The header must be exactly these 11 columns (any
order). Every field is required.

| Column | Values | Meaning |
|---|---|---|
| `component` | text, e.g. `stt`, `stamp_duty`, `exchange_txn`, `sebi_fee`, `dp`, `brokerage`, `gst` | Name of the charge. `gst` is reserved (see below). Use the same name in every period. |
| `side` | `buy`, `sell`, `both` | Which side pays it. `both` counts as one buy row and one sell row. |
| `basis` | `value`, `per_order`, `per_scrip_sell_day` | What the rate multiplies: the traded value in rupees, the number of orders, or the number of different scrips sold from the demat account that day. `per_scrip_sell_day` is for sells only. |
| `rate` | number >= 0 | The rate exactly as the source states it, in `unit`. |
| `unit` | basis `value`: `percent`, `per_crore`, `fraction`. Flat bases: `inr` | `percent`: 0.1 means 0.1% of value. `per_crore`: rupees per ₹1 crore of value (rate ÷ 10⁷ per rupee). `fraction`: 0.001 means 0.1%. `inr`: rupees per order or per scrip. |
| `gst_on` | `yes`, `no` | Whether GST is charged on this component. |
| `effective_from` | `YYYY-MM-DD` | First day the rate applies (inclusive). |
| `effective_to` | `YYYY-MM-DD` | Last day the rate applies (inclusive). There is no open end: set the last period's end to the day you last checked the source, and extend it on the next check. |
| `source_url` | `https://…` | Link to the official page or circular. |
| `source_name` | text | Who published it and which document, e.g. a circular number. |
| `checked_on` | `YYYY-MM-DD` | The day this row was checked against the source. |

## GST rule

GST is the row with `component = gst`, `basis = value`, `gst_on = no`. Its rate (usually in `percent`) applies to the
sum of that day's components with `gst_on = yes` on the same side, **not** to the trade value. If any row has
`gst_on = yes`, the table must have a `gst` component.

## Checks (`load_rates` refuses the file if one fails)

1. The header is exactly the columns above, and the file has at least one row.
2. Every row has `source_url` (an http(s) link), `source_name` and `checked_on`.
3. Dates are ISO dates, and `effective_from <= effective_to`.
4. No two rows for the same component and side overlap.
5. No gaps. The table's span runs from its earliest `effective_from` to its latest `effective_to`. Each component and
   side that appears must cover the whole span, day after day. If a charge did not exist yet, add a row at rate 0
   with the source that introduced it.
6. `side`, `basis`, `unit` and `gst_on` take the values above, and `rate` is a number >= 0.

`charges()` refuses a trade date outside the span. It never uses a neighbouring period instead.

## Limits

- Amounts are exact rupees. Contract-note rounding per component isn't modelled.
- DP charges depend on how many different scrips are sold that day. `charges()` takes that count as `scrips_sold`.
  `cost_fn()` charges DP once per sell call, which is exact when the ledger sells each symbol at most once a day.
- One table means one broker's tariff (brokerage, DP). Exchange charges are per exchange. The table should say in
  `source_name` which exchange and broker it uses.

## Example layout (placeholders, not rates)

```
component,side,basis,rate,unit,gst_on,effective_from,effective_to,source_url,source_name,checked_on
stt,both,value,<rate>,percent,no,<from>,<to>,https://<official page>,<publisher and document>,<checked>
stamp_duty,buy,value,<rate>,percent,no,<from>,<to>,https://<official page>,<publisher and document>,<checked>
dp,sell,per_scrip_sell_day,<rate>,inr,yes,<from>,<to>,https://<official page>,<publisher and document>,<checked>
gst,both,value,<rate>,percent,no,<from>,<to>,https://<official page>,<publisher and document>,<checked>
```

Research only, not investment advice. Past results don't predict future returns.
