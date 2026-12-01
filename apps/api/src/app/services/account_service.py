from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app.core.decimal_utils import to_decimal128
from app.models.account import (
    AccountCreateRequest,
    AccountPublic,
    AccountUpdateRequest,
)
from app.services.audit_service import record_audit_event


class DomainError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def parse_oid(raw_id: str, label: str = "id") -> ObjectId:
    try:
        return ObjectId(raw_id)
    except Exception as exc:
        raise DomainError(f"Invalid {label}", status_code=400) from exc


def validate_tz(tz_name: str) -> str:
    try:
        ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise DomainError(f"Unsupported timezone: {tz_name}", status_code=422) from exc
    return tz_name


def account_doc_to_public(doc: dict[str, Any]) -> AccountPublic:
    return AccountPublic(
        id=str(doc["_id"]),
        user_id=str(doc["user_id"]),
        account_name=doc["account_name"],
        broker=doc["broker"],
        account_type=doc["account_type"],
        account_currency=doc["account_currency"],
        timezone=doc["timezone"],
        starting_balance=doc["starting_balance"],
        accounting_mode=doc["accounting_mode"],
        cost_basis_method=doc["cost_basis_method"],
        external_account_id=doc.get("external_account_id"),
        status=doc["status"],
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


async def list_accounts(db: Any, *, user_id: ObjectId) -> list[AccountPublic]:
    docs = (
        await db["broker_accounts"]
        .find({"user_id": user_id})
        .sort("created_at", -1)
        .to_list(length=200)
    )
    return [account_doc_to_public(d) for d in docs]


async def get_user_account(
    db: Any,
    *,
    user_id: ObjectId,
    account_id: str,
) -> dict[str, Any]:
    oid = parse_oid(account_id, "account_id")
    doc = await db["broker_accounts"].find_one({"_id": oid, "user_id": user_id})
    if doc is None:
        raise DomainError("Trading account not found", status_code=404)
    return dict(doc)


async def create_account(
    db: Any,
    *,
    user_id: ObjectId,
    payload: AccountCreateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> AccountPublic:
    tz = validate_tz(payload.timezone)
    # Approved Decision #2: Default new manual accounts to Hedging.
    mode = payload.accounting_mode or "hedging"
    now = datetime.now(UTC)

    doc: dict[str, Any] = {
        "user_id": user_id,
        "account_name": payload.account_name.strip(),
        "broker": payload.broker.strip().lower(),
        "account_type": payload.account_type,
        "account_currency": payload.account_currency,
        "timezone": tz,
        "starting_balance": to_decimal128(payload.starting_balance),
        "accounting_mode": mode,
        "cost_basis_method": payload.cost_basis_method,
        "external_account_id": (
            payload.external_account_id.strip() if payload.external_account_id else None
        ),
        "status": "active",
        "created_at": now,
        "updated_at": now,
    }
    try:
        res = await db["broker_accounts"].insert_one(doc)
    except DuplicateKeyError as exc:
        raise DomainError("Duplicate external account ID for this broker", status_code=409) from exc

    doc["_id"] = res.inserted_id
    await record_audit_event(
        db,
        user_id=user_id,
        action="account.created",
        resource_type="broker_account",
        resource_id=str(res.inserted_id),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={
            "broker": doc["broker"],
            "accounting_mode": mode,
            "cost_basis_method": payload.cost_basis_method,
        },
    )
    return account_doc_to_public(doc)


async def update_account(
    db: Any,
    *,
    user_id: ObjectId,
    account_id: str,
    payload: AccountUpdateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> AccountPublic:
    existing = await get_user_account(db, user_id=user_id, account_id=account_id)
    updates: dict[str, Any] = {}
    if payload.account_name is not None:
        updates["account_name"] = payload.account_name.strip()
    if payload.timezone is not None:
        updates["timezone"] = validate_tz(payload.timezone)
    if payload.starting_balance is not None:
        updates["starting_balance"] = to_decimal128(payload.starting_balance)
    if payload.accounting_mode is not None:
        updates["accounting_mode"] = payload.accounting_mode
    if payload.cost_basis_method is not None:
        updates["cost_basis_method"] = payload.cost_basis_method
    if payload.status is not None:
        updates["status"] = payload.status

    if not updates:
        return account_doc_to_public(existing)

    updates["updated_at"] = datetime.now(UTC)
    await db["broker_accounts"].update_one(
        {"_id": existing["_id"], "user_id": user_id},
        {"$set": updates},
    )
    updated = await get_user_account(db, user_id=user_id, account_id=account_id)
    await record_audit_event(
        db,
        user_id=user_id,
        action="account.updated",
        resource_type="broker_account",
        resource_id=account_id,
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"updated_fields": sorted(updates.keys())},
    )
    return account_doc_to_public(updated)
