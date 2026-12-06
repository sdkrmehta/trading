from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status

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
from app.models.imports import (
    DecimalFormat,
    ImportBatchPublic,
    ImportPreset,
    ImportPreviewResponse,
    StatementExpectedTotals,
)
from app.services.account_service import DomainError
from app.services.import_parser import MAX_IMPORT_BYTES
from app.services.import_service import (
    commit_import,
    list_import_batches,
    preview_import,
    rollback_import_batch,
)

router = APIRouter(prefix="/imports", tags=["imports"])


def _parse_json_mapping(raw_json: str | None) -> dict[str, str] | None:
    if not raw_json or not raw_json.strip():
        return None
    try:
        loaded = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise DomainError("Invalid mapping JSON", status_code=422) from exc
    if not isinstance(loaded, dict):
        raise DomainError("Column mapping must be a JSON object", status_code=422)
    return {str(k): str(v) for k, v in loaded.items() if v}


def _parse_expected_totals(raw_json: str | None) -> StatementExpectedTotals | None:
    if not raw_json or not raw_json.strip():
        return None
    try:
        loaded = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise DomainError("Invalid expected totals JSON", status_code=422) from exc
    if not isinstance(loaded, dict):
        raise DomainError("Expected totals must be a JSON object", status_code=422)
    filtered = {k: v for k, v in loaded.items() if v not in (None, "")}
    if not filtered:
        return None
    return StatementExpectedTotals(**filtered)


@router.post("/preview", response_model=ImportPreviewResponse)
async def post_import_preview(
    file: UploadFile = File(...),
    account_id: str = Form(...),
    preset: ImportPreset = Form("auto"),
    source_timezone: str = Form("UTC"),
    decimal_format: DecimalFormat = Form("dot"),
    sheet_name: str | None = Form(default=None),
    mapping_json: str | None = Form(default=None),
    expected_totals_json: str | None = Form(default=None),
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("import_preview")),
    db: Any = Depends(get_db),
) -> ImportPreviewResponse:
    raw_bytes = await read_upload_bytes_limited(
        file,
        max_bytes=MAX_IMPORT_BYTES,
        error_message="Import file exceeds 15 MB limit",
    )
    return await preview_import(
        db,
        user_id=principal.user_id,
        account_id=account_id,
        raw_bytes=raw_bytes,
        filename=file.filename or "import.csv",
        preset=preset,
        source_timezone=source_timezone,
        decimal_format=decimal_format,
        sheet_name=sheet_name,
        custom_mapping=_parse_json_mapping(mapping_json),
        expected_totals=_parse_expected_totals(expected_totals_json),
    )


@router.post("/commit", response_model=ImportBatchPublic, status_code=status.HTTP_201_CREATED)
async def post_import_commit(
    request: Request,
    file: UploadFile = File(...),
    account_id: str = Form(...),
    preset: ImportPreset = Form("auto"),
    source_timezone: str = Form("UTC"),
    decimal_format: DecimalFormat = Form("dot"),
    sheet_name: str | None = Form(default=None),
    mapping_json: str | None = Form(default=None),
    expected_totals_json: str | None = Form(default=None),
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("import_commit")),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> ImportBatchPublic:
    raw_bytes = await read_upload_bytes_limited(
        file,
        max_bytes=MAX_IMPORT_BYTES,
        error_message="Import file exceeds 15 MB limit",
    )
    return await commit_import(
        db,
        user_id=principal.user_id,
        account_id=account_id,
        raw_bytes=raw_bytes,
        filename=file.filename or "import.csv",
        preset=preset,
        source_timezone=source_timezone,
        decimal_format=decimal_format,
        sheet_name=sheet_name,
        custom_mapping=_parse_json_mapping(mapping_json),
        expected_totals=_parse_expected_totals(expected_totals_json),
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.get("/batches", response_model=list[ImportBatchPublic])
async def get_import_batches(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[ImportBatchPublic]:
    return await list_import_batches(db, user_id=principal.user_id)


@router.post("/batches/{batch_id}/rollback", response_model=ImportBatchPublic)
async def post_rollback_batch(
    batch_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> ImportBatchPublic:
    return await rollback_import_batch(
        db,
        user_id=principal.user_id,
        batch_id=batch_id,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )
