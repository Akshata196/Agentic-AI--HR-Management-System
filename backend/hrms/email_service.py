"""E-mail service: ``EMAIL_MODE=outbox`` (default) or ``smtp``.

* outbox: the message is saved to the ``email_outbox`` table (and shown in the UI); nothing leaves the machine.
* smtp: the message is saved first, then delivered with retries on temporary errors; the row records
  status, attempts and a clear, secret-free error message.
"""
import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select

from emails import EmailError, EmailSender
from hrms import database
from hrms.config import Settings, get_settings
from hrms.errors import ValidationFailed, validate_model
from hrms.guard import Action, guarded
from hrms.idempotency import run_idempotent
from hrms.models import EmailOutbox
from hrms.schemas import EmailMessageIn

logger = logging.getLogger("atliq.email")


class EmailService:
    """Validate, record and (optionally) deliver e-mail."""

    def __init__(
        self,
        settings: Settings | None = None,
        sender: EmailSender | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._settings = settings
        self._sender = sender
        self._sleep = sleep

    @property
    def settings(self) -> Settings:
        return self._settings or get_settings()

    def _get_sender(self) -> EmailSender:
        if self._sender is not None:
            return self._sender
        s = self.settings
        return EmailSender(s.smtp_server, s.smtp_port, s.cb_email, s.cb_email_pwd, use_tls=True)

    def send_email(
        self,
        to_emails: list[str],
        subject: str,
        body: str,
        html: bool = False,
        idempotency_key: str | None = None,
    ) -> dict:
        """Send (or store) an e-mail to corporate addresses. HR and managers only."""
        with guarded(Action.EMAIL_SEND, "email", "new") as g:
            g.check()
            msg = validate_model(EmailMessageIn, to_emails=to_emails, subject=subject, body=body, html=html)
            domain = self.settings.allowed_email_domain
            bad = [a for a in msg.to_emails if a.rsplit("@", 1)[-1] != domain]
            if bad:
                raise ValidationFailed(f"Recipient domain is not allowed. Allowed domain: {domain}")

            mode = self.settings.email_mode

            def work(db) -> dict:
                row = EmailOutbox(
                    to_emails=json.dumps(msg.to_emails), subject=msg.subject, body=msg.body,
                    is_html=msg.html, mode=mode, status="stored" if mode == "outbox" else "pending",
                    created_by=g.actor.emp_id,
                )
                db.add(row)
                db.flush()
                g.entity_id = str(row.id)
                g.audit_success(db, "email.queued", {"recipients": len(msg.to_emails), "mode": mode})
                return {"outbox_id": row.id, "status": row.status, "mode": mode,
                        "recipient_count": len(msg.to_emails), "subject": msg.subject}

            result = run_idempotent(
                actor_id=g.actor.emp_id, action=Action.EMAIL_SEND.value, key=idempotency_key,
                payload=msg.model_dump(mode="json"), work=work,
            )
            if mode == "smtp" and result["status"] == "pending":
                return self._deliver(result["outbox_id"], msg)
            return result

    def _deliver(self, outbox_id: int, msg: EmailMessageIn) -> dict:
        """Deliver an outbox row over SMTP with retries; record the outcome either way."""
        max_attempts = max(1, self.settings.email_max_retries + 1)
        delay = self.settings.email_retry_delay_seconds
        last_error: EmailError | None = None
        attempts = 0
        sender = self._get_sender()
        for attempts in range(1, max_attempts + 1):
            try:
                sender.send_email(msg.subject, msg.body, msg.to_emails, from_email=sender.username, html=msg.html)
                last_error = None
                break
            except EmailError as exc:
                last_error = exc
                logger.warning("email delivery attempt %d/%d failed: %s", attempts, max_attempts, type(exc).__name__)
                if not exc.retryable or attempts == max_attempts:
                    break
                self._sleep(delay * 2 ** (attempts - 1))

        with database.SessionLocal() as db:
            row = db.get(EmailOutbox, outbox_id)
            row.attempts = attempts
            row.status = "failed" if last_error else "sent"
            row.last_error = str(last_error) if last_error else None
            row.sent_at = None if last_error else datetime.now(UTC)
            db.commit()
        if last_error:
            raise last_error
        return {"outbox_id": outbox_id, "status": "sent", "mode": "smtp", "attempts": attempts,
                "recipient_count": len(msg.to_emails), "subject": msg.subject}

    def list_outbox(self, limit: int = 50) -> list[dict]:
        """Newest outbox entries first (HR only)."""
        with guarded(Action.EMAIL_READ_OUTBOX, "email", "*") as g:
            g.check()
            if not 1 <= limit <= 200:
                raise ValidationFailed("Limit must be between 1 and 200.")
            with database.SessionLocal() as db:
                rows = db.scalars(select(EmailOutbox).order_by(EmailOutbox.id.desc()).limit(limit)).all()
                return [
                    {
                        "id": r.id, "to_emails": json.loads(r.to_emails), "subject": r.subject, "body": r.body,
                        "html": r.is_html, "mode": r.mode, "status": r.status, "attempts": r.attempts,
                        "last_error": r.last_error, "created_by": r.created_by,
                        "created_at": r.created_at.isoformat() if r.created_at else None,
                        "sent_at": r.sent_at.isoformat() if r.sent_at else None,
                    }
                    for r in rows
                ]
