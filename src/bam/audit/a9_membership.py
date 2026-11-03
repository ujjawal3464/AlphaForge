"""A9b: audit the reconstructed Nifty 200 membership against the NSE index notices in the archive.

For every press release whose text has a regular "Nifty 200" replacement section, extract the effective
date and the excluded / included symbols, map then-current NSE symbols to stable research symbols
(``original_symbol`` -> ``symbol`` in the raw price file), and compare with the change between consecutive
snapshots in ``membership_draft.csv`` effective on that date. Demerger notices (temporary dummy entries
at zero price) are listed separately: the rule uses *regular* membership.

Usage:  .venv/Scripts/python src/bam/audit/a9_membership.py [--run-id NAME]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pandas as pd

from bam import legacy_repro as lr
from bam.data import store

SECTION = re.compile(r"(?:\d+\)\s*)?Nifty\s*200(?:\s*Index)?\s+(?=The following|No (?:inclusion|exclusion|change))", re.I)
NEXT_SECTION = re.compile(r"Nifty|NSE Indices|The above", re.I)
EFFECTIVE = re.compile(r"effective\s+(?:from|on)\s+(?:the\s+)?(?:close\s+of\s+)?([A-Z][a-z]+)\s+(\d{1,2}),?\s+(\d{4})", re.I)
ROW = re.compile(r"(?<=\s)([A-Z0-9][A-Z0-9&\-]{1,19})(?=\s+(?:\d{1,3}\s|Sr\.|\*|The following|No\s)|\s*(?:(?:\d{1,2}|[a-z])\)\s*)?$)")
DEMERGER = re.compile(r"dummy\s+symbol|at\s+zero\s+price|demerged\s+entit", re.I)


# Residual differences read by hand, each with the later notice that explains it. A residual is accepted only
# if it equals the expected one exactly; anything else stays DIFFERENT.
EXPLAINED = {
    "2020-03-27": ("ind_prs13052020.pdf.txt: the March 27, 2020 replacements were deferred on March 23, 2020 "
                   "(COVID volatility) and then withdrawn; a fresh review took effect June 26, 2020", None),
    "2024-03-28": ("ind_prs19032024.pdf.txt: IREDA inclusion revoked (impact cost), BSE included in its place",
                   {"notice_not_in_snapshot": {"excluded": [], "included": ["IREDA"]},
                    "snapshot_not_in_notice": {"removed": [], "added": ["BSE"]}}),
    "2024-09-30": ("ind_prs25092024.pdf.txt: IDEA exclusion revoked and CENTRALBK inclusion revoked in Nifty 200",
                   {"notice_not_in_snapshot": {"excluded": ["IDEA"], "included": ["CENTRALBK"]},
                    "snapshot_not_in_notice": {"removed": [], "added": []}}),
}
NO_NOTICE = {
    "2021-09-30": "ind_prs23082021.pdf (semi-annual review) has no text layer in the archive (image PDF); "
                  "not verifiable here without OCR",
    "2024-08-30": "ind_prs23082024_1.pdf.txt: TATAMTRDVR excluded from Nifty 200 effective August 30, 2024 "
                  "(DVR share cancellation); the notice lists indices, not a Nifty 200 section",
}


def norm(path: Path) -> str:
    return re.sub(r"\s+", " ", path.read_text(encoding="utf-8", errors="ignore"))


def symbols_in(block: str) -> list[str]:
    return list(dict.fromkeys(m.group(1) for m in ROW.finditer(" " + block)))


def parse_notice(text: str) -> dict | None:
    """Return {'effective': Timestamp, 'excluded': [...], 'included': [...]} for the regular Nifty 200
    section, or None if the notice has none."""
    m = SECTION.search(text)
    if not m:
        return None
    rest = text[m.end():]
    end = NEXT_SECTION.search(rest)
    block = rest[:end.start()] if end else rest
    exc = inc = ""
    parts = re.split(r"(?i)being\s+included", block, maxsplit=1)
    if re.search(r"(?i)being\s+excluded", parts[0]):
        exc = re.split(r"(?i)being\s+excluded", parts[0], maxsplit=1)[1]
    if len(parts) > 1:
        inc = parts[1]
    eff = EFFECTIVE.search(text)
    date = pd.to_datetime(" ".join(eff.groups()), format="%B %d %Y", errors="coerce") if eff else pd.NaT
    return {"effective": date, "excluded": symbols_in(exc), "included": symbols_in(inc)}


def alias_map(raw: pd.DataFrame) -> dict[str, str]:
    a = raw.loc[raw.symbol.ne(raw.original_symbol), ["original_symbol", "symbol"]].drop_duplicates()
    return dict(zip(a.original_symbol, a.symbol))


def snapshot_changes(membership: pd.DataFrame) -> dict[pd.Timestamp, dict]:
    snaps = {d: set(g.symbol) for d, g in membership.groupby("effective_date")}
    ds = sorted(snaps)
    return {d: {"added": snaps[d] - snaps[p], "removed": snaps[p] - snaps[d], "size": len(snaps[d])}
            for p, d in zip(ds, ds[1:])}


def run_membership_audit(raw_dir: Path = store.LEGACY_RAW) -> dict:
    aliases = alias_map(store.load_raw_prices(raw_dir))
    changes = snapshot_changes(store.load_membership(raw_dir))
    notices, demergers, unparsed = [], [], []
    for f in sorted((raw_dir / "official_notices").glob("*.txt")):
        text = norm(f)
        if not re.search(r"Nifty\s*200(?!\s*(?:Quality|Momentum|Alpha|Value|Equal|Shariah|Low))", text, re.I):
            continue
        p = parse_notice(text)
        if p is None:
            (demergers if DEMERGER.search(text) else unparsed).append(f.name)
            continue
        p.update(file=f.name, excluded=[aliases.get(s, s) for s in p["excluded"]],
                 included=[aliases.get(s, s) for s in p["included"]])
        notices.append(p)

    # Notices are compared on their exact effective date; several notices can share one date.
    by_date: dict[pd.Timestamp, list[dict]] = {}
    for p in notices:
        by_date.setdefault(p["effective"], []).append(p)
    rows = []
    for eff, ps in sorted(by_date.items()):
        exc = {s for p in ps for s in p["excluded"]}
        inc = {s for p in ps for s in p["included"]}
        snap = changes.get(eff)
        row = {"effective": str(eff.date()), "files": [p["file"] for p in ps],
               "notice_excluded": sorted(exc), "notice_included": sorted(inc)}
        why, expected = EXPLAINED.get(row["effective"], (None, None))
        if snap is None:
            row.update(result="EXPLAINED" if why and expected is None else "NO SNAPSHOT CHANGE")
        else:
            got = {"notice_not_in_snapshot": {"excluded": sorted(exc - snap["removed"]),
                                              "included": sorted(inc - snap["added"])},
                   "snapshot_not_in_notice": {"removed": sorted(snap["removed"] - exc),
                                              "added": sorted(snap["added"] - inc)}}
            clean = not any(v for side in got.values() for v in side.values())
            row.update(got, result="MATCH" if clean else "EXPLAINED" if got == expected else "DIFFERENT")
        if row["result"] == "EXPLAINED":
            row["explanation"] = why
        rows.append(row)
    unmatched = [{"snapshot": str(d.date()), "added": sorted(v["added"]), "removed": sorted(v["removed"]),
                  "explanation": NO_NOTICE.get(str(d.date()))}
                 for d, v in changes.items() if d not in by_date]
    return {"notices_with_nifty200_section": len(notices), "results": rows,
            "snapshot_changes_without_a_parsed_notice": unmatched,
            "demerger_notices_skipped": demergers, "mentions_without_a_parsable_section": unparsed}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-id", default=lr.default_run_id("audit_a9_membership"))
    run = lr.ROOT / "runs" / ap.parse_args().run_id
    if run.exists():
        raise SystemExit(f"{run} exists; runs are never overwritten")
    res = run_membership_audit()
    run.mkdir(parents=True)
    (run / "a9_membership.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    counts = pd.Series([r["result"] for r in res["results"]]).value_counts().to_dict()
    print(json.dumps({"notices": res["notices_with_nifty200_section"], "results": counts,
                      "snapshot_changes_without_notice": len(res["snapshot_changes_without_a_parsed_notice"]),
                      "demerger_notices": len(res["demerger_notices_skipped"]),
                      "unparsed": res["mentions_without_a_parsable_section"]}, indent=2))
    print(run / "a9_membership.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
