"""Approval gate for all outgoing email: approve, edit, reject."""
from __future__ import annotations

import logging

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from core.audit import audit
from core.config import settings, utcnow
from core.db import session_scope
from core.models import Communication, Draft, EmailItem, Enquiry, RawMessage
from core.rules import EMAIL_RE
from services import followup, mailer

log = logging.getLogger(__name__)
OPEN_STATES = ("pending", "failed")
AUTO = "Auto-reply"  # recorded as the approver when the safety rules allowed an automatic reply


def sends_for_real(s: Session, draft: Draft) -> bool:
    """Replies to simulated emails are never really sent, even in live mode."""
    if not settings.is_live:
        return False
    source = s.scalar(select(RawMessage.source).join(EmailItem, EmailItem.raw_id == RawMessage.id)
                      .where(EmailItem.id == draft.email_item_id)) if draft.email_item_id else None
    if source is None and draft.enquiry_id:
        source = s.get_one(Enquiry, draft.enquiry_id).source
    return source != "sample"


def approve(draft_id: int, approver: str, *, to_email: str, subject: str, body: str) -> str:
    """Approve (with optional edits) and send. Returns the final status: sent, simulated or failed."""
    approver, to_email = approver.strip(), to_email.strip()
    if not approver:
        raise ValueError("An approver name is required.")
    if not EMAIL_RE.fullmatch(to_email):
        raise ValueError("Enter one valid recipient email address.")
    if not body.strip():
        raise ValueError("The email body is empty.")
    with session_scope() as s:
        # Conditional update: a double click or a second user cannot send the same draft twice.
        claimed = s.execute(update(Draft).where(Draft.id == draft_id, Draft.status.in_(OPEN_STATES)).values(
            status="sending", approved_by=approver, decided_at=utcnow(), to_email=to_email, subject=subject, body=body,
            error=None).execution_options(synchronize_session=False))
        if claimed.rowcount != 1:  # type: ignore[attr-defined]
            raise ValueError("This draft was already handled.")
        audit(s, "draft_approved", f"DRAFT-{draft_id}", f"to {to_email}", approver)

    with session_scope() as s:
        draft = s.get_one(Draft, draft_id)
        last_in = s.scalar(select(Communication.message_id).where(
            Communication.enquiry_id == draft.enquiry_id, Communication.direction == "in")
            .order_by(Communication.at.desc())) if draft.enquiry_id else None
        real = sends_for_real(s, draft)
    message_id, error = None, None
    if real:
        try:
            message_id = mailer.send_approved(draft, last_in)
            status = "sent"
        except (mailer.MailError, ValueError) as exc:
            status, error = "failed", str(exc)
            log.error("Draft %s failed: %s", draft_id, exc)
    else:
        status = "simulated"

    with session_scope() as s:
        draft = s.get_one(Draft, draft_id)
        draft.status, draft.error = status, error
        if status != "failed" and draft.enquiry_id:
            followup.record_outbound(s, s.get_one(Enquiry, draft.enquiry_id), draft.subject, draft.body,
                                     simulated=status == "simulated", message_id=message_id,
                                     automatic=approver == AUTO)
        audit(s, f"email_{status}", f"DRAFT-{draft_id}", error or f"to {to_email}", approver)
    return status


def save_edit(draft_id: int, editor: str, *, to_email: str, subject: str, body: str) -> None:
    with session_scope() as s:
        draft = s.get_one(Draft, draft_id)
        if draft.status not in OPEN_STATES:
            raise ValueError("This draft was already handled.")
        draft.to_email, draft.subject, draft.body = to_email.strip(), subject, body
        audit(s, "draft_edited", f"DRAFT-{draft_id}", "", editor)


def reject(draft_id: int, approver: str) -> None:
    """Rejecting a draft leaves the lead's follow-up date in place, so it still shows as pending."""
    with session_scope() as s:
        draft = s.get_one(Draft, draft_id)
        if draft.status not in OPEN_STATES:
            raise ValueError("This draft was already handled.")
        draft.status, draft.approved_by, draft.decided_at = "rejected", approver, utcnow()
        audit(s, "draft_rejected", f"DRAFT-{draft_id}", "", approver)
