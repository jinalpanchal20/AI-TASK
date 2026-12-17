"""Pydantic models: LLM output contracts and the public website form."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

Category = Literal["New Machine", "Spare Parts", "Service", "General"]
Priority = Literal["High", "Medium", "Low"]
Department = Literal["Sales", "Service", "Spare Parts", "Accounts"]
LeadCategory = Literal["New", "Interested", "Not Interested", "Negotiation", "No Response"]
DealStatus = Literal["Open", "Won", "Lost"]

CATEGORIES = ["New Machine", "Spare Parts", "Service", "General"]
PRIORITIES = ["High", "Medium", "Low"]
DEPARTMENTS = ["Sales", "Service", "Spare Parts", "Accounts"]
LEAD_CATEGORIES = ["New", "Interested", "Negotiation", "Not Interested", "No Response"]
DEAL_STATUSES = ["Open", "Won", "Lost"]
CONTACT_FIELDS = ["name", "company", "email", "country", "mobile", "machine_type"]
MANUAL_REVIEW = "Manual Review"


class MessageAnalysis(BaseModel):
    """Everything extracted from one inbound message (Modules 1 and 4)."""
    name: Optional[str] = None
    company: Optional[str] = None
    email: Optional[str] = None
    country: Optional[str] = None
    mobile: Optional[str] = None
    machine_type: Optional[str] = None
    category: Category
    priority: Priority
    priority_reason: str
    department: Department
    is_complaint: bool
    summary: str
    requirement: str
    confidence: float = Field(description="0.0 to 1.0: how certain the department and category are")
    draft_subject: str
    draft_body: str
    topics: list[Literal["price", "technical", "complaint", "accounts"]] = Field(
        default_factory=list, description="Every topic the customer raises. price includes stock and delivery time.")
    language: str = Field(default="English", description="Language the customer wrote in, as an English word")

    @field_validator("name", "company", "email", "country", "mobile", "machine_type", mode="before")
    @classmethod
    def blank_to_none(cls, v: object) -> object:
        if isinstance(v, str) and v.strip().lower() in ("", "n/a", "na", "none", "null", "unknown", "not provided",
                                                        "not specified", "-"):
            return None
        return v.strip() if isinstance(v, str) else v

    @field_validator("confidence")
    @classmethod
    def in_range(cls, v: float) -> float:
        if not 0 <= v <= 1:
            raise ValueError("confidence must be between 0 and 1")
        return v


class ReplyAnalysis(BaseModel):
    """What a customer reply means for the lead (Module 2)."""
    lead_category: Literal["Interested", "Not Interested", "Negotiation"]
    suggested_deal_status: DealStatus
    summary: str
    next_action: str
    draft_subject: str
    draft_body: str


class FollowupDraft(BaseModel):
    next_action: str
    draft_subject: str
    draft_body: str


class KBAnswer(BaseModel):
    """Grounded chatbot answer (Module 3). The quote is checked against the source text."""
    answerable: bool
    answer: str
    source_number: int = Field(description="Number of the excerpt that contains the answer, 0 if none")
    supporting_quote: str = Field(description="Text copied exactly from that excerpt, empty if none")


class ChatTurn(BaseModel):
    """A chat message in any language, with a faithful English version for the safety checks and the search."""
    language: str = Field(description="Language of the message as an English word, for example Hindi")
    english: str = Field(description="Faithful English translation")


class Translation(BaseModel):
    text: str


class WebEnquiry(BaseModel):
    """Website form payload."""
    name: str = ""
    company: str = ""
    email: str = ""
    country: str = ""
    mobile: str = ""
    machine_type: str = ""
    message: str = ""
