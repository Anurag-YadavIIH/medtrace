"""Application settings, read from environment variables (prefix ``MEDTRACE_``).

The same code runs on a laptop, on Render and on Vercel. Each host's own variables are
picked up when ours are not set:

* database: ``MEDTRACE_DATABASE_URL``, else ``DATABASE_URL`` (set by the Neon integration on
  Vercel), else SQLite (a local file, or ``/tmp`` on Vercel where the disk is read-only).
* public address: ``MEDTRACE_PUBLIC_BASE_URL``, else ``RENDER_EXTERNAL_URL``, else
  ``VERCEL_PROJECT_PRODUCTION_URL`` (a bare host name, so ``https://`` is added).
"""

import os
from functools import lru_cache

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SIGNING_KEY = "dev-only-change-me"
DEV_STAFF_PIN = "1234"
DEV_SESSION_SECRET = "dev-session-secret-change-me"  # noqa: S105 - public dev default, refused when hosted


def _default_database_url() -> str:
    # Vercel functions can only write to /tmp. Fine for a quick look, but data is lost
    # between instances; connect Neon Postgres for a real demo.
    return "sqlite:////tmp/medtrace.db" if os.environ.get("VERCEL") else "sqlite:///./medtrace.db"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MEDTRACE_", env_file=".env", extra="ignore", populate_by_name=True
    )

    database_url: str = Field(
        default_factory=_default_database_url,
        validation_alias=AliasChoices("MEDTRACE_DATABASE_URL", "DATABASE_URL"),
    )
    # Public address printed inside every QR code. Pick a stable domain before printing.
    public_base_url: str = Field(
        default="http://localhost:8000",
        validation_alias=AliasChoices(
            "MEDTRACE_PUBLIC_BASE_URL", "RENDER_EXTERNAL_URL", "VERCEL_PROJECT_PRODUCTION_URL"
        ),
    )
    # HMAC key for QR signatures. Must be overridden in production.
    signing_key: SecretStr = SecretStr(DEV_SIGNING_KEY)
    signature_length: int = Field(default=10, ge=8, le=26)
    # Shared PIN for clinic and pharmacy staff (prototype; per-user logins come later).
    staff_pin: SecretStr = SecretStr(DEV_STAFF_PIN)
    # Secret for signing the staff session cookie.
    session_secret: SecretStr = SecretStr(DEV_SESSION_SECRET)
    seed_demo_data: bool = True
    # Look up official drug labels from openFDA when staff ask for it.
    openfda_enabled: bool = True
    # True on a public host; then the development secrets above are refused.
    public_deployment: bool = Field(
        default_factory=lambda: bool(os.environ.get("VERCEL") or os.environ.get("RENDER"))
    )

    @field_validator("public_base_url")
    @classmethod
    def _add_scheme(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        return value if "://" in value else f"https://{value}"

    @field_validator("database_url")
    @classmethod
    def _sqlalchemy_driver(cls, value: str) -> str:
        """Hosted Postgres gives ``postgres://`` URLs; SQLAlchemy needs a named driver."""
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix) :]
        return value

    @property
    def uses_https(self) -> bool:
        return self.public_base_url.startswith("https://")

    def insecure_defaults(self) -> list[str]:
        """Names of secrets still at their public development values."""
        checks = {
            "MEDTRACE_SIGNING_KEY": self.signing_key.get_secret_value() == DEV_SIGNING_KEY,
            "MEDTRACE_STAFF_PIN": self.staff_pin.get_secret_value() == DEV_STAFF_PIN,
            "MEDTRACE_SESSION_SECRET": self.session_secret.get_secret_value() == DEV_SESSION_SECRET,
        }
        return [name for name, insecure in checks.items() if insecure]


@lru_cache
def get_settings() -> Settings:
    return Settings()
