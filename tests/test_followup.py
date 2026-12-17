"""Module 2, the approval gate, Google Sheets and the dashboard numbers."""
import csv
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from core.config import settings, utcnow
from core.db import session_scope
from core.models import Communication, Draft, Enquiry, Notification
from core.schemas import ReplyAnalysis
from services import analytics, drafts, followup, intake, mailer, sheets


def new_lead(body="Please send a quotation for a capping machine", sender="a@x.example", **kw):
    return intake.process(intake.capture("email", sender_email=sender, subject="Hello", body=body, message_id=f"<{body}{sender}>", **kw).raw_id)


def lead(enq_id):
    with session_scope() as s:
        return s.get(Enquiry, enq_id)


def pending(enq_id=None):
    with session_scope() as s:
        q = select(Draft).where(Draft.status == "pending")
        return s.scalars(q.where(Draft.enquiry_id == enq_id) if enq_id else q).all()


def approve(d, who="Priya"):
    return drafts.approve(d.id, who, to_email=d.to_email, subject=d.subject, body=d.body)


def move_due(enq_id, days):
    with session_scope() as s:
        s.get(Enquiry, enq_id).next_followup_date = utcnow() - timedelta(days=days)


@pytest.mark.parametrize("body,days", [("Urgent: breakdown", 1), ("Please quote", 3), ("Send your brochure", 7)])
def test_due_days(body, days):
    e = lead(new_lead(body))
    assert e.next_followup_date - e.enquiry_date == timedelta(days=days)


def test_three_unanswered_attempts_go_to_the_manager():
    enq_id = new_lead()
    approve(pending(enq_id)[0])
    for expected in (2, 3):
        followup.create_followup_draft(enq_id)
        approve(pending(enq_id)[0])
        assert lead(enq_id).attempts == expected
    followup.sweep()
    assert lead(enq_id).lead_category == "New"  # the customer still has time to answer the third attempt
    move_due(enq_id, 0.01)
    assert followup.sweep()["no_response"] == 1
    e = lead(enq_id)
    assert e.lead_category == "No Response" and e.manager_review and e.owner_id and e.next_followup_date > utcnow()
    followup.restart_followups(enq_id, "Vikram")
    assert lead(enq_id).attempts == 0 and not lead(enq_id).manager_review


def test_reminder_and_escalation_after_two_days():
    enq_id = new_lead()
    move_due(enq_id, 1.9)
    assert followup.sweep() == {"no_response": 0, "reminders": 1, "escalated": 0}
    move_due(enq_id, 2.1)
    assert followup.sweep()["escalated"] == 1
    assert followup.sweep() == {"no_response": 0, "reminders": 0, "escalated": 0}  # no repeats on the same day
    with session_scope() as s:
        assert s.scalars(select(Notification).where(Notification.kind == "escalation")).one().user_id == 4


@pytest.mark.parametrize("text,category,deal", [
    ("Can you give a discount?", "Negotiation", None), ("We are not interested", "Not Interested", "Lost"),
    ("We confirm the order, PO attached", "Interested", "Won"), ("Please call me", "Interested", None)])
def test_reply_updates_the_lead_but_never_closes_it(text, category, deal):
    enq_id = new_lead()
    approve(pending(enq_id)[0])
    assert intake.process(intake.capture("email", sender_email="a@x.example", subject="Re: Quote", body=text).raw_id) == enq_id
    e = lead(enq_id)
    assert (e.lead_category, e.suggested_deal_status, e.deal_status, e.attempts) == (category, deal, "Open", 0)
    assert len(pending(enq_id)) == 1  # the new draft replaces the old one


def test_another_sender_cannot_write_into_a_thread():
    enq_id = new_lead()
    other = intake.process(intake.capture("email", sender_email="evil@x.example", subject="Re: Quote", body="not interested",
                                          in_reply_to="<Please send a quotation for a capping machinea@x.example>").raw_id)
    assert other != enq_id and lead(enq_id).lead_category == "New"


def test_out_of_office_is_not_an_answer():
    enq_id = new_lead()
    approve(pending(enq_id)[0])
    intake.process(intake.capture("email", sender_email="a@x.example", subject="Automatic reply: Quote", body="I am away").raw_id)
    assert lead(enq_id).attempts == 1 and not pending(enq_id)


def test_reply_to_a_closed_deal_reopens_it():
    enq_id = new_lead()
    followup.update_lead(enq_id, "Priya", deal_status="Lost")
    intake.process(intake.capture("email", sender_email="a@x.example", subject="Re: Quote", body="Please call me").raw_id)
    assert lead(enq_id).deal_status == "Open"


def test_followup_uses_the_history(ai):
    enq_id = new_lead()
    followup.create_followup_draft(enq_id)
    assert "capping machine" in pending(enq_id)[0].body
    prompts = ai(ReplyAnalysis(lead_category="Interested", suggested_deal_status="Open", summary="s", next_action="Call",
                               draft_subject="Re: Quote", draft_body="Thank you."))
    intake.process(intake.capture("email", sender_email="a@x.example", subject="Re: Quote", body="Any news?").raw_id)
    assert "Please send a quotation for a capping machine" in prompts[-1]


# ---- approval gate

def test_nothing_is_sent_without_approval(monkeypatch):
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", lambda *a, **k: pytest.fail("SMTP was used"))
    enq_id = new_lead()
    d = pending(enq_id)[0]
    with pytest.raises(mailer.MailError):
        mailer.send_approved(d)
    with pytest.raises(ValueError):
        approve(d, who=" ")
    assert approve(d) == "simulated"  # dry run
    with pytest.raises(ValueError):
        approve(d)  # double click
    with session_scope() as s:
        sent = s.scalars(select(Communication).where(Communication.direction == "out")).one()
    assert sent.simulated


def test_live_send_and_failure(monkeypatch):
    sent = []

    class SMTP:
        fail = True
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, *a): pass
        def send_message(self, m):
            if SMTP.fail:
                raise OSError("no network")
            sent.append(m)

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", SMTP)
    for key, value in {"send_mode": "live", "gmail_user": "me@x.example", "gmail_password": "pw"}.items():
        monkeypatch.setattr(settings, key, value)
    enq_id = new_lead()
    d = pending(enq_id)[0]
    assert approve(d) == "failed" and lead(enq_id).attempts == 0
    SMTP.fail = False
    assert approve(d) == "sent" and lead(enq_id).attempts == 1
    assert sent[0]["To"] == "a@x.example" and sent[0]["In-Reply-To"]


def test_reject_keeps_the_follow_up_date():
    enq_id = new_lead()
    drafts.reject(pending(enq_id)[0].id, "Priya")
    assert lead(enq_id).next_followup_date and lead(enq_id).attempts == 0


# ---- report, sheet, dashboard

def test_daily_report():
    enq_id = new_lead()
    move_due(enq_id, 3)
    nine = utcnow().replace(hour=5, minute=0)  # 10:30 in India
    assert followup.daily_report(now=nine.replace(hour=1)) is None  # 06:30, too early
    path = followup.daily_report(now=nine + timedelta(days=1))
    with open(path, encoding="utf-8-sig") as f:
        assert next(csv.DictReader(f))["Ref"] == "ENQ-0001"
    assert followup.daily_report(now=nine + timedelta(days=1)) is None
    assert {d.kind for d in pending()} == {"reply", "report", "reminder"}


def test_csv_formulas_are_disabled():
    assert followup.csv_safe("=HYPERLINK(1)").startswith("'") and followup.csv_safe("+91 90000 00001") == "+91 90000 00001"


def test_sheet_sync(monkeypatch):
    class Sheet:
        rows = []
        def col_values(self, n): return [r[0] for r in self.rows]
        def append_row(self, r, **k): self.rows.append(r)
        def append_rows(self, r, **k): self.rows.extend(r)
        def batch_update(self, u, **k):
            for x in u:
                self.rows[int(x["range"][1:]) - 1] = x["values"][0]

    sheet = Sheet()
    monkeypatch.setattr(settings, "sheet_id", "x")
    monkeypatch.setattr(settings, "service_account_file", "x")
    monkeypatch.setattr(sheets, "_worksheet", lambda: sheet)
    enq_id = new_lead()
    new_lead("Quote two", "b@x.example")
    assert sheets.sync() == 2 and sheets.sync() == 0
    followup.update_lead(enq_id, "Priya", country="Kenya")
    assert sheets.sync() == 1 and len(sheet.rows) == 3 and "Kenya" in sheet.rows[1]
    monkeypatch.setattr(sheets, "_worksheet", lambda: 1 / 0)
    followup.update_lead(enq_id, "Priya", country="Oman")
    with pytest.raises(ZeroDivisionError):
        sheets.sync()
    monkeypatch.setattr(sheets, "_worksheet", lambda: sheet)
    assert sheets.sync() == 1  # the change was not lost


def test_dashboard_numbers():
    from data.seed import ROWS, seed
    seed(reset=True)
    df = analytics.load()
    m = analytics.metrics(df)
    with session_scope() as s:
        assert m.total == len(ROWS) == 30
        assert m.won == s.scalar(select(func.count()).where(Enquiry.deal_status == "Won")) == 5
    assert m.lost == 4 and m.pending == len(followup.pending_rows()) and m.avg_response_hours > 0
    assert m.no_followup == sum(r[7] == "new" for r in ROWS)
    assert analytics.counts(df, "country")["count"].sum() == 30
    part = analytics.load(owners=["Priya Shah"])
    assert 0 < len(part) < 30 and set(part["owner"]) == {"Priya Shah"}
    recent = analytics.load(start=(utcnow() - timedelta(days=10)).date())
    assert 0 < len(recent) < 30
