# Handoff C3: `bam-data` tool functions

Branch `c3-bam-data-tools`, cut from `main` at `26a8b5a`. Cloud session, 3 Nov 2026.

## What changed

Only the three files the brief lists:

- `src/bam/agents/bam_data.py` (new): the envelope helpers, four read-only tools and the `TOOLS` registry. No MCP or
  SDK import, no new dependency, no network.
- `tests/unit/test_bam_data.py` (new): 59 fast tests on synthetic snapshot folders written by the real
  `cli.snapshot` (B1), using the same `fake_root` trick as `tests/unit/test_snapshot.py`.
- `docs/handoff_C3.md` (this file).

### Envelope

Every tool returns a dict with exactly these keys, in this order (`ENVELOPE_KEYS`):

| Key | Success (`sourced`) | No data (`no_data`) |
|---|---|---|
| `tool` | tool name | tool name |
| `ok` | `True` | `False` |
| `data` | the result | `None` |
| `source_name` | non-blank text | `None` |
| `source_url` | non-blank text | `None` |
| `as_of` | `YYYY-MM-DD` | `None` |
| `caveats` | list of text (may be empty) | `[]` |
| `error` | `None` | the reason (non-blank) |

- `sourced(tool, data, source_name, source_url, as_of, caveats=())` raises `EnvelopeError` for a blank tool name,
  a blank or missing source name or link, or an `as_of` that is missing, a datetime, or not a valid ISO date. A
  `date` or `YYYY-MM-DD` string is accepted and stored as `YYYY-MM-DD`. A single caveat string becomes a
  one-item list.
- `no_data(tool, reason)` raises `EnvelopeError` for a blank tool name or a blank reason.

### Snapshot trust rule (used by every snapshot tool)

A run folder `runs/<run_id>` is read only if all of these hold, else the tool returns `no_data` with the reason:

1. `run_id` passes `sources.snapshot_source_url` (one folder name; no `/`, `\`, `..`, `#`, no leading `.` or `-`).
   This refuses `..`, `../x`, absolute paths (`/etc`, `C:\Windows`, `C:/x`), blank ids and non-strings.
2. The resolved folder (symlinks followed) sits directly under `root/runs`. A symlink out of `runs/` is refused.
3. The folder, `snapshot.json` and `manifest.json` exist.
4. `manifest.json` parses and its `outputs` list has exactly one entry with `path == "snapshot.json"`.
5. The SHA-256 of `snapshot.json` equals that entry's `sha256`.
6. `snapshot.json` parses as a JSON object with a valid `as_of`.
7. If the manifest has an `as_of`, it equals the snapshot's.

### Tools (`TOOLS` dict, in this order)

| Tool | Signature | `data` | `source_name` | `source_url` | `as_of` | `caveats` |
|---|---|---|---|---|---|---|
| `list_snapshots` | `(root=ROOT)` | list of `{run_id, as_of, data_version, git_commit}`, sorted by as_of then run id | `bam snapshot` | `runs/*/snapshot.json` | latest listed snapshot's | one `skipped runs/<id>: <reason>` per folder that has a `snapshot.json` but fails the trust rule |
| `get_bam_status` | `(run_id=None, root=ROOT)` | the snapshot dict | `bam snapshot` | `runs/<run_id>/snapshot.json#` | the snapshot's | when `run_id` is None: `latest of N hash-checked snapshot(s): run <id>, as of <date>` and the skipped-folder caveats; then the snapshot's own `caveats` |
| `get_snapshot_value` | `(run_id, pointer, root=ROOT)` | `{pointer, value, canonical_value}` | `bam snapshot` | `runs/<run_id>/snapshot.json#<pointer>` | the snapshot's | none |
| `get_findings` | `(run_id, db_path=None, root=ROOT)` | `FindingsStore.to_snapshot_section(run_id)` | `findings store` | `<db path relative to root>?run_id=<run_id>` | the run's `started_at` date (UTC) | "each finding has its own as_of; verifier status is as read now and may change", and the counts |

`no_data` cases:

- `list_snapshots` / `get_bam_status(None)`: no `runs/` folder, or no folder passes the trust rule. The reason
  includes the skipped-folder reasons.
- `get_bam_status(run_id)` / `get_snapshot_value`: any trust-rule failure. `get_snapshot_value` also returns
  no_data for a pointer that is malformed or doesn't resolve, and for `run_id=None`.
- `get_findings`:
  - the database path is outside `root`
  - no database at the path
  - the file isn't a readable SQLite database, or has no `runs` and `findings` tables
  - no such run

Folders under `runs/` with no `snapshot.json` (backtest runs, `.pytest_tmp`) aren't snapshots and are skipped with no
caveat. Extra files inside a snapshot folder are ignored.

The latest snapshot is chosen by `(as_of, run_id)`: the latest as_of wins, and on a tie the run id that sorts last.
Folders that fail the trust rule are never picked, even when they are dated later.

## What was checked

- `python -m pytest -p no:cacheprovider tests/unit/test_bam_data.py -q` → `59 passed in 5.73s`.
- `python -m pytest -p no:cacheprovider -m "not golden" -q` → `677 passed, 187 deselected, 1 xfailed in 31.09s`.
  The xfail (`test_close_fill_with_no_close_that_day_is_not_filled`) is already on `main` and documented in
  `docs/A10_LOOKAHEAD.md`.
- The tests cover:
  - Envelope rules: keys and order, blank source, bad or missing as_of.
  - Folder problems: missing folder, missing file, missing manifest, a tampered snapshot (hash mismatch), an
    unreadable manifest, a manifest that doesn't list `snapshot.json`, and a manifest as_of that differs. Extra
    non-snapshot folders and files are also covered.
  - Choosing the latest snapshot, including ties on as_of and a later-dated bad folder.
  - 15 pointers round-tripping through `canonical_value`, including `""`, null, list, object, bool and floats
    (lossless). Bad pointers return no_data.
  - Path traversal: 16 bad run ids, plus a symlink out of `runs/`.
  - `get_findings`: the success case and every no_data case.
  - Read-only: a listing of every file and folder under `root`, with SHA-256 of each file, is identical before and
    after each of 30 tool calls. Those calls include the failing ones and the SQLite reads, and a missing database
    is not created.

## What wasn't checked, and why

- No real `runs/<id>/snapshot.json` from `data/raw/legacy`: that data isn't in the cloud. The tests use real B1
  folders written by `cli.snapshot` on the synthetic market, so the file format is the real one.
- The symlink test is skipped on Windows (symlinks need extra rights there). The containment check also runs on
  Windows through the normal run-id tests.
- No MCP wrapping. That is C7's job.

## Open questions for the owner

1. **`get_findings` and the database path.** `db_path` must resolve inside the project root, so an agent can't
   point the tool at another file on the PC. Is that the rule you want, or should C7 fix the path to
   `data/findings.db` and not expose it at all?
2. **`get_findings` as_of.** The envelope uses the run's start date. Each finding carries its own `as_of`. Is the
   run's start date the right date for the envelope?
3. **Strictness.** A manifest `as_of` that differs from the snapshot's makes the folder untrusted (rule 7). That is
   stricter than the brief asks. B1 always writes them equal, so this only fires on edited folders.
4. **`list_snapshots` hash-checks every folder.** The brief only asks to skip folders without a manifest. Hash-checking
   every folder keeps a tampered folder out of the list and out of the "latest" choice, but it reads every snapshot.
   That is fine for a few hundred runs.

## Exact Windows commands for local verification on real data

From the repository root on the owner's PC (PowerShell):

```powershell
git fetch origin c3-bam-data-tools
git switch c3-bam-data-tools
python -m pytest -p no:cacheprovider -m "not golden"
python -m pytest -p no:cacheprovider tests/unit/test_bam_data.py -v
```

Then against the real `runs/` folder (read-only; this writes nothing):

```powershell
python -c "from bam.agents import bam_data as bd; import json; print(json.dumps(bd.list_snapshots(), indent=2))"
python -c "from bam.agents import bam_data as bd; e = bd.get_bam_status(); print(e['ok'], e['source_url'], e['as_of']); print(e['caveats'])"
python -c "from bam.agents import bam_data as bd; import json; print(json.dumps(bd.get_snapshot_value('<run_id>', '/breadth/value'), indent=2))"
python -c "from bam.agents import bam_data as bd; e = bd.get_findings('<findings_run_id>'); print(e['ok'], e['error'] or e['data']['counts'])"
```

Replace `<run_id>` with a folder name from the `list_snapshots` output, for example the B1 check run. Check these:

- `get_snapshot_value` returns `canonical_value` equal to `str()` of `breadth.value` in that `snapshot.json`.
- `git status` shows no change under `runs/` or `data/` afterwards.

If `PYTHONPATH` isn't set, prefix each command with `$env:PYTHONPATH="src";`.

Research only, not investment advice. Past results don't predict future returns.
