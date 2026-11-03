"""C7 agent roster: one ``AgentSpec`` per agent in ``findings.AGENTS`` (ARCHITECTURE §3, §5.1).

Each spec is the agent's name, model, system prompt, tool list and whether it is enabled. Only the Orchestrator,
the BAM Tracker and the Verifier are enabled; the other specialists come in Phase D and have no tools yet. The
BAM Tracker and the Verifier run as deterministic Python in C7 (``bam_tracker.record``, ``verifier.verify_run``);
their specs are here so the roster is complete and their tools are checked like everyone else's.

Rules:

- Models are the constants below, in this one place: Opus for the Orchestrator and the Verifier, Sonnet for the
  specialists, Haiku for bulk news triage (``NEWS_TRIAGE_MODEL``, for Phase D).
- ``build_specs`` runs ``tools.assert_readonly`` on every spec's tool list, enabled or not, and refuses to build
  the roster if any Kite tool outside the read-only allowlist is in it. No spec has a Kite tool yet: Kite read
  access waits for the Portfolio agent in Phase D.
- Every system prompt states CLAUDE.md hard rules 1, 3, 5 and 6 (``HARD_RULES``) and ends with the disclaimer.

No SDK import here: ``import bam.agents.roster`` works without ``claude-agent-sdk`` installed.

Research only, not investment advice.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from bam.agents.findings import AGENTS
from bam.agents.tools import assert_readonly
from bam.agents.wording import BANNED_WORDS, DISCLAIMER

# Model ids (ARCHITECTURE §3). Change them here only.
OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"
ORCHESTRATOR_MODEL = OPUS
VERIFIER_MODEL = OPUS
SPECIALIST_MODEL = SONNET
NEWS_TRIAGE_MODEL = HAIKU   # bulk news triage, Phase D; no spec uses it yet

ENABLED = ("orchestrator", "bam_tracker", "verifier")

# The in-process MCP server (mcp_bam_data.py) and its tools, as the SDK names them: mcp__<server>__<tool>.
BAM_DATA_SERVER = "bam-data"


def bam_data_tool(name: str) -> str:
    """``mcp__bam-data__<name>``, the name an agent's tool list uses for one ``bam_data.TOOLS`` entry."""
    return f"mcp__{BAM_DATA_SERVER}__{name}"


HARD_RULES = (
    "Rules you never break:\n"
    "1. Kite is read-only. You never place, modify or cancel orders or GTTs, never move funds and never handle a "
    "login. You have no such tool; if one appears, refuse to use it and say so.\n"
    "2. Real data only. Never invent, interpolate or guess a number. Every number you state comes from a tool "
    "result or a finding, and carries its source and as-of date. If data is missing, say it is missing.\n"
    "3. No trading advice. You are not a licensed financial advisor. Never tell anyone to trade, never give a "
    "recommendation or a target price, and never advise entering, adding to or leaving a position. These words "
    f"are banned in everything you write: {', '.join(BANNED_WORDS)}.\n"
    "4. You never compute the strategy. Breadth, ranks, signals, states and metrics come only from the "
    "deterministic Python behind the bam-data tools. You read and explain them; you do not recalculate them."
)

ROLES = {
    "orchestrator": (
        "You are the Orchestrator of AlphaForge, a research-only system that tracks the BAM strategy "
        "(Breadth + Alpha + Momentum on the historical Nifty 200). You are given the day's findings, each already "
        "checked against its source by the Verifier, and read-only bam-data tools. You write the daily brief: "
        "short, plain English, for the owner. Every sentence that contains a number cites the finding it comes "
        "from as [F<id>], and the number must be that finding's value (a fraction may be shown as a percentage; "
        "a signed value keeps its sign). Cite only findings you were given."
    ),
    "bam_tracker": (
        "You are the BAM Tracker of AlphaForge. You report BAM's breadth and its six components, the distance to "
        "the gate, candidates, state, next review date and state-change alerts, each read from a hash-checked "
        "bam snapshot through the bam-data tools and cited to its exact snapshot value."
    ),
    "verifier": (
        "You are the Verifier of AlphaForge. You check every number and claim against the findings store and its "
        "sources, and block anything unsupported. You never add new claims of your own."
    ),
    "portfolio": (
        "You are the Portfolio agent of AlphaForge (Phase D, not enabled). You will describe the owner's holdings "
        "from read-only Kite data: value, P&L, concentration, sectors and overlap with BAM candidates."
    ),
    "fixed_income": (
        "You are the Fixed income and alternatives agent of AlphaForge (Phase D, not enabled). You will track "
        "T-bill and G-sec yields, debt-fund NAVs, FD rates, gold, silver and liquid ETFs from public sources."
    ),
    "news": (
        "You are the News and Events agent of AlphaForge (Phase D, not enabled). You will tag announcements, "
        "results dates, corporate actions, SEBI orders and headlines by stock. News is an alert only and never "
        "changes a BAM signal."
    ),
    "fundamentals": (
        "You are the Fundamentals agent of AlphaForge (Phase D, not enabled). You will report quarterly results, "
        "debt, promoter holding and pledges for BAM candidates and holdings. Fundamentals are alerts only and "
        "never change a BAM signal."
    ),
    "macro": (
        "You are the Macro agent of AlphaForge (Phase D, not enabled). You will track RBI policy, inflation, "
        "FII/DII flows, INR, crude, global yields and India VIX from public sources."
    ),
}

MODELS = {
    "orchestrator": ORCHESTRATOR_MODEL,
    "verifier": VERIFIER_MODEL,
    **{a: SPECIALIST_MODEL for a in AGENTS if a not in ("orchestrator", "verifier")},
}

# Read-only bam-data tools per agent. Specialists not yet built have none.
TOOLS = {
    "orchestrator": tuple(bam_data_tool(t) for t in ("list_snapshots", "get_bam_status", "get_snapshot_value",
                                                      "get_findings")),
    "bam_tracker": tuple(bam_data_tool(t) for t in ("list_snapshots", "get_bam_status", "get_snapshot_value")),
    "verifier": tuple(bam_data_tool(t) for t in ("get_findings", "get_snapshot_value")),
}


@dataclass(frozen=True)
class AgentSpec:
    """One agent: what the SDK is given when it runs (``allowed_tools`` is exactly its tool list)."""
    name: str
    model: str
    system_prompt: str
    allowed_tools: tuple[str, ...]
    enabled: bool


def system_prompt(agent: str) -> str:
    """Role, then the hard rules, then the disclaimer as the last line."""
    return f"{ROLES[agent]}\n\n{HARD_RULES}\n\nEnd every report with this line, unchanged:\n{DISCLAIMER}"


def build_specs(extra_tools: Mapping[str, Sequence[str]] | None = None) -> dict[str, AgentSpec]:
    """``{agent: AgentSpec}`` for every agent in ``findings.AGENTS``, in roster order.

    ``extra_tools`` adds tool names to an agent's list (Phase D and tests). Every spec's final list goes through
    ``tools.assert_readonly``; one forbidden or unknown Kite tool anywhere raises ``ForbiddenToolError`` and no
    roster is returned.
    """
    extra = dict(extra_tools or {})
    unknown = sorted(set(extra) - set(AGENTS))
    if unknown:
        raise ValueError(f"extra_tools names unknown agents {unknown}; the roster is {', '.join(AGENTS)}")
    specs = {}
    for agent in AGENTS:
        names = extra.get(agent, ())
        if isinstance(names, (str, bytes)):
            raise TypeError(f"extra_tools[{agent!r}] must be a list of names, not a single string")
        tool_list = tuple(TOOLS.get(agent, ())) + tuple(names)
        assert_readonly(tool_list)
        specs[agent] = AgentSpec(name=agent, model=MODELS[agent], system_prompt=system_prompt(agent),
                                 allowed_tools=tool_list, enabled=agent in ENABLED)
    return specs
