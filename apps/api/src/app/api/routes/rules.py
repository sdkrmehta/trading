from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import (
    AuthenticatedPrincipal,
    get_app_settings,
    get_client_ip_hash,
    get_current_principal,
    get_db,
    get_request_id,
)
from app.core.config import Settings
from app.models.rules import (
    CoachingLoopSummary,
    TradingRuleSetCreateRequest,
    TradingRuleSetPublic,
    TradingRuleSetUpdateRequest,
)
from app.services.rules_service import (
    create_rule_set,
    delete_rule_set,
    evaluate_coaching_loop,
    list_rule_sets,
    update_rule_set,
)

router = APIRouter(prefix="/rules", tags=["rules"])


@router.get("", response_model=list[TradingRuleSetPublic])
async def get_rules(
    account_id: str | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[TradingRuleSetPublic]:
    return await list_rule_sets(db, user_id=principal.user_id, account_id=account_id)


@router.post("", response_model=TradingRuleSetPublic, status_code=status.HTTP_201_CREATED)
async def post_rule(
    payload: TradingRuleSetCreateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> TradingRuleSetPublic:
    return await create_rule_set(
        db,
        user_id=principal.user_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.patch("/{rule_id}", response_model=TradingRuleSetPublic)
async def patch_rule(
    rule_id: str,
    payload: TradingRuleSetUpdateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> TradingRuleSetPublic:
    return await update_rule_set(
        db,
        user_id=principal.user_id,
        rule_id=rule_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_rule(
    rule_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> None:
    await delete_rule_set(
        db,
        user_id=principal.user_id,
        rule_id=rule_id,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.get("/evaluate", response_model=CoachingLoopSummary)
async def get_rules_evaluation(
    days: int = Query(default=30, ge=1, le=365),
    date_from: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_to: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    account_id: str | None = Query(default=None),
    timezone: str | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> CoachingLoopSummary:
    display_tz = timezone or str(principal.user_doc.get("timezone", "UTC"))
    return await evaluate_coaching_loop(
        db,
        user_id=principal.user_id,
        display_timezone=display_tz,
        days=days,
        date_from=date_from,
        date_to=date_to,
        account_id=account_id,
    )
