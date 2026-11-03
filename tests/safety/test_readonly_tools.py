"""C1 safety tests (no data): agents get only read-only Kite tools (CLAUDE.md hard rule 1)."""
import pytest

from bam.agents import tools
from bam.agents.tools import (KITE_ALLOWED, KITE_FORBIDDEN, ForbiddenToolError, assert_readonly,
                              filter_agent_tools, kite_tool_allowed, normalise_tool_name)

# The C1 spec (docs/CLOUD_TASKS.md), written out here so a change to tools.py cannot silently move the lists.
SPEC_ALLOWED = {"get_historical_data", "get_holdings", "get_ltp", "get_margins", "get_mf_holdings", "get_ohlc",
                "get_order_history", "get_order_trades", "get_orders", "get_positions", "get_profile",
                "get_quotes", "get_trades", "get_gtts", "search_instruments"}
SPEC_FORBIDDEN = {"place_order", "modify_order", "cancel_order", "place_gtt_order", "modify_gtt_order",
                  "delete_gtt_order", "login"}

# Prefixes seen or plausible for a mounted Kite MCP: named server, opaque UUID, mixed-case, underscored.
PREFIXES = ["", "mcp__kite__", "mcp__Kite__", "mcp__KITE__", "mcp__0f3c9a2e-5b1d-4c7e-9a8b-2d6e1f4a7c90__",
            "mcp__zerodha_kite__", "mcp__claude_ai_Kite__"]

# Read-only exceptions to the risky-word guard, listed explicitly.
READONLY_EXCEPTIONS = {"get_orders", "get_order_history", "get_order_trades", "get_gtts"}
GUARD_WORDS = ("order", "gtt", "fund", "withdraw", "transfer")

UNKNOWN_GET_LIKE = ["get_order_and_place", "get_ltp_and_place_order", "get_orders_v2", "get_holding",
                    "get_funds", "get_ltps", "get_", "get", "getltp", "get_ltp ", "get_ltp_",
                    "get_place_order", "get_withdraw", "get_transfer_funds", "search_instruments_and_buy",
                    "get_gtt_and_delete", "get_login_url", "get_access_token", "get_session"]


def _cases(name):
    return {name, name.upper(), name.title(), name.swapcase(), name[:1].upper() + name[1:]}


def test_lists_match_spec_and_are_disjoint():
    assert set(KITE_ALLOWED) == SPEC_ALLOWED
    assert set(KITE_FORBIDDEN) == SPEC_FORBIDDEN
    assert not KITE_ALLOWED & KITE_FORBIDDEN
    assert tools.KITE_KNOWN == SPEC_ALLOWED | SPEC_FORBIDDEN
    assert isinstance(KITE_ALLOWED, frozenset) and isinstance(KITE_FORBIDDEN, frozenset)  # not mutable at run time


@pytest.mark.parametrize("prefix", PREFIXES)
@pytest.mark.parametrize("name", sorted(SPEC_FORBIDDEN))
def test_forbidden_refused_bare_prefixed_and_any_case(name, prefix):
    for variant in _cases(name):
        full = prefix + variant
        assert not kite_tool_allowed(full), full
        assert tools.is_kite_tool(full), full
        with pytest.raises(ForbiddenToolError):
            filter_agent_tools([full], agent="Portfolio")
        with pytest.raises(ForbiddenToolError):
            assert_readonly([full])


@pytest.mark.parametrize("prefix", PREFIXES)
@pytest.mark.parametrize("name", sorted(SPEC_ALLOWED))
def test_allowed_accepted_bare_prefixed_and_any_case(name, prefix):
    for variant in _cases(name):
        full = prefix + variant
        assert kite_tool_allowed(full), full
        assert normalise_tool_name(full) == name
    assert filter_agent_tools([prefix + name], agent="Portfolio") == [prefix + name]
    assert_readonly([prefix + name])


@pytest.mark.parametrize("prefix", PREFIXES)
@pytest.mark.parametrize("name", UNKNOWN_GET_LIKE)
def test_unknown_get_like_names_refused(name, prefix):
    assert not kite_tool_allowed(prefix + name)


@pytest.mark.parametrize("name", ["mcp__kite__get_order_and_place", "mcp__kite__get_holding",
                                  "mcp__kite__get_funds", "mcp__kite__new_tool", "mcp__kite__get_session",
                                  "get_order_and_place", "mcp__0f3c9a2e-uuid__get_order_and_place",
                                  "mcp__0f3c9a2e-uuid__place_basket_order", "mcp__other__cancel_gtt",
                                  "mcp__other__withdraw_funds", "mcp__other__transfer", "mcp__other__login_user"])
def test_unknown_kite_tools_raise_in_filter(name):
    """Deny by default: a new or unknown Kite tool, or a trading-looking name on any server, is refused."""
    with pytest.raises(ForbiddenToolError):
        filter_agent_tools([name], agent="BAM Tracker")


def test_no_prefix_matching():
    assert not kite_tool_allowed("get_order_and_place")
    assert not kite_tool_allowed("get_ltpx")
    assert not kite_tool_allowed("xget_ltp")
    assert not kite_tool_allowed("search_instruments_v2")


def test_only_one_mcp_prefix_is_stripped():
    assert normalise_tool_name("mcp__kite__get_ltp") == "get_ltp"
    assert normalise_tool_name("mcp__kite__mcp__kite__get_ltp") == "mcp__kite__get_ltp"
    assert not kite_tool_allowed("mcp__kite__mcp__kite__get_ltp")
    assert not kite_tool_allowed("mcp____get_ltp")  # empty server segment: not a valid prefix


@pytest.mark.parametrize("bad", [None, 0, b"get_ltp", ["get_ltp"], "", "   ", "mcp__kite__"])
def test_junk_names_refused(bad):
    assert not kite_tool_allowed(bad)


def test_filter_raises_on_one_forbidden_among_many():
    names = ["mcp__kite__get_ltp", "mcp__kite__get_holdings", "WebSearch", "mcp__kite__place_order",
             "mcp__bam-data__get_bam_status"]
    with pytest.raises(ForbiddenToolError) as e:
        filter_agent_tools(names, agent="Portfolio")
    msg = str(e.value)
    assert "mcp__kite__place_order" in msg and "Portfolio" in msg
    assert "get_holdings'" not in msg.split("(allowed")[0]  # only the offending tool is named as refused


def test_filter_names_every_offending_tool():
    names = ["mcp__kite__get_ltp", "mcp__kite__login", "mcp__kite__delete_gtt_order", "mcp__kite__get_brand_new"]
    with pytest.raises(ForbiddenToolError) as e:
        filter_agent_tools(names, agent="Orchestrator")
    for n in names[1:]:
        assert n in str(e.value)


def test_filter_passes_non_kite_tools_unchanged_and_keeps_order():
    names = ["WebSearch", "mcp__kite__get_ltp", "Read", "mcp__bam-data__get_fund_nav",
             "mcp__bam-data__get_bam_status", "get_quotes", "mcp__github__get_file_contents"]
    assert filter_agent_tools(names, agent="Fixed income & alternatives") == names
    assert filter_agent_tools([], agent="Verifier") == []
    assert filter_agent_tools(iter(names), agent="Verifier") == names  # any iterable


def test_filter_rejects_a_bare_string_and_non_strings():
    with pytest.raises(TypeError):
        filter_agent_tools("mcp__kite__place_order", agent="Portfolio")
    with pytest.raises(TypeError):
        filter_agent_tools(["get_ltp", None], agent="Portfolio")
    with pytest.raises(TypeError):
        assert_readonly("get_ltp")


def test_forbidden_error_is_a_permission_error():
    assert issubclass(ForbiddenToolError, PermissionError)


def test_assert_readonly_returns_none_on_clean_list():
    assert assert_readonly(["mcp__kite__" + n for n in sorted(SPEC_ALLOWED)] + ["WebSearch"]) is None


def test_guard_no_write_words_in_allowlist():
    """Fails if anyone adds an order, GTT, funds, withdraw or transfer tool to KITE_ALLOWED. The four read-only
    names below are the only exceptions, and they are listed explicitly."""
    risky = {n for n in KITE_ALLOWED if any(w in n for w in GUARD_WORDS)}
    assert risky == READONLY_EXCEPTIONS
    assert READONLY_EXCEPTIONS <= KITE_ALLOWED
    for n in KITE_ALLOWED:
        assert n.startswith("get_") or n == "search_instruments", n
        assert "login" not in n and "token" not in n, n


def test_guard_trips_on_a_planted_write_tool(monkeypatch):
    """The guard above really fails when a write tool is added (checked by planting one)."""
    monkeypatch.setattr(tools, "KITE_ALLOWED", KITE_ALLOWED | {"get_funds_transfer"})
    risky = {n for n in tools.KITE_ALLOWED if any(w in n for w in GUARD_WORDS)}
    assert risky != READONLY_EXCEPTIONS
