"""Ticket service: priority + SLA due time, assignee, status history, role-scoped access, audit."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from hrms import database
from hrms.errors import ValidationFailed
from hrms.guard import Action, guarded, visible_employee_ids
from hrms.idempotency import run_idempotent
from hrms.models import Employee, Ticket, TicketStatusHistory
from hrms.notification_manager import hr_admin_ids, notify
from hrms.schemas import TicketCreate, TicketStatusUpdate

#: Hours to resolve a ticket, by priority (the SLA).
SLA_HOURS = {"urgent": 4, "high": 24, "medium": 72, "low": 120}
CLOSED_STATUSES = ("Closed", "Rejected")


def _aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; they are UTC."""
    return value if value is None or value.tzinfo else value.replace(tzinfo=UTC)


def sla_state(ticket: Ticket, now: datetime | None = None) -> str:
    """``none`` (no SLA), ``on_track``, ``breached`` (still open and late) or ``met`` / ``missed`` (closed)."""
    due = _aware(ticket.due_at)
    if due is None:
        return "none"
    if ticket.status in CLOSED_STATUSES:
        finished = _aware(ticket.resolved_at) or _aware(ticket.updated_at)
        return "met" if finished <= due else "missed"
    return "breached" if (now or datetime.now(UTC)) > due else "on_track"


def ticket_to_dict(t: Ticket, now: datetime | None = None) -> dict:
    """JSON-friendly ticket."""
    return {
        "ticket_id": t.ticket_id,
        "emp_id": t.emp_id,
        "item": t.item,
        "reason": t.reason,
        "status": t.status,
        "priority": t.priority,
        "assignee_id": t.assignee_id,
        "due_at": t.due_at.isoformat() if t.due_at else None,
        "sla_state": sla_state(t, now),
        "created_at": t.created_at.isoformat() if t.created_at else "",
        "updated_at": t.updated_at.isoformat() if t.updated_at else "",
    }


class TicketManager:
    def create_ticket(self, req: TicketCreate, idempotency_key: str | None = None) -> str:
        """Create a ticket for yourself (managers: for reports; HR: for anyone)."""
        with guarded(Action.TICKET_CREATE, "ticket", "new") as g:
            with database.SessionLocal() as db:
                g.check(db, req.emp_id)  # authorize before revealing whether the employee exists

            def work(db) -> str:
                if db.get(Employee, req.emp_id) is None:
                    raise ValidationFailed(f"Employee '{req.emp_id}' not found.")
                ids = db.scalars(select(Ticket.ticket_id)).all()
                max_number = max(
                    (int(t[1:]) for t in ids if t.startswith("T") and t[1:].isdigit()), default=0
                )
                ticket_id = f"T{max_number + 1:04d}"
                g.entity_id = ticket_id
                now = datetime.now(UTC)
                db.add(Ticket(
                    ticket_id=ticket_id, emp_id=req.emp_id, item=req.item, reason=req.reason,
                    status="Open", priority=req.priority, created_at=now, updated_at=now,
                    due_at=now + timedelta(hours=SLA_HOURS[req.priority]),
                ))
                try:
                    db.flush()
                    db.add(TicketStatusHistory(ticket_id=ticket_id, from_status=None, to_status="Open",
                                               changed_by=g.actor.emp_id, note="Ticket created", changed_at=now))
                    g.audit_success(db, "ticket.created",
                                    {"emp_id": req.emp_id, "item": req.item, "priority": req.priority})
                    notify(db, [h for h in hr_admin_ids(db) if h != g.actor.emp_id], "ticket",
                           f"New {req.priority} ticket {ticket_id}", f"{req.item} for {req.emp_id}.",
                           f"/tickets/{ticket_id}")
                    db.flush()
                except IntegrityError as exc:
                    raise ValidationFailed("Could not create ticket due to a database constraint.") from exc
                return f"Ticket {ticket_id} created for {req.emp_id}."

            return run_idempotent(
                actor_id=g.actor.emp_id, action=Action.TICKET_CREATE.value, key=idempotency_key,
                payload=req.model_dump(mode="json"), work=work,
            )

    def update_ticket_status(self, req: TicketStatusUpdate, ticket_id: str) -> str:
        """Change a ticket's status (HR only)."""
        with guarded(Action.TICKET_UPDATE, "ticket", ticket_id) as g:
            g.check()
            with database.SessionLocal() as db:
                try:
                    ticket = db.get(Ticket, ticket_id)
                    if ticket is None:
                        raise ValidationFailed(f"Ticket '{ticket_id}' not found.")
                    previous = ticket.status
                    now = datetime.now(UTC)
                    ticket.status = req.status
                    ticket.updated_at = now
                    ticket.resolved_at = now if req.status in CLOSED_STATUSES else None
                    db.add(TicketStatusHistory(ticket_id=ticket_id, from_status=previous, to_status=req.status,
                                               changed_by=g.actor.emp_id, note=req.note, changed_at=now))
                    g.audit_success(db, "ticket.status_updated", {"from": previous, "to": req.status})
                    notify(db, [ticket.emp_id] if ticket.emp_id != g.actor.emp_id else [], "ticket",
                           f"Ticket {ticket_id} is now {req.status}", ticket.item, f"/tickets/{ticket_id}")
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            return f"Ticket {ticket_id} status updated to {req.status}."

    def assign_ticket(self, ticket_id: str, assignee_id: str) -> dict:
        """Assign a ticket to an active employee (HR only); the assignee is notified."""
        with guarded(Action.TICKET_ASSIGN, "ticket", ticket_id) as g:
            g.check()
            with database.SessionLocal() as db:
                try:
                    ticket = db.get(Ticket, ticket_id)
                    if ticket is None:
                        raise ValidationFailed(f"Ticket '{ticket_id}' not found.")
                    assignee = db.get(Employee, assignee_id)
                    if assignee is None or assignee.status == "inactive":
                        raise ValidationFailed(f"Employee '{assignee_id}' not found or not active.")
                    previous = ticket.assignee_id
                    ticket.assignee_id = assignee_id
                    ticket.updated_at = datetime.now(UTC)
                    g.audit_success(db, "ticket.assigned", {"from": previous, "to": assignee_id})
                    notify(db, [assignee_id], "ticket", f"Ticket {ticket_id} assigned to you",
                           ticket.item, f"/tickets/{ticket_id}")
                    db.commit()
                    return ticket_to_dict(ticket)
                except Exception:
                    db.rollback()
                    raise

    def get_ticket_history(self, ticket_id: str) -> list[dict]:
        """Status history of a ticket, oldest first (own / reports / HR)."""
        with guarded(Action.TICKET_READ, "ticket", ticket_id) as g:
            with database.SessionLocal() as db:
                ticket = db.get(Ticket, ticket_id)
                if ticket is None:
                    raise ValidationFailed(f"Ticket '{ticket_id}' not found.")
                g.check(db, ticket.emp_id)
                rows = db.scalars(select(TicketStatusHistory).where(TicketStatusHistory.ticket_id == ticket_id)
                                  .order_by(TicketStatusHistory.changed_at, TicketStatusHistory.id)).all()
                return [{"from_status": r.from_status, "to_status": r.to_status, "changed_by": r.changed_by,
                         "note": r.note, "changed_at": r.changed_at.isoformat()} for r in rows]

    def list_tickets(
        self,
        employee_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, str]]:
        """List tickets the caller may see (own; managers: + reports; HR: all)."""
        with guarded(Action.TICKET_READ, "ticket", employee_id or "*") as g:
            with database.SessionLocal() as db:
                if employee_id:
                    g.check(db, employee_id)
                visible = None if employee_id else visible_employee_ids(db, g.actor)
                statement = select(Ticket).order_by(Ticket.created_at.desc(), Ticket.ticket_id.desc())
                if employee_id:
                    statement = statement.where(Ticket.emp_id == employee_id)
                elif visible is not None:
                    statement = statement.where(Ticket.emp_id.in_(visible))
                if status:
                    statement = statement.where(Ticket.status.ilike(status))
                now = datetime.now(UTC)
                return [ticket_to_dict(t, now) for t in db.scalars(statement).all()]
