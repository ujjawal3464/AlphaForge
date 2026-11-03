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
| C3 | `bam-data` tool functions (read-only, sourced results) | Done (merged 3 Nov 2026) | `c3-bam-data-tools` |
| C4 | BAM Tracker: snapshot → findings | Done (merged 3 Nov 2026) | `c4-bam-tracker` |
| C5 | Verifier: deterministic checks of findings | Done (merged 3 Nov 2026) | `c5-verifier` |
| C6 | Agent usage and token log | Done (merged 3 Nov 2026) | `c6-usage-log` |
| C7 | Agent SDK wiring and dry-run orchestrator | Done (merged 3 Nov 2026) | `c7-agent-sdk` |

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
- **C3–C6:** `bam_data.py` (`TOOLS`, `sourced`, `no_data`), `bam_tracker.py` (`snapshot_findings`,
  `state_change_alerts`, `record`), `verifier.py` (`verify_run`, `brief_numbers_supported`, `banned_words_in`),
  `usage.py` (`UsageLog`, `from_sdk_result`). Handoffs: `docs/handoffs/C3.md`–`C6.md`.
- **Synthetic test data:** `make_inputs` in `tests/lookahead/_lookahead_market.py`, used by
  `tests/unit/test_snapshot.py`.
  - To get a real `snapshot.json` in a test, build it with
    `bam.analytics.snapshot.build_snapshot(make_inputs(), date, "v2", "abc1234")`.
  - Write it out the way `tests/unit/test_snapshot.py` does.

---

## C7 — Agent SDK wiring and dry-run orchestrator

Read `docs/ARCHITECTURE.md` §3 and §5 (roster, communication, daily run), `docs/DECISIONS.md`, and the handoffs in
`docs/handoffs/C1.md`–`C6.md`. This task connects C1–C6 into one daily run with the Claude Agent SDK (Python).

Only three agents are in scope: Orchestrator, BAM Tracker and Verifier. The other specialists come in Phase D.

The tests must make **no API calls**. Every test uses a fake client.

**Files:**
- `src/bam/agents/wording.py`
- `src/bam/agents/roster.py`
- `src/bam/agents/mcp_bam_data.py`
- `src/bam/agents/orchestrator.py`
- `src/bam/cli.py`: add the `agents` subcommand only
- `src/bam/agents/bam_tracker.py` and `src/bam/agents/verifier.py`: only to import the shared banned-word list
- `tests/unit/test_roster.py`
- `tests/unit/test_orchestrator.py`
- `tests/safety/test_agent_tools.py`
- `requirements.txt`: add `claude-agent-sdk`, pinned to the exact version you installed and tested
- `docs/handoff_C7.md`

**Build:**

1. **`wording.py`: the one banned-word list.**
   - Move the list C4 and C5 each define into `wording.py`: buy, sell, recommend, target price, should, accumulate,
     exit.
   - Both modules import it from there. Their behaviour and tests stay the same.
2. **`roster.py`: one `AgentSpec` per agent in `findings.AGENTS`.** Each spec has:
   - `name`
   - `model`. Per ARCHITECTURE §3, the Orchestrator and Verifier use Opus (`claude-opus-5-5`); the specialists use
     Sonnet (`claude-sonnet-5-5`); bulk news triage uses Haiku (`claude-haiku-5-5`). Keep these as constants in one
     place.
   - `system_prompt`
   - `allowed_tools`
   - `enabled`. Only `orchestrator`, `bam_tracker` and `verifier` are enabled.

   Rules:
   - `build_specs()` calls `tools.assert_readonly` on every spec's tools. No spec includes a Kite tool yet, so
     Kite read access waits for the Portfolio agent in Phase D.
   - Every system prompt includes CLAUDE.md hard rules 1, 3, 5 and 6 in substance, and ends with the disclaimer.
3. **`mcp_bam_data.py`: `bam_data.TOOLS` as an in-process SDK MCP server named `bam-data`.**
   - Use the SDK's own helper for in-process servers.
   - Tools are read-only. Each one returns the C3 envelope as JSON text.
   - The SDK import happens only inside the function that builds the server. `import bam.agents.roster` must work
     without the SDK installed.
4. **`orchestrator.py`: `run_daily(snapshot_run_id, *, root=ROOT, db_path=None, client=None, dry_run=False) -> Path`.**
   The steps run in order.

   1. **Start.** Make a new run id `agents_<snapshot as_of>_<UTC time>` and start it in `FindingsStore`.
      - Refuse an existing `runs/<run id>/` folder.
      - Refuse a snapshot that `bam_data.get_bam_status` doesn't return `ok`.
   2. **BAM Tracker, deterministic, no LLM.** Run `bam_tracker.record` on this snapshot.
      - Pass the previous snapshot, if any, as `prev`.
      - Pass the calendar from `data/raw/legacy/trading_days.txt` when that file exists; otherwise pass none and add
        a caveat.
   3. **Verifier, deterministic.** Run `verifier.verify_run`.
   4. **Brief, the only LLM step.** The Orchestrator agent is given:
      - the verified findings, as JSON
      - the `bam-data` tools
      - the instruction to write a short plain-English brief in which every sentence with a number cites
        `[F<id>]`

      Each agent call is logged to `UsageLog` with `from_sdk_result`, including failed calls.
   5. **Gate.** Run `verifier.brief_numbers_supported` and `verifier.banned_words_in` on the brief.
      - If there are any problems, the brief is **blocked**. In that case, write `brief_blocked.md` with the
        problems, and no `brief.md`.
      - Retry at most once, giving the problems back to the agent.
   6. **Write `runs/<run id>/`:**
      - `brief.md` (ends with the disclaimer)
      - `agents_section.json`: `FindingsStore.to_snapshot_section` plus `UsageLog.to_snapshot_section`
      - `manifest.json`: command, git state, snapshot run id and its hash, model ids, SDK version, output hashes

      Then finish the findings run as `completed`, or as `failed` with the reason.
   7. **`dry_run=True`.** Use a built-in fake client that returns a fixed, correctly cited brief, built from the
      verified findings with no LLM. Usage is logged with zero tokens and `model="dry-run"`.
      - Use this to test the pipeline on the owner's PC before any paid call.
5. **CLI.** Add `bam agents run --snapshot-run-id ID [--dry-run]`. It prints the run folder and whether the brief
   passed.
6. **Never** call Kite or place orders, and never write outside `runs/<new id>/` and the findings database. No
   network calls in dry-run mode.

**Tests (fast, synthetic snapshots built as in C4 and C5 tests, fake client):**

- A dry-run end to end writes the three files, and every finding is verified.
- A fake client returning an uncited number, a wrong number or a banned word gets the brief blocked. The retry then
  happens once.
- A fake client that raises: the run is marked failed and a usage row with status `error` is logged.
- An existing run folder is refused, and a tampered snapshot is refused.
- `test_agent_tools.py`:
  - every enabled spec passes `assert_readonly`
  - no spec contains any `KITE_FORBIDDEN` name, in any form
  - a spec given `mcp__kite__place_order` fails to build
- Importing `roster` and `orchestrator` without the SDK works. Simulate this by blocking the import with
  `monkeypatch`.

**Done when:**

- The fast suite passes.
- The handoff gives the exact dry-run command, plus the exact command for one live run.
- The handoff lists every prompt, model id and tool list. It also flags that the live run uses the owner's API
  credits, which the local session asks about before running it.
