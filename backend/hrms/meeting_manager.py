"""Meeting service with role-scoped access, audit and idempotent scheduling."""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from hrms import database
from hrms.errors import ValidationFailed
from hrms.guard import Action, Guard, guarded
from hrms.idempotency import run_idempotent
from hrms.models import Employee, Meeting, MeetingAttendee
from hrms.schemas import MeetingBase, MeetingCancelRequest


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
        meeting_dt = req.meeting_dt.replace(tzinfo=None)
        attendee_ids = list(dict.fromkeys([req.emp_id, *req.attendee_ids]))

        found = set(db.scalars(select(Employee.emp_id).where(Employee.emp_id.in_(attendee_ids))).all())
        missing = set(attendee_ids) - found
        if missing:
            raise ValidationFailed(f"Employee(s) not found: {', '.join(sorted(missing))}")

        conflicting = db.scalars(
            select(Meeting).join(MeetingAttendee).where(
                MeetingAttendee.emp_id.in_(attendee_ids), Meeting.meeting_dt == meeting_dt
            )
        ).first()
        if conflicting:
            raise ValidationFailed(
                f"One or more attendees already have a meeting at {meeting_dt.isoformat()}."
            )

        meeting = Meeting(meeting_dt=meeting_dt, topic=req.topic)
        meeting.attendees.extend(MeetingAttendee(emp_id=e) for e in attendee_ids)
        db.add(meeting)
        try:
            db.flush()
        except IntegrityError as exc:
            raise ValidationFailed("Meeting could not be saved. Check the employee IDs.") from exc
        g.entity_id = str(meeting.meeting_id)
        g.audit_success(db, "meeting.scheduled", {"attendees": attendee_ids, "topic": req.topic})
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
                        "attendees": [a.emp_id for a in m.attendees],
                    }
                    for m in meetings
                ]

    def cancel_meeting(self, req: MeetingCancelRequest) -> str:
        """Cancel a matching meeting of ``req.emp_id`` (you / your report / anyone for HR)."""
        meeting_dt = req.meeting_dt.replace(tzinfo=None)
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
