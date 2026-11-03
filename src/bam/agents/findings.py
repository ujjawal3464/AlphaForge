"""C2 findings store: the shared SQLite table every agent writes its claims to (ARCHITECTURE §4, §5.2).

Hub and spoke: specialists write findings here, the orchestrator reads them, and the Verifier marks each one
``verified`` or ``rejected`` before anything reaches ``snapshot.json``. Standard library ``sqlite3`` only.

Hard rule 3 is enforced at the door: ``add_finding`` refuses a finding without a source name, a source link and
an as-of date, an as-of date after the day the finding was made, an unknown agent or an empty claim.

Findings are append-only. There is no API to change a claim, value, unit or source, or to delete a finding, and
the schema backs that with triggers that abort any such UPDATE or DELETE made outside this module. The only
mutable columns are ``verifier_status`` and ``verifier_note``, and only the Verifier may set them.

Research only, not investment advice.
"""
from __future__ import annotations

import math
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PATH = ROOT / "data" / "findings.db"   # data/ is git-ignored

# Agent roster, ARCHITECTURE §5.1 (display name in the comment). Exact, case-sensitive names.
AGENTS = (
    "orchestrator",   # Orchestrator
    "bam_tracker",    # BAM Tracker
    "portfolio",      # Portfolio
    "fixed_income",   # Fixed income & alternatives
    "news",           # News & Events
    "fundamentals",   # Fundamentals
    "macro",          # Macro
    "verifier",       # Verifier
)
VERIFIER = "verifier"
SUBJECT_TYPES = ("stock", "topic")
VERIFIER_STATUSES = ("pending", "verified", "rejected")
RUN_STATUSES = ("running", "completed", "failed")
# Indian sources date their numbers in IST. "as_of in the future" is judged against the IST calendar date of
# created_at, so a finding made at 01:00 IST (still yesterday in UTC) can cite today's NSE date.
IST = timezone(timedelta(hours=5, minutes=30))

# Column order of ``findings``; also the key set of every finding dict this module returns.
FINDING_COLUMNS = ("id", "run_id", "agent", "created_at", "subject_type", "subject", "claim", "value", "unit",
                   "source_url", "source_name", "as_of", "verifier_status", "verifier_note")

_q = lambda xs: ", ".join(f"'{x}'" for x in xs)  # noqa: E731  (constants only, never user input)

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS runs (
    run_id      TEXT PRIMARY KEY,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    status      TEXT NOT NULL DEFAULT 'running' CHECK (status IN ({_q(RUN_STATUSES)}))
);
CREATE TABLE IF NOT EXISTS findings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          TEXT NOT NULL REFERENCES runs(run_id),
    agent           TEXT NOT NULL CHECK (agent IN ({_q(AGENTS)})),
    created_at      TEXT NOT NULL,
    subject_type    TEXT NOT NULL CHECK (subject_type IN ({_q(SUBJECT_TYPES)})),
    subject         TEXT NOT NULL CHECK (length(trim(subject)) > 0),
    claim           TEXT NOT NULL CHECK (length(trim(claim)) > 0),
    value           TEXT,
    unit            TEXT,
    source_url      TEXT NOT NULL CHECK (length(trim(source_url)) > 0),
    source_name     TEXT NOT NULL CHECK (length(trim(source_name)) > 0),
    as_of           TEXT NOT NULL,
    verifier_status TEXT NOT NULL DEFAULT 'pending' CHECK (verifier_status IN ({_q(VERIFIER_STATUSES)})),
    verifier_note   TEXT
);
CREATE INDEX IF NOT EXISTS findings_run ON findings(run_id);
CREATE INDEX IF NOT EXISTS findings_subject ON findings(subject);
CREATE TRIGGER IF NOT EXISTS findings_no_delete BEFORE DELETE ON findings
BEGIN
    SELECT RAISE(ABORT, 'findings are append-only: delete is not allowed');
END;
CREATE TRIGGER IF NOT EXISTS findings_immutable BEFORE UPDATE ON findings
WHEN NEW.id IS NOT OLD.id OR NEW.run_id IS NOT OLD.run_id OR NEW.agent IS NOT OLD.agent
  OR NEW.created_at IS NOT OLD.created_at OR NEW.subject_type IS NOT OLD.subject_type
  OR NEW.subject IS NOT OLD.subject OR NEW.claim IS NOT OLD.claim OR NEW.value IS NOT OLD.value
  OR NEW.unit IS NOT OLD.unit OR NEW.source_url IS NOT OLD.source_url
  OR NEW.source_name IS NOT OLD.source_name OR NEW.as_of IS NOT OLD.as_of
BEGIN
    SELECT RAISE(ABORT, 'findings are append-only: only verifier_status and verifier_note may change');
END;
"""


class InvalidFindingError(ValueError):
    """A finding, run or verifier update broke a store rule. The message says which."""


class FindingNotFoundError(LookupError):
    """No finding (or run) with that id."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(t: datetime) -> str:
    if t.tzinfo is None:
        raise InvalidFindingError(f"timestamp {t!r} has no time zone; pass an aware datetime (UTC)")
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def _blank(s) -> bool:
    return s is None or not isinstance(s, str) or not s.strip()


def _as_of_date(as_of) -> date:
    """``as_of`` as a calendar date: a ``date`` (not a datetime) or an ISO ``YYYY-MM-DD`` string."""
    if as_of is None or (isinstance(as_of, str) and not as_of.strip()):
        raise InvalidFindingError("as_of is missing: every finding needs the date its source data is as of")
    if isinstance(as_of, datetime):
        raise InvalidFindingError(f"as_of must be a date, not a datetime: {as_of!r}")
    if isinstance(as_of, date):
        return as_of
    if isinstance(as_of, str):
        try:
            return date.fromisoformat(as_of.strip())
        except ValueError:
            pass
    raise InvalidFindingError(f"as_of {as_of!r} is not a date or a YYYY-MM-DD string")


def _value_text(value) -> str | None:
    """Stored as given: text unchanged, int/float via ``str`` (lossless round trip). Booleans are refused."""
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidFindingError(f"value must be text, a number or None, not {type(value).__name__}")
    if isinstance(value, float) and not math.isfinite(value):
        raise InvalidFindingError(f"value {value!r} is not a real number")
    return str(value)


class FindingsStore:
    """The findings database at ``path`` (default ``data/findings.db``). The schema is created if missing.

    Each call opens and closes its own connection, so nothing holds the file open between calls (Windows file
    locks) and each write is its own transaction.
    """

    def __init__(self, path: str | Path = DEFAULT_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.executescript(SCHEMA)

    def _connect(self):
        """A connection wrapped so ``with`` both commits (or rolls back) and closes it."""
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        return _Txn(con)

    # --- runs -----------------------------------------------------------------------------------------

    def start_run(self, run_id: str, started_at: datetime | None = None) -> None:
        if _blank(run_id):
            raise InvalidFindingError("run_id is empty")
        with self._connect() as con:
            if con.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,)).fetchone():
                raise InvalidFindingError(f"run {run_id!r} already exists")
            con.execute("INSERT INTO runs (run_id, started_at, status) VALUES (?, ?, 'running')",
                        (run_id, _utc_iso(started_at or utc_now())))

    def finish_run(self, run_id: str, status: str = "completed", finished_at: datetime | None = None) -> None:
        if status not in ("completed", "failed"):
            raise InvalidFindingError(f"run status {status!r} is not 'completed' or 'failed'")
        with self._connect() as con:
            row = con.execute("SELECT status FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise FindingNotFoundError(f"no run {run_id!r}")
            if row["status"] != "running":
                raise InvalidFindingError(f"run {run_id!r} is already {row['status']}")
            con.execute("UPDATE runs SET status = ?, finished_at = ? WHERE run_id = ?",
                        (status, _utc_iso(finished_at or utc_now()), run_id))

    def get_run(self, run_id: str) -> dict:
        with self._connect() as con:
            row = con.execute("SELECT run_id, started_at, finished_at, status FROM runs WHERE run_id = ?",
                              (run_id,)).fetchone()
        if row is None:
            raise FindingNotFoundError(f"no run {run_id!r}")
        return dict(row)

    # --- findings (append-only) -----------------------------------------------------------------------

    def add_finding(self, *, run_id: str, agent: str, subject_type: str, subject: str, claim: str,
                    source_url: str, source_name: str, as_of, value=None, unit: str | None = None,
                    created_at: datetime | None = None) -> int:
        """Validate and insert one finding; return its id. Raises ``InvalidFindingError`` on any rule break.

        ``as_of`` is the date the cited data is as of (``date`` or ``YYYY-MM-DD``). ``created_at`` defaults to
        now (UTC) and is settable for tests and replays only; it must be time-zone aware.
        """
        if agent not in AGENTS:
            raise InvalidFindingError(f"unknown agent {agent!r}; the roster is {', '.join(AGENTS)}")
        if subject_type not in SUBJECT_TYPES:
            raise InvalidFindingError(f"subject_type {subject_type!r} is not one of {', '.join(SUBJECT_TYPES)}")
        if _blank(subject):
            raise InvalidFindingError("subject is empty: name the stock or topic")
        if _blank(claim):
            raise InvalidFindingError("claim is empty")
        if _blank(source_url):
            raise InvalidFindingError("source_url is missing or blank: every claim needs a source link")
        if _blank(source_name):
            raise InvalidFindingError("source_name is missing or blank: every claim needs a named source")
        if unit is not None and not isinstance(unit, str):
            raise InvalidFindingError(f"unit must be text or None, not {type(unit).__name__}")
        as_of_d = _as_of_date(as_of)
        created = created_at or utc_now()
        created_iso = _utc_iso(created)
        made_on = created.astimezone(IST).date()
        if as_of_d > made_on:
            raise InvalidFindingError(f"as_of {as_of_d} is after the finding was made ({made_on} IST, "
                                      f"{created_iso} UTC): a source can't be dated in the future")
        value_t = _value_text(value)
        with self._connect() as con:
            run = con.execute("SELECT status FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if run is None:
                raise InvalidFindingError(f"no run {run_id!r}: call start_run first")
            if run["status"] != "running":
                raise InvalidFindingError(f"run {run_id!r} is {run['status']}; findings go into a running run")
            cur = con.execute(
                "INSERT INTO findings (run_id, agent, created_at, subject_type, subject, claim, value, unit, "
                "source_url, source_name, as_of) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, agent, created_iso, subject_type, subject.strip(), claim.strip(), value_t, unit,
                 source_url.strip(), source_name.strip(), as_of_d.isoformat()))
            return cur.lastrowid

    def get_finding(self, finding_id: int) -> dict:
        rows = self._select("WHERE id = ?", (finding_id,))
        if not rows:
            raise FindingNotFoundError(f"no finding {finding_id!r}")
        return rows[0]

    def findings_for_run(self, run_id: str) -> list[dict]:
        return self._select("WHERE run_id = ?", (run_id,))

    def findings_about(self, subject: str) -> list[dict]:
        """Every finding on ``subject`` across all runs (exact match after trimming), oldest first."""
        return self._select("WHERE subject = ?", (subject.strip(),))

    def pending_for_verifier(self, run_id: str) -> list[dict]:
        return self._select("WHERE run_id = ? AND verifier_status = 'pending'", (run_id,))

    def _select(self, where: str, params: tuple) -> list[dict]:
        with self._connect() as con:
            rows = con.execute(f"SELECT {', '.join(FINDING_COLUMNS)} FROM findings {where} ORDER BY id",
                               params).fetchall()
        return [dict(r) for r in rows]

    # --- verifier -------------------------------------------------------------------------------------

    def set_verifier_status(self, finding_id: int, status: str, note: str | None = None, *,
                            agent: str) -> None:
        """The Verifier marks a finding ``verified`` or ``rejected``.

        Rules: only ``agent == "verifier"`` may call it; status can't go back to ``pending``; once a finding is
        verified or rejected, switching it to the other state needs a non-blank note saying why. Setting the
        same state again is allowed and replaces the note only when a new one is given.
        """
        if agent != VERIFIER:
            raise InvalidFindingError(f"only the {VERIFIER!r} agent may set verifier status, not {agent!r}")
        if status not in ("verified", "rejected"):
            raise InvalidFindingError(f"verifier status {status!r} is not 'verified' or 'rejected'")
        if note is not None and not isinstance(note, str):
            raise InvalidFindingError(f"note must be text or None, not {type(note).__name__}")
        note = None if _blank(note) else note.strip()
        with self._connect() as con:
            row = con.execute("SELECT verifier_status, verifier_note FROM findings WHERE id = ?",
                              (finding_id,)).fetchone()
            if row is None:
                raise FindingNotFoundError(f"no finding {finding_id!r}")
            current = row["verifier_status"]
            if current != "pending" and current != status and note is None:
                raise InvalidFindingError(f"finding {finding_id} is already {current}; changing it to {status} "
                                          "needs a note saying why")
            new_note = row["verifier_note"] if note is None else note
            con.execute("UPDATE findings SET verifier_status = ?, verifier_note = ? WHERE id = ?",
                        (status, new_note, finding_id))

    # --- snapshot -------------------------------------------------------------------------------------

    def to_snapshot_section(self, run_id: str) -> dict:
        """The ``agents`` section of ``snapshot.json`` for one run, JSON-ready and in a stable order.

        ``{"run": {...}, "counts": {pending, verified, rejected}, "by_agent": {agent: [finding, ...]}}``.
        Agents are sorted by name and appear only if they made a finding; findings are in id order; every
        dict has its keys sorted. Rejected and pending findings are included with their status, so the
        snapshot writer decides what to show; nothing is dropped here.
        """
        run = self.get_run(run_id)
        findings = self.findings_for_run(run_id)
        by_agent: dict[str, list[dict]] = {}
        for f in findings:
            by_agent.setdefault(f["agent"], []).append({k: f[k] for k in sorted(FINDING_COLUMNS) if k != "run_id"})
        counts = {s: sum(f["verifier_status"] == s for f in findings) for s in sorted(VERIFIER_STATUSES)}
        return {"by_agent": {a: by_agent[a] for a in sorted(by_agent)}, "counts": counts,
                "run": {k: run[k] for k in sorted(run)}}


class _Txn:
    """``with`` block over a sqlite3 connection: commit on success, roll back on error, always close."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def __enter__(self) -> sqlite3.Connection:
        return self.con

    def __exit__(self, exc_type, exc, tb):
        with closing(self.con):
            if exc_type is None:
                self.con.commit()
            else:
                self.con.rollback()
        return False
