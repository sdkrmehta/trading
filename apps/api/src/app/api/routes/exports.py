from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response

from app.api.deps import AuthenticatedPrincipal, get_current_principal, get_db
from app.services.journal_service import export_full_user_backup_json, export_trades_csv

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
