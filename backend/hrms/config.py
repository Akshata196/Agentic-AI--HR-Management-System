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

    default_leave_balance: int = Field(default=20, ge=0, le=365)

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
