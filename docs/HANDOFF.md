# Handoff log

Newest entry first. Each entry: what changed, what was checked, what remains.

---

## 3 Nov 2026 — Phase A bootstrap (tasks A1–A5)

Commit: `d36af39` "Phase A bootstrap: repo layout, legacy copies, docs split".

### What changed

- `git init` (branch `main`); `.gitignore` excludes `data/`, `runs/`, `*.toml`, `.env`, Kite token files, holdings exports, Python caches, `node_modules/`.
- Folder layout per `docs/ARCHITECTURE.md` §2: empty `src/bam/` packages (`__init__.py` only), `tests/{unit,golden,lookahead,safety}`, `configs/`, `dashboard/`, `legacy_ref/`, `data/raw/legacy/`, `data/processed/`, `runs/`.
- Copied (never moved) from `D:\Zerodha connect\bam-project`, per CLAUDE.md first-session steps 2–3:
  - frozen rules → `docs/FROZEN_RESEARCH_RULES.md`; status history → `docs/legacy/`
  - 7 scripts → `legacy_ref/` (unchanged)
  - 8 key data files and 10 raw archive folders → `data/raw/legacy/` (not in Git)
  - 3 golden output folders → `tests/golden/` (in Git, ~11.6 MB)
- `docs/DATA_MANIFEST.md`: every copied file with size and SHA-256.
- `.gitattributes`: copied files committed with `-text` so Windows EOL conversion can't change their bytes.
- CLAUDE.md shortened; long sections moved verbatim to `docs/STRATEGY_RULES.md`, `ARCHITECTURE.md`, `DATA_SOURCES.md`, `DECISIONS.md`, `TASKS.md`.

### What was checked

| Check | Result |
|---|---|
| Copies vs source: SHA-256 and byte size | 22,261 files, 1,067,167,790 bytes, 0 mismatches |
| Committed blobs of copied files vs manifest hashes | 38 files, 0 mismatches |
| Skipped by rule | 2 files: `work/membership/docs/churn.png`, `work/membership/docs/social/social-preview.png`. No `config*.toml`, `__pycache__/`, `node_modules/` under copied paths |
| `work/config.before-kite-reset.toml` | Not copied |
| Secrets scan of committed docs and scripts (keys, tokens, callback URLs, passwords) | None found |
| `data/` ignored by Git | Confirmed (`git check-ignore`) |
| Legacy folder modified | No (read and copy only) |

Not checked: no code was run, and no baseline number was reproduced yet.

### Notes and assumptions

- Status history (`BAM_PROJECT_HANDOFF.md`, `REBUILD_STATUS.md`) is listed only in CLAUDE.md §10's reference table, not in the step-2 copy list; copied to `docs/legacy/` as reference. Remove if unwanted.
- `data/raw/legacy/membership/` and `index-history/` are cloned third-party Git repositories; their `.git/` internals were copied as plain files.
- `tests/golden/` includes two zip bundles that duplicate the CSV/MD results beside them.

### What remains — open issues for A6 (one-command reproduction)

1. **Inputs the legacy scripts read that were not on the copy list.** Files each script *writes* itself are excluded below (e.g. `draft_nav_*` from `run_bam_ledger.py`, `kite_*` from `reconcile_stock_sources.py`).

   | Script | Reads | Produced by (legacy) | Copied? |
   |---|---|---|---|
   | `reconcile_stock_sources.py` | `relevant_corporate_actions.csv` | `work/audit_price_actions.py` (not copied) | No |
   | `validate_research.py` | `draft_parking_nav.csv`, `draft_parking_nav_close.csv`, `draft_parking_metrics.csv`, `draft_parking_metrics_gross.csv` | `work/compare_parking.py`, then rewritten in place by `work/parking_robustness.py` (neither copied) | No |
   | `parking_early_period.py` | `bam_parking_2022.py` (reads its source text) | — | Yes, in `legacy_ref/` |

   Decision needed from the owner: copy these extra files (and update DATA_MANIFEST.md), or rebuild them in `src/bam/`. Until then, AlphaForge is not fully self-contained for these two scripts.
2. **Paths.** Legacy scripts use `R = Path(__file__).parent` for inputs and outputs, and `R.parent/'outputs'` for results. Run unchanged from `legacy_ref/`, they would look for data next to themselves and write into the repo. A6 needs a runner that points them at `data/raw/legacy/` and writes to `runs/<run_id>/`, without editing `legacy_ref/`.
3. Then A7–A10 in `docs/TASKS.md`.
