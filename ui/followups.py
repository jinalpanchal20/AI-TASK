"""Module 2: sales follow-up."""
from __future__ import annotations

from datetime import datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st
from sqlalchemy import select

from core.config import fmt, settings, to_local
from core.db import session_scope
from core.models import Enquiry, Notification, User
from core.schemas import LEAD_CATEGORIES
from services import followup, intake
from ui import common


def _status_buttons(e: Enquiry) -> None:
    st.markdown("**Deal status**")
    if e.suggested_deal_status:
        st.info(f"The last reply suggests this deal is **{e.suggested_deal_status}**. Please confirm.")
    a, b, c = st.columns(3)
    for column, status in ((a, "Won"), (b, "Lost"), (c, "Open")):
        if column.button(f"Mark {status}", key=f"deal_{status}_{e.id}", disabled=e.deal_status == status, width="stretch"):
            followup.update_lead(e.id, common.actor(), deal_status=status)
            common.flash(f"{e.ref} marked {status}.")
            st.rerun()


def _edit(e: Enquiry) -> None:
    with st.form(f"lead_{e.id}"):
        lead = st.selectbox("Lead category", LEAD_CATEGORIES, LEAD_CATEGORIES.index(e.lead_category))
        due = st.date_input("Next follow-up date", to_local(e.next_followup_date).date() if e.next_followup_date else "today")
        if st.form_submit_button("Save"):
            changes: dict = {"lead_category": lead}
            if not e.next_followup_date or due != to_local(e.next_followup_date).date():
                local = datetime.combine(due, time(10), ZoneInfo(settings.timezone))
                changes["next_followup_date"] = local.astimezone(timezone.utc).replace(tzinfo=None)
            followup.update_lead(e.id, common.actor(), **changes)
            common.flash(f"{e.ref} updated.")
            st.rerun()


def _lead(enquiry_id: int, key: str) -> None:
    e = common.get_enquiry(enquiry_id)
    st.subheader(f"{e.ref} - {e.company or e.name or e.email or 'Unknown sender'}")
    cols = [*st.columns(3), *st.columns(3)]
    for col, (name, value) in zip(cols, [("Enquiry date", fmt(e.enquiry_date, "%d %b")),
                                         ("Last contact", fmt(e.last_communication_date, "%d %b")),
                                         ("Next follow-up", fmt(e.next_followup_date, "%d %b")),
                                         ("Unanswered", f"{e.attempts} of {settings.max_attempts}"),
                                         ("Lead", e.lead_category), ("Deal", e.deal_status)]):
        col.metric(name, value)
    if e.next_action:
        st.info(f"**Suggested next action:** {e.next_action}")
    left, right = st.columns(2)
    with left:
        _status_buttons(e)
        _edit(e)
        with st.form(f"call_{e.id}", clear_on_submit=True):
            st.markdown("**Record a phone call**")
            note = st.text_input("What was said")
            answered = st.checkbox("The customer answered")
            if st.form_submit_button("Save call") and note.strip():
                followup.log_manual_contact(e.id, note, answered, common.actor())
                common.flash("Call recorded and next follow-up date set.")
                st.rerun()
        with st.form(f"reply_{e.id}", clear_on_submit=True):
            st.markdown("**Add a customer reply**")
            st.caption("Replies from Gmail arrive automatically. Paste one here for a demo, or if it came by WhatsApp.")
            text = st.text_area("Reply text", placeholder="Can you offer a better discount?")
            if st.form_submit_button("Analyse reply") and text.strip():
                result = intake.capture("email", sender_email=e.email or "", sender_name=e.name or "", subject="Re: your enquiry",
                                        body=text, payload={"enquiry_id": e.id})
                if result.duplicate:
                    common.flash("This reply was already added.")
                else:
                    with st.spinner("Analysing..."):
                        done = intake.process(result.raw_id)
                    common.flash("Reply analysed. The lead and the draft were updated." if done else
                                 "The reply is saved and will be processed from the retry queue.")
                st.rerun()
    with right:
        st.markdown("**Follow-up email**")
        draft = common.pending_draft(enquiry_id=e.id)
        if e.deal_status == "Open" and st.button("Write a new follow-up from the history", key=f"gen_{key}_{e.id}", width="stretch"):
            try:
                with st.spinner("Writing..."):
                    followup.create_followup_draft(e.id, common.actor())
                common.flash("Draft ready for approval.")
                st.rerun()
            except ValueError as exc:
                st.info(str(exc))
        if draft:
            common.draft_editor(draft, key)
        else:
            st.caption("No draft is waiting.")
    with st.expander("Full conversation", expanded=True):
        common.conversation(e.id)


def _pending() -> None:
    people = {0: "All salespeople", **{u.id: u.name for u in common.users("sales")}}
    owner = st.selectbox("Salesperson", list(people), format_func=lambda i: people[i], key="fu_owner")
    rows = followup.pending_rows(owner_id=owner or None)
    a, b, c = st.columns(3)
    a.metric("Due today or overdue", len(rows), border=True)
    b.metric("Overdue", sum(r["Days overdue"] > 0 for r in rows), border=True)
    c.metric("Escalated to manager", sum(bool(r["Escalated"]) for r in rows), border=True)
    if st.toggle("Show all leads, not only those due", key="fu_all", value=not rows):
        with session_scope() as s:
            rows = [{"id": e.id, "Ref": e.ref, "Company": e.company or e.name or "-", "Priority": e.priority, "Lead": e.lead_category,
                     "Salesperson": e.owner.name if e.owner else "-", "Due": fmt(e.next_followup_date, "%d %b %Y"), "Days overdue": 0,
                     "Escalated": ""} for e in s.scalars(select(Enquiry).order_by(Enquiry.id.desc())) if not owner or e.owner_id == owner]
    if not rows:
        st.info("No follow-ups are due.")
        return
    columns = ["id", "Ref", "Company", "Priority", "Lead", "Salesperson", "Due", "Days overdue", "Escalated"]
    picked = common.pick([{k: r[k] for k in columns} for r in rows], "fu", red=lambda r: r["Priority"] == "High" and r["Days overdue"] > 0)
    if picked:
        _lead(picked, "fu")


def _review() -> None:
    st.caption(f"Leads that did not answer {settings.max_attempts} attempts. The manager decides what happens next.")
    with session_scope() as s:
        rows = list(s.scalars(select(Enquiry).where(Enquiry.manager_review, Enquiry.deal_status == "Open")))
    if not rows:
        st.info("Nothing is waiting for review.")
    for e in rows:
        with st.container(border=True):
            st.markdown(f"**{common.label(e)}**")
            st.caption(f"Owner: {e.owner.name if e.owner else '-'} | Attempts: {e.attempts} | Last contact: {fmt(e.last_communication_date)}")
            people = {u.id: u.name for u in common.users("sales")}
            a, b, c, d = st.columns([2, 1, 1, 1], vertical_alignment="bottom")
            new_owner = a.selectbox("Assign to", list(people), list(people).index(e.owner_id) if e.owner_id in people else 0,
                                    format_func=lambda i: people[i], key=f"mr_owner_{e.id}")
            if b.button("Reassign", key=f"mr_assign_{e.id}", width="stretch"):
                followup.update_lead(e.id, common.actor(), owner_id=new_owner)
                followup.restart_followups(e.id, common.actor())
                common.flash(f"{e.ref} assigned to {people[new_owner]}.")
                st.rerun()
            if c.button("Keep trying", key=f"mr_keep_{e.id}", width="stretch"):
                followup.restart_followups(e.id, common.actor())
                common.flash(f"{e.ref} is back in the follow-up list.")
                st.rerun()
            if d.button("Close as Lost", key=f"mr_lost_{e.id}", width="stretch"):
                followup.update_lead(e.id, common.actor(), deal_status="Lost")
                common.flash(f"{e.ref} closed as Lost.")
                st.rerun()


def _reminders() -> None:
    if st.button("Check reminders and escalations now"):
        n = followup.sweep()
        common.flash(f"{n['reminders']} new reminders, {n['escalated']} escalations, {n['no_response']} moved to manager review.")
        st.rerun()
    with session_scope() as s:
        rows = s.execute(select(Notification, User.name).outerjoin(User, User.id == Notification.user_id)
                         .order_by(Notification.id.desc()).limit(200)).all()
    common.table([{"Time": fmt(n.created_at), "For": who or "-", "Type": n.kind.replace("_", " "), "Message": n.message} for n, who in rows])


def _report() -> None:
    st.caption(f"Created automatically each day after {settings.report_hour}:00. The email versions wait for approval on the Emails page.")
    if st.button("Create today's report now", type="primary"):
        st.session_state["report_path"] = followup.daily_report(force=True)
        common.flash("Report created. The email drafts are on the Emails page.")
        st.rerun()
    rows = followup.pending_rows()
    common.table([{k: r[k] for k in ("Ref", "Company", "Priority", "Salesperson", "Due", "Days overdue")} for r in rows])
    files = sorted(settings.out_dir.glob("pending_followups_*.csv"), reverse=True) if settings.out_dir.exists() else []
    if files:
        chosen: Path = st.selectbox("Saved reports", files, format_func=lambda p: p.name)
        st.download_button("Download CSV", chosen.read_bytes(), chosen.name, "text/csv")


def render() -> None:
    common.header("Follow-ups", "Customers to contact today, with a ready-made message for each.")
    tabs = st.tabs(["To do", "Manager review", "Reminders", "Daily report"])
    for tab, page in zip(tabs, (_pending, _review, _reminders, _report)):
        with tab:
            page()
