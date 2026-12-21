"""IT / equipment tickets."""
from fastapi import APIRouter

from api.deps import AUTHENTICATED, Caller, IdempotencyKey
from api.schemas import TicketCreateBody, TicketStatusBody
from hrms.schemas import TicketAssign, TicketCreate, TicketStatusUpdate
from hrms.ticket_manager import TicketManager

router = APIRouter(prefix="/api/tickets", tags=["tickets"], dependencies=AUTHENTICATED)
tickets = TicketManager()


@router.get("", summary="Tickets you may see (own; managers: reports; HR: all)")
def list_tickets(employee_id: str | None = None, status: str | None = None) -> list[dict]:
    return tickets.list_tickets(employee_id=employee_id, status=status)


@router.post("", status_code=201, summary="Create a ticket")
def create_ticket(body: TicketCreateBody, user: Caller, idempotency_key: IdempotencyKey = None) -> dict:
    data = body.model_dump()
    data["emp_id"] = data["emp_id"] or user.emp_id
    return {"message": tickets.create_ticket(TicketCreate(**data), idempotency_key=idempotency_key)}


@router.patch("/{ticket_id}/status", summary="Change the status (HR only)")
def update_status(ticket_id: str, body: TicketStatusBody) -> dict:
    return {"message": tickets.update_ticket_status(TicketStatusUpdate(**body.model_dump()), ticket_id)}


@router.post("/{ticket_id}/assign", summary="Assign a ticket (HR only)")
def assign(ticket_id: str, body: TicketAssign) -> dict:
    return tickets.assign_ticket(ticket_id, body.assignee_id)


@router.get("/{ticket_id}/history", summary="Status history of a ticket")
def history(ticket_id: str) -> list[dict]:
    return tickets.get_ticket_history(ticket_id)
