# Evidence

`local-validation.txt` records real local test and Streamlit render checks. These validate code and MCP boundaries without submitting employee information to an external API.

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
