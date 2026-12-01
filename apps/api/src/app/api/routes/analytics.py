from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query

from app.api.deps import AuthenticatedPrincipal, get_current_principal, get_db
from app.models.analytics import (
    AnalyticsOverviewResponse,
    RiskExecutionAnalyticsResponse,
    StrategyAnalyticsResponse,
    TimeAnalyticsResponse,
)
from app.services.analytics_service import (
    get_analytics_overview,
    get_analytics_risk_execution,
    get_analytics_strategies,
    get_analytics_time,
)

router = APIRouter(prefix="/analytics", tags=["analytics"])


def _extract_tz(principal: AuthenticatedPrincipal, tz_override: str | None) -> str:
    return tz_override or str(principal.user_doc.get("timezone", "UTC"))


@router.get("/overview", response_model=AnalyticsOverviewResponse)
async def analytics_overview(
    account_id: str | None = Query(default=None),
    symbol: str | None = Query(default=None),
    asset_class: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    strategy_id: str | None = Query(default=None),
    setup: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    provenance: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    timezone: str | None = Query(default=None),
    reporting_currency: str | None = Query(default=None),
    group_multi_leg: bool = Query(default=False),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> AnalyticsOverviewResponse:
    return await get_analytics_overview(
        db,
        user_id=principal.user_id,
        display_timezone=_extract_tz(principal, timezone),
        account_id=account_id,
        symbol=symbol,
        asset_class=asset_class,
        direction=direction,
        strategy_id=strategy_id,
        setup=setup,
        tag=tag,
        provenance=provenance,
        date_from=date_from,
        date_to=date_to,
        reporting_currency=reporting_currency,
        group_multi_leg=group_multi_leg,
    )


@router.get("/strategies", response_model=StrategyAnalyticsResponse)
async def analytics_strategies(
    account_id: str | None = Query(default=None),
    symbol: str | None = Query(default=None),
    asset_class: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    strategy_id: str | None = Query(default=None),
    setup: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    provenance: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    timezone: str | None = Query(default=None),
    reporting_currency: str | None = Query(default=None),
    group_multi_leg: bool = Query(default=False),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> StrategyAnalyticsResponse:
    return await get_analytics_strategies(
        db,
        user_id=principal.user_id,
        display_timezone=_extract_tz(principal, timezone),
        account_id=account_id,
        symbol=symbol,
        asset_class=asset_class,
        direction=direction,
        strategy_id=strategy_id,
        setup=setup,
        tag=tag,
        provenance=provenance,
        date_from=date_from,
        date_to=date_to,
        reporting_currency=reporting_currency,
        group_multi_leg=group_multi_leg,
    )


@router.get("/time", response_model=TimeAnalyticsResponse)
async def analytics_time(
    account_id: str | None = Query(default=None),
    symbol: str | None = Query(default=None),
    asset_class: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    strategy_id: str | None = Query(default=None),
    setup: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    provenance: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    timezone: str | None = Query(default=None),
    reporting_currency: str | None = Query(default=None),
    group_multi_leg: bool = Query(default=False),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> TimeAnalyticsResponse:
    return await get_analytics_time(
        db,
        user_id=principal.user_id,
        display_timezone=_extract_tz(principal, timezone),
        account_id=account_id,
        symbol=symbol,
        asset_class=asset_class,
        direction=direction,
        strategy_id=strategy_id,
        setup=setup,
        tag=tag,
        provenance=provenance,
        date_from=date_from,
        date_to=date_to,
        reporting_currency=reporting_currency,
        group_multi_leg=group_multi_leg,
    )


@router.get("/risk-execution", response_model=RiskExecutionAnalyticsResponse)
async def analytics_risk_execution(
    account_id: str | None = Query(default=None),
    symbol: str | None = Query(default=None),
    asset_class: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    strategy_id: str | None = Query(default=None),
    setup: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    provenance: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    timezone: str | None = Query(default=None),
    reporting_currency: str | None = Query(default=None),
    group_multi_leg: bool = Query(default=False),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> RiskExecutionAnalyticsResponse:
    return await get_analytics_risk_execution(
        db,
        user_id=principal.user_id,
        display_timezone=_extract_tz(principal, timezone),
        account_id=account_id,
        symbol=symbol,
        asset_class=asset_class,
        direction=direction,
        strategy_id=strategy_id,
        setup=setup,
        tag=tag,
        provenance=provenance,
        date_from=date_from,
        date_to=date_to,
        reporting_currency=reporting_currency,
        group_multi_leg=group_multi_leg,
    )
