"""Meeting service: scheduling with overlap checks, free-slot finder, role-scoped access, audit.

Meeting times are stored as naive UTC. Working hours and weekends are judged in each attendee's own
timezone (``employees.timezone``).
"""
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from hrms import database
from hrms.config import get_settings
from hrms.errors import ValidationFailed, validate_model
from hrms.guard import Action, Guard, guarded
from hrms.idempotency import run_idempotent
from hrms.models import Employee, Holiday, LeaveHistory, Meeting, MeetingAttendee
from hrms.notification_manager import notify
from hrms.schemas import FreeSlotRequest, MeetingBase, MeetingCancelRequest

SLOT_STEP_MINUTES = 15


def to_naive_utc(value: datetime) -> datetime:
    """Aware datetimes are converted to UTC; naive ones are taken as UTC already."""
    if value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


class MeetingManager:
    """Manage meetings and attendees using SQLAlchemy."""

    def schedule_meeting(self, req: MeetingBase, idempotency_key: str | None = None) -> str:
        """Schedule one meeting; the organiser must be you (managers: a report; HR: anyone)."""
        with guarded(Action.MEETING_SCHEDULE, "meeting", "new") as g:
            with database.SessionLocal() as db:
                g.check(db, req.emp_id)
            return run_idempotent(
                actor_id=g.actor.emp_id,
                action=Action.MEETING_SCHEDULE.value,
                key=idempotency_key,
                payload=req.model_dump(mode="json"),
                work=lambda db: self._schedule(db, g, req),
            )

    @staticmethod
    def _schedule(db: Session, g: Guard, req: MeetingBase) -> str:
        meeting_dt = to_naive_utc(req.meeting_dt)
        attendee_ids = list(dict.fromkeys([req.emp_id, *req.attendee_ids]))

        found = set(db.scalars(select(Employee.emp_id).where(Employee.emp_id.in_(attendee_ids))).all())
        missing = set(attendee_ids) - found
        if missing:
            raise ValidationFailed(f"Employee(s) not found: {', '.join(sorted(missing))}")

        meeting_end = meeting_dt + timedelta(minutes=req.duration_minutes)
        nearby = db.scalars(
            select(Meeting).join(MeetingAttendee).where(
                MeetingAttendee.emp_id.in_(attendee_ids),
                Meeting.meeting_dt < meeting_end,
                Meeting.meeting_dt > meeting_dt - timedelta(minutes=480),
            )
        ).unique().all()
        conflicting = [m for m in nearby if m.meeting_dt + timedelta(minutes=m.duration_minutes) > meeting_dt]
        if conflicting:
            raise ValidationFailed(
                f"One or more attendees already have a meeting at {meeting_dt.isoformat()}."
            )

        meeting = Meeting(meeting_dt=meeting_dt, topic=req.topic, duration_minutes=req.duration_minutes)
        meeting.attendees.extend(MeetingAttendee(emp_id=e) for e in attendee_ids)
        db.add(meeting)
        try:
            db.flush()
        except IntegrityError as exc:
            raise ValidationFailed("Meeting could not be saved. Check the employee IDs.") from exc
        g.entity_id = str(meeting.meeting_id)
        g.audit_success(db, "meeting.scheduled", {"attendees": attendee_ids, "topic": req.topic})
        notify(db, [a for a in attendee_ids if a != g.actor.emp_id], "meeting", f"Meeting: {req.topic}",
               f"{meeting_dt.isoformat()} UTC, {req.duration_minutes} min.")
        return (
            f"Meeting '{meeting.topic}' scheduled for {meeting.meeting_dt.isoformat()} "
            f"with attendees {', '.join(attendee_ids)} (Meeting ID: {meeting.meeting_id})."
        )

    def get_meetings(self, employee_id: str) -> list[dict]:
        """Return meetings for an employee (own / reports / HR), including attendee IDs."""
        with guarded(Action.MEETING_READ, "meeting", employee_id) as g:
            with database.SessionLocal() as db:
                g.check(db, employee_id)
                if db.get(Employee, employee_id) is None:
                    raise ValueError(f"Employee {employee_id} not found.")
                meetings = db.scalars(
                    select(Meeting).join(MeetingAttendee)
                    .where(MeetingAttendee.emp_id == employee_id)
                    .options(selectinload(Meeting.attendees))
                    .order_by(Meeting.meeting_dt)
                ).unique().all()
                return [
                    {
                        "meeting_id": m.meeting_id,
                        "date": m.meeting_dt.isoformat(),
                        "topic": m.topic,
                        "duration_minutes": m.duration_minutes,
                        "attendees": [a.emp_id for a in m.attendees],
                    }
                    for m in meetings
                ]

    def cancel_meeting(self, req: MeetingCancelRequest) -> str:
        """Cancel a matching meeting of ``req.emp_id`` (you / your report / anyone for HR)."""
        meeting_dt = to_naive_utc(req.meeting_dt)
        with guarded(Action.MEETING_CANCEL, "meeting", "-") as g:
            with database.SessionLocal() as db:
                try:
                    g.check(db, req.emp_id)
                    statement = (
                        select(Meeting).join(MeetingAttendee)
                        .where(MeetingAttendee.emp_id == req.emp_id, Meeting.meeting_dt == meeting_dt)
                        .options(selectinload(Meeting.attendees))
                    )
                    if req.topic:
                        statement = statement.where(Meeting.topic == req.topic)
                    meeting = db.scalars(statement).unique().first()
                    if meeting is None:
                        raise ValidationFailed(f"No matching meeting found for employee {req.emp_id}.")

                    meeting_id, topic = meeting.meeting_id, meeting.topic
                    g.entity_id = str(meeting_id)
                    g.audit_success(db, "meeting.cancelled",
                                    {"topic": topic, "attendees": [a.emp_id for a in meeting.attendees]})
                    db.delete(meeting)
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            return f"Meeting '{topic}' at {meeting_dt.isoformat()} (Meeting ID: {meeting_id}) cancelled."

    def find_free_slots(
        self,
        emp_ids: list[str],
        from_date: date,
        to_date: date,
        duration_minutes: int = 30,
        max_slots: int = 10,
        display_timezone: str | None = None,
    ) -> dict:
        """Find times when ALL listed employees are free, inside everyone's working hours.

        Skips weekends, company holidays, approved leave days and existing meetings, judged in each
        person's own timezone. Slots start every 15 minutes and are shown in ``display_timezone``
        (default: the caller's timezone). Dates are searched as UTC days.
        """
        with guarded(Action.MEETING_FIND_SLOTS, "meeting", "slots") as g:
            data = validate_model(
                FreeSlotRequest, emp_ids=emp_ids, from_date=from_date, to_date=to_date,
                duration_minutes=duration_minutes, max_slots=max_slots, display_timezone=display_timezone,
            )
            wanted = list(dict.fromkeys(data.emp_ids))
            settings = get_settings()
            with database.SessionLocal() as db:
                people = {e.emp_id: e for e in db.scalars(select(Employee).where(Employee.emp_id.in_(wanted))).all()}
                missing = set(wanted) - set(people)
                if missing:
                    raise ValidationFailed(f"Employee(s) not found: {', '.join(sorted(missing))}")
                caller = db.get(Employee, g.actor.emp_id)
                shown_tz = ZoneInfo(data.display_timezone or (caller.timezone if caller else "UTC"))

                window_start = datetime.combine(data.from_date, time.min) - timedelta(days=1)
                window_end = datetime.combine(data.to_date, time.max) + timedelta(days=1)
                busy: dict[str, list[tuple[datetime, datetime]]] = {e: [] for e in wanted}
                rows = db.execute(
                    select(MeetingAttendee.emp_id, Meeting.meeting_dt, Meeting.duration_minutes)
                    .join(Meeting).where(MeetingAttendee.emp_id.in_(wanted),
                                         Meeting.meeting_dt.between(window_start, window_end))
                ).all()
                for emp_id, start, minutes in rows:
                    busy[emp_id].append((start, start + timedelta(minutes=minutes)))
                leave_days: dict[str, set[date]] = {e: set() for e in wanted}
                for emp_id, day in db.execute(select(LeaveHistory.emp_id, LeaveHistory.leave_date).where(
                        LeaveHistory.emp_id.in_(wanted),
                        LeaveHistory.leave_date.between(data.from_date - timedelta(days=1),
                                                        data.to_date + timedelta(days=1)))).all():
                    leave_days[emp_id].add(day)
                holidays = set(db.scalars(select(Holiday.holiday_date)).all())

            zones = {e: ZoneInfo(people[e].timezone) for e in wanted}
            step, length = timedelta(minutes=SLOT_STEP_MINUTES), timedelta(minutes=data.duration_minutes)
            now = datetime.now(UTC).replace(tzinfo=None)
            cursor = datetime.combine(data.from_date, time.min)
            last = datetime.combine(data.to_date, time.max)
            slots = []
            while cursor <= last and len(slots) < data.max_slots:
                end = cursor + length
                if cursor >= now and all(
                    self._is_free(cursor, end, zones[e], busy[e], leave_days[e], holidays, settings)
                    for e in wanted
                ):
                    start_utc = cursor.replace(tzinfo=UTC)
                    slots.append({
                        "start_utc": start_utc.isoformat(),
                        "end_utc": end.replace(tzinfo=UTC).isoformat(),
                        "start_local": start_utc.astimezone(shown_tz).isoformat(),
                    })
                cursor += step
            return {"timezone": str(shown_tz), "duration_minutes": data.duration_minutes, "slots": slots}

    @staticmethod
    def _is_free(start, end, zone, busy, leave_days, holidays, settings) -> bool:
        """Is [start, end) (naive UTC) a free working slot for one person?"""
        local_start = start.replace(tzinfo=UTC).astimezone(zone)
        local_end = end.replace(tzinfo=UTC).astimezone(zone)
        day = local_start.date()
        if local_end.date() != day or day.weekday() >= 5 or day in holidays or day in leave_days:
            return False
        opens = local_start.replace(hour=settings.work_day_start_hour, minute=0, second=0, microsecond=0)
        closes = (local_start.replace(hour=0, minute=0, second=0, microsecond=0)
                  + timedelta(hours=settings.work_day_end_hour))
        if local_start < opens or local_end > closes:
            return False
        return not any(b_start < end and b_end > start for b_start, b_end in busy)
