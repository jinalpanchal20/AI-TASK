"""Decides which email replies may be sent automatically. Everything that is not clearly safe waits for a person."""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

from sqlalchemy import select

from core import rules
from core.audit import audit
from core.config import settings
from core.db import session_scope
from core.guardrails import draft_problem
from core.models import Draft, EmailItem, RawMessage
from core.schemas import MessageAnalysis
from services import drafts

log = logging.getLogger(__name__)
AUTO = drafts.AUTO

NO_REPLY = (r"(^|[._+-])(no[._-]?reply|do[._-]?not[._-]?reply|donotreply|mailer[._-]?daemon|postmaster|bounces?|"
            r"notifications?|newsletter|alerts?|automated)([._+-]|\d*@|$)")
AUTO_SUBJECT = (r"^\s*(automatic reply|auto[- ]?reply|auto[- ]?response|out of (the )?office|undeliverable|undelivered mail|"
                r"delivery status notification|mail delivery (failed|failure))")
PRICE = (rules.QUOTE + r"|\b(discount|rates?|payment terms|how much|costs|delivery (time|date|schedule)|lead time|availability|"
         r"in stock|when can you (deliver|supply))\b")
TECHNICAL = (r"\b(how (do|can|to|should) |why (is|does|do|are)|technical|specifications?|specs|error code|troubleshoot\w*|voltage|"
             r"settings?|suitable|compatib\w+|which (model|machine)|can (it|the machine|your machine)|install\w*|calibrat\w*|maintenance)\b")


def automatic_reason(sender: str, subject: str, payload: dict[str, Any]) -> Optional[str]:
    """Why this email was sent by a machine, or None. Such emails never get a reply."""
    if re.search(NO_REPLY, sender, re.I):
        return "No-reply address"
    if settings.gmail_user and sender.lower() == settings.gmail_user.lower():
        return "Sent from our own address"
    if payload.get("auto_submitted") or re.match(AUTO_SUBJECT, subject, re.I):
        return "Automatic email"
    return None


def hold_reason(a: MessageAnalysis, text: str, draft: str, in_thread: bool) -> Optional[str]:
    """Why a person must check this reply, or None when it may go out automatically."""
    if a.is_complaint or "complaint" in a.topics or rules.find_hit(text, rules.SAFETY):
        return "Complaint or safety matter"
    if a.department == "Accounts" or "accounts" in a.topics:
        return "Accounts matter"
    if "price" in a.topics or re.search(PRICE, text, re.I):
        return "Asks about price, stock or delivery"
    if a.department == "Service" or "technical" in a.topics or re.search(TECHNICAL, text, re.I):
        return "May need technical advice"
    if a.confidence < settings.min_confidence:
        return "Not sure what the customer needs"
    if in_thread:
        return "Part of a running conversation"
    if a.language.strip().lower() not in ("english", "en") or re.search(r"[^\W\d_a-zA-ZÀ-ž]", draft + text):
        return "Not in English, so the safety checks cannot read it"
    problem = draft_problem(draft, "")  # stricter than for held drafts: no price, date or instruction at all
    return f"The draft contains a {problem}" if problem else None


def run(raw_id: int) -> Optional[str]:
    """Send or hold the first reply to one processed email. Returns the note shown on screen."""
    with session_scope() as s:
        row = s.execute(select(EmailItem, RawMessage).join(RawMessage, RawMessage.id == EmailItem.raw_id)
                        .where(RawMessage.id == raw_id)).first()
        if row is None or row[0].reply_note:  # not an email, or already decided: never reply twice
            return None
        item, raw = row
        draft = s.scalar(select(Draft).where(Draft.email_item_id == item.id, Draft.status == "pending"))
        automatic = automatic_reason(raw.sender_email, raw.subject, raw.payload)
        if automatic or draft is None:
            reason, send = f"No reply: {automatic or 'no address to answer'}", False
        else:
            a = MessageAnalysis.model_validate(item.analysis)
            hold = hold_reason(a, f"{raw.subject}\n{raw.body}", f"{draft.subject}\n{draft.body}".replace(raw.subject, ""),
                               bool(item.analysis.get("in_thread")))
            if hold is None and drafts.sends_for_real(s, draft) and draft.to_email.lower() not in settings.allowed_emails:
                hold = "Address is not in DEMO_ALLOWED_EMAILS"
            reason, send = (f"Held: {hold}", False) if hold else ("Sending", True)
        item.reply_note = reason  # saved before sending, so a crash can never cause a second reply
        audit(s, "auto_reply_decision", f"RAW-{raw.id}", reason, AUTO)
    if send:
        assert draft is not None
        status = drafts.approve(draft.id, AUTO, to_email=draft.to_email, subject=draft.subject, body=draft.body)
        reason = {"sent": "Sent automatically", "simulated": "Sent automatically (simulated)"}.get(
            status, "Held: sending failed, please check")
        with session_scope() as s:
            s.get_one(EmailItem, item.id).reply_note = reason
    return reason
