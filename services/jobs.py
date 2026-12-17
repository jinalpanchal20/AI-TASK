"""Scheduled jobs, including the hourly 'no missed enquiry' check."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any, Callable, Optional

from apscheduler.schedulers.base import BaseScheduler
from sqlalchemy import or_, select

from core.audit import audit, manager, notify
from core.config import settings, to_local, utcnow
from core.db import session_scope
from core.models import EmailItem, Enquiry, RawMessage, User
from services import followup, inbox, intake, sheets

log = logging.getLogger(__name__)
last_runs: dict[str, str] = {}


def guard_check() -> list[str]:
    """Find anything that could become a missed enquiry. Fixes what it can and reports everything to the manager."""
    now = utcnow()
    problems: list[str] = []
    with session_scope() as s:
        inactive = select(User.id).where(User.active.is_(False))
        for e in s.scalars(select(Enquiry).where(Enquiry.deal_status == "Open",
                                                 or_(Enquiry.owner_id.is_(None), Enquiry.owner_id.in_(inactive)))).all():
            owner = followup.assign_owner(s, e)
            problems.append(f"{e.ref} had no active owner; assigned to {owner.name if owner else 'NOBODY - add a user'}")
        for e in s.scalars(select(Enquiry).where(Enquiry.deal_status == "Open", Enquiry.next_followup_date.is_(None))).all():
            e.next_followup_date = followup.next_due(e.priority, now)
            problems.append(f"{e.ref} had no follow-up date; set by priority")
        for r in s.scalars(select(RawMessage).where(or_(
                RawMessage.status == "needs_attention",
                RawMessage.status.in_(("received", "failed", "processing")) & (RawMessage.saved_at < now - timedelta(hours=1))))):
            problems.append(f"RAW-{r.id} from {r.sender_email or 'unknown'} is not processed (status {r.status})")
        linked = or_(RawMessage.id.in_(select(Enquiry.raw_id).where(Enquiry.raw_id.is_not(None))),
                     RawMessage.id.in_(select(EmailItem.raw_id)))
        for r in s.scalars(select(RawMessage).where(RawMessage.status == "processed", ~linked)):
            problems.append(f"RAW-{r.id} is marked processed but has no enquiry or queue entry")
        hour = to_local(now).strftime("%Y-%m-%d %H")
        boss = manager(s)
        for p in problems:
            notify(s, boss.id if boss else None, "guard", p, f"guard:{p[:150]}:{hour}")
        audit(s, "guard_check", "", "; ".join(problems) or "No violations")
    return problems


def poll_inbox() -> Optional[dict[str, int]]:
    return inbox.fetch_inbox() if settings.gmail_ready else None


JOBS: dict[str, tuple[Callable[[], Any], dict[str, int]]] = {
    "Read Gmail inbox": (poll_inbox, {"seconds": settings.poll_seconds}),
    "Retry queue": (intake.process_queue, {"minutes": 1}),
    "Follow-up reminders and escalation": (followup.sweep, {"minutes": 30}),
    "Missed enquiry check": (guard_check, {"hours": 1}),
    "Daily report (if due)": (followup.daily_report, {"minutes": 15}),
    "Google Sheets sync": (sheets.sync, {"minutes": 5}),
}


def run_job(name: str) -> Any:
    """Run one job. Errors are logged and recorded but never stop the scheduler."""
    stamp = to_local(utcnow()).strftime("%d %b %H:%M:%S")
    try:
        result = JOBS[name][0]()
        last_runs[name] = f"{stamp} - OK"
        return result
    except Exception as exc:
        log.exception("Job '%s' failed", name)
        last_runs[name] = f"{stamp} - FAILED: {exc}"
        try:
            with session_scope() as s:
                audit(s, "job_failed", name, str(exc))
        except Exception:
            log.exception("Could not record the job failure")
        return f"Failed: {exc}"


def register(scheduler: BaseScheduler) -> None:
    """Every job also runs at start-up, so time spent switched off is caught up. All jobs are safe to repeat."""
    for i, (name, (_, interval)) in enumerate(JOBS.items()):
        scheduler.add_job(run_job, "interval", args=[name], id=name, coalesce=True, max_instances=1,
                          next_run_time=to_local(utcnow() + timedelta(seconds=5 + 3 * i)), **interval)
