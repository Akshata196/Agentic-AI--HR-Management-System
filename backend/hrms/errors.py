"""Domain errors and friendly validation messages.

All domain errors subclass ``ValueError`` so older callers that catch ``ValueError``
keep working; new code can catch the more specific types.
"""
from pydantic import BaseModel, ValidationError


class HRMSError(ValueError):
    """Base class for expected, user-facing business errors."""


class AuthenticationError(HRMSError):
    """No authenticated user is available for the call."""


class AuthorizationError(HRMSError):
    """The authenticated user is not allowed to do this."""


class ValidationFailed(HRMSError):
    """Input failed validation; the message is safe to show to users."""


class IdempotencyConflictError(HRMSError):
    """An idempotency key was reused with a different request."""


def format_validation_error(exc: ValidationError) -> str:
    """Turn a pydantic error into one short, readable sentence."""
    parts = []
    for err in exc.errors():
        field = ".".join(str(p) for p in err["loc"]) or "input"
        message = err["msg"].removeprefix("Value error, ")
        parts.append(f"{field}: {message}")
    return "Invalid input - " + "; ".join(parts)


def validate_model[M: BaseModel](model: type[M], **data) -> M:
    """Build ``model`` from ``data`` and raise :class:`ValidationFailed` with a friendly message."""
    try:
        return model(**data)
    except ValidationError as exc:
        raise ValidationFailed(format_validation_error(exc)) from exc
