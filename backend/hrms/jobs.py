"""Scheduled jobs (APScheduler): monthly accrual, year-end rollover, escalations, reminders.

Every job runs as the SYSTEM user through the normal services (guard + audit apply) and is safe to run
twice: the leave ledger and ``notify_once`` prevent duplicates. ``build_scheduler`` only builds the
scheduler; the API process starts it when ``SCHEDULER_ENABLED=true``.
"""
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from hrms import database
from hrms.config import get_settings
from hrms.context import SYSTEM_USER, acting_as
from hrms.guard import Action, guarded
from hrms.leave_manager import LeaveManager
from hrms.models import Employee, LeaveHistory, LeaveRequest, Ticket
from hrms.notification_manager import hr_admin_ids, notify_once
from hrms.ticket_manager import CLOSED_STATUSES, _aware

logger = logging.getLogger("atliq.jobs")


class ReminderManager:
    """Create reminders: leave tomorrow, approvals waiting, tickets due soon / overdue."""

    def send_reminders(self, now: datetime | None = None) -> dict:
        """Send today's reminders (each is created once). HR / scheduler only."""
        with guarded(Action.JOB_RUN, "job", "reminders") as g:
            g.check()
            moment = now or datetime.now(UTC)
            today, tomorrow = moment.date(), moment.date() + timedelta(days=1)
            counts = {"leave": 0, "approvals": 0, "tickets": 0}
            with database.SessionLocal() as db:
                try:
                    for emp_id in db.scalars(select(LeaveHistory.emp_id).where(
                            LeaveHistory.leave_date == tomorrow)).all():
                        counts["leave"] += notify_once(
                            db, emp_id, "reminder", f"You are on leave tomorrow ({tomorrow})")

                    pending = db.execute(
                        select(Employee.manager_id, LeaveRequest.request_id)
                        .join(Employee, Employee.emp_id == LeaveRequest.emp_id)
                        .where(LeaveRequest.status == "pending")).all()
                    waiting: dict[str, int] = {}
                    for manager_id, _ in pending:
                        for target in [manager_id] if manager_id else hr_admin_ids(db):
                            waiting[target] = waiting.get(target, 0) + 1
                    for target, count in waiting.items():
                        counts["approvals"] += notify_once(
                            db, target, "reminder", f"{count} leave request(s) waiting for you ({today})",
                            "Open the approvals inbox.", "/leave/approvals")

                    hr_ids = hr_admin_ids(db)
                    for t in db.scalars(select(Ticket).where(Ticket.status.notin_(CLOSED_STATUSES))).all():
                        due = _aware(t.due_at)
                        if due is None:
                            continue
                        if due < moment:
                            title = f"Ticket {t.ticket_id} breached its SLA"
                        elif due - moment <= timedelta(hours=4):
                            title = f"Ticket {t.ticket_id} is due within 4 hours"
                        else:
                            continue
                        for target in {*hr_ids, *([t.assignee_id] if t.assignee_id else [])}:
                            counts["tickets"] += notify_once(
                                db, target, "reminder", title, t.item, f"/tickets/{t.ticket_id}")
                    g.audit_success(db, "job.reminders", counts)
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            return counts


def _as_system(name: str, func: Callable[[], object]) -> Callable[[], None]:
    """Wrap a job: run as the SYSTEM user, log the result, never let an exception kill the scheduler."""

    def run() -> None:
        try:
            with acting_as(SYSTEM_USER):
                logger.info("job %s finished: %s", name, func())
        except Exception:
            logger.exception("job %s failed", name)

    run.__name__ = name
    return run


def job_accrual() -> None:
    """Monthly earned-leave accrual."""
    _as_system("accrual", lambda: LeaveManager().accrue_monthly())()


def job_year_end() -> None:
    """Year-end reset with carry-forward."""
    _as_system("year_end", lambda: LeaveManager().year_end_rollover())()


def job_escalation() -> None:
    """Escalate stale pending leave requests."""
    _as_system("escalation", lambda: LeaveManager().escalate_stale_requests())()


def job_reminders() -> None:
    """Daily reminders."""
    _as_system("reminders", lambda: ReminderManager().send_reminders())()


def job_demo_reset() -> None:
    """Nightly wipe + re-seed of the public demo (only registered when DEMO_MODE and DEMO_RESET_NIGHTLY)."""
    from hrms.demo import reset_demo_data

    _as_system("demo_reset", reset_demo_data)()


def build_scheduler() -> BackgroundScheduler:
    """Create (not start) the scheduler with all jobs registered."""
    scheduler = BackgroundScheduler(timezone="UTC")
    settings = get_settings()
    if settings.demo_mode and settings.demo_reset_nightly:
        scheduler.add_job(job_demo_reset, "cron", hour=settings.demo_reset_hour_utc, minute=0,
                          id="demo_reset", replace_existing=True)
    scheduler.add_job(job_year_end, "cron", month=1, day=1, hour=0, minute=5, id="year_end", replace_existing=True)
    scheduler.add_job(job_accrual, "cron", day=1, hour=0, minute=30, id="accrual", replace_existing=True)
    scheduler.add_job(job_escalation, "cron", minute=15, id="escalation", replace_existing=True)
    scheduler.add_job(job_reminders, "cron", hour=8, minute=0, id="reminders", replace_existing=True)
    return scheduler


def start_scheduler() -> BackgroundScheduler | None:
    """Start the scheduler if ``SCHEDULER_ENABLED`` is true; returns it (or ``None``)."""
    if not get_settings().scheduler_enabled:
        logger.info("scheduler disabled (SCHEDULER_ENABLED is not true)")
        return None
    scheduler = build_scheduler()
    scheduler.start()
    return scheduler


__all__ = ["ReminderManager", "build_scheduler", "start_scheduler"]
