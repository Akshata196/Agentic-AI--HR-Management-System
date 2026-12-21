"""Audit log (HR only)."""
from fastapi import APIRouter, Query

from api.deps import AUTHENTICATED
from hrms.audit_manager import AuditManager

router = APIRouter(prefix="/api/audit", tags=["audit"], dependencies=AUTHENTICATED)
audit = AuditManager()


@router.get("", summary="Recent audit records, newest first (HR only)")
def list_audit(
    limit: int = Query(50, ge=1, le=200),
    action: str | None = None,
    actor_id: str | None = None,
    outcome: str | None = Query(None, description="success, denied or failed"),
) -> list[dict]:
    return audit.list_audit_logs(limit=limit, action=action, actor_id=actor_id, outcome=outcome)
