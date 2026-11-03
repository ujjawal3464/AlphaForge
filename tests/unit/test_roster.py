"""C7 roster and shared wording (no SDK, no data, no API calls)."""
import pytest

from bam import cli
from bam.agents import bam_tracker, findings, roster, verifier, wording
from bam.agents.roster import AgentSpec, build_specs


def test_one_spec_per_agent_in_roster_order():
    specs = build_specs()
    assert tuple(specs) == findings.AGENTS
    assert all(isinstance(s, AgentSpec) and s.name == a for a, s in specs.items())


def test_only_orchestrator_tracker_and_verifier_are_enabled():
    assert {a for a, s in build_specs().items() if s.enabled} == {"orchestrator", "bam_tracker", "verifier"}


def test_models_per_architecture():
    specs = build_specs()
    assert (roster.OPUS, roster.SONNET, roster.HAIKU) == ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
    assert specs["orchestrator"].model == specs["verifier"].model == roster.OPUS
    assert all(s.model == roster.SONNET for a, s in specs.items() if a not in ("orchestrator", "verifier"))
    assert roster.NEWS_TRIAGE_MODEL == roster.HAIKU


@pytest.mark.parametrize("agent", findings.AGENTS)
def test_every_prompt_states_the_hard_rules_and_ends_with_the_disclaimer(agent):
    p = build_specs()[agent].system_prompt
    assert p.rstrip().endswith(wording.DISCLAIMER)
    low = p.lower()
    assert "kite is read-only" in low and "never place, modify or cancel orders or gtts" in low     # rule 1
    assert "never invent, interpolate or guess a number" in low and "as-of date" in low           # rule 3
    assert "not a licensed financial advisor" in low and "recommendation" in low                   # rule 5
    assert all(w in p for w in wording.BANNED_WORDS)
    assert "you never compute the strategy" in low                                                  # rule 6


def test_tool_lists():
    specs = build_specs()
    t = roster.bam_data_tool
    assert specs["orchestrator"].allowed_tools == (t("list_snapshots"), t("get_bam_status"),
                                                   t("get_snapshot_value"), t("get_findings"))
    assert specs["bam_tracker"].allowed_tools == (t("list_snapshots"), t("get_bam_status"), t("get_snapshot_value"))
    assert specs["verifier"].allowed_tools == (t("get_findings"), t("get_snapshot_value"))
    assert all(s.allowed_tools == () for s in specs.values() if not s.enabled)
    assert t("get_findings") == "mcp__bam-data__get_findings"


def test_extra_tools_are_added_and_checked():
    specs = build_specs({"news": ["mcp__web__search"]})
    assert specs["news"].allowed_tools == ("mcp__web__search",)
    with pytest.raises(ValueError, match="unknown agents"):
        build_specs({"trader": ["x"]})
    with pytest.raises(TypeError):
        build_specs({"news": "mcp__web__search"})


def test_specs_are_frozen():
    s = build_specs()["orchestrator"]
    with pytest.raises(AttributeError):
        s.allowed_tools = ("mcp__kite__place_order",)


def test_one_banned_word_list_shared_by_tracker_and_verifier():
    assert wording.BANNED_WORDS == ("buy", "sell", "recommend", "target price", "should", "accumulate", "exit")
    assert bam_tracker.BANNED_WORDS is wording.BANNED_WORDS
    assert verifier.BANNED_WORDS is wording.BANNED_WORDS
    assert "BANNED_WORDS = (" not in open(bam_tracker.__file__, encoding="utf-8").read()
    assert "BANNED_WORDS = (" not in open(verifier.__file__, encoding="utf-8").read()


def test_disclaimer_matches_the_cli():
    assert wording.DISCLAIMER == cli.DISCLAIMER
