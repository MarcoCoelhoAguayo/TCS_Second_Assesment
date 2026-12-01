"""SDK hooks audit tool calls and deny tools outside the expense allow-list.

Like the course's hook examples, these callbacks run outside the model. Each
build binds them to one review so concurrent claims cannot share read state.
"""
import json

from claude_agent_sdk import HookMatcher

from reviewer.config import ALLOWED


def build_hooks(review):
    """Return the event-to-callback mapping accepted by ClaudeAgentOptions."""

    async def before_tool(data, tool_use_id, context):
        name, arguments = data.get("tool_name"), data.get("tool_input", {})
        allowed = name in ALLOWED
        review.event({"event": "tool_start", "tool": name, "input": arguments,
                      "tool_use_id": tool_use_id, "allowed": allowed})
        if not allowed:
            return {"hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": "Only the expense-review MCP tools are allowed.",
            }}
        return {}

    async def after_tool(data, tool_use_id, context):
        name, response = data.get("tool_name"), data.get("tool_response", {})
        response_text = json.dumps(response, default=str)
        if name == "mcp__inbox__read_claim" and data.get("tool_input", {}).get("claim_id") == review.claim_id:
            # The external server checks the id; local tools repeat file validation.
            if '"ok": true' in response_text or '\\"ok\\": true' in response_text:
                review.claim_read = True
        review.event({"event": "tool_finish", "tool": name, "output": response,
                      "error": data.get("error"), "hook_event": data.get("hook_event_name"),
                      "tool_use_id": tool_use_id})
        return {}

    return {
        "PreToolUse": [HookMatcher(hooks=[before_tool])],
        "PostToolUse": [HookMatcher(hooks=[after_tool])],
        "PostToolUseFailure": [HookMatcher(hooks=[after_tool])],
    }
