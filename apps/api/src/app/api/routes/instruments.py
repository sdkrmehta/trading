from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import AuthenticatedPrincipal, get_current_principal, get_db
from app.models.instrument import InstrumentCreateRequest, InstrumentPublic
from app.services.instrument_service import create_custom_instrument, list_instruments

router = APIRouter(prefix="/instruments", tags=["instruments"])


@router.get("", response_model=list[InstrumentPublic])
async def get_instruments(
    q: str | None = Query(default=None, max_length=40),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[InstrumentPublic]:
    return await list_instruments(db, user_id=principal.user_id, search=q)


@router.post("", response_model=InstrumentPublic, status_code=status.HTTP_201_CREATED)
async def post_custom_instrument(
    payload: InstrumentCreateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> InstrumentPublic:
    return await create_custom_instrument(db, user_id=principal.user_id, payload=payload)
