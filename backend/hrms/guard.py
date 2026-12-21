"""Guard layer: role + ownership checks and audit logging for every service action.

Usage in a service method::

    with guarded(Action.TICKET_UPDATE, "ticket", ticket_id) as g:
        with SessionLocal() as db:
            g.check(db)                      # raises AuthorizationError if not allowed
            ...change data...
            g.audit_success(db, "ticket.status_updated", {...})
            db.commit()

* The actor always comes from :func:`hrms.context.get_current_user` - never from arguments.
* If the block raises, the attempt is audited after the transaction is gone:
  ``outcome="denied"`` for authorization failures, ``"failed"`` for everything else.
  (The audit write happens in its own transaction, so it survives the rollback.)
"""
from collections.abc import Iterator
from contextlib import contextmanager
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from hrms.audit import add_audit, log_event
from hrms.context import CurrentUser, Role, get_current_user
from hrms.errors import AuthenticationError, AuthorizationError
from hrms.models import Employee, LeaveRequest


class Action(StrEnum):
    """Every guarded operation of the service layer."""

    EMPLOYEE_CREATE = "employee.create"
    EMPLOYEE_READ = "employee.read"
    LEAVE_REGISTER = "leave.register"
    LEAVE_SUBMIT = "leave.submit"
    LEAVE_DECIDE = "leave.decide"
    LEAVE_APPLY_DIRECT = "leave.apply_direct"
    LEAVE_READ = "leave.read"
    LEAVE_LIST_PENDING = "leave.list_pending"
    TICKET_CREATE = "ticket.create"
    TICKET_UPDATE = "ticket.update_status"
    TICKET_READ = "ticket.read"
    MEETING_SCHEDULE = "meeting.schedule"
    MEETING_CANCEL = "meeting.cancel"
    MEETING_READ = "meeting.read"
    EMAIL_SEND = "email.send"
    EMAIL_READ_OUTBOX = "email.read_outbox"
    AUDIT_READ = "audit.read"


HR, MGR, EMP = Role.HR_ADMIN, Role.MANAGER, Role.EMPLOYEE

#: Actions limited to certain roles (no target employee involved).
ROLE_ONLY: dict[Action, frozenset[Role]] = {
    Action.EMPLOYEE_CREATE: frozenset({HR}),
    Action.LEAVE_REGISTER: frozenset({HR}),
    Action.LEAVE_APPLY_DIRECT: frozenset({HR}),
    Action.LEAVE_LIST_PENDING: frozenset({HR, MGR}),
    Action.TICKET_UPDATE: frozenset({HR}),
    Action.EMAIL_SEND: frozenset({HR, MGR}),
    Action.EMAIL_READ_OUTBOX: frozenset({HR}),
    Action.AUDIT_READ: frozenset({HR}),
}
#: Any logged-in user.
ANY_ROLE = frozenset({Action.EMPLOYEE_READ})
#: Only for yourself - not even HR may do these on someone's behalf.
SELF_ONLY = frozenset({Action.LEAVE_SUBMIT})
#: Yourself; a manager for direct reports; HR for everyone.
SELF_OR_SCOPE = frozenset({
    Action.LEAVE_READ,
    Action.TICKET_CREATE,
    Action.TICKET_READ,
    Action.MEETING_SCHEDULE,
    Action.MEETING_CANCEL,
    Action.MEETING_READ,
})


def is_direct_report(db: Session, manager_id: str, emp_id: str) -> bool:
    """True if ``emp_id`` reports directly to ``manager_id``."""
    found = db.scalar(
        select(Employee.emp_id).where(Employee.emp_id == emp_id, Employee.manager_id == manager_id)
    )
    return found is not None


def visible_employee_ids(db: Session, actor: CurrentUser) -> set[str] | None:
    """Employee IDs whose data ``actor`` may see; ``None`` means everyone (HR)."""
    if actor.is_hr:
        return None
    ids = {actor.emp_id}
    if actor.role is Role.MANAGER:
        ids.update(db.scalars(select(Employee.emp_id).where(Employee.manager_id == actor.emp_id)).all())
    return ids


def evaluate(action: Action, actor: CurrentUser, db: Session | None, target_emp_id: str | None) -> None:
    """Raise :class:`AuthorizationError` unless ``actor`` may perform ``action``."""
    if action in ANY_ROLE:
        return

    if action in ROLE_ONLY:
        if actor.role not in ROLE_ONLY[action]:
            raise AuthorizationError(f"Your role ({actor.role.value}) is not allowed to do this.")
        return

    if action in SELF_ONLY:
        if target_emp_id != actor.emp_id:
            raise AuthorizationError("You can only do this for yourself.")
        return

    if action in SELF_OR_SCOPE:
        if target_emp_id is None:
            raise AuthorizationError("A target employee is required.")
        if actor.is_hr or target_emp_id == actor.emp_id:
            return
        if actor.role is Role.MANAGER and db is not None and is_direct_report(db, actor.emp_id, target_emp_id):
            return
        raise AuthorizationError("You are not allowed to access another employee's data.")

    if action is Action.LEAVE_DECIDE:
        _evaluate_leave_decision(actor, db, target_emp_id)
        return

    raise AuthorizationError("This action is not permitted.")  # unknown action: deny by default


def _evaluate_leave_decision(actor: CurrentUser, db: Session | None, request_id: str | None) -> None:
    """Managers decide for their direct reports, HR for anyone; never for yourself."""
    if actor.role is Role.EMPLOYEE:
        raise AuthorizationError("Only managers and HR can decide leave requests.")
    if db is None or request_id is None:
        raise AuthorizationError("Cannot verify the leave request.")
    request = db.get(LeaveRequest, int(request_id))
    if request is None:
        return  # the service reports "not found"; nothing to protect
    if request.emp_id == actor.emp_id:
        raise AuthorizationError("You cannot decide your own leave request.")
    if actor.is_hr:
        return
    if not is_direct_report(db, actor.emp_id, request.emp_id):
        raise AuthorizationError("You can only decide leave for your direct reports.")


class Guard:
    """Handle for one guarded action; created by :func:`guarded`."""

    def __init__(self, action: Action, actor: CurrentUser, entity_type: str, entity_id: str):
        self.action = action
        self.actor = actor
        self.entity_type = entity_type
        self.entity_id = entity_id
        self.details: dict[str, Any] = {}

    def check(self, db: Session | None = None, target_emp_id: str | None = None) -> CurrentUser:
        """Authorize the action (needs ``db`` for ownership/manager checks)."""
        evaluate(self.action, self.actor, db, target_emp_id)
        return self.actor

    def audit_success(self, db: Session, action_name: str, details: dict[str, Any] | None = None) -> None:
        """Add the success audit row to the caller's transaction."""
        add_audit(
            db,
            action=action_name,
            actor_id=self.actor.emp_id,
            entity_type=self.entity_type,
            entity_id=self.entity_id,
            details=details,
            outcome="success",
        )


@contextmanager
def guarded(action: Action, entity_type: str, entity_id: str | int = "-") -> Iterator[Guard]:
    """Authenticate the caller, then audit a denied/failed attempt if the block raises."""
    try:
        actor = get_current_user()
    except AuthenticationError as exc:
        log_event(
            action=action.value, actor_id=None, entity_type=entity_type, entity_id=str(entity_id),
            outcome="denied", details={"error": str(exc)},
        )
        raise

    guard = Guard(action, actor, entity_type, str(entity_id))
    try:
        yield guard
    except AuthorizationError as exc:
        log_event(
            action=action.value, actor_id=actor.emp_id, entity_type=entity_type, entity_id=guard.entity_id,
            outcome="denied", details={**guard.details, "error": str(exc), "role": actor.role.value},
        )
        raise
    except Exception as exc:
        log_event(
            action=action.value, actor_id=actor.emp_id, entity_type=entity_type, entity_id=guard.entity_id,
            outcome="failed", details={**guard.details, "error": str(exc)[:300], "error_type": type(exc).__name__},
        )
        raise
