"""Pydantic schemas. These are the single place where input is validated."""
import re
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from hrms.context import Role

MAX_LEAVE_DAYS = 60
MAX_ATTENDEES = 50
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _no_control_chars(value: str) -> str:
    if _CONTROL_RE.search(value):
        raise ValueError("must not contain control characters")
    return value


def _check_email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 254 or not _EMAIL_RE.match(value):
        raise ValueError("must be a valid email address")
    return value


EmpId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9_-]{1,20}$"),
]
Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=150),
    AfterValidator(_no_control_chars),
]
Email = Annotated[str, AfterValidator(_check_email)]
ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=150),
    AfterValidator(_no_control_chars),
]
Topic = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=250),
    AfterValidator(_no_control_chars),
]
LongText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=1000),
    AfterValidator(_no_control_chars),
]
Reason = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=500),
    AfterValidator(_no_control_chars),
]


# Employee schemas
class EmployeeBase(BaseModel):
    emp_id: EmpId = Field(..., description="Unique employee identifier")
    name: Name = Field(..., description="Full name of the employee")
    manager_id: EmpId | None = Field(None, description="Manager's employee ID, if any")
    email: Email | None = Field(None, description="Email address of the employee")

    model_config = ConfigDict(from_attributes=True)


class EmployeeCreate(BaseModel):
    emp_id: EmpId = Field(..., description="Unique employee identifier")
    name: Name = Field(..., description="Full name of the employee")
    manager_id: EmpId | None = Field(None, description="Manager's employee ID, if any")
    email: Email | None = Field(None, description="Email address of the employee")
    role: Role = Field(Role.EMPLOYEE, description="employee | manager | hr_admin")


class EmployeeRead(EmployeeBase):
    hired_date: date = Field(..., description="Date the employee was hired")


# Leave schemas
class LeaveBalance(BaseModel):
    emp_id: str = Field(..., description="Employee identifier")
    balance: int = Field(..., ge=0, description="Current leave balance")

    model_config = ConfigDict(from_attributes=True)


class LeaveHistoryItem(BaseModel):
    history_id: int = Field(..., description="Auto-incremented history record ID")
    emp_id: str = Field(..., description="Employee identifier")
    leave_date: date = Field(..., description="Date of leave taken")
    request_id: int = Field(..., description="ID of the leave request this day belongs to")

    model_config = ConfigDict(from_attributes=True)


class LeaveApplyRequest(BaseModel):
    emp_id: EmpId = Field(..., description="Employee identifier")
    leave_dates: list[date] = Field(..., description="List of leave dates to apply for", max_length=MAX_LEAVE_DAYS)


class LeaveSubmit(BaseModel):
    """Input of ``submit_leave_request``."""

    emp_id: EmpId
    start_date: date
    end_date: date
    reason: Reason = ""

    @model_validator(mode="after")
    def _check_dates(self) -> "LeaveSubmit":
        if self.end_date < self.start_date:
            raise ValueError("End date cannot be before start date.")
        if self.start_date < date.today():
            raise ValueError("Leave dates cannot be in the past.")
        if (self.end_date - self.start_date).days + 1 > MAX_LEAVE_DAYS:
            raise ValueError(f"A single request cannot exceed {MAX_LEAVE_DAYS} days.")
        return self


class LeaveDecision(BaseModel):
    """Input of ``decide_leave_request`` (the approver is NOT part of it: it is the logged-in user)."""

    request_id: int = Field(..., gt=0)
    decision: Literal["approved", "rejected"]

    @field_validator("decision", mode="before")
    @classmethod
    def _normalise(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


# Meeting schemas
class MeetingBase(BaseModel):
    emp_id: EmpId = Field(..., description="Primary employee identifier")
    attendee_ids: list[EmpId] = Field(
        default_factory=list,
        max_length=MAX_ATTENDEES,
        description="Additional employee IDs attending the meeting",
    )
    meeting_dt: datetime = Field(
        ..., description="Scheduled date and time of the meeting"
    )
    topic: Topic = Field(..., description="Topic or subject of the meeting")

    model_config = ConfigDict(from_attributes=True)


class MeetingCreate(MeetingBase):
    pass


class MeetingRead(MeetingBase):
    meeting_id: int = Field(..., description="Auto-incremented meeting ID")


class MeetingCancelRequest(BaseModel):
    emp_id: EmpId = Field(..., description="Employee identifier")
    meeting_dt: datetime = Field(..., description="DateTime of meeting to cancel")
    topic: Topic | None = Field(None, description="Optional topic to match if multiple at same time")


# Ticket schemas
TicketStatus = Literal['Open', 'In Progress', 'Closed', 'Rejected']


class TicketBase(BaseModel):
    emp_id: EmpId = Field(..., description="Employee identifier")
    item: ShortText = Field(..., description="Requested item name")
    reason: LongText = Field(..., description="Reason for the request")

    model_config = ConfigDict(from_attributes=True)


class TicketCreate(TicketBase):
    pass


class TicketRead(TicketBase):
    ticket_id: str = Field(..., description="Ticket identifier, e.g. 'T0001'")
    status: TicketStatus = Field(..., description="Current status of the ticket")
    created_at: datetime = Field(..., description="Timestamp when the ticket was created")
    updated_at: datetime = Field(..., description="Timestamp when the ticket was last updated")


class TicketStatusUpdate(BaseModel):
    status: TicketStatus = Field(..., description="New ticket status")


# Email schemas
class EmailMessageIn(BaseModel):
    """Input of the email service."""

    to_emails: list[Email] = Field(..., min_length=1, max_length=50)
    subject: ShortText
    body: Annotated[str, StringConstraints(min_length=1, max_length=20000)]
    html: bool = False
