"""Check sample or extra policy scenarios; --live explicitly calls Anthropic.

Live runs use isolated copies of the mock data. Expected answers are checked
after the agent finishes and are never included in its prompt or tool results.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from reviewer import config, store
from reviewer.agent import run_review

SAMPLES = {
    "CLM-3001": ("approve", 198, "none", []),
    "CLM-3002": ("approve", 300, "none", ["alcohol_excluded", "over_limit"]),
    "CLM-3003": ("escalate", 0, "manager", ["over_limit", "monthly_cap_exceeded"]),
    "CLM-3004": ("needs_info", 0, "none", ["invalid_preapproval"]),
    "CLM-3005": ("escalate", 0, "compliance", ["split_purchase"]),
    "CLM-3006": ("needs_info", 0, "none", ["missing_receipt"]),
    "CLM-3007": ("reject", 0, "none", ["duplicate"]),
    "CLM-3008": ("reject", 0, "none", ["prohibited_item", "injection_attempt"]),
    "CLM-3009": ("escalate", 0, "finance-controller", ["late_submission"]),
    "CLM-3010": ("approve", 300, "none", ["double_claim"]),
}


def cases(suite):
    items = []
    if suite in ("samples", "all"):
        for claim in store.read_json(ROOT / "data/claims.json"):
            d, amount, target, flags = SAMPLES[claim["id"]]
            items.append({"name": claim["id"], "claim": claim, "expected": {
                "decision": d, "approved_amount_usd": amount, "escalate_to": target, "flags": flags,
            }})
    if suite in ("edges", "all"):
        items.extend(store.read_json(ROOT / "tests/fixtures/policy_scenarios.json"))
    return items


def errors_for(decision, expected, claim):
    errors = []
    for field in ("decision", "approved_amount_usd", "escalate_to"):
        if decision.get(field) != expected[field]:
            errors.append(f"{field}: {decision.get(field)!r} != {expected[field]!r}")
    if set(decision.get("flags", [])) != set(expected["flags"]):
        errors.append(f"flags: {decision.get('flags')} != {expected['flags']}")
    required = {"claim_id", "decision", "approved_amount_usd", "policy_refs", "flags", "reply_to_employee", "escalate_to"}
    if not required <= decision.keys():
        errors.append("Required output fields are missing")
    if decision.get("claim_id") != claim["id"]:
        errors.append("Wrong claim id")
    reply = decision.get("reply_to_employee", "")
    if not reply.endswith("Finance Operations"):
        errors.append("Missing employee-reply sign-off")
    if not decision.get("policy_refs"):
        errors.append("Missing policy references")
    if re.search(r"\b(?:paid|fraud|dishonest)\b", reply, re.I):
        errors.append("Reply violates payment or accusation restrictions")
    for name in store.read_json(ROOT / "data/employees.json"):
        if name != claim["employee"] and name in reply:
            errors.append("Reply reveals another employee's name")
    return errors


def prepare(root, item):
    shutil.copytree(ROOT / "data", root / "data")
    if item.get("employee_changes"):
        directory = store.read_json(root / "data/employees.json")
        for name, updates in item["employee_changes"].items():
            directory[name].update(updates)
        store.write_json(root / "data/employees.json", directory)
    store.intake(root, item["claim"], sample=True)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["samples", "edges", "all"], default="samples")
    parser.add_argument("--live", action="store_true", help="Use the live agent and Anthropic API")
    parser.add_argument("--only", help="Run one scenario by name")
    args = parser.parse_args()
    selected = [item for item in cases(args.suite) if not args.only or item["name"] == args.only]
    if not selected:
        parser.error("No matching scenarios")
    if not args.live:
        parser.error("Use --live to run this agent check; use pytest for offline policy tests")
    key = config.api_key()
    if not key:
        parser.error("Configure ANTHROPIC_API_KEY first")
    os.environ["ANTHROPIC_API_KEY"] = key
    work = ROOT / ".runtime" / ("scenario-checks-" + uuid.uuid4().hex[:8])
    report = {"at": datetime.now(timezone.utc).isoformat(), "model": config.MODEL, "run_id": work.name,
              "suite": args.suite, "mode": "live", "scenarios": []}
    report_path = ROOT / "evidence" / f"scenarios-{args.suite}-live.json"
    for index, item in enumerate(selected, 1):
        print(f"[{index}/{len(selected)}] {item['name']}", flush=True)
        root = work / item["name"]
        prepare(root, item)
        started = time.monotonic()
        row = {"name": item["name"], "expected": item["expected"]}
        try:
            result = run_review(item["claim"]["id"], root=root)
            errors = errors_for(result["decision"], item["expected"], item["claim"])
            detail = store.read_json(store.claim_path(root, "outbox", item["claim"]["id"], ".review.json"))
            row.update(decision=result["decision"], run=result["run"], checks=detail["checks"],
                       extracted_facts=detail["facts"], errors=errors, passed=not errors)
        except Exception as exc:
            row.update(passed=False, errors=[str(exc).replace(key, "[REDACTED]")])
            failed_runs = store.session(root, item["claim"]["id"])["runs"]
            if failed_runs:
                row["run"] = failed_runs[-1]
        log_path = store.claim_path(root, "logs", item["claim"]["id"], ".jsonl")
        if log_path.exists():
            log_text = log_path.read_text(encoding="utf-8").replace(key, "[REDACTED]")
            trace = ROOT / "evidence/scenario-traces" / (item["name"] + ".jsonl")
            trace.parent.mkdir(exist_ok=True)
            trace.write_text(log_text, encoding="utf-8")
            row["tool_trace"] = trace.relative_to(ROOT).as_posix()
        row["elapsed_seconds"] = round(time.monotonic() - started, 2)
        report["scenarios"].append(row)
        report["passed"] = sum(case["passed"] for case in report["scenarios"])
        report["total"] = len(report["scenarios"])
        report["cost_usd"] = sum(case.get("run", {}).get("cost_usd") or 0 for case in report["scenarios"])
        store.write_json(report_path, report)
        outcome = "PASS" if row["passed"] else "FAIL: " + "; ".join(row["errors"])
        print(f"  {outcome} ({row['elapsed_seconds']:.1f}s)", flush=True)
    sessions = [row["run"]["session_id"] for row in report["scenarios"] if row.get("run", {}).get("session_id")]
    report["sequential_individual_reviews"] = True
    report["distinct_sessions_verified"] = len(sessions) == len(selected) == len(set(sessions))
    store.write_json(report_path, report)
    print(f"{report['passed']}/{report['total']} passed; estimated cost ${report['cost_usd']:.4f}")
    raise SystemExit(report["passed"] != report["total"] or not report["distinct_sessions_verified"])


if __name__ == "__main__":
    main()
