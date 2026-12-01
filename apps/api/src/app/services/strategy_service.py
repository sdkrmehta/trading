from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from bson import ObjectId

from app.models.strategy import (
    ChecklistItemDef,
    StrategyCreateRequest,
    StrategyPublic,
    StrategyUpdateRequest,
)
from app.services.account_service import DomainError, parse_oid
from app.services.audit_service import record_audit_event


def strategy_doc_to_public(doc: dict[str, Any]) -> StrategyPublic:
    return StrategyPublic(
        id=str(doc["_id"]),
        user_id=str(doc["user_id"]),
        strategy_key=doc["strategy_key"],
        version=doc["version"],
        is_active=doc["is_active"],
        name=doc["name"],
        description=doc.get("description", ""),
        entry_rules=list(doc.get("entry_rules", [])),
        exit_rules=list(doc.get("exit_rules", [])),
        invalidation_rules=list(doc.get("invalidation_rules", [])),
        checklist_items=[ChecklistItemDef(**c) for c in doc.get("checklist_items", [])],
        preferred_market_conditions=list(doc.get("preferred_market_conditions", [])),
        preferred_timeframes=list(doc.get("preferred_timeframes", [])),
        created_at=doc["created_at"],
    )


async def list_strategies(
    db: Any,
    *,
    user_id: ObjectId,
    include_history: bool = False,
) -> list[StrategyPublic]:
    query: dict[str, Any] = {"user_id": user_id}
    if not include_history:
        query["is_active"] = True
    docs = await db["strategies"].find(query).sort("created_at", -1).to_list(length=200)
    return [strategy_doc_to_public(d) for d in docs]


async def get_user_strategy(
    db: Any,
    *,
    user_id: ObjectId,
    strategy_id: str,
) -> dict[str, Any]:
    oid = parse_oid(strategy_id, "strategy_id")
    doc = await db["strategies"].find_one({"_id": oid, "user_id": user_id})
    if doc is None:
        raise DomainError("Strategy playbook not found", status_code=404)
    return dict(doc)


async def create_strategy(
    db: Any,
    *,
    user_id: ObjectId,
    payload: StrategyCreateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> StrategyPublic:
    now = datetime.now(UTC)
    doc = {
        "user_id": user_id,
        "strategy_key": str(ObjectId()),
        "version": 1,
        "is_active": True,
        "name": payload.name.strip(),
        "description": payload.description.strip(),
        "entry_rules": [r.strip() for r in payload.entry_rules if r.strip()],
        "exit_rules": [r.strip() for r in payload.exit_rules if r.strip()],
        "invalidation_rules": [r.strip() for r in payload.invalidation_rules if r.strip()],
        "checklist_items": [item.model_dump() for item in payload.checklist_items],
        "preferred_market_conditions": [
            m.strip() for m in payload.preferred_market_conditions if m.strip()
        ],
        "preferred_timeframes": [t.strip() for t in payload.preferred_timeframes if t.strip()],
        "created_at": now,
    }
    res = await db["strategies"].insert_one(doc)
    doc["_id"] = res.inserted_id
    await record_audit_event(
        db,
        user_id=user_id,
        action="strategy.created",
        resource_type="strategy",
        resource_id=str(res.inserted_id),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"name": doc["name"], "version": 1},
    )
    return strategy_doc_to_public(doc)


async def create_new_strategy_version(
    db: Any,
    *,
    user_id: ObjectId,
    strategy_id: str,
    payload: StrategyUpdateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> StrategyPublic:
    """Create an immutable new playbook version so prior trades retain historical rule snapshots."""
    current = await get_user_strategy(db, user_id=user_id, strategy_id=strategy_id)
    now = datetime.now(UTC)

    if payload.is_active is False and all(
        v is None
        for v in (
            payload.name,
            payload.description,
            payload.entry_rules,
            payload.exit_rules,
            payload.invalidation_rules,
            payload.checklist_items,
            payload.preferred_market_conditions,
            payload.preferred_timeframes,
        )
    ):
        await db["strategies"].update_one(
            {"_id": current["_id"], "user_id": user_id},
            {"$set": {"is_active": False}},
        )
        updated = await get_user_strategy(db, user_id=user_id, strategy_id=strategy_id)
        return strategy_doc_to_public(updated)

    await db["strategies"].update_one(
        {"_id": current["_id"], "user_id": user_id},
        {"$set": {"is_active": False}},
    )

    next_version = int(current["version"]) + 1
    new_doc = {
        "user_id": user_id,
        "strategy_key": current["strategy_key"],
        "version": next_version,
        "is_active": payload.is_active if payload.is_active is not None else True,
        "name": payload.name.strip() if payload.name is not None else current["name"],
        "description": (
            payload.description.strip()
            if payload.description is not None
            else current.get("description", "")
        ),
        "entry_rules": (
            [r.strip() for r in payload.entry_rules if r.strip()]
            if payload.entry_rules is not None
            else list(current.get("entry_rules", []))
        ),
        "exit_rules": (
            [r.strip() for r in payload.exit_rules if r.strip()]
            if payload.exit_rules is not None
            else list(current.get("exit_rules", []))
        ),
        "invalidation_rules": (
            [r.strip() for r in payload.invalidation_rules if r.strip()]
            if payload.invalidation_rules is not None
            else list(current.get("invalidation_rules", []))
        ),
        "checklist_items": (
            [item.model_dump() for item in payload.checklist_items]
            if payload.checklist_items is not None
            else list(current.get("checklist_items", []))
        ),
        "preferred_market_conditions": (
            [m.strip() for m in payload.preferred_market_conditions if m.strip()]
            if payload.preferred_market_conditions is not None
            else list(current.get("preferred_market_conditions", []))
        ),
        "preferred_timeframes": (
            [t.strip() for t in payload.preferred_timeframes if t.strip()]
            if payload.preferred_timeframes is not None
            else list(current.get("preferred_timeframes", []))
        ),
        "created_at": now,
    }
    res = await db["strategies"].insert_one(new_doc)
    new_doc["_id"] = res.inserted_id
    await record_audit_event(
        db,
        user_id=user_id,
        action="strategy.version_created",
        resource_type="strategy",
        resource_id=str(res.inserted_id),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"strategy_key": current["strategy_key"], "version": next_version},
    )
    return strategy_doc_to_public(new_doc)
