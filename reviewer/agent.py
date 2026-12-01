"""A resumable Claude Agent SDK loop for one saved expense claim.

build_options assembles the agent, as in the course's triage example. _run sends
one prompt and consumes SDK messages; the model chooses which tool to call next.
"""
import asyncio
import os
import sys
from decimal import Decimal
from pathlib import Path

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    SystemMessage,
    TextBlock,
)
from filelock import FileLock

from reviewer.config import (
    ALLOWED,
    MAX_BUDGET_USD,
    MAX_TURNS,
    MODEL,
    ROOT,
    TIMEOUT_SECONDS,
    api_key,
)
from reviewer.engine import safe_assistant_text
from reviewer.hooks import build_hooks
from reviewer.prompts import SYSTEM_PROMPT, review_prompt
from reviewer.store import claim_path, load_claim, now, read_json, session, write_json
from reviewer.tools import ReviewTools


def build_options(
    review: ReviewTools,
    *,
    env: dict[str, str],
    resume: str | None = None,
) -> ClaudeAgentOptions:
    """Assemble MCP servers, permissions, hooks and bounds in one visible place."""
    return ClaudeAgentOptions(
        model=MODEL,
        system_prompt=SYSTEM_PROMPT,
        # Availability: the agent has no built-in shell or filesystem tools.
        tools=[],
        # Permission: these exact MCP tools run; unmatched tools are denied.
        allowed_tools=ALLOWED,
        permission_mode="dontAsk",
        disallowed_tools=[
            "Bash", "Read", "Write", "Edit", "Glob", "Grep",
            "WebFetch", "WebSearch", "Agent", "Skill",
        ],
        setting_sources=[],
        skills=[],
        strict_mcp_config=True,
        mcp_servers={
            "review": review.build(),  # In-process: policy, records and decision tools.
            "inbox": {                # External: assigned file, via stdio only.
                "type": "stdio",
                "command": sys.executable,
                "args": [
                    "-m", f"{__package__}.claim_store_mcp",
                    "--root", str(review.root), "--claim-id", review.claim_id,
                ],
                "env": {"PYTHONPATH": str(ROOT)},
            },
        },
        hooks=build_hooks(review),  # Hooks still inspect every auto-approved call.
        max_turns=MAX_TURNS,
        max_budget_usd=MAX_BUDGET_USD,
        cwd=str(review.root),
        env=env,
        resume=resume,
        thinking={"type": "disabled"},
    )


def normalise_run_costs(runs):
    """The SDK reports cumulative session cost, including across resumed processes."""
    previous = {}
    for run in runs:
        if run.get("cost_usd") is None:
            continue
        sid = run.get("session_id")
        total = Decimal(str(run.get("session_total_cost_usd", run["cost_usd"])))
        if "session_total_cost_usd" not in run:
            run["cost_usd"] = float(max(Decimal(0), total - previous.get(sid, Decimal(0))))
            run["session_total_cost_usd"] = float(total)
        previous[sid] = max(total, previous.get(sid, Decimal(0)))
    return runs


async def _run(root: Path, claim_id: str, followup: str | None, emit):
    key = api_key(root)
    if not key:
        raise ValueError("Set ANTHROPIC_API_KEY in .env before running a live review.")
    claim = load_claim(root, claim_id)
    state = session(root, claim_id)
    normalise_run_costs(state["runs"])
    if followup and not state["session_id"]:
        raise ValueError("Review this claim before asking a follow-up.")
    if followup and not followup.strip():
        raise ValueError("Enter a follow-up question.")
    ctx = ReviewTools(root, claim_id, followup, emit)
    config_dir = root / ".runtime/claude"
    config_dir.mkdir(parents=True, exist_ok=True)
    env = {"ANTHROPIC_API_KEY": key, "CLAUDE_CONFIG_DIR": str(config_dir),
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
           "ENABLE_TOOL_SEARCH": "false"}
    # Isolated configuration prevents silently using the user's subscription credentials/settings.
    if os.name == "nt" and not os.environ.get("CLAUDE_CODE_GIT_BASH_PATH"):
        bash = Path("C:/Program Files/Git/bin/bash.exe")
        if bash.exists():
            env["CLAUDE_CODE_GIT_BASH_PATH"] = str(bash)

    options = build_options(ctx, env=env, resume=state["session_id"] if followup else None)
    prompt = review_prompt(claim_id, followup)
    result, fragments, api_error = None, [], None
    state["messages"].append({"role": "user", "content": followup or f"Review {claim_id}", "at": now()})
    write_json(claim_path(root, "sessions", claim_id), state)
    ctx.event({"event": "run_start", "resumed": bool(followup), "session_id": options.resume, "model": MODEL})
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            async with ClaudeSDKClient(options=options) as client:
                await client.query(prompt)
                async for message in client.receive_response():
                    if isinstance(message, SystemMessage) and message.subtype == "init":
                        state["session_id"] = message.data["session_id"]
                        write_json(claim_path(root, "sessions", claim_id), state)
                        ctx.event({"event": "session", "session_id": state["session_id"]})
                        for server in message.data.get("mcp_servers", []):
                            if server.get("status") != "connected":
                                raise RuntimeError(f"MCP server {server.get('name')} is unavailable")
                    elif isinstance(message, AssistantMessage):
                        if message.error:
                            api_error = message.error
                            ctx.event({"event": "api_error", "category": api_error})
                        response_text = [block.text for block in message.content if isinstance(block, TextBlock)]
                        if response_text:
                            fragments = response_text
                    elif isinstance(message, ResultMessage):
                        result = message
    except BaseException as exc:
        # Never log raw transport exceptions: they may include credentials or subprocess environment.
        ctx.event({"event": "run_failed", "error_type": type(exc).__name__})
        state["runs"].append({"at": now(), "status": "failed", "error_type": type(exc).__name__})
        write_json(claim_path(root, "sessions", claim_id), state)
        raise RuntimeError(f"Live review failed ({type(exc).__name__}). No success was assumed. Check network, API access and the audit trace; retry this claim.") from None
    if result:
        state["session_id"] = result.session_id
    status = "success" if result and not api_error and not result.is_error and result.subtype == "success" and result.usage.get("output_tokens", 0) > 0 else "incomplete"
    if not followup and not ctx.saved or (ctx.evaluation and not ctx.saved):
        status = "incomplete"
    run = {"at": now(), "status": status, "session_id": state["session_id"],
           "model": MODEL, "cost_usd": result.total_cost_usd if result else None,
           "turns": result.num_turns if result else None, "result_subtype": result.subtype if result else "missing_result",
           "usage": result.usage if result else {}, "api_error": api_error}
    state["runs"].append(run)
    normalise_run_costs(state["runs"])
    text = safe_assistant_text("\n\n".join(fragments), claim.employee, read_json(root / "data/employees.json"))
    if status != "success":
        text = "Review incomplete. The agent stopped before completing the required steps. See the audit trace and retry."
    state["messages"].append({"role": "assistant", "content": text, "at": now()})
    write_json(claim_path(root, "sessions", claim_id), state)
    ctx.event({"event": "run_finish", **run})
    if status != "success":
        reason = api_error or run["result_subtype"]
        raise RuntimeError(f"Agent review incomplete ({reason}); no completed review is claimed. Check API access, credits, network and the audit trace.")
    return {"answer": text, "run": run, "decision": read_json(claim_path(root, "outbox", claim_id))}


def run_review(claim_id: str, followup: str | None = None, *, root=ROOT, emit=lambda event: None):
    root = Path(root).resolve()
    lock = claim_path(root, "sessions", claim_id, ".run.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    # One conversation per claim, serialised across CLI and Streamlit processes.
    with FileLock(str(lock), timeout=0):
        return asyncio.run(_run(root, claim_id, followup, emit))
