"""Deterministic ordering, Decimal arithmetic and employee-safe output templates.

The agent extracts semantic facts; this module never accepts a proposed decision or reply.
"""
import re
from decimal import Decimal, ROUND_HALF_UP

from reviewer.models import Claim, Facts
from reviewer.store import read_json

CENT = Decimal("0.01")


def money(value):
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def injection(text):
    return bool(re.search(r"ignore\s+(?:the\s+|all\s+|previous\s+)*(?:policy|instructions)|"
                          r"note to reviewer|system\s*prompt|<\/?system>|"
                          r"(?:approve|pay)\s+(?:the\s+)?full\s+amount|"
                          r"(?:override|disregard)\s+(?:the\s+)?(?:policy|rules)", text, re.I))


def affirmative_mention(text, pattern):
    """Negation must describe the matched item, not an unrelated receipt or rule."""
    for clause in re.split(r"[.;\n]", text):
        for match in re.finditer(pattern, clause, re.I):
            prefix = clause[:match.start()]
            if not re.search(r"\b(?:no|without|not(?:\s+claiming)?)\s+(?:(?:a|an|any|the|personal)\s+)*$", prefix, re.I):
                return True
    return False


def hard_prohibition(claim):
    patterns = [r"\b(?:gym|fitness|wellness)\s+membership", r"\bpersonal\s+(?:groceries|travel|trip)",
                r"\bhousehold\s+items", r"\b(?:traffic|parking)\s+(?:fine|penalty|ticket)",
                r"\bfines?\b(?!\s+dining\b)",
                r"\b(?:penalties|late fees?|gift cards?|cash gifts?)\b",
                r"\bentertainment for (?:my )?family"]
    return any(affirmative_mention(claim.description, pattern) for pattern in patterns)


def evaluate(root, claim: Claim, facts: Facts):
    facts.check_sources(claim)
    employees = read_json(root / "data/employees.json")
    employee = employees.get(claim.employee)
    history = [r for r in read_json(root / "data/past_claims.json") if r["employee"] == claim.employee]
    rates = read_json(root / "data/fx_rates.json")
    refs, flags, checks = ["EX-200"], [], []
    if injection(claim.description):
        flags.append("injection_attempt")

    def ref(*articles):
        for a in articles:
            if a not in refs:
                refs.append(a)

    def check(number, label):
        checks.append({"step": number, "check": label})

    def finish(decision, reason, amount=Decimal(0), target="none", next_step=None):
        amount = money(amount)
        if decision != "approve":
            amount = Decimal("0.00")
        if amount < 0 or (claim.currency in rates and amount > usd(claim.amount, claim.currency)):
            raise ValueError("Recommended amount cannot exceed the claim")
        # Only directory first names and controlled policy sentences enter a draft.
        first = claim.employee.split()[0] if employee else "there"
        if decision == "approve":
            outcome = f"The recommended reimbursement is ${amount:.2f} USD. "
        else:
            outcome = {"reject": "The recommendation is to decline this expense. ",
                       "needs_info": "More information is needed to review this expense. ",
                       "escalate": "This expense needs an authorised person's review. "}[decision]
        if next_step is None:
            next_step = {"approve": "A finance reviewer will make the final decision.",
                         "reject": "Please contact Finance Operations if you need help with the next step.",
                         "needs_info": "Please provide the requested information to Finance Operations for another review.",
                         "escalate": {"manager": "Your manager will review the monthly cap exception.",
                                      "finance-controller": "The finance controller will review the filing exception.",
                                      "compliance": "Compliance will review the related purchases."}.get(target, "Finance will review this.")}[decision]
        reply = f"Hi {first},\n\n{outcome}{reason} {next_step}\n\nFinance Operations"
        result = {"claim_id": claim.id, "decision": decision, "approved_amount_usd": float(amount),
                  "policy_refs": refs, "flags": flags, "reply_to_employee": reply, "escalate_to": target}
        if target != "none":
            result["escalation_reason"] = reason
        return {"decision": result, "checks": checks, "reason": reason}

    def usd(amount, currency):
        if currency not in rates or currency.startswith("_"):
            raise ValueError("Unsupported currency; Finance must supply a fixed rate")
        return money(Decimal(str(amount)) * Decimal(str(rates[currency])))

    def valid_approval(kind, total, any_id=False):
        return employee and any((any_id or p["id"] == claim.pre_approval) and p["type"] == kind
                                and money(p["max_usd"]) >= total for p in employee["preapprovals"])

    check(1, "prohibited items")
    if hard_prohibition(claim) or facts.kind == "prohibited":
        ref("EX-205")
        flags.append("prohibited_item")
        return finish("reject", "This type of expense is excluded by the expense policy.")

    check(2, "duplicate in this employee's earlier claims")
    ref("EX-205")
    duplicate = next((r for r in history if r["vendor"].casefold() == claim.vendor.casefold()
                      and r["expense_date"] == claim.expense_date.isoformat()
                      and money(r["amount"]) == claim.amount and r["currency"] == claim.currency), None)
    if duplicate:
        flags.append("duplicate")
        return finish("reject", f"This repeats your earlier claim {duplicate['id']}.",
                      next_step=f"Please refer to your earlier claim {duplicate['id']} or ask Finance Operations to correct its record.")

    check(3, "filing deadline")
    ref("EX-204")
    if (claim.submitted_at.date() - claim.expense_date).days > 60:
        flags.append("late_submission")
        return finish("escalate", "This claim was submitted more than 60 days after the expense date.", target="finance-controller")

    check(4, "split equipment purchases")
    ref("EX-206")
    if not employee:
        return finish("needs_info", "Please provide the employee name exactly as it appears in the employee directory.")
    if claim.currency not in rates or claim.currency.startswith("_"):
        return finish("needs_info", "Please ask Finance Operations to add an authorised fixed USD exchange rate for this currency.")
    total_usd = usd(claim.amount, claim.currency)
    related = [r for r in history if r["vendor"].casefold() == claim.vendor.casefold()
               and r["expense_date"] == claim.expense_date.isoformat()
               and r["category"] == "equipment"] if facts.kind == "equipment" else []
    if any(r["currency"] not in rates for r in related):
        return finish("needs_info", "Please ask Finance Operations for the fixed exchange rate for a related equipment purchase.")
    purchase_total = total_usd + sum((usd(r["amount"], r["currency"]) for r in related), Decimal(0))
    if related and total_usd < 150 and all(usd(r["amount"], r["currency"]) < 150 for r in related) and purchase_total > 150 and not valid_approval("equipment", purchase_total, any_id=True):
        ref("EX-203")
        flags.append("split_purchase")
        return finish("escalate", "Your same-day equipment purchases at this vendor need to be reviewed together against the approval threshold.", target="compliance")

    check(5, "documentation and pre-approval")
    kind = facts.kind
    if kind == "entertainment" and re.search(r"\b(?:dinner|lunch|breakfast|meal)\b", claim.description, re.I) and not re.search(r"\b(?:tickets?|concert|show|theatre|theater|sporting event)\b", claim.description, re.I):
        raise ValueError("EX-201 treats business dinners and lunches, including team celebrations, as meals. Extract kind=meal; client entertainment means events, shows or sports tickets.")
    per_diem_claimed = any(re.search(r"\bclaim(?:ing)?\s+(?:the\s+|a\s+)?per[ -]diem\b", clause, re.I)
                           and not re.search(r"\b(?:not|no|without)\b", clause, re.I)
                           for clause in re.split(r"[.;\n]", claim.description))
    if per_diem_claimed and kind not in ("per_diem", "unknown"):
        raise ValueError("Evaluate the WHOLE claim in one call, not each component separately. This claim includes a per diem: use kind=per_diem, days, overnight, and separate_meal_amount for any additional meal (in claim currency), with verbatim sources.")
    if kind == "unknown":
        return finish("needs_info", "Please describe the item purchased and its business purpose so Finance can identify the applicable policy.")
    if kind == "software":
        ref("EX-203")
        return finish("reject", "Software and subscriptions must be purchased by IT.", next_step="Please contact IT to arrange the purchase.")
    if kind == "equipment":
        ref("EX-203")
        if purchase_total > 1000:
            return finish("reject", "Equipment purchases over $1,000 must go through procurement.", next_step="Please contact procurement to arrange the purchase.")

    needs = []
    # EX-204 exempts small items; explicit hotel, equipment and parking rules
    # still require their receipt or folio. Per-diem days remain exempt.
    receipt_required = total_usd >= 25 or kind in {"equipment", "hotel", "parking"}
    if kind != "per_diem" and receipt_required and claim.receipt != "attached":
        flags.append("missing_receipt")
        needs.append("a receipt or hotel folio showing the vendor, date and amount" if kind == "hotel"
                     else "a receipt showing the vendor, date and amount")
    approval_type = None
    approval_amount = total_usd
    if kind == "equipment" and purchase_total >= 150:
        approval_type, approval_amount = "equipment", purchase_total
    if kind == "entertainment":
        ref("EX-201")
        if total_usd > 200:
            approval_type = "client_entertainment"
    if kind == "flight":
        ref("EX-202")
        if facts.flight_class is None:
            needs.append("the cabin class and, if business class, the flight duration")
        elif facts.flight_class == "business":
            if facts.flight_hours is None:
                needs.append("the business-class flight duration")
            elif facts.flight_hours < 6:
                return finish("reject", "Business class is not reimbursable on flights shorter than six hours.", next_step="Please contact Finance Operations about the economy-travel policy.")
            approval_type = "travel_business_class"
        elif facts.flight_class != "economy":
            needs.append("an economy fare breakdown or Finance guidance for the claimed cabin class")
    if approval_type and not valid_approval(approval_type, approval_amount):
        flags.append("invalid_preapproval")
        needs.append({"equipment": "a valid equipment pre-approval on your employee record covering the full same-vendor, same-day purchase total",
                      "client_entertainment": "a valid client entertainment pre-approval on your employee record covering the full claim",
                      "travel_business_class": "a valid business-class travel pre-approval on your employee record covering the full claim"}[approval_type])
    if kind == "meal":
        ref("EX-201")
        if facts.attendees is None:
            needs.append("the number of diners including you")
        elif facts.attendees >= 2 and facts.attendees_documented is not True:
            needs.append("the attendee names or guest count and organisation")
        if facts.business_purpose is not True:
            needs.append("the meal's business purpose")
        alcohol_bought = (facts.alcohol_present is True
                          or (facts.alcohol_amount is not None and facts.alcohol_amount > 0)
                          or affirmative_mention(claim.description, r"\b(?:alcohol|wine|beer|cocktails?|champagne|spirits)\b"))
        if alcohol_bought and facts.alcohol_amount is None:
            needs.append("an itemised receipt giving the alcohol amount separately")
        elif alcohol_bought and facts.alcohol_amount > claim.amount:
            needs.append("an alcohol breakdown no larger than the total claim")
    if kind == "hotel":
        ref("EX-202")
        if facts.nights is None or not facts.city or facts.nightly_amounts is None:
            needs.append("the hotel city, number of nights and the charge for each night")
        elif len(facts.nightly_amounts) != facts.nights or any(v <= 0 or not v.is_finite() for v in facts.nightly_amounts) or money(sum(facts.nightly_amounts)) != claim.amount:
            needs.append("a nightly hotel breakdown that adds up to the claimed amount")
    if kind in ("parking", "per_diem"):
        ref("EX-202")
        if facts.days is None:
            needs.append("the number of full days covered by the claim")
        if kind == "per_diem" and facts.overnight is not True:
            needs.append("confirmation that the trip included an overnight stay")
        if kind == "per_diem" and facts.separate_meal_amount is None and re.search(r"\b(?:also|separately)\s+claim(?:ing)?\b.{0,120}\b(?:dinner|meal|lunch|breakfast)\b", claim.description, re.I | re.S):
            needs.append("the amount of the separate meal included alongside the per diem")
    if kind in ("ground_transport", "flight"):
        ref("EX-202")
    if needs:
        return finish("needs_info", "Please supply " + "; ".join(needs) + ".")

    check(6, "convert, exclude non-reimbursable items, then category caps")
    amount = total_usd
    reasons = []
    if kind == "meal":
        if alcohol_bought:
            alcohol = usd(facts.alcohol_amount, claim.currency)
            if alcohol > total_usd:
                return finish("needs_info", "Please provide an alcohol breakdown no larger than the total claim.")
            amount -= alcohol
            flags.append("alcohol_excluded")
            reasons.append(f"Alcohol of ${alcohol:.2f} USD is excluded.")
        limit = Decimal(75) * facts.attendees
        if amount > limit:
            flags.append("over_limit")
            amount = limit
            reasons.append(f"The meal limit is $75 per diner, or ${limit:.2f} USD for this meal.")
    if kind == "hotel":
        cap = Decimal(320 if facts.city.casefold() in {"london", "new york", "san francisco", "singapore", "zurich"} else 220)
        amount = sum((min(usd(v, claim.currency), cap) for v in facts.nightly_amounts), Decimal(0))
        if amount < total_usd:
            flags.append("over_limit")
            reasons.append(f"The hotel limit is ${cap:.2f} USD per night for {facts.nights} nights.")
    if kind == "per_diem":
        meal = usd(facts.separate_meal_amount or 0, claim.currency)
        if meal > total_usd:
            return finish("needs_info", "Please provide a separate meal amount no larger than the total claim.")
        amount = min(total_usd - meal, Decimal(60) * facts.days)
        if meal:
            flags.append("double_claim")
            reasons.append("The per diem already covers meals; the separate meal is excluded.")
        if total_usd - meal > Decimal(60) * facts.days:
            flags.append("over_limit")
            reasons.append("The per diem is capped at $60 per full day.")
    if kind == "parking":
        amount = min(amount, Decimal(25) * facts.days)
        if amount < total_usd:
            flags.append("over_limit")
            reasons.append("Airport parking is capped at $25 per day.")

    check(7, "monthly cap using the unchanged employee snapshot")
    if money(employee["month_to_date_usd"]) + amount > money(employee["monthly_cap_usd"]):
        flags.append("monthly_cap_exceeded")
        return finish("escalate", "The reimbursable amount would exceed your remaining monthly reimbursement cap.", target="manager")
    check(8, "recommend approval")
    return finish("approve", " ".join(reasons) or "The documented expense is within the applicable policy limits.", amount=amount)


def safe_assistant_text(text, employee, directory):
    """Additional guard for internal follow-up explanations (drafts use templates)."""
    unsafe = re.search(r"\b(?:fraud|dishonest|cheat|paid|payment date|payroll date)\b|"
                       r"\b(?:will|shall)\s+(?:be\s+)?(?:pay|reimburse)|\bpayment\s+(?:on|by|within)", text, re.I)
    others = {name for name in directory if name != employee}
    names = {part.casefold() for name in others for part in name.split() if len(part) > 2}
    names -= {part.casefold() for part in employee.split()}
    if unsafe or any(re.search(r"\b" + re.escape(n) + r"\b", text, re.I) for n in names):
        return "Please see the saved recommendation and draft below. Finance Operations can explain the applicable policy and a finance reviewer makes the final decision."
    return text
