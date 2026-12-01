from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import (
    AuthenticatedPrincipal,
    get_app_settings,
    get_client_ip_hash,
    get_current_principal,
    get_db,
    get_request_id,
)
from app.core.config import Settings
from app.core.decimal_utils import DecimalStr
from app.models.plan import (
    ChecklistResponseItem,
    TradePlanCreateRequest,
    TradePlanPublic,
    TradePlanUpdateRequest,
)
from app.models.trade import ManualTradeCreateRequest, TradeRoundTripPublic
from app.services.account_service import DomainError
from app.services.plan_service import create_plan, get_user_plan, list_plans, update_plan
from app.services.trade_service import create_manual_trade

router = APIRouter(prefix="/plans", tags=["plans"])


class PlanConvertToTradeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    qty: DecimalStr | None = None
    entry_price: DecimalStr | None = None
    exit_price: DecimalStr | None = None
    open_time: datetime
    close_time: datetime | None = None
    commission: DecimalStr = Field(default=Decimal("0"))
    swap: DecimalStr = Field(default=Decimal("0"))
    other_fees: DecimalStr = Field(default=Decimal("0"))
    taxes: DecimalStr = Field(default=Decimal("0"))
    notes: str = Field(default="", max_length=5000)


@router.get("", response_model=list[TradePlanPublic])
async def get_plans(
    status_filter: str | None = Query(default=None, alias="status"),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[TradePlanPublic]:
    return await list_plans(db, user_id=principal.user_id, status_filter=status_filter)


@router.post("", response_model=TradePlanPublic, status_code=status.HTTP_201_CREATED)
async def post_plan(
    payload: TradePlanCreateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> TradePlanPublic:
    return await create_plan(
        db,
        user_id=principal.user_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.patch("/{plan_id}", response_model=TradePlanPublic)
async def patch_plan(
    plan_id: str,
    payload: TradePlanUpdateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> TradePlanPublic:
    return await update_plan(
        db,
        user_id=principal.user_id,
        plan_id=plan_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.post(
    "/{plan_id}/convert-to-trade",
    response_model=TradeRoundTripPublic,
    status_code=status.HTTP_201_CREATED,
)
async def post_convert_plan_to_trade(
    plan_id: str,
    payload: PlanConvertToTradeRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> TradeRoundTripPublic:
    plan = await get_user_plan(db, user_id=principal.user_id, plan_id=plan_id)
    if plan.get("trade_id") is not None:
        raise DomainError("This plan is already linked to a trade", status_code=409)

    qty = payload.qty or plan.get("planned_size")
    entry_price = payload.entry_price or plan.get("planned_entry")
    if qty is None or entry_price is None:
        raise DomainError(
            "qty and entry_price (or planned_size and planned_entry) are required",
            status_code=422,
        )

    trade_req = ManualTradeCreateRequest(
        account_id=str(plan["account_id"]),
        instrument_id=str(plan["instrument_id"]),
        direction=plan["side"],
        qty=qty,
        entry_price=entry_price,
        exit_price=payload.exit_price,
        open_time=payload.open_time,
        close_time=payload.close_time,
        commission=payload.commission,
        swap=payload.swap,
        other_fees=payload.other_fees,
        taxes=payload.taxes,
        trade_plan_id=plan_id,
        strategy_id=str(plan["strategy_id"]) if plan.get("strategy_id") is not None else None,
        planned_stop=plan.get("planned_stop"),
        planned_target=plan.get("planned_target"),
        initial_planned_risk=plan.get("planned_risk_amount"),
        setup=plan.get("setup", ""),
        notes=payload.notes or plan.get("thesis", ""),
        checklist_responses=[
            ChecklistResponseItem(**item) for item in plan.get("checklist_responses", [])
        ],
    )
    return await create_manual_trade(
        db,
        user_id=principal.user_id,
        payload=trade_req,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )
