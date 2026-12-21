"""Manual SMTP login check. Run: ``uv run python scripts/smtp_check.py``.

Lives outside ``tests/`` so pytest never collects it. Needs CB_EMAIL and CB_EMAIL_PWD.
"""
import smtplib
import ssl
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hrms.config import get_settings  # noqa: E402


def main() -> None:
    settings = get_settings()
    if not settings.cb_email or not settings.cb_email_pwd:
        raise SystemExit("Missing CB_EMAIL or CB_EMAIL_PWD in your .env")
    try:
        with smtplib.SMTP(settings.smtp_server, settings.smtp_port, timeout=20) as server:
            server.ehlo()
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
            server.login(settings.cb_email, settings.cb_email_pwd)
        print("SMTP authentication successful.")
    except Exception as exc:  # noqa: BLE001 - diagnostic script
        print(f"SMTP test failed: {type(exc).__name__}")


if __name__ == "__main__":
    main()
