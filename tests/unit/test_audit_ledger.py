"""A9c independent corporate-action parser and market check on synthetic data (no data needed)."""
import pandas as pd
import pytest

from bam.audit.a9_ledger import market_check, parse_subject


@pytest.mark.parametrize("subject, mult, cash", [
    ("Fv Splt Frm Rs 10 To Re 1", 10.0, 0.0),
    ("Face Value Split (Sub-Division) - From Rs 5/- Per Share To Re 1/- Per Share", 5.0, 0.0),
    ("Bonus 1 : 1 / Face Value Split From Rs 10/- Each To Rs 2/- Each", 10.0, 0.0),
    ("Bonus 1:4", 1.25, 0.0),
    ("Scheme Of Arrangement - Bonus Ncrps 4:1", 1.0, 0.0),
    ("Scheme Of Arrangement - Bonus Debentures 1:1", 1.0, 0.0),
    ("Rights 7:50 @ Premium Rs.59/- Per Equity Share", 1.0, 0.0),
    ("Annual General Meeting/Dividend - Rs 62..50/- Per Share", 1.0, 62.5),
    ("Int Div Rs 4 Per Sh", 1.0, 4.0),
    ("Annual General Meeing/Ividend - Rs 6 Per Share", 1.0, 6.0),
    ("Agm/Spl Div- Rs.5/- Div-7.5/-", 1.0, 12.5),
    ("Dividend - Rs 35 Per Share & Special Dividend Of Rs 100 Per Share/ Special Dividend Of Rs 30", 1.0, 165.0),
    ("Interim Div - Rs 6/- Per Share + Face Value Split (Sub-Division) - From Rs 10/- Per Share To Re 1/- Per Share",
     10.0, 6.0),
    ("Annual General Meeting", 1.0, 0.0),
])
def test_parse_subject(subject, mult, cash):
    assert parse_subject(subject) == pytest.approx((mult, cash))


def test_market_check_flags_unexplained_gap_and_accepts_listed_split():
    days = pd.bdate_range("2020-01-01", periods=4)
    raw = pd.DataFrame({"symbol": ["A"] * 4 + ["B"] * 4, "date": list(days) * 2,
                        "open": [100, 101, 20.5, 21, 50, 50, 10, 10],
                        "close": [100, 102, 20.6, 21, 50, 50, 10, 10]})
    ent = pd.DataFrame({"symbol": ["A"], "date": [days[2]], "share_multiplier": [5.0], "cash_per_share": [0.0]})
    m = market_check(raw, ent)
    assert m["inconsistent"].empty
    assert m["unexplained_raw_gaps"].symbol.tolist() == ["B"]
