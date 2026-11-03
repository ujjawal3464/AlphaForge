"""Snapshot source references shared by the BAM Tracker and the Verifier (src/bam/agents/sources.py)."""
import json

import pytest

from bam.agents.sources import (PointerError, canonical_value, escape_token, parse_snapshot_source_url,
                                resolve_pointer, snapshot_source_url)

DOC = {"breadth": {"value": 0.29564489112227804, "components": {"a/b": 1, "m~n": 2}},
       "momentum_top10": [{"rank": 1, "symbol": "LAURUSLABS"}], "next_review_date": None, "flag": True}


def test_url_round_trip():
    url = snapshot_source_url("snapshot_2026-10-15_check", "/breadth/value")
    assert url == "runs/snapshot_2026-10-15_check/snapshot.json#/breadth/value"
    assert parse_snapshot_source_url(url) == ("snapshot_2026-10-15_check", "/breadth/value")


@pytest.mark.parametrize("url", ["https://www.nseindia.com/x", "runs/a/manifest.json#/x", "runs/a/snapshot.json",
                                 "runs/a/b/snapshot.json#/x", "", None, 3])
def test_other_sources_are_not_snapshot_urls(url):
    assert parse_snapshot_source_url(url) is None


@pytest.mark.parametrize("run_id", ["..", "a/b", "", "a..b", "-x", "a#b"])
def test_bad_run_ids_refused(run_id):
    with pytest.raises(ValueError):
        snapshot_source_url(run_id, "/x")


def test_bad_run_id_in_snapshot_form_raises():
    with pytest.raises(ValueError):
        parse_snapshot_source_url("runs/a..b/snapshot.json#/x")


@pytest.mark.parametrize("pointer", ["breadth", "/x~2", "/x~"])
def test_bad_pointers_refused(pointer):
    with pytest.raises(PointerError):
        snapshot_source_url("r", pointer)


def test_resolve():
    assert resolve_pointer(DOC, "") is DOC
    assert resolve_pointer(DOC, "/breadth/value") == 0.29564489112227804
    assert resolve_pointer(DOC, "/momentum_top10/0/symbol") == "LAURUSLABS"
    assert resolve_pointer(DOC, "/breadth/components/" + escape_token("a/b")) == 1
    assert resolve_pointer(DOC, "/breadth/components/" + escape_token("m~n")) == 2
    assert resolve_pointer(DOC, "/next_review_date") is None


@pytest.mark.parametrize("pointer", ["/nope", "/momentum_top10/1", "/momentum_top10/01", "/momentum_top10/-",
                                     "/breadth/value/x", "/momentum_top10/x"])
def test_unresolved_pointers_raise(pointer):
    with pytest.raises(PointerError):
        resolve_pointer(DOC, pointer)


def test_canonical_value():
    assert canonical_value(0.29564489112227804) == "0.29564489112227804"
    assert canonical_value(199) == "199"
    assert canonical_value("cash") == "cash"
    assert canonical_value(None) == "null"
    assert canonical_value(True) == "true"
    assert canonical_value(["B", "A"]) == '["B","A"]'
    assert canonical_value({"b": 1, "a": "ü"}) == '{"a":"ü","b":1}'


def test_canonical_value_survives_json_round_trip():
    text = json.dumps(DOC)
    again = json.loads(text)
    for p in ["/breadth/value", "/momentum_top10", "/next_review_date", "/flag"]:
        assert canonical_value(resolve_pointer(again, p)) == canonical_value(resolve_pointer(DOC, p))
