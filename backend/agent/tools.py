"""The tools of the HR Assistant: thin wrappers around the SAME services the REST API and MCP server use.

Security design
* There is no argument that names the caller. "Me" is always the logged-in user (``CurrentUser``).
  Argument models forbid unknown fields, so an injected ``approver_id`` / ``actor_id`` is rejected.
* Tools are filtered by role before the model even sees them; the service-layer guard still checks
  role, ownership and business rules on every call (and audits denied attempts).
* There is NO tool that approves or rejects leave. Approval is a human click in the UI.
* Tools marked ``write=True`` are never run by the model: the agent turns them into a confirmation card
  and they run only after the user confirms (see ``agent.confirm``).
"""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from hrms.context import CurrentUser, Role
from hrms.directory_manager import DepartmentManager, HolidayManager
from hrms.employee_manager import EmployeeManager
from hrms.errors import ValidationFailed
from hrms.leave_manager import LeaveManager
from hrms.meeting_manager import MeetingManager
from hrms.notification_manager import NotificationManager
from hrms.report_manager import ReportManager
from hrms.schemas import (
    EmployeeCreate,
    MeetingCreate,
    OffboardingRequest,
    OnboardingRequest,
    TicketCreate,
    TicketStatusUpdate,
)
from hrms.workflow_manager import WorkflowManager

ALL_ROLES = frozenset({Role.EMPLOYEE, Role.MANAGER, Role.HR_ADMIN})
MGR_HR = frozenset({Role.MANAGER, Role.HR_ADMIN})
HR_ONLY = frozenset({Role.HR_ADMIN})

employees = EmployeeManager()
leave = LeaveManager()
meetings = MeetingManager()
notifications = NotificationManager()
reports = ReportManager()
departments = DepartmentManager()
holidays = HolidayManager()
workflows = WorkflowManager()


def _lazy_tickets():
    from hrms.ticket_manager import TicketManager

    return TicketManager()


class Args(BaseModel):
    """Base for tool arguments: unknown fields are errors (blocks smuggled identities)."""

    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------ argument models
class NoArgs(Args):
    pass


class LeaveBalanceArgs(Args):
    emp_id: str | None = Field(None, description="Employee ID. Leave empty for your own balance.")


class LeaveRequestsArgs(Args):
    status: Literal["pending", "approved", "rejected", "cancelled"] | None = None


class HolidayArgs(Args):
    year: int | None = Field(None, ge=2000, le=2100)


class AskPolicyArgs(Args):
    question: str = Field(..., min_length=3, max_length=500, description="The policy question, in the user's words.")


class FindEmployeeArgs(Args):
    name: str = Field(..., min_length=1, max_length=100, description="Employee ID like E001, or a (partial) name.")


class ListTicketsArgs(Args):
    status: str | None = Field(None, max_length=30, description="e.g. Open, In Progress, Closed")
    employee_id: str | None = Field(None, description="Only tickets of this employee (you / your reports / HR).")


class FreeSlotArgs(Args):
    emp_ids: list[str] = Field(..., min_length=1, max_length=10)
    from_date: date
    to_date: date
    duration_minutes: int = Field(30, ge=5, le=480)
    max_slots: int = Field(5, ge=1, le=20)


class NotificationArgs(Args):
    unread_only: bool = False


class ReportArgs(Args):
    name: Literal["headcount", "leave_utilisation", "ticket_sla"]
    year: int | None = Field(None, ge=2000, le=2100)


class SubmitLeaveArgs(Args):
    start_date: date
    end_date: date
    reason: str = Field("", max_length=500)
    leave_type: Literal["casual", "sick", "earned"] = "casual"
    half_day: Literal["first_half", "second_half"] | None = Field(None, description="Single-day requests only.")


class CancelLeaveArgs(Args):
    request_id: int = Field(..., gt=0)


class CreateTicketArgs(Args):
    item: str = Field(..., min_length=1, max_length=200, description="What you need, e.g. 'Laptop charger'.")
    reason: str = Field(..., min_length=1, max_length=2000)
    priority: Literal["low", "medium", "high", "urgent"] = "medium"


class ScheduleMeetingArgs(Args):
    meeting_datetime: datetime = Field(..., description="ISO 8601 date and time, e.g. 2026-03-02T10:00:00+05:30")
    topic: str = Field(..., min_length=1, max_length=200)
    attendee_ids: list[str] = Field(default_factory=list, max_length=10, description="Other attendees' IDs.")
    duration_minutes: int = Field(30, ge=5, le=480)


class UpdateTicketArgs(Args):
    ticket_id: str = Field(..., min_length=1, max_length=20)
    status: str = Field(..., min_length=1, max_length=30)
    note: str = Field("", max_length=500)


class OnboardArgs(Args):
    emp_name: str = Field(..., min_length=1, max_length=100)
    email: str | None = None
    manager_id: str | None = None
    department: str | None = None
    title: str | None = None
    intro_meeting_at: datetime | None = None


class OffboardArgs(Args):
    emp_id: str = Field(..., min_length=1, max_length=20)
    last_day: date | None = None


# ------------------------------------------------------------------ handlers
_PUBLIC_FIELDS = ("emp_id", "name", "title", "department", "email", "manager_id", "manager_name", "status")


def _public(d: dict, directory: dict[str, dict]) -> dict:
    """Directory fields of one person, with their manager's name filled in."""
    boss = directory.get(d.get("manager_id") or "")
    return {k: v for k, v in (d | {"manager_name": boss["name"] if boss else None}).items() if k in _PUBLIC_FIELDS}


def _find_employee(a: FindEmployeeArgs, user: CurrentUser, key: str | None) -> Any:
    """Look up by employee ID (E001), exact name, or part of a name. Includes the manager's name."""
    directory = {e["emp_id"]: e for e in employees.list_employees()}
    query = a.name.strip()
    found = [directory[query.upper()]] if query.upper() in directory else []
    if not found:
        found = [directory[i] for i in employees.search_employee_by_name(query) if i in directory]
    if not found:
        found = [e for e in directory.values() if query.lower() in e["name"].lower()]
    if not found:
        return {"matches": [], "note": f"No employee matches '{query}'."}
    return {"matches": [_public(e, directory) for e in found[:5]]}


def _ask_policy(a: AskPolicyArgs, user: CurrentUser, key: str | None) -> Any:
    """Hand the question to the read-only Policy agent (imported here: it imports this package's LLM client)."""
    from agent.llm import LLMError
    from agent.policy_agent import ask_policy

    try:
        return ask_policy(a.question)
    except LLMError as exc:
        raise ValidationFailed(str(exc)) from exc


def _my_profile(a: NoArgs, user: CurrentUser, key: str | None) -> Any:
    directory = {e["emp_id"]: e for e in employees.list_employees()}
    return _public(directory[user.emp_id], directory) | {"role": user.role.value}


def _submit_leave(a: SubmitLeaveArgs, user: CurrentUser, key: str | None) -> Any:
    return leave.submit_leave_request(
        user.emp_id, a.start_date, a.end_date, a.reason, idempotency_key=key,
        leave_type=a.leave_type, half_day=a.half_day,
    )


def _create_ticket(a: CreateTicketArgs, user: CurrentUser, key: str | None) -> Any:
    req = TicketCreate(emp_id=user.emp_id, item=a.item, reason=a.reason, priority=a.priority)
    return _lazy_tickets().create_ticket(req, idempotency_key=key)


def _schedule_meeting(a: ScheduleMeetingArgs, user: CurrentUser, key: str | None) -> Any:
    req = MeetingCreate(
        emp_id=user.emp_id, attendee_ids=a.attendee_ids, meeting_dt=a.meeting_datetime, topic=a.topic,
        duration_minutes=a.duration_minutes,
    )
    return meetings.schedule_meeting(req, idempotency_key=key)


def _update_ticket(a: UpdateTicketArgs, user: CurrentUser, key: str | None) -> Any:
    return _lazy_tickets().update_ticket_status(TicketStatusUpdate(status=a.status, note=a.note), a.ticket_id)


def _onboard(a: OnboardArgs, user: CurrentUser, key: str | None) -> Any:
    emp = EmployeeCreate(
        emp_id=employees.get_next_emp_id(), name=a.emp_name, email=a.email, manager_id=a.manager_id,
        department=a.department, title=a.title,
    )
    return workflows.start_onboarding(OnboardingRequest(employee=emp, intro_meeting_at=a.intro_meeting_at))


def _offboard(a: OffboardArgs, user: CurrentUser, key: str | None) -> Any:
    return workflows.start_offboarding(OffboardingRequest(emp_id=a.emp_id, last_day=a.last_day))


def _report(a: ReportArgs, user: CurrentUser, key: str | None) -> Any:
    if a.name == "headcount":
        return reports.headcount_by_department()
    if a.name == "leave_utilisation":
        return reports.leave_utilisation(a.year)
    return reports.ticket_sla()


def _days(a: SubmitLeaveArgs) -> str:
    span = a.start_date.isoformat() if a.start_date == a.end_date else f"{a.start_date} to {a.end_date}"
    half = f", {a.half_day.replace('_', ' ')}" if a.half_day else ""
    return f"{span}{half}"


@dataclass(frozen=True)
class Tool:
    """One capability offered to the model."""

    name: str
    description: str
    args: type[Args]
    roles: frozenset[Role]
    run: Callable[[Any, CurrentUser, str | None], Any]
    write: bool = False
    #: Human sentence shown on the confirmation card (built from validated args, never from model text).
    describe: Callable[[Any], str] | None = None

    def schema(self) -> dict:
        """OpenAI tool definition."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description + (" (Needs the user's confirmation.)" if self.write else ""),
                "parameters": clean_schema(self.args.model_json_schema()),
            },
        }


def clean_schema(node: Any) -> Any:
    """Make a pydantic JSON schema friendlier to Gemini/Groq: no titles, ``anyOf [X, null]`` becomes ``X``."""
    if isinstance(node, list):
        return [clean_schema(n) for n in node]
    if not isinstance(node, dict):
        return node
    node = {k: v for k, v in node.items() if k not in ("title", "default")}
    options = node.get("anyOf")
    if options:
        real = [o for o in options if o.get("type") != "null"]
        if len(real) == 1:
            merged = {k: v for k, v in node.items() if k != "anyOf"} | real[0]
            return clean_schema(merged)
    return {k: clean_schema(v) for k, v in node.items()}


TOOLS: tuple[Tool, ...] = (
    # ---- read tools (run immediately)
    Tool("get_leave_balance", "Leave balances (casual, sick, earned). Own balance unless emp_id is given.",
         LeaveBalanceArgs, ALL_ROLES, lambda a, u, k: leave.get_leave_balance(a.emp_id or u.emp_id)),
    Tool("list_my_leave_requests", "Your own leave requests, optionally filtered by status.",
         LeaveRequestsArgs, ALL_ROLES, lambda a, u, k: leave.list_leave_requests(u.emp_id, a.status)),
    Tool("list_pending_leave_requests", "Leave requests waiting for your decision (read only; you cannot decide here).",
         NoArgs, MGR_HR, lambda a, u, k: leave.list_pending_leave_requests()),
    Tool("list_holidays", "Company holidays (not counted as leave days).",
         HolidayArgs, ALL_ROLES, lambda a, u, k: holidays.list_holidays(a.year)),
    Tool("list_departments", "Departments with headcount.", NoArgs, ALL_ROLES,
         lambda a, u, k: departments.list_departments()),
    Tool("ask_policy",
         "Answer a question about company HR policy (leave rules, work from home, conduct, IT assets, travel, "
         "onboarding) through the read-only Policy agent. Gives a cited answer or 'Not covered in policy'.",
         AskPolicyArgs, ALL_ROLES, _ask_policy),
    Tool("get_my_profile", "Your own profile, including your manager's ID and name. Use for 'who is my manager'.",
         NoArgs, ALL_ROLES, _my_profile),
    Tool("find_employee", "Look up an employee by ID (e.g. E001) or name (returns title, department, manager name).",
         FindEmployeeArgs, ALL_ROLES, _find_employee),
    Tool("list_tickets", "IT / equipment tickets you may see, optionally by status or employee.",
         ListTicketsArgs, ALL_ROLES,
         lambda a, u, k: _lazy_tickets().list_tickets(employee_id=a.employee_id, status=a.status)),
    Tool("get_my_meetings", "Your scheduled meetings.", NoArgs, ALL_ROLES,
         lambda a, u, k: meetings.get_meetings(u.emp_id)),
    Tool("find_free_meeting_slots", "Times when all listed employees are free (within their working hours).",
         FreeSlotArgs, ALL_ROLES,
         lambda a, u, k: meetings.find_free_slots(a.emp_ids, a.from_date, a.to_date, a.duration_minutes, a.max_slots)),
    Tool("list_notifications", "Your in-app notifications.", NotificationArgs, ALL_ROLES,
         lambda a, u, k: notifications.list_notifications(a.unread_only, 20)),
    Tool("get_report", "HR reports: headcount, leave_utilisation or ticket_sla.", ReportArgs, MGR_HR, _report),
    # ---- write tools (always need the user's confirmation)
    Tool("submit_leave_request",
         "Apply for leave for yourself. It may be approved automatically within your balance; otherwise it waits "
         "for a manager or HR. You cannot approve leave.",
         SubmitLeaveArgs, ALL_ROLES, _submit_leave, write=True,
         describe=lambda a: f"Apply for {a.leave_type} leave: {_days(a)}" + (f" ({a.reason})" if a.reason else "")),
    Tool("cancel_leave_request", "Withdraw a pending leave request or cancel upcoming approved leave (your own).",
         CancelLeaveArgs, ALL_ROLES, lambda a, u, k: leave.cancel_leave_request(a.request_id), write=True,
         describe=lambda a: f"Cancel leave request #{a.request_id}"),
    Tool("create_ticket", "Raise an IT or equipment ticket for yourself.", CreateTicketArgs, ALL_ROLES,
         _create_ticket, write=True,
         describe=lambda a: f"Create a {a.priority}-priority ticket for '{a.item}' ({a.reason})"),
    Tool("schedule_meeting", "Schedule a meeting with you as organiser.", ScheduleMeetingArgs, ALL_ROLES,
         _schedule_meeting, write=True,
         describe=lambda a: f"Schedule '{a.topic}' on {a.meeting_datetime:%Y-%m-%d %H:%M} for {a.duration_minutes} min"
                            + (f" with {', '.join(a.attendee_ids)}" if a.attendee_ids else "")),
    Tool("update_ticket_status", "Change a ticket's status (HR only).", UpdateTicketArgs, HR_ONLY,
         _update_ticket, write=True, describe=lambda a: f"Set ticket {a.ticket_id} to '{a.status}'"),
    Tool("start_onboarding",
         "Start the onboarding workflow for a new hire (HR only): employee record, e-mails, tickets, intro meeting.",
         OnboardArgs, HR_ONLY, _onboard, write=True,
         describe=lambda a: f"Onboard new employee '{a.emp_name}'"
                            + (f" (manager {a.manager_id})" if a.manager_id else "")),
    Tool("start_offboarding", "Start the offboarding workflow for an employee (HR only).", OffboardArgs, HR_ONLY,
         _offboard, write=True, describe=lambda a: f"Offboard employee {a.emp_id}"
                                                   + (f" (last day {a.last_day})" if a.last_day else "")),
)

_BY_NAME = {t.name: t for t in TOOLS}


def tools_for(user: CurrentUser) -> list[Tool]:
    """The tools this user's role may use (the model never sees the others)."""
    return [t for t in TOOLS if user.role in t.roles]


def get_tool(name: str, user: CurrentUser) -> Tool | None:
    """Look up a tool by name, only if the user's role may use it."""
    tool = _BY_NAME.get(name)
    return tool if tool is not None and user.role in tool.roles else None
