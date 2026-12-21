"""Shared FastAPI dependencies: who is calling, and the idempotency header."""
from typing import Annotated

from fastapi import Depends, Header
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from hrms.auth_service import decode_access_token, resolve_user
from hrms.context import CurrentUser, set_current_user
from hrms.errors import AuthenticationError

bearer_scheme = HTTPBearer(auto_error=False, description="Token from POST /api/auth/login")


async def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> CurrentUser:
    """Authenticate the request and make the user the caller for the guard layer.

    The identity comes ONLY from the verified JWT (role and status are re-read from the database).
    Nothing in the request body or query string can change it. Each request runs in its own
    context, so the user never leaks into another request.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Authentication required: send 'Authorization: Bearer <token>'.")
    emp_id = decode_access_token(credentials.credentials)
    user = await run_in_threadpool(resolve_user, emp_id)
    set_current_user(user)
    return user


#: Add to a router (``dependencies=AUTHENTICATED``) so every route on it needs a login.
AUTHENTICATED = [Depends(current_user)]
Caller = Annotated[CurrentUser, Depends(current_user)]
IdempotencyKey = Annotated[
    str | None,
    Header(alias="Idempotency-Key", max_length=100, description="Send the same value when retrying a create call."),
]
