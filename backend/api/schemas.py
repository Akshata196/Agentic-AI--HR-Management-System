"""Request bodies of the REST API.

None of them contains the caller's identity (``emp_id`` of the caller, ``approver_id``, ``actor_id``):
that always comes from the JWT.
"""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from hrms.context import Role
from hrms.schemas import (
    Email,
    EmpId,
    LongText,
    Name,
    ProfileText,
    Reason,
    ShortText,
    TicketPriority,
    TicketStatus,
    TimezoneName,
    Topic,
)


class LoginBody(BaseModel):
    login: str = Field(..., min_length=1, max_length=254, description="Employee ID or e-mail")
    password: str = Field(..., min_length=1, max_length=200)


class EmployeeCreateBody(BaseModel):
    """HR creates an employee; the ID is generated unless ``emp_id`` is given."""

    emp_id: EmpId | None = None
    name: Name
    manager_id: EmpId | None = None
    email: Email | None = None
    role: Role = Role.EMPLOYEE
    title: ProfileText | None = None
    department: ProfileText | None = None
    location: ProfileText | None = None
    timezone: TimezoneName = "UTC"


class DecisionBody(BaseModel):
    decision: Literal["approved", "rejected"]


class LeaveSubmitBody(BaseModel):
    """A leave request for the logged-in user."""

    start_date: date
    end_date: date
    reason: Reason = ""
    leave_type: Literal["casual", "sick", "earned"] = "casual"
    half_day: Literal["first_half", "second_half"] | None = None


class MeetingScheduleBody(BaseModel):
    emp_id: EmpId | None = Field(None, description="Organiser; defaults to you (managers: a report, HR: anyone)")
    attendee_ids: list[EmpId] = Field(default_factory=list, max_length=50)
    meeting_dt: datetime
    topic: Topic
    duration_minutes: int = Field(30, ge=5, le=480)


class MeetingCancelBody(BaseModel):
    emp_id: EmpId | None = None
    meeting_dt: datetime
    topic: Topic | None = None


class TicketCreateBody(BaseModel):
    emp_id: EmpId | None = Field(None, description="Ticket owner; defaults to you")
    item: ShortText
    reason: LongText
    priority: TicketPriority = "medium"


class TicketStatusBody(BaseModel):
    status: TicketStatus
    note: Reason = ""


class OnboardingBody(BaseModel):
    """New hire for the onboarding workflow (the employee ID is generated)."""

    name: Name
    manager_id: EmpId | None = None
    email: Email | None = None
    title: ProfileText | None = None
    department: ProfileText | None = None
    location: ProfileText | None = None
    timezone: TimezoneName = "UTC"
    intro_meeting_at: datetime | None = None
    equipment: list[ShortText] = Field(default_factory=lambda: ["Laptop", "Access card"], max_length=10)


class OffboardingBody(BaseModel):
    emp_id: EmpId
    last_day: date | None = None
    assets: list[ShortText] = Field(default_factory=lambda: ["Laptop", "Access card"], max_length=10)


class EmailBody(BaseModel):
    to_emails: list[Email] = Field(..., min_length=1, max_length=50)
    subject: ShortText
    body: str = Field(..., min_length=1, max_length=20000)
    html: bool = False
