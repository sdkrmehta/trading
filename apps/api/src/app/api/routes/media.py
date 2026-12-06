from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status

from app.api.deps import (
    AuthenticatedPrincipal,
    enforce_heavy_rate_limit,
    get_app_settings,
    get_client_ip_hash,
    get_current_principal,
    get_db,
    get_request_id,
    read_upload_bytes_limited,
)
from app.core.config import Settings
from app.models.media import MediaAssetPublic, ScreenshotStage
from app.services.media_service import (
    MAX_UPLOAD_BYTES,
    delete_media_asset,
    get_media_bytes,
    list_media_assets,
    upload_screenshot,
)
from app.services.media_storage import ObjectStorageProtocol

router = APIRouter(prefix="/media", tags=["media"])


def get_object_storage(request: Request) -> ObjectStorageProtocol:
    storage: ObjectStorageProtocol = request.app.state.object_storage
    return storage


@router.post("/upload", response_model=MediaAssetPublic, status_code=status.HTTP_201_CREATED)
async def post_upload_screenshot(
    request: Request,
    file: UploadFile = File(...),
    stage: ScreenshotStage = Form("post_trade"),
    trade_id: str | None = Form(default=None),
    trade_plan_id: str | None = Form(default=None),
    journal_entry_id: str | None = Form(default=None),
    strategy_id: str | None = Form(default=None),
    timeframe: str = Form(default=""),
    caption: str = Form(default=""),
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("media_upload")),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
    storage: ObjectStorageProtocol = Depends(get_object_storage),
) -> MediaAssetPublic:
    raw_bytes = await read_upload_bytes_limited(
        file,
        max_bytes=MAX_UPLOAD_BYTES,
        error_message="Screenshot exceeds 10 MB limit",
    )
    return await upload_screenshot(
        db,
        storage,
        user_id=principal.user_id,
        raw_bytes=raw_bytes,
        stage=stage,
        trade_id=trade_id,
        trade_plan_id=trade_plan_id,
        journal_entry_id=journal_entry_id,
        strategy_id=strategy_id,
        timeframe=timeframe,
        caption=caption,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.get("", response_model=list[MediaAssetPublic])
async def get_media_list(
    trade_id: str | None = Query(default=None),
    trade_plan_id: str | None = Query(default=None),
    journal_entry_id: str | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[MediaAssetPublic]:
    return await list_media_assets(
        db,
        user_id=principal.user_id,
        trade_id=trade_id,
        trade_plan_id=trade_plan_id,
        journal_entry_id=journal_entry_id,
    )


@router.get("/{media_id}/file")
async def get_media_file(
    media_id: str,
    variant: str = Query(default="original", pattern="^(original|thumbnail)$"),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
    storage: ObjectStorageProtocol = Depends(get_object_storage),
) -> Response:
    data, mime = await get_media_bytes(
        db,
        storage,
        user_id=principal.user_id,
        media_id=media_id,
        variant=variant,
    )
    return Response(
        content=data,
        media_type=mime,
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.delete("/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_media(
    media_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
    storage: ObjectStorageProtocol = Depends(get_object_storage),
) -> None:
    await delete_media_asset(
        db,
        storage,
        user_id=principal.user_id,
        media_id=media_id,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )
