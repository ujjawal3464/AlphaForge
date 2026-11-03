"""C1 read-only Kite tool allowlist (CLAUDE.md hard rule 1).

Agents get only the read-only Kite tools: ``get_*`` and ``search_instruments``. Order, GTT and login tools
are blocked here, in code, and ``tests/safety/test_readonly_tools.py`` tests that. Nothing in this module
calls Kite; it only decides which tool names an agent may be given.

Rules:

1. Names are normalised before any check: lower-cased, and one MCP prefix
   ``mcp__<server>__`` stripped (``mcp__kite__get_ltp`` and ``mcp__<uuid>__place_order`` become
   ``get_ltp`` and ``place_order``). Whitespace is not stripped, so ``"get_ltp "`` is unknown and refused.
2. Deny by default. A Kite tool is allowed only if its bare name is exactly in ``KITE_ALLOWED``. Unknown
   names, including any new Kite tool, are refused. There is no prefix matching: ``get_order_and_place`` is
   refused even though it starts with ``get_``.
3. ``KITE_FORBIDDEN`` lists the known write tools plus ``login``: the owner logs in themself, and agents
   never handle credentials.

Which names count as Kite tools (``is_kite_tool``): the MCP server segment contains ``kite``; or the bare
name is a known Kite name (``KITE_ALLOWED`` or ``KITE_FORBIDDEN``), which catches Kite mounted under an
opaque server id such as a UUID; or the bare name contains a trading word (``RISKY_WORDS``), so an unknown
``place_basket_order`` on an unnamed server is refused rather than passed through. Every other tool (web
search, the ``bam-data`` MCP, file tools) is outside this module's scope and passes through unchanged.
Research only, not investment advice.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

# Read-only Kite tools an agent may be given. Exactly these, nothing matched by prefix.
KITE_ALLOWED = frozenset({
    "get_historical_data", "get_holdings", "get_ltp", "get_margins", "get_mf_holdings", "get_ohlc",
    "get_order_history", "get_order_trades", "get_orders", "get_positions", "get_profile", "get_quotes",
    "get_trades", "get_gtts", "search_instruments",
})

# Known Kite tools that write (orders, GTTs) or handle credentials (login). Never given to an agent.
KITE_FORBIDDEN = frozenset({
    "place_order", "modify_order", "cancel_order", "place_gtt_order", "modify_gtt_order", "delete_gtt_order",
    "login",
})

KITE_KNOWN = KITE_ALLOWED | KITE_FORBIDDEN

# A bare name containing one of these on an unidentified server is treated as a Kite tool (and so refused
# unless allowed). "fund" is left out on purpose: the bam-data MCP's get_fund_nav (docs/DATA_SOURCES.md
# section 1) is a non-Kite read tool and must pass through.
RISKY_WORDS = ("order", "gtt", "withdraw", "transfer", "login")

_MCP_PREFIX = re.compile(r"^mcp__(?P<server>[^_]+(?:_[^_]+)*?)__(?P<tool>.+)$")


class ForbiddenToolError(PermissionError):
    """An agent was given a Kite tool that is not in ``KITE_ALLOWED`` (forbidden or unknown)."""


def _split(name: str) -> tuple[str | None, str]:
    """(server, bare tool name), both normalised. ``server`` is None for a name without an MCP prefix."""
    n = name.lower()
    m = _MCP_PREFIX.match(n)
    if m is None:
        return None, n
    return m.group("server"), m.group("tool")


def normalise_tool_name(name: str) -> str:
    """Bare, lower-case tool name: ``mcp__kite__GET_LTP`` -> ``get_ltp``. Strips one MCP prefix only."""
    if not isinstance(name, str):
        raise TypeError(f"tool name must be a string, got {type(name).__name__}")
    return _split(name)[1]


def is_kite_tool(name: str) -> bool:
    """True if ``name`` is, or may be, a Kite tool (see the module docstring)."""
    if not isinstance(name, str):
        raise TypeError(f"tool name must be a string, got {type(name).__name__}")
    server, tool = _split(name)
    if server is not None and "kite" in server:
        return True
    return tool in KITE_KNOWN or any(w in tool for w in RISKY_WORDS)


def kite_tool_allowed(name: str) -> bool:
    """True only if the normalised name is exactly in ``KITE_ALLOWED``. Anything else, including a non-string,
    an empty name or an unknown tool, is refused."""
    if not isinstance(name, str):
        return False
    return _split(name)[1] in KITE_ALLOWED


def _check_list(tool_names: Iterable[str]) -> list[str]:
    if isinstance(tool_names, (str, bytes)):  # a bare string would be iterated letter by letter
        raise TypeError("tool_names must be a list of names, not a single string")
    names = list(tool_names)
    bad = [n for n in names if not isinstance(n, str)]
    if bad:
        raise TypeError(f"tool names must be strings, got {bad!r}")
    return names


def filter_agent_tools(tool_names: Iterable[str], agent: str) -> list[str]:
    """The tools ``agent`` may be given, in the order requested and with the names as given.

    Kite tools (``is_kite_tool``) are kept only if ``kite_tool_allowed``. If any requested Kite tool is
    forbidden or unknown, nothing is returned: ``ForbiddenToolError`` is raised naming every such tool.

    Non-Kite tools are not this function's concern: they are passed through unchanged, without any check.
    """
    names = _check_list(tool_names)
    refused = [n for n in names if is_kite_tool(n) and not kite_tool_allowed(n)]
    if refused:
        raise ForbiddenToolError(f"agent {agent!r} requested Kite tools outside the read-only allowlist: "
                                 f"{refused} (allowed: {sorted(KITE_ALLOWED)})")
    return names


def assert_readonly(tool_names: Iterable[str]) -> None:
    """Agent start-up check: raise ``ForbiddenToolError`` unless every Kite tool in the agent's actual tool
    list is in ``KITE_ALLOWED``. Call it with the tool list the agent really received, not the one requested."""
    filter_agent_tools(tool_names, agent="<start-up check>")
