from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app.core.config import Settings
from app.core.decimal_utils import to_decimal128
from app.core.security import (
    dummy_verify_password,
    generate_session_token,
    hash_password,
    hash_session_token,
    verify_password,
)
from app.models.auth import LoginRequest, RegisterRequest, SetupOwnerRequest
from app.models.user import UserPreferences, UserPublic, UserUpdateRequest
from app.services.audit_service import record_audit_event


class AuthError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def validate_timezone_name(tz_name: str) -> str:
    try:
        ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise AuthError(f"Unsupported timezone: {tz_name}", status_code=422) from exc
    return tz_name


def user_doc_to_public(doc: dict[str, Any]) -> UserPublic:
    prefs = doc.get("preferences") or {}
    return UserPublic(
        id=str(doc["_id"]),
        email=doc["email"],
        display_name=doc["display_name"],
        role=doc.get("role", "owner"),
        timezone=doc.get("timezone", "UTC"),
        base_currency=doc.get("base_currency", "USD"),
        preferences=UserPreferences(
            theme=prefs.get("theme", "dark"),
            default_risk_percent=prefs.get("default_risk_percent", "1.0"),
        ),
        created_at=doc["created_at"],
        last_login_at=doc.get("last_login_at"),
    )


async def get_auth_status(db: Any, settings: Settings) -> tuple[bool, bool]:
    user_count = await db["users"].count_documents({})
    return user_count == 0, settings.allow_open_registration


async def create_session(
    db: Any,
    settings: Settings,
    *,
    user_id: ObjectId,
    user_agent: str | None,
    ip_hash: str | None,
) -> str:
    raw_token = generate_session_token()
    token_hash = hash_session_token(raw_token, settings.session_secret.get_secret_value())
    now = datetime.now(UTC)
    expires_at = now + timedelta(hours=settings.session_ttl_hours)

    await db["auth_sessions"].insert_one(
        {
            "user_id": user_id,
            "token_hash": token_hash,
            "user_agent": (user_agent or "")[:200],
            "ip_hash": ip_hash,
            "created_at": now,
            "last_seen_at": now,
            "expires_at": expires_at,
        }
    )
    return raw_token


async def setup_owner(
    db: Any,
    settings: Settings,
    payload: SetupOwnerRequest,
    *,
    request_id: str | None,
    ip_hash: str | None,
    user_agent: str | None,
) -> tuple[UserPublic, str]:
    existing_count = await db["users"].count_documents({})
    if existing_count > 0:
        raise AuthError("Initial owner setup has already been completed", status_code=409)

    tz = validate_timezone_name(payload.timezone)
    now = datetime.now(UTC)
    user_doc = {
        "email": payload.email.strip().lower(),
        "display_name": payload.display_name.strip(),
        "password_hash": hash_password(payload.password),
        "role": "owner",
        "is_active": True,
        "timezone": tz,
        "base_currency": payload.base_currency,
        "preferences": {
            "theme": "dark",
            "default_risk_percent": to_decimal128("1.0"),
        },
        "created_at": now,
        "updated_at": now,
        "last_login_at": now,
    }
    try:
        result = await db["users"].insert_one(user_doc)
    except DuplicateKeyError as exc:
        raise AuthError("Initial owner setup has already been completed", status_code=409) from exc

    # Guard against concurrent first-user race without multi-doc transactions.
    if await db["users"].count_documents({}) > 1 and not settings.allow_open_registration:
        all_users = await db["users"].find({}).sort("created_at", 1).to_list(length=2)
        if all_users and all_users[0]["_id"] != result.inserted_id:
            await db["users"].delete_one({"_id": result.inserted_id})
            raise AuthError("Initial owner setup has already been completed", status_code=409)

    user_doc["_id"] = result.inserted_id
    token = await create_session(
        db,
        settings,
        user_id=result.inserted_id,
        user_agent=user_agent,
        ip_hash=ip_hash,
    )
    await record_audit_event(
        db,
        user_id=result.inserted_id,
        action="auth.setup_owner",
        resource_type="user",
        resource_id=str(result.inserted_id),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"timezone": tz, "base_currency": payload.base_currency},
    )
    return user_doc_to_public(user_doc), token


async def register_member(
    db: Any,
    settings: Settings,
    payload: RegisterRequest,
    *,
    request_id: str | None,
    ip_hash: str | None,
    user_agent: str | None,
) -> tuple[UserPublic, str]:
    if not settings.allow_open_registration:
        raise AuthError("Open registration is disabled for this private journal", status_code=403)

    if await db["users"].count_documents({}) == 0:
        raise AuthError("Complete owner setup before registering additional users", status_code=409)

    tz = validate_timezone_name(payload.timezone)
    now = datetime.now(UTC)
    user_doc = {
        "email": payload.email.strip().lower(),
        "display_name": payload.display_name.strip(),
        "password_hash": hash_password(payload.password),
        "role": "member",
        "is_active": True,
        "timezone": tz,
        "base_currency": payload.base_currency,
        "preferences": {
            "theme": "dark",
            "default_risk_percent": to_decimal128("1.0"),
        },
        "created_at": now,
        "updated_at": now,
        "last_login_at": now,
    }
    try:
        result = await db["users"].insert_one(user_doc)
    except DuplicateKeyError as exc:
        raise AuthError("An account with this email already exists", status_code=409) from exc

    user_doc["_id"] = result.inserted_id
    token = await create_session(
        db,
        settings,
        user_id=result.inserted_id,
        user_agent=user_agent,
        ip_hash=ip_hash,
    )
    await record_audit_event(
        db,
        user_id=result.inserted_id,
        action="auth.register",
        resource_type="user",
        resource_id=str(result.inserted_id),
        request_id=request_id,
        ip_hash=ip_hash,
    )
    return user_doc_to_public(user_doc), token


async def login_user(
    db: Any,
    settings: Settings,
    payload: LoginRequest,
    *,
    request_id: str | None,
    ip_hash: str | None,
    user_agent: str | None,
) -> tuple[UserPublic, str]:
    email = payload.email.strip().lower()
    user_doc = await db["users"].find_one({"email": email})
    if user_doc is None:
        dummy_verify_password(payload.password)
        await record_audit_event(
            db,
            user_id=None,
            action="auth.login_failed",
            resource_type="session",
            request_id=request_id,
            ip_hash=ip_hash,
            metadata={"reason": "invalid_credentials"},
        )
        raise AuthError("Invalid email or password", status_code=401)

    if not user_doc.get("is_active", True):
        await record_audit_event(
            db,
            user_id=user_doc["_id"],
            action="auth.login_blocked",
            resource_type="session",
            request_id=request_id,
            ip_hash=ip_hash,
            metadata={"reason": "inactive_user"},
        )
        raise AuthError("Account is disabled", status_code=403)

    if not verify_password(user_doc["password_hash"], payload.password):
        await record_audit_event(
            db,
            user_id=user_doc["_id"],
            action="auth.login_failed",
            resource_type="session",
            request_id=request_id,
            ip_hash=ip_hash,
            metadata={"reason": "invalid_credentials"},
        )
        raise AuthError("Invalid email or password", status_code=401)

    now = datetime.now(UTC)
    await db["users"].update_one(
        {"_id": user_doc["_id"]},
        {"$set": {"last_login_at": now, "updated_at": now}},
    )
    user_doc["last_login_at"] = now

    token = await create_session(
        db,
        settings,
        user_id=user_doc["_id"],
        user_agent=user_agent,
        ip_hash=ip_hash,
    )
    await record_audit_event(
        db,
        user_id=user_doc["_id"],
        action="auth.login_succeeded",
        resource_type="session",
        request_id=request_id,
        ip_hash=ip_hash,
    )
    return user_doc_to_public(user_doc), token


async def resolve_user_by_session_token(
    db: Any,
    settings: Settings,
    raw_token: str,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    token_hash = hash_session_token(raw_token, settings.session_secret.get_secret_value())
    session_doc = await db["auth_sessions"].find_one({"token_hash": token_hash})
    if session_doc is None:
        return None

    now = datetime.now(UTC)
    expires_at = session_doc["expires_at"]
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= now:
        await db["auth_sessions"].delete_one({"_id": session_doc["_id"]})
        return None

    user_doc = await db["users"].find_one({"_id": session_doc["user_id"], "is_active": True})
    if user_doc is None:
        return None

    return user_doc, session_doc


async def revoke_session(
    db: Any,
    settings: Settings,
    raw_token: str,
    *,
    user_id: ObjectId,
    request_id: str | None,
    ip_hash: str | None,
) -> None:
    token_hash = hash_session_token(raw_token, settings.session_secret.get_secret_value())
    await db["auth_sessions"].delete_one({"token_hash": token_hash})
    await record_audit_event(
        db,
        user_id=user_id,
        action="auth.logout",
        resource_type="session",
        request_id=request_id,
        ip_hash=ip_hash,
    )


async def update_user_profile(
    db: Any,
    *,
    user_doc: dict[str, Any],
    payload: UserUpdateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> UserPublic:
    updates: dict[str, Any] = {}
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}

    if payload.display_name is not None:
        cleaned = payload.display_name.strip()
        if cleaned != user_doc.get("display_name"):
            before["display_name"] = user_doc.get("display_name")
            after["display_name"] = cleaned
            updates["display_name"] = cleaned

    if payload.timezone is not None:
        tz = validate_timezone_name(payload.timezone)
        if tz != user_doc.get("timezone"):
            before["timezone"] = user_doc.get("timezone")
            after["timezone"] = tz
            updates["timezone"] = tz

    if payload.base_currency is not None and payload.base_currency != user_doc.get("base_currency"):
        before["base_currency"] = user_doc.get("base_currency")
        after["base_currency"] = payload.base_currency
        updates["base_currency"] = payload.base_currency

    if payload.preferences is not None:
        pref_dict = {
            "theme": payload.preferences.theme,
            "default_risk_percent": to_decimal128(payload.preferences.default_risk_percent),
        }
        prev_prefs = user_doc.get("preferences") or {}
        before["preferences"] = {
            "theme": prev_prefs.get("theme", "dark"),
            "default_risk_percent": str(prev_prefs.get("default_risk_percent", "1.0")),
        }
        after["preferences"] = {
            "theme": payload.preferences.theme,
            "default_risk_percent": str(payload.preferences.default_risk_percent),
        }
        updates["preferences"] = pref_dict

    if not updates:
        return user_doc_to_public(user_doc)

    updates["updated_at"] = datetime.now(UTC)
    await db["users"].update_one({"_id": user_doc["_id"]}, {"$set": updates})
    updated = await db["users"].find_one({"_id": user_doc["_id"]})
    if updated is None:
        raise AuthError("User not found", status_code=404)

    await record_audit_event(
        db,
        user_id=user_doc["_id"],
        action="user.preferences_updated",
        resource_type="user",
        resource_id=str(user_doc["_id"]),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"before": before, "after": after},
    )
    return user_doc_to_public(updated)
