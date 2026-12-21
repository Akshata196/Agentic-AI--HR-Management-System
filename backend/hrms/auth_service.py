"""Authentication: password hashing, login and JWT access tokens.

This lives in the service layer so every front door (REST API, tests, seed command) uses the same
rules. The JWT only says *who* the caller is (``sub`` = employee ID). Their current role and status are
read from the database on every request, so a demoted or deactivated user loses access at once.
"""
import base64
import hashlib
import hmac
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import func, select

from hrms import database
from hrms.audit import add_audit, log_event
from hrms.config import get_settings
from hrms.context import CurrentUser, Role
from hrms.errors import AuthenticationError, ValidationFailed
from hrms.models import Employee, UserAccount

logger = logging.getLogger("atliq.auth")

ALGORITHM = "HS256"
MIN_PASSWORD_LENGTH = 8
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1
_process_secret: str | None = None


# ----------------------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    """Return a salted scrypt hash string (``scrypt$n$r$p$salt$hash``)."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P)
    return "$".join([
        "scrypt", str(_SCRYPT_N), str(_SCRYPT_R), str(_SCRYPT_P),
        base64.b64encode(salt).decode(), base64.b64encode(digest).decode(),
    ])


def verify_password(password: str, stored: str) -> bool:
    """Constant-time check of ``password`` against a hash made by :func:`hash_password`."""
    try:
        scheme, n, r, p, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt, expected = base64.b64decode(salt_b64), base64.b64decode(digest_b64)
        actual = hashlib.scrypt(password.encode(), salt=salt, n=int(n), r=int(r), p=int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


#: Verified when the login name is unknown, so "no such user" and "wrong password" take equally long.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


# ----------------------------------------------------------------------------- tokens
def _signing_secret() -> str:
    """The configured JWT secret, or a random per-process one (with a warning)."""
    global _process_secret
    configured = get_settings().jwt_secret
    if configured is not None and configured.get_secret_value():
        secret = configured.get_secret_value()
        if len(secret) < 32:
            raise RuntimeError("JWT_SECRET must be at least 32 characters long.")
        return secret
    if _process_secret is None:
        _process_secret = secrets.token_urlsafe(48)
        logger.warning("JWT_SECRET is not set: using a random secret; tokens stop working after a restart.")
    return _process_secret


def create_access_token(emp_id: str, role: str) -> tuple[str, int]:
    """Create a signed token for ``emp_id``; returns ``(token, seconds_valid)``."""
    lifetime = timedelta(minutes=get_settings().jwt_expire_minutes)
    now = datetime.now(UTC)
    payload = {"sub": emp_id, "role": role, "iat": now, "exp": now + lifetime, "jti": uuid.uuid4().hex}
    return jwt.encode(payload, _signing_secret(), algorithm=ALGORITHM), int(lifetime.total_seconds())


def decode_access_token(token: str) -> str:
    """Return the employee ID of a valid token or raise :class:`AuthenticationError`."""
    try:
        payload = jwt.decode(token, _signing_secret(), algorithms=[ALGORITHM], options={"require": ["exp", "sub"]})
    except jwt.ExpiredSignatureError:
        raise AuthenticationError("Your session has expired. Please log in again.") from None
    except jwt.PyJWTError:
        raise AuthenticationError("Invalid authentication token.") from None
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub:
        raise AuthenticationError("Invalid authentication token.")
    return sub


# ----------------------------------------------------------------------------- users
def _user_dict(employee: Employee) -> dict:
    return {
        "emp_id": employee.emp_id,
        "name": employee.name,
        "email": employee.email,
        "role": employee.role,
        "title": employee.title,
        "department": employee.department.name if employee.department else None,
    }


def resolve_user(emp_id: str) -> CurrentUser:
    """Load the caller for a token: the role comes from the database, never from the token."""
    with database.SessionLocal() as db:
        employee = db.get(Employee, emp_id)
        if employee is None or employee.status != "active":
            raise AuthenticationError("This account is not active.")
        try:
            return CurrentUser(employee.emp_id, Role(employee.role))
        except ValueError:
            raise AuthenticationError("This account has an unknown role.") from None


def get_user_profile(emp_id: str) -> dict:
    """Public profile of the logged-in user (no secrets)."""
    with database.SessionLocal() as db:
        employee = db.get(Employee, emp_id)
        if employee is None:
            raise AuthenticationError("This account is not active.")
        return _user_dict(employee)


def authenticate(login: str, password: str) -> dict:
    """Check credentials (employee ID or e-mail + password) and return a token response.

    Every failure gives the same message, and every attempt (also failed ones) is audited.
    """
    name = (login or "").strip()
    failure: tuple[str | None, str, str] | None = None  # (actor, entity id, reason)
    result: dict | None = None
    with database.SessionLocal() as db:
        employee = db.scalar(
            select(Employee).where(
                (func.lower(Employee.emp_id) == name.lower()) | (func.lower(Employee.email) == name.lower())
            )
        ) if name else None
        account = db.get(UserAccount, employee.emp_id) if employee is not None else None
        valid = verify_password(password or "", account.password_hash if account else _DUMMY_HASH)
        if employee is None or account is None or not valid:
            failure = (employee.emp_id if employee else None, (employee.emp_id if employee else name[:50]) or "-",
                       "bad credentials")
        elif employee.status != "active":
            failure = (employee.emp_id, employee.emp_id, "inactive account")
        else:
            account.last_login_at = datetime.now(UTC)
            token, expires_in = create_access_token(employee.emp_id, employee.role)
            add_audit(db, action="auth.login", actor_id=employee.emp_id, entity_type="session",
                      entity_id=employee.emp_id, details={}, outcome="success")
            result = {"access_token": token, "token_type": "bearer", "expires_in": expires_in,
                      "user": _user_dict(employee)}
            db.commit()
    if failure is not None:  # written after the session is closed: it uses its own transaction
        actor, entity_id, reason = failure
        log_event(action="auth.login", actor_id=actor, entity_type="session", entity_id=entity_id,
                  outcome="denied", details={"reason": reason})
        raise AuthenticationError("Invalid ID/e-mail or password.")
    return result


def set_password(emp_id: str, password: str) -> None:
    """Create or replace the login of ``emp_id`` (seed command / maintenance scripts only)."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationFailed(f"Passwords must have at least {MIN_PASSWORD_LENGTH} characters.")
    with database.SessionLocal() as db:
        if db.get(Employee, emp_id) is None:
            raise ValidationFailed(f"Employee {emp_id} does not exist.")
        account = db.get(UserAccount, emp_id)
        if account is None:
            db.add(UserAccount(emp_id=emp_id, password_hash=hash_password(password)))
        else:
            account.password_hash = hash_password(password)
        db.commit()
