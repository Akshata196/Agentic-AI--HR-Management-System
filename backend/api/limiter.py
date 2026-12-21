"""Rate limiting (slowapi). Limits are read from settings at request time."""
from slowapi import Limiter
from slowapi.util import get_remote_address

from hrms.config import get_settings


def _default_limit() -> str:
    return get_settings().rate_limit_default


def login_limit() -> str:
    """The (stricter) limit for the login route."""
    return get_settings().rate_limit_login


limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[_default_limit],
    enabled=get_settings().rate_limit_enabled,
)


def chat_limit() -> str:
    """The limit for the (costly) chat routes."""
    return get_settings().rate_limit_chat
