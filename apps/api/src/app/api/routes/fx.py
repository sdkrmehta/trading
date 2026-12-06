from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import AuthenticatedPrincipal, get_current_principal, get_db
from app.models.fx import FxRatePublic, FxRateUpsertRequest, FxSyncResponse
from app.services.fx_service import list_fx_rates, sync_frankfurter_rates, upsert_fx_rate

router = APIRouter(prefix="/fx-rates", tags=["fx-rates"])


@router.get("", response_model=list[FxRatePublic])
async def get_fx_rates(
    base_currency: str | None = Query(default=None),
    quote_currency: str | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[FxRatePublic]:
    return await list_fx_rates(
        db,
        user_id=principal.user_id,
        base_currency=base_currency,
        quote_currency=quote_currency,
    )


@router.post("", response_model=FxRatePublic, status_code=status.HTTP_201_CREATED)
async def post_fx_rate(
    payload: FxRateUpsertRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> FxRatePublic:
    return await upsert_fx_rate(db, payload=payload, user_id=principal.user_id)


@router.post("/sync", response_model=FxSyncResponse)
async def post_sync_fx_rates(
    request: Request,
    base_currency: str | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> FxSyncResponse:
    base = base_currency or str(principal.user_doc.get("base_currency", "USD"))
    transport = getattr(request.app.state, "fx_transport", None)
    scope_user_id = None if principal.user_doc.get("role") == "owner" else principal.user_id
    return await sync_frankfurter_rates(
        db,
        base_currency=base,
        user_id=scope_user_id,
        transport=transport,
    )
