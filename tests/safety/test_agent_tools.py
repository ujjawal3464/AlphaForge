"""C7 safety tests (no data, no API calls): every agent spec is read-only (CLAUDE.md hard rule 1), and the live
SDK client gives an agent exactly its spec's tools and nothing else."""
import asyncio

import pytest

from bam.agents import orchestrator, roster
from bam.agents.roster import build_specs
from bam.agents.tools import KITE_FORBIDDEN, ForbiddenToolError, assert_readonly, normalise_tool_name


def test_every_enabled_spec_passes_assert_readonly():
    enabled = [s for s in build_specs().values() if s.enabled]
    assert len(enabled) == 3
    for s in enabled:
        assert_readonly(s.allowed_tools)


def test_no_spec_contains_a_forbidden_kite_name_in_any_form():
    for s in build_specs().values():
        for t in s.allowed_tools:
            low = t.lower()
            assert normalise_tool_name(t) not in KITE_FORBIDDEN
            assert not any(f in low for f in KITE_FORBIDDEN), (s.name, t)
            assert "kite" not in low, (s.name, t)   # no Kite tool at all until Phase D


@pytest.mark.parametrize("bad", ["mcp__kite__place_order", "mcp__Kite__PLACE_ORDER", "place_order",
                                 "mcp__0f3c9a2e-5b1d-4c7e-9a8b-2d6e1f4a7c90__cancel_order", "mcp__kite__login",
                                 "mcp__kite__place_basket_order"])
@pytest.mark.parametrize("agent", ["orchestrator", "portfolio", "verifier"])
def test_a_spec_given_a_kite_write_tool_fails_to_build(agent, bad):
    with pytest.raises(ForbiddenToolError):
        build_specs({agent: [bad]})


def test_read_only_kite_tool_is_accepted_when_added_on_purpose():
    # Phase D's Portfolio agent: read-only Kite tools pass the check; nothing in C7 adds them.
    assert build_specs({"portfolio": ["mcp__kite__get_holdings"]})["portfolio"].allowed_tools == (
        "mcp__kite__get_holdings",)


def test_sdk_client_gives_exactly_the_spec_tools(monkeypatch, tmp_path):
    """The live client's options, captured from a stand-in for ``claude_agent_sdk.query`` (no API call)."""
    sdk = pytest.importorskip("claude_agent_sdk")
    seen = {}

    async def fake_query(*, prompt, options=None, transport=None):
        seen["prompt"], seen["options"] = prompt, options
        yield sdk.AssistantMessage(content=[sdk.TextBlock(text="draft")], model=options.model)
        yield sdk.ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                                session_id="s", total_cost_usd=0.01, result="Final brief.",
                                usage={"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 0,
                                       "cache_creation_input_tokens": 0})

    monkeypatch.setattr(sdk, "query", fake_query)
    spec = build_specs()["orchestrator"]
    reply = orchestrator.SdkClient(tmp_path).run(spec, "Write the brief.")
    o = seen["options"]
    assert reply.text == "Final brief." and reply.model == roster.OPUS
    assert o.tools == [] and o.allowed_tools == list(spec.allowed_tools)
    assert o.strict_mcp_config is True and o.setting_sources == [] and o.permission_mode == "dontAsk"
    assert list(o.mcp_servers) == [roster.BAM_DATA_SERVER]
    assert {f"mcp__kite__{n}" for n in KITE_FORBIDDEN} <= set(o.disallowed_tools)
    assert o.model == roster.OPUS and o.system_prompt == spec.system_prompt


def test_sdk_client_refuses_a_tampered_spec_before_any_call(monkeypatch, tmp_path):
    sdk = pytest.importorskip("claude_agent_sdk")
    called = []

    async def fake_query(**kw):
        called.append(kw)
        yield None

    monkeypatch.setattr(sdk, "query", fake_query)
    spec = roster.AgentSpec("orchestrator", roster.OPUS, "p", ("mcp__kite__place_order",), True)
    with pytest.raises(ForbiddenToolError):
        orchestrator.SdkClient(tmp_path).run(spec, "x")
    assert called == []


def test_sdk_client_error_result_raises_with_its_usage(monkeypatch, tmp_path):
    sdk = pytest.importorskip("claude_agent_sdk")

    async def fake_query(*, prompt, options=None, transport=None):
        yield sdk.ResultMessage(subtype="error_max_turns", duration_ms=1, duration_api_ms=1, is_error=True,
                                num_turns=8, session_id="s", usage={"input_tokens": 3, "output_tokens": 1,
                                                                    "cache_read_input_tokens": 0,
                                                                    "cache_creation_input_tokens": 0})

    monkeypatch.setattr(sdk, "query", fake_query)
    with pytest.raises(orchestrator.AgentCallError) as e:
        asyncio.run(orchestrator.SdkClient(tmp_path)._run(build_specs()["orchestrator"], "x"))
    assert e.value.result.num_turns == 8
