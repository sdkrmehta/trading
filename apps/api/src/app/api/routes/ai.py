from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import (
    AuthenticatedPrincipal,
    enforce_heavy_rate_limit,
    get_app_settings,
    get_client_ip_hash,
    get_current_principal,
    get_db,
    get_request_id,
)
from app.core.config import Settings
from app.models.ai import (
    AiConnectionTestResponse,
    AiReviewFeedbackRequest,
    AiReviewPublic,
    AiSettingsPublic,
    AiSettingsUpdateRequest,
    AiUsageSummaryPublic,
    AnalyzeTradeRequest,
    ApplyExtractionRequest,
    ApplyExtractionResponse,
    ExtractScreenshotRequest,
    JournalQaRequest,
    ProviderName,
    ReviewType,
    SummarizePeriodRequest,
)
from app.services.ai_gateway import AIProviderProtocol
from app.services.ai_service import (
    analyze_trade,
    answer_journal_question,
    apply_extraction_to_plan_or_trade,
    extract_screenshot,
    get_ai_settings_public,
    list_ai_reviews,
    submit_ai_review_feedback,
    summarize_period,
    test_ai_provider_connection,
    update_ai_settings,
)
from app.services.media_storage import ObjectStorageProtocol

router = APIRouter(prefix="/ai", tags=["ai"])


def get_ai_gateway(request: Request) -> AIProviderProtocol:
    gateway: AIProviderProtocol = request.app.state.ai_gateway
    return gateway


def get_object_storage(request: Request) -> ObjectStorageProtocol:
    storage: ObjectStorageProtocol = request.app.state.object_storage
    return storage


@router.get("/settings", response_model=AiSettingsPublic)
async def get_ai_settings(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> AiSettingsPublic:
    return await get_ai_settings_public(db, settings, user_id=principal.user_id)


@router.patch("/settings", response_model=AiSettingsPublic)
async def patch_ai_settings(
    payload: AiSettingsUpdateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> AiSettingsPublic:
    return await update_ai_settings(
        db,
        settings,
        user_id=principal.user_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.get("/usage", response_model=AiUsageSummaryPublic)
async def get_ai_usage(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> AiUsageSummaryPublic:
    pub = await get_ai_settings_public(db, settings, user_id=principal.user_id)
    return pub.usage


@router.post("/settings/test", response_model=AiConnectionTestResponse)
async def post_test_ai_connection(
    provider: ProviderName | None = Query(default=None),
    model: str | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("ai_test")),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
    gateway: AIProviderProtocol = Depends(get_ai_gateway),
) -> AiConnectionTestResponse:
    return await test_ai_provider_connection(
        db,
        settings,
        gateway,
        user_id=principal.user_id,
        provider_override=provider,
        model_override=model,
    )


@router.get("/reviews", response_model=list[AiReviewPublic])
async def get_reviews(
    trade_id: str | None = Query(default=None),
    review_type: ReviewType | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> list[AiReviewPublic]:
    return await list_ai_reviews(
        db,
        user_id=principal.user_id,
        trade_id=trade_id,
        review_type=review_type,
        limit=limit,
    )


@router.post("/reviews/{review_id}/feedback", response_model=AiReviewPublic)
async def post_review_feedback(
    review_id: str,
    payload: AiReviewFeedbackRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> AiReviewPublic:
    return await submit_ai_review_feedback(
        db,
        user_id=principal.user_id,
        review_id=review_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.post("/screenshots/extract", response_model=AiReviewPublic)
async def post_extract_screenshot(
    payload: ExtractScreenshotRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("ai_extract")),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
    storage: ObjectStorageProtocol = Depends(get_object_storage),
    gateway: AIProviderProtocol = Depends(get_ai_gateway),
) -> AiReviewPublic:
    return await extract_screenshot(
        db,
        storage,
        settings,
        gateway,
        user_id=principal.user_id,
        user_timezone=str(principal.user_doc.get("timezone", "UTC")),
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.post("/screenshots/apply", response_model=ApplyExtractionResponse)
async def post_apply_extraction(
    payload: ApplyExtractionRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> ApplyExtractionResponse:
    return await apply_extraction_to_plan_or_trade(
        db,
        user_id=principal.user_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.post("/trades/{trade_id}/review", response_model=AiReviewPublic)
async def post_analyze_trade(
    trade_id: str,
    payload: AnalyzeTradeRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("ai_review")),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
    storage: ObjectStorageProtocol = Depends(get_object_storage),
    gateway: AIProviderProtocol = Depends(get_ai_gateway),
) -> AiReviewPublic:
    return await analyze_trade(
        db,
        storage,
        settings,
        gateway,
        user_id=principal.user_id,
        user_timezone=str(principal.user_doc.get("timezone", "UTC")),
        trade_id=trade_id,
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.post("/summaries", response_model=AiReviewPublic)
async def post_summarize_period(
    payload: SummarizePeriodRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("ai_summary")),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
    gateway: AIProviderProtocol = Depends(get_ai_gateway),
) -> AiReviewPublic:
    return await summarize_period(
        db,
        settings,
        gateway,
        user_id=principal.user_id,
        user_timezone=str(principal.user_doc.get("timezone", "UTC")),
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )


@router.post("/qa", response_model=AiReviewPublic)
async def post_journal_qa(
    payload: JournalQaRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(enforce_heavy_rate_limit("ai_qa")),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
    gateway: AIProviderProtocol = Depends(get_ai_gateway),
) -> AiReviewPublic:
    return await answer_journal_question(
        db,
        settings,
        gateway,
        user_id=principal.user_id,
        user_timezone=str(principal.user_doc.get("timezone", "UTC")),
        payload=payload,
        request_id=get_request_id(request),
        ip_hash=get_client_ip_hash(request, settings),
    )
