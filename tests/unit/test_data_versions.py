"""Entitlement data versions: v1 = legacy file unchanged, v2 = v1 + reviewed corrections (A9c)."""
import pandas as pd
import pytest

from bam.data import store

LEGACY = ("symbol,date,subject,share_multiplier,cash_per_share,review\n"
          "AAA,2016-01-04,Dividend - Rs 2 Per Share,1.0,2.0,\n"
          "BBB,2016-02-01,Dividend - Rs 9..50 Per Share,1.0,0.0,unparsed dividend: Rs 9..50\n")
FIX = ("action,symbol,date,subject,share_multiplier,cash_per_share,source,reason\n"
       "add,CCC,2016-01-15,Fv Splt Frm Rs 10 To Re 1,10.0,0.0,src,why\n"
       "set_cash,BBB,2016-02-01,Dividend - Rs 9..50 Per Share,,9.5,src,why\n")


@pytest.fixture
def raw(tmp_path, monkeypatch):
    (tmp_path / "parsed_entitlements.csv").write_text(LEGACY)
    fix = tmp_path / "fix.csv"
    fix.write_text(FIX)
    monkeypatch.setattr(store, "ENTITLEMENT_CORRECTIONS", fix)
    return tmp_path


def test_v1_is_the_legacy_file(raw):
    e = store.load_entitlements(raw, "v1")
    assert len(e) == 2 and e.cash_per_share.tolist() == [2.0, 0.0]


def test_v2_adds_and_sets_cash_in_date_order(raw):
    e = store.load_entitlements(raw, "v2")
    assert e.symbol.tolist() == ["AAA", "CCC", "BBB"]
    assert e.set_index("symbol").loc["CCC", "share_multiplier"] == 10.0
    assert e.set_index("symbol").loc["BBB", "cash_per_share"] == 9.5
    assert e.set_index("symbol").loc["BBB", "review"] == ""


def test_v2_refuses_a_correction_that_no_longer_fits(raw):
    (raw / "parsed_entitlements.csv").write_text(LEGACY.replace(",1.0,0.0,unparsed", ",1.0,9.5,unparsed"))
    with pytest.raises(ValueError, match="set_cash"):
        store.load_entitlements(raw, "v2")
    (raw / "parsed_entitlements.csv").write_text(LEGACY + "CCC,2016-01-15,Fv Splt Frm Rs 10 To Re 1,10.0,0.0,\n")
    with pytest.raises(ValueError, match="already"):
        store.load_entitlements(raw, "v2")


def test_unknown_version(raw):
    with pytest.raises(ValueError, match="unknown data version"):
        store.load_entitlements(raw, "v3")


def test_the_real_corrections_file_is_well_formed():
    f = pd.read_csv(store.ENTITLEMENT_CORRECTIONS, keep_default_na=False)
    assert store.DATA_VERSION == "v2"
    assert len(f) == 21 and set(f.action) == {"add", "set_cash"}
    add = f[f.action.eq("add")].astype({"share_multiplier": float, "cash_per_share": float})
    assert (add.share_multiplier > 0).all() and (add.cash_per_share >= 0).all()
    assert ((add.share_multiplier != 1) | (add.cash_per_share > 0)).all()
    assert (f[f.action.eq("set_cash")].cash_per_share.astype(float) > 0).all()
    assert f.source.ne("").all() and f.reason.ne("").all()
