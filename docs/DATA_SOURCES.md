# Data sources

Moved from CLAUDE.md §8.3 and §10 on 3 Nov 2026. File-level inventory of copied legacy data: `docs/DATA_MANIFEST.md`.

## 1. Live and agent data access (MCP)

- **Kite MCP** (official Zerodha): prices, quotes, holdings. Read-only tools only (`get_*`, `search_instruments`). Sessions expire ~6 AM IST; verify login before any download.
- **`bam-data` MCP** (built here): wraps the engine and every free feed (`get_bam_status`, `get_announcements`, `get_tbill_yields`, `get_fund_nav`, `get_fii_dii_flows`, …), with local caching and source/as-of on every result.
- **Web search/fetch**: news follow-ups and source checks.
- **Free public sources only.** Check each site's terms and robots rules, respect rate limits, cache, store raw downloads with fetch time. If a source fails, report "no data", never guess.
- **Yahoo Finance / yfinance / community Yahoo MCPs:** cross-check only, never a backtest input. Unofficial, can break, terms limit automated use, Indian adjustments and fundamentals not point-in-time. Review any third-party MCP code before installing.

## 2. Legacy project (read-only reference)

Path: `D:\Zerodha connect\bam-project` (backup archive: `D:\Zerodha connect\zerodha-kite-plugin-dev-…-created.zip`). Never edit it. Everything below was copied into AlphaForge on 3 Nov 2026; AlphaForge does not depend on the legacy folder.

| Need | Legacy location | AlphaForge location |
|---|---|---|
| Frozen rules text | `work/FROZEN_RESEARCH_RULES.md` | `docs/FROZEN_RESEARCH_RULES.md` |
| Full status history | `BAM_PROJECT_HANDOFF.md`, `work/REBUILD_STATUS.md` | `docs/legacy/` |
| Signal / ledger / parking code | `work/build_bam_signals.py`, `work/run_bam_ledger.py` (`--start`, `--close`), `work/bam_parking_2022.py`, `work/parking_early_period.py` | `legacy_ref/` |
| Data reconciliation | `work/reconcile_etf_prices.py`, `work/reconcile_stock_sources.py`, `work/validate_research.py` | `legacy_ref/` |
| Key data | `work/raw_nse_prices.pkl`, `work/reconciled_etf_prices.csv`, `work/etf_nse_observations.csv`, `work/membership_draft.csv`, `work/parsed_entitlements.csv`, `work/draft_bam_signals.csv`, `work/corporate_actions.json`, `work/trading_days.txt` | `data/raw/legacy/` |
| Golden outputs | `outputs/bam_2022_2026_step1/`, `outputs/bam_2022_2026_parking/`, `outputs/bam_2016_2020_parking/` | `tests/golden/` |
| Raw NSE archives | `work/bhav/`, `work/bhav_parsed*/`, `work/etf_bhav_parsed*/`, `work/stocks/`, `work/prices/`, `work/index-history/`, `work/membership/`, `work/official_notices/` | `data/raw/legacy/` |

Never copy `work/config.before-kite-reset.toml`.

## 3. Data versions and corrections

`data/raw/` is immutable. Corrections are reviewed, sourced rows kept in Git and applied in memory:

| Version | Entitlements | Used by |
|---|---|---|
| v1 | `data/raw/legacy/parsed_entitlements.csv` unchanged | Golden reproduction and port tests, A9/A10 audits, `bam run --data-version v1` |
| v2 (default) | v1 + `src/bam/data/corrections/entitlements_v2.csv` (21 rows, A9c) | `bam run`, new research |

Each correction row names the exact NSE subject in `relevant_corporate_actions.csv`, the action (`add` a missing row, or `set_cash` on a row whose amount was not read) and the reason. The loader refuses to apply a correction that no longer fits the file (e.g. an `add` already present, or `set_cash` on a row already credited). Run manifests record the data version and the SHA-256 of the corrections file.
