"""Every page renders, and the main buttons work."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import streamlit as st
from sqlalchemy import func, select
from streamlit.testing.v1 import AppTest

from core.config import settings
from core.db import reset_db, session_scope
from core.models import Draft, EmailItem, Enquiry, Ticket, User
from data.seed import bootstrap, seed
from services import inbox, intake, jobs

ROOT = Path(__file__).resolve().parent.parent


def page(call: str, **state) -> AppTest:
    """Run one page function with a chosen user."""
    script = f"""
import streamlit as st
from ui import common, dashboard, emails, enquiries, followups, support, system
st.session_state["actor"] = "Vikram Rao (Manager)"
common.show_flash()
{call}
"""
    at = AppTest.from_string(script, default_timeout=60)
    for key, value in state.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    return at


def click(at: AppTest, label: str) -> AppTest:
    next(b for b in at.button if b.label.startswith(label)).click().run()
    assert not at.exception, at.exception
    return at


@pytest.fixture
def data():
    seed(reset=True)
    inbox.load_samples()


def test_whole_app_starts_even_if_a_message_came_first(monkeypatch):
    st.cache_resource.clear()
    reset_db()
    monkeypatch.setattr(settings, "demo_data", True)
    assert intake.process(intake.capture("api", sender_email="a@x.example", body="Please quote").raw_id)  # no users exist yet
    with ThreadPoolExecutor(4) as pool:  # app, API and scheduler starting together
        list(pool.map(lambda _: bootstrap(), range(4)))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()
    assert not at.exception, at.exception
    assert at.title[0].value == "Home" and at.metric[0].value == "31"
    assert "no active owner" in jobs.guard_check()[0]  # the early message gets an owner
    assert jobs.guard_check() == []
    with session_scope() as s:
        assert s.scalar(select(func.count(User.id))) == 4


@pytest.mark.parametrize("call", ["dashboard.render()", "enquiries.render()", "followups.render()", "emails.render()",
                                  "support.render()", "support.render_tickets()", "system.render()"])
def test_pages_render_with_data(data, call):
    page(call)


@pytest.mark.parametrize("call", ["dashboard.render()", "enquiries.render()", "followups.render()", "emails.render()",
                                  "support.render()", "support.render_tickets()", "system.render()"])
def test_pages_render_without_data(call):
    page(call)


def first(model, *where):
    with session_scope() as s:
        return s.scalars(select(model).where(*where).order_by(model.id)).first()


def red(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown if 'class="urgent"' in m.value)


def test_urgent_complaints_are_red_and_first(data):
    item = first(EmailItem, EmailItem.is_complaint, EmailItem.urgency == "High")
    at = page("emails.render()", mail_open=item.id)
    assert "2 urgent complaint(s)" in red(at) and "URGENT COMPLAINT" in red(at)
    assert list(at.dataframe[0].value["Priority"][:2]) == ["High", "High"]


def test_every_email_shows_who_read_it_and_what_happened(data):
    table = page("emails.render()").dataframe[0].value
    assert set(table["Read by"]) == {"Rules"}
    assert {"Sent automatically", "Needs approval"} <= set(table["Reply"])


def test_approve_button(data):
    d = first(Draft, Draft.status == "pending", Draft.email_item_id.is_not(None))
    at = click(page("emails.render()", mail_open=d.email_item_id), "Approve (not really sent)")
    assert "no email left this computer" in at.info[0].value
    assert first(Draft, Draft.id == d.id).approved_by == "Vikram Rao (Manager)"


def test_simulate_button_answers_or_holds():
    at = click(page("emails.render()"), "Simulate incoming email")
    assert "Held: Asks about price" in at.info[0].value and "Read by Rules" in at.info[0].value
    for _ in range(9):
        click(at, "Simulate incoming email")
    click(at, "Simulate incoming email")
    assert "All 10 sample emails" in at.info[0].value


def test_write_own_email_and_send_it_twice():
    at = click(page("emails.render()"), "Send this test email")
    assert "Sent automatically (simulated)" in at.info[0].value
    click(at, "Send this test email")
    assert "Duplicate" in at.info[0].value


def test_load_demo_data_button():
    at = click(page("dashboard.render()"), "Load demo data")
    assert at.metric[0].value == "30"


def test_web_form(data):
    at = page("enquiries.render()")
    [t for t in at.text_area if t.label == "Message"][-1].input("Need a price for a capping machine")
    click(at, "Submit enquiry")
    with session_scope() as s:
        e = s.scalars(select(Enquiry).order_by(Enquiry.id.desc())).first()
    assert e.source == "web_form" and e.machine_type == "capping machine" and "email" in e.missing_fields
    assert any("Missing (not guessed)" in w.value for w in at.info)


def test_followup_page_actions(data):
    lead = first(Enquiry, Enquiry.deal_status == "Open", Enquiry.email.is_not(None))
    at = click(page("followups.render()", fu_all=True, fu_open=lead.id), "Write a new follow-up")
    assert "Draft ready" in at.info[0].value
    click(at, "Mark Won")
    assert first(Enquiry, Enquiry.id == lead.id).deal_status == "Won"


def test_move_email_and_create_ticket(data):
    at = page("emails.render()", mail_open=first(EmailItem, EmailItem.queue == "Service").id)
    click(at, "Create ticket")
    ticket = first(Ticket)
    assert ticket.source == "email"
    assert any(ticket.ref in h.value for h in page("support.render_tickets()", ticket_open=ticket.id).subheader)
    review = first(EmailItem, EmailItem.queue == "Manual Review")
    at = page("emails.render()", mail_open=review.id)
    at.selectbox(key=f"dept_{review.id}").select("Sales")
    click(at, "Move")
    assert first(EmailItem, EmailItem.id == review.id).queue == "Sales"


def test_chat(data):
    at = page("support.render()")
    at.chat_input[0].set_value("What does error code E05 mean?").run()
    assert not at.exception
    assert any("page 5" in m.value for m in at.markdown)
