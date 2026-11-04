"""C5 Verifier, deterministic part: check findings that cite a local run file and the numbers in a brief.

ARCHITECTURE §5.1: the Verifier checks every number and claim against the store and its sources, and blocks
unsupported ones. This module does the checks that need no judgement. Findings that cite a web page or any
other source that is not a run file stay ``pending`` for the LLM step that C7 adds.

A run file is ``runs/<id>/snapshot.json`` (``bam snapshot``, cited by the BAM Tracker) or, since D1,
``runs/<id>/holdings.json`` (``portfolio.write_holdings_run``, cited by the Portfolio agent). Both are checked
the same way, below; ``<file>`` is whichever one the finding cites.

``verify_run(store, run_id)``, for each ``pending`` finding of the run, in id order:

1. **Wording** (every finding, whatever its source). A claim containing a ``BANNED_WORDS`` entry, matched as a
   whole word (or whole phrase) and case-insensitive, is rejected: ``banned wording: 'buy'``.
2. **Run-file source** (``sources.parse_run_source_url`` returns a run id). All of these must hold:
   ``runs/<id>/<file>`` exists; its SHA-256 equals the ``<file>`` entry of ``manifest.json`` ``outputs``; the
   pointer resolves; ``value == canonical_value(resolved)``; ``as_of == <file>["as_of"]``.
   Pass: ``verified``, note ``matches <source_url>``. Fail: ``rejected``, the note names each failed check.
   File and hash failures stop the checks: a file that fails its hash is not read.
3. **Any other source:** left ``pending`` and counted under ``needs_source_check``.

It writes only through ``store.set_verifier_status(..., agent="verifier")`` and reads only below ``root/runs``.

``brief_numbers_supported(brief_text, store, run_id)`` returns the problems with a brief; an empty list is a
pass. A brief cites findings as ``[F<id>]``; every number in a sentence must match a verified finding of the
run cited in that same sentence (rules in its docstring). ``brief_claims_cited`` adds the rules for sentences
without numbers: each one cites a finding, and a sentence that reads as an alert cites a BAM Tracker alert.

Research only, not investment advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from bam.agents.findings import VERIFIER, FindingNotFoundError, FindingsStore
from bam.agents.sources import PointerError, canonical_value, parse_run_source_url, resolve_pointer
from bam.agents.wording import BANNED_WORDS, DISCLAIMER

ROOT = Path(__file__).resolve().parents[3]
MANIFEST_FILE = "manifest.json"

# Buy/sell wording (``wording.BANNED_WORDS``, shared with the BAM Tracker). Whole words or phrases,
# case-insensitive, so "exit" is caught and "exiting" or "Buyback" are not.
_BANNED = [(w, re.compile(r"(?<![A-Za-z0-9])" + r"\s+".join(map(re.escape, w.split())) + r"(?![A-Za-z0-9])",
                          re.IGNORECASE)) for w in BANNED_WORDS]


def banned_words_in(claim: str) -> list[str]:
    """The ``BANNED_WORDS`` entries found in ``claim``, in list order."""
    return [w for w, rx in _BANNED if rx.search(claim or "")]


# --- verify_run ---------------------------------------------------------------------------------------

class _RunFile:
    """One run file (``snapshot.json`` or ``holdings.json``), loaded once per ``verify_run``: the parsed document or
    the reason it failed."""

    def __init__(self, root: Path, run_id: str, name: str):
        self.rel = f"runs/{run_id}/{name}"
        self.doc, self.error = None, None
        runs = (root / "runs").resolve()
        folder = (runs / run_id).resolve()
        if folder.parent != runs:   # sources already refuses such ids; belt and braces
            self.error = f"file missing: {self.rel} is not a folder under runs/"
            return
        path = folder / name
        if not path.is_file():
            self.error = f"file missing: {self.rel}"
            return
        want = _manifest_hash(folder / MANIFEST_FILE, name)
        if want is None:
            self.error = (f"hash mismatch: runs/{run_id}/{MANIFEST_FILE} is missing, unreadable or has no "
                          f"{name} entry in outputs")
            return
        got = hashlib.sha256(path.read_bytes()).hexdigest()
        if got != want:
            self.error = f"hash mismatch: {self.rel} has SHA-256 {got}, manifest.json says {want}"
            return
        try:
            self.doc = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            self.error = f"file unreadable: {self.rel} is not valid JSON ({e})"


def _manifest_hash(path: Path, name: str) -> str | None:
    """The SHA-256 that ``manifest.json`` ``outputs`` records for ``name``; None if there is none."""
    try:
        outputs = json.loads(path.read_text(encoding="utf-8")).get("outputs")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        return None
    hashes = [o.get("sha256") for o in outputs or [] if isinstance(o, dict) and o.get("path") == name]
    return hashes[0] if len(hashes) == 1 and isinstance(hashes[0], str) else None


def _check_run_file_finding(f: dict, run_id: str, name: str, pointer: str, files: dict, root: Path) -> list[str]:
    """Failed-check notes for one finding citing a run file; empty if it matches its source."""
    if (run_id, name) not in files:
        files[(run_id, name)] = _RunFile(root, run_id, name)
    snap = files[(run_id, name)]
    if snap.error:
        return [snap.error]
    problems = []
    try:
        want = canonical_value(resolve_pointer(snap.doc, pointer))
    except PointerError as e:
        problems.append(f"pointer missing: {e}")
    else:
        if f["value"] != want:
            problems.append(f"value differs: finding has {f['value']!r}, {f['source_url']} has {want!r}")
    snap_as_of = snap.doc.get("as_of") if isinstance(snap.doc, dict) else None
    if f["as_of"] != snap_as_of:
        problems.append(f"as_of differs: finding has {f['as_of']!r}, {snap.rel} has {snap_as_of!r}")
    return problems


def verify_run(store: FindingsStore, run_id: str, root: Path = ROOT) -> dict:
    """Check every ``pending`` finding of ``run_id`` (module docstring) and record the verdicts.

    Returns ``{"verified": n, "rejected": n, "needs_source_check": n, "rejected_ids": [...]}`` for the findings
    looked at in this call, ids ascending. Already verified or rejected findings are not looked at again, so a
    second call on the same run changes nothing.
    """
    root = Path(root)
    files: dict[tuple[str, str], _RunFile] = {}
    out = {"verified": 0, "rejected": 0, "needs_source_check": 0, "rejected_ids": []}
    for f in store.pending_for_verifier(run_id):
        problems = [f"banned wording: {w!r}" for w in banned_words_in(f["claim"])]
        try:
            parsed = parse_run_source_url(f["source_url"])
        except (ValueError, PointerError) as e:
            parsed = None
            kind = "holdings" if "/holdings.json#" in f["source_url"] else "snapshot"
            problems.append(f"bad source: {f['source_url']!r} has the {kind} form but is invalid ({e})")
        if parsed is not None:
            problems += _check_run_file_finding(f, *parsed, files, root)
        if problems:
            store.set_verifier_status(f["id"], "rejected", "; ".join(problems), agent=VERIFIER)
            out["rejected"] += 1
            out["rejected_ids"].append(f["id"])
        elif parsed is not None:
            store.set_verifier_status(f["id"], "verified", f"matches {f['source_url']}", agent=VERIFIER)
            out["verified"] += 1
        else:   # not a run-file source: left pending for the source check in C7
            out["needs_source_check"] += 1
    return out


# --- brief checker ------------------------------------------------------------------------------------

CITATION = re.compile(r"\[F(\d+)\]")
# Text removed from a sentence before its numbers are read. Exactly these, in this order:
EXEMPT = (
    ("citation [F<id>]", CITATION),
    ("ISO date YYYY-MM-DD", re.compile(r"(?<![\w-])\d{4}-\d{2}-\d{2}(?![\w-])")),
    ("rank phrase 'top N' / 'top-N'", re.compile(r"\btop[\s-]?\d+\b", re.IGNORECASE)),
    ("index name 'Nifty N' / 'NiftyN'", re.compile(r"\bnifty[\s-]?\d+\b", re.IGNORECASE)),
    ("the frozen rule constant '50% gate'", re.compile(r"\b50\s?%\s+(?:breadth\s+)?gate\b", re.IGNORECASE)),
    ("ordinal such as 1st, 2nd, 3rd, 10th", re.compile(r"(?<![\w.])\d+(?:st|nd|rd|th)\b", re.IGNORECASE)),
)
# A number: optional sign (ASCII or Unicode minus), digits with optional thousands commas, optional decimals,
# optional '%'. Not glued to a letter, digit, '_' or '.' on the left; on the right, not followed by a digit, an
# upper-case letter or '_', so a ticker such as 360ONE is not a number but "20.44pp" is.
NUMBER = re.compile(r"(?<![\w.])(?P<num>[+\-−]?\d+(?:,\d+)*(?:\.\d+)?)(?P<pct>\s?%)?(?![\dA-Z_])")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")


def split_sentences(text: str) -> list[str]:
    """Sentences: split after '.', '!' or '?' followed by white space, and at line breaks. Blanks dropped."""
    return [s.strip() for s in _SENTENCE_END.split(text or "") if s.strip()]


def _numbers(sentence: str) -> list[tuple[str, Decimal, int, bool]]:
    """(text as shown, value, decimals shown, has %) for each checked number in ``sentence``."""
    for _, rx in EXEMPT:
        sentence = rx.sub(" ", sentence)
    found = []
    for m in NUMBER.finditer(sentence):
        num = m["num"].replace("−", "-").replace(",", "")
        dec = len(num.split(".")[1]) if "." in num else 0
        found.append((m.group(0).strip(), Decimal(num), dec, bool(m["pct"])))
    return found


def _numeric(value: str | None) -> Decimal | None:
    """A finding's stored value as an exact decimal, or None if it is not a finite number."""
    if value is None:
        return None
    try:
        d = Decimal(value.strip())
    except (InvalidOperation, AttributeError):
        return None
    return d if d.is_finite() else None


def _roundings(exact: Decimal, decimals: int) -> set[Decimal]:
    """``exact`` rounded to ``decimals`` places: half up, half even, and Python's float formatting."""
    q = Decimal(1).scaleb(-decimals)
    out = {exact.quantize(q, ROUND_HALF_UP), exact.quantize(q, ROUND_HALF_EVEN)}
    f = float(exact)
    if math.isfinite(f):
        out.add(Decimal(f"{f:.{decimals}f}"))
    return out


def number_matches(shown: Decimal, decimals: int, pct: bool, value: str | None) -> bool:
    """Does a number shown in a brief match one finding value? (``brief_numbers_supported`` rules.)"""
    v = _numeric(value)
    if v is None:
        return False
    if shown in _roundings(v, decimals):
        return True
    return pct and 0 <= v <= 1 and shown in _roundings(v * 100, decimals)


def brief_numbers_supported(brief_text: str, store: FindingsStore, run_id: str) -> list[str]:
    """Problems with the numbers and citations in a brief; an empty list is a pass.

    Per sentence (``split_sentences``):

    - Each ``[F<id>]`` must be a finding that exists, belongs to ``run_id`` and is ``verified``.
    - The text in ``EXEMPT`` is removed, then every remaining ``NUMBER`` must match a verified finding of the
      run cited in the same sentence. A number matches a finding whose ``value`` is a finite number ``v`` if,
      rounded to the decimals shown (half up, half even or Python formatting), it equals ``v``; or, when it is
      shown with ``%`` and ``0 <= v <= 1``, it equals ``v * 100``. Signs are compared as shown, thousands
      commas are ignored.
    - A sentence with a number and no citation is a problem.

    Problems come in sentence order, each starting ``sentence <n>``.
    """
    problems = []
    for n, sentence in enumerate(split_sentences(brief_text), 1):
        ids = list(dict.fromkeys(int(i) for i in CITATION.findall(sentence)))
        values = []
        for fid in ids:
            try:
                f = store.get_finding(fid)
            except FindingNotFoundError:
                problems.append(f"sentence {n}: cites F{fid}, which does not exist")
                continue
            if f["run_id"] != run_id:
                problems.append(f"sentence {n}: cites F{fid}, which belongs to run {f['run_id']!r}, not {run_id!r}")
            elif f["verifier_status"] != "verified":
                problems.append(f"sentence {n}: cites F{fid}, which is {f['verifier_status']}, not verified")
            else:
                values.append(f["value"])
        nums = _numbers(sentence)
        if nums and not ids:
            problems.append(f"sentence {n}: {', '.join(t for t, *_ in nums)} has no [F<id>] citation")
            continue
        for text, shown, dec, pct in nums:
            if not any(number_matches(shown, dec, pct, v) for v in values):
                problems.append(f"sentence {n}: {text} does not match any verified finding cited in it "
                                f"({', '.join(f'F{i}' for i in ids)})")
    return problems


ALERT_PREFIX = "Alert:"   # BAM Tracker alert findings start their claim with this (bam_tracker.state_change_alerts)
# A brief sentence that reads as an alert: it starts with the word "alert" (any case, any punctuation after it).
_ALERT_SENTENCE = re.compile(r"^\W*alert\b", re.IGNORECASE)


def strip_disclaimer(text: str) -> str:
    """``text`` without the disclaimer. The brief template adds it once, so the model's own copy is dropped."""
    return "\n".join(line for line in (text or "").replace(DISCLAIMER, "").splitlines() if line.strip())


def brief_claims_cited(brief_text: str, store: FindingsStore, run_id: str) -> list[str]:
    """Problems with the claims in a brief that ``brief_numbers_supported`` does not cover; empty is a pass.

    The disclaimer is ignored. Per sentence (``split_sentences``):

    - A sentence with no number and no ``[F<id>]`` is a problem: every statement in a brief cites the finding it
      comes from, not only the ones with numbers. (A sentence with an uncited number is already reported by
      ``brief_numbers_supported``, so it is not reported again here.)
    - A sentence that starts with the word "alert" must cite a verified finding of the run whose claim starts
      ``Alert:``. Only the BAM Tracker makes alerts; a brief may report them, not invent them.

    Validity of each cited id (exists, this run, verified) is ``brief_numbers_supported``'s check.
    """
    problems = []
    for n, sentence in enumerate(split_sentences(strip_disclaimer(brief_text)), 1):
        ids = list(dict.fromkeys(int(i) for i in CITATION.findall(sentence)))
        if not ids and not _numbers(sentence):
            problems.append(f"sentence {n}: states something with no [F<id>] citation")
        if _ALERT_SENTENCE.match(sentence):
            alerts = []
            for fid in ids:
                try:
                    f = store.get_finding(fid)
                except FindingNotFoundError:
                    continue
                if (f["run_id"] == run_id and f["verifier_status"] == "verified"
                        and f["claim"].startswith(ALERT_PREFIX)):
                    alerts.append(fid)
            if not alerts:
                problems.append(f"sentence {n}: reads as an alert but cites no verified BAM Tracker alert finding")
    return problems
