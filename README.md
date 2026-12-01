# Expense Desk

Streamlit expense-review assistant. It recommends decisions and drafts messages; a human makes the final decision.

## Quick review (no API key needed)

1. Use the requirement-to-evidence table below to locate each implementation.
2. Inspect the [ten sample results](results/summary.json). Each claim's JSON includes the decision and employee draft; its `.review.json` includes source facts and the ordered checks applied.
3. Read the [restart transcript](evidence/session-restart.txt), [decision-update transcript](evidence/receipt-update-restart.txt), and [MCP tool trace](evidence/CLM-3002-tool-trace.jsonl).
4. Check the included results using Python alone:

   ```powershell
   python scripts/score_results.py
   ```

Expected: `10/10 sample decisions match the documented interpretation`. This is a self-check against the policy interpretations below, not an instructor answer key. The [recorded validation](evidence/local-validation.txt) also includes tests from a submission-only checkout.

## Start the project

Requires Python 3.12+, an Anthropic API key with API credits, and internet access. Windows also requires [Git for Windows](https://git-scm.com/downloads/win) for Git Bash.

Run from the project root in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Set `ANTHROPIC_API_KEY` in `.env`, then start the app:

```powershell
.venv\Scripts\python -m streamlit run streamlit_app.py
```

Open the URL printed in the terminal. Submit a claim and select **Review claim**. Sample claims can be imported from the sidebar. On macOS/Linux, use `.venv/bin/python` instead of `.venv\Scripts\python`.

## Assessment elements

Flow: Streamlit -> Claude Agent SDK -> MCP tools -> Python policy checks -> saved recommendation.

| Requirement / deliverable | Implementation | Verification |
| --- | --- | --- |
| Assessment brief | [problem-statement.md](problem-statement.md) | Defines R1-R6 and deliverables |
| R1: Intake and persistent files | [UI](reviewer/ui.py), [store](reviewer/store.py); runtime `inbox/` | [UI intake/restart test](tests/test_ui.py) |
| R2: Agent loop and saved decisions | [agent](reviewer/agent.py), [prompts](reviewer/prompts.py), [tools](reviewer/tools.py); runtime `outbox/` | [Actual tool calls](evidence/CLM-3002-tool-trace.jsonl), [saved decision](results/CLM-3002.json) |
| R3: Persistent follow-ups and updates | [agent resume](reviewer/agent.py); runtime `sessions/` and `.runtime/claude/` | [Restart transcript](evidence/session-restart.txt), [saved decision change after restart](evidence/receipt-update-restart.txt) |
| R4: Both MCP server types | [Six in-process tools](reviewer/tools.py), [external stdio server](reviewer/claim_store_mcp.py) | [Trace using both servers](evidence/CLM-3002-tool-trace.jsonl), [stdio integration test](tests/test_policy.py) |
| R5: Guardrails | [Hooks](reviewer/hooks.py), [settings and allow-list](reviewer/config.py), [tool boundaries](reviewer/tools.py); runtime `logs/` | [Boundary tests](tests/test_tool_boundaries.py), [hostile claim rejected](results/CLM-3008.json) |
| R6: Policy compliance | [Ordered checks, Decimal math and draft templates](reviewer/engine.py); [policy/data](data/) | [Policy tests](tests/test_policy.py), [per-claim facts and check sequences](results/) |
| Ten live sample results | [Decisions and employee drafts](results/) | [Summary](results/summary.json), [result checker](scripts/score_results.py) |
| Evidence and reflection | [Evidence guide](evidence/README.md), [reflection](reflection.md) | [Recorded validation](evidence/local-validation.txt) |

## Design and policy notes

- The agent chooses tool calls and extracts facts; Python enforces policy order, Decimal arithmetic and controlled employee drafts to avoid model arithmetic and unsafe wording.
- Tools are scoped to one claim and its employee. Native SDK session resume preserves tool context after restart. Runs are bounded to 18 turns, a $0.75 SDK estimated budget and 240 seconds.
- Model: `claude-haiku-4-5-20251001`, set with the run limits in [reviewer/config.py](reviewer/config.py). Typical measured fresh review: about $0.03; summary costs include repeat runs and follow-ups.

### Connection to the course examples

The organization follows the professor's `07_Claude_Agent_SDK/Final_triage_app`:

```text
reviewer/
  config.py           # Paths, model, limits and tool allow-list
  agent.py            # build_options and the resumable SDK loop
  hooks.py            # Tool-call audit and permission guard
  tools.py            # @tool handlers and in-process MCP server
  store.py            # Claim files, decisions and session records
  claim_store_mcp.py  # External stdio MCP server (ticket_store_mcp counterpart)
  ui.py               # Sidebar, intake, result and chat views; main()
  prompts.py          # Named system and per-claim prompts
  engine.py           # Expense-specific policy checks and Decimal calculations
  models.py           # Validated claim and extracted-fact schemas
  cli.py              # Sample import, batch review and follow-ups
streamlit_app.py      # Thin launcher for reviewer.ui.main
```

Runtime files remain in the existing local `inbox/`, `outbox/`, `sessions/` and `logs/` folders so the saved claims and session history continue to work.

| Course lesson | Application |
| --- | --- |
| 03: Options, tools and permissions | `build_options`: `tools=[]`, an explicit allow-list, `dontAsk` and bounded runs. |
| 05: Custom tools and MCP | `@tool` descriptions and schemas, recoverable errors, read-only lookup annotations, and both MCP transports. |
| 06: Sessions and streaming | `ClaudeSDKClient`, streamed tool progress and saved session ids passed to `resume`. |
| 07: Hooks and guardrails | Pre/Post tool hooks in `hooks.py`; policy and save validation in ordinary Python. |
| 09-10: Cost, evaluation and triage | Run costs/status, offline tool tests, sample-result checks and one claim per conversation. |

This assessment uses the SDK directly. The wider course also covers LangChain, LangGraph, embedding-based RAG and fine-tuning; those are not dependencies of this app. Policy lookup is keyword/article retrieval over the supplied Markdown files, not vector search. The full policy is retrieved through tools, as this assessment requires.

Interpretations: EX-204's under-$25 receipt exemption applies to ground transport; equipment, hotels and parking retain their specific receipt rules. Meal alcohol itemisation is required when alcohol was purchased, not merely because a claim is silent about alcohol. Economy flights do not need a duration to determine eligibility; business-class flights do. CLM-3010's five-day trip is treated as five full per-diem days with an overnight stay. Hotel caps apply per night; equipment thresholds and pre-approval coverage use the same-vendor/day total. Employee spend remains the supplied snapshot for each claim. Software/procurement exclusions are applied at the category stage after earlier EX-200 checks. Escalations keep a scalar `escalate_to` and add `escalation_reason`.

## Reproduce the checks

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q
```

The latest [scenario report](evidence/scenario-validation.txt) records 126 passing local tests and ten live sample reviews run individually. The [policy scenarios](tests/fixtures/policy_scenarios.json) include receipt, deadline, FX, approval, cap and prohibited-item boundaries. To repeat the live tests (uses API credits): `.venv\Scripts\python scripts/check_scenarios.py --live --suite samples`.

For a live restart check, import the samples, review CLM-3002, ask why its amount was reduced, stop the app with Ctrl+C, restart it, reopen that claim and ask for its original amount and alcohol deduction. The [evidence guide](evidence/README.md) also provides CLI reproduction commands.

Live reviews require your own API key. Runtime folders are created locally and excluded from Git, along with `.env`; the original recorded sessions are not shipped. Receipt status is a clerk declaration, not receipt-image analysis.
