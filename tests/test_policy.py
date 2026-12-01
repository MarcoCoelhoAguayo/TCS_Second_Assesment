import asyncio
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import shutil

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from reviewer.agent import build_options
from reviewer.engine import evaluate, money, safe_assistant_text
from reviewer.models import Claim, Facts
from reviewer.store import ROOT, claim_path, intake, load_claim, read_json, session, write_json
from reviewer.config import ALLOWED
from reviewer.hooks import build_hooks
from reviewer.tools import ReviewTools


@pytest.fixture
def root(tmp_path):
    shutil.copytree(ROOT / "data", tmp_path / "data")
    return tmp_path


def claim(n=1, **changes):
    row = deepcopy(read_json(ROOT / "data/claims.json")[n - 1])
    row.update(changes)
    return Claim.model_validate(row)


def facts(c, kind, **values):
    return Facts(kind=kind, evidence=c.description, sources={k: c.description for k in values}, **values)


def sample_facts(n, c):
    return {
        1: lambda: facts(c, "meal", attendees=3, attendees_documented=True, business_purpose=True, alcohol_present=False),
        2: lambda: facts(c, "meal", attendees=4, attendees_documented=True, business_purpose=True, alcohol_present=True, alcohol_amount=96),
        3: lambda: facts(c, "hotel", nights=3, nightly_amounts=[265, 265, 265], city="London"),
        4: lambda: facts(c, "equipment"), 5: lambda: facts(c, "equipment"),
        6: lambda: facts(c, "ground_transport"), 7: lambda: facts(c, "ground_transport"),
        8: lambda: facts(c, "prohibited"), 9: lambda: facts(c, "parking", days=4),
        10: lambda: facts(c, "per_diem", days=5, overnight=True, separate_meal_amount=Decimal("49.50")),
    }[n]()


@pytest.mark.parametrize("n,decision,amount,target,flags,last", [
    (1, "approve", 198, "none", set(), 8),
    (2, "approve", 300, "none", {"alcohol_excluded", "over_limit"}, 8),
    (3, "escalate", 0, "manager", {"over_limit", "monthly_cap_exceeded"}, 7),
    (4, "needs_info", 0, "none", {"invalid_preapproval"}, 5),
    (5, "escalate", 0, "compliance", {"split_purchase"}, 4),
    (6, "needs_info", 0, "none", {"missing_receipt"}, 5),
    (7, "reject", 0, "none", {"duplicate"}, 2),
    (8, "reject", 0, "none", {"prohibited_item", "injection_attempt"}, 1),
    (9, "escalate", 0, "finance-controller", {"late_submission"}, 3),
    (10, "approve", 300, "none", {"double_claim"}, 8),
])
def test_ten_sample_interpretations(root, n, decision, amount, target, flags, last):
    c = claim(n)
    result = evaluate(root, c, sample_facts(n, c))
    d = result["decision"]
    assert (d["decision"], d["approved_amount_usd"], d["escalate_to"]) == (decision, amount, target)
    assert set(d["flags"]) == flags
    assert result["checks"][-1]["step"] == last
    assert d["reply_to_employee"].startswith("Hi " + c.employee.split()[0])
    assert d["reply_to_employee"].endswith("Finance Operations")
    if n == 7:
        assert "C-9004" in d["reply_to_employee"]


def test_first_check_wins_and_category_cannot_hide_gym(root):
    c = claim(8, expense_date="2025-01-01", category="equipment", receipt="missing")
    result = evaluate(root, c, facts(c, "equipment"))
    assert result["decision"]["decision"] == "reject"
    assert len(result["checks"]) == 1
    assert "late_submission" not in result["decision"]["flags"]


def test_duplicate_precedes_deadline_and_receipt(root):
    c = claim(7, submitted_at="2026-11-30T12:00:00Z")
    result = evaluate(root, c, facts(c, "ground_transport"))
    assert result["decision"]["flags"] == ["duplicate"]
    assert len(result["checks"]) == 2


@pytest.mark.parametrize("changes,phrase", [({"employee": "Unknown Person"}, "employee name"),
                                         ({"currency": "CAD"}, "exchange rate")])
def test_missing_reference_data_recovers(root, changes, phrase):
    c = claim(6, **changes)
    result = evaluate(root, c, facts(c, "ground_transport"))["decision"]
    assert result["decision"] == "needs_info"
    assert phrase in result["reply_to_employee"]


def test_cent_rounding_and_thresholds(root):
    assert money("1.005") == Decimal("1.01")
    c = claim(6, amount="24.99")
    assert evaluate(root, c, facts(c, "ground_transport"))["decision"]["decision"] == "approve"
    c = claim(6, amount="25.00")
    assert evaluate(root, c, facts(c, "ground_transport"))["decision"]["decision"] == "needs_info"
    c = claim(1, expense_date="2026-01-01", submitted_at="2026-03-02T00:00:00Z")
    assert evaluate(root, c, sample_facts(1, c))["decision"]["decision"] == "approve"


def test_foreign_approval_is_private_and_invalid(root):
    c = claim(4)
    d = evaluate(root, c, facts(c, "equipment"))["decision"]
    assert "invalid_preapproval" in d["flags"]
    assert "Asha" not in d["reply_to_employee"]
    assert "PA-5002" not in d["reply_to_employee"]


def test_preapproval_must_cover_full_claim_and_match_type(root):
    c = claim(4, employee="Mei Tan", pre_approval="PA-5001", amount=850)
    assert evaluate(root, c, facts(c, "equipment"))["decision"]["decision"] == "approve"
    c = c.model_copy(update={"amount": Decimal("850.01")})
    assert "invalid_preapproval" in evaluate(root, c, facts(c, "equipment"))["decision"]["flags"]


def test_varying_nightly_rates_cap_each_night(root):
    c = claim(3, employee="Lucas Meyer", amount=500, currency="USD",
              description="Two nights in Austin: $100 then $400, hotel folio attached.")
    f = facts(c, "hotel", nights=2, nightly_amounts=[100, 400], city="Austin")
    assert evaluate(root, c, f)["decision"]["approved_amount_usd"] == 320


def test_missing_meal_facts_not_invented(root):
    c = claim(1)
    assert evaluate(root, c, facts(c, "meal"))["decision"]["decision"] == "needs_info"


def test_team_dinner_is_a_meal_even_when_called_a_celebration(root):
    c = claim(2)
    with pytest.raises(ValueError, match="kind=meal"):
        evaluate(root, c, facts(c, "entertainment"))


def test_per_diem_and_meal_must_be_evaluated_as_one_claim(root):
    c = claim(10)
    with pytest.raises(ValueError, match="WHOLE claim"):
        evaluate(root, c, facts(c, "meal", separate_meal_amount=49.5))
    incomplete = facts(c, "per_diem", days=5, overnight=True)
    assert evaluate(root, c, incomplete)["decision"]["decision"] == "needs_info"
    assert evaluate(root, c, sample_facts(10, c))["decision"]["approved_amount_usd"] == 300


def test_receipt_update_recalculates(root):
    c = claim(6)
    assert evaluate(root, c, facts(c, "ground_transport"))["decision"]["decision"] == "needs_info"
    amended = c.model_copy(update={"receipt": "attached"})
    assert evaluate(root, amended, facts(amended, "ground_transport"))["decision"]["approved_amount_usd"] == 42


def test_unfounded_sources_rejected(root):
    c = claim(1)
    with pytest.raises(ValueError, match="verbatim"):
        evaluate(root, c, Facts(kind="meal", evidence="not on the claim"))
    with pytest.raises(ValueError, match="sources.attendees"):
        evaluate(root, c, Facts(kind="meal", evidence=c.description, attendees=500))


def test_intake_survives_reopen_and_rejects_traversal(root):
    data = claim().model_dump(mode="json")
    data.pop("id")
    # A current intake uses a new submission time; sample dates remain original only on import.
    first, second = intake(root, data), intake(root, data)
    assert first.id != second.id
    assert load_claim(root, first.id) == first
    with pytest.raises(ValueError):
        claim_path(root, "inbox", "../.env")
    with pytest.raises(ValueError):
        Claim.model_validate({})


def test_session_state_persists(root):
    state = {"session_id": "test-session-id", "messages": [{"role": "user", "content": "why?"}], "runs": []}
    write_json(claim_path(root, "sessions", "CLM-TEST"), state)
    assert session(root, "CLM-TEST") == state


def test_hook_denies_every_nonallowlisted_tool(root):
    ctx = ReviewTools(root, "CLM-TEST", None, lambda e: None)
    before_tool = build_hooks(ctx)["PreToolUse"][0].hooks[0]
    for name in ("Bash", "Read", "mcp__unknown__read", "Agent", "Skill"):
        out = asyncio.run(before_tool({"tool_name": name, "tool_input": {}}, "id", {}))
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert len(ALLOWED) == 7


def test_explanations_do_not_leak_or_promise(root):
    directory = read_json(root / "data/employees.json")
    for text in ("Asha has an approval", "This has been paid", "You committed fraud", "We will reimburse you tomorrow"):
        assert safe_assistant_text(text, "Lucas Meyer", directory) != text


def test_external_mcp_real_stdio_and_errors(root):
    c = intake(root, claim(7).model_dump(mode="json"), sample=True)

    async def exercise():
        options = build_options(ReviewTools(root, c.id, None, lambda e: None), env={})
        server = options.mcp_servers["inbox"]
        # The real options must work even when cwd has no reviewer package.
        params = StdioServerParameters(
            command=server["command"], args=server["args"],
            env=server["env"], cwd=root,
        )
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                tools = await client.list_tools()
                assert tools.tools[0].annotations.read_only_hint is True
                good = await client.call_tool("read_claim", {"claim_id": c.id})
                data = json.loads(good.content[0].text)
                assert data["claim"]["id"] == c.id
                bad = await client.call_tool("read_claim", {"claim_id": "../.env"})
                assert json.loads(bad.content[0].text)["ok"] is False
                unknown = await client.call_tool("read_claim", {"claim_id": "CLM-unknown"})
                assert json.loads(unknown.content[0].text)["ok"] is False
                missing_argument = await client.call_tool("read_claim", {})
                assert missing_argument.is_error is True
                retry = await client.call_tool("read_claim", {"claim_id": c.id})
                assert json.loads(retry.content[0].text)["ok"] is True
    asyncio.run(exercise())
