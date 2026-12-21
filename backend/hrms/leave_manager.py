"""Leave service: balances, requests, decisions, cancellation, accrual, escalation, delegation.

Security notes
* The approver is ALWAYS the authenticated user (``hrms.context``); it is never an argument.
* Balance changes use one conditional ``UPDATE ... WHERE balance >= n`` so two concurrent
  approvals can never overdraw the balance.
* Request, history rows, balance change, notifications and audit row commit together or not at all.

Rules (see ``hrms.leave_policy``): three leave types with yearly quotas, monthly accrual for earned
leave, carry-forward caps, weekends and holidays excluded, half-day requests, team-coverage warnings.
"""
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hrms import database
from hrms.config import get_settings
from hrms.errors import ValidationFailed, validate_model
from hrms.guard import Action, Guard, decidable_employee_ids, guarded
from hrms.idempotency import run_idempotent
from hrms.leave_policy import (
    ACCRUES_MONTHLY,
    BALANCE_COLUMN,
    LeaveType,
    carry_forward_cap,
    get_balance,
    monthly_accrual,
    opening_balances,
    working_days,
    yearly_quota,
)
from hrms.models import (
    Delegation,
    Employee,
    LeaveBalance,
    LeaveHistory,
    LeaveLedger,
    LeaveRequest,
)
from hrms.notification_manager import hr_admin_ids, notify
from hrms.schemas import DelegationCreate, LeaveApplyRequest, LeaveDecision, LeaveSubmit


def _fmt(days: float) -> str:
    """6.0 -> '6', 0.5 -> '0.5'."""
    return f"{days:g}"


def _aware(value: datetime) -> datetime:
    """SQLite returns naive datetimes; they are always UTC."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _column(leave_type: str):
    return getattr(LeaveBalance, BALANCE_COLUMN[LeaveType(leave_type)])


def _deduct(db: Session, emp_id: str, days: float, leave_type: str = "casual", allow_overdraft: bool = False) -> None:
    """Atomically subtract ``days``; fail if the balance is too low unless a human approved an overdraft."""
    column = _column(leave_type)
    condition = [LeaveBalance.emp_id == emp_id]
    if not allow_overdraft:
        condition.append(column >= days)
    result = db.execute(update(LeaveBalance).where(*condition).values({column.key: column - days}))
    if result.rowcount != 1:
        if db.get(LeaveBalance, emp_id) is None:
            raise ValidationFailed("Employee leave balance is not registered.")
        raise ValidationFailed(f"Insufficient {leave_type} leave balance.")


def _credit(db: Session, emp_id: str, days: float, leave_type: str) -> None:
    """Give ``days`` back (cancelled leave)."""
    column = _column(leave_type)
    db.execute(update(LeaveBalance).where(LeaveBalance.emp_id == emp_id).values({column.key: column + days}))


def _request_to_dict(item: LeaveRequest) -> dict:
    return {
        "request_id": item.request_id,
        "emp_id": item.emp_id,
        "start_date": item.start_date.isoformat(),
        "end_date": item.end_date.isoformat(),
        "days_requested": item.days_requested,
        "reason": item.reason,
        "status": item.status,
        "leave_type": item.leave_type,
        "half_day": item.half_day,
        "escalated": item.escalated_at is not None,
    }


def team_coverage_warnings(db: Session, request: LeaveRequest) -> list[str]:
    """Warn for each day on which more than the threshold share of the requester's team is off.

    The team is the requester's department (or, without one, everybody with the same manager).
    Approved leave and other pending requests count as "off"; the request itself is included.
    """
    employee = db.get(Employee, request.emp_id)
    if employee is None:
        return []
    if employee.department_id is not None:
        team_filter = Employee.department_id == employee.department_id
    elif employee.manager_id is not None:
        team_filter = Employee.manager_id == employee.manager_id
    else:
        return []
    team = set(db.scalars(select(Employee.emp_id).where(team_filter, Employee.status != "inactive")).all())
    team.add(employee.emp_id)
    if len(team) < 2:
        return []
    threshold = get_settings().team_coverage_threshold
    days = working_days(db, request.start_date, request.end_date)
    warnings = []
    for day in days:
        off = set(db.scalars(select(LeaveHistory.emp_id).where(
            LeaveHistory.emp_id.in_(team), LeaveHistory.leave_date == day)).all())
        off.update(db.scalars(select(LeaveRequest.emp_id).where(
            LeaveRequest.emp_id.in_(team), LeaveRequest.status == "pending",
            LeaveRequest.start_date <= day, LeaveRequest.end_date >= day)).all())
        off.add(employee.emp_id)
        share = len(off) / len(team)
        if share > threshold:
            warnings.append(
                f"{day.isoformat()}: {len(off)} of {len(team)} team members ({share:.0%}) would be off "
                f"(limit {threshold:.0%})."
            )
    return warnings


class LeaveManager:
    """Manage employee leave balances, requests and history using SQLAlchemy."""

    # ------------------------------------------------------------------ balances
    def register_employee(self, employee_id: str, balance: int = 20) -> None:
        """Create the leave balances of an existing employee (HR only); ``balance`` = casual days."""
        with guarded(Action.LEAVE_REGISTER, "leave_balance", employee_id) as g:
            g.check()
            if not 0 <= balance <= 365:
                raise ValidationFailed("Leave balance must be between 0 and 365.")
            with database.SessionLocal() as db:
                try:
                    if db.get(Employee, employee_id) is None:
                        raise ValidationFailed(f"Employee {employee_id} does not exist.")
                    if db.get(LeaveBalance, employee_id) is None:
                        values = {**opening_balances(), "balance": float(balance)}
                        db.add(LeaveBalance(emp_id=employee_id, **values))
                        g.audit_success(db, "leave_balance.registered", {"balance": balance})
                        db.commit()
                except Exception:
                    db.rollback()
                    raise

    def get_leave_balance(self, employee_id: str) -> dict:
        """Return the remaining balances (own / reports / HR).

        ``balance`` is the casual balance (backward compatible); ``balances`` has every type.
        """
        with guarded(Action.LEAVE_READ, "leave_balance", employee_id) as g:
            with database.SessionLocal() as db:
                g.check(db, employee_id)
                if db.get(Employee, employee_id) is None:
                    raise ValueError(f"Employee {employee_id} not found.")
                row = db.get(LeaveBalance, employee_id)
                if row is None:
                    raise ValueError(f"Leave balance for {employee_id} is not registered.")
                balances = {t.value: get_balance(row, t) for t in LeaveType}
                return {"emp_id": employee_id, "balance": balances["casual"], "balances": balances}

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

                    _deduct(db, req.emp_id, len(dates), req.leave_type)
                    approver = g.actor.emp_id if db.get(Employee, g.actor.emp_id) else None
                    request = LeaveRequest(
                        emp_id=req.emp_id, start_date=dates[0], end_date=dates[-1],
                        days_requested=len(dates), reason="Direct entry by HR", status="approved",
                        approver_id=approver, decided_at=datetime.now(UTC), leave_type=req.leave_type,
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
                    remaining = get_balance(db.get(LeaveBalance, req.emp_id), LeaveType(req.leave_type))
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

    # ------------------------------------------------------------------ requests
    def submit_leave_request(
        self,
        employee_id: str,
        start_date: date,
        end_date: date,
        reason: str = "",
        idempotency_key: str | None = None,
        leave_type: str = "casual",
        half_day: str | None = None,
    ) -> dict:
        """Create a pending leave request for yourself without deducting balance.

        Weekends and holidays are not counted. ``half_day`` (``first_half`` / ``second_half``) is for a
        single date and counts 0.5 day. The result may contain team-coverage ``warnings``.
        """
        with guarded(Action.LEAVE_SUBMIT, "leave_request", "new") as g:
            g.check(None, employee_id)  # only for yourself
            data = validate_model(
                LeaveSubmit, emp_id=employee_id, start_date=start_date, end_date=end_date, reason=reason,
                leave_type=leave_type, half_day=half_day,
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
        employee = db.get(Employee, data.emp_id)
        if employee is None:
            raise ValidationFailed(f"Employee {data.emp_id} not found.")
        balance = db.get(LeaveBalance, data.emp_id)
        if balance is None:
            raise ValidationFailed(f"Leave balance for {data.emp_id} is not registered.")
        wanted = working_days(db, data.start_date, data.end_date)
        if not wanted:
            raise ValidationFailed("The selected dates are only weekends or holidays - no leave is needed.")
        days = 0.5 if data.half_day else float(len(wanted))
        available = get_balance(balance, LeaveType(data.leave_type))
        auto_policy = get_settings().leave_auto_approve
        over_balance = days > available
        if over_balance and auto_policy:
            manager = db.get(Employee, employee.manager_id) if employee.manager_id else None
            others = [a for a in hr_admin_ids(db) if a != employee.emp_id]
            if not ((manager and manager.status != "inactive") or others):
                raise ValidationFailed(
                    "This request exceeds your balance and there is nobody who can approve it "
                    "(no active manager and no other HR admin). Ask HR to assign you a manager.")
        if over_balance and not auto_policy:
            raise ValidationFailed(
                f"Insufficient {data.leave_type} leave balance: requested {_fmt(days)}, available {_fmt(available)}."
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
            days_requested=days, reason=data.reason, status="pending",
            leave_type=data.leave_type, half_day=data.half_day,
        )
        db.add(request)
        db.flush()  # generates request_id for the audit row
        g.entity_id = str(request.request_id)
        g.audit_success(db, "leave_request.submitted",
                        {"days_requested": days, "status": "pending", "leave_type": data.leave_type})
        warnings = team_coverage_warnings(db, request)

        if auto_policy and not over_balance:
            # Policy decision by the system (not by the AI): the request fits the balance.
            # Team-coverage warnings stay informational and are returned and sent to the manager.
            _deduct(db, request.emp_id, days, request.leave_type)
            db.add_all(LeaveHistory(emp_id=request.emp_id, leave_date=d, request_id=request.request_id)
                       for d in wanted)
            request.status = "approved"
            request.approver_id = None
            request.decided_at = datetime.now(UTC)
            g.audit_success(db, "leave_request.auto_approved",
                            {"days_requested": days, "status": "approved", "leave_type": data.leave_type,
                             "policy": "within balance", "coverage_warnings": warnings})
            notify(db, [request.emp_id], "leave_decision", "Your leave was approved automatically",
                   f"{request.start_date} to {request.end_date} ({request.leave_type}) is within your balance.",
                   "/leave")
            if employee.manager_id and employee.manager_id != employee.emp_id:
                notify(db, [employee.manager_id], "leave_request", f"{employee.name} is on leave",
                       f"{_fmt(days)} day(s) {data.leave_type}, {data.start_date} to {data.end_date} (auto-approved)."
                       + (" " + " ".join(warnings) if warnings else ""))
            result = _request_to_dict(request)
            result.update(auto_approved=True, warnings=warnings,
                          message="Approved automatically: you have enough leave balance.")
            return result

        approvers = [employee.manager_id] if employee.manager_id else hr_admin_ids(db)
        reason_for_review = "exceeds the leave balance"
        notify(db, [a for a in approvers if a != employee.emp_id], "leave_request",
               f"Leave request from {employee.name}",
               f"{_fmt(days)} day(s) {data.leave_type} leave, {data.start_date} to {data.end_date}"
               + (f" ({reason_for_review})." if auto_policy else "."),
               f"/leave/approvals/{request.request_id}")
        result = _request_to_dict(request)
        result["warnings"] = warnings
        result["auto_approved"] = False
        result["message"] = (
            f"Sent for manager/HR approval: this request {reason_for_review}." if auto_policy
            else "Sent for manager/HR approval.")
        return result

    def list_leave_requests(self, employee_id: str, status: str | None = None) -> list[dict]:
        """Leave requests of an employee (own / reports / HR), newest first."""
        with guarded(Action.LEAVE_READ, "leave_request", employee_id) as g:
            with database.SessionLocal() as db:
                g.check(db, employee_id)
                statement = select(LeaveRequest).where(LeaveRequest.emp_id == employee_id)
                if status:
                    statement = statement.where(LeaveRequest.status == status)
                statement = statement.order_by(LeaveRequest.request_id.desc())
                return [_request_to_dict(r) for r in db.scalars(statement).all()]

    def list_pending_leave_requests(self) -> list[dict]:
        """Pending requests the caller may decide (managers: reports + delegated reports; HR: all)."""
        with guarded(Action.LEAVE_LIST_PENDING, "leave_request", "*") as g:
            g.check()
            with database.SessionLocal() as db:
                visible = decidable_employee_ids(db, g.actor)
                statement = select(LeaveRequest).where(LeaveRequest.status == "pending")
                statement = statement.where(LeaveRequest.emp_id != g.actor.emp_id)  # never your own
                if visible is not None:
                    statement = statement.where(LeaveRequest.emp_id.in_(visible))
                statement = statement.order_by(LeaveRequest.created_at, LeaveRequest.request_id)
                result = []
                for item in db.scalars(statement).all():
                    row = _request_to_dict(item)
                    row["coverage_warnings"] = team_coverage_warnings(db, item)
                    result.append(row)
                return result

    def decide_leave_request(self, request_id: int, decision: str) -> dict:
        """Approve or reject a pending request as the logged-in manager/HR user.

        There is deliberately no ``approver_id`` parameter: the decision is made by the
        authenticated user, who must be the requester's manager (or the manager's delegate) or HR -
        never the requester.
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
            days = working_days(db, request.start_date, request.end_date)
            if not days:
                raise ValidationFailed("The request no longer contains any working day.")
            existing = db.scalar(select(LeaveHistory.history_id).where(
                LeaveHistory.emp_id == request.emp_id, LeaveHistory.leave_date.in_(days)).limit(1))
            if existing:
                raise ValidationFailed("Approved leave already exists for some dates.")
            amount = 0.5 if request.half_day else float(len(days))
            _deduct(db, request.emp_id, amount, request.leave_type,
                    allow_overdraft=get_settings().leave_auto_approve)  # a human may approve beyond the balance
            request.days_requested = amount
            # History rows carry the REQUEST's own id, so history joins to requests.
            db.add_all(LeaveHistory(emp_id=request.emp_id, leave_date=d, request_id=request.request_id)
                       for d in days)

        request.status = data.decision
        request.approver_id = g.actor.emp_id
        request.decided_at = datetime.now(UTC)
        g.audit_success(db, f"leave_request.{data.decision}",
                        {"days_requested": request.days_requested, "status": data.decision,
                         "leave_type": request.leave_type})
        notify(db, [request.emp_id], "leave_decision", f"Your leave request was {data.decision}",
               f"{request.start_date} to {request.end_date} ({request.leave_type}).", "/leave")
        db.flush()
        return {
            "request_id": request.request_id,
            "emp_id": request.emp_id,
            "status": request.status,
            "approver_id": request.approver_id,
            "days_requested": request.days_requested,
            "leave_type": request.leave_type,
            "decided_at": request.decided_at.isoformat(),
        }

    def cancel_leave_request(self, request_id: int) -> dict:
        """Withdraw a pending request, or cancel approved leave that has not started; restores the balance.

        Allowed for the requester, their manager and HR.
        """
        with guarded(Action.LEAVE_CANCEL, "leave_request", str(request_id)) as g:
            with database.SessionLocal() as db:
                try:
                    request = db.get(LeaveRequest, request_id)
                    if request is None:
                        raise ValidationFailed(f"Leave request {request_id} not found.")
                    g.check(db, request.emp_id)
                    previous = request.status
                    if previous == "pending":
                        request.status = "withdrawn"
                    elif previous == "approved":
                        if request.start_date < date.today():
                            raise ValidationFailed("Leave that has already started cannot be cancelled.")
                        db.execute(delete(LeaveHistory).where(LeaveHistory.request_id == request.request_id))
                        _credit(db, request.emp_id, request.days_requested, request.leave_type)
                        request.status = "cancelled"
                    else:
                        raise ValidationFailed(f"A {previous} request cannot be cancelled.")
                    g.audit_success(db, f"leave_request.{request.status}",
                                    {"previous_status": previous, "days_restored":
                                     request.days_requested if previous == "approved" else 0})
                    owner = db.get(Employee, request.emp_id)
                    notify(db, [owner.manager_id] if owner and owner.manager_id != g.actor.emp_id else [],
                           "leave_request", f"Leave request {request.status}",
                           f"{owner.name if owner else request.emp_id}: {request.start_date} to {request.end_date}.")
                    if request.emp_id != g.actor.emp_id:
                        notify(db, [request.emp_id], "leave_request", f"Your leave request was {request.status}",
                               f"{request.start_date} to {request.end_date}.", "/leave")
                    db.commit()
                    return {"request_id": request.request_id, "status": request.status,
                            "balances": self._balances(db, request.emp_id)}
                except Exception:
                    db.rollback()
                    raise

    @staticmethod
    def _balances(db: Session, emp_id: str) -> dict:
        row = db.get(LeaveBalance, emp_id)
        return {t.value: get_balance(row, t) for t in LeaveType} if row else {}

    # ------------------------------------------------------------------ escalation
    def escalate_stale_requests(self, now: datetime | None = None) -> dict:
        """Escalate pending requests nobody decided within ``LEAVE_ESCALATION_HOURS`` (HR / scheduler).

        HR admins and the manager are notified; each request is escalated only once.
        """
        with guarded(Action.LEAVE_ESCALATE, "leave_request", "*") as g:
            g.check()
            moment = now or datetime.now(UTC)
            cutoff = moment - timedelta(hours=get_settings().leave_escalation_hours)
            with database.SessionLocal() as db:
                try:
                    pending = db.scalars(select(LeaveRequest).where(
                        LeaveRequest.status == "pending", LeaveRequest.escalated_at.is_(None))).all()
                    escalated = []
                    hr_ids = hr_admin_ids(db)
                    for request in pending:
                        if _aware(request.created_at) > cutoff:
                            continue
                        request.escalated_at = moment
                        owner = db.get(Employee, request.emp_id)
                        who = owner.name if owner else request.emp_id
                        recipients = [r for r in [*hr_ids, owner.manager_id if owner else None]
                                      if r != request.emp_id]
                        notify(db, recipients, "leave_escalation", f"Leave request from {who} needs a decision",
                               f"Waiting more than {get_settings().leave_escalation_hours}h "
                               f"({request.start_date} to {request.end_date}).",
                               f"/leave/approvals/{request.request_id}")
                        g.entity_id = str(request.request_id)
                        g.audit_success(db, "leave_request.escalated", {"emp_id": request.emp_id})
                        escalated.append(request.request_id)
                    db.commit()
                    return {"escalated": escalated}
                except Exception:
                    db.rollback()
                    raise

    # ------------------------------------------------------------------ accrual / year end
    def accrue_monthly(self, period: str | None = None) -> dict:
        """Credit one month of earned leave to every active employee (HR / scheduler).

        Safe to run twice for the same ``period`` (``YYYY-MM``): the ledger prevents double credit.
        """
        with guarded(Action.LEAVE_ACCRUE, "leave_balance", "*") as g:
            g.check()
            period = period or date.today().strftime("%Y-%m")
            try:
                date.fromisoformat(period + "-01")
            except ValueError:
                raise ValidationFailed("Period must look like 2026-03.") from None
            credited = 0
            with database.SessionLocal() as db:
                try:
                    for leave_type in ACCRUES_MONTHLY:
                        amount = monthly_accrual(leave_type)
                        rows = db.scalars(select(LeaveBalance).join(Employee).where(
                            Employee.status != "inactive")).all()
                        for row in rows:
                            done = db.scalar(select(LeaveLedger.id).where(
                                LeaveLedger.emp_id == row.emp_id, LeaveLedger.leave_type == leave_type.value,
                                LeaveLedger.kind == "accrual", LeaveLedger.period == period))
                            if done:
                                continue
                            setattr(row, BALANCE_COLUMN[leave_type], get_balance(row, leave_type) + amount)
                            db.add(LeaveLedger(emp_id=row.emp_id, leave_type=leave_type.value, kind="accrual",
                                               period=period, amount=amount, note="Monthly accrual"))
                            credited += 1
                    g.entity_id = period
                    g.audit_success(db, "leave.accrued", {"period": period, "credited": credited})
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            return {"period": period, "credited": credited}

    def year_end_rollover(self, year: int | None = None) -> dict:
        """Start leave year ``year``: reset balances to the quota plus capped carry-forward (HR / scheduler).

        For ``earned`` leave (accrues monthly) the new balance is just the carried days. Safe to repeat.
        """
        with guarded(Action.LEAVE_ACCRUE, "leave_balance", "*") as g:
            g.check()
            year = year or date.today().year
            if not 2000 <= year <= 2100:
                raise ValidationFailed("Year must be between 2000 and 2100.")
            changed = 0
            with database.SessionLocal() as db:
                try:
                    for row in db.scalars(select(LeaveBalance).join(Employee).where(
                            Employee.status != "inactive")).all():
                        for leave_type in LeaveType:
                            done = db.scalar(select(LeaveLedger.id).where(
                                LeaveLedger.emp_id == row.emp_id, LeaveLedger.leave_type == leave_type.value,
                                LeaveLedger.kind == "rollover", LeaveLedger.period == str(year)))
                            if done:
                                continue
                            old = get_balance(row, leave_type)
                            carried = min(old, float(carry_forward_cap(leave_type)))
                            fresh = 0.0 if leave_type in ACCRUES_MONTHLY else float(yearly_quota(leave_type))
                            new = fresh + carried
                            setattr(row, BALANCE_COLUMN[leave_type], new)
                            db.add(LeaveLedger(
                                emp_id=row.emp_id, leave_type=leave_type.value, kind="rollover", period=str(year),
                                amount=new - old, note=f"carried {carried:g} of {old:g}, new quota {fresh:g}"))
                            changed += 1
                    g.entity_id = str(year)
                    g.audit_success(db, "leave.year_rollover", {"year": year, "balances_changed": changed})
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            return {"year": year, "balances_changed": changed}

    # ------------------------------------------------------------------ delegation
    def delegate_approvals(self, delegate_id: str, start_date: date, end_date: date) -> dict:
        """Let ``delegate_id`` decide your reports' leave between two dates (you are away).

        The delegate must be an active manager or HR admin. They can then approve or reject, but never
        their own requests. The decision is still recorded under the delegate's name.
        """
        with guarded(Action.LEAVE_DELEGATE, "delegation", "new") as g:
            g.check()
            data = validate_model(DelegationCreate, delegate_id=delegate_id, start_date=start_date,
                                  end_date=end_date)
            with database.SessionLocal() as db:
                try:
                    delegate = db.get(Employee, data.delegate_id)
                    if delegate is None or delegate.status == "inactive":
                        raise ValidationFailed(f"Employee {data.delegate_id} not found or not active.")
                    if delegate.emp_id == g.actor.emp_id:
                        raise ValidationFailed("You cannot delegate to yourself.")
                    if delegate.role not in ("manager", "hr_admin"):
                        raise ValidationFailed("The delegate must be a manager or an HR admin.")
                    item = Delegation(manager_id=g.actor.emp_id, delegate_id=delegate.emp_id,
                                      start_date=data.start_date, end_date=data.end_date)
                    db.add(item)
                    db.flush()
                    g.entity_id = str(item.delegation_id)
                    g.audit_success(db, "delegation.created", {
                        "delegate_id": delegate.emp_id, "start": data.start_date, "end": data.end_date})
                    notify(db, [delegate.emp_id], "delegation", "Leave approvals delegated to you",
                           f"From {data.start_date} to {data.end_date}.", "/leave/approvals")
                    db.commit()
                    return self._delegation_dict(item)
                except Exception:
                    db.rollback()
                    raise

    def revoke_delegation(self, delegation_id: int) -> dict:
        """End a delegation early (the delegator or HR)."""
        with guarded(Action.LEAVE_DELEGATE, "delegation", str(delegation_id)) as g:
            g.check()
            with database.SessionLocal() as db:
                try:
                    item = db.get(Delegation, delegation_id)
                    if item is None or (item.manager_id != g.actor.emp_id and not g.actor.is_hr):
                        raise ValidationFailed(f"Delegation {delegation_id} not found.")
                    if item.revoked_at is None:
                        item.revoked_at = datetime.now(UTC)
                    g.audit_success(db, "delegation.revoked", {"delegate_id": item.delegate_id})
                    db.commit()
                    return self._delegation_dict(item)
                except Exception:
                    db.rollback()
                    raise

    def list_delegations(self) -> list[dict]:
        """Delegations you gave or received (HR: all)."""
        with guarded(Action.LEAVE_DELEGATION_READ, "delegation", "*") as g:
            g.check()
            with database.SessionLocal() as db:
                statement = select(Delegation).order_by(Delegation.delegation_id.desc())
                if not g.actor.is_hr:
                    statement = statement.where(
                        (Delegation.manager_id == g.actor.emp_id) | (Delegation.delegate_id == g.actor.emp_id))
                return [self._delegation_dict(d) for d in db.scalars(statement).all()]

    @staticmethod
    def _delegation_dict(item: Delegation) -> dict:
        today = date.today()
        return {
            "delegation_id": item.delegation_id,
            "manager_id": item.manager_id,
            "delegate_id": item.delegate_id,
            "start_date": item.start_date.isoformat(),
            "end_date": item.end_date.isoformat(),
            "revoked": item.revoked_at is not None,
            "active_today": item.revoked_at is None and item.start_date <= today <= item.end_date,
        }
