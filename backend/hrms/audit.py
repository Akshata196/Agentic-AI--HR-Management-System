"""Audit-log writers.

* :func:`add_audit` adds a row to the caller's open transaction (used for successes, so the
  audit row commits or rolls back together with the change it describes).
* :func:`log_event` writes in its own short transaction (used for denied and failed
  attempts, which have nothing else to commit and must survive a rollback).
"""
import json
import logging
from typing import Any

from sqlalchemy.orm import Session

from hrms import database
from hrms.models import AuditLog

logger = logging.getLogger("atliq.audit")

OUTCOMES = ("success", "denied", "failed")


def add_audit(
    db: Session,
    *,
    action: str,
    actor_id: str | None,
    entity_type: str,
    entity_id: str,
    details: dict[str, Any] | None = None,
    outcome: str = "success",
) -> AuditLog:
    """Add an audit row to ``db`` (the caller commits)."""
    row = AuditLog(
        action=action,
        actor_id=actor_id,
        entity_type=entity_type,
        entity_id=str(entity_id),
        details=json.dumps(details or {}, default=str),
        outcome=outcome,
    )
    db.add(row)
    return row


def log_event(
    *,
    action: str,
    actor_id: str | None,
    entity_type: str,
    entity_id: str,
    outcome: str,
    details: dict[str, Any] | None = None,
) -> None:
    """Persist a denied/failed attempt in its own transaction. Never raises."""
    try:
        with database.SessionLocal() as db:
            add_audit(
                db,
                action=action,
                actor_id=actor_id,
                entity_type=entity_type,
                entity_id=entity_id,
                details=details,
                outcome=outcome,
            )
            db.commit()
    except Exception:  # auditing must never hide the original error
        logger.exception("could not write audit record action=%s outcome=%s", action, outcome)
