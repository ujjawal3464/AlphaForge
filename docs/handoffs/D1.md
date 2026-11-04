# D1 handoff: Portfolio agent, deterministic part (synthetic holdings only)

Branch `d1-portfolio`, cut from `main` at `8f1e37b`. Cloud session; no Kite call, no network download, no real
holdings anywhere (tests use made-up symbols `AAA`, `BBB`, `CCC`, `S100`… and the synthetic market's `S01`…, with
ISINs written `SYNTHETIC-<symbol>`).

## What changed

| File | Change |
|---|---|
| `src/bam/agents/portfolio.py` | New. `HOLDING_KEYS`, `holdings_snapshot`, `write_holdings_run`, `holdings_findings`. |
| `src/bam/agents/sources.py` | Extended only. Added `HOLDINGS_SOURCE_NAME = "kite holdings snapshot"`, `HOLDINGS_FILE`, `RUN_SOURCE_FILES = ("snapshot.json", "holdings.json")`, `holdings_source_url(run_id, pointer)`, `parse_run_source_url(url) -> (run_id, file, pointer) \| None`. Every existing function, signature and behaviour is unchanged; `parse_snapshot_source_url` still returns None for a holdings URL. |
| `src/bam/agents/verifier.py` | Accepts the new source kind. `_Snapshot` became `_RunFile(root, run_id, name)`, `_manifest_hash(path, name)`; `verify_run` uses `parse_run_source_url`. Both files get the same checks: file exists, SHA-256 equals the manifest `outputs` entry for that file, pointer resolves, value equals `canonical_value`, `as_of` equals the file's `as_of`. All snapshot notes are word-for-word as before. A malformed holdings URL gets "has the holdings form but is invalid". |
| `tests/unit/test_portfolio.py` | New, 46 tests. |
| `tests/unit/test_sources.py` | 19 tests added at the end; no existing line changed (`git diff` shows 0 removed lines). |
| `docs/handoff_D1.md` | This file. |

### `holdings_snapshot(holdings, as_of, bam_snapshot)`

- Input: Kite `get_holdings` rows. Every row needs all of `HOLDING_KEYS` (`tradingsymbol, exchange, isin, quantity,
  average_price, last_price, close_price, pnl, day_change`); other keys are ignored. A missing key, an empty
  symbol, or a negative or non-numeric `quantity` or `average_price` raises `ValueError`.
- Per holding: `cost = quantity × average_price`, `value = quantity × last_price`, `pnl = value − cost`,
  `pnl_pct = pnl / cost` (a fraction), `weight = value / total value of priced holdings`. Kite's `pnl` is kept as
  `kite_pnl`; if it is missing or differs from `value − cost` by more than ₹1, that is a caveat.
- **Missing price:** a `last_price` that is missing, `None`, zero, negative, NaN or not a number gives no value,
  P&L or weight. The holding is listed last, left out of totals and concentration, and named in a caveat. No
  carry-forward, and `close_price` is never used in its place.
- Totals cover priced holdings only (`cost_unpriced` shows the cost left out).
- Concentration: `largest_weight`/`largest_symbol`, `top5_weight`/`top5_symbols`, `herfindahl` (sum of squared
  weights).
- Overlap (only with a `bam_snapshot`): one entry per held symbol that is a BAM candidate or in the momentum or
  alpha top 10, with `weight`, `candidate`, `momentum_rank`, `alpha_rank`, plus the BAM snapshot's `as_of` and git
  commit. Matching is an exact `tradingsymbol` = NSE symbol match (caveat). If the BAM snapshot's date differs from
  the holdings date, that is a caveat.
- Standing caveats: no sector data (none guessed); Kite `last_price` not checked against an NSE close; only
  `quantity` counted; P&L unrealised, pre-tax, before charges. Ends with the standard disclaimer.

### `write_holdings_run(run_dir, snapshot, root=ROOT)`

Writes `holdings.json` and `manifest.json` (`outputs: [{"path": "holdings.json", "sha256": …}]`, plus `kind`,
`as_of`, timestamps, Python and platform, a privacy note and the disclaimer). It refuses before writing anything if
`run_dir` is not a folder directly under `root/runs`, the run id is invalid, the folder exists, the dict is not a
holdings snapshot, or it contains NaN. Unlike `bam snapshot`'s manifest, it records no git state: that would mean
importing `legacy_repro` (pandas) or copying its `git_state`. Easy to add if you want it.

### `holdings_findings(holdings_snap, run_id)`

Findings with `agent="portfolio"`, `source_name="kite holdings snapshot"`, each citing
`runs/<run_id>/holdings.json#<pointer>`, in this order:

1. `/totals/value`
2. `/totals/pnl`
3. `/concentration/largest_weight`
4. `/concentration/top5_weight`
5. `/overlap/count`, or `/overlap` (value `"null"`) when no BAM snapshot was given
6. one stock finding per overlap holding, citing `/overlap/holdings/<i>/weight`

Claims are fixed templates with no buy/sell wording; they are tested against `wording.BANNED_WORDS` and
`verifier.banned_words_in`.

## What was checked

- Full fast suite: `python -m pytest -p no:cacheprovider -m "not golden"` → **989 passed, 187 deselected,
  1 xfailed**. On `main` without this change: 924 passed, 187 deselected, 1 xfailed (the known A10 xfail). No
  failures before or after.
- `python -m pytest -p no:cacheprovider -m "not golden" -q tests/unit/test_portfolio.py tests/unit/test_sources.py
  tests/unit/test_verifier.py` → all pass. All existing verifier and sources tests pass unchanged.
- What the tests cover:
  - The 3-stock example checked by hand: values 1200/800/2000, P&L +200/−200/+1000, weights .3/.2/.5,
    HHI .38, total P&L 1000 on 3000.
  - Top-5 of 7 holdings.
  - Overlap against a real `build_snapshot(make_inputs(), "2016-02-29", …)`: a candidate, a momentum-only name, an
    alpha-only name, and one not in either list.
  - Six kinds of missing price.
  - `verify_run` verifies every portfolio finding.
  - A tampered `holdings.json` fails the hash, and one with a re-hashed manifest fails the value.
  - Wrong `as_of`, missing file and a bad holdings URL are rejected.
  - Refusals to write outside `runs/`. A check that with the default root (the repository) nothing is written,
    and that the only files created are under `tmp_path`.
- Before installing, the cloud container had no pytest, so I ran `pip install -r requirements.txt` (pinned
  versions; no changes to `requirements.txt`).

## What wasn't checked, and why

- **No live Kite read.** The cloud never calls Kite (hard rule 1, standing rule 5). Whether real `get_holdings`
  rows have exactly these keys and types (for example, whether `quantity` excludes T+1 or collateral quantities)
  has not been confirmed.
- **No golden test:** none was asked for, and there are no real holdings to test against.
- Nothing is wired into the orchestrator, the CLI or the MCP tool server. The task didn't list those files.

## Open questions for the owner

1. **Quantity:** should T+1 quantity (`t1_quantity`, if Kite returns it) count towards value? At present only
   `quantity` counts, and that is a standing caveat.
2. **Symbol matching:** overlap is an exact `tradingsymbol` match. Do you hold any BSE-only rows or renamed
   symbols that would need an ISIN map? The BAM snapshot has no ISINs.
3. **P&L tolerance:** a disagreement with Kite's `pnl` above ₹1 becomes a caveat. Is ₹1 the right threshold?
4. **Git state in the holdings manifest:** add it (as `bam snapshot` records it) or leave it out?
5. **Sectors:** the brief's sector item is not done. It needs a dated, sourced sector map (for example NSE
   industry classification files). Never guessed.

## What the local session needs for a live read

1. A fresh Kite login (sessions expire around 6 AM IST): `mcp__Kite__login`, then confirm with `get_profile`.
2. The `get_holdings` call through the read-only allowlist (`bam.agents.tools.filter_agent_tools` /
   `assert_readonly`, C1). No order or GTT tool.
3. Pass the rows straight to `holdings_snapshot(rows, <today IST>, <latest bam snapshot dict or None>)`, then
   `write_holdings_run(ROOT / "runs" / "holdings_<date>", snap)`, then `holdings_findings(snap, "holdings_<date>")`
   into the store, then `verify_run`.

## Windows commands for the local session

```bat
git fetch origin d1-portfolio
git checkout d1-portfolio
.venv\Scripts\python -m pytest -p no:cacheprovider -m "not golden"
.venv\Scripts\python -m pytest -p no:cacheprovider tests\unit\test_portfolio.py tests\unit\test_sources.py tests\unit\test_verifier.py -v
```

A one-off live check after a Kite login, with the rows saved by the Kite tool to a git-ignored path such as
`runs\holdings_raw_<date>.json` (matched by both `/runs/` and `**/holdings*.json` in `.gitignore`):

```bat
set PYTHONPATH=src
.venv\Scripts\python -c "import json; from pathlib import Path; from bam.agents import portfolio as pf; rows=json.loads(Path('runs/holdings_raw_2026-11-04.json').read_text()); snap=json.loads(Path('runs/<snapshot_run_id>/snapshot.json').read_text()); h=pf.holdings_snapshot(rows,'2026-11-04',snap); print(pf.write_holdings_run(pf.ROOT/'runs'/'holdings_2026-11-04',h)); print(json.dumps(h['totals'],indent=1)); print(h['caveats'])"
```

Before merging, check that `git status` shows nothing under `runs/` and no `holdings*.json` staged.

Research only, not investment advice. Past results don't predict future returns.
