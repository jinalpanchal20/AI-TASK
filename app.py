"""Maharshi enquiry and support automation: streamlit run app.py"""
from __future__ import annotations

import streamlit as st
from apscheduler.schedulers.background import BackgroundScheduler

from core import llm
from core.config import settings, setup_logging
from data.seed import bootstrap
from services import jobs
from ui import common, dashboard, emails, enquiries, followups, support


@st.cache_resource
def start() -> BackgroundScheduler | None:
    """Runs once per server process, not once per browser tab. Starts the automatic email check."""
    setup_logging()
    bootstrap()
    if not settings.scheduler_in_app:
        return None
    scheduler = BackgroundScheduler(timezone=settings.timezone)
    jobs.register(scheduler)
    scheduler.start()
    return scheduler


st.set_page_config(page_title="Maharshi Automation", page_icon=":material/smart_toy:", layout="wide")
start()
st.markdown(common.CSS, unsafe_allow_html=True)

page = st.navigation([
    st.Page(dashboard.render, title="Home", icon=":material/home:", url_path="home", default=True),
    st.Page(enquiries.render, title="Enquiries", icon=":material/inbox:", url_path="enquiries"),
    st.Page(emails.render, title="Emails", icon=":material/mail:", url_path="emails"),
    st.Page(followups.render, title="Follow-ups", icon=":material/call:", url_path="followups"),
    st.Page(support.render, title="Chatbot", icon=":material/chat:", url_path="chatbot"),
    st.Page(support.render_tickets, title="Tickets", icon=":material/confirmation_number:", url_path="tickets"),
])
with st.sidebar:
    st.selectbox("You are working as", [u.name for u in common.users()], key="actor",
                 help="Recorded as the person who approves emails. This demo has no login.")
    if settings.mock_mode:
        st.caption("AI: Rules (no Gemini key)")
    elif llm.available():
        st.caption(f"AI: {settings.ai_name}")
    else:
        st.caption(f"AI: {settings.ai_name} is busy, using Rules for a minute")
    st.caption(f"Sending: live, to {len(settings.allowed_emails)} allowed address(es)" if settings.is_live else "Sending: simulated, no real email is sent")
    common.auto_refresh()
common.show_flash()
page.run()
