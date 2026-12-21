"""SMTP email adapter. Failures are propagated to callers; secrets are never logged."""
import mimetypes
import os
import smtplib
import ssl
from email.message import EmailMessage


class EmailError(RuntimeError):
    """Base class of delivery errors; messages are safe to show (no secrets)."""

    retryable = False


class EmailNotConfiguredError(EmailError):
    """SMTP credentials are missing."""


class EmailAuthError(EmailError):
    """The SMTP server rejected the login (wrong user or app password)."""


class EmailTransientError(EmailError):
    """A temporary problem (network, server busy); retrying may help."""

    retryable = True


class EmailRejectedError(EmailError):
    """The server refused the message or a recipient; retrying will not help."""


class EmailSender:
    def __init__(self, smtp_server: str, port: int, username: str | None, password: str | None, use_tls: bool = True):
        self.smtp_server, self.port = smtp_server, port
        self.username, self.password = username, password
        self.use_tls = use_tls

    def send_email(self, subject: str, body: str, to_emails: list[str] | str,
                   from_email: str | None = None, html: bool = False,
                   attachments: list[str] | None = None) -> dict:
        if not self.username or not self.password:
            raise EmailNotConfiguredError(
                "Email is not configured. Set CB_EMAIL and CB_EMAIL_PWD in your local .env file."
            )
        recipients = to_emails if isinstance(to_emails, list) else [to_emails]
        if not recipients or any("@" not in address for address in recipients):
            raise ValueError("At least one valid recipient email address is required.")
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = from_email or self.username
        msg["To"] = ", ".join(recipients)
        msg.set_content(body, subtype="html" if html else "plain")
        for file_path in attachments or []:
            if not os.path.isfile(file_path):
                raise FileNotFoundError(f"Attachment not found: {file_path}")
            mime_type, _ = mimetypes.guess_type(file_path)
            maintype, subtype = (mime_type or "application/octet-stream").split("/", 1)
            with open(file_path, "rb") as stream:
                msg.add_attachment(
                    stream.read(), maintype=maintype, subtype=subtype, filename=os.path.basename(file_path)
                )
        context = ssl.create_default_context()
        try:
            if self.use_tls:
                with smtplib.SMTP(self.smtp_server, self.port, timeout=30) as server:
                    server.starttls(context=context)
                    server.login(self.username, self.password)
                    server.send_message(msg)
            else:
                with smtplib.SMTP_SSL(self.smtp_server, self.port, context=context, timeout=30) as server:
                    server.login(self.username, self.password)
                    server.send_message(msg)
        except smtplib.SMTPAuthenticationError as exc:
            raise EmailAuthError(
                "Email delivery failed: SMTP login was rejected. Check CB_EMAIL and CB_EMAIL_PWD "
                "(Gmail needs an app password)."
            ) from exc
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError) as exc:
            raise EmailRejectedError(
                f"Email delivery failed: the server refused the message ({type(exc).__name__})."
            ) from exc
        except (smtplib.SMTPException, OSError) as exc:
            raise EmailTransientError(
                f"Email delivery failed: could not reach the SMTP server ({type(exc).__name__}). "
                "Check SMTP_SERVER, SMTP_PORT and your network."
            ) from exc
        return {"status": "sent", "recipient_count": len(recipients), "subject": subject}
