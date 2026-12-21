"""Phase 3 workflows: onboarding / offboarding state machines, retries, compensation, permissions."""
from datetime import datetime, time

import pytest
from sqlalchemy import select
from workdays import workday

from hrms import database
from hrms.email_service import EmailService
from hrms.employee_manager import EmployeeManager
from hrms.errors import AuthorizationError, ValidationFailed
from hrms.leave_manager import LeaveManager
from hrms.models import AuditLog, EmailOutbox, Employee, LeaveRequest, Ticket
from hrms.ticket_manager import TicketManager
from hrms.workflow_manager import WorkflowManager


def engine() -> WorkflowManager:
    return WorkflowManager(sleep=lambda _seconds: None)  # no real waiting between retries


def new_hire(**extra) -> dict:
    return {"employee": {"emp_id": "E500", "name": "Nora Quinn", "manager_id": "M01",
                         "email": "e500@atliq.com", **extra}}


def steps(run) -> dict:
    return {s["name"]: s for s in run["steps"]}


# ------------------------------------------------------------------ onboarding
def test_onboarding_happy_path(world, login):
    login("HR01", "hr_admin")
    at = datetime.combine(workday(5), time(11, 0))
    run = engine().start_onboarding({**new_hire(), "intro_meeting_at": at})
    assert run["status"] == "completed" and run["error"] is None
    assert [s["status"] for s in run["steps"]] == ["completed"] * 6
    with database.SessionLocal() as db:
        assert db.get(Employee, "E500").status == "active"
        assert len(db.scalars(select(Ticket).where(Ticket.emp_id == "E500")).all()) == 2  # laptop + access card
        mails = db.scalars(select(EmailOutbox.subject)).all()
    assert "Welcome to AtliQ" in mails and "New team member: Nora Quinn" in mails
    assert "meeting" in steps(run)["intro_meeting"]["result"]
    assert engine().get_workflow(run["run_id"])["status"] == "completed"


def test_onboarding_without_email_or_meeting_skips_steps(world, login):
    login("HR01", "hr_admin")
    run = engine().start_onboarding({"employee": {"emp_id": "E501", "name": "No Mail"}})
    assert run["status"] == "completed"
    assert steps(run)["welcome_email"]["status"] == "skipped"
    assert steps(run)["manager_email"]["status"] == "skipped"
    assert steps(run)["intro_meeting"]["status"] == "skipped"


def test_transient_error_is_retried_and_creates_no_duplicates(world, login, monkeypatch):
    original = TicketManager.create_ticket
    calls = {"n": 0}

    def flaky(self, req, idempotency_key=None):
        calls["n"] += 1
        if calls["n"] == 2:  # the second ticket fails once
            raise RuntimeError("database temporarily unavailable")
        return original(self, req, idempotency_key=idempotency_key)

    monkeypatch.setattr(TicketManager, "create_ticket", flaky)
    login("HR01", "hr_admin")
    run = engine().start_onboarding(new_hire())
    assert run["status"] == "completed"
    ticket_step = steps(run)["equipment_tickets"]
    assert ticket_step["attempts"] == 2 and ticket_step["status"] == "completed"
    with database.SessionLocal() as db:
        assert len(db.scalars(select(Ticket).where(Ticket.emp_id == "E500")).all()) == 2


def test_failed_step_rolls_back_earlier_steps(world, login, monkeypatch):
    original = TicketManager.create_ticket

    def broken(self, req, idempotency_key=None):
        if req.item == "Access card":
            raise RuntimeError("ticket system down")
        return original(self, req, idempotency_key=idempotency_key)

    monkeypatch.setattr(TicketManager, "create_ticket", broken)
    login("HR01", "hr_admin")
    run = engine().start_onboarding(new_hire())
    assert run["status"] == "failed"
    assert "equipment_tickets" in run["error"] and "ticket system down" in run["error"]
    s = steps(run)
    assert s["equipment_tickets"]["attempts"] == 3  # 1 try + 2 retries
    assert s["add_employee"]["status"] == "compensated"
    assert s["equipment_tickets"]["status"] == "failed"  # the failed step is cleaned up but stays failed
    assert s["welcome_email"]["status"] == "completed"  # an e-mail cannot be un-sent
    assert s["intro_meeting"]["status"] == "skipped" and s["welcome_notification"]["status"] == "skipped"
    with database.SessionLocal() as db:
        assert db.get(Employee, "E500").status == "inactive"  # locked, record kept for the audit trail
        assert set(db.scalars(select(Ticket.status).where(Ticket.emp_id == "E500")).all()) == {"Rejected"}
        failed_audit = db.scalar(select(AuditLog).where(AuditLog.action == "workflow.onboarding.failed"))
    assert failed_audit is not None and failed_audit.outcome == "failed"


def test_business_error_fails_immediately_without_retry(world, login):
    login("HR01", "hr_admin")
    run = engine().start_onboarding({"employee": {"emp_id": "E101", "name": "Duplicate"}})  # ID already exists
    assert run["status"] == "failed"
    first = steps(run)["add_employee"]
    assert first["attempts"] == 1 and first["status"] == "failed" and "already exists" in first["last_error"]
    with database.SessionLocal() as db:
        assert db.get(Employee, "E101").status == "active"  # the existing employee was NOT touched
        assert db.get(Employee, "E101").name == "Evan Brooks"


def test_onboarding_meeting_conflict_is_compensated(world, login):
    login("HR01", "hr_admin")
    from hrms.meeting_manager import MeetingManager
    from hrms.schemas import MeetingBase
    when = datetime.combine(workday(5), time(11, 0))
    MeetingManager().schedule_meeting(MeetingBase(emp_id="M01", meeting_dt=when, topic="Busy"))
    run = engine().start_onboarding({**new_hire(), "intro_meeting_at": when})
    assert run["status"] == "failed" and "already have a meeting" in run["error"]
    assert steps(run)["add_employee"]["status"] == "compensated"


def test_workflows_are_hr_only_and_denials_are_audited(world, login):
    for user in (("M01", "manager"), ("E101", "employee")):
        login(*user)
        with pytest.raises(AuthorizationError):
            engine().start_onboarding(new_hire())
        with pytest.raises(AuthorizationError):
            engine().start_offboarding({"emp_id": "E102"})
    with database.SessionLocal() as db:
        denied = db.scalars(select(AuditLog).where(AuditLog.action == "workflow.start", AuditLog.outcome == "denied")).all()
        assert len(denied) == 4
        assert db.get(Employee, "E500") is None


def test_workflow_input_is_validated(world, login):
    login("HR01", "hr_admin")
    with pytest.raises(ValidationFailed, match="Invalid input"):
        engine().start_onboarding({"employee": {"emp_id": "bad id!", "name": "X"}})
    with pytest.raises(ValidationFailed, match="Invalid input"):
        engine().start_offboarding({"emp_id": ""})


# ------------------------------------------------------------------ offboarding
def test_offboarding_happy_path(world, login):
    login("E101")
    day = workday(10)
    leave = LeaveManager()
    request = leave.submit_leave_request("E101", day, day)
    login("HR01", "hr_admin")
    run = engine().start_offboarding({"emp_id": "M01", "assets": ["Laptop"], "last_day": workday(30)})
    assert run["status"] == "completed", run["error"]
    assert [s["status"] for s in run["steps"]] == ["completed"] * 6
    with database.SessionLocal() as db:
        assert db.get(Employee, "M01").status == "inactive"
        assert {db.get(Employee, e).manager_id for e in ("E101", "E102")} == {"HR01"}  # moved to M01's manager
        assert db.scalars(select(Ticket.item).where(Ticket.emp_id == "M01")).all() == ["Return: Laptop"]
        assert "Exit checklist: Mia Okafor" in db.scalars(select(EmailOutbox.subject)).all()
    assert steps(run)["reassign_reports"]["result"]["reports"] == ["E101", "E102"]
    assert request["status"] == "pending"


def test_offboarding_cancels_upcoming_leave(world, login):
    login("E101")
    day = workday(10)
    request = LeaveManager().submit_leave_request("E101", day, day)
    login("HR01", "hr_admin")
    run = engine().start_offboarding({"emp_id": "E101"})
    assert run["status"] == "completed"
    assert steps(run)["clean_up_leave"]["result"]["cancelled_requests"] == [request["request_id"]]
    with database.SessionLocal() as db:
        assert db.get(LeaveRequest, request["request_id"]).status == "withdrawn"


def test_offboarding_failure_restores_reports_and_access(world, login, monkeypatch):
    def broken(self, *args, **kwargs):
        raise RuntimeError("mail server down")

    monkeypatch.setattr(EmailService, "send_email", broken)
    login("HR01", "hr_admin")
    run = engine().start_offboarding({"emp_id": "M01"})
    assert run["status"] == "failed" and "exit_checklist" in run["error"]
    s = steps(run)
    assert s["revoke_access"]["status"] == "compensated"
    assert s["reassign_reports"]["status"] == "compensated"
    assert s["asset_return_tickets"]["status"] == "compensated"
    with database.SessionLocal() as db:
        assert db.get(Employee, "M01").status == "active"
        assert {db.get(Employee, e).manager_id for e in ("E101", "E102")} == {"M01"}
        assert set(db.scalars(select(Ticket.status).where(Ticket.emp_id == "M01")).all()) == {"Rejected"}


def test_offboarding_rules(world, login):
    login("HR01", "hr_admin")
    run = engine().start_offboarding({"emp_id": "HR01"})  # yourself
    assert run["status"] == "failed" and "yourself" in run["error"]
    run = engine().start_offboarding({"emp_id": "NOPE"})
    assert run["status"] == "failed" and "does not exist" in run["error"]
    first = engine().start_offboarding({"emp_id": "E201"})
    assert first["status"] == "completed"
    again = engine().start_offboarding({"emp_id": "E201"})
    assert again["status"] == "failed" and "already inactive" in again["error"]
    with database.SessionLocal() as db:
        assert db.get(Employee, "E201").status == "inactive"


# ------------------------------------------------------------------ reading runs
def test_runs_can_be_listed_with_team_scope(world, login):
    login("HR01", "hr_admin")
    engine().start_offboarding({"emp_id": "E101"})
    engine().start_offboarding({"emp_id": "E201"})
    assert len(engine().list_workflows()) == 2
    login("M01", "manager")
    own_team = engine().list_workflows()
    assert [r["subject_emp_id"] for r in own_team] == ["E101"]
    with pytest.raises(ValidationFailed, match="not found"):
        engine().get_workflow(own_team[0]["run_id"] + 1)  # E201's run is outside M01's team
    login("E101")
    with pytest.raises(AuthorizationError):
        engine().list_workflows()


def test_state_machine_survives_in_the_database(world, login):
    login("HR01", "hr_admin")
    run = engine().start_onboarding(new_hire())
    login("M01", "manager")
    stored = engine().get_workflow(run["run_id"])
    assert stored == run
    assert all(s["started_at"] and s["finished_at"] for s in stored["steps"] if s["status"] == "completed")
    assert EmployeeManager().get_employee_details("E500")["name"] == "Nora Quinn"
