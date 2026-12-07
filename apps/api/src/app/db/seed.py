from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import structlog

from app.core.config import Settings
from app.core.security import hash_password, verify_password
from app.services.audit_service import record_audit_event

logger = structlog.get_logger(__name__)


async def _revoke_user_sessions(db: Any, user_id: Any) -> int:
    existing_sessions = await db["auth_sessions"].find({"user_id": user_id}).to_list(length=500)
    for sess in existing_sessions:
        await db["auth_sessions"].delete_one({"_id": sess["_id"]})
    return len(existing_sessions)


async def bootstrap_owner_from_env(db: Any, settings: Settings) -> bool:
    """Create initial owner or sync BOOTSTRAP_OWNER_PASSWORD for matching owner on startup."""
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
    raw_password = settings.bootstrap_owner_password.get_secret_value()
    now = datetime.now(UTC)

    user_count = await db["users"].count_documents({})
    if user_count > 0:
        if settings.bootstrap_owner_reset:
            existing_owner = await db["users"].find_one({"role": "owner"})
            if existing_owner is None:
                existing_owner = await db["users"].find_one({})
            if existing_owner is None:
                return False
            password_hash = hash_password(raw_password)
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
            await _revoke_user_sessions(db, existing_owner["_id"])
            await record_audit_event(
                db,
                user_id=existing_owner["_id"],
                action="auth.bootstrap_owner_reset",
                resource_type="user",
                resource_id=str(existing_owner["_id"]),
                metadata={"email": target_email},
            )
            logger.warning(
                "Reset owner credentials and revoked existing sessions via BOOTSTRAP_OWNER_RESET",
                email=target_email,
            )
            return True

        matching_owner = await db["users"].find_one({"email": target_email, "role": "owner"})
        if matching_owner is None:
            logger.info(
                "Skipping BOOTSTRAP_OWNER_* sync because no owner matches BOOTSTRAP_OWNER_EMAIL "
                "and BOOTSTRAP_OWNER_RESET is false",
                email=target_email,
            )
            return False

        if verify_password(matching_owner["password_hash"], raw_password):
            return False

        password_hash = hash_password(raw_password)
        await db["users"].update_one(
            {"_id": matching_owner["_id"]},
            {
                "$set": {
                    "password_hash": password_hash,
                    "is_active": True,
                    "updated_at": now,
                }
            },
        )
        await _revoke_user_sessions(db, matching_owner["_id"])
        await record_audit_event(
            db,
            user_id=matching_owner["_id"],
            action="auth.bootstrap_password_synced",
            resource_type="user",
            resource_id=str(matching_owner["_id"]),
            metadata={"email": target_email},
        )
        logger.warning(
            "Updated owner password from BOOTSTRAP_OWNER_PASSWORD and revoked existing sessions",
            email=target_email,
        )
        return True

    password_hash = hash_password(raw_password)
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
