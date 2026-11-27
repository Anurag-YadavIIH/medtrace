"""Application settings, read from environment variables (prefix ``MEDTRACE_``)."""

from functools import lru_cache

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SIGNING_KEY = "dev-only-change-me"
DEV_STAFF_PIN = "1234"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MEDTRACE_", env_file=".env", extra="ignore", populate_by_name=True
    )

    database_url: str = "sqlite:///./medtrace.db"
    # Public address printed inside every QR code. Pick a stable domain before printing.
    # On Render the platform's own RENDER_EXTERNAL_URL is used when this is not set.
    public_base_url: str = Field(
        default="http://localhost:8000",
        validation_alias=AliasChoices("MEDTRACE_PUBLIC_BASE_URL", "RENDER_EXTERNAL_URL"),
    )
    # HMAC key for QR signatures. Must be overridden in production.
    signing_key: SecretStr = SecretStr(DEV_SIGNING_KEY)
    signature_length: int = Field(default=10, ge=8, le=26)
    # Shared PIN for clinic and pharmacy staff (prototype; per-user logins come later).
    staff_pin: SecretStr = SecretStr(DEV_STAFF_PIN)
    # Secret for signing the staff session cookie.
    session_secret: SecretStr = SecretStr("dev-session-secret-change-me")
    seed_demo_data: bool = True
    # Look up official drug labels from openFDA when staff ask for it.
    openfda_enabled: bool = True

    @property
    def uses_https(self) -> bool:
        return self.public_base_url.startswith("https://")


@lru_cache
def get_settings() -> Settings:
    return Settings()
