from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import AuthenticatedPrincipal, get_current_principal, get_db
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
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> Response:
    json_text = await export_full_user_backup_json(db, user_id=principal.user_id)
    return Response(
        content=json_text,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="trading-journal-backup.json"'},
    )


@router.get("/report.pdf")
async def download_performance_pdf(
    account_id: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    timezone: str | None = Query(default=None),
    reporting_currency: str | None = Query(default=None),
    group_multi_leg: bool = Query(default=False),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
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
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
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
