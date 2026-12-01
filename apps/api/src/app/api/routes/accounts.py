from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, status

from app.api.deps import (
    AuthenticatedPrincipal,
    get_app_settings,
    get_client_ip_hash,
    get_current_principal,
    get_db,
    get_request_id,
)
from app.core.config import Settings
from app.models.account import AccountCreateRequest, AccountPublic, AccountUpdateRequest
from app.services.account_service import create_account, list_accounts, update_account

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get("", response_model=list[AccountPublic])
async def get_accounts(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[AccountPublic]:
    return await list_accounts(db, user_id=principal.user_id)


@router.post("", response_model=AccountPublic, status_code=status.HTTP_201_CREATED)
async def post_account(
    payload: AccountCreateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> AccountPublic:
    return await create_account(
        db,
        user_id=principal.user_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.patch("/{account_id}", response_model=AccountPublic)
async def patch_account(
    account_id: str,
    payload: AccountUpdateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> AccountPublic:
    return await update_account(
        db,
        user_id=principal.user_id,
        account_id=account_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )
