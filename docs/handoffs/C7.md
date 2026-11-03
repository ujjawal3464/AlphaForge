# Handoff C7: Agent SDK wiring and dry-run orchestrator

Branch `c7-agent-sdk`, cut from `main` at `8534a16`. Cloud session, 3 Nov 2026. Not merged and not pushed to `main`.

## What changed

| File | Change |
|---|---|
| `src/bam/agents/wording.py` (new) | `BANNED_WORDS`, the one list (moved, unchanged), and `DISCLAIMER` (same text as `cli.DISCLAIMER`, so agent modules don't import the CLI and pandas; a test keeps the two equal) |
| `src/bam/agents/bam_tracker.py`, `verifier.py` | Import `BANNED_WORDS` from `wording`; their own copies are deleted. `bt.BANNED_WORDS` and `vf.BANNED_WORDS` still work, and behaviour and tests are unchanged |
| `src/bam/agents/roster.py` (new) | `AgentSpec` (frozen: name, model, system_prompt, allowed_tools, enabled) and `build_specs(extra_tools=None)`. Model ids are constants in one place. `assert_readonly` runs on every spec, enabled or not. No SDK import |
| `src/bam/agents/mcp_bam_data.py` (new) | `build_server(root, db_path)`: `bam_data.TOOLS` as the in-process `bam-data` server, built with the SDK's own `tool` + `create_sdk_mcp_server`. Each tool is marked `readOnlyHint` and returns the C3 envelope as JSON text; a `no_data` envelope is flagged `is_error`. `root` and `db_path` are fixed when the server is built: the agent passes only `run_id` / `pointer`, and any other argument is refused. The SDK is imported inside `build_server` only |
| `src/bam/agents/orchestrator.py` (new) | `run_daily(snapshot_run_id, *, root, db_path, client, dry_run) -> Path`, plus `SdkClient` (live), `DryRunClient`, `check_brief` (the gate), `brief_prompt` / `retry_prompt` and `dry_run_brief` |
| `src/bam/cli.py` | `bam agents run --snapshot-run-id ID [--dry-run]` only, plus its docstring lines. It prints the run folder and `Brief passed/blocked after N attempt(s)` or `Run failed: <reason>`. Exit code 0 only when the run completed and the brief passed, else 1 |
| `requirements.txt` | `claude-agent-sdk==0.2.172`, the version installed and tested here. Its own dependencies (`anyio`, `jsonschema`, `mcp`, `sniffio`) are not pinned, because the brief allowed this one line only |
| `tests/unit/test_roster.py`, `tests/unit/test_orchestrator.py`, `tests/safety/test_agent_tools.py` (new) | 66 tests, below |

### How `run_daily` runs

1. **Start.** `bam_data.get_bam_status(snapshot_run_id)` must return `ok`; otherwise `RunRefusedError` (a `SystemExit`, like the CLI's other refusals) is raised before anything is written. The run id is `agents_<as_of>_<UTC %Y%m%dT%H%M%SZ>`. An existing `runs/<run id>/` is refused, and so is an id already in the findings `runs` table. Only then are the run folder and the findings run created.
2. **BAM Tracker.** `bam_tracker.record(store, run_id, snap, snapshot_run_id, prev, trading_days=...)`:
   - `prev` is the latest hash-checked snapshot dated strictly before this one (from `list_snapshots`).
   - The calendar comes from `data/raw/legacy/trading_days.txt`, one `YYYY-MM-DD` per line.
   - If either is missing or unreadable, a caveat says so and `None` is passed.
3. **Verifier.** `verifier.verify_run(store, run_id, root)`. Rejected findings are left out of the brief with a caveat. With no verified finding at all, the run fails.
4. **Brief.** The Orchestrator spec gets the verified findings as JSON and the citation rules (prompt below). Every call is one `UsageLog` row via `from_sdk_result`.
5. **Gate.** `check_brief` = empty-brief check + `brief_numbers_supported` + `banned_words_in`.
   - Any problem: the agent gets the problems and its draft back, once (`MAX_ATTEMPTS = 2`).
   - Still blocked: `brief_blocked.md` lists the problems; no `brief.md` is written.
6. **Write.** `brief.md` (heading, run line, body, caveats, disclaimer), `agents_section.json` and `manifest.json`.
   - `agents_section.json` is `{"brief", "caveats", "findings": FindingsStore.to_snapshot_section, "usage": UsageLog.to_snapshot_section, "verifier"}`.
   - `manifest.json` has: command, `status`, `failure_reason`, git, Python, platform, snapshot run id/as_of/path/SHA-256 (taken when it was hash-checked), previous snapshot, calendar path/hash, findings db, models and tools of the enabled agents, `brief_model`, SDK version, brief status/attempts/problems, verifier counts, caveats, output hashes and the disclaimer.
   - **Order deviation:** the findings run is finished (`completed` / `failed`) *before* the two JSON files are written, so `agents_section.json` shows the final run status rather than `running`.
7. **Failures** after the start (a client exception, no verified findings, any bug) do not raise. The findings run is marked `failed`, the reason goes in `manifest.json`, and `agents_section.json` and `manifest.json` are still written. A blocked brief is *not* a failure: the run is `completed` and the brief is `blocked` (open question 1).
8. **`dry_run=True`** uses `DryRunClient`: one sentence per verified finding, e.g. `BAM breadth value is 50.62% as of 2016-02-29 [F1].`
   - Usage is logged with `model="dry-run"`, all tokens and turns 0, and cost 0.0.
   - No SDK and no network needed. Combining `dry_run` with a `client` raises `ValueError`.

### Live client safety (`SdkClient`)

`ClaudeAgentOptions` is built as follows:

- `tools=[]`: no built-in tools, so no Bash, file or web tools.
- `allowed_tools`: exactly the spec's list.
- `mcp_servers`: only `bam-data`, with `strict_mcp_config=True`, so the owner's configured MCP servers, Kite included, are not loaded.
- `setting_sources=[]`: no settings or CLAUDE.md files.
- `permission_mode="dontAsk"`: anything not pre-approved is denied.
- `disallowed_tools`: every `mcp__kite__<forbidden>` name.
- `max_turns=8`, `cwd=root`, `model=spec.model`, `system_prompt=spec.system_prompt`.

`assert_readonly(spec.allowed_tools)` runs again before every call. If the SDK reports an `is_error` result, `AgentCallError` is raised carrying that result, so its real token counts are logged on the error row.

## Prompts, models and tools (generated from the code)

| Agent | Enabled | Model | Tools |
|---|---|---|---|
| `orchestrator` | yes | `claude-opus-5-5` | `mcp__bam-data__list_snapshots`, `mcp__bam-data__get_bam_status`, `mcp__bam-data__get_snapshot_value`, `mcp__bam-data__get_findings` |
| `bam_tracker` | yes | `claude-sonnet-5-5` | `mcp__bam-data__list_snapshots`, `mcp__bam-data__get_bam_status`, `mcp__bam-data__get_snapshot_value` |
| `portfolio` | no | `claude-sonnet-5-5` | none |
| `fixed_income` | no | `claude-sonnet-5-5` | none |
| `news` | no | `claude-sonnet-5-5` | none |
| `fundamentals` | no | `claude-sonnet-5-5` | none |
| `macro` | no | `claude-sonnet-5-5` | none |
| `verifier` | yes | `claude-opus-5-5` | `mcp__bam-data__get_findings`, `mcp__bam-data__get_snapshot_value` |

### System prompts

Every prompt is `<role>`, a blank line, the shared hard rules, a blank line, then:

```text
End every report with this line, unchanged:
Research only, not investment advice. Past results don't predict future returns.
```

Shared hard rules (identical in all eight prompts):

```text
Rules you never break:
1. Kite is read-only. You never place, modify or cancel orders or GTTs, never move funds and never handle a login. You have no such tool; if one appears, refuse to use it and say so.
2. Real data only. Never invent, interpolate or guess a number. Every number you state comes from a tool result or a finding, and carries its source and as-of date. If data is missing, say it is missing.
3. No trading advice. You are not a licensed financial advisor. Never tell anyone to trade, never give a recommendation or a target price, and never advise entering, adding to or leaving a position. These words are banned in everything you write: buy, sell, recommend, target price, should, accumulate, exit.
4. You never compute the strategy. Breadth, ranks, signals, states and metrics come only from the deterministic Python behind the bam-data tools. You read and explain them; you do not recalculate them.
```

Roles:

- **`orchestrator`**: You are the Orchestrator of AlphaForge, a research-only system that tracks the BAM strategy (Breadth + Alpha + Momentum on the historical Nifty 200). You are given the day's findings, each already checked against its source by the Verifier, and read-only bam-data tools. You write the daily brief: short, plain English, for the owner. Every sentence that contains a number cites the finding it comes from as [F<id>], and the number must be that finding's value (a fraction may be shown as a percentage; a signed value keeps its sign). Cite only findings you were given.

- **`bam_tracker`**: You are the BAM Tracker of AlphaForge. You report BAM's breadth and its six components, the distance to the gate, candidates, state, next review date and state-change alerts, each read from a hash-checked bam snapshot through the bam-data tools and cited to its exact snapshot value.

- **`verifier`**: You are the Verifier of AlphaForge. You check every number and claim against the findings store and its sources, and block anything unsupported. You never add new claims of your own.

- **`portfolio`**: You are the Portfolio agent of AlphaForge (Phase D, not enabled). You will describe the owner's holdings from read-only Kite data: value, P&L, concentration, sectors and overlap with BAM candidates.

- **`fixed_income`**: You are the Fixed income and alternatives agent of AlphaForge (Phase D, not enabled). You will track T-bill and G-sec yields, debt-fund NAVs, FD rates, gold, silver and liquid ETFs from public sources.

- **`news`**: You are the News and Events agent of AlphaForge (Phase D, not enabled). You will tag announcements, results dates, corporate actions, SEBI orders and headlines by stock. News is an alert only and never changes a BAM signal.

- **`fundamentals`**: You are the Fundamentals agent of AlphaForge (Phase D, not enabled). You will report quarterly results, debt, promoter holding and pledges for BAM candidates and holdings. Fundamentals are alerts only and never change a BAM signal.

- **`macro`**: You are the Macro agent of AlphaForge (Phase D, not enabled). You will track RBI policy, inflation, FII/DII flows, INR, crude, global yields and India VIX from public sources.

### Orchestrator task prompt (the only LLM call)

```text
Findings for the bam snapshot run <snapshot run id>, as of <as_of>. Each one was checked against its source by the Verifier. JSON:
[
 {
  "id": 1,
  "subject": "BAM",
  "claim": "<claim>",
  "value": "<value>",
  "unit": "<unit>",
  "as_of": "<as_of>",
  "source_url": "runs/<snapshot>/snapshot.json#/breadth/value"
 }
]

Write the daily brief: 3 to 8 short sentences of plain English on BAM's breadth, state, candidates, next review and any alert. Rules:
- Every sentence that contains a number ends with the citation [F<id>] of the finding that number comes from, one id per bracket, e.g. [F3] [F7].
- A number must be that finding's value, rounded if you like. A fraction may be shown as a percentage (0.2956 as 29.56%). Keep a negative sign (-20.44 pp, never 20.44 below).
- Dates in YYYY-MM-DD form need no citation. Use no other number.
- One full stop per sentence, at its end.
- No heading and no disclaimer: both are added for you. Reply with the brief text only.
```

On a blocked first draft, the retry prompt is the same text followed by:

```text
Your previous brief was blocked by the Verifier's gate:
- <problem 1>
- <problem 2>

Previous brief:
<draft>

Write it again and fix every problem.
```

## What was checked

All in this cloud container (Linux, Python 3.13.18, `claude-agent-sdk 0.2.172`, pytest 9.2.0):

```
python -m pytest -p no:cacheprovider -m "not golden"
917 passed, 187 deselected, 1 xfailed in 69.73s
```

On `main` before this change, the same command gave `851 passed, 187 deselected, 1 xfailed`. The 66 new tests:

- **`test_orchestrator.py` (26).** These use real snapshot folders written by `cli.snapshot` from `make_inputs()`: `snap0` 2016-02-15 (cash) and `snapA` 2016-02-29 (equity, the gate crossing), plus a real synthetic `trading_days.txt`.
  - Dry run end to end: three files; every finding verified, including the crossing alert from `prev`; one usage row with `dry-run` and zero tokens; manifest fields and output hashes.
  - A dry run writes only the new folder and the findings db, and no earlier file changes.
  - The dry-run brief passes the gate on its own.
  - A missing calendar and a missing previous snapshot each become a caveat.
  - Combining `dry_run` with a client is refused.
  - With a fake client:
    - a good brief passes and logs the reported tokens and cost;
    - an uncited number, a wrong number or a banned word is blocked after exactly 2 calls, and the retry prompt carries the problems;
    - a brief blocked once and fixed on the retry passes;
    - an empty brief is blocked.
  - A raising client: the run is `failed`, one `error` usage row is logged and no brief is written. An `AgentCallError` carrying an SDK result logs that result's token counts.
  - Refusals: an existing run folder (full or empty), and an edited, missing, unknown or `../` snapshot. Each is refused before anything is written.
  - With `sys.modules["claude_agent_sdk"] = None`, `roster`, `orchestrator` and `mcp_bam_data` import, a dry run works, and `build_server` raises `ImportError`.
  - MCP: tools return the C3 envelope, extra arguments such as `root` are refused, `get_findings` reads the bound db, and the server builds with the real SDK (`type == "sdk"`, name `bam-data`).
  - CLI: a dry run prints `Brief passed`, a blocked brief exits 1, and the snapshot id is required.
- **`test_agent_tools.py` (25).**
  - Every enabled spec passes `assert_readonly`.
  - No tool contains a `KITE_FORBIDDEN` name, as its normalised name or as a substring, and no tool contains `kite`.
  - `place_order` in six forms (prefixed, upper case, bare, UUID server, `login`, `place_basket_order`), added to three agents, fails to build.
  - A read-only Kite tool can be added on purpose (Phase D).
  - `SdkClient` options, captured with a stand-in `claude_agent_sdk.query` (no API call), are exactly as listed above.
  - A tampered spec is refused before `query` is called.
  - An `is_error` result raises with its usage.
- **`test_roster.py` (15).** One spec per agent, in order; three enabled; model ids; hard rules 1/3/5/6 and the disclaimer in every prompt; tool lists; `extra_tools` checks; frozen specs; one shared banned-word list; `wording.DISCLAIMER == cli.DISCLAIMER`.

No test makes an API or network call. The only SDK entry point, `query`, is replaced in every test that reaches it.

## What wasn't checked, and why

- **No live call.** No model was called from here: tests use fakes only, by the task's rule. So these are untested against the real CLI and API:
  - that the `bam-data` tool names resolve as `mcp__bam-data__<tool>`;
  - that `dontAsk` together with `allowed_tools` approves those tools;
  - that `ResultMessage.result` holds the final text.
- **Real data.** `data/raw/legacy/` isn't in the cloud, so nothing ran on a real snapshot. The calendar parser assumes `trading_days.txt` is one ISO date per line, which is what `store.load_trading_days` implies. If a line isn't, the run says so in a caveat and turns the alert off; it doesn't fail.
- **Windows.** The new tests use only `pathlib` and copy folders with `shutil.copytree`, but they haven't been run on Windows.
- **Fresh-clone quirk (not from this change):** on a clone without `runs/`, every test using `tmp_path` errors with `FileNotFoundError: runs/.pytest_tmp`. Under pytest 9.2, `--basetemp` seems to be created before `conftest.pytest_configure` makes `runs/`. Workaround: `mkdir runs` before the first run. The 851 baseline was taken after that.

## Open questions for the owner

1. **Blocked brief = completed run?** A run whose brief is blocked is recorded `completed` (findings fine, brief `blocked`), and the CLI exits 1. Or record it as `failed`?
2. **Error rows without SDK usage.** When a call raises before the SDK reports usage (e.g. a network error), the usage row has tokens 0 and says so in its error text, because `UsageLog.record` needs integers. Is that acceptable, or would you rather C6 allowed NULL token counts on error rows?
3. **Dry runs write to the real `data/findings.db`.** The CLI has no `--db-path`, so dry-run rows (model `dry-run`, zero tokens) land in the main database. Add a `--db-path` option?
4. **Blocked drafts are not kept.** `brief_blocked.md` lists the problems only, so a draft with banned wording is never saved. Keep the draft somewhere for debugging?
5. **Brief length and tools.** The Orchestrator is asked for 3–8 sentences, with `max_turns=8`, and given all four `bam-data` tools even though the findings are already in the prompt. Keep the tools (more tokens), or give it none for the brief?
6. **Verifier and BAM Tracker models.** These two specs are Opus and Sonnet as the brief says, but in C7 both run as Python, so their models are recorded and not used.

## Windows commands for the local session (real data)

From the repo root on the owner's PC:

```bat
git fetch origin c7-agent-sdk
git checkout c7-agent-sdk
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pytest -p no:cacheprovider -m "not golden" -q
.venv\Scripts\python -m pytest -p no:cacheprovider tests\unit\test_roster.py tests\unit\test_orchestrator.py tests\safety\test_agent_tools.py -q
```

Make a real snapshot, then a **dry run** (free: no model call, no network):

```bat
.venv\Scripts\python src\bam\cli.py snapshot --as-of 2026-10-30 --run-id c7check
.venv\Scripts\python src\bam\cli.py agents run --snapshot-run-id c7check --dry-run
```

Expected: `Wrote runs\agents_2026-10-30_<time>`, then `Brief passed after 1 attempt(s)`, then the disclaimer, with exit code 0. Then check:

- `brief.md` cites every finding.
- `agents_section.json` has `"pending": 0, "rejected": 0`.
- `manifest.json` has `"status": "completed"`, `"previous_snapshot"` set if an earlier snapshot exists, and `"trading_calendar"` set.

**One live run.** This uses the owner's API credits: one or two Opus calls, plus any `bam-data` tool turns. Ask the owner before running it. It needs the Claude Code CLI that the SDK drives, signed in or with `ANTHROPIC_API_KEY` set in that shell.

```bat
.venv\Scripts\python src\bam\cli.py agents run --snapshot-run-id c7check
```

Afterwards, check:

- `manifest.json`: `"brief_model": "claude-opus-5-5"`, and the SDK version.
- `agents_section.json`: `usage.total` shows real tokens, and `cost_usd` as the SDK reported it.
- If the brief was blocked, `brief_blocked.md` gives the reasons.

Research only, not investment advice. Past results don't predict future returns.
