"""Modules 1 and 4: capture, extraction, routing, AI checks and the retry queue."""
import json
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from core import llm, rules
from core.config import settings, utcnow
from core.db import session_scope
from core.models import Draft, EmailItem, Enquiry, Notification, RawMessage, User
from core.schemas import MessageAnalysis
from services import inbox, intake, jobs


def one(model, **where):
    with session_scope() as s:
        return s.scalars(select(model).filter_by(**where)).one()


def total(model):
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(model))


def analysis(**changes):
    base = dict(name=None, company=None, email=None, country=None, mobile=None, machine_type=None, category="New Machine",
                priority="Medium", priority_reason="quotation", department="Sales", is_complaint=False, summary="s", requirement="r",
                confidence=0.9, draft_subject="Re: x", draft_body="Thank you for your enquiry.\nMaharshi Team")
    return MessageAnalysis(**{**base, **changes})


def send(body, subject="Enquiry", sender="a@x.example", name="", **kw):
    r = intake.capture("email", sender_email=sender, sender_name=name, subject=subject, body=body, **kw)
    return r, intake.process(r.raw_id)


# ---- samples and extraction

def test_sample_emails_reach_the_right_queue_and_are_not_duplicated():
    assert inbox.load_samples() == {"new": 10, "duplicate": 0}
    assert inbox.load_samples() == {"new": 0, "duplicate": 10}
    with session_scope() as s:
        queues = [q for q in s.scalars(select(EmailItem.queue).order_by(EmailItem.raw_id))]
        urgent = s.scalars(select(EmailItem.raw_id).where(EmailItem.urgency == "High", EmailItem.is_complaint)).all()
    assert queues == ["Sales", "Service", "Spare Parts", "Accounts", "Sales", "Manual Review", "Sales", "Spare Parts", "Accounts", "Service"]
    assert urgent == [2, 10]
    assert total(Draft) == 10
    with session_scope() as s:
        assert {d.status for d in s.scalars(select(Draft))} == {"pending", "simulated"}


def test_missing_values_stay_empty_and_are_flagged():
    _, enq_id = send("Need a quotation. Call +971 50 123 4567", sender="buyer@company.ae")
    e = one(Enquiry, id=enq_id)
    assert (e.country, e.company, e.name) == (None, None, None)  # not guessed from +971 or .ae
    assert set(e.missing_fields) == {"country", "company", "name", "machine_type"}


@pytest.mark.parametrize("text,category,expected", [
    ("production has stopped", "Service", "High"), ("we are ready to buy", "New Machine", "High"),
    ("this is not urgent, please quote", "New Machine", "Medium"), ("there is no breakdown, send a brochure", "General", "Low"),
    ("please send the price", "New Machine", "Medium"), ("hello", "General", "Low")])
def test_priority_rules(text, category, expected):
    level, reason = rules.classify_priority(text, category)
    assert level == expected and reason


def test_two_countries_are_ambiguous():
    assert rules.find_country("We are in Kenya and import from Germany") is None
    assert rules.find_country("Country: UAE") == "United Arab Emirates"
    assert rules.find_country("Regards, Jordan Smith") is None


def test_serial_number_is_not_a_phone():
    assert rules.find_mobile("Serial 99887766554433 and invoice 2024001234") is None


def test_round_robin():
    for i in range(6):
        send(f"Quote please {i}", sender=f"u{i}@x.example")
    with session_scope() as s:
        assert list(s.scalars(select(Enquiry.owner_id).order_by(Enquiry.id))) == [1, 2, 3, 1, 2, 3]


# ---- no missed enquiry

def test_raw_message_survives_a_crash_and_is_retried(monkeypatch):
    real = intake.analyse
    monkeypatch.setattr(intake, "analyse", lambda *a: 1 / 0)
    r, enq_id = send("Please quote")
    raw = one(RawMessage, id=r.raw_id)
    assert enq_id is None and raw.status == "failed" and "ZeroDivisionError" in raw.last_error and raw.body == "Please quote"
    monkeypatch.setattr(intake, "analyse", real)
    assert intake.process_queue() == 0  # waits for its retry time
    assert intake.process_queue(utcnow() + timedelta(minutes=5)) == 1
    assert one(RawMessage, id=r.raw_id).status == "processed" and total(Enquiry) == 1


def test_repeated_failure_alerts_the_manager(monkeypatch):
    monkeypatch.setattr(intake, "analyse", lambda *a: 1 / 0)
    r, _ = send("Please quote")
    for _ in range(4):
        intake.process(r.raw_id)
    assert one(RawMessage, id=r.raw_id).status == "needs_attention"
    assert one(Notification, kind="processing_failed").user_id == 4
    assert any("needs_attention" in p for p in jobs.guard_check())


def test_saved_but_never_processed_is_picked_up():
    intake.capture("api", sender_email="a@x.example", body="Quote please")
    assert intake.process_queue() == 0
    assert intake.process_queue(utcnow() + timedelta(minutes=3)) == 1 and total(Enquiry) == 1


def test_a_message_is_processed_only_once():
    r, first = send("Quote please")
    assert first and intake.process(r.raw_id) is None and total(Enquiry) == 1


def test_duplicates_by_content_and_message_id():
    send("Quote please", message_id="<1@x>")
    again, _ = send("Other text", message_id="<1@x>")
    same, _ = send("  quote   PLEASE ", message_id="<2@x>")
    assert again.duplicate and same.duplicate and total(Enquiry) == 1
    assert one(RawMessage, status="duplicate").duplicate_of == 1
    with session_scope() as s:  # the same words after the window are a new message
        s.get(RawMessage, 1).saved_at = utcnow() - timedelta(hours=settings.dedup_hours + 1)
    later, enq_id = send("Quote please", message_id="<3@x>")
    assert not later.duplicate and enq_id


def test_guard_repairs_owner_and_date():
    _, enq_id = send("Quote please")
    with session_scope() as s:
        e = s.get(Enquiry, enq_id)
        e.owner_id = e.next_followup_date = None
    assert len(jobs.guard_check()) == 2
    e = one(Enquiry, id=enq_id)
    assert e.owner_id and e.next_followup_date
    with session_scope() as s:
        s.get(User, e.owner_id).active = False
    assert "no active owner" in jobs.guard_check()[0]
    assert jobs.guard_check() == []




class FakeIMAP:
    """Two unread emails. Records when each is marked as read and how many were in the database then."""
    marked = []
    mails = {b"1": b"From: Asha <asha@x.example>\r\nSubject: Quote\r\nMessage-ID: <m1@x>\r\n\r\nPlease quote for a capping machine",
             b"2": "From: b@x.example\r\nSubject: =?utf-8?b?4KSo4KSu4KS4?=\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
                   "<style>p{}</style><p>Need spare parts</p>".encode()}

    def __init__(self, *a, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def login(self, *a): pass
    def select(self, *a): pass

    def uid(self, command, uid, *args):
        if command == "SEARCH":
            return "OK", [b" ".join(k for k in self.mails if k.decode() not in [m[0] for m in self.marked])]
        if command == "FETCH":
            assert "PEEK" in args[0]
            return "OK", [(b"x", self.mails[uid.encode()]), b")"]
        self.marked.append((uid, total(RawMessage)))
        return "OK", []


def test_email_is_marked_read_only_after_it_is_saved(monkeypatch):
    FakeIMAP.marked = []
    monkeypatch.setattr(settings, "gmail_user", "me@x.example")
    monkeypatch.setattr(settings, "gmail_password", "pw")
    monkeypatch.setattr(inbox.imaplib, "IMAP4_SSL", FakeIMAP)
    real = intake.capture
    monkeypatch.setattr(intake, "capture", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        inbox.fetch_inbox()
    assert FakeIMAP.marked == []  # the database failed, so the email stays unread
    monkeypatch.setattr(intake, "capture", real)
    assert inbox.fetch_inbox() == {"new": 2, "duplicate": 0}
    assert FakeIMAP.marked == [("1", 1), ("2", 2)]
    html = one(RawMessage, id=2)
    assert html.body == "Need spare parts" and html.subject == "नमस"


# ---- AI output checks

def test_ai_guesses_are_removed(ai):
    ai(analysis(name="Asha Rao", company="Tata Group", country="India", mobile="+91 99999 99999", machine_type="Robot"))
    _, enq_id = send("Please send a quotation.\nRegards,\nAsha Rao")
    e = one(Enquiry, id=enq_id)
    assert e.name == "Asha Rao" and (e.company, e.country, e.mobile, e.machine_type) == (None, None, None, None)
    assert e.ai_mode == "Gemini"


def test_ai_cannot_downgrade_a_breakdown(ai):
    ai(analysis(priority="Low", department="Service", category="Service"))
    _, enq_id = send("Machine breakdown, production stopped")
    assert one(Enquiry, id=enq_id).priority == "High"


@pytest.mark.parametrize("claim", ["The price is Rs. 5,00,000.", "We will deliver within 10 days.", "Please reset the panel.",
                                   "We offer a 15% discount.", "Our engineer will visit tomorrow.", "It costs 4 lakh."])
def test_ai_draft_with_invented_claims_is_replaced(ai, claim):
    ai(analysis(draft_body=f"Thank you. {claim}"))
    send("Please quote")
    d = one(Draft)
    assert claim not in d.body and "safe template" in d.note


def test_invalid_json_is_retried_with_the_error(ai):
    prompts = ai("not json", '{"category": "Wrong"}', analysis(summary="third time"))
    _, enq_id = send("Please quote")
    assert len(prompts) == 3 and "rejected" in prompts[1]
    assert one(Enquiry, id=enq_id).summary == "third time"


def test_rules_take_over_when_the_ai_fails(ai):
    prompts = ai(llm.LLMError("down"))
    _, a = send("Please quote")
    _, b = send("Please quote again")
    assert a and b and len(prompts) == 1  # the second message does not wait for a broken provider
    assert one(Enquiry, id=a).ai_mode == "Rules" and one(Enquiry, id=b).ai_mode == "Rules"


def test_request_to_claude_over_http(monkeypatch):
    """The real SDK call against a local server, to check the request format and response handling."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            body = json.dumps({"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                               "content": [{"type": "text", "text": analysis(summary="from server").model_dump_json()}],
                               "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a): pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(settings, "llm_api_key", "k")
    monkeypatch.setattr(settings, "llm_base_url", f"http://127.0.0.1:{server.server_port}")
    _, enq_id = send("Please quote")
    server.shutdown()
    assert one(Enquiry, id=enq_id).summary == "from server"
    assert seen[0]["output_config"]["format"]["type"] == "json_schema" and seen[0]["output_config"]["effort"] == "low"
    assert "temperature" not in seen[0] and "Please quote" in seen[0]["messages"][0]["content"]


# ---- routing by a person, and the API

def test_reroute_from_accounts_creates_an_enquiry():
    send("Please check the invoice and ledger")
    item = one(EmailItem)
    assert item.queue == "Accounts" and item.enquiry_id is None
    intake.reroute(item.id, "Service", "Vikram")
    item = one(EmailItem)
    assert item.queue == "Service" and one(Enquiry, id=item.enquiry_id).category == "Service"
    assert one(Draft).enquiry_id == item.enquiry_id


def test_api(monkeypatch):
    from api import app
    with TestClient(app) as client:
        data = {"name": "Asha", "email": "asha@x.example", "country": "UAE", "message": "Need a quotation"}
        r = client.post("/api/enquiry", json=data)
        assert r.status_code == 201 and r.json()["status"] == "received"
        e = one(Enquiry)
        assert (e.name, e.country, e.source, e.priority) == ("Asha", "United Arab Emirates", "api", "Medium")
        assert client.post("/api/enquiry", json=data).json()["status"] == "duplicate"
        assert client.post("/api/enquiry", data={"email": "f@x.example", "message": "form post"}).status_code == 201
        assert client.post("/api/enquiry", content=b"{broken json, please call me").status_code == 201
        assert client.post("/api/enquiry", json={"comments": "odd field"}).status_code == 201
        assert client.post("/api/enquiry", json={}).status_code == 422
        assert client.post("/api/enquiry", content=b"x" * 70000).status_code == 413
        assert total(Enquiry) == 4
        assert client.get("/form").status_code == 200
        monkeypatch.setattr(settings, "api_key", "secret")
        assert client.post("/api/enquiry", json=data).status_code == 401
        assert client.post("/api/enquiry", json={"message": "new"}, headers={"X-API-Key": "secret"}).status_code == 201
