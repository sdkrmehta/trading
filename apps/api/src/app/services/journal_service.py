from __future__ import annotations

import csv
import io
import json
from calendar import monthrange
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from bson import ObjectId
from bson.decimal128 import Decimal128

from app.core.decimal_utils import decimal_to_str, to_decimal, to_decimal128
from app.models.cash import CashMovementCreateRequest, CashMovementPublic
from app.models.journal import (
    CalendarDaySummary,
    CalendarMonthResponse,
    JournalEntryPublic,
    JournalEntryUpsertRequest,
)
from app.services.account_service import DomainError, get_user_account, parse_oid, validate_tz
from app.services.audit_service import record_audit_event
from app.services.rules_engine import evaluate_rules_and_habits


def journal_doc_to_public(doc: dict[str, Any]) -> JournalEntryPublic:
    return JournalEntryPublic(
        id=str(doc["_id"]),
        user_id=str(doc["user_id"]),
        date=doc["date"],
        session=doc["session"],
        account_ids=[str(aid) for aid in doc.get("account_ids", [])],
        preparation=doc.get("preparation", ""),
        watchlist_notes=doc.get("watchlist_notes", ""),
        market_conditions=doc.get("market_conditions", ""),
        session_plan=doc.get("session_plan", ""),
        emotional_state=doc.get("emotional_state", ""),
        fatigue_level=doc.get("fatigue_level"),
        daily_review=doc.get("daily_review", ""),
        lessons=doc.get("lessons", ""),
        tomorrows_focus=doc.get("tomorrows_focus", ""),
        daily_loss_limit=doc.get("daily_loss_limit"),
        max_trades_limit=doc.get("max_trades_limit"),
        rule_violations=list(doc.get("rule_violations", [])),
        pre_market_checklist_done=bool(doc.get("pre_market_checklist_done", False)),
        post_market_review_done=bool(doc.get("post_market_review_done", False)),
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


async def list_journal_entries(
    db: Any,
    *,
    user_id: ObjectId,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[JournalEntryPublic]:
    query: dict[str, Any] = {"user_id": user_id}
    if date_from or date_to:
        date_cond: dict[str, Any] = {}
        if date_from:
            date_cond["$gte"] = date_from
        if date_to:
            date_cond["$lte"] = date_to
        query["date"] = date_cond
    docs = (
        await db["journal_entries"]
        .find(query)
        .sort("date", -1)
        .to_list(length=200)
    )
    return [journal_doc_to_public(d) for d in docs]


async def upsert_journal_entry(
    db: Any,
    *,
    user_id: ObjectId,
    payload: JournalEntryUpsertRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> JournalEntryPublic:
    account_oids: list[ObjectId] = []
    for raw_aid in payload.account_ids:
        acct = await get_user_account(db, user_id=user_id, account_id=raw_aid)
        account_oids.append(acct["_id"])

    now = datetime.now(UTC)
    existing = await db["journal_entries"].find_one(
        {"user_id": user_id, "date": payload.date, "session": payload.session}
    )

    fields = {
        "account_ids": account_oids,
        "preparation": payload.preparation.strip(),
        "watchlist_notes": payload.watchlist_notes.strip(),
        "market_conditions": payload.market_conditions.strip(),
        "session_plan": payload.session_plan.strip(),
        "emotional_state": payload.emotional_state.strip(),
        "fatigue_level": payload.fatigue_level,
        "daily_review": payload.daily_review.strip(),
        "lessons": payload.lessons.strip(),
        "tomorrows_focus": payload.tomorrows_focus.strip(),
        "daily_loss_limit": (
            to_decimal128(payload.daily_loss_limit)
            if payload.daily_loss_limit is not None
            else None
        ),
        "max_trades_limit": payload.max_trades_limit,
        "rule_violations": [v.strip() for v in payload.rule_violations if v.strip()],
        "pre_market_checklist_done": payload.pre_market_checklist_done,
        "post_market_review_done": payload.post_market_review_done,
        "updated_at": now,
    }

    if existing is not None:
        await db["journal_entries"].update_one(
            {"_id": existing["_id"], "user_id": user_id},
            {"$set": fields},
        )
        updated = await db["journal_entries"].find_one({"_id": existing["_id"], "user_id": user_id})
        if updated is None:
            raise DomainError("Journal entry not found", status_code=404)
        action = "journal.updated"
        doc_result = updated
    else:
        doc: dict[str, Any] = {
            "user_id": user_id,
            "date": payload.date,
            "session": payload.session,
            **fields,
            "created_at": now,
        }
        res = await db["journal_entries"].insert_one(doc)
        doc["_id"] = res.inserted_id
        action = "journal.created"
        doc_result = doc

    await record_audit_event(
        db,
        user_id=user_id,
        action=action,
        resource_type="journal_entry",
        resource_id=str(doc_result["_id"]),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"date": payload.date, "session": payload.session},
    )
    return journal_doc_to_public(doc_result)


async def get_calendar_month(
    db: Any,
    *,
    user_id: ObjectId,
    year: int,
    month: int,
    display_timezone: str,
    account_id: str | None = None,
) -> CalendarMonthResponse:
    """Aggregate closed trades by close date in the user's configured display timezone."""
    tz_name = validate_tz(display_timezone)
    tz = ZoneInfo(tz_name)
    _, last_day = monthrange(year, month)

    local_start = datetime(year, month, 1, 0, 0, 0, tzinfo=tz)
    local_end = datetime(year, month, last_day, 23, 59, 59, tzinfo=tz) + timedelta(seconds=1)
    utc_start = local_start.astimezone(UTC)
    utc_end = local_end.astimezone(UTC)

    trade_query: dict[str, Any] = {
        "user_id": user_id,
        "status": "closed",
        "close_time": {"$gte": utc_start, "$lt": utc_end},
    }
    if account_id:
        trade_query["account_id"] = parse_oid(account_id, "account_id")

    trades = await db["positions_roundtrips"].find(trade_query).to_list(length=5000)

    month_prefix = f"{year:04d}-{month:02d}"
    date_from_str = f"{month_prefix}-01"
    date_to_str = f"{month_prefix}-{last_day:02d}"
    journal_docs = await db["journal_entries"].find(
        {
            "user_id": user_id,
            "date": {"$gte": date_from_str, "$lte": date_to_str},
        }
    ).to_list(length=500)
    rule_sets = await db["goals_rules"].find({"user_id": user_id}).to_list(length=200)
    rule_summary = evaluate_rules_and_habits(
        trades=trades,
        journal_entries=journal_docs,
        rule_sets=rule_sets,
        display_timezone=tz_name,
        date_from=date_from_str,
        date_to=date_to_str,
        window_label=month_prefix,
        account_id=account_id,
    )
    eval_by_date = {d.date: d for d in rule_summary.day_evaluations}

    journal_by_date: dict[str, list[dict[str, Any]]] = {}
    for j in journal_docs:
        journal_by_date.setdefault(j["date"], []).append(j)

    buckets: dict[str, dict[str, Any]] = {}
    for t in trades:
        close_dt = t["close_time"]
        if close_dt.tzinfo is None:
            close_dt = close_dt.replace(tzinfo=UTC)
        local_date = close_dt.astimezone(tz).strftime("%Y-%m-%d")

        bucket = buckets.setdefault(
            local_date,
            {
                "trade_count": 0,
                "win_count": 0,
                "loss_count": 0,
                "breakeven_count": 0,
                "gross_pnl": Decimal("0"),
                "net_pnl": Decimal("0"),
                "r_sum": Decimal("0"),
                "has_r": False,
                "screenshot_count": 0,
                "trade_ids": [],
            },
        )
        net = to_decimal(t["net_pnl"])
        gross = to_decimal(t["gross_pnl"])
        bucket["trade_count"] += 1
        if t.get("is_breakeven") or net == Decimal("0"):
            bucket["breakeven_count"] += 1
        elif net > Decimal("0"):
            bucket["win_count"] += 1
        else:
            bucket["loss_count"] += 1
        bucket["gross_pnl"] += gross
        bucket["net_pnl"] += net
        if t.get("r_multiple") is not None:
            bucket["has_r"] = True
            bucket["r_sum"] += to_decimal(t["r_multiple"])
        bucket["screenshot_count"] += int(t.get("screenshot_count", 0))
        bucket["trade_ids"].append(str(t["_id"]))

    all_dates = sorted(set(buckets.keys()) | set(journal_by_date.keys()))
    days: list[CalendarDaySummary] = []
    total_trades = 0
    total_net_pnl = Decimal("0")

    for day_str in all_dates:
        b = buckets.get(day_str)
        j_list = journal_by_date.get(day_str, [])
        day_eval = eval_by_date.get(day_str)
        manual_violations = sum(len(j.get("rule_violations", [])) for j in j_list)
        violations = day_eval.breach_count if day_eval is not None else manual_violations
        crit_count = day_eval.critical_breach_count if day_eval is not None else 0
        adherence = day_eval.adherence_score_pct if day_eval is not None else Decimal("100")
        b_codes = [item.rule_code for item in day_eval.breaches] if day_eval else []
        b_msgs = [item.message for item in day_eval.breaches] if day_eval else []
        pre_done = day_eval.has_pre_market_done if day_eval else False
        post_done = day_eval.has_post_market_done if day_eval else False

        if b is not None:
            total_trades += b["trade_count"]
            total_net_pnl += b["net_pnl"]
            days.append(
                CalendarDaySummary(
                    date=day_str,
                    trade_count=b["trade_count"],
                    win_count=b["win_count"],
                    loss_count=b["loss_count"],
                    breakeven_count=b["breakeven_count"],
                    gross_pnl=b["gross_pnl"],
                    net_pnl=b["net_pnl"],
                    daily_r=b["r_sum"] if b["has_r"] else None,
                    screenshot_count=b["screenshot_count"],
                    rule_violation_count=violations,
                    critical_breach_count=crit_count,
                    adherence_score_pct=adherence,
                    breach_codes=b_codes,
                    breach_messages=b_msgs,
                    pre_market_done=pre_done,
                    post_market_done=post_done,
                    has_journal_entry=len(j_list) > 0,
                    trade_ids=b["trade_ids"],
                )
            )
        else:
            days.append(
                CalendarDaySummary(
                    date=day_str,
                    trade_count=0,
                    win_count=0,
                    loss_count=0,
                    breakeven_count=0,
                    gross_pnl=Decimal("0"),
                    net_pnl=Decimal("0"),
                    daily_r=None,
                    screenshot_count=0,
                    rule_violation_count=violations,
                    critical_breach_count=crit_count,
                    adherence_score_pct=adherence,
                    breach_codes=b_codes,
                    breach_messages=b_msgs,
                    pre_market_done=pre_done,
                    post_market_done=post_done,
                    has_journal_entry=True,
                    trade_ids=[],
                )
            )

    return CalendarMonthResponse(
        year=year,
        month=month,
        timezone=tz_name,
        total_trades=total_trades,
        total_net_pnl=total_net_pnl,
        days=days,
    )


def cash_doc_to_public(doc: dict[str, Any]) -> CashMovementPublic:
    return CashMovementPublic(
        id=str(doc["_id"]),
        user_id=str(doc["user_id"]),
        account_id=str(doc["account_id"]),
        movement_type=doc["movement_type"],
        amount=doc["amount"],
        currency=doc["currency"],
        event_time=doc["event_time"],
        provenance=doc["provenance"],
        notes=doc.get("notes", ""),
        created_at=doc["created_at"],
    )


async def list_cash_movements(
    db: Any,
    *,
    user_id: ObjectId,
    account_id: str | None = None,
) -> list[CashMovementPublic]:
    query: dict[str, Any] = {"user_id": user_id}
    if account_id:
        query["account_id"] = parse_oid(account_id, "account_id")
    docs = await db["cash_movements"].find(query).sort("event_time", -1).to_list(length=500)
    return [cash_doc_to_public(d) for d in docs]


async def create_cash_movement(
    db: Any,
    *,
    user_id: ObjectId,
    payload: CashMovementCreateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> CashMovementPublic:
    account = await get_user_account(db, user_id=user_id, account_id=payload.account_id)
    if payload.amount <= 0:
        raise DomainError("Cash movement amount must be positive", status_code=422)
    ev_time = payload.event_time
    if ev_time.tzinfo is None:
        ev_time = ev_time.replace(tzinfo=UTC)
    now = datetime.now(UTC)
    doc = {
        "user_id": user_id,
        "account_id": account["_id"],
        "movement_type": payload.movement_type,
        "amount": to_decimal128(payload.amount),
        "currency": payload.currency,
        "event_time": ev_time,
        "provenance": "manual",
        "notes": payload.notes.strip(),
        "created_at": now,
    }
    res = await db["cash_movements"].insert_one(doc)
    doc["_id"] = res.inserted_id
    await record_audit_event(
        db,
        user_id=user_id,
        action="cash_movement.created",
        resource_type="cash_movement",
        resource_id=str(res.inserted_id),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={
            "movement_type": payload.movement_type,
            "amount": decimal_to_str(payload.amount),
            "currency": payload.currency,
        },
    )
    return cash_doc_to_public(doc)


def _json_safe(obj: Any) -> Any:
    if isinstance(obj, ObjectId):
        return str(obj)
    if isinstance(obj, Decimal128):
        return decimal_to_str(obj)
    if isinstance(obj, Decimal):
        return decimal_to_str(obj)
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_safe(v) for v in obj]
    return obj


_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _sanitize_csv_cell(value: str) -> str:
    """Neutralize spreadsheet formula-injection triggers (CWE-1236) in exported text cells."""
    if not value:
        return value
    stripped = value.lstrip()
    if value[0] in _CSV_FORMULA_PREFIXES or (stripped and stripped[0] in _CSV_FORMULA_PREFIXES):
        return f"'{value}"
    return value


async def export_trades_csv(db: Any, *, user_id: ObjectId) -> str:
    docs = (
        await db["positions_roundtrips"]
        .find({"user_id": user_id})
        .sort("open_time", -1)
        .to_list(length=50000)
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "trade_id",
            "symbol",
            "asset_class",
            "direction",
            "status",
            "accounting_mode",
            "cost_basis_method",
            "open_time_utc",
            "close_time_utc",
            "total_entry_qty",
            "total_exit_qty",
            "avg_entry_price",
            "avg_exit_price",
            "gross_pnl",
            "commission",
            "swap_financing",
            "other_fees",
            "taxes",
            "net_pnl",
            "r_multiple",
            "currency",
            "provenance",
            "setup",
            "tags",
            "notes",
        ]
    )
    for d in docs:
        tags_str = ";".join(f"{t['tag_type']}:{t['value']}" for t in d.get("tags", []))
        writer.writerow(
            [
                str(d["_id"]),
                _sanitize_csv_cell(str(d["symbol"])),
                d["asset_class"],
                d["direction"],
                d["status"],
                d["accounting_mode"],
                d["cost_basis_method"],
                d["open_time"].isoformat(),
                d["close_time"].isoformat() if d.get("close_time") else "",
                decimal_to_str(d["total_entry_qty"]),
                decimal_to_str(d["total_exit_qty"]),
                decimal_to_str(d["avg_entry_price"]),
                decimal_to_str(d["avg_exit_price"]) if d.get("avg_exit_price") is not None else "",
                decimal_to_str(d["gross_pnl"]),
                decimal_to_str(d["commission"]),
                decimal_to_str(d["swap_financing"]),
                decimal_to_str(d["other_fees"]),
                decimal_to_str(d["taxes"]),
                decimal_to_str(d["net_pnl"]),
                decimal_to_str(d["r_multiple"]) if d.get("r_multiple") is not None else "",
                d["currency"],
                d["provenance"],
                _sanitize_csv_cell(str(d.get("setup", ""))),
                _sanitize_csv_cell(tags_str),
                _sanitize_csv_cell(str(d.get("notes", ""))),
            ]
        )
    return buf.getvalue()


async def export_full_user_backup_json(db: Any, *, user_id: ObjectId) -> str:
    """Export all user-scoped collections as a clean portable JSON backup."""
    collections = (
        "broker_accounts",
        "strategies",
        "trade_plans",
        "orders",
        "executions",
        "positions_roundtrips",
        "strategy_groups",
        "journal_entries",
        "goals_rules",
        "tag_definitions",
        "media_assets",
        "cash_movements",
        "import_batches",
        "raw_broker_events",
        "sync_jobs",
        "ai_reviews",
        "period_summaries",
        "user_ai_settings",
        "fx_rates",
        "market_candles",
    )
    secret_fields_by_collection: dict[str, tuple[str, ...]] = {
        "broker_accounts": ("encrypted_api_key", "encrypted_private_key"),
        "user_ai_settings": (
            "encrypted_gemini_key",
            "encrypted_groq_key",
            "encrypted_openrouter_key",
        ),
    }
    payload: dict[str, Any] = {
        "export_version": "1.2",
        "exported_at_utc": datetime.now(UTC).isoformat(),
        "user_id": str(user_id),
    }
    for name in collections:
        rows = await db[name].find({"user_id": user_id}).to_list(length=50000)
        redacted_fields = secret_fields_by_collection.get(name, ())
        for row in rows:
            for sec_field in redacted_fields:
                if row.get(sec_field):
                    row[sec_field] = "***REDACTED***"
        payload[name] = _json_safe(rows)

    custom_instruments = await db["instruments"].find(
        {"scope": "user", "user_id": user_id}
    ).to_list(length=1000)
    payload["custom_instruments"] = _json_safe(custom_instruments)
    return json.dumps(payload, indent=2)
