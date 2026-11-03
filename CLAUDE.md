# CLAUDE.md — AlphaForge (BAM research and tracking system)

Read this file fully before any task, then the `docs/` file the task needs. Created 3 Nov 2026 from the earlier research in `D:\Zerodha connect\bam-project` (the "legacy" project); long sections were moved to `docs/` the same day.

## 1. Who and what

- **Owner:** Ujjawal Agarwal. Communicates in plain English; wants clear tables with caveats, real data, no generic explanations.
- **Goal 1, research engine:** a reproducible, bias-free backtest of the **BAM strategy** (Breadth + Alpha + Momentum on the historical Nifty 200) and of where to park capital while BAM holds no stocks.
- **Goal 2, tracking system:** a team of read-only Claude agents, led by an orchestrator, that watches BAM, the owner's Kite holdings, fundamentals, news, fixed-income alternatives and macro factors, and publishes a daily snapshot to a claude.ai artifact dashboard.
- This is **research and monitoring only**. Nothing in this project places orders or gives buy/sell advice.

## 2. Hard rules (never break)

1. **Kite is read-only.** Never place, modify or cancel orders or GTTs; never move funds. Agents get only `get_*` and `search_instruments` Kite tools; order and GTT tools are blocked in code and tested.
2. **No survivorship bias.** Every universe is as it stood on each signal date. Today's index or F&O lists are never used in a backtest.
3. **Real data only.** Never invent, interpolate or guess numbers. Gaps are flagged and disclosed. No trade fills on carried-forward prices. Every agent claim carries a source and as-of date.
4. **BAM rules are frozen** (`docs/STRATEGY_RULES.md` §1). Change them only when the owner explicitly asks for a re-test. No hindsight choices (e.g. picking each interval's best parking asset).
5. **No buy/sell recommendations.** Claude is not a licensed financial advisor. Every output carries a research-only disclaimer and its caveats.
6. **LLMs never compute the strategy.** Signals, ledgers and metrics come from deterministic Python. Agents call that code and interpret it.
7. **Fundamentals and news are alerts only.** They never alter BAM signals. Turning them into filters requires point-in-time data and a backtest first.
8. **Pre-tax only.** No personal income-tax modelling.
9. **Secrets and private data stay out of Git and docs:** Kite tokens, callback URLs, `config*.toml`, and the owner's holdings data.
10. **Protect the baseline.** A refactor may not change a protected number (`docs/STRATEGY_RULES.md` §3) without an explained reason recorded in `docs/HANDOFF.md`.

## 3. Where things are

| Doc | Contents |
|---|---|
| `docs/STRATEGY_RULES.md` | Frozen BAM spec and parking rules, lessons learned, protected baseline numbers, known limitations |
| `docs/FROZEN_RESEARCH_RULES.md` | Legacy frozen-rules text, unchanged copy |
| `docs/ARCHITECTURE.md` | Layers, folder layout, technology, result formats, agent roster, communication, daily run |
| `docs/DATA_SOURCES.md` | MCP/free-source policy; legacy → AlphaForge location map |
| `docs/DATA_MANIFEST.md` | Every file copied from legacy, with size and SHA-256 |
| `docs/TASKS.md` | Phases A–G and the current task list |
| `docs/DECISIONS.md` | Decisions log |
| `docs/HANDOFF.md` | Per-task log: what changed, what was checked, what remains |
| `docs/legacy/` | Legacy status history (`BAM_PROJECT_HANDOFF.md`, `REBUILD_STATUS.md`) |
| `legacy_ref/` | Legacy scripts, unchanged, for comparison only |
| `tests/golden/` | Legacy golden outputs the engine must reproduce |
| `data/raw/legacy/` | Legacy key data and raw NSE archives (not in Git; immutable) |

The legacy folder is a read-only backup. Never edit it, and no task may depend on files that exist only there.

## 4. How to work here

- One small task at a time from `docs/TASKS.md`, with acceptance checks. End each task with a Git commit and a `docs/HANDOFF.md` entry: what changed, what was checked, what remains.
- State assumptions explicitly. Ask when a rule is ambiguous rather than guessing.
- Never overwrite legacy files, `data/raw/` or earlier run outputs; write new runs to new folders.
- Verify Kite login before any Kite download (sessions expire ~6 AM IST); prefer saved data and NSE public files.
- Every report or snapshot ends with: "Research only, not investment advice. Past results don't predict future returns."
