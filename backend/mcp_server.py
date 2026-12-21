
import functools
from datetime import date, datetime

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from hrms import (
    EmployeeCreate,
    EmployeeManager,
    LeaveManager,
    MeetingCancelRequest,
    MeetingCreate,
    MeetingManager,
    TicketCreate,
    TicketManager,
    TicketStatusUpdate,
)
from hrms.audit_manager import AuditManager
from hrms.config import get_settings
from hrms.context import CurrentUser, Role, set_process_default_user
from hrms.database import SessionLocal, init_db
from hrms.directory_manager import DepartmentManager, HolidayManager
from hrms.email_service import EmailService
from hrms.errors import AuthenticationError, format_validation_error
from hrms.models import Employee
from hrms.notification_manager import NotificationManager
from hrms.report_manager import ReportManager
from hrms.seed import seed_services
from hrms.workflow_manager import WorkflowManager
from observability import observed

settings = get_settings()

# Initialize the database tables before any manager queries them.
init_db()

# Initialize database-backed managers.
employee_manager = EmployeeManager()
meeting_manager = MeetingManager()
leave_manager = LeaveManager()
ticket_manager = TicketManager()
audit_manager = AuditManager()
notification_manager = NotificationManager()
report_manager = ReportManager()
department_manager = DepartmentManager()
holiday_manager = HolidayManager()
workflow_manager = WorkflowManager()

# Seed sample data only after database initialization.
seed_services(
    employee_manager,
    leave_manager,
    meeting_manager,
    ticket_manager,
)

email_service = EmailService()


def _login_acting_user() -> None:
    """Identify the caller of this stdio session from MCP_ACTING_USER (role from the database).

    Identity is fixed for the whole process; tool arguments can never change it.
    """
    emp_id = settings.mcp_acting_user
    if not emp_id:
        return
    with SessionLocal() as db:
        employee = db.get(Employee, emp_id)
    if employee is None:
        raise SystemExit(f"MCP_ACTING_USER={emp_id!r} is not an employee in the database.")
    set_process_default_user(CurrentUser(employee.emp_id, Role(employee.role)))


_login_acting_user()


def friendly_errors(func):
    """Turn validation/auth problems into short, readable tool errors."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except ValidationError as exc:
            raise ValueError(format_validation_error(exc)) from None
        except AuthenticationError:
            raise ValueError(
                "No logged-in user. Set MCP_ACTING_USER (for example E001) in your .env file "
                "and restart the MCP server."
            ) from None

    return wrapper


def hr_tool():
    """Register a tool with logging and friendly errors."""

    def decorate(func):
        return mcp.tool()(observed()(friendly_errors(func)))

    return decorate


mcp = FastMCP("hr-assist")

@hr_tool()
def add_employee(
    emp_name: str,
    manager_id: str | None = None,
    email: str | None = None,
    idempotency_key: str | None = None,
) -> str:
    """Add an employee (HR only). Pass the same idempotency_key when retrying to avoid duplicates."""
    emp = EmployeeCreate(
        emp_id=employee_manager.get_next_emp_id(),
        name=emp_name,
        manager_id=manager_id,
        email=email,
    )
    created = employee_manager.add_employee(emp, idempotency_key=idempotency_key)
    return f"Employee {created['name']} ({created['emp_id']}) added successfully."



@hr_tool()
def get_employee_details(name: str) -> dict:

    """Get employee details by exact employee name."""


    matches = employee_manager.search_employee_by_name(name)

    if not matches:
        raise ValueError(f"No employee found with name '{name}'.")

    if len(matches) > 1:
        raise ValueError(
            f"Multiple employees found with name '{name}'. "
            "Please use a more specific name."
        )

    return employee_manager.get_employee_details(matches[0])


@hr_tool()
def send_email(
    to_emails: list[str],
    subject: str,
    body: str,
    html: bool = False,
    idempotency_key: str | None = None,
) -> dict:
    """Send e-mail to corporate addresses (HR/managers). In EMAIL_MODE=outbox it is only stored."""
    return email_service.send_email(
        to_emails, subject, body, html=html, idempotency_key=idempotency_key
    )


@hr_tool()
def create_ticket(
    emp_id: str, item: str, reason: str, idempotency_key: str | None = None, priority: str = "medium"
) -> str:
    """Create an IT or equipment request. priority: low, medium, high or urgent (sets the SLA due time)."""
    ticket_req = TicketCreate(
        emp_id=emp_id,
        item=item,
        reason=reason,
        priority=priority,
    )
    return ticket_manager.create_ticket(ticket_req, idempotency_key=idempotency_key)


@hr_tool()
def update_ticket_status(ticket_id: str, status: str) -> str:
    """Update the status of an existing ticket."""
    ticket_status_update = TicketStatusUpdate(status=status)
    return ticket_manager.update_ticket_status(
        ticket_status_update,
        ticket_id,
    )


@hr_tool()
def list_tickets(
    employee_id: str | None = None,
    status: str | None = None,
) -> list[dict[str, str]]:
    """List tickets, optionally filtering by employee and status."""
    return ticket_manager.list_tickets(
        employee_id=employee_id,
        status=status,
    )



@hr_tool()
def schedule_meeting(
    employee_id: str,
    meeting_datetime: datetime,
    topic: str,
    attendee_ids: list[str] | None = None,
    idempotency_key: str | None = None,
) -> str:
    """Schedule one meeting for an employee and optional additional attendees."""
    meeting_req = MeetingCreate(
        emp_id=employee_id,
        attendee_ids=attendee_ids or [],
        meeting_dt=meeting_datetime,
        topic=topic,
    )
    return meeting_manager.schedule_meeting(meeting_req, idempotency_key=idempotency_key)



@hr_tool()
def get_meetings(employee_id: str) -> list[dict]:
    """Get the meetings scheduled for an employee."""
    return meeting_manager.get_meetings(employee_id)


@hr_tool()
def cancel_meeting(
    employee_id: str,
    meeting_datetime: datetime,
    topic: str | None = None,
) -> str:
    """Cancel a meeting, optionally matching its topic."""
    meeting_req = MeetingCancelRequest(
        emp_id=employee_id,
        meeting_dt=meeting_datetime,
        topic=topic,
    )
    return meeting_manager.cancel_meeting(meeting_req)


@hr_tool()
def get_employee_leave_balance(emp_id: str) -> dict:
    """Get an employee's current leave balance."""
    return leave_manager.get_leave_balance(emp_id)



@hr_tool()
def submit_leave_request(
    employee_id: str,
    start_date: str,
    end_date: str,
    reason: str = "",
    idempotency_key: str | None = None,
    leave_type: str = "casual",
    half_day: str | None = None,
) -> dict:
    """Submit a leave request for yourself. Dates use YYYY-MM-DD.

    leave_type: casual, sick or earned. half_day: first_half or second_half (single date only).
    Weekends and company holidays are not counted. The result may include team-coverage warnings.
    """
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError:
        raise ValueError("Dates must use the format YYYY-MM-DD, for example 2026-03-15.") from None
    return leave_manager.submit_leave_request(
        employee_id, start, end, reason, idempotency_key=idempotency_key,
        leave_type=leave_type, half_day=half_day,
    )


@hr_tool()
def list_pending_leave_requests() -> list[dict]:
    """List leave requests awaiting a decision."""
    return leave_manager.list_pending_leave_requests()


@hr_tool()
def decide_leave_request(request_id: int, decision: str) -> dict:
    """Approve or reject a pending leave request.

    The decision is made by the logged-in user (MCP_ACTING_USER), who must be the requester's
    manager or HR - never the requester. There is no approver argument on purpose.
    """
    return leave_manager.decide_leave_request(request_id, decision)


@hr_tool()
def get_leave_history(emp_id: str) -> dict:
    """Get an employee's leave history."""
    return leave_manager.get_leave_history(emp_id)


@hr_tool()
def get_manager(emp_id: str) -> dict:
    """Return an employee's manager."""
    return {
        "emp_id": emp_id,
        "manager": employee_manager.get_manager(emp_id),
    }



@hr_tool()
def get_direct_reports(manager_id: str) -> dict:
    """Return the IDs of employees who report directly to a manager."""
    return {
        "manager_id": manager_id,
        "direct_reports": employee_manager.get_direct_reports(manager_id),
    }



@hr_tool()
def cancel_leave_request(request_id: int) -> dict:
    """Withdraw a pending leave request, or cancel approved leave that has not started (balance is restored)."""
    return leave_manager.cancel_leave_request(request_id)


@hr_tool()
def delegate_leave_approvals(delegate_id: str, start_date: str, end_date: str) -> dict:
    """Managers: let a colleague (manager/HR) decide your reports' leave while you are away."""
    return leave_manager.delegate_approvals(delegate_id, date.fromisoformat(start_date), date.fromisoformat(end_date))


@hr_tool()
def find_free_meeting_slots(
    emp_ids: list[str], from_date: str, to_date: str, duration_minutes: int = 30, max_slots: int = 10
) -> dict:
    """Find times when all listed employees are free within their working hours (their own timezones)."""
    return meeting_manager.find_free_slots(
        emp_ids, date.fromisoformat(from_date), date.fromisoformat(to_date), duration_minutes, max_slots
    )


@hr_tool()
def assign_ticket(ticket_id: str, assignee_id: str) -> dict:
    """Assign a ticket to an employee (HR only)."""
    return ticket_manager.assign_ticket(ticket_id, assignee_id)


@hr_tool()
def get_ticket_history(ticket_id: str) -> list[dict]:
    """Status history of a ticket."""
    return ticket_manager.get_ticket_history(ticket_id)


@hr_tool()
def list_notifications(unread_only: bool = False, limit: int = 50) -> dict:
    """Your in-app notifications."""
    return notification_manager.list_notifications(unread_only, limit)


@hr_tool()
def list_holidays(year: int | None = None) -> list[dict]:
    """Company holidays (not counted as leave days)."""
    return holiday_manager.list_holidays(year)


@hr_tool()
def list_departments() -> list[dict]:
    """Departments with headcount."""
    return department_manager.list_departments()


@hr_tool()
def get_report(name: str, year: int | None = None) -> dict:
    """Reports for HR/managers: name is headcount, leave_utilisation or ticket_sla."""
    if name == "headcount":
        return report_manager.headcount_by_department()
    if name == "leave_utilisation":
        return report_manager.leave_utilisation(year)
    if name == "ticket_sla":
        return report_manager.ticket_sla()
    raise ValueError("Report name must be headcount, leave_utilisation or ticket_sla.")


@hr_tool()
def start_onboarding(
    emp_name: str,
    manager_id: str | None = None,
    email: str | None = None,
    department: str | None = None,
    title: str | None = None,
    intro_meeting_at: str | None = None,
) -> dict:
    """Start the onboarding workflow (HR only): add employee, e-mails, tickets, intro meeting.

    Returns the run with every step's status; failed runs are rolled back automatically.
    """
    emp = EmployeeCreate(emp_id=employee_manager.get_next_emp_id(), name=emp_name, manager_id=manager_id,
                         email=email, department=department, title=title)
    return workflow_manager.start_onboarding({
        "employee": emp.model_dump(),
        "intro_meeting_at": datetime.fromisoformat(intro_meeting_at) if intro_meeting_at else None,
    })


@hr_tool()
def start_offboarding(emp_id: str, last_day: str | None = None) -> dict:
    """Start the offboarding workflow (HR only): asset tickets, leave clean-up, access revocation, checklist."""
    return workflow_manager.start_offboarding(
        {"emp_id": emp_id, "last_day": date.fromisoformat(last_day) if last_day else None}
    )


@hr_tool()
def get_workflow(run_id: int) -> dict:
    """Progress of an onboarding/offboarding run."""
    return workflow_manager.get_workflow(run_id)


@hr_tool()
def list_audit_logs(
    limit: int = 50,
    action: str = "",
    actor_id: str = "",
    outcome: str = "",
) -> list[dict]:
    """List recent audit records (HR only); outcome can be success, denied or failed."""
    return audit_manager.list_audit_logs(
        limit=limit,
        action=action or None,
        actor_id=actor_id or None,
        outcome=outcome or None,
    )



@mcp.prompt("onboard_new_employee")
def onboard_new_employee(employee_name: str, manager_name: str) -> str:
    """Provide a workflow prompt for onboarding a new employee."""
    return f"""Onboard a new employee with the following details:
- Name: {employee_name}
- Manager Name: {manager_name}

Steps:
1. Add the employee to the HRMS system.
2. Send a welcome email to the employee using the approved email policy.
3. Notify the manager about the new employee's onboarding.
4. Raise tickets for a laptop, ID card, and other required equipment.
5. Schedule an introductory meeting between the employee and manager.
6. Verify each action and report any failures. Do not claim an action succeeded
   unless the corresponding tool confirms it.
"""


if __name__ == "__main__":
    mcp.run(transport="stdio")
