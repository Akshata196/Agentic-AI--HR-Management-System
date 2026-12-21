
from datetime import UTC, date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hrms.database import Base


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(UTC)


class Department(Base):
    """An organisational department (Engineering, HR, ...)."""

    __tablename__ = "departments"

    dept_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    # Plain column (no FK) to avoid a circular dependency with employees.department_id.
    head_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class Employee(Base):
    __tablename__ = "employees"

    emp_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    manager_id: Mapped[str | None] = mapped_column(
        ForeignKey("employees.emp_id"), nullable=True
    )
    email: Mapped[str | None] = mapped_column(
        String(254), unique=True, nullable=True
    )
    hired_date: Mapped[date] = mapped_column(
        Date, default=date.today, nullable=False
    )
    role: Mapped[str] = mapped_column(
        String(20), nullable=False, default="employee", server_default="employee"
    )
    # Profile fields (Phase 3)
    title: Mapped[str | None] = mapped_column(String(100), nullable=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.dept_id"), nullable=True, index=True)
    location: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # active | inactive (left the company / access revoked) | onboarding
    status: Mapped[str] = mapped_column(String(15), nullable=False, default="active", server_default="active")
    # IANA timezone name, used by the meeting free-slot finder.
    timezone: Mapped[str] = mapped_column(String(50), nullable=False, default="UTC", server_default="UTC")

    department: Mapped["Department | None"] = relationship(lazy="joined")
    manager: Mapped["Employee | None"] = relationship(
        "Employee",
        remote_side="Employee.emp_id",
        back_populates="direct_reports",
    )
    direct_reports: Mapped[list["Employee"]] = relationship(
        "Employee",
        back_populates="manager",
    )
    leave_balance: Mapped["LeaveBalance | None"] = relationship(
        back_populates="employee",
        cascade="all, delete-orphan",
        uselist=False,
    )
    leave_history: Mapped[list["LeaveHistory"]] = relationship(
        back_populates="employee",
        cascade="all, delete-orphan",
    )
    meeting_attendances: Mapped[list["MeetingAttendee"]] = relationship(
        back_populates="employee",
        cascade="all, delete-orphan",
    )
    tickets: Mapped[list["Ticket"]] = relationship(
        back_populates="employee",
        cascade="all, delete-orphan",
        foreign_keys="Ticket.emp_id",
    )


class LeaveBalance(Base):
    __tablename__ = "leave_balances"

    emp_id: Mapped[str] = mapped_column(
        ForeignKey("employees.emp_id", ondelete="CASCADE"),
        primary_key=True,
    )
    # ``balance`` is the CASUAL balance (column name kept from Phase 1); half days make it fractional.
    balance: Mapped[float] = mapped_column(Float, nullable=False, default=20)
    sick_balance: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0")
    earned_balance: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0")

    employee: Mapped["Employee"] = relationship(back_populates="leave_balance")


class LeaveHistory(Base):
    __tablename__ = "leave_history"

    __table_args__ = (
        UniqueConstraint(
            "emp_id",
            "leave_date",
            name="uq_leave_history_employee_date",
        ),
    )

    history_id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
    )
    emp_id: Mapped[str] = mapped_column(
        ForeignKey("employees.emp_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    leave_date: Mapped[date] = mapped_column(Date, nullable=False)
    request_id: Mapped[int] = mapped_column(Integer, nullable=False)

    employee: Mapped["Employee"] = relationship(
        back_populates="leave_history"
    )


class Meeting(Base):
    __tablename__ = "meetings"

    meeting_id: Mapped[int] = mapped_column(
        primary_key=True, autoincrement=True
    )
    meeting_dt: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, index=True
    )
    topic: Mapped[str] = mapped_column(String(250), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30, server_default="30")

    attendees: Mapped[list["MeetingAttendee"]] = relationship(
        back_populates="meeting",
        cascade="all, delete-orphan",
    )


class MeetingAttendee(Base):
    __tablename__ = "meeting_attendees"

    __table_args__ = (
        UniqueConstraint("meeting_id", "emp_id", name="uq_meeting_attendee"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    meeting_id: Mapped[int] = mapped_column(
        ForeignKey("meetings.meeting_id", ondelete="CASCADE"),
        nullable=False,
    )
    emp_id: Mapped[str] = mapped_column(
        ForeignKey("employees.emp_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    meeting: Mapped["Meeting"] = relationship(back_populates="attendees")
    employee: Mapped["Employee"] = relationship(
        back_populates="meeting_attendances"
    )


class Ticket(Base):
    __tablename__ = "tickets"

    ticket_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    emp_id: Mapped[str] = mapped_column(
        ForeignKey("employees.emp_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    item: Mapped[str] = mapped_column(String(150), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="Open"
    )
    # low | medium | high | urgent; the SLA due time follows from the priority.
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="medium", server_default="medium")
    assignee_id: Mapped[str | None] = mapped_column(ForeignKey("employees.emp_id"), nullable=True, index=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    employee: Mapped["Employee"] = relationship(back_populates="tickets", foreign_keys=[emp_id])


class LeaveRequest(Base):
    __tablename__ = "leave_requests"

    request_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    emp_id: Mapped[str] = mapped_column(
        ForeignKey("employees.emp_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    days_requested: Mapped[float] = mapped_column(Float, nullable=False)
    reason: Mapped[str] = mapped_column(
        String(500), default="", nullable=False
    )
    # pending | approved | rejected | withdrawn (pending, taken back) | cancelled (approved, taken back)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", nullable=False, index=True
    )
    leave_type: Mapped[str] = mapped_column(String(10), nullable=False, default="casual", server_default="casual")
    # None for whole days, else first_half | second_half (single-day requests only)
    half_day: Mapped[str | None] = mapped_column(String(12), nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approver_id: Mapped[str | None] = mapped_column(
        ForeignKey("employees.emp_id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"

    audit_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    action: Mapped[str] = mapped_column(
        String(50), nullable=False, index=True
    )
    actor_id: Mapped[str | None] = mapped_column(
        String(20), nullable=True, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_id: Mapped[str] = mapped_column(
        String(50), nullable=False, index=True
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    details: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    # success | denied (guard refused) | failed (business rule / error)
    outcome: Mapped[str] = mapped_column(
        String(10), nullable=False, default="success", server_default="success"
    )


class IdempotencyKey(Base):
    """Remembers the result of a create action so a retry returns it instead of duplicating."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint("actor_id", "action", "key", name="uq_idempotency_actor_action_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    actor_id: Mapped[str] = mapped_column(String(20), nullable=False)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    key: Mapped[str] = mapped_column(String(100), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class EmailOutbox(Base):
    """Every e-mail the system sends or would send (shown in the UI in outbox mode)."""

    __tablename__ = "email_outbox"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    to_emails: Mapped[str] = mapped_column(Text, nullable=False)  # JSON list
    subject: Mapped[str] = mapped_column(String(250), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_html: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    mode: Mapped[str] = mapped_column(String(10), nullable=False)  # outbox | smtp
    # stored (outbox mode) | pending | sent | failed (smtp mode)
    status: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Holiday(Base):
    """A company holiday; it is not counted as a leave day."""

    __tablename__ = "holidays"

    holiday_date: Mapped[date] = mapped_column(Date, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)


class LeaveLedger(Base):
    """One row per accrual / year-end rollover, so scheduled jobs can safely run twice."""

    __tablename__ = "leave_ledger"
    __table_args__ = (
        UniqueConstraint("emp_id", "leave_type", "kind", "period", name="uq_leave_ledger_entry"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    emp_id: Mapped[str] = mapped_column(ForeignKey("employees.emp_id", ondelete="CASCADE"), nullable=False, index=True)
    leave_type: Mapped[str] = mapped_column(String(10), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # accrual | rollover
    period: Mapped[str] = mapped_column(String(7), nullable=False)  # 2026-03 (accrual) or 2026 (rollover)
    amount: Mapped[float] = mapped_column(Float, nullable=False)  # change applied to the balance
    note: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class Delegation(Base):
    """A manager lets a colleague decide their reports' leave for a date range."""

    __tablename__ = "delegations"

    delegation_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    manager_id: Mapped[str] = mapped_column(ForeignKey("employees.emp_id"), nullable=False, index=True)
    delegate_id: Mapped[str] = mapped_column(ForeignKey("employees.emp_id"), nullable=False, index=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class Notification(Base):
    """An in-app notification for one employee."""

    __tablename__ = "notifications"

    notification_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    emp_id: Mapped[str] = mapped_column(ForeignKey("employees.emp_id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    body: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    link: Mapped[str | None] = mapped_column(String(200), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class TicketStatusHistory(Base):
    """Every status change of a ticket (the first row is its creation)."""

    __tablename__ = "ticket_status_history"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ticket_id: Mapped[str] = mapped_column(
        ForeignKey("tickets.ticket_id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    to_status: Mapped[str] = mapped_column(String(30), nullable=False)
    changed_by: Mapped[str | None] = mapped_column(String(20), nullable=True)
    note: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class UserAccount(Base):
    """Login credentials of an employee (only a salted hash is stored, never the password)."""

    __tablename__ = "user_accounts"

    emp_id: Mapped[str] = mapped_column(ForeignKey("employees.emp_id", ondelete="CASCADE"), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkflowRun(Base):
    """One execution of a deterministic workflow (onboarding / offboarding)."""

    __tablename__ = "workflow_runs"

    run_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    subject_emp_id: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    # running | completed | failed (a step failed and the finished steps were compensated)
    status: Mapped[str] = mapped_column(String(15), nullable=False, default="running")
    started_by: Mapped[str] = mapped_column(String(20), nullable=False)
    input_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    steps: Mapped[list["WorkflowStep"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="WorkflowStep.seq"
    )


class WorkflowStep(Base):
    """One step of a workflow run, with its status, attempts and result."""

    __tablename__ = "workflow_steps"

    step_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("workflow_runs.run_id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    # pending | running | completed | failed | skipped | compensated | compensation_failed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    run: Mapped["WorkflowRun"] = relationship(back_populates="steps")
