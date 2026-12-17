"""System page: missed-enquiry checks, retry queue, jobs, users and audit log."""
from __future__ import annotations

import streamlit as st
from sqlalchemy import select

from core import llm
from core.config import fmt, settings
from core.db import session_scope
from core.models import AuditLog, RawMessage, User
from services import intake, jobs
from ui import common


def _safety() -> None:
    if st.button("Run the missed enquiry check now", type="primary"):
        st.session_state["guard"] = jobs.guard_check()
    if "guard" in st.session_state:
        problems = st.session_state["guard"]
        if problems:
            st.info("Found:\n\n" + "\n".join(f"- {p}" for p in problems))
        else:
            st.info("No violations: every message is processed, and every open lead has an owner and a follow-up date.")
    with session_scope() as s:
        checks = list(s.scalars(select(AuditLog).where(AuditLog.action == "guard_check").order_by(AuditLog.id.desc()).limit(5)))
        stuck = list(s.scalars(select(RawMessage).where(RawMessage.status.not_in(("processed", "duplicate"))).order_by(RawMessage.id)))
    for c in checks:
        st.caption(f"{fmt(c.at)} - {c.detail}")
    st.subheader("Retry queue")
    if not stuck:
        st.info("The retry queue is empty.")
    for r in stuck:
        a, b = st.columns([5, 1], vertical_alignment="center")
        a.write(f"**RAW-{r.id}** {r.sender_email} - {r.subject}")
        a.caption(f"Status {r.status}, {r.attempts} tries, next try {fmt(r.next_retry_at)}. {r.last_error or ''}")
        if b.button("Retry now", key=f"retry_{r.id}", width="stretch", disabled=r.status == "processing"):
            intake.process(r.id)
            with session_scope() as s:
                ok = s.get_one(RawMessage, r.id).status == "processed"
            common.flash("Processed." if ok else "It failed again.")
            st.rerun()


def _jobs() -> None:
    st.caption("Jobs run inside this app." if settings.scheduler_in_app else "Jobs run in the separate scheduler.py process.")
    for name, (_, interval) in jobs.JOBS.items():
        unit, value = next(iter(interval.items()))
        a, b = st.columns([5, 1], vertical_alignment="center")
        a.write(f"**{name}** - every {value} {unit if value > 1 else unit[:-1]}")
        a.caption(f"Last run here: {jobs.last_runs.get(name, 'not yet')}")
        if b.button("Run now", key=f"job_{name}", width="stretch"):
            jobs.run_job(name)
            st.rerun()


def _people() -> None:
    with session_scope() as s:
        rows = list(s.scalars(select(User).order_by(User.id)))
    for u in rows:
        a, b = st.columns([5, 1], vertical_alignment="center")
        a.write(f"**{u.name}** - {u.role} - {u.email}")
        if b.toggle("Active", u.active, key=f"user_{u.id}") != u.active:
            with session_scope() as s:
                s.get_one(User, u.id).active = not u.active
            if u.active:
                jobs.guard_check()  # hand over open leads straight away
            common.flash(f"{u.name} updated. Open leads of inactive people are reassigned.")
            st.rerun()
    with st.form("add_user", clear_on_submit=True):
        a, b, c = st.columns(3)
        name, mail, role = a.text_input("Name"), b.text_input("Email"), c.selectbox("Role", ["sales", "manager"])
        if st.form_submit_button("Add user") and name.strip():
            with session_scope() as s:
                s.add(User(name=name.strip(), email=mail.strip(), role=role))
            common.flash(f"{name} added.")
            st.rerun()


def _audit() -> None:
    with session_scope() as s:
        rows = list(s.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(500)))
    common.table([{"Time": fmt(r.at, "%d %b %Y %H:%M:%S"), "Who": r.actor, "Action": r.action, "Item": r.entity, "Detail": r.detail}
                  for r in rows], height=560)


def _settings() -> None:
    common.table([
        {"Setting": "AI", "Value": "Rules (no Gemini key)" if settings.mock_mode else f"{settings.ai_name} / {settings.gemini_model if settings.provider == 'gemini' else settings.llm_model}"},
        {"Setting": "Last AI error", "Value": llm.last_error or "None"},
        {"Setting": "Sending", "Value": "Live" if settings.is_live else "Simulated"},
        {"Setting": "Allowed addresses", "Value": str(len(settings.allowed_emails))},
        {"Setting": "Gmail", "Value": settings.gmail_user if settings.gmail_ready else "Not configured"},
        {"Setting": "Google Sheets", "Value": "Configured" if settings.sheets_ready else "Not configured"},
        {"Setting": "Follow-up days (High / Medium / Low)", "Value": f"{settings.days_high} / {settings.days_medium} / {settings.days_low}"},
        {"Setting": "Escalate after", "Value": f"{settings.escalate_days} days overdue"},
        {"Setting": "Database", "Value": settings.database_url.split("://")[0]}])
    st.caption("Change these in the .env file and restart the app.")


def render() -> None:
    tabs = st.tabs(["No missed enquiry", "Scheduled jobs", "Team", "Audit log", "Settings"])
    for tab, page in zip(tabs, (_safety, _jobs, _people, _audit, _settings)):
        with tab:
            page()
