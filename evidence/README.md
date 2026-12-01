# Evidence

`local-validation.txt` records real local test and Streamlit render checks. These validate code and MCP boundaries without submitting employee information to an external API.

For review without running the application:

| Evidence | What to look for |
| --- | --- |
| [Session restart transcript](session-restart.txt) | Three exited application processes; the same SDK session id; retained claim amounts in both follow-ups. |
| [Decision-update transcript](receipt-update-restart.txt) | A copied taxi claim changes from `needs_info` to a saved $42 recommendation, then retains that result after restart. |
| [MCP tool trace](CLM-3002-tool-trace.jsonl) | `mcp__inbox__read_claim`, in-process `mcp__review__*` calls, hook events and a saved decision. |
| [Per-diem development trace](CLM-3010-tool-trace.jsonl) | Initial partial-claim mistake followed by the corrected whole-claim review; final result is [CLM-3010](../results/CLM-3010.json). |
| [Validation record](local-validation.txt) | 36 tests and ten sample-result checks passing, including a submission-only checkout. |
| [Course-style refactor validation](course-alignment-validation.txt) | 40 tests and ten sample checks passing from a submission-only copy after matching the professor's application structure. |
| [Refactored agent live check](course-alignment-live-check.json) | Both MCP servers used; the dinner recommendation is $300; a fresh SDK client resumes the same session and recalls the original amount and alcohol deduction. |
| [Full scenario report](scenario-validation.txt) | Ten individual live sample reviews plus 126 passing local tests, including 67 additional policy scenarios and 19 invalid-intake cases. |
| [Individual live results](scenarios-samples-live.json) | Each sample's expected and actual decision, flags, check sequence, extracted facts, session id, cost and runtime. |
| [Individual tool traces](scenario-traces/) | A separate JSONL audit trace for every live sample review. |

To capture actual native session resume evidence after enabling live reviews:

```powershell
.venv\Scripts\python scripts/capture_session_evidence.py
.venv\Scripts\python scripts/capture_session_evidence.py --receipt-update
.venv\Scripts\python -m reviewer.cli batch --export
```

The capture script starts and completely exits three separate Python application processes: an initial CLM-3002 review, one follow-up, and another follow-up after restart. It records their outputs, process ids, exit statuses, and the shared native SDK session id. Failures remain visible and do not produce a success assertion. Batch export copies a real CLM-3002 Pre/Post tool trace here.

The completed `session-restart.txt` demonstrates original claim context surviving restarts. `receipt-update-restart.txt` additionally demonstrates a copied $42 taxi claim changing from `needs_info` to `approve` after the clerk marks the receipt attached, and retaining that revised decision after another restart. The corresponding `*-check.json` files assert that all three processes in each demonstration resumed the same native SDK session. The original CLM-3006 sample remains unchanged. Subsequent receipt demonstrations use fresh claim ids.

`CLM-3010-tool-trace.jsonl` retains the initial partial-claim extraction mistake and the successful review after the whole-claim guard was added. The trace is retained as development evidence rather than hiding the earlier outcome.

The application and audit files use mock employee data supplied with the assessment. No API key belongs in evidence.
