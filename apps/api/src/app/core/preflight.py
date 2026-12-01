from __future__ import annotations

import os
import sys

import structlog

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging

logger = structlog.get_logger(__name__)


def validate_runtime_environment() -> Settings:
    """Validate centralized container environment variables without leaking secrets."""
    settings = get_settings()
    if settings.app_env in ("staging", "production"):
        required_env = ("MONGODB_URI", "SESSION_SECRET", "CREDENTIALS_ENCRYPTION_KEY")
        missing = [name for name in required_env if not os.environ.get(name, "").strip()]
        if missing:
            raise ValueError(
                f"Missing required {settings.app_env} environment variable(s): {', '.join(missing)}"
            )
    return settings


def main() -> int:
    try:
        settings = validate_runtime_environment()
    except Exception as exc:
        print(f"STARTUP CONFIGURATION ERROR: {exc}", file=sys.stderr)
        return 1

    configure_logging(settings)
    logger.info(
        "Environment preflight check passed",
        app_env=settings.app_env,
        internal_api_port=settings.internal_api_port,
        public_port=os.environ.get("PORT", "3000"),
        cors_origins=settings.cors_origins,
        mongodb_db_name=settings.mongodb_db_name,
        cloudinary_configured=settings.cloudinary_configured,
        worker_enabled=settings.worker_enabled,
        worker_schedule_cron=settings.worker_schedule_cron,
        worker_timezone=settings.worker_timezone,
        worker_run_missed_on_startup=settings.worker_run_missed_on_startup,
        bootstrap_owner_configured=bool(settings.bootstrap_owner_email),
        gemini_configured=bool(
            settings.gemini_api_key and settings.gemini_api_key.get_secret_value().strip()
        ),
        groq_configured=bool(
            settings.groq_api_key and settings.groq_api_key.get_secret_value().strip()
        ),
        openrouter_configured=bool(
            settings.openrouter_api_key
            and settings.openrouter_api_key.get_secret_value().strip()
        ),
        exness_env_configured=bool(
            settings.exness_api_key and settings.exness_api_key.get_secret_value().strip()
        ),
    )
    if not settings.cloudinary_configured:
        logger.warning(
            "Cloudinary credentials are not configured; screenshot uploads and "
            "cloud backups will remain unavailable until CLOUDINARY_* variables are set"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
