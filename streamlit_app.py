from datetime import date
import json

import streamlit as st

from reviewer.agent import MODEL, api_key, run_review
from reviewer.storage import ROOT, claim_path, intake, load_claim, read_json, session
from reviewer.tools import digest

st.set_page_config(page_title="Expense Desk | Finance Operations", page_icon="◈", layout="wide")
st.markdown("""<style>
  .stApp {background: #f6f7fb;}
  .block-container {padding-top: 2.5rem; max-width: 1200px;}
  h1, h2, h3 {letter-spacing: -0.035em; color: #142640;}
  [data-testid="stSidebar"] {background: #eaf0f6;}
  [data-testid="stMetric"] {background: white; padding: 1rem; border-radius: 12px; border: 1px solid #e3e8f0;}
  .eyebrow {color:#516b8f; font-size: .78rem; letter-spacing:.14em; font-weight:700;}
  .hero-note {color:#52627a; max-width: 720px; margin-bottom: 1.6rem;}
  div.stButton > button[kind="primary"] {background:#204d83; border-color:#204d83;}
</style>""", unsafe_allow_html=True)

st.markdown('<div class="eyebrow">FINANCE OPERATIONS / REVIEW WORKSPACE</div>', unsafe_allow_html=True)
st.title("Expense Desk")
st.markdown('<div class="hero-note">A clear recommendation for every claim, with the policy and calculations behind it. A finance reviewer makes the final decision.</div>', unsafe_allow_html=True)

employees = read_json(ROOT / "data/employees.json")
paths = sorted((ROOT / "inbox").glob("*.json"))
ids = [p.stem for p in paths]
reviewed = [cid for cid in ids if claim_path(ROOT, "outbox", cid).exists()]

with st.sidebar:
    st.markdown("### Your review queue")
    st.caption("Saved locally · available after restart")
    choices = ["＋ New claim"] + ids
    if st.session_state.get("open_next") in choices:
        st.session_state["selected_claim"] = st.session_state.pop("open_next")
    selection = st.selectbox("Open a claim", choices, key="selected_claim")
    st.divider()
    st.caption("Recommendations only. Drafts stay here until a person reviews them.")
    if not api_key(ROOT):
        st.warning("Add ANTHROPIC_API_KEY to .env to enable reviews.")
    with st.expander("Load assessment samples"):
        st.caption("Preserves the sample submission dates and fixed employee spend snapshot.")
        if st.button("Import the 10 sample claims"):
            try:
                for row in read_json(ROOT / "data/claims.json"):
                    intake(ROOT, row, sample=True)
                st.rerun()
            except ValueError:
                st.error("A sample id already exists with different details. Original files were preserved.")

cols = st.columns(3)
cols[0].metric("Claims in inbox", len(ids))
cols[1].metric("Recommendations saved", len(reviewed))
cols[2].metric("Awaiting review", len(ids) - len(reviewed))
st.write("")


def review(claim_id, question=None):
    with st.status("Reviewing policy and claim evidence…", expanded=True) as status:
        events = st.empty()
        calls = []

        def emit(event):
            if event["event"] == "tool_start":
                calls.append(event["tool"].replace("mcp__", "").replace("__", " · "))
                events.text("\n".join(calls))
        try:
            result = run_review(claim_id, question, emit=emit)
            status.update(label="Recommendation saved", state="complete", expanded=False)
            st.caption(f"Run cost: ${result['run']['cost_usd'] or 0:.4f} USD")
            return True
        except Exception as exc:
            status.update(label="Review stopped", state="error")
            # The runner sanitises SDK failures; do not expose raw exception/environment details.
            st.error(str(exc) if isinstance(exc, (RuntimeError, ValueError)) else "This claim is busy or could not be reviewed. Check its audit trace and try again.")
            return False


if selection == "＋ New claim":
    st.subheader("Submit an expense")
    st.caption("Each submission becomes a separate file with a unique claim id.")
    with st.form("claim_intake"):
        a, b = st.columns(2)
        employee = a.selectbox("Employee", list(employees) + ["Other / directory correction"])
        other_name = a.text_input("Employee name if other")
        expense_date = b.date_input("Expense date", value=date.today(), max_value=date.today())
        category = a.selectbox("Category", ["meals", "travel", "equipment", "software", "entertainment", "other"])
        vendor = b.text_input("Vendor")
        amount = a.number_input("Amount in original currency", min_value=0.01, step=0.01, format="%.2f")
        currency = b.text_input("Currency (3-letter code)", value="USD", max_chars=3)
        receipt = a.selectbox("Receipt status", ["attached", "missing"])
        approval = b.text_input("Pre-approval number (optional)")
        description = st.text_area("Description and business purpose", height=145,
            placeholder="Include attendees for meals; hotel city, nights and nightly charges; travel dates and full days for per diem. State any alcohol amount separately.")
        st.caption("Receipt status records the clerk's declaration. This application does not inspect receipt images.")
        submitted = st.form_submit_button("Save claim", type="primary")
    if submitted:
        try:
            claim = intake(ROOT, {"employee": other_name if employee == "Other / directory correction" else employee,
                                  "expense_date": expense_date, "category": category, "vendor": vendor,
                                  "amount": str(amount), "currency": currency.strip().upper(),
                                  "receipt": receipt, "pre_approval": approval.strip() or None, "description": description})
            st.session_state["open_next"] = claim.id
            st.rerun()
        except ValueError:
            st.error("Complete all required fields with a positive amount, a valid currency code and a current or past expense date.")
else:
    claim = load_claim(ROOT, selection)
    st.subheader(f"{claim.id} · {claim.employee}")
    st.caption(f"{claim.vendor}  ·  {claim.expense_date}  ·  {claim.amount:.2f} {claim.currency}")
    with st.expander("Original claim and current details"):
        st.json(claim.model_dump(mode="json"))
    path = claim_path(ROOT, "outbox", selection)
    if st.button("Review claim" if not path.exists() else "Run a fresh review", type="primary"):
        if review(selection):
            st.rerun()
    if path.exists():
        decision = read_json(path)
        detail_path = claim_path(ROOT, "outbox", selection, ".review.json")
        stale = not detail_path.exists() or read_json(detail_path).get("claim_digest") != digest(claim)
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
            st.download_button("Download decision", json.dumps(decision, indent=2), file_name=f"{selection}.json", mime="application/json")
        with right:
            st.markdown("#### Draft to employee")
            st.caption("For human review · nothing is sent automatically")
            st.text(decision["reply_to_employee"])
        if detail_path.exists():
            with st.expander("Policy checks and calculation evidence"):
                st.json(read_json(detail_path))
    state = session(ROOT, selection)
    if state["session_id"]:
        st.divider()
        st.markdown("#### Discuss this claim")
        st.caption("Conversation and tool context resume after a full app restart. New expense facts are rechecked against policy.")
        for message in state["messages"]:
            with st.chat_message(message["role"]):
                st.write(message["content"])
        question = st.chat_input("Ask why, what is missing, or provide an update…")
        if question and review(selection, question):
            st.rerun()
    log_path = claim_path(ROOT, "logs", selection, ".jsonl")
    if log_path.exists():
        with st.expander("Tool-call audit trail"):
            st.code(log_path.read_text(encoding="utf-8"), language="json")
            st.download_button("Download tool trace", log_path.read_bytes(), file_name=f"{selection}.jsonl")
    if state["runs"]:
        st.caption(f"Model: {MODEL} · Total recorded cost: ${sum(r.get('cost_usd') or 0 for r in state['runs']):.4f} USD")
