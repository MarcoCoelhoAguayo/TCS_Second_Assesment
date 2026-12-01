import argparse
import json
import shutil
import sys

from reviewer.agent import run_review
from reviewer.storage import ROOT, claim_path, intake, load_claim, read_json, session, write_json
from reviewer.tools import digest


def main():
    # Keep subprocess evidence and redirected output lossless on Windows consoles.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Expense review intake, batch and persistent follow-ups")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("import-samples", help="Copy the supplied samples into inbox; preserve original submission dates")
    review = sub.add_parser("review")
    review.add_argument("claim_id")
    follow = sub.add_parser("followup")
    follow.add_argument("claim_id")
    follow.add_argument("question")
    batch = sub.add_parser("batch", help="Review every pending inbox claim")
    batch.add_argument("--all", action="store_true", help="Also re-review completed claims")
    batch.add_argument("--export", action="store_true", help="Export supplied sample decisions and a tool trace")
    args = parser.parse_args()
    if args.command == "import-samples":
        for row in read_json(ROOT / "data/claims.json"):
            claim = intake(ROOT, row, sample=True)
            print(f"Saved {claim.id}")
        return

    def progress(event):
        if event["event"] == "tool_start":
            print("  tool: " + event["tool"], flush=True)

    if args.command in ("review", "followup"):
        result = run_review(args.claim_id, getattr(args, "question", None), emit=progress)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    rows, errors = [], []
    for path in sorted((ROOT / "inbox").glob("*.json")):
        claim_id = path.stem
        try:
            detail = read_json(claim_path(ROOT, "outbox", claim_id, ".review.json"), {})
            current = detail.get("claim_digest") == digest(load_claim(ROOT, claim_id))
            if args.all or not claim_path(ROOT, "outbox", claim_id).exists() or not current:
                print(f"Reviewing {claim_id}", flush=True)
                run_review(claim_id, emit=progress)
            result = read_json(claim_path(ROOT, "outbox", claim_id))
            runs = session(ROOT, claim_id)["runs"]
            row = {"claim_id": claim_id, "decision": result["decision"],
                   "approved_amount_usd": result["approved_amount_usd"], "escalate_to": result["escalate_to"],
                   "cost_usd": sum(r.get("cost_usd") or 0 for r in runs)}
            rows.append(row)
            print(f"{claim_id:15} {row['decision']:12} ${row['approved_amount_usd']:.2f}  {row['escalate_to']}  cost=${row['cost_usd']:.4f}", flush=True)
        except Exception as exc:
            errors.append(claim_id)
            print(f"{claim_id}: {exc}", file=sys.stderr, flush=True)
    if args.export:
        sample_ids = {c["id"] for c in read_json(ROOT / "data/claims.json")}
        for row in rows:
            claim_id = row["claim_id"]
            if claim_id in sample_ids:
                write_json(claim_path(ROOT, "results", claim_id), read_json(claim_path(ROOT, "outbox", claim_id)))
                write_json(claim_path(ROOT, "results", claim_id, ".review.json"), read_json(claim_path(ROOT, "outbox", claim_id, ".review.json")))
        write_json(ROOT / "results/summary.json", [row for row in rows if row["claim_id"] in sample_ids])
        evidence = ROOT / "evidence"
        evidence.mkdir(exist_ok=True)
        if claim_path(ROOT, "logs", "CLM-3002", ".jsonl").exists():
            shutil.copyfile(claim_path(ROOT, "logs", "CLM-3002", ".jsonl"), evidence / "CLM-3002-tool-trace.jsonl")
    if errors:
        raise SystemExit(f"Incomplete claims: {', '.join(errors)}")


if __name__ == "__main__":
    main()
