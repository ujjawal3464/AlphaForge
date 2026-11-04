"""C5 Verifier on real ``bam snapshot`` folders written by the CLI from the synthetic market (no real data needed)."""
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lookahead"))
from _lookahead_market import make_inputs  # noqa: E402

from bam import cli  # noqa: E402
from bam import legacy_repro as lr  # noqa: E402
from bam.agents import verifier as vf  # noqa: E402
from bam.agents.findings import FINDING_COLUMNS, FindingsStore  # noqa: E402
from bam.agents.sources import (SNAPSHOT_SOURCE_NAME, canonical_value, resolve_pointer,  # noqa: E402
                                snapshot_source_url)

T0 = datetime(2026, 11, 3, 13, 30, tzinfo=timezone.utc)   # 19:00 IST
RUN = "2026-11-03"
REVIEW = "2016-02-29"       # a review date of the synthetic market (breadth 0.506, equity)
NON_REVIEW = "2016-03-08"   # a session between reviews
POINTERS = ["/breadth/value", "/breadth/distance_to_gate_pp", "/breadth/components/close_above_sma200",
            "/universe/members", "/gate_if_reviewed_today", "/bam_state/state", "/next_review_date",
            "/candidates", "/momentum_top10/0/symbol", "/alpha_top10/0/score", "/is_review_date"]


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    """A root with runs/snapA (review date) and runs/snapB (non-review date), written by ``cli.snapshot``."""
    root = tmp_path_factory.mktemp("root")
    raw = root / "data" / "raw" / "legacy"
    files = []
    for f in cli.SNAPSHOT_INPUT_FILES + ["prices/NIFTY50_2014-01-01.json"]:
        p = raw / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(f.encode())
        files.append(p)
    known = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    inp = make_inputs()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(lr, "manifest_hashes", lambda: known)
        mp.setattr(cli, "load_snapshot_inputs", lambda raw_dir, version: inp)
        cli.snapshot("snapA", REVIEW, root=root, raw_dir=raw)
        cli.snapshot("snapB", NON_REVIEW, root=root, raw_dir=raw)
    return root


def load(root, run_id):
    return json.loads((root / "runs" / run_id / "snapshot.json").read_text(encoding="utf-8"))


@pytest.fixture
def store(tmp_path):
    s = FindingsStore(tmp_path / "findings.db")
    s.start_run(RUN, started_at=T0)
    return s


def add(store, run_id="snapA", pointer="/breadth/value", snap=None, run=RUN, **over):
    """A finding citing ``runs/<run_id>/snapshot.json#<pointer>`` the way C4 writes it, with overrides."""
    kw = dict(run_id=run, agent="bam_tracker", subject_type="topic", subject="BAM", claim="Breadth reading.",
              source_url=snapshot_source_url(run_id, pointer), source_name=SNAPSHOT_SOURCE_NAME,
              as_of=snap["as_of"] if snap else None, created_at=T0)
    if snap is not None:
        kw["value"] = canonical_value(resolve_pointer(snap, pointer))
    kw.update(over)
    return store.add_finding(**kw)


def web(store, **over):
    kw = dict(run_id=RUN, agent="news", subject_type="stock", subject="S01", claim="Results date announced.",
              source_url="https://www.nseindia.com/companies-listing/corporate-filings-announcements",
              source_name="NSE announcements", as_of="2026-11-03", value=None, created_at=T0)
    kw.update(over)
    return store.add_finding(**kw)


def table(store):
    with sqlite3.connect(store.path) as con:
        rows = con.execute(f"SELECT {', '.join(FINDING_COLUMNS)} FROM findings ORDER BY id").fetchall()
    con.close()
    return rows


# --- the snapshot folders ------------------------------------------------------------------------------

def test_fixture_folders_are_real_snapshots(root):
    a, b = load(root, "snapA"), load(root, "snapB")
    assert (a["as_of"], a["is_review_date"]) == (REVIEW, True)
    assert (b["as_of"], b["is_review_date"]) == (NON_REVIEW, False)
    m = json.loads((root / "runs" / "snapA" / "manifest.json").read_text(encoding="utf-8"))
    # Order is the OS's path sort (case-insensitive on Windows), so compare as a set.
    assert sorted(o["path"] for o in m["outputs"]) == ["SNAPSHOT.md", "snapshot.json"]


# --- verify_run: pass ----------------------------------------------------------------------------------

def test_correct_findings_are_verified(root, store):
    ids = [add(store, r, p, load(root, r)) for r in ("snapA", "snapB") for p in POINTERS]
    out = vf.verify_run(store, RUN, root=root)
    assert out == {"verified": len(ids), "rejected": 0, "needs_source_check": 0, "rejected_ids": []}
    for fid in ids:
        f = store.get_finding(fid)
        assert f["verifier_status"] == "verified" and f["verifier_note"] == f"matches {f['source_url']}"


def test_null_and_whole_document_values(root, store, tmp_path):
    """A JSON null is "null"; the empty pointer cites the whole document."""
    snap = load(root, "snapA")
    fid = add(store, "snapA", "", snap)
    assert vf.verify_run(store, RUN, root=root)["verified"] == 1
    assert store.get_finding(fid)["value"] == canonical_value(snap)


# --- verify_run: each failure mode ---------------------------------------------------------------------

def test_tampered_value_is_rejected_showing_both(root, store):
    snap = load(root, "snapA")
    good = canonical_value(snap["breadth"]["value"])
    fid = add(store, snap=snap, value="0.51")
    out = vf.verify_run(store, RUN, root=root)
    assert out == {"verified": 0, "rejected": 1, "needs_source_check": 0, "rejected_ids": [fid]}
    f = store.get_finding(fid)
    assert f["verifier_status"] == "rejected"
    assert f["verifier_note"] == (f"value differs: finding has '0.51', runs/snapA/snapshot.json#/breadth/value "
                                  f"has {good!r}")


def test_missing_value_is_rejected(root, store):
    fid = add(store, snap=load(root, "snapA"), value=None)
    vf.verify_run(store, RUN, root=root)
    assert store.get_finding(fid)["verifier_note"].startswith("value differs: finding has None, ")


def test_tampered_file_fails_the_hash(root, store, tmp_path):
    work = tmp_path / "w"
    (work / "runs" / "snapA").mkdir(parents=True)
    for p in (root / "runs" / "snapA").iterdir():
        (work / "runs" / "snapA" / p.name).write_bytes(p.read_bytes())
    snap = load(root, "snapA")
    fid = add(store, snap=snap)
    path = work / "runs" / "snapA" / "snapshot.json"
    path.write_bytes(path.read_bytes().replace(b'"as_of"', b'"as_of" ', 1))   # same JSON, different bytes
    assert json.loads(path.read_text(encoding="utf-8")) == snap
    assert vf.verify_run(store, RUN, root=work)["rejected_ids"] == [fid]
    note = store.get_finding(fid)["verifier_note"]
    assert note.startswith("hash mismatch: runs/snapA/snapshot.json has SHA-256 ") and "manifest.json says" in note


def test_missing_manifest_or_entry_fails_the_hash(root, store, tmp_path):
    work = tmp_path / "w"
    (work / "runs" / "snapA").mkdir(parents=True)
    (work / "runs" / "snapA" / "snapshot.json").write_bytes((root / "runs" / "snapA" / "snapshot.json").read_bytes())
    snap = load(root, "snapA")
    f1 = add(store, snap=snap)
    vf.verify_run(store, RUN, root=work)
    assert store.get_finding(f1)["verifier_note"] == ("hash mismatch: runs/snapA/manifest.json is missing, "
                                                      "unreadable or has no snapshot.json entry in outputs")
    (work / "runs" / "snapA" / "manifest.json").write_text(json.dumps({"outputs": []}), encoding="utf-8")
    f2 = add(store, snap=snap)
    vf.verify_run(store, RUN, root=work)
    assert store.get_finding(f2)["verifier_note"].startswith("hash mismatch: runs/snapA/manifest.json")


def test_missing_file_is_rejected(root, store):
    fid = add(store, "nosuchrun", "/breadth/value", value="0.5", as_of=REVIEW)
    vf.verify_run(store, RUN, root=root)
    f = store.get_finding(fid)
    assert f["verifier_status"] == "rejected" and f["verifier_note"] == "file missing: runs/nosuchrun/snapshot.json"


def test_missing_pointer_is_rejected(root, store):
    fid = add(store, "snapA", "/breadth/no_such_key", value="0.5", as_of=REVIEW)
    f2 = add(store, "snapA", "/momentum_top10/10/symbol", value="S01", as_of=REVIEW)
    vf.verify_run(store, RUN, root=root)
    assert store.get_finding(fid)["verifier_note"] == "pointer missing: '/breadth/no_such_key': no key 'no_such_key'"
    assert store.get_finding(f2)["verifier_note"].startswith("pointer missing: '/momentum_top10/10/symbol': '10' is "
                                                             "not an index")


def test_wrong_as_of_is_rejected(root, store):
    snap = load(root, "snapA")
    fid = add(store, snap=snap, as_of="2016-03-01")
    vf.verify_run(store, RUN, root=root)
    assert store.get_finding(fid)["verifier_note"] == (f"as_of differs: finding has '2016-03-01', "
                                                       f"runs/snapA/snapshot.json has '{REVIEW}'")


def test_findings_citing_another_snapshot_are_checked_against_it(root, store):
    """A value taken from snapB but cited to snapA fails: the citation must be the actual source."""
    a, b = load(root, "snapA"), load(root, "snapB")
    assert a["breadth"]["value"] != b["breadth"]["value"]
    fid = add(store, "snapA", "/breadth/value", value=canonical_value(b["breadth"]["value"]), as_of=b["as_of"])
    vf.verify_run(store, RUN, root=root)
    note = store.get_finding(fid)["verifier_note"]
    assert note.startswith("value differs: ") and "; as_of differs: " in note


@pytest.mark.parametrize("claim, word", [
    ("Investors should note breadth is 50.62%.", "should"),
    ("BUY signal: breadth 50.62%.", "buy"),
    ("Breadth 50.62%; a time to sell?", "sell"),
    ("We recommend watching breadth.", "recommend"),
    ("Target   Price unchanged.", "target price"),
    ("Accumulate on dips.", "accumulate"),
    ("Exit before the review.", "exit"),
])
def test_banned_word_is_rejected_even_when_the_number_matches(root, store, claim, word):
    fid = add(store, snap=load(root, "snapA"), claim=claim)
    vf.verify_run(store, RUN, root=root)
    f = store.get_finding(fid)
    assert f["verifier_status"] == "rejected" and f["verifier_note"] == f"banned wording: {word!r}"


def test_banned_words_are_whole_words():
    assert vf.banned_words_in("Buyback announced; exiting members; reselling; the targets; pricey") == []
    assert vf.banned_words_in("Buy, then sell; exit.") == ["buy", "sell", "exit"]


def test_banned_word_on_a_web_finding_is_rejected(store):
    fid = web(store, claim="Analysts recommend the stock.")
    out = vf.verify_run(store, RUN, root=Path("/nonexistent"))
    assert out == {"verified": 0, "rejected": 1, "needs_source_check": 0, "rejected_ids": [fid]}
    assert store.get_finding(fid)["verifier_note"] == "banned wording: 'recommend'"


def test_several_failures_are_all_named(root, store):
    fid = add(store, snap=load(root, "snapA"), value="0.1", as_of="2016-01-01", claim="You should look.")
    vf.verify_run(store, RUN, root=root)
    note = store.get_finding(fid)["verifier_note"]
    assert note.startswith("banned wording: 'should'; value differs: ") and "; as_of differs: " in note


def test_bad_snapshot_form_is_rejected(root, store):
    fid = add(store, run_id="snapA", value="1", as_of=REVIEW, source_url="runs/../snapshot.json#/breadth/value")
    vf.verify_run(store, RUN, root=root)
    assert store.get_finding(fid)["verifier_note"].startswith("bad source: 'runs/../snapshot.json#/breadth/value'")


# --- verify_run: other sources, scope, idempotence ------------------------------------------------------

def test_web_finding_stays_pending(root, store):
    w = web(store)
    a = add(store, snap=load(root, "snapA"))
    out = vf.verify_run(store, RUN, root=root)
    assert out == {"verified": 1, "rejected": 0, "needs_source_check": 1, "rejected_ids": []}
    assert store.get_finding(w)["verifier_status"] == "pending" and store.get_finding(w)["verifier_note"] is None
    assert store.get_finding(a)["verifier_status"] == "verified"


def test_other_runs_are_untouched(root, store):
    store.start_run("other", started_at=T0)
    o = add(store, snap=load(root, "snapA"), run="other", value="0.1")
    add(store, snap=load(root, "snapA"))
    vf.verify_run(store, RUN, root=root)
    assert store.get_finding(o)["verifier_status"] == "pending"


def test_running_twice_changes_nothing(root, store):
    snap = load(root, "snapA")
    add(store, snap=snap)
    bad = add(store, snap=snap, value="0.2")
    web(store)
    first = vf.verify_run(store, RUN, root=root)
    assert first == {"verified": 1, "rejected": 1, "needs_source_check": 1, "rejected_ids": [bad]}
    before = table(store)
    second = vf.verify_run(store, RUN, root=root)
    assert second == {"verified": 0, "rejected": 0, "needs_source_check": 1, "rejected_ids": []}
    assert table(store) == before


def test_verifier_writes_nothing_under_root(root, store):
    def listing():
        return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(root.rglob("*")) if p.is_file()}
    before = listing()
    add(store, snap=load(root, "snapA"))
    add(store, "nosuchrun", "/x", value="1", as_of=REVIEW)
    vf.verify_run(store, RUN, root=root)
    assert listing() == before


def test_result_is_deterministic(root, tmp_path):
    outs = []
    for k in range(2):
        s = FindingsStore(tmp_path / f"f{k}.db")
        s.start_run(RUN, started_at=T0)
        snap = load(root, "snapA")
        for p in POINTERS:
            add(s, "snapA", p, snap)
        add(s, snap=snap, value="0.3")
        web(s)
        add(s, snap=snap, claim="Exit now.")
        outs.append((vf.verify_run(s, RUN, root=root), [r[1:] for r in table(s)]))
    assert outs[0] == outs[1]
    assert outs[0][0]["rejected_ids"] == sorted(outs[0][0]["rejected_ids"])


# --- brief_numbers_supported ---------------------------------------------------------------------------

@pytest.fixture
def briefed(root, store):
    """Verified findings for breadth (fraction), distance (pp), members (int); one pending web finding."""
    snap = load(root, "snapA")
    ids = {p: add(store, "snapA", p, snap) for p in ("/breadth/value", "/breadth/distance_to_gate_pp",
                                                     "/universe/members")}
    ids["web"] = web(store)
    vf.verify_run(store, RUN, root=root)
    return store, snap, ids


def test_good_brief_passes(briefed):
    store, snap, ids = briefed
    b, d, m = snap["breadth"]["value"], snap["breadth"]["distance_to_gate_pp"], snap["universe"]["members"]
    text = (f"On {REVIEW} Nifty 200 breadth was {b * 100:.2f}% [F{ids['/breadth/value']}], "
            f"{d:+.2f} pp from the 50% gate [F{ids['/breadth/distance_to_gate_pp']}].\n"
            f"The universe had {m} members [F{ids['/universe/members']}] and the momentum top 10 is listed.\n"
            f"Breadth to one decimal: {b * 100:.1f}%, as a fraction {b:.3f} [F{ids['/breadth/value']}]. "
            f"No numbers here, and the 3rd review is on 2016-03-15.\n"
            "Research only, not investment advice. Past results don't predict future returns.")
    assert vf.brief_numbers_supported(text, store, RUN) == []


def test_uncited_number(briefed):
    store, snap, _ = briefed
    text = f"Breadth was {snap['breadth']['value'] * 100:.2f}%. Nothing else."
    assert vf.brief_numbers_supported(text, store, RUN) == [
        f"sentence 1: {snap['breadth']['value'] * 100:.2f}% has no [F<id>] citation"]


def test_number_cited_in_another_sentence_does_not_count(briefed):
    store, snap, ids = briefed
    text = f"Breadth is in [F{ids['/breadth/value']}]. It was {snap['breadth']['value'] * 100:.2f}%."
    assert vf.brief_numbers_supported(text, store, RUN) == [
        f"sentence 2: {snap['breadth']['value'] * 100:.2f}% has no [F<id>] citation"]


def test_wrong_rounding(briefed):
    store, snap, ids = briefed
    b = snap["breadth"]["value"] * 100           # 50.617...%
    wrong = f"{float(f'{b:.2f}') + 0.01:.2f}"    # one hundredth off
    fid = ids["/breadth/value"]
    text = f"Breadth was {wrong}% [F{fid}]."
    assert vf.brief_numbers_supported(text, store, RUN) == [
        f"sentence 1: {wrong}% does not match any verified finding cited in it (F{fid})"]
    assert vf.brief_numbers_supported(f"Breadth was {b:.1f}% [F{fid}].", store, RUN) == []   # coarser is fine
    assert vf.brief_numbers_supported(f"Breadth was {b:.0f}% [F{fid}].", store, RUN) == []


def test_fraction_shown_without_percent_is_not_scaled(briefed):
    store, snap, ids = briefed
    fid = ids["/breadth/value"]
    shown = f"{snap['breadth']['value'] * 100:.2f}"
    assert vf.brief_numbers_supported(f"Breadth was {shown} [F{fid}].", store, RUN) == [
        f"sentence 1: {shown} does not match any verified finding cited in it (F{fid})"]


def test_sign_is_compared_as_shown(briefed):
    store, snap, ids = briefed
    fid = ids["/breadth/distance_to_gate_pp"]
    d = snap["breadth"]["distance_to_gate_pp"]
    assert vf.brief_numbers_supported(f"Distance {d:.2f} pp [F{fid}].", store, RUN) == []
    flipped = f"{-d:.2f}"
    assert vf.brief_numbers_supported(f"Distance {flipped} pp [F{fid}].", store, RUN) == [
        f"sentence 1: {flipped} does not match any verified finding cited in it (F{fid})"]


def test_unverified_citation(briefed):
    store, snap, ids = briefed
    w = ids["web"]
    text = f"Results were announced [F{w}]."
    assert vf.brief_numbers_supported(text, store, RUN) == [f"sentence 1: cites F{w}, which is pending, not verified"]
    rej = add(store, snap=snap, value="0.1")
    vf.verify_run(store, RUN, root=Path("/nonexistent"))
    text = f"Breadth was 10% [F{rej}]."
    assert vf.brief_numbers_supported(text, store, RUN) == [
        f"sentence 1: cites F{rej}, which is rejected, not verified",
        f"sentence 1: 10% does not match any verified finding cited in it (F{rej})"]


def test_citation_from_another_run(briefed):
    store, snap, _ = briefed
    store.start_run("other", started_at=T0)
    o = add(store, snap=snap, run="other")
    vf.verify_run(store, "other", root=Path("/nonexistent"))   # rejected there (file missing): irrelevant here
    text = f"Breadth was {snap['breadth']['value'] * 100:.2f}% [F{o}]."
    probs = vf.brief_numbers_supported(text, store, RUN)
    assert probs[0] == f"sentence 1: cites F{o}, which belongs to run 'other', not '{RUN}'"
    assert len(probs) == 2 and "does not match any verified finding" in probs[1]


def test_citation_that_does_not_exist(briefed):
    store, _, _ = briefed
    assert vf.brief_numbers_supported("See [F999].", store, RUN) == ["sentence 1: cites F999, which does not exist"]


def test_exempt_text():
    nums = lambda s: [t for t, *_ in vf._numbers(s)]  # noqa: E731
    assert nums("On 2016-02-29 the Nifty 200 and NIFTY50 top 10 and top-10 list [F12], 1st and 22nd, 360ONE.") == []
    assert nums("Below the 50% gate by 20.44pp and 1,234.5 rupees, −3.2% and +4 and 7 %.") == [
        "20.44", "1,234.5", "−3.2%", "+4", "7 %"]
    assert nums("A 50% cut.") == ["50%"]


def test_number_matching_rules():
    m = vf.number_matches
    D = vf.Decimal
    assert m(D("29.56"), 2, True, "0.295649")       # x100, half up
    assert m(D("29.6"), 1, True, "0.2956")
    assert not m(D("29.57"), 2, True, "0.295649")
    assert m(D("0.30"), 2, False, "0.2956")
    assert not m(D("29.56"), 2, False, "0.295649")   # no % so no scaling
    assert m(D("46.2"), 1, True, "46.2")             # value already in percent, shown as is
    assert not m(D("150"), 0, True, "1.5")           # above 1: never scaled
    assert m(D("1234.5"), 1, False, "1234.5")
    assert not m(D("1"), 0, False, "true") and not m(D("1"), 0, False, None) and not m(D("1"), 0, False, "S01")
    assert m(D("0.12"), 2, False, "0.125") and m(D("0.13"), 2, False, "0.125")   # half even and half up both pass


def test_sentence_splitting():
    assert vf.split_sentences("Breadth 29.56% [F1]. Next.\n- item 3 [F2]\n\nEnd? Yes!") == [
        "Breadth 29.56% [F1].", "Next.", "- item 3 [F2]", "End?", "Yes!"]


# --- brief_claims_cited ---------------------------------------------------------------------------------

def test_claims_without_numbers_need_a_citation(briefed):
    store, snap, ids = briefed
    fid = ids["/breadth/value"]
    assert vf.brief_claims_cited(f"Breadth is weak [F{fid}].\n" + vf.DISCLAIMER, store, RUN) == []
    assert vf.brief_claims_cited(f"Breadth is weak [F{fid}]. BAM is in cash.", store, RUN) == [
        "sentence 2: states something with no [F<id>] citation"]


def test_uncited_number_is_left_to_the_numbers_check(briefed):
    store, _, _ = briefed
    assert vf.brief_claims_cited("Breadth was 29.56%.", store, RUN) == []


def test_alert_needs_an_alert_finding(briefed, root):
    store, snap, ids = briefed
    fid = ids["/breadth/value"]
    want = ["sentence 1: reads as an alert but cites no verified BAM Tracker alert finding"]
    assert vf.brief_claims_cited(f"Alert: breadth fell [F{fid}].", store, RUN) == want
    assert vf.brief_claims_cited(f"ALERT, breadth fell [F{fid}].", store, RUN) == want
    assert vf.brief_claims_cited(f"Alerts are rare [F{fid}].", store, RUN) == []      # "Alerts" is another word
    aid = store.add_finding(run_id=RUN, agent="bam_tracker", subject_type="topic", subject="BAM",
                            claim="Alert: breadth crossed the 50% gate.",
                            source_url=snapshot_source_url("snapA", "/breadth/value"),
                            source_name=SNAPSHOT_SOURCE_NAME, as_of=snap["as_of"],
                            value=canonical_value(snap["breadth"]["value"]))
    assert vf.brief_claims_cited(f"Alert: breadth crossed the gate [F{aid}].", store, RUN) == want   # pending
    vf.verify_run(store, RUN, root=root)
    assert vf.brief_claims_cited(f"Alert: breadth crossed the gate [F{aid}].", store, RUN) == []


def test_strip_disclaimer():
    assert vf.strip_disclaimer(f"One [F1].\n\n{vf.DISCLAIMER}\n") == "One [F1]."
