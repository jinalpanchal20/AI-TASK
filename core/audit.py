"""Audit trail and in-app notifications."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.models import AuditLog, Notification, User


def audit(s: Session, action: str, entity: str = "", detail: str = "", actor: str = "system") -> None:
    s.add(AuditLog(action=action, entity=entity, detail=detail[:2000], actor=actor))


def notify(s: Session, user_id: int | None, kind: str, message: str, dedupe_key: str | None = None) -> bool:
    """Create a notification; returns False when the same one already exists."""
    if dedupe_key and s.scalar(select(Notification.id).where(Notification.dedupe_key == dedupe_key)):
        return False
    s.add(Notification(user_id=user_id, kind=kind, message=message, dedupe_key=dedupe_key))
    s.flush()
    return True


def manager(s: Session) -> User | None:
    return s.scalar(select(User).where(User.role == "manager", User.active).order_by(User.id))
