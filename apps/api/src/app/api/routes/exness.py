from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import (
    AuthenticatedPrincipal,
    get_app_settings,
    get_client_ip_hash,
    get_current_principal,
    get_db,
    get_request_id,
)
from app.connectors.exness.sync_service import (
    connect_exness_account,
    exness_account_status_to_public,
    get_data_quality_dashboard,
    get_exness_sync_health,
    revoke_exness_credentials,
    sync_exness_account,
    test_exness_connection,
)
from app.core.config import Settings
from app.models.exness import (
    DataQualityDashboardResponse,
    ExnessAccountStatusPublic,
    ExnessConnectionTestResponse,
    ExnessConnectRequest,
    ExnessSyncHealthResponse,
    SyncJobPublic,
)

router = APIRouter(tags=["connectors"])


def _get_transport_factory(request: Request) -> Callable[[], httpx.AsyncBaseTransport] | None:
    factory: Callable[[], httpx.AsyncBaseTransport] | None = getattr(
        request.app.state,
        "exness_transport_factory",
        None,
    )
    return factory


@router.get("/connectors/exness", response_model=list[ExnessAccountStatusPublic])
async def list_exness_accounts(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> list[ExnessAccountStatusPublic]:
    docs = (
        await db["broker_accounts"]
        .find({"user_id": principal.user_id, "broker": "exness"})
        .sort("created_at", -1)
        .to_list(length=100)
    )
    return [exness_account_status_to_public(d, settings=settings) for d in docs]


@router.post("/connectors/exness/connect", response_model=ExnessAccountStatusPublic)
async def post_connect_exness(
    payload: ExnessConnectRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> ExnessAccountStatusPublic:
    return await connect_exness_account(
        db,
        settings,
        user_id=principal.user_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.post(
    "/connectors/exness/{account_id}/test",
    response_model=ExnessConnectionTestResponse,
)
async def post_test_exness(
    account_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> ExnessConnectionTestResponse:
    return await test_exness_connection(
        db,
        settings,
        user_id=principal.user_id,
        account_id=account_id,
        transport_factory=_get_transport_factory(request),
    )


@router.post("/connectors/exness/{account_id}/sync", response_model=SyncJobPublic)
async def post_sync_exness(
    account_id: str,
    request: Request,
    full_sync: bool = Query(default=False),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> SyncJobPublic:
    return await sync_exness_account(
        db,
        settings,
        user_id=principal.user_id,
        account_id=account_id,
        full_sync=full_sync,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
        transport_factory=_get_transport_factory(request),
    )


@router.get("/connectors/exness/{account_id}/health", response_model=ExnessSyncHealthResponse)
async def get_sync_health(
    account_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> ExnessSyncHealthResponse:
    return await get_exness_sync_health(
        db, user_id=principal.user_id, account_id=account_id, settings=settings
    )


@router.delete(
    "/connectors/exness/{account_id}/credentials",
    response_model=ExnessAccountStatusPublic,
)
async def delete_exness_credentials(
    account_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> ExnessAccountStatusPublic:
    return await revoke_exness_credentials(
        db,
        user_id=principal.user_id,
        account_id=account_id,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.get("/quality", response_model=DataQualityDashboardResponse)
async def get_quality(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> DataQualityDashboardResponse:
    return await get_data_quality_dashboard(db, user_id=principal.user_id)
