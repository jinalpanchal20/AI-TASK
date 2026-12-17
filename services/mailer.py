"""Low-level SMTP. Only services.drafts calls this, after a person or the auto-reply rules approved the draft."""
from __future__ import annotations

import smtplib
from email.message import EmailMessage
from email.utils import make_msgid
from typing import Optional

from core.config import settings
from core.models import Draft


class MailError(RuntimeError):
    pass


def send_approved(draft: Draft, in_reply_to: Optional[str] = None) -> str:
    """Send one approved draft and return its Message-ID."""
    if draft.status != "sending" or not draft.approved_by:
        raise MailError("Refused: the draft has not been approved.")
    if not settings.is_live:
        raise MailError("Refused: SEND_MODE is not 'live'.")
    if not settings.gmail_ready:
        raise MailError("SEND_MODE is live but GMAIL_USER / GMAIL_APP_PASSWORD are not set.")
    if draft.to_email.strip().lower() not in settings.allowed_emails:
        raise MailError("Refused: this address is not in DEMO_ALLOWED_EMAILS.")
    msg = EmailMessage()
    msg["From"] = settings.gmail_user
    msg["To"] = draft.to_email
    msg["Subject"] = " ".join(draft.subject.split())
    msg["Message-ID"] = make_msgid(domain=settings.gmail_user.split("@")[-1])
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(draft.body)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
            smtp.login(settings.gmail_user, settings.gmail_password)
            smtp.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        raise MailError(f"Could not send: {exc}") from exc
    return str(msg["Message-ID"])
