from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from bson import ObjectId

from app.core.decimal_utils import to_decimal
from app.models.analytics import (
    AnalyticsOverviewResponse,
    RiskExecutionAnalyticsResponse,
    StrategyAnalyticsResponse,
    TimeAnalyticsResponse,
)
from app.services.account_service import parse_oid
from app.services.analytics_engine import (
    build_overview_analytics,
    build_risk_execution_analytics,
    build_strategy_analytics,
    build_time_analytics,
    compute_equity_and_kpis,
    prepare_analytics_dataset,
)
from app.services.fx_service import load_fx_resolver


async def _load_analytics_context(
    db: Any,
    *,
    user_id: ObjectId,
    account_id: str | None = None,
    symbol: str | None = None,
    asset_class: str | None = None,
    direction: str | None = None,
    strategy_id: str | None = None,
    setup: str | None = None,
    tag: str | None = None,
    provenance: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    reporting_currency: str | None = None,
    group_multi_leg: bool = False,
) -> dict[str, Any]:
    trade_query: dict[str, Any] = {"user_id": user_id}
    acct_oid: ObjectId | None = None
    if account_id:
        acct_oid = parse_oid(account_id, "account_id")
        trade_query["account_id"] = acct_oid
    if symbol:
        trade_query["symbol"] = symbol.strip().upper()
    if asset_class:
        trade_query["asset_class"] = asset_class.strip()
    if direction:
        trade_query["direction"] = direction
    if strategy_id:
        trade_query["strategy_id"] = parse_oid(strategy_id, "strategy_id")
    if setup:
        trade_query["setup"] = setup.strip()
    if tag:
        trade_query["tags.value"] = tag.strip()
    if provenance:
        trade_query["provenance"] = provenance

    if date_from or date_to:
        dt_from = (
            date_from.replace(tzinfo=UTC)
            if date_from and date_from.tzinfo is None
            else date_from
        )
        dt_to = date_to.replace(tzinfo=UTC) if date_to and date_to.tzinfo is None else date_to
        time_cond: dict[str, Any] = {}
        if dt_from:
            time_cond["$gte"] = dt_from
        if dt_to:
            time_cond["$lte"] = dt_to
        trade_query["close_time"] = time_cond

    closed_query = {**trade_query, "status": "closed"}
    open_query: dict[str, Any] = {
        k: v for k, v in trade_query.items() if k != "close_time"
    }
    open_query["status"] = "open"
    if date_to is not None:
        dt_to_open = date_to.replace(tzinfo=UTC) if date_to.tzinfo is None else date_to
        open_query["open_time"] = {"$lte": dt_to_open}

    closed_trades = await db["positions_roundtrips"].find(closed_query).to_list(length=50000)
    open_count = await db["positions_roundtrips"].count_documents(open_query)

    acct_query: dict[str, Any] = {"user_id": user_id}
    if acct_oid is not None:
        acct_query["_id"] = acct_oid
    accounts = await db["broker_accounts"].find(acct_query).to_list(length=500)
    starting_balance = sum(
        (to_decimal(a.get("starting_balance", "0")) for a in accounts),
        Decimal("0"),
    )
    account_names = {str(a["_id"]): str(a["account_name"]) for a in accounts}

    cash_query: dict[str, Any] = {"user_id": user_id}
    if acct_oid is not None:
        cash_query["account_id"] = acct_oid
    if date_from or date_to:
        cash_time: dict[str, Any] = {}
        if date_from:
            cash_time["$gte"] = (
                date_from.replace(tzinfo=UTC) if date_from.tzinfo is None else date_from
            )
        if date_to:
            cash_time["$lte"] = date_to.replace(tzinfo=UTC) if date_to.tzinfo is None else date_to
        cash_query["event_time"] = cash_time
    cash_movements = await db["cash_movements"].find(cash_query).to_list(length=50000)

    strategies = await db["strategies"].find({"user_id": user_id}).to_list(length=500)
    strategy_names = {str(s["_id"]): str(s["name"]) for s in strategies}

    plan_ids = [t["trade_plan_id"] for t in closed_trades if t.get("trade_plan_id") is not None]
    planned_entries: dict[str, Decimal] = {}
    if plan_ids:
        plans = await db["trade_plans"].find(
            {"_id": {"$in": plan_ids}, "user_id": user_id}
        ).to_list(length=5000)
        for p in plans:
            if p.get("planned_entry") is not None:
                planned_entries[str(p["_id"])] = to_decimal(p["planned_entry"])

    fx_resolver = await load_fx_resolver(db, user_id=user_id) if reporting_currency else None
    norm_trades, norm_cash, eff_starting, fx_meta = prepare_analytics_dataset(
        closed_trades=closed_trades,
        cash_movements=cash_movements,
        accounts=accounts,
        starting_balance=starting_balance,
        reporting_currency=reporting_currency,
        fx_resolver=fx_resolver,
        group_multi_leg=group_multi_leg,
    )

    return {
        "closed_trades": norm_trades,
        "open_trades_count": open_count,
        "starting_balance": eff_starting,
        "account_names": account_names,
        "cash_movements": norm_cash,
        "strategy_names": strategy_names,
        "planned_entries": planned_entries,
        "fx_meta": fx_meta,
    }


async def get_analytics_overview(
    db: Any,
    *,
    user_id: ObjectId,
    display_timezone: str,
    **filters: Any,
) -> AnalyticsOverviewResponse:
    ctx = await _load_analytics_context(db, user_id=user_id, **filters)
    return build_overview_analytics(
        closed_trades=ctx["closed_trades"],
        open_trades_count=ctx["open_trades_count"],
        starting_balance=ctx["starting_balance"],
        cash_movements=ctx["cash_movements"],
        planned_entries_by_plan_id=ctx["planned_entries"],
        display_timezone=display_timezone,
        fx_meta=ctx["fx_meta"],
    )


async def get_analytics_strategies(
    db: Any,
    *,
    user_id: ObjectId,
    display_timezone: str,
    **filters: Any,
) -> StrategyAnalyticsResponse:
    ctx = await _load_analytics_context(db, user_id=user_id, **filters)
    _kpis, _curve, assumptions = compute_equity_and_kpis(
        closed_trades=ctx["closed_trades"],
        open_trades_count=ctx["open_trades_count"],
        starting_balance=ctx["starting_balance"],
        cash_movements=ctx["cash_movements"],
        planned_entries_by_plan_id=ctx["planned_entries"],
        display_timezone=display_timezone,
        fx_meta=ctx["fx_meta"],
    )
    return build_strategy_analytics(
        closed_trades=ctx["closed_trades"],
        strategy_names_by_id=ctx["strategy_names"],
        assumptions=assumptions,
    )


async def get_analytics_time(
    db: Any,
    *,
    user_id: ObjectId,
    display_timezone: str,
    **filters: Any,
) -> TimeAnalyticsResponse:
    ctx = await _load_analytics_context(db, user_id=user_id, **filters)
    _kpis, _curve, assumptions = compute_equity_and_kpis(
        closed_trades=ctx["closed_trades"],
        open_trades_count=ctx["open_trades_count"],
        starting_balance=ctx["starting_balance"],
        cash_movements=ctx["cash_movements"],
        planned_entries_by_plan_id=ctx["planned_entries"],
        display_timezone=display_timezone,
        fx_meta=ctx["fx_meta"],
    )
    return build_time_analytics(
        closed_trades=ctx["closed_trades"],
        display_timezone=display_timezone,
        assumptions=assumptions,
    )


async def get_analytics_risk_execution(
    db: Any,
    *,
    user_id: ObjectId,
    display_timezone: str,
    **filters: Any,
) -> RiskExecutionAnalyticsResponse:
    ctx = await _load_analytics_context(db, user_id=user_id, **filters)
    kpis, _curve, assumptions = compute_equity_and_kpis(
        closed_trades=ctx["closed_trades"],
        open_trades_count=ctx["open_trades_count"],
        starting_balance=ctx["starting_balance"],
        cash_movements=ctx["cash_movements"],
        planned_entries_by_plan_id=ctx["planned_entries"],
        display_timezone=display_timezone,
        fx_meta=ctx["fx_meta"],
    )
    return build_risk_execution_analytics(
        closed_trades=ctx["closed_trades"],
        kpis=kpis,
        account_names_by_id=ctx["account_names"],
        assumptions=assumptions,
    )
