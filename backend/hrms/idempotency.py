"""Idempotency keys for create actions.

A client that retries a create call with the same ``idempotency_key`` gets the stored
result of the first call instead of a duplicate employee/ticket/leave request. Reusing a
key with a *different* request is an error.
"""
import hashlib
import json
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hrms import database
from hrms.errors import IdempotencyConflictError, ValidationFailed
from hrms.models import IdempotencyKey

MAX_KEY_LENGTH = 100
_MISS = object()


def _hash(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _validate_key(key: str) -> str:
    key = key.strip()
    if not 1 <= len(key) <= MAX_KEY_LENGTH:
        raise ValidationFailed(f"idempotency_key must be 1-{MAX_KEY_LENGTH} characters.")
    return key


def _lookup(db: Session, actor_id: str, action: str, key: str, payload_hash: str) -> Any:
    row = db.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.actor_id == actor_id,
            IdempotencyKey.action == action,
            IdempotencyKey.key == key,
        )
    )
    if row is None:
        return _MISS
    if row.request_hash != payload_hash:
        raise IdempotencyConflictError(
            "This idempotency key was already used for a different request. Use a new key."
        )
    result = json.loads(row.response)
    if isinstance(result, dict):
        result["idempotent_replay"] = True
    return result


def run_idempotent(
    *,
    actor_id: str,
    action: str,
    key: str | None,
    payload: dict[str, Any],
    work: Callable[[Session], Any],
) -> Any:
    """Run ``work(db)`` in ONE transaction and commit it.

    ``work`` must return a JSON-serialisable result. With a ``key``, a repeated call
    returns the stored result and does not run ``work`` again.
    """
    if key is not None:
        key = _validate_key(key)
    payload_hash = _hash(payload)

    for attempt in (1, 2):
        with database.SessionLocal() as db:
            try:
                if key is not None:
                    hit = _lookup(db, actor_id, action, key, payload_hash)
                    if hit is not _MISS:
                        return hit
                result = work(db)
                if key is not None:
                    db.add(IdempotencyKey(
                        actor_id=actor_id, action=action, key=key,
                        request_hash=payload_hash, response=json.dumps(result, default=str),
                    ))
                db.commit()
                return result
            except IntegrityError:
                db.rollback()
                # A concurrent request with the same key may have won; retry once to replay it.
                if key is not None and attempt == 1:
                    continue
                raise
            except Exception:
                db.rollback()
                raise
    raise RuntimeError("unreachable")  # pragma: no cover
