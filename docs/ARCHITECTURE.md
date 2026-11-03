# Architecture and agent system

Moved verbatim from CLAUDE.md §7–§8 on 3 Nov 2026.

## 1. Layers

```
 Free sources ─► data pipeline ─► Parquet store ─► BAM engine (deterministic Python)
                                        │                    │
                                        ▼                    ▼
                               findings store (SQLite) ◄─ agents (Claude Agent SDK)
                                        │
                                        ▼
                     snapshot.json / result.json ─► claude.ai artifact dashboard
```

1. **Deterministic core:** data pipeline, universe, signals, ledger, parking, metrics. Computes every number.
2. **Agents:** call the core and data tools, interpret, summarise, flag. Never change rules.
3. **Presentation:** JSON results, Markdown and Excel reports, artifact dashboard (local web app later).

## 2. Folder layout (target)

```
AlphaForge/
├── CLAUDE.md
├── docs/               STRATEGY_RULES.md, ARCHITECTURE.md, DATA_SOURCES.md, TASKS.md, HANDOFF.md, DECISIONS.md, DATA_MANIFEST.md
├── configs/            YAML per backtest experiment and per agent run
├── legacy_ref/         legacy scripts, unchanged, for comparison only
├── src/bam/
│   ├── data/           ingest_nse, ingest_kite, corporate_actions, reconcile, store
│   ├── universe/       membership
│   ├── signals/        momentum, alpha, breadth, select, schedule
│   ├── engine/         ledger, execution, costs, settlement, parking
│   ├── analytics/      metrics, intervals, correlations, capacity
│   ├── feeds/          fundamentals, news, fixed_income, macro
│   ├── mcp_server/     the bam-data MCP server
│   ├── agents/         orchestrator, specialist prompts, tools, findings schema
│   ├── report/         markdown, workbook, result_schema
│   └── cli.py          bam data | bam run | bam report | bam snapshot | bam agents run
├── tests/              unit, golden (vs STRATEGY_RULES §3), lookahead, safety (read-only)
├── data/               raw/ (immutable), processed/ (Parquet), findings.db  — not in Git
├── runs/<run_id>/      config, manifest, result.json, report               — not in Git
└── dashboard/          artifact source
```

## 3. Technology choices

| Item | Choice |
|---|---|
| Language | Python 3.12 (pandas, numpy, pytest) |
| Agents | Claude Agent SDK (Python): orchestrator with subagents, per-agent tool allowlists, MCP |
| Models | Orchestrator and Verifier: Opus; specialists: Sonnet; bulk news triage: Haiku |
| Storage | Parquet for market data; SQLite for findings and agent logs |
| Config | YAML, validated on load |
| Reproducibility | Each run writes a manifest: Git commit, config, data file hashes |
| Version control | Git; `data/`, `runs/`, secrets and holdings ignored |

## 4. Result formats

- **`result.json` (backtest):** metadata, summary metrics, daily NAV, review log (date, breadth, candidates, holdings, state), cash intervals with parking returns, trades, warnings and gaps.
- **`snapshot.json` (daily):** as-of date, BAM state, breadth and its six components, distance to 50%, next review date, candidates, each agent's findings, Verifier status, caveats.

## 5. Agent system

### 5.1 Roster

| Agent | Tracks | Sources |
|---|---|---|
| **Orchestrator** | Plans the run, dispatches, asks follow-ups, resolves conflicts, writes the daily brief | Findings store |
| **BAM Tracker** | Breadth and components, distance to 50%, candidates, state, next review, state-change alerts | BAM engine, NSE bhavcopy, Kite |
| **Portfolio** | Owner's Kite holdings: value, P&L, concentration, sectors, overlap with BAM candidates | Kite MCP (read-only, needs daily login) |
| **Fixed income & alternatives** | T-bill, G-sec yields; debt-fund NAVs; FD rates; gold, silver, liquid ETFs | RBI, CCIL, AMFI, bank pages, Kite |
| **News & Events** | Announcements, results dates, corporate actions, SEBI orders, headlines, tagged by stock | NSE/BSE announcements, calendars, SEBI, RSS, web search |
| **Fundamentals** | Quarterly results, debt, promoter holding and pledges for candidates and holdings | NSE/BSE filings (incl. XBRL), shareholding patterns |
| **Macro** (one agent for all factors) | RBI policy, inflation, FII/DII flows, INR, crude, global yields, India VIX | RBI, MOSPI, NSE, NSDL, FRED |
| **Verifier** | Checks every number and claim in the brief against store and sources; blocks unsupported ones | Findings store |

Build order: BAM Tracker + Verifier + Orchestrator → Portfolio → Fixed income → News → Fundamentals → Macro. Split a macro factor into its own agent only when it needs more depth.

### 5.2 Communication

- Hub and spoke: specialists never message each other; the orchestrator dispatches and reads.
- Shared findings store: each finding = agent, timestamp, stock/topic, claim, value, source link, as-of date.
- Follow-ups go through the orchestrator (e.g. News flags results for a BAM candidate → orchestrator asks Fundamentals).

### 5.3 Data access

See `docs/DATA_SOURCES.md`.

### 5.4 Daily run

1. Scheduled after close (~7 PM IST, once NSE data is published).
2. Refresh data: NSE bhavcopy; Kite if logged in (else skip Kite steps and say so); free feeds.
3. Orchestrator runs BAM Tracker, then other specialists in parallel.
4. Orchestrator links related findings and asks follow-ups.
5. Verifier checks the brief.
6. `snapshot.json` written; artifact dashboard updated. Tokens logged per agent.

Frequency: daily only. Fuller report on review dates (15th and month-end). No hourly snapshot for now.
