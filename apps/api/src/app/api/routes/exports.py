from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile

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
from app.services.account_service import DomainError
from app.services.backup_service import (
    BackupRestoreResult,
    BackupVerificationResult,
    create_encrypted_user_backup,
    decrypt_and_verify_backup,
    restore_encrypted_backup,
)
from app.services.journal_service import export_full_user_backup_json, export_trades_csv
from app.services.report_service import generate_performance_report

router = APIRouter(prefix="/exports", tags=["exports"])


@router.get("/trades.csv")
async def download_trades_csv(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> Response:
    csv_text = await export_trades_csv(db, user_id=principal.user_id)
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="trading-journal-trades.csv"'},
    )


@router.get("/backup.json")
async def download_backup_json(
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("export_backup")),
    db: Any = Depends(get_db),
) -> Response:
    json_text = await export_full_user_backup_json(db, user_id=principal.user_id)
    return Response(
        content=json_text,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="trading-journal-backup.json"'},
    )


@router.get("/backup.enc")
async def download_encrypted_backup(
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("export_backup")),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> Response:
    encrypted_bytes, sha256_hex = await create_encrypted_user_backup(
        db,
        user_id=principal.user_id,
        fernet_key=settings.credentials_encryption_key.get_secret_value(),
    )
    return Response(
        content=encrypted_bytes,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": 'attachment; filename="trading-journal-backup.json.gz.enc"',
            "X-Backup-SHA256": sha256_hex,
        },
    )


@router.post("/backup/verify", response_model=BackupVerificationResult)
async def verify_backup_archive(
    file: UploadFile = File(...),
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("export_backup")),
    settings: Settings = Depends(get_app_settings),
) -> BackupVerificationResult:
    raw = await read_upload_bytes_limited(
        file,
        max_bytes=50 * 1024 * 1024,
        error_message="Backup archive exceeds 50 MB limit",
    )
    _parsed, verification = decrypt_and_verify_backup(
        raw,
        fernet_key=settings.credentials_encryption_key.get_secret_value(),
    )
    if verification.user_id != str(principal.user_id):
        raise DomainError("Encrypted backup belongs to a different user", status_code=403)
    return verification


@router.post("/backup/restore", response_model=BackupRestoreResult)
async def restore_backup_archive(
    request: Request,
    file: UploadFile = File(...),
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("export_restore")),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> BackupRestoreResult:
    raw = await read_upload_bytes_limited(
        file,
        max_bytes=50 * 1024 * 1024,
        error_message="Backup archive exceeds 50 MB limit",
    )
    return await restore_encrypted_backup(
        db,
        encrypted_bytes=raw,
        fernet_key=settings.credentials_encryption_key.get_secret_value(),
        target_user_id=principal.user_id,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.get("/report.pdf")
async def download_performance_pdf(
    account_id: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    timezone: str | None = Query(default=None),
    reporting_currency: str | None = Query(default=None),
    group_multi_leg: bool = Query(default=False),
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("export_report")),
    db: Any = Depends(get_db),
) -> Response:
    pdf_bytes, _html = await generate_performance_report(
        db,
        user_id=principal.user_id,
        display_timezone=timezone or str(principal.user_doc.get("timezone", "UTC")),
        account_id=account_id,
        date_from=date_from,
        date_to=date_to,
        reporting_currency=reporting_currency,
        group_multi_leg=group_multi_leg,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="trading-journal-report.pdf"'},
    )


@router.get("/report.html")
async def view_printable_report(
    account_id: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    timezone: str | None = Query(default=None),
    reporting_currency: str | None = Query(default=None),
    group_multi_leg: bool = Query(default=False),
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("export_report")),
    db: Any = Depends(get_db),
) -> Response:
    _pdf, html_text = await generate_performance_report(
        db,
        user_id=principal.user_id,
        display_timezone=timezone or str(principal.user_doc.get("timezone", "UTC")),
        account_id=account_id,
        date_from=date_from,
        date_to=date_to,
        reporting_currency=reporting_currency,
        group_multi_leg=group_multi_leg,
    )
    return Response(content=html_text, media_type="text/html; charset=utf-8")
