"""Phase 2 security regression tests: identity, roles, audit of denied/failed attempts."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from hrms import database
from hrms.audit_manager import AuditManager
from hrms.context import acting_as, get_current_user
from hrms.employee_manager import EmployeeManager
from hrms.errors import AuthenticationError, AuthorizationError
from hrms.leave_manager import LeaveManager
from hrms.meeting_manager import MeetingManager
from hrms.models import AuditLog, LeaveBalance, LeaveRequest, Ticket
from hrms.schemas import EmployeeCreate, MeetingCancelRequest, MeetingCreate, TicketCreate, TicketStatusUpdate
from hrms.ticket_manager import TicketManager


def audit_rows(**filters):
    with database.SessionLocal() as db:
        stmt = select(AuditLog).order_by(AuditLog.audit_id)
        for key, value in filters.items():
            stmt = stmt.where(getattr(AuditLog, key) == value)
        return list(db.scalars(stmt).all())


def pending_request(login, emp_id="E101"):
    login(emp_id)
    start = date.today() + timedelta(days=10)
    return LeaveManager().submit_leave_request(emp_id, start, start + timedelta(days=1), "trip")


# ------------------------------------------------------------ identity
def test_no_logged_in_user_is_refused_and_audited(world):
    with pytest.raises(AuthenticationError):
        EmployeeManager().add_employee(EmployeeCreate(emp_id="E900", name="Nobody"))
    rows = audit_rows(outcome="denied")
    assert rows and rows[-1].actor_id is None


def test_decide_leave_has_no_approver_argument():
    """Approver spoofing fix: the identity cannot be passed in at all."""
    import inspect

    assert "approver_id" not in inspect.signature(LeaveManager.decide_leave_request).parameters


def test_approver_is_the_authenticated_user(world, login):
    request = pending_request(login)
    login("M01", "manager")
    result = LeaveManager().decide_leave_request(request["request_id"], "approved")
    assert result["approver_id"] == "M01"
    with database.SessionLocal() as db:
        assert db.get(LeaveRequest, request["request_id"]).approver_id == "M01"


def test_get_current_user_requires_login():
    with pytest.raises(AuthenticationError):
        get_current_user()


# ------------------------------------------------------------ leave decisions
def test_employee_cannot_approve_even_own_request(world, login):
    request = pending_request(login)
    with pytest.raises(AuthorizationError):
        LeaveManager().decide_leave_request(request["request_id"], "approved")  # still logged in as E101
    with database.SessionLocal() as db:
        assert db.get(LeaveRequest, request["request_id"]).status == "pending"
        assert db.get(LeaveBalance, "E101").balance == 20


def test_manager_cannot_approve_own_request(world, login):
    login("M01", "manager")
    start = date.today() + timedelta(days=12)
    own = LeaveManager().submit_leave_request("M01", start, start)
    with pytest.raises(AuthorizationError, match="own"):
        LeaveManager().decide_leave_request(own["request_id"], "approved")


def test_hr_cannot_approve_own_request(world, login):
    login("HR01", "hr_admin")
    start = date.today() + timedelta(days=12)
    own = LeaveManager().submit_leave_request("HR01", start, start)
    with pytest.raises(AuthorizationError, match="own"):
        LeaveManager().decide_leave_request(own["request_id"], "approved")


def test_manager_of_another_team_cannot_decide(world, login):
    request = pending_request(login)  # E101 reports to M01
    login("M02", "manager")
    with pytest.raises(AuthorizationError, match="direct reports"):
        LeaveManager().decide_leave_request(request["request_id"], "approved")


def test_hr_can_decide_for_anyone(world, login):
    request = pending_request(login)
    login("HR01", "hr_admin")
    assert LeaveManager().decide_leave_request(request["request_id"], "rejected")["status"] == "rejected"


def test_role_claimed_in_arguments_is_irrelevant(world, login):
    """A caller cannot upgrade themselves: authority is the context user, period."""
    request = pending_request(login)
    login("E102")  # a peer with the employee role
    with pytest.raises(AuthorizationError):
        LeaveManager().decide_leave_request(request["request_id"], "approved")


def test_pending_list_is_scoped_by_role(world, login):
    pending_request(login, "E101")
    pending_request(login, "E201")
    manager = LeaveManager()
    login("M01", "manager")
    assert {r["emp_id"] for r in manager.list_pending_leave_requests()} == {"E101"}
    login("HR01", "hr_admin")
    assert {r["emp_id"] for r in manager.list_pending_leave_requests()} == {"E101", "E201"}
    login("E101")
    with pytest.raises(AuthorizationError):
        manager.list_pending_leave_requests()


def test_submit_only_for_yourself(world, login):
    login("M01", "manager")
    start = date.today() + timedelta(days=5)
    with pytest.raises(AuthorizationError):
        LeaveManager().submit_leave_request("E101", start, start)
    login("HR01", "hr_admin")
    with pytest.raises(AuthorizationError):
        LeaveManager().submit_leave_request("E101", start, start)


# ------------------------------------------------------------ writes by role
def test_only_hr_creates_employees(world, login):
    new = EmployeeCreate(emp_id="E300", name="New Person")
    for emp_id, role in [("E101", "employee"), ("M01", "manager")]:
        login(emp_id, role)
        with pytest.raises(AuthorizationError):
            EmployeeManager().add_employee(new)
    login("HR01", "hr_admin")
    assert EmployeeManager().add_employee(new)["emp_id"] == "E300"


def test_only_hr_updates_ticket_status(world, login):
    login("E101")
    TicketManager().create_ticket(TicketCreate(emp_id="E101", item="Laptop", reason="New hire"))
    with pytest.raises(AuthorizationError):
        TicketManager().update_ticket_status(TicketStatusUpdate(status="Closed"), "T0001")
    with database.SessionLocal() as db:
        assert db.get(Ticket, "T0001").status == "Open"


def test_ticket_create_scope(world, login):
    manager = TicketManager()
    login("E101")
    with pytest.raises(AuthorizationError):
        manager.create_ticket(TicketCreate(emp_id="E102", item="Mouse", reason="Broken"))
    login("M01", "manager")
    manager.create_ticket(TicketCreate(emp_id="E101", item="Mouse", reason="Broken"))  # own report
    with pytest.raises(AuthorizationError):
        manager.create_ticket(TicketCreate(emp_id="E201", item="Mouse", reason="Broken"))  # other team


def test_ticket_list_is_scoped(world, login):
    manager = TicketManager()
    login("HR01", "hr_admin")
    for emp in ("E101", "E102", "E201"):
        manager.create_ticket(TicketCreate(emp_id=emp, item="Mouse", reason="Broken"))
    login("E101")
    assert {t["emp_id"] for t in manager.list_tickets()} == {"E101"}
    with pytest.raises(AuthorizationError):
        manager.list_tickets(employee_id="E102")
    login("M01", "manager")
    assert {t["emp_id"] for t in manager.list_tickets()} == {"E101", "E102"}
    login("HR01", "hr_admin")
    assert len(manager.list_tickets()) == 3


def test_balance_and_history_are_private(world, login):
    manager = LeaveManager()
    login("E101")
    assert manager.get_leave_balance("E101")["balance"] == 20
    with pytest.raises(AuthorizationError):
        manager.get_leave_balance("E102")
    with pytest.raises(AuthorizationError):
        manager.get_leave_history("E201")
    login("M01", "manager")
    assert manager.get_leave_balance("E101")["balance"] == 20
    with pytest.raises(AuthorizationError):
        manager.get_leave_balance("E201")


def test_meeting_scope(world, login):
    when = datetime.now().replace(microsecond=0) + timedelta(days=4)
    login("E101")
    with pytest.raises(AuthorizationError):
        MeetingManager().schedule_meeting(MeetingCreate(emp_id="E102", meeting_dt=when, topic="Sync"))
    MeetingManager().schedule_meeting(MeetingCreate(emp_id="E101", meeting_dt=when, topic="Sync"))
    login("E102")
    with pytest.raises(AuthorizationError):
        MeetingManager().cancel_meeting(MeetingCancelRequest(emp_id="E101", meeting_dt=when))
    with pytest.raises(AuthorizationError):
        MeetingManager().get_meetings("E101")


def test_direct_leave_entry_is_hr_only(world, login):
    from hrms.schemas import LeaveApplyRequest

    login("M01", "manager")
    with pytest.raises(AuthorizationError):
        LeaveManager().apply_leave(LeaveApplyRequest(emp_id="E101", leave_dates=[date.today() + timedelta(days=3)]))


def test_audit_log_is_hr_only(world, login):
    login("M01", "manager")
    with pytest.raises(AuthorizationError):
        AuditManager().list_audit_logs()
    login("HR01", "hr_admin")
    assert AuditManager().list_audit_logs()


# ------------------------------------------------------------ audit of denied / failed
def test_denied_attempt_is_audited_with_actor_and_reason(world, login):
    request = pending_request(login)
    with pytest.raises(AuthorizationError):
        LeaveManager().decide_leave_request(request["request_id"], "approved")
    rows = audit_rows(outcome="denied", action="leave.decide")
    assert len(rows) == 1
    assert rows[0].actor_id == "E101"
    assert rows[0].entity_id == str(request["request_id"])
    assert "Only managers and HR" in rows[0].details


def test_failed_attempt_is_audited(world, login):
    login("M01", "manager")
    with pytest.raises(ValueError, match="not found"):
        LeaveManager().decide_leave_request(9999, "approved")
    rows = audit_rows(outcome="failed")
    assert rows and rows[-1].action == "leave.decide" and rows[-1].actor_id == "M01"


def test_denied_attempts_do_not_change_data(world, login):
    login("E101")
    with database.SessionLocal() as db:
        before = db.scalar(select(func.count()).select_from(Ticket))
    with pytest.raises(AuthorizationError):
        TicketManager().update_ticket_status(TicketStatusUpdate(status="Closed"), "T0001")
    with database.SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Ticket)) == before


def test_audit_can_be_filtered_by_outcome(world, login):
    login("E101")
    with pytest.raises(AuthorizationError):
        AuditManager().list_audit_logs()
    login("HR01", "hr_admin")
    denied = AuditManager().list_audit_logs(outcome="denied")
    assert denied and all(r["outcome"] == "denied" for r in denied)
    with pytest.raises(ValueError, match="Outcome"):
        AuditManager().list_audit_logs(outcome="bogus")


def test_success_writes_are_audited(world, login):
    rows = audit_rows(action="employee.created", outcome="success")
    assert len(rows) == 6  # the six people of the `world` fixture, created by SYSTEM
    assert {r.actor_id for r in rows} == {"SYSTEM"}


def test_system_user_context_manager_restores_logout(world):
    from hrms.context import SYSTEM_USER

    with acting_as(SYSTEM_USER):
        assert get_current_user().emp_id == "SYSTEM"
    with pytest.raises(AuthenticationError):
        get_current_user()
