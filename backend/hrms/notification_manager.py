"""In-app notifications.

Other services create notifications inside their own transaction with :func:`notify`, so a
notification exists if and only if the change it describes was committed. Users can only ever
read and mark their OWN notifications (the owner is always the authenticated user).
"""
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from hrms import database
from hrms.errors import ValidationFailed
from hrms.guard import Action, guarded
from hrms.models import Employee, Notification

MAX_LIST = 200


def notify(
    db: Session,
    emp_ids: Iterable[str],
    kind: str,
    title: str,
    body: str = "",
    link: str | None = None,
) -> int:
    """Add a notification for each employee in the caller's open transaction; returns how many."""
    count = 0
    for emp_id in dict.fromkeys(emp_ids):  # unique, order kept
        if emp_id and db.get(Employee, emp_id) is not None:
            db.add(Notification(emp_id=emp_id, kind=kind, title=title[:150], body=body[:500], link=link))
            count += 1
    return count


def hr_admin_ids(db: Session) -> list[str]:
    """IDs of all active HR administrators."""
    return list(db.scalars(
        select(Employee.emp_id).where(Employee.role == "hr_admin", Employee.status != "inactive")
        .order_by(Employee.emp_id)
    ).all())


def _to_dict(n: Notification) -> dict:
    return {
        "notification_id": n.notification_id,
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "link": n.link,
        "read": n.read_at is not None,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    }


class NotificationManager:
    """Read and manage the logged-in user's notifications."""

    def list_notifications(self, unread_only: bool = False, limit: int = 50) -> dict:
        """The caller's notifications, newest first, with the unread count."""
        with guarded(Action.NOTIFICATION_READ, "notification", "*") as g:
            if not 1 <= limit <= MAX_LIST:
                raise ValidationFailed(f"Limit must be between 1 and {MAX_LIST}.")
            with database.SessionLocal() as db:
                mine = Notification.emp_id == g.actor.emp_id
                statement = select(Notification).where(mine)
                if unread_only:
                    statement = statement.where(Notification.read_at.is_(None))
                statement = statement.order_by(
                    Notification.created_at.desc(), Notification.notification_id.desc()
                ).limit(limit)
                unread = db.scalar(
                    select(func.count()).select_from(Notification).where(mine, Notification.read_at.is_(None))
                ) or 0
                return {"unread_count": unread, "items": [_to_dict(n) for n in db.scalars(statement).all()]}

    def mark_read(self, notification_id: int) -> dict:
        """Mark one of your notifications as read."""
        with guarded(Action.NOTIFICATION_READ, "notification", str(notification_id)) as g:
            with database.SessionLocal() as db:
                try:
                    note = db.get(Notification, notification_id)
                    # Somebody else's notification looks exactly like a missing one.
                    if note is None or note.emp_id != g.actor.emp_id:
                        raise ValidationFailed(f"Notification {notification_id} not found.")
                    if note.read_at is None:
                        note.read_at = datetime.now(UTC)
                    db.commit()
                    return _to_dict(note)
                except Exception:
                    db.rollback()
                    raise

    def mark_all_read(self) -> dict:
        """Mark all of your notifications as read."""
        with guarded(Action.NOTIFICATION_READ, "notification", "*") as g:
            with database.SessionLocal() as db:
                try:
                    result = db.execute(
                        update(Notification)
                        .where(Notification.emp_id == g.actor.emp_id, Notification.read_at.is_(None))
                        .values(read_at=datetime.now(UTC))
                    )
                    db.commit()
                    return {"marked_read": result.rowcount}
                except Exception:
                    db.rollback()
                    raise

    def send_notification(self, emp_id: str, title: str, body: str = "") -> dict:
        """Send a custom notification to an employee (HR only; audited)."""
        with guarded(Action.NOTIFICATION_CREATE, "notification", emp_id) as g:
            g.check()
            title, body = title.strip(), body.strip()
            if not title or len(title) > 150 or len(body) > 500:
                raise ValidationFailed("Title is required (max 150 characters); body max 500 characters.")
            with database.SessionLocal() as db:
                try:
                    if notify(db, [emp_id], "announcement", title, body) == 0:
                        raise ValidationFailed(f"Employee {emp_id} not found.")
                    g.audit_success(db, "notification.sent", {"title": title})
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            return {"sent_to": emp_id}


def notify_once(db: Session, emp_id: str, kind: str, title: str, body: str = "", link: str | None = None) -> bool:
    """Like :func:`notify` for one person, but skip when the same notification already exists (reminders)."""
    exists = db.scalar(select(Notification.notification_id).where(
        Notification.emp_id == emp_id, Notification.kind == kind, Notification.title == title[:150]).limit(1))
    if exists:
        return False
    return notify(db, [emp_id], kind, title, body, link) > 0
