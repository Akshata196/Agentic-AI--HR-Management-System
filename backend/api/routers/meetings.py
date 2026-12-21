"""Meetings and the free-slot finder."""
from fastapi import APIRouter

from api.deps import AUTHENTICATED, Caller, IdempotencyKey
from api.schemas import MeetingCancelBody, MeetingScheduleBody
from hrms.meeting_manager import MeetingManager
from hrms.schemas import FreeSlotRequest, MeetingBase, MeetingCancelRequest

router = APIRouter(prefix="/api/meetings", tags=["meetings"], dependencies=AUTHENTICATED)
meetings = MeetingManager()


@router.get("", summary="Meetings of an employee (default: yours)")
def list_meetings(user: Caller, emp_id: str | None = None) -> list[dict]:
    return meetings.get_meetings(emp_id or user.emp_id)


@router.post("", status_code=201, summary="Schedule a meeting")
def schedule(body: MeetingScheduleBody, user: Caller, idempotency_key: IdempotencyKey = None) -> dict:
    data = body.model_dump()
    data["emp_id"] = data["emp_id"] or user.emp_id
    return {"message": meetings.schedule_meeting(MeetingBase(**data), idempotency_key=idempotency_key)}


@router.post("/cancel", summary="Cancel a meeting")
def cancel(body: MeetingCancelBody, user: Caller) -> dict:
    data = body.model_dump()
    data["emp_id"] = data["emp_id"] or user.emp_id
    return {"message": meetings.cancel_meeting(MeetingCancelRequest(**data))}


@router.post("/free-slots", summary="Find times when everyone is free (within working hours)")
def free_slots(body: FreeSlotRequest) -> dict:
    return meetings.find_free_slots(
        body.emp_ids, body.from_date, body.to_date, body.duration_minutes, body.max_slots, body.display_timezone
    )
