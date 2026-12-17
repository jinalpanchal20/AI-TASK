"""Automatic email replies: what is sent, what is held, and what is never answered."""
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest
from sqlalchemy import create_engine, inspect, select

from core import db, llm
from core.config import settings
from core.db import session_scope
from core.models import Base, Communication, Draft, EmailItem, Enquiry
from core.schemas import MessageAnalysis
from services import autoreply, inbox, intake, mailer

SAFE = "Hello, please send me your product catalogue and general information.\nRegards,\nAsha Rao"


def receive(body=SAFE, subject="Product catalogue", sender="a@x.example", source="email", **kw):
    """One email through the whole pipeline. Returns (email record, its draft)."""
    raw = intake.capture(source, sender_email=sender, subject=subject, body=body, **kw)
    if not raw.duplicate:
        intake.process(raw.raw_id)
    with session_scope() as s:
        item = s.scalars(select(EmailItem).where(EmailItem.raw_id == raw.raw_id)).one()
        return item, s.scalars(select(Draft).where(Draft.email_item_id == item.id)).first()


def analysis(**changes):
    base = dict(name=None, company=None, email=None, country=None, mobile=None, machine_type=None, category="General",
                priority="Low", priority_reason="general", department="Sales", is_complaint=False, summary="s", requirement="r",
                confidence=0.95, topics=[], language="English", draft_subject="Re: Product catalogue",
                draft_body="Thank you for your message. Our team will contact you.\nMaharshi Team")
    return MessageAnalysis(**{**base, **changes})


@pytest.fixture
def gmail(monkeypatch):
    """Live mode with a fake Gmail server. Returns the list of emails that really left."""
    sent = []

    class SMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, *a): pass
        def send_message(self, m): sent.append(m)

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", SMTP)
    for key, value in {"send_mode": "live", "gmail_user": "me@x.example", "gmail_password": "pw"}.items():
        monkeypatch.setattr(settings, key, value)
    return sent


# ---- sent

def test_safe_email_is_answered_without_a_person(gmail):
    item, draft = receive(message_id="<m1@x>")
    assert item.reply_note == "Sent automatically" and draft.status == "sent" and draft.approved_by == "Auto-reply"
    assert [m["To"] for m in gmail] == ["a@x.example"] and gmail[0]["In-Reply-To"] == "<m1@x>"


def test_acknowledgement_is_not_a_sales_follow_up():
    receive()
    with session_scope() as s:
        e = s.scalars(select(Enquiry)).one()
        assert e.attempts == 0 and e.first_response_at and (e.next_followup_date - e.enquiry_date).days == 7
        assert s.scalars(select(Communication).where(Communication.direction == "out")).one().simulated


# ---- held

@pytest.mark.parametrize("subject,body,reason", [
    ("Price", "Please send the price of a capping machine", "price"),
    ("Stock", "Hello, is the catalogue machine in stock?", "price"),
    ("Question", "Which labelling machine is suitable for oval bottles?", "technical"),
    ("Complaint", "The machine has stopped working and production stopped", "Complaint"),
    ("Invoice", "Please check the invoice and the ledger", "Accounts"),
    ("Hi", "Regarding the thing we talked about", "Not sure")])
def test_sensitive_email_waits_for_a_person(gmail, subject, body, reason):
    item, draft = receive(body, subject)
    assert item.reply_note.startswith("Held:") and reason in item.reply_note
    assert draft.status == "pending" and gmail == []


@pytest.mark.parametrize("changes,reason", [
    (dict(topics=["price"]), "price"), (dict(topics=["technical"]), "technical"), (dict(topics=["accounts"]), "Accounts"),
    (dict(is_complaint=True), "Complaint"), (dict(confidence=0.3), "Not sure"), (dict(language="German"), "Not in English")])
def test_gemini_can_hold_what_the_rules_do_not_see(ai, gmail, changes, reason):
    ai(analysis(**changes))
    item, _ = receive()
    assert item.ai_mode == "Gemini" and item.reply_note.startswith("Held:") and reason in item.reply_note and gmail == []


def test_gemini_cannot_release_a_price_question(ai, gmail):
    ai(analysis())  # Gemini says it is a simple general enquiry
    item, _ = receive("What is the price of your labeller?")
    assert "price" in item.reply_note and gmail == []


@pytest.mark.parametrize("line", ["The price is Rs. 5,00,000.", "We will deliver within 10 days.", "Please reset the panel."])
def test_a_risky_draft_is_never_sent(ai, gmail, line):
    ai(analysis(draft_body=f"Thank you. {line}"))
    receive()
    assert all(line not in m.get_content() for m in gmail)


def test_second_message_in_a_conversation_is_held(gmail):
    receive()
    item, _ = receive("Thank you, received.", "Re: Product catalogue")
    assert "running conversation" in item.reply_note and len(gmail) == 1


# ---- who may receive email

def test_only_allowed_addresses(gmail, monkeypatch):
    item, draft = receive(sender="stranger@x.example")
    assert "DEMO_ALLOWED_EMAILS" in item.reply_note and draft.status == "pending" and gmail == []
    from services import drafts  # a person cannot send there either
    assert drafts.approve(draft.id, "Priya", to_email=draft.to_email, subject="s", body="b") == "failed" and gmail == []
    monkeypatch.setattr(settings, "allowed_raw", "")  # an empty list means nobody
    assert "DEMO_ALLOWED_EMAILS" in receive(SAFE + " Second.")[0].reply_note and gmail == []


def test_simulated_email_is_never_really_sent(gmail):
    item, draft = receive(source="sample")
    assert item.reply_note == "Sent automatically (simulated)" and draft.status == "simulated" and gmail == []


@pytest.mark.parametrize("sender", ["no-reply@x.example", "noreply@x.example", "donotreply@x.example", "mailer-daemon@x.example",
                                    "notifications@x.example", "me@x.example"])
def test_no_reply_addresses_get_nothing(gmail, monkeypatch, sender):
    monkeypatch.setattr(settings, "allowed_raw", sender)
    item, draft = receive(sender=sender)
    assert item.reply_note.startswith("No reply:") and draft is None and gmail == []


@pytest.mark.parametrize("header", ["Auto-Submitted: auto-replied", "Precedence: bulk", "List-Unsubscribe: <x>", "Return-Path: <>"])
def test_automatic_emails_get_nothing(gmail, header):
    parsed = inbox.parse_email(f"From: a@x.example\r\nSubject: Product catalogue\r\n{header}\r\n\r\n{SAFE}".encode())
    raw = intake.capture("email", **parsed)
    intake.process(raw.raw_id)
    with session_scope() as s:
        assert s.scalars(select(EmailItem)).one().reply_note == "No reply: Automatic email"
        assert s.scalars(select(Draft)).all() == []
    assert gmail == []


# ---- never twice

def test_duplicates_are_answered_once(gmail):
    receive(message_id="<m1@x>")
    assert intake.capture("email", sender_email="a@x.example", subject="Product catalogue", body=SAFE, message_id="<m1@x>").duplicate
    again = intake.capture("email", sender_email="a@x.example", subject="Product catalogue", body=SAFE, message_id="<m2@x>")
    intake.process(again.raw_id)
    assert again.duplicate and len(gmail) == 1


def test_running_twice_or_crashing_never_sends_twice(gmail, monkeypatch):
    item, _ = receive()
    assert autoreply.run(item.raw_id) is None and intake.process(item.raw_id) is None and len(gmail) == 1
    monkeypatch.setattr(autoreply.drafts, "approve", lambda *a, **k: 1 / 0)
    crashed, _ = receive(SAFE + " Second.")
    monkeypatch.undo()
    assert crashed.reply_note == "Sending" and autoreply.run(crashed.raw_id) is None


# ---- Gemini over HTTP, against a local server

@pytest.fixture
def gemini_server(monkeypatch):
    """Answers with the given status codes, then 200. Records the requests."""
    seen, codes = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append({"path": self.path, "key": self.headers.get("x-goog-api-key"), **body})
            code = codes.pop(0) if codes else 200
            text = analysis(summary="from server").model_dump_json()
            reply = {"id": "i1", "object": "interaction", "status": "completed", "model": body.get("model"), "role": "model",
                     "created": "2026-01-01T00:00:00Z", "updated": "2026-01-01T00:00:00Z",
                     "steps": [{"type": "model_output", "content": [{"type": "text", "text": text}]}]} if code == 200 else \
                {"error": {"code": code, "message": "busy", "status": "RESOURCE_EXHAUSTED"}}
            data = json.dumps(reply).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a): pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(settings, "gemini_key", "k")
    monkeypatch.setattr(settings, "llm_base_url", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(llm, "RETRY_DELAYS", (0.01, 0.01))
    yield seen, codes
    server.shutdown()


def test_request_to_gemini(gemini_server):
    seen, _ = gemini_server
    item, _ = receive()
    assert item.ai_mode == "Gemini" and item.summary == "from server", llm.last_error
    assert len(seen) == 1 and seen[0]["model"] == settings.gemini_model and seen[0]["key"] == "k"
    assert "product catalogue" in json.dumps(seen[0]["input"]) and seen[0]["store"] is False


def test_rate_limit_is_retried(gemini_server):
    seen, codes = gemini_server
    codes.extend([429, 503])
    assert receive()[0].ai_mode == "Gemini" and len(seen) == 3


def test_rate_limit_falls_back_to_rules(gemini_server):
    seen, codes = gemini_server
    codes.extend([429] * 10)
    item, draft = receive()
    assert item.ai_mode == "Rules" and draft and len(seen) == 3 and llm.last_error == "Gemini rate limit reached"


def test_no_connection_falls_back_to_rules(gemini_server, monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "http://127.0.0.1:9")
    assert receive()[0].ai_mode == "Rules" and "Connection" in llm.last_error


def test_wrong_key_is_not_retried(gemini_server):
    seen, codes = gemini_server
    codes.extend([403] * 10)
    assert receive()[0].ai_mode == "Rules" and len(seen) == 1 and "key" in llm.last_error


# ---- older databases

def test_older_database_gets_the_new_column(tmp_path):
    path = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    engine.dispose()
    with sqlite3.connect(path) as c:
        c.execute("ALTER TABLE email_items DROP COLUMN reply_note")
    db._add_missing_columns(engine)
    assert "reply_note" in {c["name"] for c in inspect(engine).get_columns("email_items")}
    engine.dispose()
