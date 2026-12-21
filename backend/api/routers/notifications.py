"""In-app notifications (always your own)."""
from fastapi import APIRouter, Query

from api.deps import AUTHENTICATED
from hrms.notification_manager import NotificationManager

router = APIRouter(prefix="/api/notifications", tags=["notifications"], dependencies=AUTHENTICATED)
notifications = NotificationManager()


@router.get("", summary="Your notifications")
def list_notifications(unread_only: bool = False, limit: int = Query(50, ge=1, le=200)) -> dict:
    return notifications.list_notifications(unread_only, limit)


@router.post("/read-all", summary="Mark all as read")
def read_all() -> dict:
    return notifications.mark_all_read()


@router.post("/{notification_id}/read", summary="Mark one as read")
def read_one(notification_id: int) -> dict:
    return notifications.mark_read(notification_id)
