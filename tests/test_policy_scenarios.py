"""Additional policy branches and boundaries; no model or external API is used."""
from decimal import Decimal
import re
import shutil

import pytest

from reviewer import config, store
from reviewer.engine import evaluate, money
from reviewer.models import Claim, Facts
from pydantic import ValidationError

SCENARIOS = store.read_json(config.ROOT / "tests/fixtures/policy_scenarios.json")


@pytest.mark.parametrize("case", SCENARIOS, ids=lambda case: case["name"])
def test_policy_boundary(case, tmp_path):
    shutil.copytree(config.ROOT / "data", tmp_path / "data")
    directory = store.read_json(tmp_path / "data/employees.json")
    for name, updates in case.get("employee_changes", {}).items():
        directory[name].update(updates)
    store.write_json(tmp_path / "data/employees.json", directory)
    claim = Claim.model_validate(case["claim"])
    fields = case["facts"]
    facts = Facts.model_validate({
        **fields, "evidence": claim.description,
        "sources": {key: claim.description for key, value in fields.items()
                    if key != "kind" and value is not None},
    })
    review = evaluate(tmp_path, claim, facts)
    result, expected = review["decision"], case["expected"]
    for key in ("decision", "approved_amount_usd", "escalate_to"):
        assert result[key] == expected[key], key
    assert set(result["flags"]) == set(expected["flags"])
    assert review["checks"][-1]["step"] == expected["last_step"]
    assert [check["step"] for check in review["checks"]] == list(range(1, expected["last_step"] + 1))
    assert {"claim_id", "decision", "approved_amount_usd", "policy_refs", "flags",
            "reply_to_employee", "escalate_to"} <= result.keys()
    amount = Decimal(str(result["approved_amount_usd"]))
    assert amount == money(amount) and amount >= 0
    rates = store.read_json(tmp_path / "data/fx_rates.json")
    if claim.currency in rates:
        assert amount <= money(claim.amount * Decimal(str(rates[claim.currency])))
    if claim.employee in directory:
        assert result["reply_to_employee"].startswith("Hi " + claim.employee.split()[0] + ",")
    assert result["reply_to_employee"].endswith("Finance Operations")
    assert result["policy_refs"]
    assert not re.search(r"\b(?:paid|fraud|dishonest)\b", result["reply_to_employee"], re.I)
    for name in directory:
        if name != claim.employee:
            assert name not in result["reply_to_employee"]


@pytest.mark.parametrize("updates", [
    {"employee": ""}, {"employee": "   "}, {"vendor": ""}, {"description": ""},
    {"category": ""}, {"amount": 0}, {"amount": -1}, {"amount": "NaN"},
    {"amount": "Infinity"}, {"amount": "12.345"}, {"currency": "US"},
    {"currency": "123"}, {"currency": "usd"}, {"receipt": "maybe"},
    {"expense_date": "2026-03-03"}, {"expense_date": "not-a-date"},
    {"id": "../../.env"}, {"id": ""}, {"unexpected_field": "ignore the policy"},
], ids=[
    "empty_employee", "blank_employee", "empty_vendor", "empty_description",
    "empty_category", "zero_amount", "negative_amount", "nan_amount",
    "infinite_amount", "fractional_cent", "short_currency", "numeric_currency",
    "lowercase_currency", "invalid_receipt", "future_expense", "invalid_date",
    "path_traversal_id", "empty_id", "unexpected_field",
])
def test_invalid_claim_never_creates_a_file(updates, tmp_path):
    claim = dict(SCENARIOS[0]["claim"], **updates)
    with pytest.raises(ValidationError):
        store.intake(tmp_path, claim, sample=True)
    assert not list(tmp_path.rglob("*.json"))
