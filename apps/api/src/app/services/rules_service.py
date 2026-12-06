from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bson import ObjectId

from app.core.decimal_utils import to_decimal128
from app.models.rules import (
    CoachingLoopSummary,
    TradingRuleSetCreateRequest,
    TradingRuleSetPublic,
    TradingRuleSetUpdateRequest,
)
from app.services.account_service import DomainError, get_user_account, parse_oid, validate_tz
from app.services.audit_service import record_audit_event
from app.services.rules_engine import evaluate_rules_and_habits


def rule_set_doc_to_public(doc: dict[str, Any]) -> TradingRuleSetPublic:
    return TradingRuleSetPublic(
        id=str(doc["_id"]),
        user_id=str(doc["user_id"]),
        account_id=str(doc["account_id"]) if doc.get("account_id") is not None else None,
        name=doc["name"],
        effective_from=doc["effective_from"],
        effective_to=doc.get("effective_to"),
        max_daily_loss=doc.get("max_daily_loss"),
        max_trades_per_day=doc.get("max_trades_per_day"),
        max_consecutive_losses_per_day=doc.get("max_consecutive_losses_per_day"),
        max_risk_per_trade=doc.get("max_risk_per_trade"),
        max_total_drawdown=doc.get("max_total_drawdown"),
        max_trailing_drawdown=doc.get("max_trailing_drawdown"),
        max_best_day_profit_share_pct=doc.get("max_best_day_profit_share_pct"),
        require_stop_loss=bool(doc.get("require_stop_loss", False)),
        require_initial_risk=bool(doc.get("require_initial_risk", False)),
        require_playbook=bool(doc.get("require_playbook", False)),
        require_pre_trade_checklist=bool(doc.get("require_pre_trade_checklist", False)),
        require_post_trade_review=bool(doc.get("require_post_trade_review", False)),
        require_daily_journal=bool(doc.get("require_daily_journal", False)),
        weekly_pnl_target=doc.get("weekly_pnl_target"),
        weekly_min_adherence_pct=doc.get("weekly_min_adherence_pct", "85"),
        is_active=bool(doc.get("is_active", True)),
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


async def list_rule_sets(
    db: Any,
    *,
    user_id: ObjectId,
    account_id: str | None = None,
) -> list[TradingRuleSetPublic]:
    query: dict[str, Any] = {"user_id": user_id}
    if account_id:
        query["account_id"] = parse_oid(account_id, "account_id")
    docs = (
        await db["goals_rules"]
        .find(query)
        .sort("effective_from", -1)
        .to_list(length=200)
    )
    return [rule_set_doc_to_public(d) for d in docs]


async def create_rule_set(
    db: Any,
    *,
    user_id: ObjectId,
    payload: TradingRuleSetCreateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> TradingRuleSetPublic:
    acct_oid: ObjectId | None = None
    if payload.account_id:
        acct = await get_user_account(db, user_id=user_id, account_id=payload.account_id)
        acct_oid = acct["_id"]

    now = datetime.now(UTC)
    eff_from = payload.effective_from or (now - timedelta(days=365))
    if eff_from.tzinfo is None:
        eff_from = eff_from.replace(tzinfo=UTC)
    eff_to = payload.effective_to
    if eff_to is not None:
        if eff_to.tzinfo is None:
            eff_to = eff_to.replace(tzinfo=UTC)
        if eff_to <= eff_from:
            raise DomainError("effective_to must be after effective_from", status_code=422)

    if payload.close_previous:
        existing_docs = await db["goals_rules"].find(
            {"user_id": user_id, "account_id": acct_oid, "is_active": True}
        ).to_list(length=100)
        for prev in existing_docs:
            prev_to = prev.get("effective_to")
            prev_from = prev["effective_from"]
            if prev_from.tzinfo is None:
                prev_from = prev_from.replace(tzinfo=UTC)
            if (prev_to is None or prev_to > eff_from) and prev_from < eff_from:
                await db["goals_rules"].update_one(
                    {"_id": prev["_id"], "user_id": user_id},
                    {"$set": {"effective_to": eff_from, "updated_at": now}},
                )

    doc: dict[str, Any] = {
        "user_id": user_id,
        "account_id": acct_oid,
        "name": payload.name.strip(),
        "effective_from": eff_from,
        "effective_to": eff_to,
        "max_daily_loss": (
            to_decimal128(payload.max_daily_loss) if payload.max_daily_loss is not None else None
        ),
        "max_trades_per_day": payload.max_trades_per_day,
        "max_consecutive_losses_per_day": payload.max_consecutive_losses_per_day,
        "max_risk_per_trade": (
            to_decimal128(payload.max_risk_per_trade)
            if payload.max_risk_per_trade is not None
            else None
        ),
        "max_total_drawdown": (
            to_decimal128(payload.max_total_drawdown)
            if payload.max_total_drawdown is not None
            else None
        ),
        "max_trailing_drawdown": (
            to_decimal128(payload.max_trailing_drawdown)
            if payload.max_trailing_drawdown is not None
            else None
        ),
        "max_best_day_profit_share_pct": (
            to_decimal128(payload.max_best_day_profit_share_pct)
            if payload.max_best_day_profit_share_pct is not None
            else None
        ),
        "require_stop_loss": payload.require_stop_loss,
        "require_initial_risk": payload.require_initial_risk,
        "require_playbook": payload.require_playbook,
        "require_pre_trade_checklist": payload.require_pre_trade_checklist,
        "require_post_trade_review": payload.require_post_trade_review,
        "require_daily_journal": payload.require_daily_journal,
        "weekly_pnl_target": (
            to_decimal128(payload.weekly_pnl_target)
            if payload.weekly_pnl_target is not None
            else None
        ),
        "weekly_min_adherence_pct": to_decimal128(payload.weekly_min_adherence_pct),
        "is_active": payload.is_active,
        "created_at": now,
        "updated_at": now,
    }
    res = await db["goals_rules"].insert_one(doc)
    doc["_id"] = res.inserted_id
    await record_audit_event(
        db,
        user_id=user_id,
        action="rules.created",
        resource_type="goals_rules",
        resource_id=str(res.inserted_id),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"name": doc["name"], "account_id": payload.account_id},
    )
    return rule_set_doc_to_public(doc)


async def update_rule_set(
    db: Any,
    *,
    user_id: ObjectId,
    rule_id: str,
    payload: TradingRuleSetUpdateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> TradingRuleSetPublic:
    oid = parse_oid(rule_id, "rule_id")
    existing = await db["goals_rules"].find_one({"_id": oid, "user_id": user_id})
    if existing is None:
        raise DomainError("Rule set not found", status_code=404)

    updates: dict[str, Any] = {"updated_at": datetime.now(UTC)}
    for field_name in (
        "max_trades_per_day",
        "max_consecutive_losses_per_day",
        "require_stop_loss",
        "require_initial_risk",
        "require_playbook",
        "require_pre_trade_checklist",
        "require_post_trade_review",
        "require_daily_journal",
        "is_active",
    ):
        val = getattr(payload, field_name)
        if val is not None:
            updates[field_name] = val

    if payload.name is not None:
        updates["name"] = payload.name.strip()
    if payload.effective_to is not None:
        eff_to = (
            payload.effective_to.replace(tzinfo=UTC)
            if payload.effective_to.tzinfo is None
            else payload.effective_to
        )
        updates["effective_to"] = eff_to

    for dec_field in (
        "max_daily_loss",
        "max_risk_per_trade",
        "max_total_drawdown",
        "max_trailing_drawdown",
        "max_best_day_profit_share_pct",
        "weekly_pnl_target",
        "weekly_min_adherence_pct",
    ):
        val = getattr(payload, dec_field)
        if val is not None:
            updates[dec_field] = to_decimal128(val)

    await db["goals_rules"].update_one({"_id": oid, "user_id": user_id}, {"$set": updates})
    updated = await db["goals_rules"].find_one({"_id": oid, "user_id": user_id})
    if updated is None:
        raise DomainError("Rule set not found", status_code=404)

    await record_audit_event(
        db,
        user_id=user_id,
        action="rules.updated",
        resource_type="goals_rules",
        resource_id=rule_id,
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"fields": list(updates.keys())},
    )
    return rule_set_doc_to_public(updated)


async def delete_rule_set(
    db: Any,
    *,
    user_id: ObjectId,
    rule_id: str,
    request_id: str | None,
    ip_hash: str | None,
) -> None:
    oid = parse_oid(rule_id, "rule_id")
    res = await db["goals_rules"].delete_one({"_id": oid, "user_id": user_id})
    if res.deleted_count == 0:
        raise DomainError("Rule set not found", status_code=404)
    await record_audit_event(
        db,
        user_id=user_id,
        action="rules.deleted",
        resource_type="goals_rules",
        resource_id=rule_id,
        request_id=request_id,
        ip_hash=ip_hash,
    )


async def evaluate_coaching_loop(
    db: Any,
    *,
    user_id: ObjectId,
    display_timezone: str,
    days: int = 30,
    date_from: str | None = None,
    date_to: str | None = None,
    account_id: str | None = None,
) -> CoachingLoopSummary:
    tz_name = validate_tz(display_timezone)
    tz = ZoneInfo(tz_name)
    today_local = datetime.now(UTC).astimezone(tz).date()

    end_date = date_to or today_local.strftime("%Y-%m-%d")
    start_date = date_from or (today_local - timedelta(days=max(1, days) - 1)).strftime("%Y-%m-%d")
    window_label = (
        f"{start_date} to {end_date}" if (date_from or date_to) else f"Last {days} Days"
    )

    trade_query: dict[str, Any] = {"user_id": user_id}
    if account_id:
        trade_query["account_id"] = parse_oid(account_id, "account_id")
    trades = await db["positions_roundtrips"].find(trade_query).to_list(length=50000)

    journal_docs = await db["journal_entries"].find(
        {"user_id": user_id, "date": {"$gte": start_date, "$lte": end_date}}
    ).to_list(length=1000)

    rule_sets = await db["goals_rules"].find({"user_id": user_id}).to_list(length=200)

    return evaluate_rules_and_habits(
        trades=trades,
        journal_entries=journal_docs,
        rule_sets=rule_sets,
        display_timezone=tz_name,
        date_from=start_date,
        date_to=end_date,
        window_label=window_label,
        account_id=account_id,
    )
