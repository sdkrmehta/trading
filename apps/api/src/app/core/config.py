from __future__ import annotations

import base64
import secrets
from functools import lru_cache
from typing import Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.cron import CronSchedule

AppEnvironment = Literal["development", "staging", "production"]
LogFormat = Literal["json", "console"]

_MONGODB_PLACEHOLDER_MARKERS = ("<db_user>", "<db_password>", "<cluster>", "replace-with")


def _generate_dev_session_secret() -> SecretStr:
    return SecretStr(secrets.token_urlsafe(48))


def _generate_dev_fernet_key() -> SecretStr:
    return SecretStr(Fernet.generate_key().decode("utf-8"))


def _is_insecure_dev_fernet_key(key_str: str) -> bool:
    """Detect static dev/template Fernet keys without embedding key material literals."""
    try:
        raw_bytes = base64.urlsafe_b64decode(key_str.encode("utf-8"))
    except Exception:
        return False
    return raw_bytes == b"local-dev-fernet-key-32-bytes-00"


def parse_fernet_keys(raw_value: str) -> list[str]:
    """Parse one or more comma-separated Fernet keys (primary first, legacy keys after)."""
    parts = [part.strip().strip("\"'") for part in raw_value.split(",") if part.strip()]
    if not parts:
        raise ValueError(
            "CREDENTIALS_ENCRYPTION_KEY must be a valid 32-byte urlsafe base64 Fernet key"
        )
    for part in parts:
        try:
            Fernet(part.encode("utf-8"))
        except Exception as exc:
            raise ValueError(
                "CREDENTIALS_ENCRYPTION_KEY must contain valid 32-byte urlsafe base64 Fernet key(s)"
            ) from exc
    return parts


def normalize_origin_url(raw: str) -> str:
    """Normalize an origin/URL string into canonical 'scheme://host[:port]' form."""
    cleaned = raw.strip().strip("\"'").rstrip("/")
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        scheme = parsed.scheme.lower()
        host = parsed.netloc.lower()
        if scheme == "https" and host.endswith(":443"):
            host = host[:-4]
        elif scheme == "http" and host.endswith(":80"):
            host = host[:-3]
        return f"{scheme}://{host}"
    return cleaned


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

    # Unified single-container networking
    internal_api_port: int = Field(default=8000, ge=1, le=65535)
    app_public_url: str | None = None
    render_external_url: str | None = None
    render_external_hostname: str | None = None

    # Security & Auth
    session_secret: SecretStr = Field(default_factory=_generate_dev_session_secret)
    credentials_encryption_key: SecretStr = Field(default_factory=_generate_dev_fernet_key)
    session_cookie_name: str = "tj_session"
    session_ttl_hours: int = Field(default=168, ge=1, le=720)
    cookie_secure: bool | None = None
    auth_rate_limit_max_attempts: int = Field(default=10, ge=1, le=200)
    auth_rate_limit_window_seconds: int = Field(default=300, ge=10, le=3600)
    auth_ip_rate_limit_max_attempts: int | None = Field(default=None, ge=1, le=1000)
    heavy_rate_limit_max_attempts: int = Field(default=60, ge=1, le=2000)
    heavy_rate_limit_window_seconds: int = Field(default=60, ge=5, le=3600)
    allow_open_registration: bool = False
    allowed_origins: str | None = None

    # Optional first-run owner bootstrap
    bootstrap_owner_email: str | None = None
    bootstrap_owner_password: SecretStr | None = None
    bootstrap_owner_timezone: str = "UTC"
    bootstrap_owner_base_currency: str = "USD"
    bootstrap_owner_reset: bool = False

    # MongoDB
    mongodb_uri: SecretStr = Field(default=SecretStr("mongodb://localhost:27017"))
    mongodb_db_name: str = "trading_journal_dev"

    # Cloudinary media & backup storage (server-side only; never expose secrets to frontend)
    cloudinary_cloud_name: str | None = None
    cloudinary_api_key: SecretStr | None = None
    cloudinary_api_secret: SecretStr | None = None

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

    # Background scheduler & worker configuration (Phase 7 unified worker)
    worker_enabled: bool = True
    worker_schedule_cron: str = "0 2 * * *"
    worker_timezone: str = "UTC"
    worker_poll_interval_seconds: int = Field(default=60, ge=10, le=3600)
    worker_job_lease_seconds: int = Field(default=600, ge=60, le=3600)
    worker_max_retries: int = Field(default=3, ge=1, le=10)
    worker_retry_backoff_seconds: int = Field(default=300, ge=30, le=3600)
    worker_run_missed_on_startup: bool = True

    @field_validator("bootstrap_owner_password", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator(
        "log_format",
        "app_public_url",
        "render_external_url",
        "render_external_hostname",
        "cookie_secure",
        "allowed_origins",
        "bootstrap_owner_email",
        "cloudinary_cloud_name",
        "cloudinary_api_key",
        "cloudinary_api_secret",
        "exness_api_key",
        "exness_private_key",
        "gemini_api_key",
        "groq_api_key",
        "openrouter_api_key",
        mode="before",
    )
    @classmethod
    def _clean_optional_str(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        cleaned = value.strip()
        if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ('"', "'"):
            cleaned = cleaned[1:-1].strip()
        return cleaned or None

    @field_validator("bootstrap_owner_reset", mode="before")
    @classmethod
    def _empty_bool_to_false(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip().strip("\"'").strip()
            if not cleaned:
                return False
            return cleaned
        return value

    @field_validator(
        "credentials_encryption_key",
        "mongodb_db_name",
        "bootstrap_owner_timezone",
        "bootstrap_owner_base_currency",
        "worker_timezone",
        "worker_schedule_cron",
        "exness_access_point_url",
        mode="before",
    )
    @classmethod
    def _strip_surrounding_quotes(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        cleaned = value.strip()
        if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ('"', "'"):
            cleaned = cleaned[1:-1].strip()
        return cleaned

    @property
    def cors_origins(self) -> list[str]:
        origins: list[str] = []
        if self.allowed_origins is not None and self.allowed_origins.strip():
            for raw_item in self.allowed_origins.split(","):
                item = normalize_origin_url(raw_item)
                if item:
                    origins.append(item)

        render_host_url = (
            f"https://{self.render_external_hostname.strip()}"
            if not self.render_external_url and self.render_external_hostname
            else None
        )
        for url in (self.app_public_url, self.render_external_url, render_host_url):
            if url and url.strip():
                norm = normalize_origin_url(url)
                if norm:
                    origins.append(norm)

        if origins:
            return list(dict.fromkeys(origins))
        if self.app_env == "development":
            return ["http://localhost:3000"]
        return []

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

    @property
    def cloudinary_configured(self) -> bool:
        return bool(
            (self.cloudinary_cloud_name or "").strip()
            and self.cloudinary_api_key is not None
            and self.cloudinary_api_key.get_secret_value().strip()
            and self.cloudinary_api_secret is not None
            and self.cloudinary_api_secret.get_secret_value().strip()
        )

    @model_validator(mode="after")
    def validate_environment_guards(self) -> Settings:
        # Allow dev-placeholder in local development without breaking fresh .env copies,
        # while enforcing valid Fernet keys in staging/production and explicit keys.
        session_val = self.session_secret.get_secret_value().strip()
        if self.app_env == "development" and (
            not session_val or "replace-with" in session_val or "dev-only" in session_val
        ):
            self.session_secret = _generate_dev_session_secret()

        enc_key = self.credentials_encryption_key.get_secret_value().strip()
        if self.app_env == "development" and (not enc_key or enc_key.startswith("replace-with")):
            self.credentials_encryption_key = _generate_dev_fernet_key()
            enc_key = self.credentials_encryption_key.get_secret_value()

        parsed_keys = parse_fernet_keys(enc_key)
        primary_enc_key = parsed_keys[0]

        mongo_uri_val = self.mongodb_uri.get_secret_value().strip()
        if not mongo_uri_val or any(m in mongo_uri_val for m in _MONGODB_PLACEHOLDER_MARKERS):
            raise ValueError("MONGODB_URI must be set to a valid MongoDB connection string")
        if not (
            mongo_uri_val.startswith("mongodb://") or mongo_uri_val.startswith("mongodb+srv://")
        ):
            raise ValueError("MONGODB_URI must start with mongodb:// or mongodb+srv://")
        if not self.mongodb_db_name.strip():
            raise ValueError("MONGODB_DB_NAME must not be empty")

        try:
            ZoneInfo(self.worker_timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(
                f"WORKER_TIMEZONE must be a valid IANA timezone: {self.worker_timezone}"
            ) from exc

        try:
            CronSchedule.parse(self.worker_schedule_cron)
        except ValueError as exc:
            raise ValueError(f"WORKER_SCHEDULE_CRON is invalid: {exc}") from exc

        cld_parts = [
            bool((self.cloudinary_cloud_name or "").strip()),
            bool(
                self.cloudinary_api_key is not None
                and self.cloudinary_api_key.get_secret_value().strip()
            ),
            bool(
                self.cloudinary_api_secret is not None
                and self.cloudinary_api_secret.get_secret_value().strip()
            ),
        ]
        if any(cld_parts) and not all(cld_parts):
            raise ValueError(
                "Partial Cloudinary configuration: CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, "
                "and CLOUDINARY_API_SECRET must all be set together"
            )

        has_exn_key = bool(
            self.exness_api_key is not None and self.exness_api_key.get_secret_value().strip()
        )
        has_exn_priv = bool(
            self.exness_private_key is not None
            and self.exness_private_key.get_secret_value().strip()
        )
        if has_exn_key != has_exn_priv:
            raise ValueError(
                "EXNESS_API_KEY and EXNESS_PRIVATE_KEY must both be provided together"
            )

        has_boot_email = bool((self.bootstrap_owner_email or "").strip())
        has_boot_pass = bool(
            self.bootstrap_owner_password is not None
            and self.bootstrap_owner_password.get_secret_value()
        )
        if has_boot_email != has_boot_pass:
            raise ValueError(
                "BOOTSTRAP_OWNER_EMAIL and BOOTSTRAP_OWNER_PASSWORD must both be provided together"
            )
        if (
            self.bootstrap_owner_password is not None
            and self.bootstrap_owner_password.get_secret_value()
            and len(self.bootstrap_owner_password.get_secret_value()) < 10
        ):
            raise ValueError("BOOTSTRAP_OWNER_PASSWORD must be at least 10 characters")

        for url_label, raw_url in (
            ("APP_PUBLIC_URL", self.app_public_url),
            ("RENDER_EXTERNAL_URL", self.render_external_url),
        ):
            if raw_url and raw_url.strip():
                cleaned = raw_url.strip()
                if "*" in cleaned or not (
                    cleaned.startswith("http://") or cleaned.startswith("https://")
                ):
                    raise ValueError(
                        f"{url_label} must be a valid http:// or https:// origin without wildcards"
                    )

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
            if _is_insecure_dev_fernet_key(primary_enc_key):
                raise ValueError(
                    "CREDENTIALS_ENCRYPTION_KEY must not use dev placeholder in staging/production"
                )
            if "*" in self.cors_origins:
                raise ValueError(
                    "ALLOWED_ORIGINS cannot include wildcard '*' in staging/production"
                )
            if not self.cors_origins:
                raise ValueError(
                    "ALLOWED_ORIGINS (or APP_PUBLIC_URL / RENDER_EXTERNAL_URL) must define "
                    "at least one origin in staging/production"
                )
            for origin in self.cors_origins:
                if "*" in origin:
                    raise ValueError(
                        "ALLOWED_ORIGINS cannot include wildcard '*' in staging/production"
                    )
                parsed_origin = urlparse(origin)
                if parsed_origin.scheme not in ("http", "https") or not parsed_origin.netloc:
                    raise ValueError(
                        f"Invalid origin in ALLOWED_ORIGINS / public URL: {origin!r}"
                    )

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
