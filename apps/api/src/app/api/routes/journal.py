from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import (
    AuthenticatedPrincipal,
    get_app_settings,
    get_client_ip_hash,
    get_current_principal,
    get_db,
    get_request_id,
)
from app.core.config import Settings
from app.models.journal import (
    CalendarMonthResponse,
    JournalEntryPublic,
    JournalEntryUpsertRequest,
)
from app.services.journal_service import (
    get_calendar_month,
    list_journal_entries,
    upsert_journal_entry,
)

router = APIRouter(tags=["journal"])


@router.get("/journal", response_model=list[JournalEntryPublic])
async def get_journal_entries(
    date_from: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_to: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[JournalEntryPublic]:
    return await list_journal_entries(
        db,
        user_id=principal.user_id,
        date_from=date_from,
        date_to=date_to,
    )


@router.put("/journal", response_model=JournalEntryPublic)
async def put_journal_entry(
    payload: JournalEntryUpsertRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> JournalEntryPublic:
    return await upsert_journal_entry(
        db,
        user_id=principal.user_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.get("/calendar", response_model=CalendarMonthResponse)
async def get_calendar(
    year: int = Query(ge=2000, le=2100),
    month: int = Query(ge=1, le=12),
    account_id: str | None = Query(default=None),
    timezone: str | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> CalendarMonthResponse:
    display_tz = timezone or str(principal.user_doc.get("timezone", "UTC"))
    return await get_calendar_month(
        db,
        user_id=principal.user_id,
        year=year,
        month=month,
        display_timezone=display_tz,
        account_id=account_id,
    )
