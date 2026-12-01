"""Capture real review/follow-up runs, each in a newly started application process.

This script calls the Anthropic API. It never synthesises a decision or claims a failed
run was successful. Run after authorising external processing of the sample data.
"""
from datetime import datetime, timezone
import argparse
import json
from pathlib import Path
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from reviewer.agent import api_key  # noqa: E402
from reviewer.storage import claim_path, intake, read_json, session, write_json  # noqa: E402


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--receipt-update", action="store_true", help="Demonstrate a saved decision changing after a clerk receipt update, on a separate copy of the sample")
    args = parser.parse_args()
    claim_id = "CLM-3002"
    stem = "session-restart"
    if args.receipt_update:
        claim_id, stem = "CLM-EVIDENCE-RECEIPT-" + uuid.uuid4().hex[:8], "receipt-update-restart"
        row = dict(read_json(ROOT / "data/claims.json")[5], id=claim_id)
        if not claim_path(ROOT, "inbox", claim_id).exists():
            intake(ROOT, row, sample=True)
    evidence = ROOT / "evidence"
    evidence.mkdir(exist_ok=True)
    path = evidence / (stem + ".txt")
    key = api_key(ROOT)
    turns = [
        ["review", "CLM-3002"],
        ["followup", "CLM-3002", "Why was the amount reduced?"],
        ["followup", "CLM-3002", "After this application restart, what were the original amount, alcohol deduction, and final meal cap?"],
    ]
    if args.receipt_update:
        turns = [["review", claim_id],
                 ["followup", claim_id, "The receipt is attached now; please re-review the claim and save the updated recommendation."],
                 ["followup", claim_id, "After restarting the application, what is the current recommended amount and why did it change?"]]
    session_ids = []
    with path.open("w", encoding="utf-8") as log:
        log.write("Actual application process transcript; each command starts a separate Python process.\n")
        for index, arguments in enumerate(turns):
            command = [sys.executable, "-m", "reviewer.cli", *arguments]
            line = f"\n{datetime.now(timezone.utc).isoformat()} START application process {index + 1}\n$ python -m reviewer.cli " + " ".join(arguments) + "\n"
            log.write(line)
            log.flush()
            print(line, flush=True)
            process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, encoding="utf-8", errors="replace")
            log.write(f"OS process id: {process.pid}\n")
            try:
                output, _ = process.communicate(timeout=300)
            except subprocess.TimeoutExpired:
                process.kill()
                output, _ = process.communicate()
                output += "\nEvidence process timed out; no success is claimed.\n"
            if key:
                output = output.replace(key, "[REDACTED]")
            log.write(output)
            log.write(f"\nEXIT application process {index + 1}: {process.returncode}\n")
            log.flush()
            print(output, flush=True)
            if process.returncode != 0:
                raise SystemExit("Live evidence capture failed; inspect evidence/session-restart.txt")
            state = session(ROOT, claim_id)
            session_ids.append(state["session_id"])
            if args.receipt_update:
                decision = read_json(claim_path(ROOT, "outbox", claim_id))
                expected = ("needs_info", 0) if index == 0 else ("approve", 42)
                assert (decision["decision"], decision["approved_amount_usd"]) == expected, "Receipt update did not produce the expected persisted decision"
        assert len(set(session_ids)) == 1, "Follow-ups did not resume the original session"
        log.write(f"\nVERIFIED: three exited application processes used the same SDK session: {session_ids[0]}\n")
    write_json(evidence / (stem + "-check.json"), {"claim_id": claim_id, "session_ids": session_ids,
                                                        "same_session": True, "application_processes": 3})


if __name__ == "__main__":
    main()
