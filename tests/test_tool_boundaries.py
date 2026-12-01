import asyncio
import json
import shutil

import pytest

from reviewer.models import Claim
from reviewer.hooks import build_hooks
from reviewer.store import ROOT, claim_path, intake, load_claim, read_json
from reviewer.tools import ReviewTools


@pytest.fixture
def configured(tmp_path):
    shutil.copytree(ROOT / "data", tmp_path / "data")
    row = read_json(ROOT / "data/claims.json")[5]
    intake(tmp_path, row, sample=True)
    ctx = ReviewTools(tmp_path, row["id"], None, lambda e: None)
    ctx.build()
    return tmp_path, ctx


def call(ctx, tool, args):
    result = asyncio.run(ctx.definitions[tool].handler(args))
    return result, json.loads(result["content"][0]["text"])


def test_read_and_lookup_prerequisites_and_save_boundary(configured):
    root, ctx = configured
    result, value = call(ctx, "employee", {})
    assert result["is_error"] and "external" in value["error"]
    ctx.claim_read = True
    for name in ("employee", "history"):
        assert not call(ctx, name, {})[0]["is_error"]
    c = load_claim(root, ctx.claim_id)
    payload = {"kind": "ground_transport", "evidence": c.description}
    assert call(ctx, "evaluate", payload)[0]["is_error"]
    call(ctx, "policy", {"query": "EX-200 EX-202 EX-204 EX-205 EX-206"})
    assert not call(ctx, "evaluate", payload)[0]["is_error"]
    saved, value = call(ctx, "save_decision", {})
    assert not saved["is_error"]
    assert value["decision"]["decision"] == "needs_info"
    assert claim_path(root, "outbox", ctx.claim_id).exists()


def test_original_claim_cannot_authorise_amendments(configured):
    root, ctx = configured
    ctx.claim_read = True
    result, value = call(ctx, "update_from_followup", {"receipt": "attached"})
    assert result["is_error"]
    assert "explicit clerk follow-up" in value["error"]
    assert load_claim(root, ctx.claim_id).receipt == "missing"


def test_followup_updates_then_invalidates_old_evaluation(configured):
    root, ctx = configured
    ctx.claim_read = True
    ctx.followup = "The receipt is attached now, please re-review."
    result, _ = call(ctx, "update_from_followup", {"receipt": "attached"})
    assert not result["is_error"]
    assert load_claim(root, ctx.claim_id).receipt == "attached"
    assert ctx.claim_read is False
    assert call(ctx, "save_decision", {})[0]["is_error"]


def test_negated_receipt_declaration_cannot_attach_receipt(configured):
    root, ctx = configured
    ctx.claim_read = True
    ctx.followup = "The receipt is not attached."
    result, _ = call(ctx, "update_from_followup", {"receipt": "attached"})
    assert result["is_error"]
    assert load_claim(root, ctx.claim_id).receipt == "missing"


def test_save_requires_re_evaluation_after_disk_change(configured):
    root, ctx = configured
    ctx.claim_read = True
    call(ctx, "employee", {})
    call(ctx, "history", {})
    call(ctx, "policy", {"query": "EX-200 EX-202 EX-204 EX-205 EX-206"})
    c = load_claim(root, ctx.claim_id)
    call(ctx, "evaluate", {"kind": "ground_transport", "evidence": c.description})
    ctx.followup = "The receipt is attached now."
    call(ctx, "update_from_followup", {"receipt": "attached"})
    ctx.claim_read = True
    assert call(ctx, "save_decision", {})[0]["is_error"]


def test_external_read_hook_unwraps_real_mcp_content(configured):
    root, ctx = configured
    response = {"content": [{"type": "text", "text": json.dumps({"ok": True, "claim": {"id": ctx.claim_id}})}]}
    after_tool = build_hooks(ctx)["PostToolUse"][0].hooks[0]
    asyncio.run(after_tool({"tool_name": "mcp__inbox__read_claim", "tool_input": {"claim_id": ctx.claim_id}, "tool_response": response}, "id", {}))
    assert ctx.claim_read
