"""Module 1: enquiry management."""
from __future__ import annotations

import pandas as pd
import streamlit as st
from sqlalchemy import select

from core.config import fmt
from core.db import session_scope
from core.models import Enquiry, RawMessage
from core.schemas import CATEGORIES, CONTACT_FIELDS, PRIORITIES
from services import followup, intake
from ui import common


def _detail(enquiry_id: int) -> None:
    e = common.get_enquiry(enquiry_id)
    st.subheader(f"{e.ref} - {e.company or e.name or e.email or 'Unknown sender'}")
    a, b, c, d = st.columns(4)
    a.metric("Priority", e.priority)
    b.metric("Category", e.category)
    c.metric("Salesperson", e.owner.name if e.owner else "-")
    d.metric("Next follow-up", fmt(e.next_followup_date, "%d %b %Y") if e.deal_status == "Open" else f"Deal {e.deal_status}")
    st.write(f"**Why this priority:** {e.priority_reason}")
    if e.missing_fields:
        st.info("Missing (not guessed): " + ", ".join(common.FIELD_NAMES[f] for f in e.missing_fields))
    left, right = st.columns(2)
    with left:
        with st.form(f"edit_{e.id}"):
            st.markdown("**Details**")
            values = {f: st.text_input(common.FIELD_NAMES[f] + (" (missing)" if f in e.missing_fields else ""),
                                       getattr(e, f) or "") for f in CONTACT_FIELDS}
            x, y = st.columns(2)
            category = x.selectbox("Category", CATEGORIES, CATEGORIES.index(e.category))
            priority = y.selectbox("Priority", PRIORITIES, PRIORITIES.index(e.priority))
            people = {u.id: u.name for u in common.users()}
            if e.owner and e.owner_id not in people:
                people[e.owner.id] = f"{e.owner.name} (inactive)"
            owner = st.selectbox("Salesperson", list(people), list(people).index(e.owner_id) if e.owner_id else None,
                                 format_func=lambda i: people[i])
            if st.form_submit_button("Save changes", type="primary"):
                followup.update_lead(e.id, common.actor(), **values, category=category, priority=priority, owner_id=owner)
                common.flash(f"{e.ref} updated.")
                st.rerun()
        st.caption(f"Came from: {e.source} | Read by: {common.made_by(e.ai_mode)}")
    with right:
        st.markdown("**Email draft waiting for approval**")
        draft = common.pending_draft(enquiry_id=e.id)
        if draft:
            common.draft_editor(draft, "enq")
        else:
            st.caption("No draft is waiting. Create one on the Follow-ups page.")
    with st.expander("Conversation", expanded=True):
        common.conversation(e.id)


def _form() -> None:
    st.caption("This form behaves like the website form. Only the message is required, so you can see how missing details are flagged.")
    with st.form("web_form", clear_on_submit=True):
        a, b = st.columns(2)
        data = {"name": a.text_input("Name"), "company": b.text_input("Company"), "email": a.text_input("Email"),
                "country": b.text_input("Country"), "mobile": a.text_input("Mobile"), "machine_type": b.text_input("Machine type"),
                "message": st.text_area("Message", height=120)}
        sent = st.form_submit_button("Submit enquiry", type="primary")
    if not sent:
        return
    if not data["message"].strip():
        st.info("Please enter a message.")
        return
    result = intake.capture_form("web_form", data)
    if result.duplicate:
        st.info("This is a duplicate of a recent enquiry. It was logged, but no second lead was created.")
        return
    with st.spinner("Saved. Analysing..."):
        enquiry_id = intake.process(result.raw_id)
    if enquiry_id:
        st.session_state["enq_open"] = enquiry_id
        common.flash(f"Enquiry ENQ-{enquiry_id:04d} created. It is open in the enquiry list.")
        st.rerun()
    st.info("The message is saved, but it could not be processed yet. It is in the retry queue.")


def _list() -> None:
    with session_scope() as s:
        rows = list(s.scalars(select(Enquiry).order_by(Enquiry.enquiry_date.desc())))
    a, b, c, d = st.columns([2, 1, 1, 1])
    text = a.text_input("Search", placeholder="Name, company, country, machine").lower()
    category = b.selectbox("Category", ["All", *CATEGORIES], key="f_cat")
    priority = c.selectbox("Priority", ["All", *PRIORITIES], key="f_pri")
    missing = d.selectbox("Details", ["All", "With missing details"], key="f_miss")
    rows = [e for e in rows if (category == "All" or e.category == category) and (priority == "All" or e.priority == priority)
            and (missing == "All" or e.missing_fields)
            and text in " ".join(str(getattr(e, f) or "") for f in CONTACT_FIELDS).lower() + e.ref.lower()]
    data = [{"Ref": e.ref, "Date": fmt(e.enquiry_date), "Name": e.name or "", "Company": e.company or "", "Email": e.email or "",
             "Country": e.country or "", "Mobile": e.mobile or "", "Machine": e.machine_type or "", "Category": e.category,
             "Priority": e.priority, "Reason": e.priority_reason,
             "Salesperson": e.owner.name if e.owner else "", "Lead": e.lead_category, "Deal": e.deal_status,
             "Missing": ", ".join(common.FIELD_NAMES[f] for f in e.missing_fields)} for e in rows]
    if not rows:
        st.info("No enquiries match these filters.")
        return
    safe = pd.DataFrame(data).map(followup.csv_safe)
    st.download_button("Download CSV", safe.to_csv(index=False).encode("utf-8-sig"), "enquiries.csv", "text/csv")
    short = [{"id": e.id, "Ref": e.ref, "Date": fmt(e.enquiry_date, "%d %b"), "Customer": e.company or e.name or e.email or "Unknown",
              "Country": e.country or "-", "Type": e.category, "Priority": e.priority, "Salesperson": e.owner.name if e.owner else "-",
              "Missing": str(len(e.missing_fields) or "")} for e in rows]
    picked = common.pick(short, "enq", red=lambda r: r["Priority"] == "High")
    if picked:
        _detail(picked)


def _raw() -> None:
    st.caption("Every message is stored here before any processing. Nothing is deleted.")
    with session_scope() as s:
        rows = list(s.scalars(select(RawMessage).order_by(RawMessage.id.desc()).limit(200)))
    common.table([{"ID": f"RAW-{r.id}", "Received": fmt(r.received_at), "Source": r.source, "From": r.sender_email,
                   "Subject": r.subject, "Status": r.status, "Duplicate of": f"RAW-{r.duplicate_of}" if r.duplicate_of else "",
                   "Tries": r.attempts, "Error": r.last_error or ""} for r in rows])


def render() -> None:
    common.header("Enquiries", "Every customer enquiry, with the details we found, its priority and its salesperson.")
    listing, form, raw = st.tabs(["All enquiries", "Add an enquiry", "Original messages"])
    with form:
        _form()
    with listing:
        _list()
    with raw:
        _raw()
