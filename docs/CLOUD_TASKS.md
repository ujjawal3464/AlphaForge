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
6. Run `python -m pytest -p no:cacheprovider -m "not golden"`. It must pass before you push. If a test already fails
   on `main` without your change, say so in the handoff and give the command that shows it.
7. Don't edit `docs/HANDOFF.md`, `docs/TASKS.md` or this file: other work may be editing them. Write
   `docs/handoff_<ID>.md` instead (the local session moves it to `docs/handoffs/<ID>.md` on merge), covering:
   - what changed
   - what was checked (exact commands and results)
   - what wasn't checked and why
   - open questions for the owner
   - the exact Windows commands the local session must run to verify on real data
8. Research only. No buy/sell wording anywhere. Reports end with "Research only, not investment advice. Past results
   don't predict future returns."
9. Match the existing code style (`src/bam/cli.py`, `src/bam/analytics/lookahead.py`, `src/bam/agents/findings.py`):
   comment density, naming, docstrings. Add pinned dependencies to `requirements.txt` only if the task allows it.

## Queue

| ID | Task | Status | Branch |
|---|---|---|---|
| B1 | `bam snapshot --as-of DATE` | Done (merged 3 Nov 2026) | `b1-snapshot` |
| C1 | Read-only Kite tool allowlist and safety tests | Done (merged 3 Nov 2026) | `c1-readonly-allowlist` |
| C2 | Findings store (SQLite) for agent findings | Done (merged 3 Nov 2026) | `c2-findings-store` |
| C3 | `bam-data` tool functions (read-only, sourced results) | In progress (cloud) | `c3-bam-data-tools` |
| C4 | BAM Tracker: snapshot → findings | In progress (cloud) | `c4-bam-tracker` |
| C5 | Verifier: deterministic checks of findings | In progress (cloud) | `c5-verifier` |
| C6 | Agent usage and token log | In progress (cloud) | `c6-usage-log` |
| C7 | Agent SDK wiring and dry-run orchestrator | Waiting for C3–C6 | |

Statuses: Ready → In progress (cloud) → Review (local verification) → Done (merged), or Blocked (reason given).

Some tasks run on the owner's PC instead, because they need live data, claude.ai tools or the owner's login:
- B2: daily NSE refresh
- B3: artifact dashboard
- C8: daily run schedule and first live run

Briefs of done tasks are in Git history. Their handoffs are in `docs/handoffs/`.

### Shared pieces already on `main`

- **`src/bam/agents/tools.py` (C1):** `filter_agent_tools`, `assert_readonly`.
- **`src/bam/agents/findings.py` (C2):** `FindingsStore`, `AGENTS`, `InvalidFindingError`.
- **`src/bam/agents/sources.py`:** `snapshot_source_url(run_id, pointer)`, `parse_snapshot_source_url`,
  `resolve_pointer` (RFC 6901), `canonical_value`, and `SNAPSHOT_SOURCE_NAME = "bam snapshot"`.
  - A finding taken from a snapshot cites `runs/<run_id>/snapshot.json#<pointer>`.
  - Its `value` is `canonical_value(<value at that pointer>)`.
  - C4 writes findings this way and C5 checks them this way.
  - Don't change this module. If a task needs it changed, describe that in the handoff.
- **`bam snapshot` (B1):** writes `runs/<run_id>/snapshot.json`, `SNAPSHOT.md` and `manifest.json`. The manifest's
  `outputs` list has the SHA-256 of `snapshot.json`.
- **Synthetic test data:** `make_inputs` in `tests/lookahead/_lookahead_market.py`, used by
  `tests/unit/test_snapshot.py`.
  - To get a real `snapshot.json` in a test, build it with
    `bam.analytics.snapshot.build_snapshot(make_inputs(), date, "v2", "abc1234")`.
  - Write it out the way `tests/unit/test_snapshot.py` does.

---

## C3 — `bam-data` tool functions

Read `docs/DATA_SOURCES.md` §1 and `docs/ARCHITECTURE.md` §5.3. C7 will wrap these functions as the `bam-data` MCP.
This task builds the plain Python functions only. **Add no MCP or SDK dependency.**

**Files:** `src/bam/agents/bam_data.py`, `tests/unit/test_bam_data.py`, `docs/handoff_C3.md`.

**Build:**

1. **Envelope.** Every tool returns one envelope:
   `{"tool", "ok", "data", "source_name", "source_url", "as_of", "caveats", "error"}`.
   - `sourced(tool, data, source_name, source_url, as_of, caveats=())` builds it. It refuses a blank source or a
     missing `as_of`.
   - `no_data(tool, reason)` gives `ok: False`, `data: None` and the reason. A tool returns this whenever something
     is missing, unreadable or fails a hash check. It never guesses (hard rule 3).
2. **Read-only.** No tool writes, deletes or runs the engine. No network. Paths stay inside `root/runs`:
   - Use `sources.snapshot_source_url` to validate run ids.
   - Refuse run ids that would leave `root/runs`.
3. **Tools.** Each takes `root: Path = ROOT`, so tests can use `tmp_path`.
   - `list_snapshots()`:
     - Lists each `runs/*/snapshot.json` with run id, as_of, data_version and git_commit.
     - Sorted by as_of, then run id.
     - Skips folders without a manifest and lists them in caveats.
   - `get_bam_status(run_id=None)`:
     - Returns the snapshot for that run, or the latest as_of when `run_id` is None.
     - First checks the file's SHA-256 against `manifest.json` `outputs`. A mismatch gives `no_data`.
     - `data` is the snapshot dict, `source_url` is `snapshot_source_url(run_id, "")`, and `as_of` is the
       snapshot's.
   - `get_snapshot_value(run_id, pointer)`:
     - Returns one value, with the exact `source_url` for that pointer and its `canonical_value` text.
     - Agents use this tool to cite numbers.
   - `get_findings(run_id, db_path)`: returns `FindingsStore.to_snapshot_section(run_id)`.
4. **Registry.** A module-level `TOOLS` dict maps each name to its function, for C7 to register.

**Tests (fast, synthetic):**

- Envelope rules.
- Missing, extra and hash-mismatched snapshot folders.
- Choice of the latest snapshot.
- Pointer values round-trip through `canonical_value`.
- Path traversal (`..`, absolute paths) is refused.
- Nothing under `root` changes after any tool call. Compare a file listing and hashes before and after.

**Done when:** the fast suite passes and the handoff lists every tool with its envelope.

---

## C4 — BAM Tracker: snapshot → findings

ARCHITECTURE §5.1 lists what it tracks: breadth and components, distance to 50%, candidates, state, next review, and
state-change alerts. This task is the deterministic part. Hard rule 6: the numbers come from the snapshot, never from
an LLM. An LLM may later write prose around these findings, but never the findings themselves.

**Files:** `src/bam/agents/bam_tracker.py`, `tests/unit/test_bam_tracker.py`, `docs/handoff_C4.md`.

**Build:**

1. **`snapshot_findings(snapshot: dict, run_id: str) -> list[dict]`.** Each item holds the keyword arguments of
   `FindingsStore.add_finding`, minus `run_id` and `created_at`:
   - `agent="bam_tracker"`
   - `source_name=SNAPSHOT_SOURCE_NAME`
   - `source_url=snapshot_source_url(run_id, <pointer>)`
   - `value=canonical_value(resolve_pointer(snapshot, <pointer>))`
   - `as_of=snapshot["as_of"]`
   - `subject_type="topic"` and `subject="BAM"`, except per-stock items, which use `subject_type="stock"` and the
     symbol
2. **Findings to produce:**
   - breadth
   - each of the six components
   - distance to the gate (pp)
   - `gate_if_reviewed_today`
   - BAM state
   - next review date. A JSON null stays `"null"`, and the claim says the date is unknown and why, taken from the
     caveats.
   - eligible count
   - members without a close
   - candidates (one topic finding: the list)
   - each candidate's momentum and alpha top-10 rank (stock findings)
3. **Claims** are fixed templates filled from the snapshot, in plain English. Example: "Nifty 200 breadth is 29.56%,
   below the 50% gate by 20.44 points."
   - Number formatting in the claim is for reading only. `value` stays exact.
   - No buy/sell wording. A test checks every claim against a banned-words list: buy, sell, recommend, target price,
     should, accumulate, exit.
4. **`state_change_alerts(prev: dict | None, curr: dict, run_id: str) -> list[dict]`.** Each alert is a finding whose
   claim starts "Alert:", and its value cites the current snapshot. Alerts:
   - breadth crossed the 50% gate, in either direction
   - BAM state changed
   - the candidates changed: symbols added or removed
   - the next review is within 2 sessions. Make this a named constant, `ALERT_SESSIONS = 2`, and list it as an open
     question in the handoff.
5. **`record(store, run_id, snapshot, snapshot_run_id, prev=None) -> list[int]`** adds all of them and returns the ids.

**Tests (fast, synthetic).** Build real snapshots from `make_inputs()` on several dates: a review date, a non-review
date, and a gate crossing if the synthetic market has one (otherwise a hand-edited copy of a snapshot dict). Test:
- Every finding passes `FindingsStore.add_finding`.
- Every `value` equals `canonical_value(resolve_pointer(...))` of its `source_url`.
- The banned-word check.
- The alert logic, on hand-made `prev`/`curr` pairs.
- The output order is deterministic.

**Done when:** the fast suite passes and the handoff lists every finding with its pointer.

---

## C5 — Verifier: deterministic checks of findings

ARCHITECTURE §5.1: the Verifier checks every number and claim against the store and its sources, and blocks
unsupported ones. This task is the deterministic part, for findings that cite a local snapshot. Web sources are left
for an LLM step in C7.

**Files:** `src/bam/agents/verifier.py`, `tests/unit/test_verifier.py`, `docs/handoff_C5.md`.

**Build:**

1. **`verify_run(store, run_id, root=ROOT) -> dict`.** For each `pending` finding of the run:
   - **Snapshot source** (`parse_snapshot_source_url` returns a run id):
     - Load `root/runs/<id>/snapshot.json` and check its SHA-256 against `manifest.json` `outputs`.
     - Resolve the pointer.
     - Check `finding.value == canonical_value(resolved)` and `finding.as_of == snapshot["as_of"]`.
     - If every check passes, mark it `verified`, with the note "matches <source_url>".
     - Otherwise mark it `rejected`, with a note naming the check that failed: file missing, hash mismatch, pointer
       missing, value differs (show both), or as_of differs.
   - **Any other source:** leave it `pending` and count it under `needs_source_check`.
   - **Claim wording, for every finding whatever its source:** reject a claim containing buy/sell wording. Use the
     same list as C4 (buy, sell, recommend, target price, should, accumulate, exit), matched as whole words and
     case-insensitive. The note names the word.
   - Use `store.set_verifier_status(..., agent="verifier")`. Never write anything else.
2. **Return value:** `{"verified": n, "rejected": n, "needs_source_check": n, "rejected_ids": [...]}`, deterministic.
3. **`brief_numbers_supported(brief_text, store, run_id) -> list[str]`** returns the problems; an empty list is a pass.
   - The brief cites findings as `[F<id>]`.
   - Every number in a sentence must match a **verified** finding cited in that same sentence. A number matches if
     it is:
     - a numeric `value` shown as is, rounded to the decimals shown; or
     - for a value between 0 and 1, the value ×100 shown with `%`, rounded to the decimals shown.
   - It also reports a cited id that doesn't exist, isn't verified or belongs to another run, and any sentence with
     a number but no citation.
   - Dates (`YYYY-MM-DD`) and rank words such as "top 10" are not numbers to check. List exactly what is exempt.

**Tests (fast, synthetic).** Build real snapshot folders with the CLI helpers. Test:
- Correct findings are verified.
- Each failure mode is rejected with the right note: a tampered value, a tampered file (hash), a missing pointer, a
  wrong as_of, a banned word.
- A web-source finding stays pending.
- Running it twice changes nothing.
- The brief checker: a good brief, an uncited number, wrong rounding, an unverified citation, a citation from another
  run.

**Done when:** the fast suite passes and the handoff lists every rule and note text.

---

## C6 — Agent usage and token log

DECISIONS says the API budget is not set: measure tokens per agent first. ARCHITECTURE §5.4 says tokens are logged
per agent.

**Files:** `src/bam/agents/usage.py`, `tests/unit/test_usage.py`, `docs/handoff_C6.md`.

**Build:**

1. **Storage.** Standard library `sqlite3` only. `UsageLog(path)`; the default is `data/findings.db`, the same file
   as the findings store, in its own table. Schema creation is idempotent and leaves the findings tables alone.
2. **Table `agent_usage`**, one row per agent invocation:
   - `id`, `run_id`, `agent` (from `findings.AGENTS`), `model`
   - `started_at` and `finished_at` (UTC ISO)
   - `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_creation_tokens` (integers ≥ 0)
   - `cost_usd` (nullable), `num_turns`
   - `status` (`ok` | `error`), `error` (nullable)

   Rows are append-only, using the same trigger approach as C2.
3. **`from_sdk_result(result) -> dict`** maps a Claude Agent SDK `ResultMessage`-like object or dict. It reads:
   - `usage.input_tokens`, `usage.output_tokens`, `usage.cache_read_input_tokens` and
     `usage.cache_creation_input_tokens`
   - `total_cost_usd` and `num_turns`

   Don't import the SDK: duck-type it, and test it with plain dicts and simple objects.
   - A missing token field is an error, not 0.
   - `cost_usd` is stored only if the SDK reported it. Never compute it from a price table (hard rule 3).
4. **Queries:**
   - `usage_for_run(run_id)`
   - `summary_by_agent(since=None, until=None)`: totals and a count per agent and model
   - `to_snapshot_section(run_id)`: JSON-ready totals per agent plus the run total, with sorted keys
5. **Validation** raises `InvalidUsageError` for an unknown agent, negative tokens, a naive datetime, or a finish
   before the start.

**Tests (fast):**

- Schema creation is idempotent alongside a `FindingsStore` on the same file.
- Each validation rule.
- Append-only.
- Field mapping, including a missing field.
- Summaries over several runs.
- The snapshot section is stable.

**Done when:** the fast suite passes and the handoff includes the schema.
