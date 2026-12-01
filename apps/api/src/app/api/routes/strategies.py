from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import (
    AuthenticatedPrincipal,
    get_app_settings,
    get_client_ip_hash,
    get_current_principal,
    get_db,
    get_request_id,
)
from app.core.config import Settings
from app.models.strategy import StrategyCreateRequest, StrategyPublic, StrategyUpdateRequest
from app.services.strategy_service import (
    create_new_strategy_version,
    create_strategy,
    list_strategies,
)

router = APIRouter(prefix="/strategies", tags=["strategies"])


@router.get("", response_model=list[StrategyPublic])
async def get_strategies(
    include_history: bool = Query(default=False),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[StrategyPublic]:
    return await list_strategies(
        db,
        user_id=principal.user_id,
        include_history=include_history,
    )


@router.post("", response_model=StrategyPublic, status_code=status.HTTP_201_CREATED)
async def post_strategy(
    payload: StrategyCreateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> StrategyPublic:
    return await create_strategy(
        db,
        user_id=principal.user_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.patch("/{strategy_id}", response_model=StrategyPublic)
async def patch_strategy(
    strategy_id: str,
    payload: StrategyUpdateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> StrategyPublic:
    return await create_new_strategy_version(
        db,
        user_id=principal.user_id,
        strategy_id=strategy_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )
