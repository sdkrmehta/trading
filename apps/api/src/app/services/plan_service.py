from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from bson import ObjectId

from app.core.decimal_utils import to_decimal, to_decimal128
from app.models.plan import (
    ChecklistResponseItem,
    TradePlanCreateRequest,
    TradePlanPublic,
    TradePlanUpdateRequest,
)
from app.services.account_service import DomainError, get_user_account, parse_oid
from app.services.audit_service import record_audit_event
from app.services.instrument_service import get_instrument_for_user
from app.services.ledger_engine import compute_expected_r
from app.services.strategy_service import get_user_strategy


def plan_doc_to_public(doc: dict[str, Any]) -> TradePlanPublic:
    return TradePlanPublic(
        id=str(doc["_id"]),
        user_id=str(doc["user_id"]),
        account_id=str(doc["account_id"]),
        instrument_id=str(doc["instrument_id"]),
        symbol=doc["symbol"],
        strategy_id=str(doc["strategy_id"]) if doc.get("strategy_id") is not None else None,
        strategy_version=doc.get("strategy_version"),
        trade_id=str(doc["trade_id"]) if doc.get("trade_id") is not None else None,
        side=doc["side"],
        thesis=doc["thesis"],
        market_context=doc.get("market_context", ""),
        setup=doc.get("setup", ""),
        entry_trigger=doc.get("entry_trigger", ""),
        invalidation=doc.get("invalidation", ""),
        skip_criteria=doc.get("skip_criteria", ""),
        planned_entry=doc.get("planned_entry"),
        planned_stop=doc.get("planned_stop"),
        planned_target=doc.get("planned_target"),
        planned_risk_amount=doc.get("planned_risk_amount"),
        planned_size=doc.get("planned_size"),
        expected_r=doc.get("expected_r"),
        checklist_responses=[
            ChecklistResponseItem(**item) for item in doc.get("checklist_responses", [])
        ],
        status=doc["status"],
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


async def list_plans(
    db: Any,
    *,
    user_id: ObjectId,
    status_filter: str | None = None,
) -> list[TradePlanPublic]:
    query: dict[str, Any] = {"user_id": user_id}
    if status_filter:
        query["status"] = status_filter
    docs = await db["trade_plans"].find(query).sort("created_at", -1).to_list(length=200)
    return [plan_doc_to_public(d) for d in docs]


async def get_user_plan(db: Any, *, user_id: ObjectId, plan_id: str) -> dict[str, Any]:
    oid = parse_oid(plan_id, "plan_id")
    doc = await db["trade_plans"].find_one({"_id": oid, "user_id": user_id})
    if doc is None:
        raise DomainError("Trade plan not found", status_code=404)
    return dict(doc)


async def create_plan(
    db: Any,
    *,
    user_id: ObjectId,
    payload: TradePlanCreateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> TradePlanPublic:
    account = await get_user_account(db, user_id=user_id, account_id=payload.account_id)
    instrument = await get_instrument_for_user(
        db, user_id=user_id, instrument_id=payload.instrument_id
    )

    strategy_oid: ObjectId | None = None
    strategy_version: int | None = None
    if payload.strategy_id:
        strat = await get_user_strategy(db, user_id=user_id, strategy_id=payload.strategy_id)
        strategy_oid = strat["_id"]
        strategy_version = int(strat["version"])

    expected_r = compute_expected_r(
        side=payload.side,
        planned_entry=payload.planned_entry,
        planned_stop=payload.planned_stop,
        planned_target=payload.planned_target,
    )
    now = datetime.now(UTC)
    doc: dict[str, Any] = {
        "user_id": user_id,
        "account_id": account["_id"],
        "instrument_id": instrument["_id"],
        "symbol": instrument["canonical_symbol"],
        "strategy_id": strategy_oid,
        "strategy_version": strategy_version,
        "trade_id": None,
        "side": payload.side,
        "thesis": payload.thesis.strip(),
        "market_context": payload.market_context.strip(),
        "setup": payload.setup.strip(),
        "entry_trigger": payload.entry_trigger.strip(),
        "invalidation": payload.invalidation.strip(),
        "skip_criteria": payload.skip_criteria.strip(),
        "planned_entry": (
            to_decimal128(payload.planned_entry) if payload.planned_entry is not None else None
        ),
        "planned_stop": (
            to_decimal128(payload.planned_stop) if payload.planned_stop is not None else None
        ),
        "planned_target": (
            to_decimal128(payload.planned_target) if payload.planned_target is not None else None
        ),
        "planned_risk_amount": (
            to_decimal128(payload.planned_risk_amount)
            if payload.planned_risk_amount is not None
            else None
        ),
        "planned_size": (
            to_decimal128(payload.planned_size) if payload.planned_size is not None else None
        ),
        "expected_r": to_decimal128(expected_r) if expected_r is not None else None,
        "checklist_responses": [c.model_dump() for c in payload.checklist_responses],
        "status": payload.status,
        "created_at": now,
        "updated_at": now,
    }
    res = await db["trade_plans"].insert_one(doc)
    doc["_id"] = res.inserted_id
    await record_audit_event(
        db,
        user_id=user_id,
        action="plan.created",
        resource_type="trade_plan",
        resource_id=str(res.inserted_id),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"symbol": doc["symbol"], "side": doc["side"], "status": doc["status"]},
    )
    return plan_doc_to_public(doc)


async def update_plan(
    db: Any,
    *,
    user_id: ObjectId,
    plan_id: str,
    payload: TradePlanUpdateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> TradePlanPublic:
    existing = await get_user_plan(db, user_id=user_id, plan_id=plan_id)
    updates: dict[str, Any] = {}

    if payload.strategy_id is not None:
        if payload.strategy_id == "":
            updates["strategy_id"] = None
            updates["strategy_version"] = None
        else:
            strat = await get_user_strategy(db, user_id=user_id, strategy_id=payload.strategy_id)
            updates["strategy_id"] = strat["_id"]
            updates["strategy_version"] = int(strat["version"])

    for field_name in ("side", "status"):
        val = getattr(payload, field_name)
        if val is not None:
            updates[field_name] = val

    for text_field in (
        "thesis",
        "market_context",
        "setup",
        "entry_trigger",
        "invalidation",
        "skip_criteria",
    ):
        val = getattr(payload, text_field)
        if val is not None:
            updates[text_field] = val.strip()

    for dec_field in (
        "planned_entry",
        "planned_stop",
        "planned_target",
        "planned_risk_amount",
        "planned_size",
    ):
        val = getattr(payload, dec_field)
        if val is not None:
            updates[dec_field] = to_decimal128(val)

    if payload.checklist_responses is not None:
        updates["checklist_responses"] = [c.model_dump() for c in payload.checklist_responses]

    if payload.trade_id is not None:
        if payload.trade_id == "":
            updates["trade_id"] = None
        else:
            trade_oid = parse_oid(payload.trade_id, "trade_id")
            trade_doc = await db["positions_roundtrips"].find_one(
                {"_id": trade_oid, "user_id": user_id}
            )
            if trade_doc is None:
                raise DomainError("Linked trade not found", status_code=404)
            updates["trade_id"] = trade_oid

    side = updates.get("side", existing["side"])
    entry = updates.get("planned_entry", existing.get("planned_entry"))
    stop = updates.get("planned_stop", existing.get("planned_stop"))
    target = updates.get("planned_target", existing.get("planned_target"))
    expected_r = compute_expected_r(
        side=side,
        planned_entry=to_decimal(entry) if entry is not None else None,
        planned_stop=to_decimal(stop) if stop is not None else None,
        planned_target=to_decimal(target) if target is not None else None,
    )
    updates["expected_r"] = to_decimal128(expected_r) if expected_r is not None else None
    updates["updated_at"] = datetime.now(UTC)

    await db["trade_plans"].update_one(
        {"_id": existing["_id"], "user_id": user_id},
        {"$set": updates},
    )
    updated = await get_user_plan(db, user_id=user_id, plan_id=plan_id)
    await record_audit_event(
        db,
        user_id=user_id,
        action="plan.updated",
        resource_type="trade_plan",
        resource_id=plan_id,
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"status": updated["status"]},
    )
    return plan_doc_to_public(updated)
