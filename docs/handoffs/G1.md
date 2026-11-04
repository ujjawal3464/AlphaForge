# Handoff G1: dashboard v2 data builder (backtest pages)

Branch `g1-dashboard-data`, cut from `main` at `b4bc761`. Cloud session, 4 Nov 2026.

## What changed

New files only. No engine, rule, protected number, existing test, CLI or data file was touched.

| File | Contents |
|---|---|
| `src/bam/report/dashboard_data.py` | `build_dashboard_data(root=ROOT, bam_run_id=None, snapshot_run_id=None, agents_run_id=None) -> dict`, `write_dashboard_data(path, data, *, overwrite=False, root=ROOT) -> Path`, `dumps`, `scan_runs`, `run_kind`, `read_checked`, and a small `main()` so it runs as a script (no `bam` subcommand, since `cli.py` is not in this task's files) |
| `tests/unit/test_dashboard_data.py` | 21 fast tests |
| `docs/handoff_G1.md` | This file |

### How it works

- **Kinds come from `manifest.json` only.** I read each command's writer to get this right:
  - `bam run` (`cli.run`) writes **no `kind`** in its manifest. Its `command` is `"bam run ..."`, so that's what
    identifies it. (`result.json` has `kind: "bam backtest (ported engine)"`, but that file is only trusted after the
    hash check, so it isn't used for classification.)
  - `bam snapshot` writes `kind: "bam snapshot"`.
  - `bam agents run` writes `kind: "bam agents run"`.
  - Other manifests (such as a future `bam realism`) and folders with no manifest (`.pytest_tmp`) are skipped.
    A manifest that isn't valid JSON is skipped with a caveat.
- **"Latest" means:**
  - `bam run`: by (`started`, run id).
  - snapshot: by (`as_of`, run id), the same as `bam_data.list_snapshots`.
  - agents run: by (snapshot `as_of`, `started`, run id).
  - The test folders are named so that sorting by name would give the wrong answer.
- **Hash check.** Each file read must be listed in its manifest's `outputs` with a matching SHA-256. It is parsed
  from the same bytes that were hashed. If a file fails, its sections are left empty (`{}`) with a caveat, and the
  builder **does not fall back to an older run**. An explicit run id of the wrong kind also gives empty sections and
  a caveat. The files read and the sections each one feeds:

  | File | Sections |
  |---|---|
  | `result.json` | `overview` and `cash_intervals` |
  | `parking/bam_2022_2026_parking/daily_NAV.csv` | `nav` |
  | `snapshot.json` | `today` |
  | `agents_section.json` | `brief` |
  | `brief.md` | the brief's `text`, read only when the brief passed |

- **No computing.** Each number is a `{"value", "source", "as_of"[, "unit"]}` object. For JSON files, the value is
  read back through its own RFC 6901 pointer (`sources.resolve_pointer`). Values are copied unconverted: fractions
  stay fractions and `max_drawdown` stays negative, as `result.json` stores it. `unit` is only a formatting hint.
  The only processing is:
  - choosing rows (the headline cohort in `daily_NAV.csv`);
  - choosing fields;
  - listing the names of failed baseline checks.
- **The NAV series.** The ledger file and the parking file both hold this series, so I had to pick one; see open
  question 1.
  - Source: `daily_NAV.csv`, rows `cohort=2022_full_with_disclosed_fallback & fill=open &
    etf_cost_per_side=0.0005`, one series per parking choice. These are the same filters `cli.headline_parking` uses
    for the protected parking numbers.
  - A CSV has no JSON pointer, so each series cites a row filter:
    `runs/<id>/parking/bam_2022_2026_parking/daily_NAV.csv#cohort=...&fill=open&etf_cost_per_side=0.0005&choice=CASH_0`.
  - The series' `as_of` is its last date, and each point's date is in `date`.
  - The NAV values are the decimal text as written; `float()` reads it back exactly.
- **The constants** `HEADLINE_COHORT` and `HEADLINE_COST` are repeated from `bam.cli` so this module doesn't import
  the CLI. A test checks they're equal.
- **Output.** Every object's keys are sorted, except that `disclaimer` is always the last top-level field. A plain
  `sort_keys=True` would put it before `nav`, which breaks "the disclaimer is the last field".
  - The writer refuses:
    - any path outside `runs/`;
    - any path inside a run folder, meaning any folder between `runs/` and the file that has a `manifest.json`, so a
      run output can never be replaced;
    - an existing file, unless `overwrite=True`.
  - It creates missing parent folders under `runs/`.
  - The output has no build timestamp, so it is byte-identical for the same input folders.

### JSON shape (trimmed; numbers from the synthetic test folders, not real)

```
{
  "brief": {
    "run_id", "as_of", "snapshot_run_id",
    "dry_run":   {"value": true,        "source": "runs/agents_…/manifest.json#/dry_run", "as_of"},
    "run_status":{"value": "completed", "source": "runs/agents_…/manifest.json#/status", "as_of"},
    "failure_reason": {...}, "status": {"value": "passed"|"blocked"|"not written", ...},
    "attempts": {...}, "problems": {"value": [...], ...},
    "findings_counts": {"pending"|"rejected"|"verified": {"value": 31, "source": "…/agents_section.json#/findings/counts/verified", "as_of", "unit": "count"}},
    "usage_total": {"input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens", "invocations",
                    "ok", "errors", "num_turns", "cost_usd" (unit usd), "cost_unreported": {cited}},
    "text": {"value": "<brief.md>", "source": "runs/agents_…/brief.md", "as_of"} | null
  },
  "cash_intervals": {"run_id", "as_of", "intervals": [
    {"entry": "2022-01-04", "re_entry": "2022-01-06" | null, "open_at_end": false,
     "sessions_in_cash": {"value": 2, "source": "runs/<bam>/result.json#/cash_intervals_2022_2026/0/sessions_in_cash", "as_of": "<re_entry or window end>", "unit": "count"},
     "net_parking_return": {"<choice>": {"value": 0.0123, "source": "…#/cash_intervals_2022_2026/0/net_parking_return/GOLDBEES", ...}}}]},
  "caveats": ["..."],
  "nav": {"run_id", "rows": "cohort=2022_full_with_disclosed_fallback&fill=open&etf_cost_per_side=0.0005",
          "choices": {"<choice>": {"date": [...], "nav": [...], "bam_regime": [...], "unit": "rupees",
                                   "as_of": "<last date>", "source": "runs/<bam>/parking/bam_2022_2026_parking/daily_NAV.csv#<rows>&choice=<choice>"}}},
  "overview": {"run_id", "as_of": "<baseline_window.end>", "data_version",
    "window": {"start", "end", "fill", "costs", "capital": {cited}},
    "parking_2022_2026": [{"choice", "cagr", "max_drawdown", "final_wealth": {cited}}],
    "parking_2016_2020": [{"period", "choice", "cagr", "max_drawdown", "final_wealth": {cited}}],
    "bam_cash_2022_2026": {"review_decisions", "cash_review_decisions", "cash_intervals", "cash_sessions",
                           "total_sessions", "net_cagr", "gross_cagr", "max_drawdown", "final_wealth": {cited},
                           "annual_returns": {"2022": {cited}, ...}},
    "baseline_check": {"passed": {cited}, "failed_checks": [names], "source": "…#/baseline_check/checks", "as_of"}},
  "runs": [{"run_id", "kind", "git_commit", "git_dirty", "data_version", "selected", "as_of", "date_range",
            + bam run: "baseline_check_passed"; + agents: "snapshot_run_id", "status", "brief_status", "dry_run"}],
  "schema": "alphaforge dashboard v2 data (G1)",
  "selected": {"bam run": "<id>"|null, "bam snapshot": "<id>"|null, "bam agents run": "<id>"|null},
  "today": {"run_id", "as_of", "data_version", "is_review_date": {cited},
    "breadth": {"value", "gate", "distance_to_gate_pp" (unit pp): {cited},
                "components": {the six keys of snapshot.COMPONENTS: {cited, unit fraction}}},
    "universe": {"members", "breadth_eligible": {cited}},
    "gate_if_reviewed_today", "state", "target", "holdings_at_close", "next_review_date", "candidates": {cited},
    "last_review": {"signal_date", "execution_date", "decision": {cited}, "breadth": {cited}} | null,
    "caveats": [snapshot caveats]},
  "disclaimer": "Research only, not investment advice. Past results don't predict future returns."
}
```

The full trimmed sample from the synthetic folders is reproducible with the test fixture `template`. A blocked
brief has `status.value == "blocked"`, the Verifier's problems in `problems`, `text: null`, and a caveat. A failed
agents run shows `run_status` `failed` with its `failure_reason`, plus a caveat. If the agents run used a different
snapshot from `today`, there is a caveat saying so.

## What was checked

- `python -m pytest -p no:cacheprovider -q tests/unit/test_dashboard_data.py`: **21 passed**.
- `python -m pytest -p no:cacheprovider -m "not golden"`: **1090 passed, 200 deselected, 1 xfailed** (the existing
  A10 close-fill xfail). Python 3.13 in the cloud, with `pip install -r requirements.txt`.
- The tests use real `cli.snapshot` folders and real dry-run `orchestrator.run_daily` folders (passed and blocked),
  built on the synthetic market. The `bam run` folders are built by hand in the shape of `cli.build_result` and
  `cli.run`'s manifest: outputs hashed by `rglob`, then `manifest.json` and `REPORT.md`. They cover:
  - kind by manifest, not by name;
  - latest selection and explicit ids;
  - a wrong-kind id;
  - a hash mismatch on each of the four files, which empties exactly the right sections, adds a caveat and falls
    back to nothing older;
  - an unlisted `brief.md`;
  - missing kinds;
  - a bad manifest;
  - every number has a `source` and an `as_of`;
  - every JSON citation resolves to the same value in the cited file (more than 40 checked);
  - the NAV rows equal the headline rows of the CSV;
  - determinism, both the dict and the written bytes;
  - the disclaimer is last and the other keys are sorted;
  - building writes nothing, and writing adds exactly one file;
  - the write refusals: outside `runs/`, `..`, inside a run folder, overwriting.
- `python src/bam/report/dashboard_data.py --help` runs.

## What wasn't checked, and why

- **Real `runs/`.** The cloud has no `data/raw/legacy/`, so there's no real `bam run`. The `result.json` and
  `daily_NAV.csv` shapes come from reading `cli.build_result`, `cli.run`, `parking_studies.study_2022` and
  `parking.simulate`, not from a real file. In particular:
  - `annual_returns` keys are written as strings ("2022") by `json.dumps`; the builder cites them as such.
  - `daily_NAV.csv` dates are assumed to be `YYYY-MM-DD` (time part cut if present).
- **Speed on the real `daily_NAV.csv`.** It's read with the `csv` module, so it should be quick, but I haven't timed
  it.
- **The artifact page.** Not built here, by design.

## Open questions for the owner

1. **NAV source.** I used the parking study's `daily_NAV.csv`, one series per choice, so the chart matches the five
   overview rows. The `CASH_0` series is the BAM + cash net ledger. The study asserts that it reproduces the
   2022 open-fill net ledger (`ledgers/draft_nav_net_2022.csv`) to a relative tolerance of 1e-10. Should the dashboard instead (or also) read that ledger file, which
   has `cash`, `equity_value` and `cost` per day?
2. **Agents "latest".** I pick it by its snapshot's `as_of`, then `started`. So a re-run on an older snapshot doesn't
   replace today's brief. Is that what you want?
3. **A `bam` subcommand.** A `bam dashboard-data` subcommand would need an edit to `cli.py`, which isn't in this
   task's files. Until then it runs as a script; see below.

## Windows commands for the local session (real data)

From the repo root, after the usual `bam run`, `bam snapshot --as-of <date>` and `bam agents run` folders exist:

```
.venv\Scripts\python -m pytest -p no:cacheprovider tests\unit\test_dashboard_data.py -q
.venv\Scripts\python src\bam\report\dashboard_data.py --out runs\dashboard\dashboard_v2_2026-11-04.json
```

To pin the runs:

```
.venv\Scripts\python src\bam\report\dashboard_data.py --out runs\dashboard\dashboard_v2_2026-11-04.json --bam-run-id <bam_run_id> --snapshot-run-id <snapshot_run_id> --agents-run-id <agents_run_id>
```

Then check:

- The printed `Selected:` line names the runs you expect, and there are no unexpected `Caveat:` lines.
- `overview.parking_2022_2026` `CASH_0`: `cagr` and `max_drawdown`, rounded to 2 dp as percentages, are 28.82 and
  −22.75 (stored negative), and `final_wealth` is 3390302.50. The other four choices match STRATEGY_RULES §3.
- `overview.baseline_check.passed.value` is `true`.
- `cash_intervals.intervals` has 13 entries, and the last one has `re_entry: null`.
- `nav.choices.CASH_0.nav[-1]` equals `overview.parking_2022_2026[CASH_0].final_wealth.value`.
- `today` matches the snapshot's `SNAPSHOT.md`, and `brief.text` matches `brief.md`.
- Building twice gives byte-identical files. Use `fc /b` on two `--out` paths.

Research only, not investment advice. Past results don't predict future returns.
