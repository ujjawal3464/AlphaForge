# Handoff C6: agent usage and token log

Branch `c6-usage-log`, cut from `main` at `26a8b5a`. Cloud session, 3 Nov 2026.

## What changed

| File | Change |
|---|---|
| `src/bam/agents/usage.py` | New. `UsageLog`, `from_sdk_result`, `InvalidUsageError`, schema and column constants |
| `tests/unit/test_usage.py` | New. 108 fast tests on `tmp_path` SQLite files |
| `docs/handoff_C6.md` | This file |

No new dependency: standard-library `sqlite3`, `datetime`, `math`, `pathlib` only. The Agent SDK is not imported.
`usage.py` reuses `AGENTS`, `DEFAULT_PATH` and the private `_Txn` connection wrapper from `findings.py`, which is
read and not changed (see question 4).

### Schema

Same file as the findings store (`data/findings.db` by default), its own table. Everything is
`CREATE ... IF NOT EXISTS`, and the script names no findings object, so it can run any number of times, before or
after `FindingsStore`, without touching `runs` or `findings`.

```sql
CREATE TABLE IF NOT EXISTS agent_usage (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id                TEXT NOT NULL CHECK (length(trim(run_id)) > 0),
    agent                 TEXT NOT NULL CHECK (agent IN (<findings.AGENTS>)),
    model                 TEXT NOT NULL CHECK (length(trim(model)) > 0),
    started_at            TEXT NOT NULL,                 -- UTC ISO, microseconds, +00:00
    finished_at           TEXT NOT NULL CHECK (finished_at >= started_at),
    input_tokens          INTEGER NOT NULL CHECK (input_tokens >= 0),
    output_tokens         INTEGER NOT NULL CHECK (output_tokens >= 0),
    cache_read_tokens     INTEGER NOT NULL CHECK (cache_read_tokens >= 0),
    cache_creation_tokens INTEGER NOT NULL CHECK (cache_creation_tokens >= 0),
    cost_usd              REAL CHECK (cost_usd IS NULL OR cost_usd >= 0),
    num_turns             INTEGER NOT NULL CHECK (num_turns >= 0),
    status                TEXT NOT NULL CHECK (status IN ('ok', 'error')),
    error                 TEXT
);
CREATE INDEX IF NOT EXISTS agent_usage_run ON agent_usage(run_id);
CREATE INDEX IF NOT EXISTS agent_usage_started ON agent_usage(started_at);
CREATE TRIGGER IF NOT EXISTS agent_usage_no_delete BEFORE DELETE ON agent_usage
BEGIN SELECT RAISE(ABORT, 'agent usage rows are append-only: delete is not allowed'); END;
CREATE TRIGGER IF NOT EXISTS agent_usage_no_update BEFORE UPDATE ON agent_usage
BEGIN SELECT RAISE(ABORT, 'agent usage rows are append-only: update is not allowed'); END;
```

Append-only follows C2's trigger approach, but stricter: usage rows have no mutable column, so every UPDATE aborts.

### API

- `UsageLog(path=DEFAULT_PATH)`: creates the parent folder and the schema if missing. One connection per call, as
  in C2 (Windows file locks).
- `record(*, run_id, agent, model, started_at, finished_at, input_tokens, output_tokens, cache_read_tokens,
  cache_creation_tokens, num_turns, cost_usd=None, status="ok", error=None) -> id`. Keyword-only.
- `from_sdk_result(result) -> dict` returns exactly the keys `input_tokens, output_tokens, cache_read_tokens,
  cache_creation_tokens, cost_usd, num_turns`, so C7 can call
  `log.record(run_id=..., agent=..., model=..., started_at=..., finished_at=..., **from_sdk_result(msg))`.
- `usage_for_run(run_id)`: rows in id order.
- `summary_by_agent(since=None, until=None)`: one dict per (agent, model), sorted by agent then model, over rows with
  `since <= started_at < until` (either bound open).
- `to_snapshot_section(run_id)`:
  `{"by_agent": {agent: {totals..., "models": [sorted]}}, "run_id": ..., "total": {totals...}}`, every level with
  sorted keys. A run with no rows gives `by_agent: {}` and zero totals (cost `null`).
- Totals keys (both summaries): `cache_creation_tokens, cache_read_tokens, cost_unreported, cost_usd, errors,
  input_tokens, invocations, num_turns, ok, output_tokens`. `cost_usd` sums reported costs only (`math.fsum`) and
  is `None` when no row reported one. `cost_unreported` counts rows without a reported cost, so a partial sum
  shows as partial.

### `from_sdk_result` mapping

| Our field | Read from | Missing or None |
|---|---|---|
| `input_tokens` | `usage.input_tokens` | `InvalidUsageError` |
| `output_tokens` | `usage.output_tokens` | `InvalidUsageError` |
| `cache_read_tokens` | `usage.cache_read_input_tokens` | `InvalidUsageError` |
| `cache_creation_tokens` | `usage.cache_creation_input_tokens` | `InvalidUsageError` |
| `num_turns` | `num_turns` | `InvalidUsageError` |
| `cost_usd` | `total_cost_usd` | `None` (never estimated) |

The result and its `usage` can each be a dict or an object (attribute access). `usage` itself missing or None is an
error. Counts must be non-negative ints (not bools or floats). Other fields are ignored.

### Validation in `record` (raises `InvalidUsageError`)

- `agent` must be in `findings.AGENTS`, exact and case-sensitive.
- The four token counts and `num_turns` must be ints ≥ 0; bools, floats, strings and None are refused.
- `started_at` and `finished_at` must be aware `datetime`s; naive ones and strings are refused. Stored as UTC.
- `finished_at` before `started_at` is refused, compared as instants, so time zones don't matter. Equal is allowed.
- `cost_usd` is None or a finite number ≥ 0.
- `run_id` and `model` must not be blank.
- `status` must be `ok` or `error`. My additions: `error` needs a non-blank error text, and `ok` must have none.
- A refused row inserts nothing. CHECK constraints back the main rules for raw inserts.

## What was checked

- `python -m pytest -p no:cacheprovider -q tests/unit/test_usage.py`: 108 passed.
- `python -m pytest -p no:cacheprovider -m "not golden"`: 726 passed, 187 deselected, 1 xfailed. This was 618
  passed on `main` before the change; the xfail is the existing A10 parking guard gap.
- The tests cover: schema idempotence on its own and with a `FindingsStore` on the same file, in both orders (the
  findings `sqlite_master` SQL is unchanged and both tables keep their rows); each validation rule; append-only (the
  public API has no mutating method, and raw UPDATE of every column and raw DELETE are both blocked); the field
  mapping from dicts, objects and mixed shapes, including each missing or None field; summaries over three runs,
  two models, one error row and one unreported cost, with time windows; and snapshot section contents, run total
  equal to the sum over agents, stable JSON, and the same result when rows are inserted in reverse order.

## What wasn't checked

- A real `ResultMessage` from the Claude Agent SDK: the SDK isn't installed, and this task said not to import it. The
  mapping follows the field names in the brief. C7 should add one test with a real message object.
- The owner's real `data/findings.db`: not in Git. The schema creation is additive, but verify it locally (below).

## Open questions for the owner

1. **`run_id` isn't linked to the findings `runs` table.** I left out a foreign key, so usage can be logged even
   for an invocation that fails before a findings run starts. Should a usage row need an existing run?
2. **Error rows:** `status="error"` needs an error text and `ok` must have none. Is that strict enough, or too
   strict?
3. **Timestamps use microseconds** (`...13:30:00.000000+00:00`), where C2 uses seconds, so short invocations keep
   their order and durations. Change it to match C2?
4. **`usage.py` imports `findings._Txn`**, a private helper, to avoid copying it. If you'd prefer, C7 or a later
   task can make it public (`findings.py` is outside this task's files).
5. **`cost_usd` meaning:** this stores the SDK's `total_cost_usd` as reported. Whether that is a real bill or the
   SDK's own estimate depends on the SDK, so the dashboard should label it "cost reported by the SDK".

## Windows commands for local verification

```
cd "D:\AlphaForge"
git fetch origin c6-usage-log
git checkout c6-usage-log
python -m pytest -p no:cacheprovider -m "not golden"
python -m pytest -p no:cacheprovider tests/unit/test_usage.py tests/unit/test_findings.py -v
python -c "from bam.agents.findings import FindingsStore; from bam.agents.usage import UsageLog; FindingsStore(); UsageLog(); FindingsStore(); import sqlite3; c=sqlite3.connect('data/findings.db'); print(sorted(r[0] for r in c.execute(\"select name from sqlite_master where name not like 'sqlite_%'\")))"
```

Run the last command with `PYTHONPATH=src` set (`set PYTHONPATH=src`) if the package isn't installed. It should
list the findings objects plus `agent_usage`, `agent_usage_no_delete`, `agent_usage_no_update`, `agent_usage_run`
and `agent_usage_started`, and existing findings stay as they were. Adjust the `cd` path to your clone.

Research only, not investment advice. Past results don't predict future returns.
