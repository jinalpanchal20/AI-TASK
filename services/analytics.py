"""Module 5: numbers for the dashboard."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

import pandas as pd
from sqlalchemy import func, select

from core.config import end_of_local_day, to_local, utcnow
from core.db import session_scope
from core.models import Draft, EmailItem, Enquiry

COLUMNS = ["id", "ref", "date", "customer", "company", "country", "machine_category", "category", "priority", "lead", "status",
           "owner", "enquiry_at", "first_response_at", "next_followup", "pending"]


@dataclass(frozen=True)
class Metrics:
    total: int
    pending: int
    won: int
    lost: int
    avg_response_hours: Optional[float]
    responded: int
    no_followup: int

    @property
    def conversion(self) -> Optional[float]:
        closed = self.won + self.lost
        return self.won / closed if closed else None


def load(start: Optional[date] = None, end: Optional[date] = None, owners: Optional[list[str]] = None) -> pd.DataFrame:
    """One row per enquiry. Dates are local calendar dates and both ends are included."""
    now = utcnow()
    today_end = end_of_local_day(now)
    with session_scope() as s:
        rows = [[e.id, e.ref, to_local(e.enquiry_date).date(), e.name or "-", e.company or "-", e.country or "Not given",
                 e.machine_category, e.category, e.priority, e.lead_category, e.deal_status, e.owner.name if e.owner else "Unassigned",
                 e.enquiry_date, e.first_response_at, e.next_followup_date,
                 e.deal_status == "Open" and e.next_followup_date is not None and e.next_followup_date <= today_end]
                for e in s.scalars(select(Enquiry).order_by(Enquiry.enquiry_date.desc()))]
    df = pd.DataFrame(rows, columns=COLUMNS)
    if start:
        df = df[df["date"] >= start]
    if end:
        df = df[df["date"] <= end]
    if owners:
        df = df[df["owner"].isin(owners)]
    return df.reset_index(drop=True)


def without_followup(df: pd.DataFrame) -> pd.DataFrame:
    """Open leads that nobody has contacted yet, or that have no follow-up date."""
    return df[(df["status"] == "Open") & (df["first_response_at"].isna() | df["next_followup"].isna())]


def metrics(df: pd.DataFrame) -> Metrics:
    answered = df[df["first_response_at"].notna()]
    hours = None
    if len(answered):
        delta = pd.to_datetime(answered["first_response_at"]) - pd.to_datetime(answered["enquiry_at"])
        hours = round(float(delta.dt.total_seconds().mean()) / 3600, 1)
    return Metrics(total=len(df), pending=int(df["pending"].sum()), won=int((df["status"] == "Won").sum()),
                   lost=int((df["status"] == "Lost").sum()), avg_response_hours=hours, responded=len(answered),
                   no_followup=len(without_followup(df)))


def counts(df: pd.DataFrame, column: str, top: int = 10) -> pd.DataFrame:
    """Counts per value, largest first. Values beyond the top are grouped as Other."""
    series = df[column].value_counts()
    if len(series) > top:
        series = pd.concat([series.iloc[:top - 1], pd.Series({f"Other ({len(series) - top + 1})": int(series.iloc[top - 1:].sum())})])
    return pd.DataFrame({"label": series.index.astype(str), "count": series.to_numpy(dtype=int)})


def work_waiting() -> tuple[int, int]:
    """(urgent complaints whose reply still waits for a person, all drafts that wait for a person)."""
    with session_scope() as s:
        open_draft = Draft.status.in_(("pending", "failed"))
        urgent = s.scalar(select(func.count(func.distinct(EmailItem.id))).join(Draft, Draft.email_item_id == EmailItem.id).where(
            open_draft, EmailItem.urgency == "High", EmailItem.is_complaint)) or 0
        return urgent, s.scalar(select(func.count(Draft.id)).where(open_draft)) or 0
