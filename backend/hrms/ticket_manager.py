"""Ticket service with role-scoped access, audit and idempotent creation."""
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from hrms import database
from hrms.errors import ValidationFailed
from hrms.guard import Action, guarded, visible_employee_ids
from hrms.idempotency import run_idempotent
from hrms.models import Employee, Ticket
from hrms.schemas import TicketCreate, TicketStatusUpdate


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
                    status="Open", created_at=now, updated_at=now,
                ))
                try:
                    g.audit_success(db, "ticket.created", {"emp_id": req.emp_id, "item": req.item})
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
                    ticket.status = req.status
                    ticket.updated_at = datetime.now(UTC)
                    g.audit_success(db, "ticket.status_updated", {"from": previous, "to": req.status})
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            return f"Ticket {ticket_id} status updated to {req.status}."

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
                tickets = db.scalars(statement).all()
                return [
                    {
                        "ticket_id": t.ticket_id,
                        "emp_id": t.emp_id,
                        "item": t.item,
                        "reason": t.reason,
                        "status": t.status,
                        "created_at": t.created_at.isoformat() if t.created_at else "",
                        "updated_at": t.updated_at.isoformat() if t.updated_at else "",
                    }
                    for t in tickets
                ]
