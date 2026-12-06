from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel

from app.api.deps import (
    AuthenticatedPrincipal,
    get_app_settings,
    get_client_ip_hash,
    get_current_principal,
    get_db,
    get_request_id,
)
from app.core.config import Settings
from app.models.trade import (
    BulkTradeUpdateRequest,
    BulkTradeUpdateResponse,
    ExecutionInput,
    ExecutionPublic,
    ManualTradeCreateRequest,
    StrategyGroupCreateRequest,
    StrategyGroupPublic,
    TradeCommentCreateRequest,
    TradeListResponse,
    TradeRoundTripPublic,
    TradeUpdateRequest,
)
from app.services.trade_service import (
    add_execution_to_manual_trade,
    add_in_trade_comment,
    bulk_update_trades,
    create_manual_trade,
    create_strategy_group,
    delete_manual_trade,
    delete_strategy_group,
    get_trade_detail,
    list_strategy_groups,
    list_trades,
    list_user_tags,
    update_trade,
)

router = APIRouter(prefix="/trades", tags=["trades"])


class TradeDetailResponse(BaseModel):
    trade: TradeRoundTripPublic
    executions: list[ExecutionPublic]


@router.get("", response_model=TradeListResponse)
async def get_trades(
    account_id: str | None = Query(default=None),
    symbol: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    strategy_id: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> TradeListResponse:
    return await list_trades(
        db,
        user_id=principal.user_id,
        account_id=account_id,
        symbol=symbol,
        direction=direction,
        status_filter=status_filter,
        strategy_id=strategy_id,
        tag_value=tag,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.get("/tags", response_model=list[dict[str, str]])
async def get_tags(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[dict[str, str]]:
    return await list_user_tags(db, user_id=principal.user_id)


@router.get("/groups", response_model=list[StrategyGroupPublic])
async def get_strategy_groups(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[StrategyGroupPublic]:
    return await list_strategy_groups(db, user_id=principal.user_id)


@router.post("/groups", response_model=StrategyGroupPublic, status_code=status.HTTP_201_CREATED)
async def post_strategy_group(
    payload: StrategyGroupCreateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> StrategyGroupPublic:
    return await create_strategy_group(
        db,
        user_id=principal.user_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.delete("/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_strategy_group(
    group_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> None:
    await delete_strategy_group(
        db,
        user_id=principal.user_id,
        group_id=group_id,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.post("/bulk-update", response_model=BulkTradeUpdateResponse)
async def post_bulk_update_trades(
    payload: BulkTradeUpdateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> BulkTradeUpdateResponse:
    return await bulk_update_trades(
        db,
        user_id=principal.user_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.post("/manual", response_model=TradeRoundTripPublic, status_code=status.HTTP_201_CREATED)
async def post_manual_trade(
    payload: ManualTradeCreateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> TradeRoundTripPublic:
    return await create_manual_trade(
        db,
        user_id=principal.user_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.get("/{trade_id}", response_model=TradeDetailResponse)
async def get_trade(
    trade_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> TradeDetailResponse:
    trade, executions = await get_trade_detail(db, user_id=principal.user_id, trade_id=trade_id)
    return TradeDetailResponse(trade=trade, executions=executions)


@router.patch("/{trade_id}", response_model=TradeRoundTripPublic)
async def patch_trade(
    trade_id: str,
    payload: TradeUpdateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> TradeRoundTripPublic:
    return await update_trade(
        db,
        user_id=principal.user_id,
        trade_id=trade_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.post(
    "/{trade_id}/executions",
    response_model=TradeRoundTripPublic,
    status_code=status.HTTP_201_CREATED,
)
async def post_trade_execution(
    trade_id: str,
    payload: ExecutionInput,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> TradeRoundTripPublic:
    return await add_execution_to_manual_trade(
        db,
        user_id=principal.user_id,
        trade_id=trade_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.post(
    "/{trade_id}/comments",
    response_model=TradeRoundTripPublic,
    status_code=status.HTTP_201_CREATED,
)
async def post_trade_comment(
    trade_id: str,
    payload: TradeCommentCreateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> TradeRoundTripPublic:
    return await add_in_trade_comment(
        db,
        user_id=principal.user_id,
        trade_id=trade_id,
        payload=payload,
    )


@router.delete("/{trade_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_trade(
    trade_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> None:
    await delete_manual_trade(
        db,
        user_id=principal.user_id,
        trade_id=trade_id,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )
