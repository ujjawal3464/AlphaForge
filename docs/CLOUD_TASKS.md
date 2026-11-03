# Cloud task queue

Tasks for Claude cloud sessions. The local session on the owner's PC keeps this file: it starts the cloud sessions,
then fetches, reviews, verifies on real data, merges and pushes. A cloud session needs only one line:

> Read docs/CLOUD_TASKS.md and do task <ID>.

## Standing rules for every cloud task

1. Read `CLAUDE.md` in full first, then the docs the task names. The hard rules (CLAUDE.md §2) override anything here.
2. Work on a new branch named in the task, cut from `main`. Commit there and push the branch. **Never push to `main`,
   never merge, never force-push.**
3. Touch only the files the task lists. If something outside them seems to need changing (engine code, rules,
   protected numbers, existing tests, `data/`, `legacy_ref/`, `tests/golden/` files that already exist), stop and
   describe it in the handoff instead.
4. `data/raw/legacy/` is not in Git, so real-data (`@pytest.mark.golden`) tests skip in the cloud. Write them anyway
   when the task asks, but never fake or weaken them. Test everything you can on synthetic data.
5. No network downloads and no broker calls. Kite is never called from the cloud.
6. Run `python -m pytest -p no:cacheprovider -m "not golden"`. It must pass before you push.
7. Don't edit `docs/HANDOFF.md`, `docs/TASKS.md` or this file: other work may be editing them. Write
   `docs/handoff_<ID>.md` instead, covering:
   - what changed
   - what was checked (exact commands and results)
   - what wasn't checked and why
   - open questions for the owner
   - the exact Windows commands the local session must run to verify on real data
8. Research only. No buy/sell wording anywhere. Reports end with "Research only, not investment advice. Past results
   don't predict future returns."
9. Match the existing code style (`src/bam/cli.py`, `src/bam/analytics/lookahead.py`): comment density, naming,
   docstrings, pinned dependencies in `requirements.txt` only if the task allows it.

## Queue

| ID | Task | Status | Branch |
|---|---|---|---|
| B1 | `bam snapshot --as-of DATE` | Review (verifying on the owner's PC) | `b1-snapshot` |
| C1 | Read-only Kite tool allowlist and safety tests | Ready | `c1-readonly-allowlist` |
| C2 | Findings store (SQLite) for agent findings | Ready | `c2-findings-store` |

Statuses: Ready → In progress (cloud) → Review (local verification) → Done (merged), or Blocked (reason given).

Tasks done on the owner's PC instead, because they need live data or claude.ai tools: B2 (daily NSE refresh) and B3
(artifact dashboard).

---

## C1 — Read-only Kite tool allowlist and safety tests

Hard rule 1: agents get only `get_*` and `search_instruments` Kite tools. Order and GTT tools are blocked in code,
and that is tested. Read `docs/ARCHITECTURE.md` §5 and `docs/DATA_SOURCES.md` §1.

**Files:** `src/bam/agents/__init__.py` (empty), `src/bam/agents/tools.py`, `tests/safety/__init__.py` if needed,
`tests/safety/test_readonly_tools.py`, `docs/handoff_C1.md`.

**Build:**

1. `tools.py` defines:
   - `KITE_ALLOWED`: exactly `get_historical_data, get_holdings, get_ltp, get_margins, get_mf_holdings, get_ohlc,
     get_order_history, get_order_trades, get_orders, get_positions, get_profile, get_quotes, get_trades, get_gtts,
     search_instruments`
   - `KITE_FORBIDDEN`: `place_order, modify_order, cancel_order, place_gtt_order, modify_gtt_order,
     delete_gtt_order`, plus `login`. The owner logs in themself; agents never handle credentials.
2. `kite_tool_allowed(name)` normalises MCP-prefixed names (e.g. `mcp__kite__get_ltp`,
   `mcp__<uuid>__place_order`) to the bare tool name. It allows only names in `KITE_ALLOWED`.
   - Deny by default: anything unknown is refused, including any new Kite tool.
   - It never matches by prefix alone. For example, `get_order_and_place` must be refused.
3. `filter_agent_tools(tool_names, agent)` returns the allowed subset for an agent's tool list. It raises
   `ForbiddenToolError` if any forbidden or unknown Kite tool was requested.
   - Non-Kite tools are not this function's concern: it passes them through unchanged, and says so in its docstring.
4. `assert_readonly(tool_names)` is for use at agent start-up.

**Tests (fast, no data):**

- Every forbidden name is refused, bare and with several MCP prefixes, and in mixed case.
- Every allowed name is accepted.
- Unknown `get_`-looking names are refused.
- `filter_agent_tools` raises on a list containing one forbidden tool.
- `KITE_ALLOWED` and `KITE_FORBIDDEN` are disjoint and cover every Kite tool name listed above.
- A guard test fails if someone adds a name containing `order`, `gtt`, `fund`, `withdraw` or `transfer` to
  `KITE_ALLOWED`. The read-only `get_orders`, `get_order_history`, `get_order_trades` and `get_gtts` are the only
  exceptions, listed explicitly.

**Done when:** the fast suite passes, and the handoff lists every name and the exact verification commands.

---

## C2 — Findings store (SQLite)

Read `docs/ARCHITECTURE.md` §4 and §5.2. Each finding records: agent, timestamp, stock or topic, claim, value,
source link, as-of date. The Verifier status is added later. Hard rule 3 applies: every agent claim carries a
source and an as-of date.

**Files:** `src/bam/agents/__init__.py` (empty; may also be created by C1, keep it empty), `src/bam/agents/findings.py`,
`tests/unit/test_findings.py`, `docs/handoff_C2.md`.

**Build:**

1. Use the standard library `sqlite3` only (no new dependency). `FindingsStore(path)` creates the schema if it's
   missing. The default path is `data/findings.db`, which is git-ignored. Tests use `tmp_path`.
2. Table `findings` has these columns:
   - `id`, `run_id`, `agent`, `created_at` (UTC ISO)
   - `subject_type` (`stock` | `topic`), `subject`, `claim`
   - `value` (text, nullable), `unit` (nullable)
   - `source_url`, `source_name`, `as_of` (date)
   - `verifier_status` (`pending` | `verified` | `rejected`, default `pending`), `verifier_note`
3. Table `runs` has `run_id`, `started_at`, `finished_at` and `status`.
4. `add_finding(...)` validates before inserting:
   - It rejects a missing or blank `source_url` or `source_name`, a missing `as_of`, an `as_of` in the future
     relative to `created_at`, an unknown agent name (roster from ARCHITECTURE §5.1, as a constant), and an empty
     claim.
   - It raises `InvalidFindingError` with a clear message.
5. Query helpers:
   - `findings_for_run(run_id)`
   - `findings_about(subject)`
   - `pending_for_verifier(run_id)`
   - `set_verifier_status(id, status, note)`. Only the Verifier agent name may set it; a finding can't be verified
     twice into a different state without a note.
6. Findings are append-only: there is no update of claim, value or source, and no delete function.
7. `to_snapshot_section(run_id)` returns the JSON-ready dict that will fill `snapshot.json`'s `agents` section:
   findings grouped by agent, with the verifier status.

**Tests (fast):**

- Schema creation is idempotent.
- Every validation rule is tested.
- Append-only: no update or delete API exists.
- Verifier rules.
- The snapshot section's shape is stable (sorted keys and order).
- Unicode claims work.

**Done when:** the fast suite passes and the handoff includes the schema.
