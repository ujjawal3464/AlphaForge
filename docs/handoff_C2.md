# Handoff C2: findings store (SQLite)

Branch `c2-findings-store`, cut from `main` at `17e74fa`. Cloud session, 3 Nov 2026.

## What changed

| File | Change |
|---|---|
| `src/bam/agents/findings.py` | New. `FindingsStore`, `InvalidFindingError`, `FindingNotFoundError`, roster and schema constants |
| `tests/unit/test_findings.py` | New. 95 fast tests on `tmp_path` SQLite files |
| `docs/handoff_C2.md` | This file |

`src/bam/agents/__init__.py` already exists on `main` (empty, from the Phase A bootstrap), so this branch doesn't
touch it. No new dependency: only standard-library `sqlite3`, `datetime`, `math`, `pathlib`, `contextlib`.

### API

- `FindingsStore(path=DEFAULT_PATH)`: `DEFAULT_PATH` is `<repo>/data/findings.db`. `data/` is git-ignored. Creates
  the parent folder and the schema if they are missing, and does nothing to an existing schema. Each call opens and
  closes its own connection, so the file isn't left locked on Windows. Each write is one transaction.
- Runs: `start_run(run_id, started_at=None)`, `finish_run(run_id, status="completed"|"failed", finished_at=None)`,
  `get_run(run_id)`.
- `add_finding(*, run_id, agent, subject_type, subject, claim, source_url, source_name, as_of, value=None,
  unit=None, created_at=None) -> id`. All arguments are keyword-only.
- Queries: `get_finding(id)`, `findings_for_run(run_id)`, `findings_about(subject)` (across all runs),
  `pending_for_verifier(run_id)`. Each returns a list of dicts in id order.
- `set_verifier_status(id, status, note=None, *, agent)`.
- `to_snapshot_section(run_id)`.

### Validation in `add_finding` (raises `InvalidFindingError`)

- **Agent** must be in `AGENTS`: `orchestrator, bam_tracker, portfolio, fixed_income, news, fundamentals, macro,
  verifier`. These are snake_case ids for the eight roles in ARCHITECTURE §5.1. Matching is exact and
  case-sensitive.
- **`source_url` and `source_name`** must be present and not blank or whitespace-only.
- **`as_of`** must be present, and either a `date` or a `YYYY-MM-DD` string. Datetimes, other formats and ints are
  refused.
- **`as_of` may not be in the future.** It must not be later than the IST calendar date of `created_at` (see
  question 2).
- **`claim` and `subject`** must not be empty. `subject_type` must be `stock` or `topic`.
- **`created_at`** defaults to now (UTC), stored as ISO with `+00:00`. A naive datetime is refused.
- **`value`** may be text, int, float or None. Numbers are stored with `str()`, which round-trips without loss.
  `bool`, NaN, ±inf, lists and dicts are refused. `unit` must be text or None.
- **The run** must exist and still be `running`. This rule is my addition (see question 3).
- Text fields are stripped of leading and trailing whitespace. A refused finding inserts nothing.

### Append-only

- There is no update or delete method. A test pins the full public method list and checks that no name contains
  update, delete, remove, edit, replace, drop, purge or clear.
- The schema backs this with two triggers:
  - `findings_no_delete` aborts any `DELETE`.
  - `findings_immutable` aborts any `UPDATE` that changes a column other than `verifier_status` or `verifier_note`.
  - Tests check both triggers with raw `sqlite3` connections, for every content column.

### Verifier rules

- **Only the Verifier.** Only `agent="verifier"` may set the status. `agent` is keyword-only and required.
- **Allowed values.** The new status must be `verified` or `rejected`. Nothing can go back to `pending`.
- **Changing an outcome needs a note.** Once a finding is verified or rejected, switching it to the other state
  needs a non-blank note.
- **Repeating an outcome.** Setting the same state again is allowed. It keeps the old note unless a new one is
  given.
- **Unknown id.** An unknown finding id raises `FindingNotFoundError`.

### Snapshot section

`to_snapshot_section(run_id)` returns `{"by_agent", "counts", "run"}`:

- `by_agent`: a dict from agent name to that agent's findings. Agents are sorted by name, and only agents with
  findings appear. Findings are in id order. Each finding dict has these keys, sorted: `agent, as_of, claim,
  created_at, id, source_name, source_url, subject, subject_type, unit, value, verifier_note, verifier_status`.
- `counts`: `{pending, rejected, verified}`.
- `run`: `{finished_at, run_id, started_at, status}`.

Every dict's keys are already sorted, so `json.dumps(s) == json.dumps(s, sort_keys=True)`, and a test checks this.
Pending and rejected findings are included with their status. Whoever writes the snapshot decides what to show.

### Schema

```sql
CREATE TABLE IF NOT EXISTS runs (
    run_id      TEXT PRIMARY KEY,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    status      TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'completed', 'failed'))
);
CREATE TABLE IF NOT EXISTS findings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          TEXT NOT NULL REFERENCES runs(run_id),
    agent           TEXT NOT NULL CHECK (agent IN ('orchestrator', 'bam_tracker', 'portfolio', 'fixed_income', 'news', 'fundamentals', 'macro', 'verifier')),
    created_at      TEXT NOT NULL,
    subject_type    TEXT NOT NULL CHECK (subject_type IN ('stock', 'topic')),
    subject         TEXT NOT NULL CHECK (length(trim(subject)) > 0),
    claim           TEXT NOT NULL CHECK (length(trim(claim)) > 0),
    value           TEXT,
    unit            TEXT,
    source_url      TEXT NOT NULL CHECK (length(trim(source_url)) > 0),
    source_name     TEXT NOT NULL CHECK (length(trim(source_name)) > 0),
    as_of           TEXT NOT NULL,
    verifier_status TEXT NOT NULL DEFAULT 'pending' CHECK (verifier_status IN ('pending', 'verified', 'rejected')),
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
```

## What was checked

All runs used Linux and Python 3.13.18, after `pip install -r requirements.txt`.

- **New tests.** `python -m pytest -p no:cacheprovider -q tests/unit/test_findings.py`: **95 passed**.
- **Fast suite.** `python -m pytest -p no:cacheprovider -m "not golden"`: **1 failed, 250 passed, 179 deselected,
  1 xfailed**.
- **The one failure is already on `main` and isn't caused by C2.** It is
  `tests/golden/test_golden.py::test_protected_facts_match_runner`. I removed this branch's two new files
  (`git stash -u`) and ran the test on `main` alone: it fails the same way.
  - Cause: commit `902dafd` (data version v2) put the v2 early-period lines in `docs/STRATEGY_RULES.md` §3
    (`2016–2020 18.11% → 25.00%`, `2017–2020 16.88% → 25.53%`). The v1 lines are still there (`18.02% → 24.91%`,
    `16.77% → 25.42%`).
  - The test's regex `(\d{4})–2020 ([\d.]+)% → ([\d.]+)%` now matches all four lines. It compares them against
    `lr.PROTECTED_EARLY`, which holds only the v1 values.
  - The fix belongs in `tests/golden/test_golden.py` and/or `docs/STRATEGY_RULES.md`, which are outside C2's file
    list, so I didn't touch them (standing rule 3).
  - I pushed anyway because nothing in C2 affects this test. Standing rule 6 says the suite must pass before a
    push, so please confirm you accept this.
- **Test temp folder.** A fresh clone has no `runs/` folder, so pytest's `--basetemp=runs/.pytest_tmp` failed with
  `FileNotFoundError` until I ran `mkdir runs`. That folder is git-ignored and not committed. On the owner's PC
  `runs/` already exists.

## What wasn't checked

- **Windows.** Nothing ran on Windows, in particular file locking on `tmp_path` and the `data/findings.db` default.
  Every connection is closed after each call, so a locked file isn't expected.
- **Real agents.** No agent writes to the store yet, and it isn't wired into `bam snapshot` (B1) or the
  orchestrator.
- **Concurrency.** Specialists running in parallel would each open short transactions. SQLite serialises the
  writes, but there is no load test.

## Open questions for the owner

1. **Agent ids.** `AGENTS` uses snake_case ids, not the display names in ARCHITECTURE §5.1 (`"BAM Tracker"` is
   refused, `"bam_tracker"` is accepted). Should ARCHITECTURE §5.1 list these ids?
2. **Which calendar "future" uses.** `as_of` counts as "in the future" against `created_at`'s **IST** calendar
   date, not the UTC date. A finding made at 01:00 IST on 3 Nov is still 2 Nov in UTC, but it can cite a 3 Nov
   NSE date. Is IST correct?
3. **Rules I added.** I added rules the spec doesn't ask for:
   - a finding must belong to an existing, still-running run;
   - `value` refuses booleans, NaN and infinity.
   
   Keep them or drop them?
4. **Rejection notes.** A first rejection needs no note; the spec only requires one when an outcome changes. Should
   every `rejected` need a reason?
5. **Note history.** Changing a verifier outcome overwrites `verifier_note`, so earlier notes aren't kept. If you
   want that history, a separate append-only `verifier_log` table would be a follow-up task.
6. **`source_url` format.** `source_url` only has to be non-blank. Internal sources such as
   `runs/<id>/snapshot.json` are allowed. Should it require `http(s)://` or a known file path?
7. **The `main` test failure.** `test_protected_facts_match_runner` is described above. Is anyone fixing it?

## Windows commands for the local session

```bat
git fetch origin c2-findings-store
git checkout c2-findings-store
.venv\Scripts\python -m pytest -p no:cacheprovider tests\unit\test_findings.py -q
.venv\Scripts\python -m pytest -p no:cacheprovider -m "not golden"
.venv\Scripts\python -c "import sys; sys.path.insert(0, 'src'); from bam.agents.findings import FindingsStore, DEFAULT_PATH; print(DEFAULT_PATH)"
git check-ignore -v data\findings.db
```

The last command should report `.gitignore:2:/data/`. C2 needs no real data. The golden tests and
`test_protected_facts_match_runner` aren't affected by this branch.

Research only, not investment advice. Past results don't predict future returns.
