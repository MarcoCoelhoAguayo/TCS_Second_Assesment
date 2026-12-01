# Expense Desk

A local Streamlit workspace for reviewing expense claims against EX-200–EX-206. Recommendations and employee drafts always require a human reviewer. The application cannot send messages or make payments.

## Install and run

Use Python 3.12 or newer. On Windows, install [Git for Windows](https://git-scm.com/downloads/win) (Claude's runtime needs Git Bash). The Claude Agent SDK includes its Claude runtime; a separate Claude installation is unnecessary.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env  # only on a clean checkout; preserve an existing .env
```

Put your Anthropic API key in `.env`:

```dotenv
ANTHROPIC_API_KEY=your-value-here
```

This is the only required configuration key. Use an account with API credits and access to `claude-haiku-4-5-20251001`. The application deliberately isolates Claude configuration from a separately signed-in subscription account. Network access to the Anthropic API is required for reviews and follow-ups. Keep `.env` private; Git ignores it.

The completed live sample reviews are in `results/`; all ten match the documented policy interpretation. Actual restart transcripts and tool traces are in `evidence/`. Fresh reviews in this development run had a median estimated cost of about **$0.031 USD** (range **$0.022–$0.044**); short explanation follow-ups were about $0.002–$0.006. Costs vary with tool retries and context. The SDK reports cumulative session cost; the app records both that raw total and the incremental cost of each resumed request. Per-claim summary totals include repeat reviews and evidence runs.

```powershell
.venv\Scripts\python -m streamlit run streamlit_app.py
```

Open the local URL printed by Streamlit. Submit a claim, select **Review claim**, inspect its recommendation and draft, and use **Discuss this claim** for follow-ups. A receipt's status is a clerk declaration: this assessment implementation does not read receipt images. For meals include diners, names/guest organisation, business purpose and alcohol details. For hotels include city and each nightly charge. Missing facts produce `needs_info`.

Start the app from a regular terminal with outbound HTTPS access. If a review reports `ECONNREFUSED`, check access to `https://api.anthropic.com` from that terminal and configure any required company proxy before starting the app. Changing the model does not resolve a blocked connection.

On macOS/Linux replace `.venv\Scripts\python` with `.venv/bin/python`. Run all commands from this repository's root. The app and CLI use the same folders regardless of the shell's location.

## Samples and batch mode

```powershell
.venv\Scripts\python -m reviewer.cli import-samples
.venv\Scripts\python -m reviewer.cli batch --export
.venv\Scripts\python -m reviewer.cli followup CLM-3002 "Why was the amount reduced?"
# Close that process, then start a new one:
.venv\Scripts\python -m reviewer.cli followup CLM-3002 "What was the original alcohol amount?"
```

`batch` skips claims with a saved decision; `batch --all` runs fresh reviews. `--export` copies actual application decisions into `results/`, along with their extraction/calculation evidence, a summary of measured costs, and a sample tool trace in `evidence/`. Samples retain their original submission dates so deadline checks use the fixture's dates, not today's date. New intake always gets a fresh UUID and submission timestamp.

An explicit update such as `The receipt is attached now; please re-review` allows the agent to record the new receipt declaration, re-read the inbox file, re-evaluate and replace the saved decision. Pre-approval numbers are still validated against this employee's record. Monetary amounts and employee identity cannot be changed through a chat tool; submit a corrected claim instead. Clerk amendments preserve before/after records in the audit log.

## Architecture

```mermaid
flowchart LR
    UI[Streamlit or CLI] --> I[inbox: one JSON per claim]
    UI --> A[Claude Agent SDK loop]
    A --> X[External stdio MCP: read assigned claim]
    X --> I
    A --> M[In-process MCP: six custom tools]
    M --> P[Policy articles / employee / own history]
    M --> E[Python ordered checks + Decimal calculations]
    E --> T[Controlled employee draft]
    M --> O[outbox: validated decision + evidence]
    A --> S[Persisted SDK session + application transcript]
    A --> H[Pre/Post tool hooks and JSONL audit]
```

The model chooses which tools to call and their order, searches articles, interprets natural-language expense facts and recovers from tool errors. The prompt contains operating instructions, not the full policy. `create_sdk_mcp_server` exposes `policy`, `employee`, `history`, `evaluate`, `save_decision` and `update_from_followup`. A real separate Python process exposes `read_claim` over stdio, scoped to one assigned id. It never accepts a file path.

`evaluate` requires an actual external claim read, EX-200, the employee lookup and earlier-claim lookup. Each populated semantic field needs a verbatim source quotation. Python computes the result in policy order, stops on the first settled check, and requires retrieval of every cited article before accepting the evaluation. `save_decision` accepts no model-generated decision, amount or draft; it reruns the calculation and verifies the claim digest before writing. Both a successful save and a successful SDK result are required for a completed initial review.

Employee drafts are assembled from controlled templates, directory first names, safe numeric values and the employee's own duplicate id. Arbitrary model or claim text cannot be inserted into the employee draft. Follow-up explanations get an additional language/privacy filter. The language model's interpretation of novel descriptions still needs human supervision; source quotations are grounding checks, not proof of semantic correctness.

## Persistence and audit

| Folder | Contents |
| --- | --- |
| `inbox/` | Validated claim JSON, immutable id; explicit clerk amendments are audited. |
| `outbox/` | `<id>.json` recommendation; `<id>.review.json` extracted facts, claim digest and check sequence. |
| `sessions/` | Per-claim SDK session id, displayed messages, measured run costs/status. |
| `.runtime/claude/` | Isolated native SDK conversation history including tool results. |
| `logs/` | Per-claim JSONL pre/post tool events, saves, amendments and run status. |
| `results/` | Exported sample decisions produced by live application runs. |
| `evidence/` | Restart demonstration, tool trace and validation evidence. |

Keep **both** `sessions/` and `.runtime/claude/` for restart continuity on the same computer. Each follow-up opens a new SDK client with `resume=<saved session id>`; it does not rely on Streamlit's in-memory state. Native history retains prior policy lookups and tool results. Missing/broken history fails visibly rather than pretending to resume. Moving the app to another computer requires migrating the SDK history and checking the SDK's session-path conventions.

Writes use atomic file replacement, and a per-claim file lock serialises reviews across app and CLI processes. Logs are append-only at the application level. They contain employee data and are intended for finance reviewers; local authentication, encryption and tamper-resistant retention would be required for production. Runtime folders are excluded from Git. Nothing reads the `instructor/` folder.

## Guardrails and bounds

- `tools=[]` removes built-in tools; strict MCP configuration disables ambient MCP servers and settings/skills are disabled. Named MCP tools are explicitly allowed. SDK `allowed_tools` is an auto-approval list, so a PreToolUse hook also denies every non-listed tool; the permission callback denies anything else that reaches it. No shell, general filesystem, web, skills or subagent tools are provided.
- Pre/Post tool hooks log inputs, outputs, tool ids and decisions. Tools validate bad inputs and return recoverable errors. Claim ids cannot traverse paths. Employee/history tools are bound to the assigned claim's employee.
- Each run is bounded to 18 model turns, a $0.75 USD SDK estimated budget and 240 seconds. The SDK's budget is checked at response boundaries and is an estimate, not a billing guarantee. Batch is serial; ten pending claims have ten separate budgets. A follow-up is a separately bounded run. Actual costs are in session runs and `results/summary.json`.
- Claims are explicitly marked untrusted; directives cannot authorise an update. Code independently recognises common prohibited/injection patterns. The model never supplies an employee draft or final amount to the persistence tool.
- A whole-claim check prevents evaluating a separately claimed meal as a replacement for a per-diem claim. Ordinary dinners/lunches cannot use the client-entertainment branch without evidence of an event or tickets.

## Policy interpretations

- Round currency conversion to cents using Decimal `ROUND_HALF_UP`, then apply USD limits. Hotel rates are converted/capped per night (not averaged); a nightly breakdown must sum to the claim amount.
- Apply EX-204's explicit under-$25 receipt exemption to ground transport despite the shorthand receipt requirement in EX-202. Equipment and hotel-specific receipt requirements remain in force. Uncertain cases should be reviewed by Finance.
- EX-205 prohibited items are step 1. Software/procurement exclusions in EX-203 are category rules at step 5; an earlier duplicate, late filing or split settles first. Business class below six hours is rejected under EX-202 at the category/documentation stage. Unspecified cabin classes require clarification.
- A covering equipment pre-approval in the employee record prevents a split escalation; the claim must still cite a valid id before a required approval is accepted at step 5. The full same-vendor/day equipment total sets the threshold and required coverage.
- Use only `past_claims.json` for duplicate/split checks and the fixed employee spend snapshot for every sample. Reviewing a batch never accumulates additional month-to-date spend.
- Unknown employees, unsupported FX, unclassified purchases and missing semantic facts produce `needs_info`, after any earlier decisive prohibited/duplicate/late checks. No exchange rate or employee record is invented.
- `escalate_to` remains a scalar target as required; escalations add `escalation_reason` for the policy's one-line explanation. All seven required fields are present in every saved decision.

## Validation

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q
.venv\Scripts\python scripts/score_results.py
```

Tests cover policy precedence, sample expectations independently expressed from the policy, currency rounding, threshold boundaries, incorrect approvals, missing information, safe output, persistent intake, tool denial, and a real external MCP stdio connection. They do not replace the live agent evidence. The scoring script compares exported live results against the documented policy interpretation; its expectations are not instructor reference answers.

## Reviewing this submission

The repository includes the application, original assessment brief, starter policy/data, tests, reflection, ten live sample recommendations and recorded session/tool evidence. Start with `problem-statement.md`, `results/summary.json`, and `evidence/README.md`.

You can check the included sample results without an API key or third-party packages:

```powershell
python scripts/score_results.py
```

Install `requirements-dev.txt` to run the offline tests. Live reviews and reproducing the session demonstrations require the reviewer's own Anthropic API key. A fresh checkout creates its own runtime folders and new sessions; recorded native session ids are evidence of the original runs, not transferable credentials. Local claim files, native session history, secrets, virtual environments, agent configuration and instructor-only reference material are excluded from the submission. Machine-specific paths in captured evidence are redacted; model outputs, tool events, timestamps and session ids are retained.

SDK references: [Python SDK](https://code.claude.com/docs/en/agent-sdk/python), [sessions](https://code.claude.com/docs/en/agent-sdk/sessions), [permissions](https://code.claude.com/docs/en/agent-sdk/permissions), [Anthropic's SDK repository](https://github.com/anthropics/claude-agent-sdk-python).
