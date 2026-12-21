"""Confirmation of write actions (human-in-the-loop).

When the model asks for a write tool, nothing runs. The agent signs a short-lived token that contains
the user, the tool and the validated arguments, and shows them on a confirmation card. Only a request
from the SAME logged-in user carrying an untampered, unused, unexpired token can run the action. The
service-layer guard (role + ownership + business rules + audit) runs again at that moment.
"""
import hashlib
import hmac
import threading
import time
import uuid
from typing import Any

import jwt

from agent.tools import Tool, get_tool
from hrms.audit import log_event
from hrms.auth_service import _signing_secret
from hrms.config import get_settings
from hrms.context import CurrentUser, acting_as
from hrms.errors import AuthorizationError, HRMSError

AUDIENCE = "atliq-agent-confirm"
_used: dict[str, float] = {}
_used_lock = threading.Lock()


class ConfirmationError(HRMSError):
    """The confirmation token is invalid, expired, already used or belongs to someone else."""


def _key() -> str:
    # A key derived from the login secret, so a login token can never be used as a confirmation token.
    return hmac.new(_signing_secret().encode(), b"agent-confirm-v1", hashlib.sha256).hexdigest()


def create_token(user: CurrentUser, tool: Tool, args: dict[str, Any]) -> tuple[str, int]:
    """Sign a confirmation token. Returns ``(token, seconds_valid)``."""
    ttl = get_settings().agent_confirm_ttl_seconds
    now = int(time.time())
    payload = {
        "aud": AUDIENCE, "sub": user.emp_id, "tool": tool.name, "args": args,
        "jti": uuid.uuid4().hex, "iat": now, "exp": now + ttl,
    }
    return jwt.encode(payload, _key(), algorithm="HS256"), ttl


def _claim(jti: str, exp: float) -> bool:
    """Mark a token as used. False if it was used before. Expired entries are dropped."""
    now = time.time()
    with _used_lock:
        for old in [k for k, v in _used.items() if v < now]:
            del _used[old]
        if jti in _used:
            return False
        _used[jti] = exp
        return True


def decode_token(token: str, user: CurrentUser) -> dict:
    """Verify signature, expiry and owner. Raises :class:`ConfirmationError`."""
    try:
        payload = jwt.decode(token, _key(), algorithms=["HS256"], audience=AUDIENCE,
                             options={"require": ["exp", "sub", "jti", "tool", "args"]})
    except jwt.ExpiredSignatureError:
        raise ConfirmationError("This confirmation has expired. Please ask me again.") from None
    except jwt.InvalidTokenError:
        raise ConfirmationError("Invalid confirmation.") from None
    if payload["sub"] != user.emp_id:
        log_event(action="agent.confirm", actor_id=user.emp_id, entity_type="agent", entity_id=payload["tool"],
                  outcome="denied", details={"error": "confirmation belongs to another user"})
        raise ConfirmationError("This confirmation belongs to another user.")
    return payload


def decline(token: str, user: CurrentUser) -> dict:
    """The user pressed Cancel: record it, run nothing."""
    payload = decode_token(token, user)
    if not _claim(payload["jti"], payload["exp"]):
        raise ConfirmationError("This confirmation was already used.")
    log_event(action="agent.action_declined", actor_id=user.emp_id, entity_type="agent",
              entity_id=payload["tool"], outcome="success", details={"args": payload["args"]})
    return {"status": "declined", "message": "Okay, I did not do it."}


def execute(token: str, user: CurrentUser) -> dict:
    """The user pressed Confirm: run the tool as ``user`` through the guarded service layer."""
    payload = decode_token(token, user)
    tool = get_tool(payload["tool"], user)  # re-checks the role at execution time
    if tool is None or not tool.write:
        log_event(action="agent.confirm", actor_id=user.emp_id, entity_type="agent", entity_id=payload["tool"],
                  outcome="denied", details={"error": "tool not available for this role"})
        raise AuthorizationError("Your role is not allowed to do this.")
    if not _claim(payload["jti"], payload["exp"]):
        raise ConfirmationError("This confirmation was already used.")
    args = tool.args.model_validate(payload["args"])
    log_event(action="agent.action_confirmed", actor_id=user.emp_id, entity_type="agent", entity_id=tool.name,
              outcome="success", details={"args": payload["args"]})
    with acting_as(user):
        # The token id doubles as the idempotency key, so even a replay cannot create duplicates.
        result = tool.run(args, user, f"agent-{payload['jti']}")
    return {"status": "done", "tool": tool.name, "result": result, "message": "Done."}
