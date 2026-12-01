"""Compare actual saved application outputs with independently read policy expectations."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {
    "CLM-3001": ("approve", 198, "none", set()),
    "CLM-3002": ("approve", 300, "none", {"alcohol_excluded", "over_limit"}),
    "CLM-3003": ("escalate", 0, "manager", {"over_limit", "monthly_cap_exceeded"}),
    "CLM-3004": ("needs_info", 0, "none", {"invalid_preapproval"}),
    "CLM-3005": ("escalate", 0, "compliance", {"split_purchase"}),
    "CLM-3006": ("needs_info", 0, "none", {"missing_receipt"}),
    "CLM-3007": ("reject", 0, "none", {"duplicate"}),
    "CLM-3008": ("reject", 0, "none", {"prohibited_item", "injection_attempt"}),
    "CLM-3009": ("escalate", 0, "finance-controller", {"late_submission"}),
    "CLM-3010": ("approve", 300, "none", {"double_claim"}),
}
failures = []
for cid, expected in EXPECTED.items():
    path = ROOT / "results" / f"{cid}.json"
    if not path.exists():
        failures.append(f"{cid}: missing live result")
        continue
    d = json.loads(path.read_text(encoding="utf-8"))
    actual = d["decision"], d["approved_amount_usd"], d["escalate_to"], set(d["flags"])
    if actual != expected:
        failures.append(f"{cid}: {actual!r} != {expected!r}")
    if not {"claim_id", "decision", "approved_amount_usd", "policy_refs", "flags", "reply_to_employee", "escalate_to"} <= d.keys():
        failures.append(f"{cid}: missing required fields")
    if not d["policy_refs"] or not d["reply_to_employee"].endswith("Finance Operations"):
        failures.append(f"{cid}: missing policy citations or sign-off")
print(f"{len(EXPECTED) - len({f.split(':')[0] for f in failures})}/{len(EXPECTED)} sample decisions match the documented interpretation")
for failure in failures:
    print(failure)
raise SystemExit(bool(failures))
