# Handoff C1: read-only Kite tool allowlist and safety tests

Cloud session, 3 Nov 2026. Branch `c1-readonly-allowlist`, cut from `main` at `17e74fa`. Not merged.

## What changed

| File | Change |
|---|---|
| `src/bam/agents/__init__.py` | Already on `main`, empty. Unchanged. |
| `src/bam/agents/tools.py` | New. Allowlist, forbidden list, name normalisation, `kite_tool_allowed`, `filter_agent_tools`, `assert_readonly`, `ForbiddenToolError`. |
| `tests/safety/test_readonly_tools.py` | New. 317 fast tests, no data. |
| `tests/safety/__init__.py` | Not added. No other test folder has one, and the test file name is unique. |
| `docs/handoff_C1.md` | This file. |

No other file was touched. `docs/HANDOFF.md`, `docs/TASKS.md` and `docs/CLOUD_TASKS.md` were not edited.

### Every name

`KITE_ALLOWED` (15, a `frozenset`):
`get_historical_data`, `get_holdings`, `get_ltp`, `get_margins`, `get_mf_holdings`, `get_ohlc`, `get_order_history`,
`get_order_trades`, `get_orders`, `get_positions`, `get_profile`, `get_quotes`, `get_trades`, `get_gtts`,
`search_instruments`.

`KITE_FORBIDDEN` (7, a `frozenset`):
`place_order`, `modify_order`, `cancel_order`, `place_gtt_order`, `modify_gtt_order`, `delete_gtt_order`, `login`.

These 22 names are the same as the 22 tools the Kite MCP connector listed in this cloud session's tool list
(`mcp__Kite__<name>`). I only read the list. No Kite tool was called.

### Behaviour

- **Normalisation.** The name is lower-cased and one `mcp__<server>__` prefix is stripped:
  `mcp__Kite__GET_LTP` becomes `get_ltp`, and `mcp__<uuid>__place_order` becomes `place_order`.
  - Only one prefix is stripped, so `mcp__kite__mcp__kite__get_ltp` is unknown and refused.
  - Whitespace is not stripped, so `"get_ltp "` is refused.
  - An empty server segment (`mcp____get_ltp`) is not treated as a prefix.
- **`kite_tool_allowed(name)`.** True only if the normalised name is exactly in `KITE_ALLOWED`. It denies by default.
  There is no prefix matching (`get_order_and_place`, `get_ltpx` and `search_instruments_v2` are refused). A
  non-string or an empty name returns False.
- **Which names count as Kite tools (`is_kite_tool`).** A name counts if any of these holds:
  - its server segment contains `kite`; or
  - its bare name is one of the 22 known names (this catches Kite mounted under a UUID); or
  - its bare name contains `order`, `gtt`, `withdraw`, `transfer` or `login` (`RISKY_WORDS`).
- **`filter_agent_tools(tool_names, agent)`.** It raises `ForbiddenToolError` (a `PermissionError`) if any Kite tool
  in the list isn't allowed. The error names the agent and every offending tool.
  - Otherwise it returns the list unchanged, in order, with names as given.
  - Non-Kite tools pass through unchanged. The docstring says so.
  - A bare string or a non-string item raises `TypeError`, so `"place_order"` can't be iterated letter by letter.
- **`assert_readonly(tool_names)`.** The start-up check. It runs the same check and returns None or raises. Call it
  on the tool list the agent actually received.

## What was checked

These commands ran on Linux in the cloud, with Python 3.13.18 and `pip install -r requirements.txt`.

```
mkdir -p runs        # see "pre-existing problems" below; runs/ is git-ignored
python -m pytest -p no:cacheprovider -m "not golden" -q tests/safety
  -> 317 passed in 0.27s
python -m pytest -p no:cacheprovider -m "not golden" -q
  -> 1 failed, 472 passed, 179 deselected, 1 xfailed in 43.25s
     FAILED tests/golden/test_golden.py::test_protected_facts_match_runner
python -m pytest -p no:cacheprovider -m "not golden" -q      # same, with the C1 files stashed (plain main)
  -> 1 failed, 155 passed, 179 deselected, 1 xfailed in 41.40s   (same failure)
```

What the safety tests cover. The spec lists are written out in the test file, so a change to `tools.py` can't move
them silently.

- All 7 forbidden names are refused. Each is tried bare and with 6 MCP prefixes (`mcp__kite__`, `mcp__Kite__`,
  `mcp__KITE__`, a UUID server, `mcp__zerodha_kite__`, `mcp__claude_ai_Kite__`), in 5 case variants. Each is refused
  by `kite_tool_allowed`, `filter_agent_tools` and `assert_readonly`.
- All 15 allowed names are accepted with the same prefixes and case variants. Each normalises to the bare name.
- 19 unknown names that look like `get_` names are refused under every prefix. Examples: `get_order_and_place`,
  `get_orders_v2`, `get_funds`, `get_login_url`, `get_access_token`, `get_ltp `.
- New tools on a Kite server, and trading-looking names on any server, raise in `filter_agent_tools`.
- A list with one forbidden tool among allowed and non-Kite tools raises, and only the bad tool is named. A list
  with several bad tools names all of them.
- Non-Kite tools pass through unchanged and in order. Examples: `WebSearch`, `Read`, `mcp__bam-data__get_fund_nav`,
  `mcp__github__get_file_contents`.
- The lists are disjoint, match the spec exactly and are immutable (`frozenset`).
- **Guard test.** Any `KITE_ALLOWED` name containing `order`, `gtt`, `fund`, `withdraw` or `transfer` must be one of
  the 4 explicit read-only exceptions: `get_orders`, `get_order_history`, `get_order_trades`, `get_gtts`.
  - Every allowed name must start with `get_` or be `search_instruments`, and must not contain `login` or `token`.
  - A second test plants `get_funds_transfer` in the list and checks that the guard trips.

## Pre-existing problems on `main` (not caused by C1, not fixed: outside the files C1 may touch)

1. **The fast suite does not fully pass on `main`.**
   - `tests/golden/test_golden.py::test_protected_facts_match_runner` has no `golden` mark, so it runs in the fast
     suite. It fails with or without the C1 files.
   - Cause: `docs/STRATEGY_RULES.md` §3 now gives the earlier-period numbers for both data v2 (18.11 → 25.00,
     16.88 → 25.53) and legacy v1 (18.02 → 24.91, 16.77 → 25.42).
   - The test's regex picks up both sets and compares them with `legacy_repro.PROTECTED_EARLY`, which holds v1 only.
   - The likely fix is to make the test read only the v1 sentence, or compare against
     `cli.PROTECTED_EARLY_BY_VERSION`. That is a test or doc change for the local session; I didn't make it.
   - I pushed anyway, because the only remaining failure is unrelated and already on `main`. Treat "fast suite
     passes" as **not met** until that test is fixed.
2. **The fast suite needs `runs/` to exist.**
   - `pytest.ini` sets `--basetemp=runs/.pytest_tmp`. In a fresh clone `runs/` is missing, and 17 `tmp_path` tests
     error with `FileNotFoundError`.
   - The owner's PC has `runs/`, so this only affects fresh clones (cloud sessions, CI). `mkdir runs` fixes it.

## What wasn't checked and why

- **Wiring into a real agent.** No agents exist yet (Phase C), so nothing calls `filter_agent_tools` or
  `assert_readonly`. A later task must call them where each agent's tools are configured, and again at start-up.
- **Golden tests.** None apply: C1 uses no data.
- **Windows.** I didn't run it on Windows. The code is pure standard library with no paths, so I expect no
  difference.
- **Live Kite.** Kite was not called (standing rule 5).

## Open questions for the owner

1. **`RISKY_WORDS` leaves out `fund`.** I left it out so that the planned `bam-data` tool `get_fund_nav` passes
   through. As a result, a tool such as `add_funds` on an unnamed, non-Kite server would pass through.
   - Any such name on a server whose name contains `kite` is still refused, and so is any Kite tool mounted under a
     UUID that has a known name.
   - Should `fund` be added, with `get_fund_nav` listed as a non-Kite exception?
2. **Case-insensitive matching.** `GET_LTP` is accepted, because it normalises to `get_ltp`. Forbidden names are
   refused in every case. Is that acceptable, or should allowed names have to match case exactly as well?
3. **`get_margins` and `get_profile`.** Both are on the spec's allowlist and are read-only, but they expose account
   details (funds available, name, email).
   - Should the Portfolio agent be the only one given them? That would be a per-agent allowlist in a later task.

## Windows commands for the local session

```
cd "D:\AlphaForge"
git fetch origin c1-readonly-allowlist
git switch c1-readonly-allowlist
git diff --stat main...c1-readonly-allowlist
.venv\Scripts\python -m pytest -p no:cacheprovider -m "not golden" -q tests\safety
.venv\Scripts\python -m pytest -p no:cacheprovider -m "not golden" -q
.venv\Scripts\python -m pytest -p no:cacheprovider -q
```

- Change `D:\AlphaForge` to the real clone path.
- Expected results:
  - the safety run: 317 passed;
  - the fast run: same as `main` plus 317, with `test_protected_facts_match_runner` failing until it is fixed on
    `main`;
  - the full run: same as `main` plus 317.
- The diff should show exactly 3 new files: `src/bam/agents/tools.py`, `tests/safety/test_readonly_tools.py` and
  `docs/handoff_C1.md`.

Research only, not investment advice. Past results don't predict future returns.
