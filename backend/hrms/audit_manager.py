"""Read access to the persistent audit trail (HR only)."""
import json

from sqlalchemy import select

from hrms import database
from hrms.errors import ValidationFailed
from hrms.guard import Action, guarded
from hrms.models import AuditLog


class AuditManager:
    """Read persistent audit records."""

    def list_audit_logs(
        self,
        limit: int = 50,
        action: str | None = None,
        actor_id: str | None = None,
        outcome: str | None = None,
    ) -> list[dict]:
        """List audit rows, newest first. ``outcome`` is success, denied or failed."""
        with guarded(Action.AUDIT_READ, "audit_log", "*") as g:
            g.check()
            if not 1 <= limit <= 200:
                raise ValidationFailed("Limit must be between 1 and 200.")
            if outcome and outcome not in ("success", "denied", "failed"):
                raise ValidationFailed("Outcome must be success, denied or failed.")

            with database.SessionLocal() as db:
                statement = select(AuditLog)
                if action:
                    statement = statement.where(AuditLog.action == action)
                if actor_id:
                    statement = statement.where(AuditLog.actor_id == actor_id)
                if outcome:
                    statement = statement.where(AuditLog.outcome == outcome)
                statement = statement.order_by(AuditLog.timestamp.desc(), AuditLog.audit_id.desc()).limit(limit)
                return [
                    {
                        "audit_id": item.audit_id,
                        "action": item.action,
                        "actor_id": item.actor_id,
                        "entity_type": item.entity_type,
                        "entity_id": item.entity_id,
                        "outcome": item.outcome,
                        "timestamp": item.timestamp.isoformat() if item.timestamp else None,
                        "details": json.loads(item.details or "{}"),
                    }
                    for item in db.scalars(statement).all()
                ]
