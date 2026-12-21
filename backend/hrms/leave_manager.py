"""Leave service: balances, requests, decisions and history.

Security notes
* The approver is ALWAYS the authenticated user (``hrms.context``); it is never an argument.
* Balance changes use one conditional ``UPDATE ... WHERE balance >= n`` so two concurrent
  approvals can never overdraw the balance.
* Request, history rows, balance change and audit row commit together or not at all.
"""
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hrms import database
from hrms.errors import ValidationFailed, validate_model
from hrms.guard import Action, Guard, guarded, visible_employee_ids
from hrms.idempotency import run_idempotent
from hrms.models import Employee, LeaveBalance, LeaveHistory, LeaveRequest
from hrms.schemas import LeaveApplyRequest, LeaveDecision, LeaveSubmit


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _deduct(db: Session, emp_id: str, days: int) -> None:
    """Atomically subtract ``days``; fail if the balance is too low (no overdraw possible)."""
    result = db.execute(
        update(LeaveBalance)
        .where(LeaveBalance.emp_id == emp_id, LeaveBalance.balance >= days)
        .values(balance=LeaveBalance.balance - days)
    )
    if result.rowcount != 1:
        if db.get(LeaveBalance, emp_id) is None:
            raise ValidationFailed("Employee leave balance is not registered.")
        raise ValidationFailed("Insufficient leave balance.")


def _request_to_dict(item: LeaveRequest) -> dict:
    return {
        "request_id": item.request_id,
        "emp_id": item.emp_id,
        "start_date": item.start_date.isoformat(),
        "end_date": item.end_date.isoformat(),
        "days_requested": item.days_requested,
        "reason": item.reason,
        "status": item.status,
    }


class LeaveManager:
    """Manage employee leave balances, requests and history using SQLAlchemy."""

    def register_employee(self, employee_id: str, balance: int = 20) -> None:
        """Create a leave balance for an existing employee (HR only)."""
        with guarded(Action.LEAVE_REGISTER, "leave_balance", employee_id) as g:
            g.check()
            if not 0 <= balance <= 365:
                raise ValidationFailed("Leave balance must be between 0 and 365.")
            with database.SessionLocal() as db:
                try:
                    if db.get(Employee, employee_id) is None:
                        raise ValidationFailed(f"Employee {employee_id} does not exist.")
                    if db.get(LeaveBalance, employee_id) is None:
                        db.add(LeaveBalance(emp_id=employee_id, balance=balance))
                        g.audit_success(db, "leave_balance.registered", {"balance": balance})
                        db.commit()
                except Exception:
                    db.rollback()
                    raise

    def get_leave_balance(self, employee_id: str) -> dict:
        """Return the employee's remaining leave balance (own / reports / HR)."""
        with guarded(Action.LEAVE_READ, "leave_balance", employee_id) as g:
            with database.SessionLocal() as db:
                g.check(db, employee_id)
                if db.get(Employee, employee_id) is None:
                    raise ValueError(f"Employee {employee_id} not found.")
                balance = db.get(LeaveBalance, employee_id)
                if balance is None:
                    raise ValueError(f"Leave balance for {employee_id} is not registered.")
                return {"emp_id": employee_id, "balance": balance.balance}

    def apply_leave(self, req: LeaveApplyRequest) -> dict:
        """Record already-approved leave for specific dates (HR only; not exposed to the AI).

        Creates an approved ``LeaveRequest`` so request and history IDs stay consistent.
        """
        dates = list(req.leave_dates)
        if not dates:
            raise ValidationFailed("At least one leave date is required.")
        if len(set(dates)) != len(dates):
            raise ValidationFailed("Duplicate leave dates are not allowed.")
        if any(day < date.today() for day in dates):
            raise ValidationFailed("Leave dates cannot be in the past.")
        dates.sort()

        with guarded(Action.LEAVE_APPLY_DIRECT, "leave_request", req.emp_id) as g:
            g.check()
            with database.SessionLocal() as db:
                try:
                    if db.get(Employee, req.emp_id) is None:
                        raise ValidationFailed(f"Employee {req.emp_id} not found.")
                    if db.get(LeaveBalance, req.emp_id) is None:
                        raise ValidationFailed(f"Leave balance for {req.emp_id} is not registered.")
                    existing = set(db.scalars(select(LeaveHistory.leave_date).where(
                        LeaveHistory.emp_id == req.emp_id, LeaveHistory.leave_date.in_(dates))).all())
                    if existing:
                        listed = ", ".join(d.isoformat() for d in sorted(existing))
                        raise ValidationFailed(f"Leave already exists for these dates: {listed}.")

                    _deduct(db, req.emp_id, len(dates))
                    approver = g.actor.emp_id if db.get(Employee, g.actor.emp_id) else None
                    request = LeaveRequest(
                        emp_id=req.emp_id, start_date=dates[0], end_date=dates[-1],
                        days_requested=len(dates), reason="Direct entry by HR", status="approved",
                        approver_id=approver, decided_at=datetime.now(UTC),
                    )
                    db.add(request)
                    db.flush()
                    g.entity_id = str(request.request_id)
                    db.add_all(LeaveHistory(emp_id=req.emp_id, leave_date=d, request_id=request.request_id)
                              for d in dates)
                    g.audit_success(db, "leave.applied_direct", {"emp_id": req.emp_id, "days": len(dates)})
                    try:
                        db.commit()
                    except IntegrityError as exc:
                        raise ValidationFailed("Leave application conflicts with an existing leave record.") from exc
                    remaining = db.get(LeaveBalance, req.emp_id).balance
                except Exception:
                    db.rollback()
                    raise
            return {
                "status": "approved",
                "emp_id": req.emp_id,
                "days_applied": len(dates),
                "remaining_balance": remaining,
                "request_id": request.request_id,
            }

    def get_leave_history(self, employee_id: str) -> dict:
        """Return leave history ordered by date (own / reports / HR)."""
        with guarded(Action.LEAVE_READ, "leave_history", employee_id) as g:
            with database.SessionLocal() as db:
                g.check(db, employee_id)
                if db.get(Employee, employee_id) is None:
                    raise ValueError(f"Employee {employee_id} does not exist.")
                records = db.scalars(
                    select(LeaveHistory)
                    .where(LeaveHistory.emp_id == employee_id)
                    .order_by(LeaveHistory.leave_date, LeaveHistory.history_id)
                ).all()
                return {
                    "emp_id": employee_id,
                    "history": [
                        {
                            "history_id": r.history_id,
                            "emp_id": r.emp_id,
                            "leave_date": r.leave_date.isoformat(),
                            "request_id": r.request_id,
                        }
                        for r in records
                    ],
                }

    def submit_leave_request(
        self,
        employee_id: str,
        start_date: date,
        end_date: date,
        reason: str = "",
        idempotency_key: str | None = None,
    ) -> dict:
        """Create a pending leave request for yourself without deducting balance."""
        with guarded(Action.LEAVE_SUBMIT, "leave_request", "new") as g:
            g.check(None, employee_id)  # only for yourself
            data = validate_model(
                LeaveSubmit, emp_id=employee_id, start_date=start_date, end_date=end_date, reason=reason
            )
            return run_idempotent(
                actor_id=g.actor.emp_id,
                action=Action.LEAVE_SUBMIT.value,
                key=idempotency_key,
                payload=data.model_dump(mode="json"),
                work=lambda db: self._submit(db, g, data),
            )

    @staticmethod
    def _submit(db: Session, g: Guard, data: LeaveSubmit) -> dict:
        if db.get(Employee, data.emp_id) is None:
            raise ValidationFailed(f"Employee {data.emp_id} not found.")
        balance = db.get(LeaveBalance, data.emp_id)
        if balance is None:
            raise ValidationFailed(f"Leave balance for {data.emp_id} is not registered.")
        wanted = _days(data.start_date, data.end_date)
        if len(wanted) > balance.balance:
            raise ValidationFailed(
                f"Insufficient leave balance: requested {len(wanted)}, available {balance.balance}."
            )
        if db.scalar(select(LeaveHistory.history_id).where(
                LeaveHistory.emp_id == data.emp_id, LeaveHistory.leave_date.between(data.start_date, data.end_date)
        ).limit(1)):
            raise ValidationFailed("Some requested dates already have approved leave.")
        if db.scalar(select(LeaveRequest.request_id).where(
                LeaveRequest.emp_id == data.emp_id, LeaveRequest.status == "pending",
                LeaveRequest.start_date <= data.end_date, LeaveRequest.end_date >= data.start_date,
        ).limit(1)):
            raise ValidationFailed("You already have a pending request that overlaps these dates.")

        request = LeaveRequest(
            emp_id=data.emp_id, start_date=data.start_date, end_date=data.end_date,
            days_requested=len(wanted), reason=data.reason, status="pending",
        )
        db.add(request)
        db.flush()  # generates request_id for the audit row
        g.entity_id = str(request.request_id)
        g.audit_success(db, "leave_request.submitted", {"days_requested": len(wanted), "status": "pending"})
        return _request_to_dict(request)

    def list_pending_leave_requests(self) -> list[dict]:
        """Pending requests the caller may decide (managers: reports; HR: all)."""
        with guarded(Action.LEAVE_LIST_PENDING, "leave_request", "*") as g:
            g.check()
            with database.SessionLocal() as db:
                visible = visible_employee_ids(db, g.actor)
                statement = select(LeaveRequest).where(LeaveRequest.status == "pending")
                statement = statement.where(LeaveRequest.emp_id != g.actor.emp_id)  # never your own
                if visible is not None:
                    statement = statement.where(LeaveRequest.emp_id.in_(visible))
                statement = statement.order_by(LeaveRequest.created_at, LeaveRequest.request_id)
                return [_request_to_dict(item) for item in db.scalars(statement).all()]

    def decide_leave_request(self, request_id: int, decision: str) -> dict:
        """Approve or reject a pending request as the logged-in manager/HR user.

        There is deliberately no ``approver_id`` parameter: the decision is made by the
        authenticated user, who must be the requester's manager or HR - never the requester.
        """
        with guarded(Action.LEAVE_DECIDE, "leave_request", str(request_id)) as g:
            data = validate_model(LeaveDecision, request_id=request_id, decision=decision)
            with database.SessionLocal() as db:
                try:
                    g.check(db, str(data.request_id))
                    result = self._decide(db, g, data)
                    db.commit()
                    return result
                except Exception:
                    db.rollback()
                    raise

    @staticmethod
    def _decide(db: Session, g: Guard, data: LeaveDecision) -> dict:
        request = db.get(LeaveRequest, data.request_id)
        if request is None:
            raise ValidationFailed(f"Leave request {data.request_id} not found.")
        if request.status != "pending":
            raise ValidationFailed("Only pending leave requests can be decided.")
        if db.get(Employee, g.actor.emp_id) is None:
            raise ValidationFailed(f"Approver {g.actor.emp_id} not found.")

        if data.decision == "approved":
            days = _days(request.start_date, request.end_date)
            existing = db.scalar(select(LeaveHistory.history_id).where(
                LeaveHistory.emp_id == request.emp_id, LeaveHistory.leave_date.in_(days)).limit(1))
            if existing:
                raise ValidationFailed("Approved leave already exists for some dates.")
            _deduct(db, request.emp_id, request.days_requested)
            # History rows carry the REQUEST's own id, so history joins to requests.
            db.add_all(LeaveHistory(emp_id=request.emp_id, leave_date=d, request_id=request.request_id)
                       for d in days)

        request.status = data.decision
        request.approver_id = g.actor.emp_id
        request.decided_at = datetime.now(UTC)
        g.audit_success(db, f"leave_request.{data.decision}",
                        {"days_requested": request.days_requested, "status": data.decision})
        db.flush()
        return {
            "request_id": request.request_id,
            "emp_id": request.emp_id,
            "status": request.status,
            "approver_id": request.approver_id,
            "days_requested": request.days_requested,
            "decided_at": request.decided_at.isoformat(),
        }
