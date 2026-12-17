"""Database schema shared by all five modules."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from core.config import utcnow


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))  # sales | manager
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    assign_seq: Mapped[int] = mapped_column(Integer, default=0)  # round-robin position


class RawMessage(Base):
    """Every inbound message, stored before any processing. Also the retry queue."""
    __tablename__ = "raw_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(20))  # web_form | api | email | sample
    message_id: Mapped[Optional[str]] = mapped_column(String(500), unique=True)
    in_reply_to: Mapped[Optional[str]] = mapped_column(String(500))
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    sender_email: Mapped[str] = mapped_column(String(300), default="")
    sender_name: Mapped[str] = mapped_column(String(300), default="")
    subject: Mapped[str] = mapped_column(Text, default="")
    body: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    saved_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # received | processing | processed | failed | needs_attention | duplicate
    status: Mapped[str] = mapped_column(String(20), default="received", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(Text)
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    duplicate_of: Mapped[Optional[int]] = mapped_column(Integer)


class Enquiry(Base):
    __tablename__ = "enquiries"
    id: Mapped[int] = mapped_column(primary_key=True)
    raw_id: Mapped[Optional[int]] = mapped_column(ForeignKey("raw_messages.id"))
    source: Mapped[str] = mapped_column(String(20), default="web_form")
    name: Mapped[Optional[str]] = mapped_column(String(200))
    company: Mapped[Optional[str]] = mapped_column(String(300))
    email: Mapped[Optional[str]] = mapped_column(String(300), index=True)
    country: Mapped[Optional[str]] = mapped_column(String(100))
    mobile: Mapped[Optional[str]] = mapped_column(String(50))
    machine_type: Mapped[Optional[str]] = mapped_column(String(200))
    machine_category: Mapped[str] = mapped_column(String(60), default="Not specified")
    missing_fields: Mapped[list[str]] = mapped_column(JSON, default=list)
    category: Mapped[str] = mapped_column(String(30), default="General")
    priority: Mapped[str] = mapped_column(String(10), default="Low")
    priority_reason: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    next_action: Mapped[str] = mapped_column(Text, default="")
    lead_category: Mapped[str] = mapped_column(String(20), default="New")
    deal_status: Mapped[str] = mapped_column(String(10), default="Open", index=True)
    suggested_deal_status: Mapped[Optional[str]] = mapped_column(String(10))
    owner_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    enquiry_date: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    first_response_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    last_communication_date: Mapped[Optional[datetime]] = mapped_column(DateTime)
    next_followup_date: Mapped[Optional[datetime]] = mapped_column(DateTime)
    attempts: Mapped[int] = mapped_column(Integer, default=0)  # unanswered since last customer message
    manager_review: Mapped[bool] = mapped_column(Boolean, default=False)
    escalated_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    ai_mode: Mapped[str] = mapped_column(String(80), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    sheet_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    owner: Mapped[Optional[User]] = relationship(lazy="joined")

    @property
    def ref(self) -> str:
        return f"ENQ-{self.id:04d}"


class Communication(Base):
    """Full conversation history of an enquiry."""
    __tablename__ = "communications"
    id: Mapped[int] = mapped_column(primary_key=True)
    enquiry_id: Mapped[int] = mapped_column(ForeignKey("enquiries.id"), index=True)
    direction: Mapped[str] = mapped_column(String(5))  # in | out
    channel: Mapped[str] = mapped_column(String(20), default="email")
    subject: Mapped[str] = mapped_column(Text, default="")
    body: Mapped[str] = mapped_column(Text, default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    message_id: Mapped[Optional[str]] = mapped_column(String(500), index=True)
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    analysis: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class EmailItem(Base):
    """Module 4 view of an inbound email: routing decision and queue."""
    __tablename__ = "email_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    raw_id: Mapped[int] = mapped_column(ForeignKey("raw_messages.id"), unique=True)
    enquiry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("enquiries.id"))
    department: Mapped[str] = mapped_column(String(20))
    queue: Mapped[str] = mapped_column(String(20), index=True)  # department or Manual Review
    summary: Mapped[str] = mapped_column(Text, default="")
    requirement: Mapped[str] = mapped_column(Text, default="")
    urgency: Mapped[str] = mapped_column(String(10))
    urgency_reason: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float)
    is_complaint: Mapped[bool] = mapped_column(Boolean, default=False)
    analysis: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    ai_mode: Mapped[str] = mapped_column(String(80), default="")
    reply_note: Mapped[Optional[str]] = mapped_column(Text)  # sent automatically, held (and why), or no reply
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Draft(Base):
    """Outgoing email. Nothing is sent unless a person approves the row."""
    __tablename__ = "drafts"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # reply | followup | report | reminder
    enquiry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("enquiries.id"), index=True)
    email_item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("email_items.id"), index=True)
    to_email: Mapped[str] = mapped_column(String(300), default="")
    subject: Mapped[str] = mapped_column(Text, default="")
    body: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    # pending | sending | sent | simulated | rejected | superseded | failed
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    approved_by: Mapped[Optional[str]] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    error: Mapped[Optional[str]] = mapped_column(Text)
    dedupe_key: Mapped[Optional[str]] = mapped_column(String(200), unique=True)


class Ticket(Base):
    __tablename__ = "tickets"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(20), default="chatbot")
    name: Mapped[Optional[str]] = mapped_column(String(200))
    contact: Mapped[Optional[str]] = mapped_column(String(300))
    machine_model: Mapped[Optional[str]] = mapped_column(String(200))
    serial_number: Mapped[Optional[str]] = mapped_column(String(200))
    problem: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(30))  # Technical Issue | Spare Parts | General Support
    status: Mapped[str] = mapped_column(String(20), default="Awaiting Details")
    queue: Mapped[str] = mapped_column(String(30))
    safety: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    @property
    def ref(self) -> str:
        return f"MH-{self.id:04d}"


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    state: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    messages: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class KBDocument(Base):
    __tablename__ = "kb_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(300), unique=True)
    sha256: Mapped[str] = mapped_column(String(64))
    pages: Mapped[int] = mapped_column(Integer)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    chunks: Mapped[list["KBChunk"]] = relationship(back_populates="document", cascade="all, delete-orphan")


class KBChunk(Base):
    __tablename__ = "kb_chunks"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("kb_documents.id"), index=True)
    page: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    document: Mapped[KBDocument] = relationship(back_populates="chunks")


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(Text)
    dedupe_key: Mapped[Optional[str]] = mapped_column(String(200), unique=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(120), default="system")
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity: Mapped[str] = mapped_column(String(60), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
