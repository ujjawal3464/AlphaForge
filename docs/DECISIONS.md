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
