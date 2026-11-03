# Decisions log

Append new decisions with a date. Moved from CLAUDE.md §11.

## 3 Nov 2026

| Topic | Decision |
|---|---|
| Dashboard | claude.ai artifact first; local web app later |
| Phase order | A → B → C → D → E → F → G |
| Taxes | Pre-tax only |
| Parking assets | Add T-bills, debt funds, fixed deposits |
| Snapshot | Daily after close |
| Momentum Top-10 screener | Dropped; BAM only |
| Development | Claude only (no Codex for now) |
| Agents | BAM Tracker first; one Macro agent; fundamentals/news alerts only |
| Data | Free public sources via MCP; Yahoo cross-check only |
| Owner's holdings | Tracked by Portfolio agent; kept local |
| API budget | Not set; measure tokens per agent first |
| Legacy data | Copied in full into AlphaForge (not referenced in place); legacy folder kept as backup |
| Raw archives | Also copied (`bhav*`, `etf_bhav_parsed*`, `stocks`, `prices`, `index-history`, `membership`, `official_notices`) so AlphaForge is fully self-contained; skip only `config*.toml`, `__pycache__/`, `node_modules/`, `*.png` |
| Protected Gold/Liquid 50/50 CAGR | Corrected 35.28% → 35.27% (exact 35.274991%; double-rounding slip). Printed figure only, no result changed |
| Data versions (A9c fix, 3 Nov 2026, owner-approved) | **v1** = legacy inputs exactly as copied (golden reproduction, port tests, audits). **v2** = v1 + `src/bam/data/corrections/entitlements_v2.csv` (21 reviewed rows: 3 face-value splits and 18 cash dividends the legacy parser skipped). `data/raw/` is never edited; v2 is applied in memory by `store.load_entitlements`. `bam run` defaults to v2; `--data-version v1` reproduces the legacy baseline |
| Re-baseline for v2 | Only the four early-period numbers change (+0.09 to +0.11 pt); every 2022–26 protected number is unchanged. Recorded in `docs/STRATEGY_RULES.md` §3 and `cli.PROTECTED_EARLY_BY_VERSION` |
