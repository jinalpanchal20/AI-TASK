"""Gmail IMAP reader and sample email loader."""
from __future__ import annotations

import email
import email.policy
import imaplib
import json
import logging
from datetime import timedelta, timezone
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any, Optional

from sqlalchemy import select

from core.config import BASE_DIR, settings, utcnow
from core.db import session_scope
from core.models import RawMessage
from services import intake

log = logging.getLogger(__name__)


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in ("script", "style", "head"):
            self._skip += 1
        elif tag in ("br", "p", "div", "tr", "li"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "head") and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    return "\n".join(ln.strip() for ln in "".join(parser.parts).splitlines() if ln.strip())


def parse_email(raw: bytes) -> dict[str, Any]:
    """Arguments for intake.capture. If parsing fails, the undecoded text is kept so nothing is lost."""
    try:
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        assert isinstance(msg, EmailMessage)
        name, address = parseaddr(str(msg.get("From", "")))
        part = msg.get_body(preferencelist=("plain", "html"))
        body = str(part.get_content()) if part else ""
        if part is not None and part.get_content_type() == "text/html":
            body = html_to_text(body)
        files = [a.get_filename() or "unnamed" for a in msg.iter_attachments()]
        if files:
            body += f"\n\n[Attachments: {', '.join(files)}]"
        try:
            sent = parsedate_to_datetime(str(msg["Date"]))
            received = (sent.astimezone(timezone.utc) if sent.tzinfo else sent).replace(tzinfo=None)
            received = min(received, utcnow())  # a sender's wrong clock must not postpone the follow-up
        except (TypeError, ValueError):
            received = utcnow()
        auto = (str(msg.get("Auto-Submitted", "no")).lower() not in ("no", "") or str(msg.get("Return-Path", "")).strip() == "<>"
                or str(msg.get("Precedence", "")).lower() in ("bulk", "list", "junk", "auto_reply")
                or any(msg.get(h) for h in ("List-Unsubscribe", "List-Id", "X-Autoreply", "X-Autorespond", "X-Auto-Response-Suppress")))
        return {"sender_email": address, "sender_name": name, "subject": str(msg.get("Subject", "")), "body": body.strip(),
                "message_id": str(msg.get("Message-ID", "")), "in_reply_to": str(msg.get("In-Reply-To", "")).strip() or None,
                "received_at": received, "payload": {"auto_submitted": auto, "attachments": files}}
    except Exception as exc:
        log.exception("Email could not be parsed; saving it undecoded")
        return {"subject": "(unreadable email)", "body": raw.decode("utf-8", "replace"), "payload": {"parse_error": str(exc)}}


def fetch_inbox(limit: int = 50) -> dict[str, int]:
    """Save each unread email, and only then mark it as read. A crash in between leaves it unread for the next run."""
    if not settings.gmail_ready:
        raise RuntimeError("Gmail is not configured. Set GMAIL_USER and GMAIL_APP_PASSWORD in .env.")
    new_ids: list[int] = []
    counts = {"new": 0, "duplicate": 0}
    try:
        with imaplib.IMAP4_SSL("imap.gmail.com", timeout=30) as imap:
            imap.login(settings.gmail_user, settings.gmail_password)
            imap.select("INBOX")
            _, found = imap.uid("SEARCH", None, "UNSEEN")  # type: ignore[arg-type]
            for uid in (found[0] or b"").split()[:limit]:
                _, data = imap.uid("FETCH", uid.decode(), "(BODY.PEEK[])")  # PEEK does not set the read flag
                raw = next((p[1] for p in data if isinstance(p, tuple)), None)
                if raw is None:
                    continue  # stays unread and is tried again next time
                result = intake.capture("email", **parse_email(raw))
                imap.uid("STORE", uid.decode(), "+FLAGS", r"(\Seen)")
                counts["duplicate" if result.duplicate else "new"] += 1
                if not result.duplicate:
                    new_ids.append(result.raw_id)
    finally:  # process what was saved even if the connection dropped half way
        for raw_id in new_ids:
            intake.process(raw_id)
    return counts


def simulate(sender_name: str, sender_email: str, subject: str, body: str, message_id: Optional[str] = None) -> intake.CaptureResult:
    """An email that did not come from Gmail, sent through exactly the same steps as a real one."""
    result = intake.capture("sample", sender_email=sender_email, sender_name=sender_name, subject=subject, body=body, message_id=message_id)
    if not result.duplicate:
        intake.process(result.raw_id)
    return result


def simulate_next() -> Optional[intake.CaptureResult]:
    """The next sample email that has not arrived yet, or None when all were used."""
    with session_scope() as s:
        known = set(s.scalars(select(RawMessage.message_id).where(RawMessage.source == "sample")))
    for item in _samples():
        if item["message_id"] not in known:
            return simulate(item["from_name"], item["from_email"], item["subject"], item["body"], item["message_id"])
    return None


def _samples() -> list[dict[str, Any]]:
    return json.loads((BASE_DIR / "data" / "sample_emails.json").read_text(encoding="utf-8"))


def load_samples() -> dict[str, int]:
    """All sample emails at once, with different arrival times."""
    counts = {"new": 0, "duplicate": 0}
    for item in _samples():
        result = intake.capture("sample", sender_email=item["from_email"], sender_name=item["from_name"],
                                subject=item["subject"], body=item["body"], message_id=item["message_id"],
                                received_at=utcnow() - timedelta(hours=item["hours_ago"]))
        counts["duplicate" if result.duplicate else "new"] += 1
        if not result.duplicate:
            intake.process(result.raw_id)
    return counts
