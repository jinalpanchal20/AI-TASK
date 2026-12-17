"""Module 4: emails that sort and answer themselves, and the approvals for everything else."""
from __future__ import annotations

from typing import Optional

import streamlit as st
from sqlalchemy import select

from core.config import fmt
from core.db import session_scope
from core.models import Draft, EmailItem, RawMessage
from core.rules import EMAIL_RE, SAFETY, find_hit
from core.schemas import DEPARTMENTS, MANUAL_REVIEW
from services import chatbot, drafts, inbox, intake
from ui import common


def is_urgent(item: EmailItem) -> bool:
    return item.urgency == "High" and item.is_complaint


def reply_status(item: EmailItem, draft: Optional[Draft]) -> str:
    """What happened to the reply, in plain words. The draft is the latest one for this email."""
    note = item.reply_note or ""
    if draft is not None and draft.status in drafts.OPEN_STATES:
        return "Needs approval"
    if note.startswith("No reply"):
        return "No reply needed"
    if note.startswith("Sent"):
        return "Sent automatically"
    if draft is not None and draft.status in ("sent", "simulated"):
        return f"Approved by {draft.approved_by}"
    return {"rejected": "Rejected", "sending": "Check sent mail", "superseded": "Replaced by a newer draft"}.get(
        draft.status if draft else "", "No reply needed")


def _load() -> list[tuple[EmailItem, RawMessage, Optional[Draft]]]:
    with session_scope() as s:
        latest = {d.email_item_id: d for d in s.scalars(select(Draft).where(Draft.email_item_id.is_not(None)).order_by(Draft.id))}
        rows = [(i, r, latest.get(i.id)) for i, r in s.execute(
            select(EmailItem, RawMessage).join(RawMessage, RawMessage.id == EmailItem.raw_id).order_by(RawMessage.received_at.desc()))]
    # Urgent emails that still wait come first, then the newest
    return sorted(rows, key=lambda x: not (is_urgent(x[0]) and reply_status(x[0], x[2]) == "Needs approval"))


def _detail(item: EmailItem, raw: RawMessage, draft: Optional[Draft]) -> None:
    st.subheader(raw.subject or "(no subject)")
    if is_urgent(item):
        common.urgent(f"URGENT COMPLAINT: {item.urgency_reason}")
    if item.reply_note:
        st.info(item.reply_note)
    cols = st.columns(4)
    for col, (name, value) in zip(cols, [("Department", item.queue), ("Priority", item.urgency), ("Certainty", f"{item.confidence:.0%}"),
                                         ("Read by", common.made_by(item.ai_mode))]):
        col.metric(name, value)
    st.write("**Summary:**", item.summary)
    st.write("**Customer needs:**", item.requirement)
    st.write("**Why this priority:**", item.urgency_reason)
    left, right = st.columns(2)
    with left, st.container(border=True):
        st.markdown("**Email received**")
        st.caption(f"{raw.sender_name or raw.sender_email} | {fmt(raw.received_at)}" + (f" | ENQ-{item.enquiry_id:04d}" if item.enquiry_id else ""))
        st.text(raw.body)
    with right:
        if draft and draft.status in drafts.OPEN_STATES:
            common.draft_editor(draft, "mail")
        elif draft:
            with st.container(border=True):
                st.markdown(f"**Reply: {reply_status(item, draft)}**")
                st.caption(f"To {draft.to_email} | Written by: {draft.note.rstrip('. ')}")
                st.text(draft.body)
    x, y, z = st.columns([2, 1, 1], vertical_alignment="bottom")
    target = x.selectbox("Wrong department? Choose another", DEPARTMENTS, DEPARTMENTS.index(item.department), key=f"dept_{item.id}")
    if y.button("Move", key=f"move_{item.id}", width="stretch", disabled=item.queue == target):
        intake.reroute(item.id, target, common.actor())
        common.flash(f"Moved to {target}.")
        st.rerun()
    if item.department in ("Service", "Spare Parts") and z.button("Create ticket", key=f"ticket_{item.id}", width="stretch"):
        ref = chatbot.ticket_from_email(raw.sender_name, raw.sender_email, raw.body,
                                        "Spare Parts" if item.department == "Spare Parts" else "Technical Issue",
                                        bool(find_hit(raw.body, SAFETY)), common.actor())
        common.flash(f"Ticket {ref} created.")
        st.rerun()


def _write_own() -> None:
    with st.form("own_email"):
        a, b = st.columns(2)
        name = a.text_input("Customer name", "Demo Customer")
        sender = b.text_input("Customer email", "customer@demo.example")
        subject = st.text_input("Subject", "Product catalogue")
        body = st.text_area("Email text", "Hello, please send me your product catalogue and general information.", height=110)
        if st.form_submit_button("Send this test email to the system"):
            if not EMAIL_RE.fullmatch(sender.strip()) or not body.strip():
                st.info("Enter a valid email address and a text.")
                return
            with st.spinner("The email is arriving..."):
                common.show_result(inbox.simulate(name, sender.strip(), subject, body))
            st.rerun()


def _other_approvals() -> None:
    """Follow-ups, website replies and reports. Email replies are approved in the email itself."""
    with session_scope() as s:
        waiting = list(s.scalars(select(Draft).where(Draft.status.in_(drafts.OPEN_STATES), Draft.email_item_id.is_(None)).order_by(Draft.id.desc())))
        done = list(s.scalars(select(Draft).where(Draft.status.in_(("sent", "simulated", "rejected", "sending"))).order_by(Draft.decided_at.desc()).limit(50)))
    with st.expander(f"Other messages to approve: follow-ups, website replies and reports ({len(waiting)})"):
        if waiting:
            names = {"followup": "Follow-up", "reply": "Website reply", "report": "Daily report", "reminder": "Team reminder"}
            picked = common.pick([{"id": d.id, "Type": names.get(d.kind, d.kind), "To": d.to_email, "Subject": d.subject} for d in waiting], "other")
            if picked:
                common.draft_editor(next(d for d in waiting if d.id == picked), "other")
        else:
            st.caption("Nothing is waiting.")
    with st.expander("Sent and rejected messages"):
        common.table([{"Time": fmt(d.decided_at, "%d %b %H:%M"), "Result": {"simulated": "Recorded, not really sent", "sending": "Interrupted, check sent mail"}
                      .get(d.status, d.status.capitalize()), "By": d.approved_by, "To": d.to_email, "Subject": d.subject} for d in done])


def render() -> None:
    common.header("Emails", "New emails are sorted and answered automatically. Sensitive ones wait here for your approval.")
    a, _ = st.columns([1, 2])
    with a:
        common.simulate_button("mail_sim")
    with st.expander("Write your own test email"):
        _write_own()
    rows = _load()
    status = {i.id: reply_status(i, d) for i, _, d in rows}
    a, b, c = st.columns(3)
    a.metric("Emails received", len(rows), border=True)
    b.metric("Sent automatically", sum(v == "Sent automatically" for v in status.values()), border=True)
    c.metric("Need your approval", sum(v == "Needs approval" for v in status.values()), border=True)
    urgent = sum(is_urgent(i) and status[i.id] == "Needs approval" for i, _, _ in rows)
    if urgent:
        common.urgent(f"{urgent} urgent complaint(s), shown first.")
    if rows:
        views = ["All", "Needs approval", *DEPARTMENTS, MANUAL_REVIEW]
        view = st.segmented_control("Show", views, default="All", key="mail_view") or "All"
        shown = [x for x in rows if view in ("All", x[0].queue, status[x[0].id])]
        picked = common.pick([{"id": i.id, "Time": fmt(r.received_at, "%d %b %H:%M"), "From": (r.sender_name or r.sender_email)[:22], "Subject": common.short(r.subject, 34),
                               "Department": i.queue, "Priority": i.urgency, "Reply": status[i.id], "Read by": common.made_by(i.ai_mode)}
                              for i, r, _ in shown], "mail", red=lambda r: is_urgent(next(i for i, _, _ in rows if i.id == r["id"])))
        if picked:
            _detail(*next(x for x in shown if x[0].id == picked))
    else:
        st.info("No emails yet. Click **Simulate incoming email**.")
    _other_approvals()
