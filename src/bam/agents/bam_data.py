"""C3 ``bam-data`` tool functions: read-only, sourced access to ``bam snapshot`` outputs and the findings store.

C7 wraps these as the ``bam-data`` MCP (DATA_SOURCES §1, ARCHITECTURE §5.3). This module is plain Python: no MCP
or SDK import, no network, and nothing here writes, deletes or runs the engine. Agents read BAM through it and
interpret what it returns; they never compute the strategy themselves (hard rule 6).

Every tool returns one envelope, a dict with exactly these keys:

    {"tool", "ok", "data", "source_name", "source_url", "as_of", "caveats", "error"}

- ``sourced(...)`` builds a success envelope and refuses one without a source name, a source link or an as-of
  date (hard rule 3: every claim carries a source and as-of date).
- ``no_data(tool, reason)`` is the only other outcome: ``ok`` False, ``data`` None, the reason in ``error``. A
  tool returns it whenever something is missing, unreadable, outside ``root/runs`` or fails its hash check. It
  never guesses or falls back to another file.

A snapshot is trusted only after the SHA-256 of ``runs/<run_id>/snapshot.json`` matches the ``outputs`` entry in
the same folder's ``manifest.json`` (written by ``bam snapshot``, B1). Run ids are checked with
``sources.snapshot_source_url`` and the resolved folder must sit directly under ``root/runs``, so ``..``,
absolute paths and symlinks out of ``runs/`` are refused.

Research only, not investment advice.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from bam.agents.findings import FindingNotFoundError, FindingsStore
from bam.agents.sources import (SNAPSHOT_FILE, SNAPSHOT_SOURCE_NAME, PointerError, canonical_value,
                                resolve_pointer, snapshot_source_url)

ROOT = Path(__file__).resolve().parents[3]
MANIFEST_FILE = "manifest.json"
FINDINGS_DB = Path("data") / "findings.db"     # relative to root; the C2 default
FINDINGS_SOURCE_NAME = "findings store"
ENVELOPE_KEYS = ("tool", "ok", "data", "source_name", "source_url", "as_of", "caveats", "error")


class EnvelopeError(ValueError):
    """A tool tried to return a result without a source or an as-of date."""


# --- envelope -------------------------------------------------------------------------------------------

def _blank(s) -> bool:
    return s is None or not isinstance(s, str) or not s.strip()


def _iso_date(as_of) -> str:
    """``as_of`` as ``YYYY-MM-DD``: a ``date`` (not a datetime) or an ISO date string. Anything else raises."""
    if isinstance(as_of, datetime):
        raise EnvelopeError(f"as_of must be a date, not a datetime: {as_of!r}")
    if isinstance(as_of, date):
        return as_of.isoformat()
    if isinstance(as_of, str) and as_of.strip():
        try:
            return date.fromisoformat(as_of.strip()).isoformat()
        except ValueError:
            pass
    raise EnvelopeError(f"as_of {as_of!r} is missing or not a YYYY-MM-DD date: every result needs one")


def sourced(tool: str, data, source_name: str, source_url: str, as_of, caveats=()) -> dict:
    """A success envelope. Raises ``EnvelopeError`` for a blank tool, source name or source link, or a missing
    or malformed as-of date. Caveats are kept in order, as text."""
    if _blank(tool):
        raise EnvelopeError("tool name is blank")
    if _blank(source_name):
        raise EnvelopeError("source_name is missing or blank: every result needs a named source")
    if _blank(source_url):
        raise EnvelopeError("source_url is missing or blank: every result needs a source link")
    if isinstance(caveats, str):
        caveats = (caveats,)
    return {"tool": tool, "ok": True, "data": data, "source_name": source_name.strip(),
            "source_url": source_url.strip(), "as_of": _iso_date(as_of), "caveats": [str(c) for c in caveats],
            "error": None}


def no_data(tool: str, reason: str) -> dict:
    """The "no data" envelope: nothing returned, and the reason why. Never a guess or a fallback value."""
    if _blank(tool):
        raise EnvelopeError("tool name is blank")
    if _blank(reason):
        raise EnvelopeError("no_data needs a reason")
    return {"tool": tool, "ok": False, "data": None, "source_name": None, "source_url": None, "as_of": None,
            "caveats": [], "error": reason.strip()}


# --- reading snapshot folders (read-only) ---------------------------------------------------------------

class _NoData(Exception):
    """Internal: a snapshot folder can't be trusted; the message is the no_data reason."""


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_dir(root: Path, run_id) -> Path:
    """``root/runs/<run_id>``, after checking the id is one folder name and the folder resolves inside runs/."""
    try:
        snapshot_source_url(run_id, "")
    except ValueError as e:
        raise _NoData(str(e)) from None
    runs = (Path(root) / "runs").resolve()
    d = (runs / run_id).resolve()
    if d.parent != runs:
        raise _NoData(f"run id {run_id!r} resolves outside {runs.as_posix()}; refused")
    return d


def _load_snapshot(root: Path, run_id) -> dict:
    """The parsed snapshot of one run, after its SHA-256 matches the manifest. Raises ``_NoData`` otherwise."""
    d = _run_dir(root, run_id)
    snap_p, man_p = d / SNAPSHOT_FILE, d / MANIFEST_FILE
    if not d.is_dir():
        raise _NoData(f"no run folder runs/{run_id}")
    if not snap_p.is_file():
        raise _NoData(f"runs/{run_id} has no {SNAPSHOT_FILE}")
    if not man_p.is_file():
        raise _NoData(f"runs/{run_id} has no {MANIFEST_FILE}; the snapshot can't be hash-checked")
    try:
        manifest = json.loads(man_p.read_text(encoding="utf-8"))
        outputs = manifest["outputs"]
        known = [o["sha256"] for o in outputs if o.get("path") == SNAPSHOT_FILE]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise _NoData(f"runs/{run_id}/{MANIFEST_FILE} is unreadable or has no outputs list ({e})") from None
    if len(known) != 1:
        raise _NoData(f"runs/{run_id}/{MANIFEST_FILE} lists {SNAPSHOT_FILE} {len(known)} times in outputs, not once")
    actual = _sha256(snap_p)
    if actual != known[0]:
        raise _NoData(f"runs/{run_id}/{SNAPSHOT_FILE} SHA-256 {actual} does not match the manifest's {known[0]}; "
                      "the file changed after it was written")
    try:
        snap = json.loads(snap_p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise _NoData(f"runs/{run_id}/{SNAPSHOT_FILE} is not valid JSON ({e})") from None
    if not isinstance(snap, dict):
        raise _NoData(f"runs/{run_id}/{SNAPSHOT_FILE} is not a JSON object")
    try:
        as_of = _iso_date(snap.get("as_of"))
    except EnvelopeError:
        raise _NoData(f"runs/{run_id}/{SNAPSHOT_FILE} has no valid as_of") from None
    if manifest.get("as_of") is not None and manifest.get("as_of") != as_of:
        raise _NoData(f"runs/{run_id}: manifest as_of {manifest.get('as_of')!r} differs from the snapshot's {as_of!r}")
    return snap


def _scan(root: Path) -> tuple[list[dict], list[str]]:
    """Every trusted snapshot under ``root/runs`` (sorted by as_of, then run id) and the caveats for the folders
    skipped. Folders without a snapshot.json (backtest runs, pytest's temp folder) are not snapshots and are
    passed over silently."""
    runs = Path(root) / "runs"
    rows, caveats = [], []
    if not runs.is_dir():
        return rows, caveats
    for d in sorted(p for p in runs.iterdir() if p.is_dir()):
        if not (d / SNAPSHOT_FILE).is_file():
            continue
        try:
            snap = _load_snapshot(root, d.name)
        except _NoData as e:
            caveats.append(f"skipped runs/{d.name}: {e}")
            continue
        rows.append({"run_id": d.name, "as_of": _iso_date(snap["as_of"]), "data_version": snap.get("data_version"),
                     "git_commit": snap.get("git_commit")})
    rows.sort(key=lambda r: (r["as_of"], r["run_id"]))
    return rows, caveats


# --- tools ----------------------------------------------------------------------------------------------

def list_snapshots(root: Path = ROOT) -> dict:
    """Every hash-checked ``runs/*/snapshot.json``: run id, as_of, data_version and git_commit, sorted by as_of
    then run id. Folders with a snapshot but no manifest, a bad manifest or a hash mismatch are left out and
    named in caveats. The envelope's as_of is the latest snapshot's."""
    tool = "list_snapshots"
    rows, caveats = _scan(root)
    if not rows:
        return no_data(tool, "no hash-checked snapshots under runs/" + (f" ({'; '.join(caveats)})" if caveats else ""))
    return sourced(tool, rows, SNAPSHOT_SOURCE_NAME, "runs/*/snapshot.json", rows[-1]["as_of"], caveats)


def get_bam_status(run_id: str | None = None, root: Path = ROOT) -> dict:
    """The full snapshot of ``run_id``, or of the latest as_of (ties: the last run id) when ``run_id`` is None.

    ``data`` is the snapshot dict, ``source_url`` is ``runs/<run_id>/snapshot.json#`` and ``as_of`` is the
    snapshot's. The snapshot's own caveats are copied into the envelope's caveats."""
    tool = "get_bam_status"
    caveats = []
    if run_id is None:
        rows, skipped = _scan(root)
        if not rows:
            return no_data(tool, "no hash-checked snapshots under runs/" + (f" ({'; '.join(skipped)})" if skipped else ""))
        run_id = rows[-1]["run_id"]
        caveats.append(f"latest of {len(rows)} hash-checked snapshot(s): run {run_id}, as of {rows[-1]['as_of']}")
        caveats += skipped
    try:
        snap = _load_snapshot(root, run_id)
    except _NoData as e:
        return no_data(tool, str(e))
    caveats += [str(c) for c in snap.get("caveats") or []]
    return sourced(tool, snap, SNAPSHOT_SOURCE_NAME, snapshot_source_url(run_id, ""), snap["as_of"], caveats)


def get_snapshot_value(run_id: str, pointer: str, root: Path = ROOT) -> dict:
    """One value of a hash-checked snapshot, for citing: ``data`` is ``{"pointer", "value", "canonical_value"}``
    and ``source_url`` is ``runs/<run_id>/snapshot.json#<pointer>``. A finding that cites this value stores
    ``canonical_value`` as its value. A pointer that doesn't resolve gives no_data."""
    tool = "get_snapshot_value"
    try:
        snap = _load_snapshot(root, run_id)
        url = snapshot_source_url(run_id, pointer)
        value = resolve_pointer(snap, pointer)
    except _NoData as e:
        return no_data(tool, str(e))
    except PointerError as e:
        return no_data(tool, f"pointer does not resolve in runs/{run_id}/{SNAPSHOT_FILE}: {e}")
    return sourced(tool, {"pointer": pointer, "value": value, "canonical_value": canonical_value(value)},
                   SNAPSHOT_SOURCE_NAME, url, snap["as_of"])


def get_findings(run_id: str, db_path: str | Path | None = None, root: Path = ROOT) -> dict:
    """``FindingsStore.to_snapshot_section(run_id)`` from the findings database (default ``root/data/findings.db``).

    The database must already exist inside ``root`` and already hold the C2 tables; this tool never creates a
    database or a table. The envelope's as_of is the run's start date (UTC); every finding also carries its
    own as_of and verifier status."""
    tool = "get_findings"
    path = Path(db_path) if db_path is not None else Path(root) / FINDINGS_DB
    if not path.is_absolute():
        path = Path(root) / path
    path = path.resolve()
    if not path.is_relative_to(Path(root).resolve()):
        return no_data(tool, f"findings database {path.as_posix()} is outside the project root; refused")
    if not path.is_file():
        return no_data(tool, f"no findings database at {path.as_posix()}")
    # Check the tables with a read-only connection first, so FindingsStore's CREATE IF NOT EXISTS never adds any.
    try:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as con:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    except sqlite3.Error as e:
        return no_data(tool, f"findings database {path.as_posix()} is unreadable ({e})")
    if not {"runs", "findings"} <= tables:
        return no_data(tool, f"{path.as_posix()} is not a findings database (no runs/findings tables)")
    try:
        section = FindingsStore(path).to_snapshot_section(run_id)
    except FindingNotFoundError as e:
        return no_data(tool, str(e))
    except sqlite3.Error as e:
        return no_data(tool, f"findings database {path.as_posix()} is unreadable ({e})")
    try:
        rel = path.relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        rel = path.as_posix()
    caveats = ["each finding has its own as_of; verifier status is as read now and may change",
               f"counts: {section['counts']}"]
    return sourced(tool, section, FINDINGS_SOURCE_NAME, f"{rel}?run_id={run_id}", section["run"]["started_at"][:10],
                   caveats)


# Name → function, for C7 to register as the bam-data MCP. Every entry is read-only.
TOOLS = {
    "list_snapshots": list_snapshots,
    "get_bam_status": get_bam_status,
    "get_snapshot_value": get_snapshot_value,
    "get_findings": get_findings,
}
