from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import structlog

from app.core.config import Settings
from app.core.security import hash_password

logger = structlog.get_logger(__name__)


async def bootstrap_owner_from_env(db: Any, settings: Settings) -> bool:
    """Optionally bootstrap the initial owner user from env vars when DB has zero users."""
    if (
        not settings.bootstrap_owner_email
        or not settings.bootstrap_owner_email.strip()
        or settings.bootstrap_owner_password is None
        or not settings.bootstrap_owner_password.get_secret_value()
    ):
        return False

    user_count = await db["users"].count_documents({})
    if user_count > 0:
        return False

    try:
        ZoneInfo(settings.bootstrap_owner_timezone)
    except Exception:
        logger.warning("Invalid BOOTSTRAP_OWNER_TIMEZONE; falling back to UTC")
        tz = "UTC"
    else:
        tz = settings.bootstrap_owner_timezone

    now = datetime.now(UTC)
    doc = {
        "email": settings.bootstrap_owner_email.strip().lower(),
        "display_name": "Owner",
        "password_hash": hash_password(settings.bootstrap_owner_password.get_secret_value()),
        "role": "owner",
        "is_active": True,
        "timezone": tz,
        "base_currency": settings.bootstrap_owner_base_currency.strip().upper()[:3] or "USD",
        "preferences": {
            "theme": "dark",
            "default_risk_percent": "1.0",
        },
        "created_at": now,
        "updated_at": now,
        "last_login_at": None,
    }
    await db["users"].insert_one(doc)
    logger.info("Bootstrapped initial owner user from environment", email=doc["email"])
    return True
