from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx
from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile

from app.api.deps import (
    AuthenticatedPrincipal,
    get_app_settings,
    get_current_principal,
    get_db,
)
from app.core.config import Settings
from app.models.replay import (
    CandleBarPublic,
    CandleImportResponse,
    CandleSource,
    CandleTimeframe,
    ReplaySimulateRequest,
    ReplaySimulationResponse,
)
from app.services.account_service import DomainError
from app.services.replay_service import (
    fetch_exness_candles_for_trade,
    import_candles_csv,
    list_candles,
    run_trade_replay_simulation,
)

router = APIRouter(prefix="/replay", tags=["replay"])

_MAX_CANDLE_CSV_BYTES = 10 * 1024 * 1024


def _get_transport_factory(request: Request) -> Callable[[], httpx.AsyncBaseTransport] | None:
    factory: Callable[[], httpx.AsyncBaseTransport] | None = getattr(
        request.app.state,
        "exness_transport_factory",
        None,
    )
    return factory


@router.post("/candles/import", response_model=CandleImportResponse)
async def upload_candles_csv(
    symbol: str = Form(...),
    timeframe: CandleTimeframe = Form("15m"),
    source: CandleSource = Form("csv_import"),
    license_note: str = Form("User-imported OHLC CSV (personal historical data)"),
    timezone_name: str = Form("UTC"),
    file: UploadFile = File(...),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> CandleImportResponse:
    raw = await file.read()
    if len(raw) > _MAX_CANDLE_CSV_BYTES:
        raise DomainError("OHLC CSV exceeds 10 MB size limit", status_code=413)
    return await import_candles_csv(
        db,
        user_id=principal.user_id,
        symbol=symbol,
        timeframe=timeframe,
        source=source,
        license_note=license_note,
        raw_bytes=raw,
        timezone_name=timezone_name,
    )


@router.get("/candles", response_model=list[CandleBarPublic])
async def get_candles(
    symbol: str = Query(...),
    timeframe: CandleTimeframe = Query(default="15m"),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[CandleBarPublic]:
    return await list_candles(
        db,
        user_id=principal.user_id,
        symbol=symbol,
        timeframe=timeframe,
        start_time=start_time,
        end_time=end_time,
    )


@router.post("/trades/{trade_id}/exness-candles", response_model=CandleImportResponse)
async def sync_trade_exness_candles(
    trade_id: str,
    request: Request,
    timeframe: CandleTimeframe = Query(default="15m"),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> CandleImportResponse:
    return await fetch_exness_candles_for_trade(
        db,
        settings,
        user_id=principal.user_id,
        trade_id=trade_id,
        timeframe=timeframe,
        transport_factory=_get_transport_factory(request),
    )


@router.post("/trades/{trade_id}/simulate", response_model=ReplaySimulationResponse)
async def simulate_replay(
    trade_id: str,
    payload: ReplaySimulateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> ReplaySimulationResponse:
    return await run_trade_replay_simulation(
        db,
        user_id=principal.user_id,
        trade_id=trade_id,
        request=payload,
    )
