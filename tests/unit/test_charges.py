"""E2 charges calculator on a SYNTHETIC rate table (fast; no real rates anywhere in this file).

Every rate, component name and link below is made up for testing. The components have ``syn_`` names and the
sources point at ``example.invalid`` so the table can never be mistaken for real charges.
"""
from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from bam.engine import charges as ch

HEADER = ",".join(ch.COLUMNS)
SRC = "https://example.invalid/synthetic,SYNTHETIC test table not a real source,2026-11-04"

# Two periods: 2020 (A) and 2021 (B). Rates change at 2021-01-01 for the turnover tax and the exchange fee.
SYNTHETIC_ROWS = [
    f"syn_turnover_tax,both,value,0.1,percent,no,2020-01-01,2020-12-31,{SRC}",
    f"syn_turnover_tax,both,value,0.2,percent,no,2021-01-01,2021-12-31,{SRC}",
    f"syn_stamp,buy,value,1000,per_crore,no,2020-01-01,2021-12-31,{SRC}",
    f"syn_exchange,both,value,0.005,percent,yes,2020-01-01,2020-12-31,{SRC}",
    f"syn_exchange,both,value,0.00004,fraction,yes,2021-01-01,2021-12-31,{SRC}",
    f"syn_regulator,both,value,10,per_crore,yes,2020-01-01,2021-12-31,{SRC}",
    f"syn_brokerage,both,per_order,20,inr,yes,2020-01-01,2021-12-31,{SRC}",
    f"syn_dp,sell,per_scrip_sell_day,15,inr,yes,2020-01-01,2021-12-31,{SRC}",
    f"gst,both,value,18,percent,no,2020-01-01,2021-12-31,{SRC}",
]


def write_table(tmp_path, rows=SYNTHETIC_ROWS, header=HEADER, name="synthetic_charges_TEST_ONLY.csv"):
    p = tmp_path / name
    p.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return p


@pytest.fixture
def rates(tmp_path):
    return ch.load_rates(write_table(tmp_path))


def replace_row(i, row):
    rows = list(SYNTHETIC_ROWS)
    rows[i] = row
    return rows


# --- loader ----------------------------------------------------------------------------------------------

def test_loads_synthetic_table(rates):
    assert rates.start == date(2020, 1, 1) and rates.end == date(2021, 12, 31)
    assert rates.components == ("syn_turnover_tax", "syn_stamp", "syn_exchange", "syn_regulator",
                                "syn_brokerage", "syn_dp", "gst")
    # ``both`` rows count once per side: 9 rows, 7 of them both-sided.
    assert len(rates.rates) == 9 + 7


def test_overlapping_periods_rejected(tmp_path):
    rows = replace_row(1, f"syn_turnover_tax,both,value,0.2,percent,no,2020-12-31,2021-12-31,{SRC}")
    with pytest.raises(ch.ChargesTableError, match="overlapping periods: lines 2 and 3"):
        ch.load_rates(write_table(tmp_path, rows))


def test_both_row_overlapping_a_one_sided_row_rejected(tmp_path):
    rows = SYNTHETIC_ROWS + [f"syn_stamp,both,value,1,percent,no,2020-01-01,2020-01-31,{SRC}"]
    with pytest.raises(ch.ChargesTableError, match=r"syn_stamp \(buy\) has overlapping periods"):
        ch.load_rates(write_table(tmp_path, rows))


def test_gap_between_periods_rejected(tmp_path):
    rows = replace_row(1, f"syn_turnover_tax,both,value,0.2,percent,no,2021-01-02,2021-12-31,{SRC}")
    with pytest.raises(ch.ChargesTableError, match="gap: 2021-01-01..2021-01-01 between lines 2 and 3"):
        ch.load_rates(write_table(tmp_path, rows))


def test_component_starting_late_or_ending_early_is_a_gap(tmp_path):
    late = replace_row(2, f"syn_stamp,buy,value,1000,per_crore,no,2020-02-01,2021-12-31,{SRC}")
    with pytest.raises(ch.ChargesTableError, match=r"syn_stamp \(buy\) has a gap: starts 2020-02-01"):
        ch.load_rates(write_table(tmp_path, late))
    early = replace_row(2, f"syn_stamp,buy,value,1000,per_crore,no,2020-01-01,2021-06-30,{SRC}")
    with pytest.raises(ch.ChargesTableError, match=r"syn_stamp \(buy\) has a gap: ends 2021-06-30"):
        ch.load_rates(write_table(tmp_path, early))


@pytest.mark.parametrize("field, blank", [
    ("source_url", ",SYNTHETIC test table not a real source,2026-11-04"),
    ("source_name", "https://example.invalid/synthetic,,2026-11-04"),
    ("checked_on", "https://example.invalid/synthetic,SYNTHETIC test table not a real source,"),
])
def test_row_without_sources_rejected(tmp_path, field, blank):
    rows = replace_row(2, f"syn_stamp,buy,value,1000,per_crore,no,2020-01-01,2021-12-31,{blank}")
    with pytest.raises(ch.ChargesTableError, match=f"line 4: {field} is empty"):
        ch.load_rates(write_table(tmp_path, rows))


def test_source_url_must_be_a_link(tmp_path):
    rows = replace_row(2, "syn_stamp,buy,value,1000,per_crore,no,2020-01-01,2021-12-31,"
                          "from memory,SYNTHETIC,2026-11-04")
    with pytest.raises(ch.ChargesTableError, match="not an http"):
        ch.load_rates(write_table(tmp_path, rows))


def test_from_after_to_rejected(tmp_path):
    rows = replace_row(2, f"syn_stamp,buy,value,1000,per_crore,no,2021-12-31,2020-01-01,{SRC}")
    with pytest.raises(ch.ChargesTableError, match="effective_from 2021-12-31 is after effective_to 2020-01-01"):
        ch.load_rates(write_table(tmp_path, rows))


def test_single_day_period_allowed(tmp_path):
    rows = SYNTHETIC_ROWS[:1] + [
        f"syn_turnover_tax,both,value,0.3,percent,no,2021-01-01,2021-01-01,{SRC}",
        f"syn_turnover_tax,both,value,0.2,percent,no,2021-01-02,2021-12-31,{SRC}",
    ] + SYNTHETIC_ROWS[2:]
    r = ch.load_rates(write_table(tmp_path, rows))
    assert ch.charges("buy", 1000, "2021-01-01", r)["syn_turnover_tax"] == pytest.approx(3.0)


def test_header_must_match(tmp_path):
    with pytest.raises(ch.ChargesTableError, match=r"missing \['gst_on'\]"):
        ch.load_rates(write_table(tmp_path, [], header=HEADER.replace(",gst_on", "")))
    with pytest.raises(ch.ChargesTableError, match=r"extra \['note'\]"):
        ch.load_rates(write_table(tmp_path, [r + "," for r in SYNTHETIC_ROWS], header=HEADER + ",note"))


def test_empty_and_missing_files_rejected(tmp_path):
    with pytest.raises(ch.ChargesTableError, match="no rows"):
        ch.load_rates(write_table(tmp_path, []))
    with pytest.raises(ch.ChargesTableError, match="not found"):
        ch.load_rates(tmp_path / "nope.csv")


@pytest.mark.parametrize("row, msg", [
    (f"syn_x,both,value,1,percent,no,2020-01-01,2021-12-31,{SRC}".replace(",both,", ",either,"), "side"),
    (f"syn_x,both,per_trade,1,inr,no,2020-01-01,2021-12-31,{SRC}", "basis"),
    (f"syn_x,both,value,1,inr,no,2020-01-01,2021-12-31,{SRC}", "unit 'inr' does not fit basis 'value'"),
    (f"syn_x,both,per_order,1,percent,no,2020-01-01,2021-12-31,{SRC}", "does not fit basis 'per_order'"),
    (f"syn_x,both,value,1,percent,maybe,2020-01-01,2021-12-31,{SRC}", "gst_on"),
    (f"syn_x,both,value,abc,percent,no,2020-01-01,2021-12-31,{SRC}", "not a number"),
    (f"syn_x,both,value,-1,percent,no,2020-01-01,2021-12-31,{SRC}", ">= 0"),
    (f"syn_x,both,value,nan,percent,no,2020-01-01,2021-12-31,{SRC}", ">= 0"),
    (f"syn_x,both,value,1,percent,no,2020-1-1,2021-12-31,{SRC}", "not an ISO date"),
    (f"syn_x,buy,per_scrip_sell_day,1,inr,no,2020-01-01,2021-12-31,{SRC}", "side 'sell' only"),
    (f"gst,buy,value,1,percent,yes,2020-01-01,2021-12-31,{SRC}", "the gst row needs"),
])
def test_bad_field_values_rejected(tmp_path, row, msg):
    with pytest.raises(ch.ChargesTableError, match=msg):
        ch.load_rates(write_table(tmp_path, SYNTHETIC_ROWS + [row]))


def test_gst_on_without_gst_component_rejected(tmp_path):
    rows = [r for r in SYNTHETIC_ROWS if not r.startswith("gst,")]
    with pytest.raises(ch.ChargesTableError, match="no 'gst' component"):
        ch.load_rates(write_table(tmp_path, rows))


# --- charges: hand-checked trades ------------------------------------------------------------------------

def test_buy_checked_by_hand(rates):
    # ₹1,00,000 bought on 2020-06-15 (period A), one order.
    #   turnover tax 0.1%                  = 100.00
    #   stamp 1000 per crore = 0.01%        =  10.00
    #   exchange 0.005%                     =   5.00   (GST-able)
    #   regulator 10 per crore              =   0.10   (GST-able)
    #   brokerage ₹20 x 1 order             =  20.00   (GST-able)
    #   GST 18% of (5 + 0.10 + 20) = 25.10  =   4.518
    #   total                               = 139.618
    out = ch.charges("buy", 100_000, date(2020, 6, 15), rates)
    expected = {"syn_turnover_tax": 100.0, "syn_stamp": 10.0, "syn_exchange": 5.0, "syn_regulator": 0.1,
                "syn_brokerage": 20.0, "gst": 4.518, "total": 139.618}
    assert list(out) == list(expected)   # table order, gst then total; no DP on a buy
    assert out == pytest.approx(expected)


def test_sell_checked_by_hand(rates):
    # ₹1,00,000 sold on 2021-03-01 (period B), one order, one scrip sold that day.
    #   turnover tax 0.2%                   = 200.00
    #   exchange 0.00004 (fraction)         =   4.00   (GST-able)
    #   regulator 10 per crore              =   0.10   (GST-able)
    #   brokerage ₹20                       =  20.00   (GST-able)
    #   DP ₹15 x 1 scrip                    =  15.00   (GST-able)
    #   GST 18% of 39.10                    =   7.038
    #   total (no stamp on a sell)          = 246.138
    out = ch.charges("sell", 100_000, date(2021, 3, 1), rates, scrips_sold=1)
    assert out == pytest.approx({"syn_turnover_tax": 200.0, "syn_exchange": 4.0, "syn_regulator": 0.1,
                                 "syn_brokerage": 20.0, "syn_dp": 15.0, "gst": 7.038, "total": 246.138})


def test_orders_and_scrips_multiply_flat_charges(rates):
    out = ch.charges("sell", 0, "2020-06-15", rates, orders=3, scrips_sold=2)
    assert out["syn_brokerage"] == pytest.approx(60.0)
    assert out["syn_dp"] == pytest.approx(30.0)
    assert out["gst"] == pytest.approx(0.18 * 90.0)
    assert out["syn_turnover_tax"] == 0.0


# --- period boundaries -----------------------------------------------------------------------------------

@pytest.mark.parametrize("d, tax, exch", [
    (date(2020, 12, 30), 100.0, 5.0),   # period A
    (date(2020, 12, 31), 100.0, 5.0),   # last day of A (effective_to is inclusive)
    (date(2021, 1, 1), 200.0, 4.0),     # first day of B
    (date(2021, 1, 2), 200.0, 4.0),
])
def test_rate_change_boundary(rates, d, tax, exch):
    out = ch.charges("buy", 100_000, d, rates)
    assert out["syn_turnover_tax"] == pytest.approx(tax)
    assert out["syn_exchange"] == pytest.approx(exch)


def test_date_types_accepted(rates):
    a = ch.charges("buy", 100_000, date(2021, 1, 1), rates)
    for d in ("2021-01-01", pd.Timestamp("2021-01-01"), pd.Timestamp("2021-01-01 15:30")):
        assert ch.charges("buy", 100_000, d, rates) == a


# --- GST ----------------------------------------------------------------------------------------------------

def test_gst_only_on_marked_components(rates):
    out = ch.charges("buy", 1_000_000, "2020-06-15", rates)
    gstable = out["syn_exchange"] + out["syn_regulator"] + out["syn_brokerage"]
    assert out["gst"] == pytest.approx(0.18 * gstable)   # turnover tax and stamp are not in the base


def test_gst_follows_gst_on_flag(tmp_path):
    rows = replace_row(0, f"syn_turnover_tax,both,value,0.1,percent,yes,2020-01-01,2020-12-31,{SRC}")
    r = ch.load_rates(write_table(tmp_path, rows))
    out = ch.charges("buy", 100_000, "2020-06-15", r)
    assert out["gst"] == pytest.approx(0.18 * (100 + 5 + 0.1 + 20))


def test_gst_rate_change_applies_by_date(tmp_path):
    rows = [r for r in SYNTHETIC_ROWS if not r.startswith("gst,")] + [
        f"gst,both,value,10,percent,no,2020-01-01,2020-12-31,{SRC}",
        f"gst,both,value,20,percent,no,2021-01-01,2021-12-31,{SRC}",
    ]
    r = ch.load_rates(write_table(tmp_path, rows))
    assert ch.charges("buy", 0, "2020-12-31", r)["gst"] == pytest.approx(2.0)
    assert ch.charges("buy", 0, "2021-01-01", r)["gst"] == pytest.approx(4.0)


# --- refusals ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("d", [date(2019, 12, 31), date(2022, 1, 1), "1990-01-01"])
def test_refuses_dates_outside_span(rates, d):
    with pytest.raises(ValueError, match="outside the charges table span 2020-01-01..2021-12-31"):
        ch.charges("buy", 100_000, d, rates)
    with pytest.raises(ValueError, match="outside"):
        ch.cost_fn(rates)("sell", 100_000, d, "ANY")


@pytest.mark.parametrize("kwargs, msg", [
    (dict(side="short", value=1.0), "side"),
    (dict(side="buy", value=-1.0), ">= 0"),
    (dict(side="buy", value=float("nan")), ">= 0"),
    (dict(side="buy", value=1.0, scrips_sold=1), "sells only"),
    (dict(side="sell", value=1.0, orders=-1), ">= 0"),
])
def test_refuses_bad_arguments(rates, kwargs, msg):
    with pytest.raises(ValueError, match=msg):
        ch.charges(trade_date="2020-06-15", rates=rates, **kwargs)


# --- cost_fn (E1 signature) -----------------------------------------------------------------------------------

def test_cost_fn_matches_charges(rates):
    fn = ch.cost_fn(rates)
    assert fn("buy", 100_000, pd.Timestamp("2020-06-15"), "AAA") == pytest.approx(139.618)
    # A sell pays DP once per call (one scrip sold that day).
    assert fn("sell", 100_000, pd.Timestamp("2021-03-01"), "AAA") == pytest.approx(246.138)
    # Signed notionals are accepted; the symbol does not change the result.
    assert fn("sell", -100_000, "2021-03-01", "BBB") == pytest.approx(246.138)


def test_cost_fn_is_stateless_and_zero_value_is_free(rates):
    fn = ch.cost_fn(rates)
    first = fn("sell", 50_000, "2021-03-01", "AAA")
    assert [fn("sell", 50_000, "2021-03-01", "AAA") for _ in range(3)] == [first] * 3
    assert fn("sell", 0, "2021-03-01", "AAA") == 0.0
    assert fn("buy", 0.0, "2021-03-01", "AAA") == 0.0
