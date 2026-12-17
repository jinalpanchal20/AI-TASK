"""Optional Google Sheets mirror of the enquiries table."""
from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select, update

from core.config import fmt, settings, utcnow
from core.db import session_scope
from core.models import Enquiry

HEADER = ["Ref", "Date", "Source", "Name", "Company", "Email", "Country", "Mobile", "Machine type", "Category", "Priority",
          "Priority reason", "Salesperson", "Lead category", "Deal status", "Next follow-up", "Missing fields"]


def to_row(e: Enquiry) -> list[str]:
    return [e.ref, fmt(e.enquiry_date), e.source, e.name or "", e.company or "", e.email or "", e.country or "", e.mobile or "",
            e.machine_type or "", e.category, e.priority, e.priority_reason, e.owner.name if e.owner else "", e.lead_category,
            e.deal_status, fmt(e.next_followup_date), ", ".join(e.missing_fields)]


def _worksheet() -> Any:
    import gspread

    return gspread.service_account(filename=settings.service_account_file).open_by_key(settings.sheet_id).sheet1


def sync() -> int:
    """Add or update rows changed since their last sync. A failure leaves them marked as changed for the next run."""
    if not settings.sheets_ready:
        return 0
    started = utcnow()
    with session_scope() as s:
        dirty = list(s.scalars(select(Enquiry).where(or_(Enquiry.sheet_synced_at.is_(None),
                                                         Enquiry.updated_at > Enquiry.sheet_synced_at)).order_by(Enquiry.id)))
    if not dirty:
        return 0
    ws = _worksheet()
    refs = ws.col_values(1)
    if not refs:
        ws.append_row(HEADER, value_input_option="RAW")
        refs = [HEADER[0]]
    index = {ref: i for i, ref in enumerate(refs, start=1)}
    # RAW stores text as text, so customer input can never run as a formula.
    changed = [{"range": f"A{index[e.ref]}", "values": [to_row(e)]} for e in dirty if e.ref in index]
    if changed:
        ws.batch_update(changed, value_input_option="RAW")
    new = [to_row(e) for e in dirty if e.ref not in index]
    if new:
        ws.append_rows(new, value_input_option="RAW")
    with session_scope() as s:  # keep updated_at, so a change made during the sync is picked up next time
        s.execute(update(Enquiry).where(Enquiry.id.in_([e.id for e in dirty]))
                  .values(sheet_synced_at=started, updated_at=Enquiry.updated_at)
                  .execution_options(synchronize_session=False))
    return len(dirty)
