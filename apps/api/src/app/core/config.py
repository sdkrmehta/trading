from __future__ import annotations

from functools import lru_cache
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnvironment = Literal["development", "staging", "production"]
LogFormat = Literal["json", "console"]


class Settings(BaseSettings):
    """Typed environment settings with strict staging/production guards."""

    model_config = SettingsConfigDict(
        env_file=("../../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: AppEnvironment = "development"
    app_name: str = "Trading Journal API"
    app_version: str = "0.1.0"
    log_level: str = "INFO"
    log_format: LogFormat | None = None

    # Security & Auth
    session_secret: SecretStr = Field(
        default=SecretStr("dev-only-insecure-session-secret-change-me-32chars"),
    )
    credentials_encryption_key: SecretStr = Field(
        default=SecretStr("bG9jYWwtZGV2LWZlcm5ldC1rZXktMzItYnl0ZXMtMDA="),
    )
    session_cookie_name: str = "tj_session"
    session_ttl_hours: int = Field(default=168, ge=1, le=720)
    cookie_secure: bool | None = None
    auth_rate_limit_max_attempts: int = Field(default=10, ge=1, le=200)
    auth_rate_limit_window_seconds: int = Field(default=300, ge=10, le=3600)
    allow_open_registration: bool = False
    allowed_origins: str = "http://localhost:3000"

    # Optional first-run owner bootstrap
    bootstrap_owner_email: str | None = None
    bootstrap_owner_password: SecretStr | None = None
    bootstrap_owner_timezone: str = "UTC"
    bootstrap_owner_base_currency: str = "USD"

    # MongoDB
    mongodb_uri: SecretStr = Field(default=SecretStr("mongodb://localhost:27017"))
    mongodb_db_name: str = "trading_journal_dev"

    # Object storage metadata (used starting Phase 1 for screenshots)
    s3_endpoint_url: str = "http://localhost:9000"
    s3_region: str = "auto"
    s3_bucket: str = "trading-journal-media-dev"
    s3_access_key_id: str | None = None
    s3_secret_access_key: SecretStr | None = None

    # Optional env-backed read-only Exness API credentials (Phase 2)
    exness_api_key: SecretStr | None = None
    exness_private_key: SecretStr | None = None
    exness_access_point_url: str = "https://api.exness-api.com"

    # AI Provider Gateway settings (Phase 4)
    ai_default_provider: Literal["gemini", "groq", "openrouter"] = "gemini"
    ai_default_model: str = "gemini-3.8-flash"
    gemini_api_key: SecretStr | None = None
    gemini_api_base_url: str = "https://generativelanguage.googleapis.com"
    groq_api_key: SecretStr | None = None
    groq_api_base_url: str = "https://api.groq.com/openai/v1"
    openrouter_api_key: SecretStr | None = None
    openrouter_api_base_url: str = "https://openrouter.ai/api/v1"
    ai_daily_cost_cap_usd: str = "2.00"
    ai_monthly_cost_cap_usd: str = "25.00"
    ai_request_timeout_seconds: float = Field(default=45.0, ge=5.0, le=180.0)

    @property
    def cors_origins(self) -> list[str]:
        return [
            origin.strip().rstrip("/")
            for origin in self.allowed_origins.split(",")
            if origin.strip()
        ]

    @property
    def effective_cookie_secure(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.app_env in ("staging", "production")

    @property
    def effective_log_format(self) -> LogFormat:
        if self.log_format is not None:
            return self.log_format
        return "console" if self.app_env == "development" else "json"

    @model_validator(mode="after")
    def validate_environment_guards(self) -> Settings:
        # Allow dev-placeholder in local development without breaking fresh .env copies,
        # while enforcing valid Fernet keys in staging/production and explicit keys.
        enc_key = self.credentials_encryption_key.get_secret_value().strip()
        if self.app_env == "development" and enc_key.startswith("replace-with"):
            enc_key = "bG9jYWwtZGV2LWZlcm5ldC1rZXktMzItYnl0ZXMtMDA="
            self.credentials_encryption_key = SecretStr(enc_key)

        try:
            Fernet(enc_key.encode("utf-8"))
        except Exception as exc:
            raise ValueError(
                "CREDENTIALS_ENCRYPTION_KEY must be a valid 32-byte urlsafe base64 Fernet key"
            ) from exc

        if self.app_env in ("staging", "production"):
            session_val = self.session_secret.get_secret_value()
            if (
                len(session_val) < 32
                or "replace-with" in session_val
                or "dev-only" in session_val
            ):
                raise ValueError(
                    "SESSION_SECRET must be a strong >=32 char secret in staging/production"
                )
            if enc_key == "bG9jYWwtZGV2LWZlcm5ldC1rZXktMzItYnl0ZXMtMDA=":
                raise ValueError(
                    "CREDENTIALS_ENCRYPTION_KEY must not use dev placeholder in staging/production"
                )
            if "*" in self.cors_origins:
                raise ValueError(
                    "ALLOWED_ORIGINS cannot include wildcard '*' in staging/production"
                )
            if not self.cors_origins:
                raise ValueError(
                    "ALLOWED_ORIGINS must define at least one origin in staging/production"
                )

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
