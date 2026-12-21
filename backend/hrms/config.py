"""Central application settings (pydantic-settings).

Every environment variable the backend understands is declared here and documented
in ``.env.example``. Values are read from the process environment first, then from a
``.env`` file located in the repository root or in ``backend/``.
"""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    """Typed settings. Secrets (``cb_email_pwd``) must only come from the environment."""

    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    database_url: str = f"sqlite:///{(BACKEND_DIR / 'atliq_hr.db').as_posix()}"
    log_level: str = "INFO"
    log_dir: Path = BACKEND_DIR / "logs"

    # Leave engine. ``default_leave_balance`` is the yearly CASUAL quota (kept for compatibility).
    default_leave_balance: int = Field(default=20, ge=0, le=365)
    leave_quota_sick: int = Field(default=10, ge=0, le=365)
    leave_quota_earned: int = Field(default=15, ge=0, le=365)
    # Most days that may be carried into the next year (casual / sick expire at year end).
    leave_carry_forward_casual: int = Field(default=0, ge=0, le=365)
    leave_carry_forward_sick: int = Field(default=0, ge=0, le=365)
    leave_carry_forward_earned: int = Field(default=10, ge=0, le=365)
    # Warn when more than this share of a team is off on the same day.
    team_coverage_threshold: float = Field(default=0.30, gt=0, le=1)
    # Pending leave requests older than this are escalated to HR.
    leave_escalation_hours: int = Field(default=48, ge=1, le=720)

    # Meetings: working hours are local to each employee's timezone.
    work_day_start_hour: int = Field(default=9, ge=0, le=23)
    work_day_end_hour: int = Field(default=18, ge=1, le=24)

    # Background jobs (APScheduler). The API process starts them when this is true (Phase 4).
    scheduler_enabled: bool = False

    # Email. EMAIL_MODE=outbox (default) only stores messages in the DB; smtp really sends them.
    email_mode: Literal["outbox", "smtp"] = "outbox"
    email_max_retries: int = Field(default=2, ge=0, le=10)
    email_retry_delay_seconds: float = Field(default=2.0, ge=0, le=60)

    # Email (SMTP credentials are optional; only needed when sending real mail).
    cb_email: str | None = None
    cb_email_pwd: str | None = Field(default=None, repr=False)
    smtp_server: str = "smtp.gmail.com"
    smtp_port: int = 587
    hr_allowed_email_domain: str = "atliq.com"

    # The employee the MCP stdio server acts as (e.g. E001). Roles come from the employees table.
    # Without it every MCP tool refuses to run. The web app uses the JWT user instead (Phase 4).
    mcp_acting_user: str | None = None

    @property
    def allowed_email_domain(self) -> str:
        """Normalised allowed recipient domain, e.g. ``atliq.com``."""
        return self.hr_allowed_email_domain.strip().lower().lstrip("@")


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance."""
    return Settings()
