"""A7 golden tests: the legacy reproduction must match tests/golden/ and docs/STRATEGY_RULES.md section 3.

The full run happens once per session (``repro`` fixture) into a new runs/pytest_golden_<time>/ folder.
Fast tests (no data needed):  .venv/Scripts/python -m pytest -m "not golden"
Everything:                   .venv/Scripts/python -m pytest
"""
import re
import shutil

import pandas as pd
import pytest

import bam.legacy_repro as lr
from bam.cli import PROTECTED_EARLY_BY_VERSION


# --- fast tests: protected numbers in the docs and in the runner agree -------------------------------

def _rules_section3() -> str:
    text = (lr.ROOT / "docs" / "STRATEGY_RULES.md").read_text(encoding="utf-8")
    return text.split("## 3. Protected baseline results", 1)[1].split("\n## 4.", 1)[0]


DOC_LABELS = {"Cash (0%)": "CASH_0", "Gold (GOLDBEES)": "GOLDBEES", "Silver (SILVERBEES)": "SILVERBEES",
              "Gold / Silver 50/50": "GOLDBEES+SILVERBEES", "Gold / Liquid 50/50": "GOLDBEES+LIQUIDCASE"}


def _rupees(cell: str) -> float:
    cell = cell.replace("₹", "").replace(",", "").strip()
    return float(cell[:-1].strip()) * 1e5 if cell.endswith("L") else float(cell)


def test_protected_parking_table_matches_runner():
    rows = {}
    for line in _rules_section3().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and cells[0] in DOC_LABELS:
            cagr = float(re.match(r"([\d.]+)%", cells[1])[1])
            rows[DOC_LABELS[cells[0]]] = (cagr, float(cells[2].rstrip("%")), _rupees(cells[3]))
    code = {c: (cagr, dd, end) for c, cagr, dd, end, _ in lr.PROTECTED_PARKING}
    assert rows == code


def test_protected_facts_match_runner():
    s = _rules_section3()
    facts = re.search(r"(\d+) reviews, (\d+) cash reviews, (\d+) cash intervals, (\d+) of ([\d,]+) daily closes", s)
    assert [int(x.replace(",", "")) for x in facts.groups()] == [lr.PROTECTED_CASH_FACTS[k] for k in
        ["review_decisions", "cash_review_decisions", "cash_intervals", "cash_sessions", "total_sessions"]]
    assert float(re.search(r"gross ([\d.]+)%", s)[1]) == lr.PROTECTED_CASH_FACTS["gross_cagr_pct"]
    annual = {int(y): float(v) for y, v in re.findall(r"(20\d\d)(?: YTD)? ([\d.]+)%", s.split("Annual net:")[1].split("\n")[0])}
    assert annual == lr.PROTECTED_ANNUAL
    # §3 lists the early periods twice: data v2 first, then "Legacy (v1):". Each must match its own constants.
    v2_text, v1_text = s.split("Earlier periods", 1)[1].split("\n")[0].split("Legacy (v1):", 1)
    for text, expected in [(v1_text, lr.PROTECTED_EARLY), (v2_text, PROTECTED_EARLY_BY_VERSION["v2"])]:
        early = re.findall(r"(\d{4})–2020 ([\d.]+)% → ([\d.]+)%", text)
        assert {(f"{y}-2020", "CASH_0", float(c)) for y, c, _ in early} \
            | {(f"{y}-2020", "GOLDBEES", float(g)) for y, _, g in early} == set(expected)


def test_protected_intervals_match_runner():
    line = _rules_section3().split("Cash intervals (entry → re-entry, at the open):")[1].split("\n")[0]
    got, year = [], None
    for part in line.strip().rstrip(".").split(";"):
        a, b = part.strip().split("→")
        year = a[:4]
        b = None if b.startswith("open") else (b if len(b) == 10 else f"{year}-{b}")
        got.append((a, b))
    assert got == lr.PROTECTED_INTERVALS


def test_compare_frames_detects_differences():
    a = pd.DataFrame({"x": [1.0, 2.0], "s": ["A", "B"]})
    assert lr.compare_frames(a, a.copy())[0]
    assert lr.compare_frames(a.assign(x=[1.0, 2.0 * (1 + 1e-13)]), a)[0]  # last-digit noise passes
    assert not lr.compare_frames(a.assign(x=[1.0, 2.0 * (1 + 1e-6)]), a)[0]
    assert not lr.compare_frames(a.assign(s=["A", "C"]), a)[0]
    assert not lr.compare_frames(a.iloc[:1], a)[0]
    assert not lr.compare_json({"k": [1, 2.0]}, {"k": [1, 2.001]})[0]


# --- golden tests: full reproduction ------------------------------------------------------------------

# ``repro`` fixture: tests/conftest.py

@pytest.mark.golden
def test_all_steps_succeed(repro):
    assert [s["step"] for s in repro["steps"]] == [s[0] for s in lr.STEPS]
    assert all(s["returncode"] == 0 for s in repro["steps"])


@pytest.mark.golden
@pytest.mark.parametrize("golden", [g for g, _ in lr.GOLDEN_PAIRS])
def test_golden_file(repro, golden):
    row = next(r for r in repro["golden_comparison"] if r["golden"] == golden)
    assert row["result"] == "PASS", row["detail"]


@pytest.mark.golden
@pytest.mark.parametrize("group", list(lr.PROTECTED_GROUPS))
def test_protected_numbers(repro, group):
    rows = [r for r in repro["protected_checks"] if r["group"] == group]
    assert len(rows) == lr.PROTECTED_GROUPS[group]
    bad = [f"{r['check']}: regenerated {r['regenerated']} vs protected {r['protected']}" for r in rows if r["result"] != "PASS"]
    assert not bad, "\n".join(bad)


@pytest.mark.golden
def test_sources_unchanged_after_run(repro):
    """The run must not write to legacy_ref/, tests/golden/ or data/raw/legacy/."""
    known = lr.manifest_hashes()
    paths = [s["source"] for s in repro["staged_inputs"]]
    paths += [p.relative_to(lr.ROOT).as_posix() for d in ("legacy_ref", "tests/golden") for p in (lr.ROOT / d).rglob("*")
              if p.is_file() and p.relative_to(lr.ROOT).as_posix() in known]
    changed = [p for p in paths if lr.sha256(lr.ROOT / p) != known[p]]
    assert len(paths) > 39 and not changed


@pytest.mark.golden
def test_protected_check_catches_a_change(repro):
    """Negative control: nudge Gold's CAGR by 0.01 point in a copy of the outputs; the check must fail.
    The copy lives in runs/<run_id>/negative_control/ (system temp is not writable in every environment)."""
    run = lr.ROOT / "runs" / repro["run_id"]
    tmp_path = run / "negative_control"
    for rel in ["outputs/bam_2022_2026_parking/comparison.csv", "outputs/bam_2016_2020_parking/comparison.csv",
                "work/draft_nav_net_2022.csv", "work/draft_nav_gross_2022.csv", "work/draft_bam_signals.csv"]:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(run / rel, tmp_path / rel)
    assert all(r["result"] == "PASS" for r in lr.check_protected(tmp_path))
    f = tmp_path / "outputs/bam_2022_2026_parking/comparison.csv"
    m = pd.read_csv(f)
    m.loc[m.choice.eq("GOLDBEES"), "cagr"] += 0.0001
    m.to_csv(f, index=False)
    failed = [r["check"] for r in lr.check_protected(tmp_path) if r["result"] != "PASS"]
    assert failed == ["GOLDBEES net CAGR %"]
