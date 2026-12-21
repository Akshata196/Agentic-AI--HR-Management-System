"""Login and "who am I"."""
from fastapi import APIRouter, Request

from api.deps import Caller
from api.limiter import limiter, login_limit
from api.schemas import LoginBody
from hrms import auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", summary="Log in and get a bearer token")
@limiter.limit(login_limit)
def login(request: Request, body: LoginBody) -> dict:
    """Exchange an employee ID (or e-mail) and password for a JWT. Failed attempts are audited."""
    return auth_service.authenticate(body.login, body.password)


@router.get("/me", summary="The logged-in user")
def me(user: Caller) -> dict:
    """Profile and role of the caller (the role is read from the database, not from the token)."""
    return auth_service.get_user_profile(user.emp_id) | {"role": user.role.value}
