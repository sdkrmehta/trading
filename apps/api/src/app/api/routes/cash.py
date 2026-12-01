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
from app.models.cash import CashMovementCreateRequest, CashMovementPublic
from app.services.journal_service import create_cash_movement, list_cash_movements

router = APIRouter(prefix="/cash-movements", tags=["cash-movements"])


@router.get("", response_model=list[CashMovementPublic])
async def get_cash_movements(
    account_id: str | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[CashMovementPublic]:
    return await list_cash_movements(db, user_id=principal.user_id, account_id=account_id)


@router.post("", response_model=CashMovementPublic, status_code=status.HTTP_201_CREATED)
async def post_cash_movement(
    payload: CashMovementCreateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> CashMovementPublic:
    return await create_cash_movement(
        db,
        user_id=principal.user_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )
