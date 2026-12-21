"""E-mail outbox: every message the system sent or would send."""
from fastapi import APIRouter, Query

from api.deps import AUTHENTICATED, IdempotencyKey
from api.schemas import EmailBody
from hrms.email_service import EmailService

router = APIRouter(prefix="/api/outbox", tags=["outbox"], dependencies=AUTHENTICATED)
email = EmailService()


@router.get("", summary="Outbox, newest first (HR only)")
def list_outbox(limit: int = Query(50, ge=1, le=200)) -> list[dict]:
    return email.list_outbox(limit)


@router.post("", status_code=201, summary="Send an e-mail (HR / managers; outbox mode only stores it)")
def send(body: EmailBody, idempotency_key: IdempotencyKey = None) -> dict:
    return email.send_email(body.to_emails, body.subject, body.body, html=body.html, idempotency_key=idempotency_key)
