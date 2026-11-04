"""Fast tests of the D1 Portfolio agent on synthetic holdings only (no real holdings, no Kite call)."""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lookahead"))
from _lookahead_market import make_inputs  # noqa: E402

from bam.agents import portfolio as pf  # noqa: E402
from bam.agents import verifier as vf  # noqa: E402
from bam.agents.findings import FindingsStore  # noqa: E402
from bam.agents.sources import (HOLDINGS_SOURCE_NAME, canonical_value, parse_run_source_url,  # noqa: E402
                                resolve_pointer)
from bam.analytics.snapshot import build_snapshot  # noqa: E402

T0 = datetime(2026, 11, 3, 13, 30, tzinfo=timezone.utc)   # 19:00 IST
RUN = "2026-11-03"
AS_OF = "2026-11-03"
BANNED = re.compile(r"\b(" + "|".join(re.escape(w) for w in pf.BANNED_WORDS) + r")\b", re.IGNORECASE)


def row(sym, qty, avg, last, close=None, exchange="NSE", **over):
    """A synthetic Kite get_holdings row. ``pnl`` is Kite's figure: (last - avg) x qty when priced."""
    r = {"tradingsymbol": sym, "exchange": exchange, "isin": f"SYNTHETIC-{sym}", "quantity": qty,
         "average_price": avg, "last_price": last, "close_price": close if close is not None else last,
         "pnl": (last - avg) * qty if last else 0.0, "day_change": 0.0,
         "t1_quantity": 0, "product": "CNC"}   # keys Kite also returns; ignored
    r.update(over)
    return r


# Hand-checked 3-stock example:
#   AAA 10 x 100 -> 120: cost 1000, value 1200, pnl  +200, pnl% +20%
#   BBB  5 x 200 -> 160: cost 1000, value  800, pnl  -200, pnl% -20%
#   CCC 20 x  50 -> 100: cost 1000, value 2000, pnl +1000, pnl% +100%
#   total value 4000, cost 3000, pnl 1000 (33.33%); weights CCC .5, AAA .3, BBB .2; HHI .25+.09+.04 = .38
THREE = [row("AAA", 10, 100.0, 120.0), row("BBB", 5, 200.0, 160.0), row("CCC", 20, 50.0, 100.0)]


@pytest.fixture(scope="module")
def bam_snap():
    """A real ``bam snapshot`` of the synthetic market, as it reads back from snapshot.json."""
    return json.loads(json.dumps(build_snapshot(make_inputs(), "2016-02-29", "v2", "abc1234")))


@pytest.fixture
def store(tmp_path):
    s = FindingsStore(tmp_path / "findings.db")
    s.start_run(RUN, started_at=T0)
    return s


def by_symbol(snap):
    return {h["tradingsymbol"]: h for h in snap["holdings"]}


# --- arithmetic ---------------------------------------------------------------------------------------

def test_three_stock_arithmetic_by_hand():
    s = pf.holdings_snapshot(THREE, AS_OF, None)
    assert [h["tradingsymbol"] for h in s["holdings"]] == ["CCC", "AAA", "BBB"]   # by value, largest first
    h = by_symbol(s)
    assert (h["AAA"]["cost"], h["AAA"]["value"], h["AAA"]["pnl"]) == (1000.0, 1200.0, 200.0)
    assert (h["BBB"]["cost"], h["BBB"]["value"], h["BBB"]["pnl"]) == (1000.0, 800.0, -200.0)
    assert (h["CCC"]["cost"], h["CCC"]["value"], h["CCC"]["pnl"]) == (1000.0, 2000.0, 1000.0)
    assert h["AAA"]["pnl_pct"] == pytest.approx(0.2) and h["BBB"]["pnl_pct"] == pytest.approx(-0.2)
    assert h["CCC"]["pnl_pct"] == pytest.approx(1.0)
    assert {k: h[k]["weight"] for k in h} == pytest.approx({"AAA": 0.3, "BBB": 0.2, "CCC": 0.5})
    t = s["totals"]
    assert (t["holdings"], t["priced"], t["unpriced"]) == (3, 3, 0)
    assert (t["value"], t["cost"], t["pnl"], t["cost_unpriced"]) == (4000.0, 3000.0, 1000.0, 0)
    assert t["pnl_pct"] == pytest.approx(1 / 3)
    assert h["AAA"]["kite_pnl"] == 200.0 and h["AAA"]["quantity"] == 10
    assert (s["kind"], s["as_of"], s["currency"]) == (pf.KIND, AS_OF, "INR")
    assert s["disclaimer"] == "Research only, not investment advice. Past results don't predict future returns."


def test_snapshot_is_strict_json_and_has_no_extra_kite_keys():
    s = pf.holdings_snapshot(THREE, AS_OF, None)
    assert json.loads(json.dumps(s, allow_nan=False)) == s
    assert all("t1_quantity" not in h and "product" not in h for h in s["holdings"])


def test_sector_caveat_and_no_sector_field():
    s = pf.holdings_snapshot(THREE, AS_OF, None)
    assert any("no sector" in c for c in s["caveats"])
    assert "sector" not in json.dumps({k: v for k, v in s.items() if k != "caveats"}).lower()


def test_kite_pnl_disagreement_is_a_caveat():
    s = pf.holdings_snapshot([row("AAA", 10, 100.0, 120.0, pnl=150.0)], AS_OF, None)
    assert by_symbol(s)["AAA"]["pnl"] == 200.0                     # value minus cost, not Kite's 150
    assert any(c.startswith("Kite's pnl is missing or differs") and "AAA" in c for c in s["caveats"])
    assert not any("Kite's pnl" in c and "differs" in c for c in pf.holdings_snapshot(THREE, AS_OF, None)["caveats"])


# --- concentration ------------------------------------------------------------------------------------

def test_concentration_three_stocks():
    c = pf.holdings_snapshot(THREE, AS_OF, None)["concentration"]
    assert (c["largest_symbol"], c["largest_weight"]) == ("CCC", 0.5)
    assert c["top5_weight"] == pytest.approx(1.0) and c["top5_symbols"] == ["CCC", "AAA", "BBB"]
    assert c["herfindahl"] == pytest.approx(0.38)


def test_concentration_top5_of_seven():
    # Values 700, 600, ..., 100 (total 2800): top 5 = 2500/2800; HHI = sum(v^2)/2800^2 = 1,400,000/7,840,000.
    rows = [row(f"S{v}", 1, 1.0, float(v)) for v in (100, 700, 300, 500, 200, 600, 400)]
    c = pf.holdings_snapshot(rows, AS_OF, None)["concentration"]
    assert (c["largest_symbol"], c["largest_weight"]) == ("S700", pytest.approx(0.25))
    assert c["top5_symbols"] == ["S700", "S600", "S500", "S400", "S300"]
    assert c["top5_weight"] == pytest.approx(2500 / 2800)
    assert c["herfindahl"] == pytest.approx(1_400_000 / 7_840_000)


def test_single_holding_is_fully_concentrated():
    c = pf.holdings_snapshot([row("ONE", 3, 10.0, 12.0)], AS_OF, None)["concentration"]
    assert (c["largest_weight"], c["top5_weight"], c["herfindahl"]) == (1.0, 1.0, 1.0)


def test_empty_holdings():
    s = pf.holdings_snapshot([], AS_OF, None)
    assert s["totals"]["value"] is None and s["concentration"]["largest_weight"] is None
    assert "No holdings were given." in s["caveats"]


# --- missing prices -----------------------------------------------------------------------------------

@pytest.mark.parametrize("last", [None, 0, 0.0, float("nan"), -5.0, "120"])
def test_missing_price_gets_no_value_and_no_carry_forward(last):
    rows = THREE + [row("DDD", 7, 10.0, 0.0, close=11.0, last_price=last, pnl=0.0)]
    s = pf.holdings_snapshot(rows, AS_OF, None)
    d = by_symbol(s)["DDD"]
    assert s["holdings"][-1] is d                                   # unpriced last
    assert (d["priced"], d["last_price"], d["value"], d["pnl"], d["pnl_pct"], d["weight"]) == (
        False, None, None, None, None, None)
    assert d["close_price"] == 11.0 and d["cost"] == 70.0           # close_price is not used as a price
    t = s["totals"]
    assert (t["holdings"], t["priced"], t["unpriced"], t["value"], t["cost"], t["cost_unpriced"]) == (
        4, 3, 1, 4000.0, 3000.0, 70.0)
    assert by_symbol(s)["CCC"]["weight"] == 0.5                     # weights over priced holdings only
    assert any("no usable last_price" in c and "DDD" in c and "no price is carried forward" in c
               for c in s["caveats"])
    json.dumps(s, allow_nan=False)


def test_all_unpriced():
    s = pf.holdings_snapshot([row("DDD", 7, 10.0, None)], AS_OF, None)
    assert s["totals"]["value"] is None and s["totals"]["pnl"] is None and s["totals"]["cost"] is None
    assert s["concentration"]["herfindahl"] is None


@pytest.mark.parametrize("bad, msg", [
    ({"quantity": -1}, "quantity"), ({"quantity": None}, "quantity"), ({"quantity": True}, "quantity"),
    ({"average_price": "x"}, "average_price"), ({"tradingsymbol": ""}, "tradingsymbol"),
])
def test_bad_rows_are_refused(bad, msg):
    with pytest.raises(ValueError, match=msg):
        pf.holdings_snapshot([row("AAA", 10, 100.0, 120.0, **bad)], AS_OF, None)


def test_missing_key_is_refused():
    r = row("AAA", 10, 100.0, 120.0)
    del r["isin"]
    with pytest.raises(ValueError, match="lacks the get_holdings key"):
        pf.holdings_snapshot([r], AS_OF, None)


def test_holding_keys_match_the_brief():
    assert pf.HOLDING_KEYS == ("tradingsymbol", "exchange", "isin", "quantity", "average_price", "last_price",
                               "close_price", "pnl", "day_change")


@pytest.mark.parametrize("as_of", ["2026-13-01", "03-11-2026", None, datetime(2026, 11, 3)])
def test_bad_as_of_is_refused(as_of):
    with pytest.raises(ValueError):
        pf.holdings_snapshot(THREE, as_of, None)


# --- overlap with a BAM snapshot ----------------------------------------------------------------------

def test_overlap_with_make_inputs_snapshot(bam_snap):
    cands = bam_snap["candidates"]
    mom = {r["symbol"]: r["rank"] for r in bam_snap["momentum_top10"]}
    alp = {r["symbol"]: r["rank"] for r in bam_snap["alpha_top10"]}
    cand = cands[0]
    mom_only = next(s for s in mom if s not in cands and s not in alp)
    alp_only = next(s for s in alp if s not in cands and s not in mom)
    rows = [row(cand, 10, 100.0, 110.0), row(mom_only, 10, 100.0, 90.0), row(alp_only, 10, 100.0, 0.0),
            row("NOTINLIST", 10, 100.0, 100.0)]
    s = pf.holdings_snapshot(rows, AS_OF, bam_snap)
    ov = s["overlap"]
    assert (ov["bam_snapshot_as_of"], ov["bam_snapshot_git_commit"], ov["count"]) == ("2016-02-29", "abc1234", 3)
    got = {r["symbol"]: r for r in ov["holdings"]}
    assert set(got) == {cand, mom_only, alp_only}
    assert got[cand] == {"symbol": cand, "weight": 110 / 300, "candidate": True, "momentum_rank": mom[cand],
                         "alpha_rank": alp[cand]}
    assert (got[mom_only]["candidate"], got[mom_only]["momentum_rank"], got[mom_only]["alpha_rank"]) == (
        False, mom[mom_only], None)
    assert (got[alp_only]["candidate"], got[alp_only]["alpha_rank"], got[alp_only]["weight"]) == (
        False, alp[alp_only], None)                                 # unpriced: no weight
    assert any("BAM snapshot is as of 2016-02-29, not 2026-11-03" in c for c in s["caveats"])


def test_no_bam_snapshot_means_no_overlap():
    s = pf.holdings_snapshot(THREE, AS_OF, None)
    assert s["overlap"] is None and any("No BAM snapshot was given" in c for c in s["caveats"])


def test_not_a_bam_snapshot_is_refused():
    with pytest.raises(ValueError, match="not a bam snapshot"):
        pf.holdings_snapshot(THREE, AS_OF, {"kind": "something else"})


# --- writing ------------------------------------------------------------------------------------------

def test_write_holdings_run(tmp_path):
    s = pf.holdings_snapshot(THREE, AS_OF, None)
    out = pf.write_holdings_run(tmp_path / "runs" / "hold1", s, root=tmp_path)
    assert sorted(p.name for p in out.iterdir()) == ["holdings.json", "manifest.json"]
    assert json.loads((out / "holdings.json").read_text(encoding="utf-8")) == s
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["outputs"] == [{"path": "holdings.json", "sha256": pf._sha256(out / "holdings.json")}]
    assert (m["kind"], m["as_of"], m["run_id"]) == (pf.KIND, AS_OF, "hold1")
    assert m["disclaimer"] == pf.DISCLAIMER


@pytest.mark.parametrize("rel", ["elsewhere/hold1", "runs/a/b", "runs/../hold1", "runs", "hold1"])
def test_write_refuses_outside_runs(tmp_path, rel):
    with pytest.raises(ValueError):
        pf.write_holdings_run(tmp_path / rel, pf.holdings_snapshot(THREE, AS_OF, None), root=tmp_path)
    assert not any(p.is_file() for p in tmp_path.rglob("*"))


def test_write_refuses_bad_run_id_existing_folder_and_bad_snapshot(tmp_path):
    s = pf.holdings_snapshot(THREE, AS_OF, None)
    with pytest.raises(ValueError):
        pf.write_holdings_run(tmp_path / "runs" / "-x", s, root=tmp_path)
    pf.write_holdings_run(tmp_path / "runs" / "hold1", s, root=tmp_path)
    with pytest.raises(FileExistsError):
        pf.write_holdings_run(tmp_path / "runs" / "hold1", s, root=tmp_path)
    with pytest.raises(ValueError, match="not a holdings snapshot"):
        pf.write_holdings_run(tmp_path / "runs" / "hold2", {"kind": "bam snapshot"}, root=tmp_path)
    bad = dict(s, totals=dict(s["totals"], value=float("nan")))
    with pytest.raises(ValueError):
        pf.write_holdings_run(tmp_path / "runs" / "hold3", bad, root=tmp_path)
    assert sorted(p.name for p in (tmp_path / "runs").iterdir()) == ["hold1"]


def test_nothing_written_outside_tmp_path(tmp_path):
    """The default root is the repository: a tmp_path folder is not under its runs/, so it is refused there."""
    repo_runs = pf.ROOT / "runs"
    before = sorted(p for p in repo_runs.rglob("*") if ".pytest_tmp" not in p.parts) if repo_runs.exists() else []
    s = pf.holdings_snapshot(THREE, AS_OF, None)
    with pytest.raises(ValueError):
        pf.write_holdings_run(tmp_path / "runs" / "hold1", s)          # default root=ROOT
    pf.write_holdings_run(tmp_path / "runs" / "hold1", s, root=tmp_path)
    after = sorted(p for p in repo_runs.rglob("*") if ".pytest_tmp" not in p.parts) if repo_runs.exists() else []
    assert before == after
    assert [p.relative_to(tmp_path).as_posix() for p in sorted(tmp_path.rglob("*")) if p.is_file()] == [
        "runs/hold1/holdings.json", "runs/hold1/manifest.json"]


# --- findings -----------------------------------------------------------------------------------------

def overlap_rows(bam_snap):
    cands = bam_snap["candidates"]
    return THREE + [row(cands[0], 4, 100.0, 125.0), row(cands[1], 2, 100.0, None)]


def test_findings_shape_and_order(bam_snap):
    s = pf.holdings_snapshot(overlap_rows(bam_snap), AS_OF, bam_snap)
    fs = pf.holdings_findings(s, "hold1")
    ptrs = [parse_run_source_url(f["source_url"])[2] for f in fs]
    assert ptrs == ["/totals/value", "/totals/pnl", "/concentration/largest_weight", "/concentration/top5_weight",
                    "/overlap/count", "/overlap/holdings/0/weight", "/overlap/holdings/1/weight"]
    for f in fs:
        run_id, name, ptr = parse_run_source_url(f["source_url"])
        assert (run_id, name) == ("hold1", "holdings.json")
        assert f["value"] == canonical_value(resolve_pointer(s, ptr))
        assert (f["agent"], f["source_name"], f["as_of"]) == ("portfolio", HOLDINGS_SOURCE_NAME, AS_OF)
        assert not BANNED.search(f["claim"]), f["claim"]
        assert not vf.banned_words_in(f["claim"])
    assert [f["subject"] for f in fs[5:]] == bam_snap["candidates"][:2]
    assert all(f["subject_type"] == "stock" for f in fs[5:]) and all(f["subject_type"] == "topic" for f in fs[:5])
    assert fs[0]["claim"] == ("Total value of the 4 priced Kite holding(s) is ₹4,500.00 on 2026-11-03. "
                              "1 holding(s) without a usable price are left out.")
    assert fs[1]["claim"].startswith("Total unrealised P&L of the priced Kite holdings is ₹1,100.00 (32.35% of cost)")   # 1100 / (3000 + 400)
    assert fs[6]["value"] == "null" and "no usable value" in fs[6]["claim"]


def test_findings_without_bam_snapshot_or_prices():
    s = pf.holdings_snapshot([row("DDD", 7, 10.0, None)], AS_OF, None)
    fs = pf.holdings_findings(s, "hold1")
    assert len(fs) == 5 and all(f["value"] == "null" for f in fs)
    assert fs[-1]["source_url"] == "runs/hold1/holdings.json#/overlap"
    assert all("not available" in f["claim"] or "not computed" in f["claim"] for f in fs)


def test_negative_pnl_wording():
    s = pf.holdings_snapshot([row("BBB", 5, 200.0, 160.0)], AS_OF, None)
    assert "is -₹200.00 (-20.00% of cost)" in pf.holdings_findings(s, "h")[1]["claim"]


def test_findings_are_verified_by_verify_run(tmp_path, store, bam_snap):
    s = pf.holdings_snapshot(overlap_rows(bam_snap), AS_OF, bam_snap)
    pf.write_holdings_run(tmp_path / "runs" / "hold1", s, root=tmp_path)
    ids = [store.add_finding(run_id=RUN, created_at=T0, **kw) for kw in pf.holdings_findings(s, "hold1")]
    out = vf.verify_run(store, RUN, root=tmp_path)
    assert out == {"verified": len(ids), "rejected": 0, "needs_source_check": 0, "rejected_ids": []}
    for fid in ids:
        f = store.get_finding(fid)
        assert f["verifier_status"] == "verified" and f["verifier_note"] == f"matches {f['source_url']}"


def test_tampered_holdings_json_is_rejected(tmp_path, store):
    s = pf.holdings_snapshot(THREE, AS_OF, None)
    run = pf.write_holdings_run(tmp_path / "runs" / "hold1", s, root=tmp_path)
    ids = [store.add_finding(run_id=RUN, created_at=T0, **kw) for kw in pf.holdings_findings(s, "hold1")]
    path = run / "holdings.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"value": 4000.0', '"value": 4400.0', 1),
                    encoding="utf-8")
    out = vf.verify_run(store, RUN, root=tmp_path)
    assert out["rejected_ids"] == ids
    note = store.get_finding(ids[0])["verifier_note"]
    assert note.startswith("hash mismatch: runs/hold1/holdings.json has SHA-256 ") and "manifest.json says" in note


def test_tampered_holdings_with_rehashed_manifest_fails_the_value(tmp_path, store):
    """Editing the file and its manifest hash together still fails: the value no longer matches the finding."""
    s = pf.holdings_snapshot(THREE, AS_OF, None)
    run = pf.write_holdings_run(tmp_path / "runs" / "hold1", s, root=tmp_path)
    fid = store.add_finding(run_id=RUN, created_at=T0, **pf.holdings_findings(s, "hold1")[0])
    path = run / "holdings.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"value": 4000.0', '"value": 4400.0', 1),
                    encoding="utf-8")
    m = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    m["outputs"][0]["sha256"] = pf._sha256(path)
    (run / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    vf.verify_run(store, RUN, root=tmp_path)
    assert store.get_finding(fid)["verifier_note"] == ("value differs: finding has '4000.0', "
                                                       "runs/hold1/holdings.json#/totals/value has '4400.0'")


def test_wrong_as_of_and_missing_holdings_file(tmp_path, store):
    s = pf.holdings_snapshot(THREE, AS_OF, None)
    pf.write_holdings_run(tmp_path / "runs" / "hold1", s, root=tmp_path)
    kw = pf.holdings_findings(s, "hold1")[0]
    f1 = store.add_finding(run_id=RUN, created_at=T0, **dict(kw, as_of="2026-11-02"))
    f2 = store.add_finding(run_id=RUN, created_at=T0, **dict(kw, source_url="runs/nosuch/holdings.json#/totals/value"))
    vf.verify_run(store, RUN, root=tmp_path)
    assert store.get_finding(f1)["verifier_note"] == ("as_of differs: finding has '2026-11-02', "
                                                      "runs/hold1/holdings.json has '2026-11-03'")
    assert store.get_finding(f2)["verifier_note"] == "file missing: runs/nosuch/holdings.json"


def test_bad_holdings_form_is_rejected(tmp_path, store):
    fid = store.add_finding(run_id=RUN, created_at=T0, agent="portfolio", subject_type="topic", subject="Portfolio",
                            claim="Total value.", value="1", source_url="runs/../holdings.json#/totals/value",
                            source_name=HOLDINGS_SOURCE_NAME, as_of=AS_OF)
    vf.verify_run(store, RUN, root=tmp_path)
    assert store.get_finding(fid)["verifier_note"].startswith(
        "bad source: 'runs/../holdings.json#/totals/value' has the holdings form but is invalid")


def test_snapshot_findings_of_bam_snapshot_type_are_refused():
    with pytest.raises(ValueError, match="not a holdings snapshot"):
        pf.holdings_findings({"kind": "bam snapshot"}, "hold1")
