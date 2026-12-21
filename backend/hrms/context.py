"""Who is calling? The authenticated user for the current request.

The identity and role ALWAYS come from here (later: the JWT of the logged-in user).
They are never taken from arguments supplied by an LLM or a client.

* Phase 4 (FastAPI) sets the user per request from the JWT.
* The MCP server sets one process-wide default user from ``MCP_ACTING_USER``.
"""
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum

from hrms.errors import AuthenticationError


class Role(StrEnum):
    """The three roles of the system."""

    EMPLOYEE = "employee"
    MANAGER = "manager"
    HR_ADMIN = "hr_admin"


@dataclass(frozen=True)
class CurrentUser:
    """The authenticated caller."""

    emp_id: str
    role: Role

    @property
    def is_hr(self) -> bool:
        """True for HR administrators."""
        return self.role is Role.HR_ADMIN


#: Used by seed/maintenance commands only; never reachable from a request.
SYSTEM_USER = CurrentUser("SYSTEM", Role.HR_ADMIN)

_current_user: ContextVar[CurrentUser | None] = ContextVar("current_user", default=None)
_process_default: CurrentUser | None = None


def set_current_user(user: CurrentUser | None):
    """Set the user for the current context and return the reset token."""
    return _current_user.set(user)


def reset_current_user(token) -> None:
    """Undo a previous :func:`set_current_user`."""
    _current_user.reset(token)


def set_process_default_user(user: CurrentUser | None) -> None:
    """Single-user processes (the MCP stdio server) register their caller here."""
    global _process_default
    _process_default = user


def get_current_user() -> CurrentUser:
    """Return the authenticated user or raise :class:`AuthenticationError`."""
    user = _current_user.get() or _process_default
    if user is None:
        raise AuthenticationError("Authentication required: no logged-in user.")
    return user


@contextmanager
def acting_as(user: CurrentUser) -> Iterator[CurrentUser]:
    """Run a block as ``user`` (tests, seed command, background jobs)."""
    token = set_current_user(user)
    try:
        yield user
    finally:
        reset_current_user(token)
