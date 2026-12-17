"""Shared UI parts."""
from __future__ import annotations

import html
from typing import Any, Callable, Optional

import pandas as pd
import streamlit as st
from sqlalchemy import func, select

from core.config import fmt, settings
from core.db import session_scope
from core.models import AuditLog, Draft, EmailItem, Enquiry, User
from services import drafts, followup, inbox, intake, jobs

REFRESH_SECONDS = 5
CSS = """<style>
[data-testid="stMetricValue"] { font-size: 2.1rem; font-weight: 600; color: #191919; }
[data-testid="stMetricLabel"] p { font-size: 1rem; color: #555; }
.block-container { padding-top: 3rem; max-width: 1180px; }
.urgent { background: #fdecec; border-left: 5px solid #dc3c3d; color: #9b1c1d; padding: 10px 14px; border-radius: 6px;
          margin-bottom: 10px; font-weight: 600; }
</style>"""
FIELD_NAMES = {"name": "Name", "company": "Company", "email": "Email", "country": "Country", "mobile": "Mobile",
               "machine_type": "Machine type"}


def users(role: Optional[str] = None) -> list[User]:
    with session_scope() as s:
        q = select(User).where(User.active).order_by(User.id)
        return list(s.scalars(q.where(User.role == role) if role else q))


def actor() -> str:
    return str(st.session_state.get("actor", ""))


def header(title: str, line: str) -> None:
    """Page title with one line that says what the page does."""
    st.title(title)
    st.caption(line)


def urgent(text: str) -> None:
    """The only red box in the app. Text is escaped because it can contain customer words."""
    st.markdown(f'<div class="urgent">{html.escape(text)}</div>', unsafe_allow_html=True)


def short(text: str, length: int) -> str:
    return text if len(text) <= length else text[:length - 3].rstrip() + "..."


def made_by(mode: str) -> str:
    """Gemini or Rules. Older records carry extra words in brackets."""
    return (mode or "-").split(" (")[0]


def _latest() -> int:
    with session_scope() as s:
        return s.scalar(select(func.max(AuditLog.id))) or 0


def auto_refresh() -> None:
    """Redraw the page only when something new happened, so typing is not interrupted."""
    st.session_state["seen"] = _latest()

    @st.fragment(run_every=REFRESH_SECONDS)
    def watch() -> None:
        if _latest() != st.session_state.get("seen"):
            st.rerun()
        check = jobs.last_runs.get("Read Gmail inbox")
        if not settings.gmail_ready:
            st.caption("Gmail: not connected. Use the simulate button.")
        elif check and "FAILED" in check:
            st.caption(f"Gmail: cannot connect. {check}")
        else:
            st.caption(f"Gmail: checked every {settings.poll_seconds} s. Last check {check or 'starting'}")

    watch()


def pick(rows: list[dict[str, Any]], key: str, red: Optional[Callable[[dict[str, Any]], bool]] = None, height: int = 330) -> Optional[int]:
    """Short table. Clicking a row opens its details. Returns the id of the open row.

    The id is remembered, not the row number, so new rows on top do not change what is open."""
    ids = [r["id"] for r in rows]
    widget = f"{key}_{hash(tuple(ids))}"
    opened = f"{key}_open"

    def clicked() -> None:
        chosen = st.session_state[widget]["selection"]["rows"]
        st.session_state[opened] = ids[chosen[0]] if chosen else None

    frame = pd.DataFrame([{k: v for k, v in r.items() if k != "id"} for r in rows])
    data: Any = frame
    if red and rows:
        marks = [bool(red(r)) for r in rows]
        data = frame.style.apply(lambda _: pd.DataFrame(
            [["color: #c62828; font-weight: 600" if m else ""] * len(frame.columns) for m in marks], columns=frame.columns), axis=None)
    st.dataframe(data, hide_index=True, width="stretch", height="content" if len(rows) < 8 else height, key=widget,
                 on_select=clicked, selection_mode="single-row")
    current = st.session_state.get(opened)
    if current not in ids:
        st.caption("Click the box at the left of a row to see the details.")
        return None
    return current


def simulate_button(key: str) -> None:
    """One click = one new email arrives, without Gmail."""
    if st.button("Simulate incoming email", key=key, type="primary", width="stretch"):
        with st.spinner("A new email is arriving..."):
            result = inbox.simulate_next()
        if result is None:
            flash("All 10 sample emails have arrived. Write your own on the Emails page.")
        else:
            show_result(result)
        st.rerun()


def show_result(result: intake.CaptureResult) -> None:
    """Explain what happened to a simulated email."""
    if result.duplicate:
        flash("Duplicate: this email arrived before, so it was not answered again.")
        return
    with session_scope() as s:
        item = s.scalar(select(EmailItem).where(EmailItem.raw_id == result.raw_id))
    if item is None:
        flash("The email is saved and will be processed again in a moment.")
        return
    st.session_state["mail_open"] = item.id
    flash(f"New email sorted to **{item.queue}**. {item.reply_note}. Read by {made_by(item.ai_mode)}.")


def flash(message: str, kind: str = "info") -> None:
    """Show a message after the next rerun."""
    st.session_state["flash"] = (kind, message)


def show_flash() -> None:
    if "flash" in st.session_state:
        kind, message = st.session_state.pop("flash")
        getattr(st, kind)(message)


def table(rows: Any, **kwargs: Any) -> None:
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", **kwargs)


def pending_draft(enquiry_id: Optional[int] = None, email_item_id: Optional[int] = None) -> Optional[Draft]:
    with session_scope() as s:
        q = select(Draft).where(Draft.status.in_(drafts.OPEN_STATES)).order_by(Draft.id.desc())
        q = q.where(Draft.enquiry_id == enquiry_id) if enquiry_id else q.where(Draft.email_item_id == email_item_id)
        return s.scalar(q)


def draft_editor(draft: Draft, key: str) -> None:
    """Approve, edit or reject one draft."""
    if draft.status == "failed":
        st.error(f"The last attempt to send failed: {draft.error}")
    with st.form(f"draft_{key}_{draft.id}"):
        to = st.text_input("To", draft.to_email)
        subject = st.text_input("Subject", draft.subject)
        body = st.text_area("Message", draft.body, height=240)
        if draft.note:
            st.caption(f"Draft written by: {draft.note.rstrip('. ')}")
        a, b, c = st.columns(3)
        approve = a.form_submit_button("Approve and send" if settings.is_live else "Approve (not really sent)", type="primary",
                                       width="stretch")
        save = b.form_submit_button("Save edit", width="stretch")
        reject = c.form_submit_button("Reject", width="stretch")
    try:
        if approve:
            status = drafts.approve(draft.id, actor(), to_email=to, subject=subject, body=body)
            if status == "failed":
                flash("The email was not sent. See the error on the draft.", "error")
            else:
                flash(f"Email sent to {to}." if status == "sent" else
                      f"Approved by {actor()}. Recorded in the history, but no email left this computer.")
        elif save:
            drafts.save_edit(draft.id, actor(), to_email=to, subject=subject, body=body)
            flash("Draft saved.")
        elif reject:
            drafts.reject(draft.id, actor())
            flash("Draft rejected. Nothing was sent.", "warning")
        else:
            return
    except ValueError as exc:
        st.error(str(exc))
        return
    st.rerun()


def conversation(enquiry_id: int) -> None:
    with session_scope() as s:
        comms = followup.history(s, enquiry_id)
    for c in comms:
        with st.container(border=True):
            tag = " | not really sent (demo)" if c.simulated else ""
            st.caption(f"{'Customer' if c.direction == 'in' else 'Maharshi'} | {c.channel} | {fmt(c.at)}{tag}")
            if c.subject:
                st.text(c.subject)
            st.text(c.body)


def get_enquiry(enquiry_id: int) -> Enquiry:
    with session_scope() as s:
        return s.get_one(Enquiry, enquiry_id)


def label(e: Enquiry) -> str:
    return f"{e.ref} | {e.company or e.name or e.email or 'Unknown sender'} | {e.priority} | {e.lead_category}"
