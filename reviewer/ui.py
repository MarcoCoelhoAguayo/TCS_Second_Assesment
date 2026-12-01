"""Streamlit views for the expense reviewer, following the course's ui.py layout.

The UI collects inputs and reads saved results. Agent configuration, MCP tools,
policy rules and file persistence live in their own modules.
"""
from __future__ import annotations

from datetime import date
import json

import streamlit as st

from reviewer import config, store
from reviewer.models import Claim

NEW_CLAIM = "＋ New claim"
OTHER_EMPLOYEE = "Other / directory correction"


# ---------------------------------------------------------------- agent actions
def review(claim_id: str, question: str | None = None) -> bool:
    """Run or resume one claim, showing tool progress as the SDK streams it."""
    from reviewer.agent import run_review

    with st.status("Reviewing policy and claim evidence…", expanded=True) as status:
        events = st.empty()
        calls = []

        def emit(event):
            if event["event"] == "tool_start":
                calls.append(event["tool"].replace("mcp__", "").replace("__", " · "))
                events.text("\n".join(calls))

        try:
            result = run_review(claim_id, question, root=store.ROOT, emit=emit)
            status.update(label="Recommendation saved", state="complete", expanded=False)
            st.caption(f"Run cost: ${result['run']['cost_usd'] or 0:.4f} USD")
            return True
        except Exception as exc:
            status.update(label="Review stopped", state="error")
            # SDK failures are sanitised by the runner before reaching the UI.
            st.error(
                str(exc) if isinstance(exc, (RuntimeError, ValueError)) else
                "This claim is busy or could not be reviewed. Check its audit trace and try again."
            )
            return False


# ---------------------------------------------------------------------- sidebar
def sidebar(ids: list[str], claim_labels: dict[str, str]) -> str:
    """Select a saved claim without replacing its stable id with a display label."""
    with st.sidebar:
        st.markdown("### Your review queue")
        st.caption("Saved locally · available after restart")
        choices = [NEW_CLAIM] + ids
        if st.session_state.get("open_next") in choices:
            st.session_state["selected_claim"] = st.session_state.pop("open_next")
        selection = st.selectbox(
            "Open a claim", choices, key="selected_claim",
            format_func=lambda claim_id: claim_labels.get(claim_id, claim_id),
        )
        st.divider()
        st.caption("Recommendations only. Drafts stay here until a person reviews them.")
        if not config.api_key(store.ROOT):
            st.warning("Add ANTHROPIC_API_KEY to .env to enable reviews.")
        with st.expander("Load assessment samples"):
            st.caption("Preserves the sample submission dates and fixed employee spend snapshot.")
            if st.button("Import the 10 sample claims"):
                try:
                    for row in store.read_json(store.ROOT / "data/claims.json"):
                        store.intake(store.ROOT, row, sample=True)
                    st.rerun()
                except ValueError:
                    st.error("A sample id already exists with different details. Original files were preserved.")
        return selection


# ------------------------------------------------------------------------ views
def new_claim_view(employees: dict) -> None:
    """Collect a claim; persist it only after the explicit save action."""
    st.subheader("Submit an expense")
    st.caption("Each submission becomes a separate file with a unique claim id.")
    # Ordinary widgets update immediately when the other-employee option changes.
    with st.container(border=True):
        a, b = st.columns(2)
        employee = a.selectbox("Employee", list(employees) + [OTHER_EMPLOYEE])
        other_name = (
            a.text_input("Employee name", key="other_employee_name")
            if employee == OTHER_EMPLOYEE else ""
        )
        expense_date = b.date_input("Expense date", value=date.today(), max_value=date.today())
        category = a.selectbox(
            "Category", ["meals", "travel", "equipment", "software", "entertainment", "other"],
        )
        vendor = b.text_input("Vendor")
        amount = a.number_input("Amount in original currency", min_value=0.01, step=0.01, format="%.2f")
        currency = b.text_input("Currency (3-letter code)", value="USD", max_chars=3)
        receipt_provided = a.checkbox(
            "Receipt provided to Finance", value=False,
            help="Check only if the receipt has already been provided to Finance separately. "
                 "This app does not upload or inspect receipt files.",
        )
        a.caption("Leave unchecked if no receipt has been provided.")
        approval = b.text_input("Pre-approval number (optional)")
        description = st.text_area(
            "Description and business purpose", height=145,
            placeholder="Include attendees for meals; hotel city, nights and nightly charges; "
                        "travel dates and full days for per diem. State any alcohol amount separately.",
        )
        submitted = st.button("Save claim", type="primary")
    if submitted:
        try:
            claim = store.intake(store.ROOT, {
                "employee": other_name if employee == OTHER_EMPLOYEE else employee,
                "expense_date": expense_date, "category": category, "vendor": vendor,
                "amount": str(amount), "currency": currency.strip().upper(),
                "receipt": "attached" if receipt_provided else "missing",
                "pre_approval": approval.strip() or None, "description": description,
            })
            st.session_state["open_next"] = claim.id
            st.rerun()
        except ValueError:
            st.error("Complete all required fields with a positive amount, a valid currency code and a current or past expense date.")


def result_view(claim: Claim) -> None:
    """Display the saved recommendation, draft and calculation evidence."""
    decision = store.read_json(store.claim_path(store.ROOT, "outbox", claim.id))
    detail_path = store.claim_path(store.ROOT, "outbox", claim.id, ".review.json")
    stale = not detail_path.exists() or store.read_json(detail_path).get("claim_digest") != store.digest(claim)
    if stale:
        st.warning("This saved recommendation predates the current claim details. Run a fresh review before using the draft.")
    left, right = st.columns([1, 2])
    with left:
        st.markdown("#### Recommendation")
        st.markdown(f"**{decision['decision'].replace('_', ' ').title()}**")
        st.metric("Recommended amount", f"${decision['approved_amount_usd']:,.2f} USD")
        if decision["escalate_to"] != "none":
            st.info(f"Route to: {decision['escalate_to']}\n\n{decision['escalation_reason']}")
        st.caption("Policy: " + ", ".join(decision["policy_refs"]))
        st.caption("Record flags: " + (", ".join(decision["flags"]) or "None"))
        st.download_button(
            "Download decision", json.dumps(decision, indent=2),
            file_name=f"{claim.id}.json", mime="application/json",
        )
    with right:
        st.markdown("#### Draft to employee")
        st.caption("For human review · nothing is sent automatically")
        st.text(decision["reply_to_employee"])
    if detail_path.exists():
        with st.expander("Policy checks and calculation evidence"):
            st.json(store.read_json(detail_path))


def chat_view(claim_id: str, state: dict) -> None:
    """Show the persisted transcript and send follow-ups to its native SDK session."""
    if not state["session_id"]:
        return
    st.divider()
    st.markdown("#### Discuss this claim")
    st.caption("Conversation and tool context resume after a full app restart. New expense facts are rechecked against policy.")
    for message in state["messages"]:
        with st.chat_message(message["role"]):
            st.write(message["content"])
    question = st.chat_input("Ask why, what is missing, or provide an update…")
    if question and review(claim_id, question):
        st.rerun()


def claim_view(claim_id: str) -> None:
    """Open one saved claim, with its result, follow-ups and audit trail."""
    claim = store.load_claim(store.ROOT, claim_id)
    st.subheader(f"{claim.id} · {claim.employee}")
    st.caption(f"{claim.vendor}  ·  {claim.expense_date}  ·  {claim.amount:.2f} {claim.currency}")
    with st.expander("Original claim and current details"):
        st.json(claim.model_dump(mode="json"))
    path = store.claim_path(store.ROOT, "outbox", claim_id)
    if st.button("Review claim" if not path.exists() else "Run a fresh review", type="primary"):
        if review(claim_id):
            st.rerun()
    if path.exists():
        result_view(claim)
    state = store.session(store.ROOT, claim_id)
    chat_view(claim_id, state)
    log_path = store.claim_path(store.ROOT, "logs", claim_id, ".jsonl")
    if log_path.exists():
        with st.expander("Tool-call audit trail"):
            st.code(log_path.read_text(encoding="utf-8"), language="json")
            st.download_button("Download tool trace", log_path.read_bytes(), file_name=f"{claim_id}.jsonl")
    if state["runs"]:
        cost = sum(run.get("cost_usd") or 0 for run in state["runs"])
        st.caption(f"Model: {config.MODEL} · Total recorded cost: ${cost:.4f} USD")


# ------------------------------------------------------------------------- main
def main() -> None:
    """Compose the page on each Streamlit rerun; imports perform no UI actions."""
    st.set_page_config(page_title="Expense Desk | Finance Operations", page_icon="◈", layout="wide")
    st.markdown("""<style>
      .stApp {background: #f6f7fb;}
      .block-container {padding-top: 2.5rem; max-width: 1200px;}
      h1, h2, h3 {letter-spacing: -0.035em; color: #142640;}
      [data-testid="stSidebar"] {background: #eaf0f6;}
      [data-testid="stMetric"] {background: white; padding: 1rem; border-radius: 12px; border: 1px solid #e3e8f0;}
      .eyebrow {color:#516b8f; font-size: .78rem; letter-spacing:.14em; font-weight:700;}
      div.stButton > button[kind="primary"] {background:#204d83; border-color:#204d83;}
    </style>""", unsafe_allow_html=True)
    st.markdown('<div class="eyebrow">FINANCE OPERATIONS / REVIEW WORKSPACE</div>', unsafe_allow_html=True)
    st.title("Expense Desk")

    employees = store.read_json(store.ROOT / "data/employees.json")
    paths = sorted((store.ROOT / "inbox").glob("*.json"))
    ids = [path.stem for path in paths]
    claim_labels = {}
    for path in paths:
        try:
            claim = store.load_claim(store.ROOT, path.stem)
            claim_labels[path.stem] = f"{claim.employee} · {claim.vendor} · {claim.id}"
        except (ValueError, OSError):
            claim_labels[path.stem] = path.stem
    selection = sidebar(ids, claim_labels)
    reviewed = sum(store.claim_path(store.ROOT, "outbox", claim_id).exists() for claim_id in ids)
    cols = st.columns(3)
    cols[0].metric("Claims in inbox", len(ids))
    cols[1].metric("Recommendations saved", reviewed)
    cols[2].metric("Awaiting review", len(ids) - reviewed)
    st.write("")

    if selection == NEW_CLAIM:
        new_claim_view(employees)
    else:
        claim_view(selection)


if __name__ == "__main__":
    main()
