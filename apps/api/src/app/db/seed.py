from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import structlog

from app.core.config import Settings
from app.core.security import hash_password

logger = structlog.get_logger(__name__)


async def bootstrap_owner_from_env(db: Any, settings: Settings) -> bool:
    """Optionally bootstrap (or reset if BOOTSTRAP_OWNER_RESET=true) the initial owner user."""
    if (
        not settings.bootstrap_owner_email
        or not settings.bootstrap_owner_email.strip()
        or settings.bootstrap_owner_password is None
        or not settings.bootstrap_owner_password.get_secret_value()
    ):
        return False

    try:
        ZoneInfo(settings.bootstrap_owner_timezone)
    except Exception:
        logger.warning("Invalid BOOTSTRAP_OWNER_TIMEZONE; falling back to UTC")
        tz = "UTC"
    else:
        tz = settings.bootstrap_owner_timezone

    target_email = settings.bootstrap_owner_email.strip().lower()
    target_ccy = settings.bootstrap_owner_base_currency.strip().upper()[:3] or "USD"
    password_hash = hash_password(settings.bootstrap_owner_password.get_secret_value())
    now = datetime.now(UTC)

    user_count = await db["users"].count_documents({})
    if user_count > 0:
        if not settings.bootstrap_owner_reset:
            return False
        existing_owner = await db["users"].find_one({"role": "owner"})
        if existing_owner is None:
            existing_owner = await db["users"].find_one({})
        if existing_owner is None:
            return False
        await db["users"].update_one(
            {"_id": existing_owner["_id"]},
            {
                "$set": {
                    "email": target_email,
                    "password_hash": password_hash,
                    "role": "owner",
                    "is_active": True,
                    "timezone": tz,
                    "base_currency": target_ccy,
                    "updated_at": now,
                }
            },
        )
        existing_sessions = (
            await db["auth_sessions"]
            .find({"user_id": existing_owner["_id"]})
            .to_list(length=500)
        )
        for sess in existing_sessions:
            await db["auth_sessions"].delete_one({"_id": sess["_id"]})
        logger.warning(
            "Reset owner credentials and revoked existing sessions via BOOTSTRAP_OWNER_RESET",
            email=target_email,
        )
        return True

    doc = {
        "email": target_email,
        "display_name": "Owner",
        "password_hash": password_hash,
        "role": "owner",
        "is_active": True,
        "timezone": tz,
        "base_currency": target_ccy,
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
