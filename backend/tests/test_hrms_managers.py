"""Service-layer behaviour tests (Phase 0/1 behaviour, updated for authenticated callers)."""
from datetime import date, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from workdays import workday

import hrms.database as database
from hrms.employee_manager import EmployeeManager
from hrms.leave_manager import LeaveManager
from hrms.meeting_manager import MeetingManager
from hrms.models import AuditLog, LeaveBalance, LeaveHistory, LeaveRequest
from hrms.schemas import (
    EmployeeCreate,
    LeaveApplyRequest,
    MeetingCancelRequest,
    MeetingCreate,
    TicketCreate,
    TicketStatusUpdate,
)
from hrms.ticket_manager import TicketManager


def set_balance(emp_id: str, balance: int) -> None:
    with database.SessionLocal() as db:
        db.get(LeaveBalance, emp_id).balance = balance
        db.commit()


def balance_of(emp_id: str) -> int:
    with database.SessionLocal() as db:
        return db.get(LeaveBalance, emp_id).balance


# ---------------------------------------------------------------- employees
def test_employee_rejects_missing_manager(login):
    login("HR01", "hr_admin")
    with pytest.raises(ValueError, match="Manager ID"):
        EmployeeManager().add_employee(
            EmployeeCreate(emp_id="E001", name="Test User", manager_id="E999", email="test@example.com")
        )


def test_employee_search_is_case_insensitive(world, login):
    login("HR01", "hr_admin")
    assert EmployeeManager().search_employee_by_name(" evan brooks ") == ["E101"]


def test_new_employee_gets_a_leave_balance(world, login):
    login("HR01", "hr_admin")
    assert balance_of("E101") == 20


def test_employee_details_use_json_friendly_dates(world, login):
    login("E101")
    details = EmployeeManager().get_employee_details("E101")
    assert isinstance(details["hired_date"], str)


# ---------------------------------------------------------------- legacy direct leave (HR only)
def test_leave_history_consistent_after_application(world, login):
    login("HR01", "hr_admin")
    set_balance("E101", 5)
    manager = LeaveManager()
    day = date.today() + timedelta(days=2)
    result = manager.apply_leave(LeaveApplyRequest(emp_id="E101", leave_dates=[day]))
    history = manager.get_leave_history("E101")
    assert result["remaining_balance"] == 4
    assert history["history"][0]["leave_date"] == day.isoformat()


def test_leave_rejects_unknown_employee_without_creating_record(login):
    login("HR01", "hr_admin")
    with pytest.raises(ValueError, match="not found"):
        LeaveManager().get_leave_balance("E999")
    with database.SessionLocal() as db:
        assert db.get(LeaveBalance, "E999") is None


def test_leave_rejects_duplicate_dates(world, login):
    login("HR01", "hr_admin")
    day = date.today() + timedelta(days=1)
    with pytest.raises(ValueError, match="Duplicate"):
        LeaveManager().apply_leave(LeaveApplyRequest(emp_id="E101", leave_dates=[day, day]))


def test_leave_rejects_past_dates(world, login):
    login("HR01", "hr_admin")
    with pytest.raises(ValueError):
        LeaveManager().apply_leave(
            LeaveApplyRequest(emp_id="E101", leave_dates=[date.today() - timedelta(days=1)])
        )


def test_leave_rejects_insufficient_balance_and_keeps_balance(world, login):
    login("HR01", "hr_admin")
    set_balance("E101", 1)
    manager = LeaveManager()
    with pytest.raises(ValueError, match="Insufficient"):
        manager.apply_leave(LeaveApplyRequest(
            emp_id="E101", leave_dates=[date.today() + timedelta(days=2), date.today() + timedelta(days=3)]
        ))
    assert manager.get_leave_balance("E101")["balance"] == 1
    assert manager.get_leave_history("E101")["history"] == []


def test_leave_rejects_reapplication_for_existing_date(world, login):
    login("HR01", "hr_admin")
    set_balance("E101", 5)
    manager = LeaveManager()
    request = LeaveApplyRequest(emp_id="E101", leave_dates=[date.today() + timedelta(days=5)])
    manager.apply_leave(request)
    with pytest.raises(ValueError, match="already exists"):
        manager.apply_leave(request)
    assert manager.get_leave_balance("E101")["balance"] == 4


def test_database_rejects_duplicate_employee_leave_date(world, login):
    login("HR01", "hr_admin")
    set_balance("E101", 5)
    leave_day = date.today() + timedelta(days=6)
    LeaveManager().apply_leave(LeaveApplyRequest(emp_id="E101", leave_dates=[leave_day]))
    with database.SessionLocal() as db:
        db.add(LeaveHistory(emp_id="E101", leave_date=leave_day, request_id=9999))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    assert balance_of("E101") == 4


# ---------------------------------------------------------------- leave requests
def submit(login, emp_id="E101", days=2, offset=10, reason="Personal leave"):
    login(emp_id)
    start = workday(offset, days)
    return LeaveManager().submit_leave_request(emp_id, start, start + timedelta(days=days - 1), reason), start


def test_leave_request_starts_pending_without_deducting_balance(world, login):
    result, _ = submit(login)
    assert result["status"] == "pending"
    assert result["days_requested"] == 2
    assert balance_of("E101") == 20
    with database.SessionLocal() as db:
        assert db.get(LeaveRequest, result["request_id"]).status == "pending"


def test_leave_request_rejection_does_not_deduct_balance(world, login):
    request, _ = submit(login)
    login("M01", "manager")
    result = LeaveManager().decide_leave_request(request["request_id"], "rejected")
    assert result["status"] == "rejected"
    assert result["approver_id"] == "M01"
    assert balance_of("E101") == 20


def test_approved_leave_deducts_balance_and_creates_history(world, login):
    request, start = submit(login)
    login("M01", "manager")
    manager = LeaveManager()
    result = manager.decide_leave_request(request["request_id"], "approved")
    assert result["status"] == "approved"
    assert balance_of("E101") == 18
    login("E101")
    history = manager.get_leave_history("E101")["history"]
    assert {h["leave_date"] for h in history} == {start.isoformat(), (start + timedelta(days=1)).isoformat()}


def test_leave_request_cannot_be_approved_twice(world, login):
    request, _ = submit(login)
    login("M01", "manager")
    manager = LeaveManager()
    assert manager.decide_leave_request(request["request_id"], "approved")["status"] == "approved"
    with pytest.raises(ValueError, match="pending"):
        manager.decide_leave_request(request["request_id"], "approved")
    assert balance_of("E101") == 18


def test_leave_request_rejects_invalid_decision(world, login):
    request, _ = submit(login, days=1)
    login("M01", "manager")
    with pytest.raises(ValueError, match="decision"):
        LeaveManager().decide_leave_request(request["request_id"], "maybe")


@pytest.mark.parametrize(
    ("decision", "action"),
    [("approved", "leave_request.approved"), ("rejected", "leave_request.rejected")],
)
def test_decisions_are_audited(world, login, decision, action):
    request, _ = submit(login, days=1)
    login("M01", "manager")
    LeaveManager().decide_leave_request(request["request_id"], decision)
    with database.SessionLocal() as db:
        audit = db.scalar(select(AuditLog).where(
            AuditLog.entity_id == str(request["request_id"]), AuditLog.action == action))
    assert audit is not None
    assert audit.actor_id == "M01"
    assert audit.outcome == "success"


def test_leave_request_submission_creates_audit_log(world, login):
    request, _ = submit(login)
    with database.SessionLocal() as db:
        audit = db.scalar(select(AuditLog).where(
            AuditLog.entity_id == str(request["request_id"]), AuditLog.action == "leave_request.submitted"))
    assert audit is not None
    assert audit.actor_id == "E101"
    assert audit.entity_type == "leave_request"


# ---------------------------------------------------------------- meetings
def test_meeting_schedule_and_cancel(world, login):
    login("E101")
    manager = MeetingManager()
    req = MeetingCreate(emp_id="E101", meeting_dt=datetime.now().replace(microsecond=0) + timedelta(days=2),
                        topic="Intro")
    manager.schedule_meeting(req)
    assert len(manager.get_meetings("E101")) == 1
    manager.cancel_meeting(MeetingCancelRequest(emp_id=req.emp_id, meeting_dt=req.meeting_dt, topic=req.topic))
    assert manager.get_meetings("E101") == []


def test_meeting_rejects_same_employee_same_datetime(world, login):
    login("E101")
    manager = MeetingManager()
    when = datetime.now().replace(microsecond=0) + timedelta(days=3)
    manager.schedule_meeting(MeetingCreate(emp_id="E101", meeting_dt=when, topic="Project Review"))
    with pytest.raises(ValueError, match="already have a meeting"):
        manager.schedule_meeting(MeetingCreate(emp_id="E101", meeting_dt=when, topic="Team Sync"))
    assert len(manager.get_meetings("E101")) == 1


def test_meeting_cancel_rejects_nonexistent_meeting(world, login):
    login("E101")
    with pytest.raises(ValueError, match="No matching meeting"):
        MeetingManager().cancel_meeting(MeetingCancelRequest(
            emp_id="E101", meeting_dt=datetime.now().replace(microsecond=0) + timedelta(days=10),
            topic="Meeting That Does Not Exist"))


# ---------------------------------------------------------------- tickets
def test_ticket_status_update(world, login):
    login("E101")
    manager = TicketManager()
    manager.create_ticket(TicketCreate(emp_id="E101", item="Laptop", reason="New hire"))
    tickets = manager.list_tickets(employee_id="E101")
    assert len(tickets) == 1

    login("HR01", "hr_admin")
    manager.update_ticket_status(TicketStatusUpdate(status="In Progress"), tickets[0]["ticket_id"])
    updated = manager.list_tickets(employee_id="E101", status="In Progress")
    assert [t["status"] for t in updated] == ["In Progress"]


def test_ticket_rejects_unknown_employee(world, login):
    login("HR01", "hr_admin")
    with pytest.raises(ValueError, match="not found"):
        TicketManager().create_ticket(TicketCreate(emp_id="E999", item="Laptop", reason="New hire"))


def test_ticket_rejects_invalid_status():
    with pytest.raises(ValidationError):
        TicketStatusUpdate(status="Invalid Status")
