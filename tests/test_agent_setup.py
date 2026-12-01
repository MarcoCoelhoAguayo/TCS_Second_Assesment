import asyncio
import json

from reviewer import config
from reviewer.agent import build_options
from reviewer.tools import ReviewTools


def test_build_options_is_offline_and_denies_unlisted_capabilities(tmp_path, monkeypatch):
    def forbid_secret_read(*args, **kwargs):
        raise AssertionError("Building agent options must not read credentials")

    monkeypatch.setattr(config, "dotenv_values", forbid_secret_read)
    review = ReviewTools(tmp_path, "CLM-SETUP", None, lambda event: None)
    options = build_options(review, env={}, resume="saved-session")
    assert options.tools == []
    assert options.allowed_tools == config.ALLOWED
    assert options.permission_mode == "dontAsk"
    assert options.can_use_tool is None
    assert options.setting_sources == [] and options.strict_mcp_config
    assert options.resume == "saved-session"
    assert options.max_turns > 0 and options.max_budget_usd > 0
    assert not list(tmp_path.iterdir())


def test_option_factories_keep_server_instances_and_read_state_separate(tmp_path):
    first = ReviewTools(tmp_path, "CLM-FIRST", None, lambda event: None)
    second = ReviewTools(tmp_path, "CLM-SECOND", None, lambda event: None)
    first_options, second_options = build_options(first, env={}), build_options(second, env={})
    assert first_options.mcp_servers["review"]["instance"] is not second_options.mcp_servers["review"]["instance"]
    after_tool = first_options.hooks["PostToolUse"][0].hooks[0]
    response = {"content": [{"type": "text", "text": json.dumps({"ok": True})}]}
    asyncio.run(after_tool({
        "tool_name": "mcp__inbox__read_claim",
        "tool_input": {"claim_id": "CLM-FIRST"},
        "tool_response": response,
    }, "call-1", {}))
    assert first.claim_read and not second.claim_read


def test_only_lookup_tools_advertise_read_only_behavior(tmp_path):
    review = ReviewTools(tmp_path, "CLM-HINTS", None, lambda event: None)
    review.build()
    readonly = {name for name, definition in review.definitions.items()
                if getattr(definition.annotations, "read_only_hint", False)}
    assert readonly == {"policy", "employee", "history"}
