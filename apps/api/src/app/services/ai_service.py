from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo

from bson import ObjectId
from bson.decimal128 import Decimal128

from app.core.config import Settings
from app.core.decimal_utils import decimal_to_str, to_decimal, to_decimal128
from app.core.security import SecretBox
from app.models.ai import (
    AiConnectionTestResponse,
    AiReviewFeedback,
    AiReviewFeedbackRequest,
    AiReviewPublic,
    AiSettingsPublic,
    AiSettingsUpdateRequest,
    AiUsageSummaryPublic,
    AnalyzeTradeRequest,
    ApplyExtractionRequest,
    ApplyExtractionResponse,
    EvidenceRef,
    ExtractScreenshotRequest,
    JournalQaQueryPlan,
    JournalQaRequest,
    JournalQaResponseReport,
    ProviderName,
    ReviewType,
    ScreenshotExtractionData,
    SessionSummaryReport,
    SummarizePeriodRequest,
    TokenUsageMetrics,
    TradeReviewReport,
)
from app.models.plan import TradePlanCreateRequest, TradePlanUpdateRequest
from app.models.trade import TradeUpdateRequest
from app.services.account_service import DomainError, get_user_account, parse_oid
from app.services.ai_gateway import (
    AIProviderProtocol,
    GatewayImagePart,
    normalize_model_name,
)
from app.services.ai_redaction import (
    MAX_IMAGES_PER_REVIEW,
    prepare_vision_derivative,
    redact_context_payload,
    wrap_untrusted_text,
)
from app.services.analytics_engine import (
    _classify_session_utc,
    _trade_open_utc,
    build_risk_execution_analytics,
    build_strategy_analytics,
    build_time_analytics,
    compute_equity_and_kpis,
)
from app.services.analytics_service import _load_analytics_context
from app.services.audit_service import record_audit_event
from app.services.instrument_service import list_instruments
from app.services.media_storage import ObjectStorageProtocol
from app.services.plan_service import create_plan, update_plan
from app.services.trade_service import get_trade_detail, update_trade

_STAGE_PRIORITY = {
    "entry": 0,
    "pre_trade": 1,
    "in_trade": 2,
    "exit": 3,
    "post_trade": 4,
}
_WEEKDAY_FULL = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_AI_BUDGET_LOCK = asyncio.Lock()
_INFLIGHT_AI_RESERVATIONS: dict[str, Decimal] = {}
_ESTIMATED_CALL_RESERVE_USD = Decimal("0.005")


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal128):
        return decimal_to_str(value)
    if isinstance(value, Decimal):
        return decimal_to_str(value)
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
        return dt.astimezone(UTC).isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


def _compute_input_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(_json_safe(payload), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _review_doc_to_public(doc: dict[str, Any], *, cached: bool = False) -> AiReviewPublic:
    usage = doc.get("token_usage") or {}
    return AiReviewPublic(
        id=str(doc["_id"]),
        user_id=str(doc["user_id"]),
        review_type=doc["review_type"],
        schema_version=doc.get("schema_version", "1.0.0"),
        provider=doc["provider"],
        model=doc["model"],
        status=doc["status"],
        cached=cached,
        trade_ids=[str(tid) for tid in doc.get("trade_ids", [])],
        media_ids=[str(mid) for mid in doc.get("media_ids", [])],
        input_hash=doc["input_hash"],
        redactions_applied=list(doc.get("redactions_applied", [])),
        output_json=dict(doc.get("output_json", {})),
        token_usage=TokenUsageMetrics(
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
            total_tokens=int(usage.get("total_tokens", 0)),
            estimated_cost_usd=to_decimal("0")
            if cached
            else to_decimal(usage.get("estimated_cost_usd", "0")),
        ),
        error_message=doc.get("error_message"),
        feedback=(
            AiReviewFeedback.model_validate(doc["feedback"])
            if doc.get("feedback") is not None
            else None
        ),
        created_at=doc["created_at"],
    )


def _get_provider_base_url(settings: Settings, provider: ProviderName) -> str:
    if provider == "gemini":
        return settings.gemini_api_base_url
    if provider == "groq":
        return settings.groq_api_base_url
    return settings.openrouter_api_base_url


def _resolve_provider_key(
    *,
    provider: ProviderName,
    user_settings_doc: dict[str, Any] | None,
    settings: Settings,
) -> tuple[str | None, str | None, Literal["db", "env", "none"]]:
    box = SecretBox(settings.credentials_encryption_key.get_secret_value())
    db_field = f"encrypted_{provider}_key"
    if user_settings_doc and user_settings_doc.get(db_field):
        plaintext = box.decrypt_secret(str(user_settings_doc[db_field]))
        return plaintext, SecretBox.mask_secret(plaintext), "db"

    env_secret = {
        "gemini": settings.gemini_api_key,
        "groq": settings.groq_api_key,
        "openrouter": settings.openrouter_api_key,
    }[provider]
    if env_secret is not None and env_secret.get_secret_value().strip():
        plaintext = env_secret.get_secret_value().strip()
        return plaintext, SecretBox.mask_secret(plaintext), "env"

    return None, None, "none"


async def _compute_usage_summary(
    db: Any,
    *,
    user_id: ObjectId,
    daily_cap: Decimal,
    monthly_cap: Decimal,
) -> AiUsageSummaryPublic:
    now = datetime.now(UTC)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = day_start.replace(day=1)

    docs = await db["ai_reviews"].find({"user_id": user_id, "status": "succeeded"}).to_list(
        length=50000
    )
    usage_events = await db["ai_usage_events"].find({"user_id": user_id}).to_list(length=50000)
    daily_spend = Decimal("0")
    monthly_spend = Decimal("0")
    total_in = 0
    total_out = 0
    total_tok = 0
    cached_hits = 0

    for doc in [*docs, *usage_events]:
        usage = doc.get("token_usage") or {}
        cost = to_decimal(usage.get("estimated_cost_usd", "0"))
        created = doc["created_at"]
        if isinstance(created, datetime) and created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        if created >= month_start:
            monthly_spend += cost
        if created >= day_start:
            daily_spend += cost
        total_in += int(usage.get("input_tokens", 0))
        total_out += int(usage.get("output_tokens", 0))
        total_tok += int(usage.get("total_tokens", 0))
        cached_hits += int(doc.get("cache_hit_count", 0))

    return AiUsageSummaryPublic(
        daily_spend_usd=daily_spend,
        daily_cap_usd=daily_cap,
        monthly_spend_usd=monthly_spend,
        monthly_cap_usd=monthly_cap,
        total_reviews=len(docs),
        cached_hits=cached_hits,
        total_input_tokens=total_in,
        total_output_tokens=total_out,
        total_tokens=total_tok,
    )


async def _load_effective_ai_config(
    db: Any,
    settings: Settings,
    *,
    user_id: ObjectId,
    provider_override: ProviderName | None = None,
    model_override: str | None = None,
) -> tuple[ProviderName, str, str, Decimal, Decimal, dict[str, Any] | None]:
    doc = await db["user_ai_settings"].find_one({"user_id": user_id})
    default_prov = (
        doc["default_provider"]
        if doc and doc.get("default_provider")
        else settings.ai_default_provider
    )
    provider: ProviderName = provider_override or default_prov
    same_saved_provider = doc is not None and (
        provider_override is None or provider_override == doc.get("default_provider")
    )
    if model_override:
        model_candidate = model_override
    elif doc and doc.get("default_model") and same_saved_provider:
        model_candidate = str(doc["default_model"])
    elif provider == settings.ai_default_provider:
        model_candidate = settings.ai_default_model
    else:
        model_candidate = ""

    model = normalize_model_name(provider, model_candidate)
    daily_cap = (
        to_decimal(doc["daily_cost_cap_usd"])
        if doc and doc.get("daily_cost_cap_usd") is not None
        else to_decimal(settings.ai_daily_cost_cap_usd)
    )
    monthly_cap = (
        to_decimal(doc["monthly_cost_cap_usd"])
        if doc and doc.get("monthly_cost_cap_usd") is not None
        else to_decimal(settings.ai_monthly_cost_cap_usd)
    )
    api_key, _masked, _source = _resolve_provider_key(
        provider=provider, user_settings_doc=doc, settings=settings
    )
    if not api_key:
        raise DomainError(
            f"No API key configured for {provider}. Add one in Settings or .env.",
            status_code=422,
        )
    return provider, model, api_key, daily_cap, monthly_cap, doc


async def _enforce_spend_caps(
    db: Any,
    *,
    user_id: ObjectId,
    daily_cap: Decimal,
    monthly_cap: Decimal,
    extra_inflight: Decimal = Decimal("0"),
) -> AiUsageSummaryPublic:
    usage = await _compute_usage_summary(
        db, user_id=user_id, daily_cap=daily_cap, monthly_cap=monthly_cap
    )
    if daily_cap == Decimal("0") or (usage.daily_spend_usd + extra_inflight) >= daily_cap:
        raise DomainError(
            f"Daily AI spend cap (${decimal_to_str(daily_cap)}) reached. Increase cap in Settings.",
            status_code=429,
        )
    if monthly_cap == Decimal("0") or (usage.monthly_spend_usd + extra_inflight) >= monthly_cap:
        raise DomainError(
            (
                f"Monthly AI spend cap (${decimal_to_str(monthly_cap)}) reached. "
                "Increase cap in Settings."
            ),
            status_code=429,
        )
    return usage


@asynccontextmanager
async def _ai_spend_guard(
    db: Any,
    *,
    user_id: ObjectId,
    daily_cap: Decimal,
    monthly_cap: Decimal,
) -> AsyncIterator[None]:
    """Atomically verify spend caps and hold an in-flight reservation across an LLM call."""
    uid = str(user_id)
    reserved = Decimal("0")
    async with _AI_BUDGET_LOCK:
        inflight = _INFLIGHT_AI_RESERVATIONS.get(uid, Decimal("0"))
        usage = await _enforce_spend_caps(
            db,
            user_id=user_id,
            daily_cap=daily_cap,
            monthly_cap=monthly_cap,
            extra_inflight=inflight,
        )
        headroom = min(
            daily_cap - (usage.daily_spend_usd + inflight),
            monthly_cap - (usage.monthly_spend_usd + inflight),
        )
        reserved = min(_ESTIMATED_CALL_RESERVE_USD, max(Decimal("0.0001"), headroom))
        _INFLIGHT_AI_RESERVATIONS[uid] = inflight + reserved
    try:
        yield
    finally:
        async with _AI_BUDGET_LOCK:
            remaining = _INFLIGHT_AI_RESERVATIONS.get(uid, Decimal("0")) - reserved
            if remaining <= Decimal("0"):
                _INFLIGHT_AI_RESERVATIONS.pop(uid, None)
            else:
                _INFLIGHT_AI_RESERVATIONS[uid] = remaining


async def get_ai_settings_public(
    db: Any,
    settings: Settings,
    *,
    user_id: ObjectId,
) -> AiSettingsPublic:
    doc = await db["user_ai_settings"].find_one({"user_id": user_id})
    provider: ProviderName = (
        doc["default_provider"]
        if doc and doc.get("default_provider")
        else settings.ai_default_provider
    )
    raw_model = doc.get("default_model") if doc else settings.ai_default_model
    model = normalize_model_name(provider, raw_model)
    daily_cap = (
        to_decimal(doc["daily_cost_cap_usd"])
        if doc and doc.get("daily_cost_cap_usd") is not None
        else to_decimal(settings.ai_daily_cost_cap_usd)
    )
    monthly_cap = (
        to_decimal(doc["monthly_cost_cap_usd"])
        if doc and doc.get("monthly_cost_cap_usd") is not None
        else to_decimal(settings.ai_monthly_cost_cap_usd)
    )

    g_key, g_mask, g_src = _resolve_provider_key(
        provider="gemini", user_settings_doc=doc, settings=settings
    )
    q_key, q_mask, q_src = _resolve_provider_key(
        provider="groq", user_settings_doc=doc, settings=settings
    )
    o_key, o_mask, o_src = _resolve_provider_key(
        provider="openrouter", user_settings_doc=doc, settings=settings
    )
    usage = await _compute_usage_summary(
        db, user_id=user_id, daily_cap=daily_cap, monthly_cap=monthly_cap
    )
    return AiSettingsPublic(
        default_provider=provider,
        default_model=model,
        daily_cost_cap_usd=daily_cap,
        monthly_cost_cap_usd=monthly_cap,
        has_gemini_key=bool(g_key),
        gemini_key_masked=g_mask,
        gemini_key_source=g_src,
        has_groq_key=bool(q_key),
        groq_key_masked=q_mask,
        groq_key_source=q_src,
        has_openrouter_key=bool(o_key),
        openrouter_key_masked=o_mask,
        openrouter_key_source=o_src,
        usage=usage,
        updated_at=doc.get("updated_at") if doc else None,
    )


async def update_ai_settings(
    db: Any,
    settings: Settings,
    *,
    user_id: ObjectId,
    payload: AiSettingsUpdateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> AiSettingsPublic:
    now = datetime.now(UTC)
    existing = await db["user_ai_settings"].find_one({"user_id": user_id})
    box = SecretBox(settings.credentials_encryption_key.get_secret_value())

    updates: dict[str, Any] = {
        "default_provider": payload.default_provider,
        "default_model": normalize_model_name(payload.default_provider, payload.default_model),
        "daily_cost_cap_usd": to_decimal128(payload.daily_cost_cap_usd),
        "monthly_cost_cap_usd": to_decimal128(payload.monthly_cost_cap_usd),
        "updated_at": now,
    }

    for prov in ("gemini", "groq", "openrouter"):
        db_field = f"encrypted_{prov}_key"
        raw_val = getattr(payload, f"{prov}_api_key")
        clear_flag = getattr(payload, f"clear_{prov}_key")
        if clear_flag:
            updates[db_field] = None
        elif raw_val is not None and raw_val.strip():
            updates[db_field] = box.encrypt_secret(raw_val.strip())
        elif existing and db_field in existing:
            updates[db_field] = existing[db_field]

    if existing is None:
        await db["user_ai_settings"].insert_one(
            {
                "user_id": user_id,
                **updates,
                "created_at": now,
            }
        )
    else:
        await db["user_ai_settings"].update_one({"_id": existing["_id"]}, {"$set": updates})

    await record_audit_event(
        db,
        user_id=user_id,
        action="ai.settings_updated",
        resource_type="user_ai_settings",
        resource_id=str(user_id),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={
            "default_provider": payload.default_provider,
            "default_model": updates["default_model"],
        },
    )
    return await get_ai_settings_public(db, settings, user_id=user_id)


async def test_ai_provider_connection(
    db: Any,
    settings: Settings,
    gateway: AIProviderProtocol,
    *,
    user_id: ObjectId,
    provider_override: ProviderName | None = None,
    model_override: str | None = None,
) -> AiConnectionTestResponse:
    from pydantic import BaseModel, ConfigDict

    class _PingSchema(BaseModel):
        model_config = ConfigDict(extra="forbid")
        status: str
        note: str

    provider, model, api_key, daily_cap, monthly_cap, _doc = await _load_effective_ai_config(
        db,
        settings,
        user_id=user_id,
        provider_override=provider_override,
        model_override=model_override,
    )
    started = time.monotonic()
    async with _ai_spend_guard(
        db,
        user_id=user_id,
        daily_cap=daily_cap,
        monthly_cap=monthly_cap,
    ):
        res = await gateway.generate_json(
            provider=provider,
            model=model,
            api_key=api_key,
            base_url=_get_provider_base_url(settings, provider),
            system_instruction=(
                "Respond with JSON status='ok' and a short readiness confirmation note."
            ),
            user_prompt="Verify structured JSON readiness.",
            schema_model=_PingSchema,
            timeout_seconds=settings.ai_request_timeout_seconds,
        )
        await db["ai_usage_events"].insert_one(
            {
                "user_id": user_id,
                "provider": provider,
                "model": res.model_used,
                "event_type": "connection_test",
                "token_usage": {
                    "input_tokens": res.token_usage.input_tokens,
                    "output_tokens": res.token_usage.output_tokens,
                    "total_tokens": res.token_usage.total_tokens,
                    "estimated_cost_usd": to_decimal128(res.token_usage.estimated_cost_usd),
                },
                "created_at": datetime.now(UTC),
            }
        )
    latency_ms = max(1, int((time.monotonic() - started) * 1000))
    return AiConnectionTestResponse(
        ok=True,
        provider=provider,
        model=res.model_used,
        latency_ms=latency_ms,
        message=str(res.data.get("note") or f"{provider}/{res.model_used} responded cleanly."),
        token_usage=res.token_usage,
    )


async def list_ai_reviews(
    db: Any,
    *,
    user_id: ObjectId,
    trade_id: str | None = None,
    review_type: ReviewType | None = None,
    limit: int = 30,
) -> list[AiReviewPublic]:
    query: dict[str, Any] = {"user_id": user_id}
    if trade_id:
        query["trade_ids"] = parse_oid(trade_id, "trade_id")
    if review_type:
        query["review_type"] = review_type
    docs = (
        await db["ai_reviews"]
        .find(query)
        .sort("created_at", -1)
        .limit(limit)
        .to_list(length=limit)
    )
    return [_review_doc_to_public(d) for d in docs]


async def _find_cached_review(
    db: Any,
    *,
    user_id: ObjectId,
    input_hash: str,
) -> AiReviewPublic | None:
    doc = await db["ai_reviews"].find_one(
        {"user_id": user_id, "input_hash": input_hash, "status": "succeeded"}
    )
    if doc is None:
        return None
    await db["ai_reviews"].update_one(
        {"_id": doc["_id"]},
        {"$set": {"cache_hit_count": int(doc.get("cache_hit_count", 0)) + 1}},
    )
    return _review_doc_to_public(doc, cached=True)


async def _persist_review(
    db: Any,
    *,
    user_id: ObjectId,
    review_type: ReviewType,
    schema_version: str,
    provider: ProviderName,
    model: str,
    trade_ids: list[ObjectId],
    media_ids: list[ObjectId],
    input_hash: str,
    redactions_applied: list[str],
    output_json: dict[str, Any],
    token_usage: TokenUsageMetrics,
) -> AiReviewPublic:
    now = datetime.now(UTC)
    doc: dict[str, Any] = {
        "user_id": user_id,
        "review_type": review_type,
        "schema_version": schema_version,
        "provider": provider,
        "model": model,
        "status": "succeeded",
        "trade_ids": trade_ids,
        "media_ids": media_ids,
        "input_hash": input_hash,
        "redactions_applied": redactions_applied,
        "output_json": output_json,
        "token_usage": {
            "input_tokens": token_usage.input_tokens,
            "output_tokens": token_usage.output_tokens,
            "total_tokens": token_usage.total_tokens,
            "estimated_cost_usd": to_decimal128(token_usage.estimated_cost_usd),
        },
        "cache_hit_count": 0,
        "error_message": None,
        "created_at": now,
    }
    res = await db["ai_reviews"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return _review_doc_to_public(doc, cached=False)


async def extract_screenshot(
    db: Any,
    storage: ObjectStorageProtocol,
    settings: Settings,
    gateway: AIProviderProtocol,
    *,
    user_id: ObjectId,
    user_timezone: str,
    payload: ExtractScreenshotRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> AiReviewPublic:
    media_oid = parse_oid(payload.media_id, "media_id")
    media_doc = await db["media_assets"].find_one({"_id": media_oid, "user_id": user_id})
    if media_doc is None:
        raise DomainError("Screenshot not found", status_code=404)

    linked_trade_id = payload.trade_id or (
        str(media_doc["trade_id"]) if media_doc.get("trade_id") is not None else None
    )
    linked_plan_id = payload.trade_plan_id or (
        str(media_doc["trade_plan_id"]) if media_doc.get("trade_plan_id") is not None else None
    )

    forbidden_tokens: list[str] = []
    broker_facts: dict[str, Any] = {}
    trade_oids: list[ObjectId] = []
    account_timezone = "UTC"

    if linked_trade_id:
        trade_pub, executions_pub = await get_trade_detail(
            db, user_id=user_id, trade_id=linked_trade_id
        )
        trade_oids.append(ObjectId(trade_pub.id))
        acct_doc = await get_user_account(db, user_id=user_id, account_id=trade_pub.account_id)
        account_timezone = str(acct_doc.get("timezone", "UTC"))
        if acct_doc.get("external_account_id"):
            forbidden_tokens.append(str(acct_doc["external_account_id"]))
        broker_facts = {
            "trade_id": trade_pub.id,
            "symbol": trade_pub.symbol,
            "direction": trade_pub.direction,
            "status": trade_pub.status,
            "provenance": trade_pub.provenance,
            "avg_entry_price": decimal_to_str(trade_pub.avg_entry_price),
            "avg_exit_price": decimal_to_str(trade_pub.avg_exit_price)
            if trade_pub.avg_exit_price is not None
            else None,
            "planned_stop": decimal_to_str(trade_pub.planned_stop)
            if trade_pub.planned_stop is not None
            else None,
            "planned_target": decimal_to_str(trade_pub.planned_target)
            if trade_pub.planned_target is not None
            else None,
            "open_time_utc": trade_pub.open_time.isoformat(),
            "close_time_utc": trade_pub.close_time.isoformat() if trade_pub.close_time else None,
            "execution_count": len(executions_pub),
        }

    provider, model, api_key, daily_cap, monthly_cap, _cfg_doc = await _load_effective_ai_config(
        db,
        settings,
        user_id=user_id,
        provider_override=payload.provider,
        model_override=payload.model,
    )

    caption_wrapped, cap_redacted = wrap_untrusted_text(
        "SCREENSHOT_CAPTION", media_doc.get("caption", ""), forbidden_tokens=forbidden_tokens
    )
    raw_context = {
        "media_id": str(media_oid),
        "stage": media_doc.get("stage", "post_trade"),
        "declared_timeframe": media_doc.get("timeframe", ""),
        "user_display_timezone": user_timezone,
        "account_timezone": account_timezone,
        "caption_block": caption_wrapped,
        "linked_plan_id": linked_plan_id,
        "verified_trade_facts": broker_facts,
    }
    redacted_ctx, redactions = redact_context_payload(
        raw_context, forbidden_tokens=forbidden_tokens
    )
    if cap_redacted and "redacted_caption_sensitive_text" not in redactions:
        redactions.append("redacted_caption_sensitive_text")

    input_hash = _compute_input_hash(
        {
            "review_type": "screenshot_extract",
            "schema_version": "1.0.0",
            "provider": provider,
            "model": model,
            "sha256_hash": media_doc["sha256_hash"],
            "context": redacted_ctx,
        }
    )
    if not payload.force_refresh:
        cached = await _find_cached_review(db, user_id=user_id, input_hash=input_hash)
        if cached is not None:
            return cached

    async with _ai_spend_guard(
        db,
        user_id=user_id,
        daily_cap=daily_cap,
        monthly_cap=monthly_cap,
    ):
        raw_bytes = await storage.get_bytes(media_doc["object_key"])
        vision_bytes, vision_mime = prepare_vision_derivative(raw_bytes)

        system_instruction = (
            "You are an objective trading chart screenshot analyst. Extract candidate symbol, "
            "direction (long or short), timeframe, chart timestamps, and candidate entry/stop-loss/"
            "take-profit/exit price levels visible on the image. Compare chart timestamps against "
            "user_display_timezone and account_timezone and set timezone_warning when ambiguous "
            "or mismatched. Cross-check extracted levels against verified_trade_facts without "
            "modifying broker numbers. Mark extracted fields needs_confirmation=true."
        )
        user_prompt = (
            "Analyze the attached trading chart screenshot and produce "
            "ScreenshotExtractionData JSON.\n"
            f"CONTEXT_JSON: {json.dumps(redacted_ctx, separators=(',', ':'))}"
        )

        res = await gateway.generate_json(
            provider=provider,
            model=model,
            api_key=api_key,
            base_url=_get_provider_base_url(settings, provider),
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            schema_model=ScreenshotExtractionData,
            images=[GatewayImagePart(data=vision_bytes, mime_type=vision_mime)],
            timeout_seconds=settings.ai_request_timeout_seconds,
        )

        output = dict(res.data)
        output["media_id"] = str(media_oid)
        output["schema_version"] = "1.0.0"

        saved = await _persist_review(
            db,
            user_id=user_id,
            review_type="screenshot_extract",
            schema_version="1.0.0",
            provider=provider,
            model=res.model_used,
            trade_ids=trade_oids,
            media_ids=[media_oid],
            input_hash=input_hash,
            redactions_applied=redactions,
            output_json=output,
            token_usage=res.token_usage,
        )
    await record_audit_event(
        db,
        user_id=user_id,
        action="ai.screenshot_extracted",
        resource_type="ai_review",
        resource_id=saved.id,
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"media_id": str(media_oid), "provider": provider, "model": res.model_used},
    )
    return saved


async def apply_extraction_to_plan_or_trade(
    db: Any,
    *,
    user_id: ObjectId,
    payload: ApplyExtractionRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> ApplyExtractionResponse:
    media_oid = parse_oid(payload.media_id, "media_id")
    media_doc = await db["media_assets"].find_one({"_id": media_oid, "user_id": user_id})
    if media_doc is None:
        raise DomainError("Screenshot not found", status_code=404)

    # Case 1: Update non-execution planned levels/timeframe/notes on an existing trade.
    # Broker executions, fill prices, commission/swap, and net_pnl are NEVER altered.
    if payload.trade_id:
        trade_update = TradeUpdateRequest(
            timeframe=payload.timeframe,
            planned_stop=payload.planned_stop,
            planned_target=payload.planned_target,
            notes=payload.notes.strip() or None,
        )
        updated = await update_trade(
            db,
            user_id=user_id,
            trade_id=payload.trade_id,
            payload=trade_update,
            request_id=request_id,
            ip_hash=ip_hash,
        )
        await record_audit_event(
            db,
            user_id=user_id,
            action="ai.extraction_applied",
            resource_type="trade",
            resource_id=updated.id,
            request_id=request_id,
            ip_hash=ip_hash,
            metadata={"media_id": payload.media_id, "target": "trade_metadata"},
        )
        return ApplyExtractionResponse(
            target_type="trade_metadata",
            target_id=updated.id,
            message="Confirmed levels saved to trade metadata without altering executions.",
        )

    # Case 2: Update an existing trade plan.
    if payload.trade_plan_id:
        plan_update = TradePlanUpdateRequest(
            side=payload.direction,
            planned_entry=payload.planned_entry,
            planned_stop=payload.planned_stop,
            planned_target=payload.planned_target,
            market_context=payload.notes.strip() or None,
        )
        updated_plan = await update_plan(
            db,
            user_id=user_id,
            plan_id=payload.trade_plan_id,
            payload=plan_update,
            request_id=request_id,
            ip_hash=ip_hash,
        )
        if media_doc.get("trade_plan_id") is None:
            await db["media_assets"].update_one(
                {"_id": media_oid, "user_id": user_id},
                {"$set": {"trade_plan_id": ObjectId(updated_plan.id)}},
            )
        await record_audit_event(
            db,
            user_id=user_id,
            action="ai.extraction_applied",
            resource_type="trade_plan",
            resource_id=updated_plan.id,
            request_id=request_id,
            ip_hash=ip_hash,
            metadata={"media_id": payload.media_id, "target": "trade_plan"},
        )
        return ApplyExtractionResponse(
            target_type="trade_plan",
            target_id=updated_plan.id,
            message="Confirmed screenshot levels updated on trade plan.",
        )

    # Case 3: Create a new Draft Trade Plan from confirmed vision extraction.
    if not payload.symbol or payload.direction is None:
        raise DomainError(
            "symbol and direction are required to create a draft trade plan",
            status_code=422,
        )

    account_id = payload.account_id
    if not account_id:
        acct_docs = await db["broker_accounts"].find({"user_id": user_id}).to_list(length=5)
        if not acct_docs:
            raise DomainError(
                "Create a trading account first before saving a draft plan", status_code=422
            )
        account_id = str(acct_docs[0]["_id"])

    matches = await list_instruments(db, user_id=user_id, search=payload.symbol.strip())
    needle = payload.symbol.strip().upper()
    chosen = next(
        (m for m in matches if m.canonical_symbol.upper() == needle),
        matches[0] if matches else None,
    )
    if chosen is None:
        raise DomainError(
            f"Instrument '{payload.symbol}' not found in instruments library",
            status_code=422,
        )

    thesis_text = payload.notes.strip() or (
        f"Draft from confirmed chart screenshot ({payload.timeframe or 'unspecified TF'})"
    )
    created_plan = await create_plan(
        db,
        user_id=user_id,
        payload=TradePlanCreateRequest(
            account_id=account_id,
            instrument_id=chosen.id,
            side=payload.direction,
            thesis=thesis_text,
            market_context=f"Source screenshot {payload.media_id}",
            planned_entry=payload.planned_entry,
            planned_stop=payload.planned_stop,
            planned_target=payload.planned_target,
            status="draft",
        ),
        request_id=request_id,
        ip_hash=ip_hash,
    )
    await db["media_assets"].update_one(
        {"_id": media_oid, "user_id": user_id},
        {"$set": {"trade_plan_id": ObjectId(created_plan.id)}},
    )
    await record_audit_event(
        db,
        user_id=user_id,
        action="ai.extraction_applied",
        resource_type="trade_plan",
        resource_id=created_plan.id,
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"media_id": payload.media_id, "target": "draft_plan"},
    )
    return ApplyExtractionResponse(
        target_type="draft_plan",
        target_id=created_plan.id,
        message=f"Draft trade plan created for {created_plan.symbol} ({created_plan.side}).",
    )


async def analyze_trade(
    db: Any,
    storage: ObjectStorageProtocol,
    settings: Settings,
    gateway: AIProviderProtocol,
    *,
    user_id: ObjectId,
    user_timezone: str,
    trade_id: str,
    payload: AnalyzeTradeRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> AiReviewPublic:
    trade_pub, executions_pub = await get_trade_detail(db, user_id=user_id, trade_id=trade_id)
    trade_oid = ObjectId(trade_pub.id)
    acct_doc = await get_user_account(db, user_id=user_id, account_id=trade_pub.account_id)

    forbidden_tokens: list[str] = []
    if acct_doc.get("external_account_id"):
        forbidden_tokens.append(str(acct_doc["external_account_id"]))

    strategy_doc: dict[str, Any] | None = None
    if trade_pub.strategy_id:
        strategy_doc = await db["strategies"].find_one(
            {"_id": ObjectId(trade_pub.strategy_id), "user_id": user_id}
        )

    plan_doc: dict[str, Any] | None = None
    if trade_pub.trade_plan_id:
        plan_doc = await db["trade_plans"].find_one(
            {"_id": ObjectId(trade_pub.trade_plan_id), "user_id": user_id}
        )

    media_docs: list[dict[str, Any]] = []
    if payload.include_screenshots:
        media_docs = (
            await db["media_assets"]
            .find({"user_id": user_id, "trade_id": trade_oid})
            .sort("created_at", 1)
            .to_list(length=50)
        )
        media_docs.sort(
            key=lambda m: (_STAGE_PRIORITY.get(str(m.get("stage")), 9), m["created_at"])
        )
        media_docs = media_docs[:MAX_IMAGES_PER_REVIEW]

    provider, model, api_key, daily_cap, monthly_cap, _cfg = await _load_effective_ai_config(
        db,
        settings,
        user_id=user_id,
        provider_override=payload.provider,
        model_override=payload.model,
    )

    notes_wrapped, r1 = wrap_untrusted_text("TRADE_NOTES", trade_pub.notes, forbidden_tokens)
    psych_wrapped, r2 = wrap_untrusted_text(
        "PSYCHOLOGY",
        json.dumps(trade_pub.psychology.model_dump(mode="json"), separators=(",", ":")),
        forbidden_tokens,
    )
    post_wrapped, r3 = wrap_untrusted_text(
        "USER_REVIEW",
        json.dumps(trade_pub.post_trade_review.model_dump(mode="json"), separators=(",", ":")),
        forbidden_tokens,
    )
    comments_wrapped, r4 = wrap_untrusted_text(
        "IN_TRADE_COMMENTS",
        json.dumps([c.model_dump(mode="json") for c in trade_pub.in_trade_comments]),
        forbidden_tokens,
    )
    focus_wrapped, r5 = wrap_untrusted_text("FOCUS_PROMPT", payload.focus_prompt, forbidden_tokens)

    verified_context = {
        "user_display_timezone": user_timezone,
        "account_timezone": str(acct_doc.get("timezone", "UTC")),
        "account_currency": trade_pub.currency,
        "accounting_mode": trade_pub.accounting_mode,
        "cost_basis_method": trade_pub.cost_basis_method,
        "trade": {
            "id": trade_pub.id,
            "symbol": trade_pub.symbol,
            "asset_class": trade_pub.asset_class,
            "direction": trade_pub.direction,
            "status": trade_pub.status,
            "provenance": trade_pub.provenance,
            "open_time": trade_pub.open_time.isoformat(),
            "close_time": trade_pub.close_time.isoformat() if trade_pub.close_time else None,
            "hold_duration_seconds": trade_pub.hold_duration_seconds,
            "total_entry_qty": decimal_to_str(trade_pub.total_entry_qty),
            "total_exit_qty": decimal_to_str(trade_pub.total_exit_qty),
            "avg_entry_price": decimal_to_str(trade_pub.avg_entry_price),
            "avg_exit_price": decimal_to_str(trade_pub.avg_exit_price)
            if trade_pub.avg_exit_price is not None
            else None,
            "planned_stop": decimal_to_str(trade_pub.planned_stop)
            if trade_pub.planned_stop is not None
            else None,
            "planned_target": decimal_to_str(trade_pub.planned_target)
            if trade_pub.planned_target is not None
            else None,
            "initial_planned_risk": decimal_to_str(trade_pub.initial_planned_risk)
            if trade_pub.initial_planned_risk is not None
            else None,
            "gross_pnl": decimal_to_str(trade_pub.gross_pnl),
            "commission": decimal_to_str(trade_pub.commission),
            "swap_financing": decimal_to_str(trade_pub.swap_financing),
            "other_fees": decimal_to_str(trade_pub.other_fees),
            "taxes": decimal_to_str(trade_pub.taxes),
            "net_pnl": decimal_to_str(trade_pub.net_pnl),
            "r_multiple": decimal_to_str(trade_pub.r_multiple)
            if trade_pub.r_multiple is not None
            else None,
            "setup": trade_pub.setup,
            "timeframe": trade_pub.timeframe,
            "tags": [t.model_dump(mode="json") for t in trade_pub.tags],
            "checklist_responses": [
                c.model_dump(mode="json") for c in trade_pub.checklist_responses
            ],
        },
        "executions": [
            {
                "id": ex.id,
                "side": ex.side,
                "deal_entry_type": ex.deal_entry_type,
                "qty": decimal_to_str(ex.qty),
                "price": decimal_to_str(ex.price),
                "commission": decimal_to_str(ex.commission),
                "event_time": ex.event_time.isoformat(),
            }
            for ex in executions_pub
        ],
        "strategy_playbook": (
            {
                "id": str(strategy_doc["_id"]),
                "name": strategy_doc.get("name"),
                "version": strategy_doc.get("version"),
                "entry_rules": strategy_doc.get("entry_rules", []),
                "exit_rules": strategy_doc.get("exit_rules", []),
                "invalidation_rules": strategy_doc.get("invalidation_rules", []),
                "checklist_items": strategy_doc.get("checklist_items", []),
            }
            if strategy_doc
            else None
        ),
        "trade_plan": (
            {
                "id": str(plan_doc["_id"]),
                "planned_entry": _json_safe(plan_doc.get("planned_entry")),
                "planned_stop": _json_safe(plan_doc.get("planned_stop")),
                "planned_target": _json_safe(plan_doc.get("planned_target")),
                "invalidation": plan_doc.get("invalidation", ""),
                "skip_criteria": plan_doc.get("skip_criteria", ""),
            }
            if plan_doc
            else None
        ),
        "screenshots_meta": [
            {
                "media_id": str(m["_id"]),
                "stage": m.get("stage"),
                "timeframe": m.get("timeframe", ""),
                "caption": m.get("caption", ""),
            }
            for m in media_docs
        ],
        "untrusted_inputs": {
            "notes": notes_wrapped,
            "psychology": psych_wrapped,
            "post_trade_review": post_wrapped,
            "in_trade_comments": comments_wrapped,
            "focus_prompt": focus_wrapped,
        },
    }

    redacted_ctx, redactions = redact_context_payload(
        verified_context, forbidden_tokens=forbidden_tokens
    )
    if any((r1, r2, r3, r4, r5)):
        redactions.append("redacted_untrusted_text_tokens")

    media_oids = [m["_id"] for m in media_docs]
    input_hash = _compute_input_hash(
        {
            "review_type": "trade_review",
            "schema_version": "1.0.0",
            "provider": provider,
            "model": model,
            "media_hashes": [m["sha256_hash"] for m in media_docs],
            "context": redacted_ctx,
        }
    )
    if not payload.force_refresh:
        cached = await _find_cached_review(db, user_id=user_id, input_hash=input_hash)
        if cached is not None:
            return cached

    async with _ai_spend_guard(
        db,
        user_id=user_id,
        daily_cap=daily_cap,
        monthly_cap=monthly_cap,
    ):
        vision_images: list[GatewayImagePart] = []
        for m in media_docs:
            raw_bytes = await storage.get_bytes(m["object_key"])
            v_bytes, v_mime = prepare_vision_derivative(raw_bytes)
            vision_images.append(GatewayImagePart(data=v_bytes, mime_type=v_mime))

        system_instruction = (
            "You are an objective, evidence-grounded trading coach. Analyze this trade using "
            "verified execution numbers, checklist rules, psychology notes, and screenshots. "
            "Cite exact trade, execution, screenshot, strategy, and plan IDs in `evidence`. "
            "Never overwrite broker P&L or invent price levels. Explicitly note missing stops, "
            "missing R, timezone mismatches, or absent screenshots in `uncertainty`."
        )
        user_prompt = (
            "Generate a structured TradeReviewReport JSON analyzing execution quality, "
            "rule adherence, psychology, and chart evidence.\n"
            f"TRADE_CONTEXT_JSON: {json.dumps(redacted_ctx, separators=(',', ':'))}"
        )

        res = await gateway.generate_json(
            provider=provider,
            model=model,
            api_key=api_key,
            base_url=_get_provider_base_url(settings, provider),
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            schema_model=TradeReviewReport,
            images=vision_images,
            timeout_seconds=settings.ai_request_timeout_seconds,
        )

        valid_ids = {
            trade_pub.id,
            *(ex.id for ex in executions_pub),
            *(str(m["_id"]) for m in media_docs),
            *((trade_pub.strategy_id,) if trade_pub.strategy_id else ()),
            *((trade_pub.trade_plan_id,) if trade_pub.trade_plan_id else ()),
        }
        net_summary = f"{decimal_to_str(trade_pub.net_pnl)} {trade_pub.currency}"
        output = _sanitize_evidence_refs(
            res.data,
            valid_ids=valid_ids,
            default_ref=EvidenceRef(
                ref_type="trade",
                ref_id=trade_pub.id,
                label=f"{trade_pub.symbol} {trade_pub.direction} ({net_summary})",
            ),
        )

        saved = await _persist_review(
            db,
            user_id=user_id,
            review_type="trade_review",
            schema_version="1.0.0",
            provider=provider,
            model=res.model_used,
            trade_ids=[trade_oid],
            media_ids=media_oids,
            input_hash=input_hash,
            redactions_applied=sorted(set(redactions)),
            output_json=output,
            token_usage=res.token_usage,
        )
    await record_audit_event(
        db,
        user_id=user_id,
        action="ai.trade_reviewed",
        resource_type="ai_review",
        resource_id=saved.id,
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"trade_id": trade_pub.id, "provider": provider, "model": res.model_used},
    )
    return saved


def _sanitize_evidence_refs(
    raw_output: dict[str, Any],
    *,
    valid_ids: set[str],
    default_ref: EvidenceRef | None = None,
) -> dict[str, Any]:
    out = dict(raw_output)
    cleaned: list[dict[str, Any]] = []
    for item in out.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        ref_id = str(item.get("ref_id") or "")
        if ref_id in valid_ids or item.get("ref_type") in ("period_summary", "aggregate_slice"):
            cleaned.append(item)
    if not cleaned and default_ref is not None:
        cleaned.append(default_ref.model_dump(mode="json"))
    out["evidence"] = cleaned
    return out


async def summarize_period(
    db: Any,
    settings: Settings,
    gateway: AIProviderProtocol,
    *,
    user_id: ObjectId,
    user_timezone: str,
    payload: SummarizePeriodRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> AiReviewPublic:
    ctx = await _load_analytics_context(
        db,
        user_id=user_id,
        account_id=payload.account_id,
        symbol=payload.symbol,
        strategy_id=payload.strategy_id,
        date_from=payload.date_from,
        date_to=payload.date_to,
    )
    kpis, _curve, assumptions = compute_equity_and_kpis(
        closed_trades=ctx["closed_trades"],
        starting_balance=ctx["starting_balance"],
        cash_movements=ctx["cash_movements"],
        planned_entries_by_plan_id=ctx["planned_entries"],
        open_trades_count=ctx["open_trades_count"],
        display_timezone=user_timezone,
    )
    strat_stats = build_strategy_analytics(
        closed_trades=ctx["closed_trades"],
        strategy_names_by_id=ctx["strategy_names"],
        assumptions=assumptions,
    )
    time_stats = build_time_analytics(
        closed_trades=ctx["closed_trades"],
        display_timezone=user_timezone,
        assumptions=assumptions,
    )

    provider, model, api_key, daily_cap, monthly_cap, _cfg = await _load_effective_ai_config(
        db,
        settings,
        user_id=user_id,
        provider_override=payload.provider,
        model_override=payload.model,
    )

    trade_oids = [t["_id"] for t in ctx["closed_trades"][:50]]
    deterministic_warnings = list(assumptions.sample_warnings)
    if assumptions.multi_currency_warning:
        deterministic_warnings.insert(0, assumptions.multi_currency_warning)

    verified_summary_input = {
        "period_label": payload.period_label,
        "kpis": kpis.model_dump(mode="json"),
        "assumptions": assumptions.model_dump(mode="json"),
        "top_strategies": [s.model_dump(mode="json") for s in strat_stats.by_strategy[:5]],
        "top_setups": [s.model_dump(mode="json") for s in strat_stats.by_setup[:5]],
        "by_weekday": [s.model_dump(mode="json") for s in time_stats.by_weekday],
        "by_session": [s.model_dump(mode="json") for s in time_stats.by_session],
    }
    redacted_ctx, redactions = redact_context_payload(verified_summary_input)
    input_hash = _compute_input_hash(
        {
            "review_type": "session_summary",
            "schema_version": "1.0.0",
            "provider": provider,
            "model": model,
            "context": redacted_ctx,
        }
    )
    if not payload.force_refresh:
        cached = await _find_cached_review(db, user_id=user_id, input_hash=input_hash)
        if cached is not None:
            return cached

    async with _ai_spend_guard(
        db,
        user_id=user_id,
        daily_cap=daily_cap,
        monthly_cap=monthly_cap,
    ):
        system_instruction = (
            "You summarize trading performance across a period using ONLY verified deterministic "
            "Python aggregates provided in CONTEXT_JSON. Never perform your own arithmetic or "
            "invent trades. Preserve all sample_warnings and cite exact trade IDs or slice keys "
            "in evidence."
        )
        user_prompt = (
            "Produce SessionSummaryReport JSON from these verified period aggregates:\n"
            f"CONTEXT_JSON: {json.dumps(redacted_ctx, separators=(',', ':'))}"
        )

        res = await gateway.generate_json(
            provider=provider,
            model=model,
            api_key=api_key,
            base_url=_get_provider_base_url(settings, provider),
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            schema_model=SessionSummaryReport,
            timeout_seconds=settings.ai_request_timeout_seconds,
        )

        valid_ids = {str(tid) for tid in trade_oids}
        output = _sanitize_evidence_refs(res.data, valid_ids=valid_ids)
        output["period_label"] = payload.period_label
        existing_warnings = list(output.get("sample_warnings") or [])
        for w in deterministic_warnings:
            if w not in existing_warnings:
                existing_warnings.append(w)
        output["sample_warnings"] = existing_warnings

        if payload.date_from is not None:
            now = datetime.now(UTC)
            p_start = (
                payload.date_from.replace(tzinfo=UTC)
                if payload.date_from.tzinfo is None
                else payload.date_from
            )
            existing_ps = await db["period_summaries"].find_one(
                {"user_id": user_id, "period_type": "custom", "period_start": p_start}
            )
            ps_doc = {
                "user_id": user_id,
                "period_type": "custom",
                "period_start": p_start,
                "period_label": payload.period_label,
                "kpis": kpis.model_dump(mode="json"),
                "updated_at": now,
            }
            if existing_ps is None:
                await db["period_summaries"].insert_one({**ps_doc, "created_at": now})
            else:
                await db["period_summaries"].update_one(
                    {"_id": existing_ps["_id"]}, {"$set": ps_doc}
                )

        saved = await _persist_review(
            db,
            user_id=user_id,
            review_type="session_summary",
            schema_version="1.0.0",
            provider=provider,
            model=res.model_used,
            trade_ids=trade_oids,
            media_ids=[],
            input_hash=input_hash,
            redactions_applied=redactions,
            output_json=output,
            token_usage=res.token_usage,
        )
    await record_audit_event(
        db,
        user_id=user_id,
        action="ai.period_summarized",
        resource_type="ai_review",
        resource_id=saved.id,
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"period_label": payload.period_label, "trade_count": len(ctx["closed_trades"])},
    )
    return saved


_SYMBOL_ALIASES: dict[str, tuple[str, ...]] = {
    "GOLD": ("XAUUSD", "XAU"),
    "XAU": ("XAUUSD", "XAU", "GOLD"),
    "SILVER": ("XAGUSD", "XAG"),
    "XAG": ("XAGUSD", "XAG", "SILVER"),
    "OIL": ("USOIL", "UKOIL", "XTIUSD", "XBRUSD", "WTI"),
    "WTI": ("USOIL", "XTIUSD"),
    "BRENT": ("UKOIL", "XBRUSD"),
    "BITCOIN": ("BTCUSD", "BTC"),
    "ETHEREUM": ("ETHUSD", "ETH"),
    "NASDAQ": ("USTEC", "NAS100", "NDX"),
    "SP500": ("US500", "SPX500"),
    "DOW": ("US30", "DJ30"),
}


def _symbol_matches(trade_symbol: str, requested_symbol: str) -> bool:
    t_sym = trade_symbol.strip().upper()
    req = requested_symbol.strip().upper()
    if not req:
        return True
    if t_sym == req:
        return True
    # Support broker suffixes such as EURUSDm, XAUUSDc, XAUUSD.raw, etc.
    for suffix in ("M", "C", ".M", ".C", ".RAW", "_RAW", "#"):
        if t_sym.removesuffix(suffix) == req or req.removesuffix(suffix) == t_sym:
            return True
    aliases = _SYMBOL_ALIASES.get(req)
    if aliases:
        return any(t_sym.startswith(alias) for alias in aliases)
    return t_sym.startswith(req) and len(t_sym) <= len(req) + 4


def _compact_qa_trade_row(t: dict[str, Any]) -> dict[str, Any]:
    row: dict[str, Any] = {
        "trade_id": str(t["_id"]),
        "symbol": str(t.get("symbol", "")),
        "direction": t.get("direction"),
        "status": t.get("status"),
        "open_time": _json_safe(t.get("open_time")),
        "close_time": _json_safe(t.get("close_time")),
        "qty": _json_safe(t.get("total_entry_qty")),
        "avg_entry_price": _json_safe(t.get("avg_entry_price")),
        "avg_exit_price": _json_safe(t.get("avg_exit_price")),
        "net_pnl": _json_safe(t.get("net_pnl")),
        "currency": t.get("currency"),
    }
    for opt_key in ("planned_stop", "planned_target", "initial_planned_risk", "r_multiple"):
        if t.get(opt_key) is not None:
            row[opt_key] = _json_safe(t.get(opt_key))
    if t.get("setup"):
        row["setup"] = str(t["setup"])
    if t.get("timeframe"):
        row["timeframe"] = str(t["timeframe"])
    return row


def _filter_trades_by_plan(
    *,
    closed_trades: list[dict[str, Any]],
    plan: JournalQaQueryPlan,
    strategy_names: dict[str, str],
    display_timezone: str,
) -> list[dict[str, Any]]:
    tz = ZoneInfo(display_timezone)
    matched_strategy_ids: set[str] | None = None
    if plan.strategy_name:
        needle = plan.strategy_name.strip().lower()
        matched_strategy_ids = {
            sid for sid, name in strategy_names.items() if needle in name.lower()
        }

    filtered: list[dict[str, Any]] = []
    for t in closed_trades:
        if plan.symbol and not _symbol_matches(str(t.get("symbol", "")), plan.symbol):
            continue
        if plan.direction and t.get("direction") != plan.direction:
            continue
        if plan.provenance and t.get("provenance") != plan.provenance:
            continue
        if plan.tag:
            tags_vals = [str(item.get("value", "")).lower() for item in t.get("tags", [])]
            if not any(plan.tag.strip().lower() in tv for tv in tags_vals):
                continue
        if matched_strategy_ids is not None:
            tid_strat = str(t.get("strategy_id")) if t.get("strategy_id") is not None else ""
            if tid_strat not in matched_strategy_ids:
                continue

        open_utc = _trade_open_utc(t)
        if plan.weekday:
            local_day = _WEEKDAY_FULL[open_utc.astimezone(tz).weekday()]
            if local_day.lower() != plan.weekday.lower():
                continue
        if plan.session:
            sess_label = _classify_session_utc(open_utc).lower()
            if plan.session.strip().lower() not in sess_label:
                continue

        filtered.append(t)
    return filtered


async def answer_journal_question(
    db: Any,
    settings: Settings,
    gateway: AIProviderProtocol,
    *,
    user_id: ObjectId,
    user_timezone: str,
    payload: JournalQaRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> AiReviewPublic:
    provider, model, api_key, daily_cap, monthly_cap, _cfg = await _load_effective_ai_config(
        db,
        settings,
        user_id=user_id,
        provider_override=payload.provider,
        model_override=payload.model,
    )

    # Load all closed trades in optional date/account window for deterministic Stage-2 filtering.
    ctx = await _load_analytics_context(
        db,
        user_id=user_id,
        account_id=payload.account_id,
        date_from=payload.date_from,
        date_to=payload.date_to,
    )
    currencies_present = {
        str(t.get("currency", "")).upper()
        for t in ctx["closed_trades"]
        if t.get("currency")
    }
    qa_reporting_currency: str | None = None
    if len(currencies_present) > 1:
        user_doc = await db["users"].find_one({"_id": user_id})
        qa_reporting_currency = str((user_doc or {}).get("base_currency") or "USD").upper()
        ctx = await _load_analytics_context(
            db,
            user_id=user_id,
            account_id=payload.account_id,
            date_from=payload.date_from,
            date_to=payload.date_to,
            reporting_currency=qa_reporting_currency,
        )

    open_query: dict[str, Any] = {"user_id": user_id, "status": "open"}
    if payload.account_id:
        open_query["account_id"] = parse_oid(payload.account_id, "account_id")
    open_trade_docs = await db["positions_roundtrips"].find(open_query).to_list(length=5000)

    known_symbols = sorted(
        {str(t["symbol"]) for t in [*ctx["closed_trades"], *open_trade_docs] if t.get("symbol")}
    )
    known_strategies = sorted(set(ctx["strategy_names"].values()))
    question_wrapped, q_red = wrap_untrusted_text("USER_QUESTION", payload.question)

    qa_input_hash = _compute_input_hash(
        {
            "review_type": "qa_answer",
            "provider": provider,
            "model": model,
            "question": question_wrapped,
            "account_id": payload.account_id,
            "date_from": payload.date_from.isoformat() if payload.date_from else None,
            "date_to": payload.date_to.isoformat() if payload.date_to else None,
            "timezone": user_timezone,
            "reporting_currency": qa_reporting_currency,
            "trade_signatures": sorted(
                f"{t['_id']}:{t.get('updated_at') or t.get('close_time') or t.get('open_time')}"
                for t in [*ctx["closed_trades"], *open_trade_docs]
            ),
            "known_strategies": known_strategies,
        }
    )
    if not payload.force_refresh:
        cached = await _find_cached_review(db, user_id=user_id, input_hash=qa_input_hash)
        if cached is not None:
            return cached

    async with _ai_spend_guard(
        db,
        user_id=user_id,
        daily_cap=daily_cap,
        monthly_cap=monthly_cap,
    ):
        # Stage 1: Question -> Strict JSON QueryPlan (NO DB query syntax generated)
        stage1_ctx = {
            "question": question_wrapped,
            "known_symbols": known_symbols,
            "known_strategies": known_strategies,
        }
        stage1_res = await gateway.generate_json(
            provider=provider,
            model=model,
            api_key=api_key,
            base_url=_get_provider_base_url(settings, provider),
            system_instruction=(
                "Convert the trader question into a structured JournalQaQueryPlan filter JSON. "
                "Set fields to null unless explicitly requested in the question. "
                "When a question uses common names like gold, silver, oil, bitcoin, or nasdaq, "
                "map symbol to the matching item in known_symbols (e.g. gold -> XAUUSD or XAUUSDm)."
            ),
            user_prompt=f"STAGE1_INPUT_JSON: {json.dumps(stage1_ctx, separators=(',', ':'))}",
            schema_model=JournalQaQueryPlan,
            timeout_seconds=settings.ai_request_timeout_seconds,
        )
        query_plan = JournalQaQueryPlan.model_validate(stage1_res.data)

        # Stage 2: Deterministic Python filtering & aggregation via Phase 3 analytics engine
        subset = _filter_trades_by_plan(
            closed_trades=ctx["closed_trades"],
            plan=query_plan,
            strategy_names=ctx["strategy_names"],
            display_timezone=user_timezone,
        )
        open_subset = _filter_trades_by_plan(
            closed_trades=open_trade_docs,
            plan=query_plan,
            strategy_names=ctx["strategy_names"],
            display_timezone=user_timezone,
        )
        kpis, _curve, assumptions = compute_equity_and_kpis(
            closed_trades=subset,
            starting_balance=ctx["starting_balance"],
            cash_movements=ctx["cash_movements"],
            planned_entries_by_plan_id=ctx["planned_entries"],
            open_trades_count=len(open_subset),
            display_timezone=user_timezone,
            fx_meta=ctx.get("fx_meta"),
        )
        strat_analytics = build_strategy_analytics(
            closed_trades=subset,
            strategy_names_by_id=ctx["strategy_names"],
            assumptions=assumptions,
        )
        time_analytics = build_time_analytics(
            closed_trades=subset,
            display_timezone=user_timezone,
            assumptions=assumptions,
        )
        risk_analytics = build_risk_execution_analytics(
            closed_trades=subset,
            account_names_by_id=ctx["account_names"],
            kpis=kpis,
            assumptions=assumptions,
        )

        recent_closed = sorted(subset, key=_trade_open_utc, reverse=True)
        recent_open = sorted(open_subset, key=_trade_open_utc, reverse=True)
        supporting_trade_ids = [str(t["_id"]) for t in recent_closed[:30]]
        supporting_open_ids = [str(t["_id"]) for t in recent_open[:10]]
        all_valid_ids = set(supporting_trade_ids) | set(supporting_open_ids)

        deterministic_warnings = list(assumptions.sample_warnings)
        if assumptions.multi_currency_warning:
            deterministic_warnings.insert(0, assumptions.multi_currency_warning)
        if len(subset) == 0 and len(open_subset) == 0:
            deterministic_warnings.append("Zero matching trades found for these filters.")
        elif len(subset) == 0 and len(open_subset) > 0:
            deterministic_warnings.append(
                f"Zero closed trades matched; {len(open_subset)} matching open trade(s) found."
            )

        stage2_verified = {
            "question": question_wrapped,
            "query_filters_used": {
                **query_plan.model_dump(mode="json"),
                "account_id": payload.account_id,
                "date_from": payload.date_from.isoformat() if payload.date_from else None,
                "date_to": payload.date_to.isoformat() if payload.date_to else None,
                "reporting_currency": qa_reporting_currency,
            },
            "sample_size": len(subset),
            "open_sample_size": len(open_subset),
            "sample_warnings": deterministic_warnings,
            "kpis": kpis.model_dump(mode="json"),
            "breakdowns": {
                "by_weekday": [s.model_dump(mode="json") for s in time_analytics.by_weekday],
                "by_session": [s.model_dump(mode="json") for s in time_analytics.by_session],
                "by_strategy": [s.model_dump(mode="json") for s in strat_analytics.by_strategy[:8]],
                "by_execution_grade": [
                    s.model_dump(mode="json") for s in risk_analytics.by_execution_grade
                ],
                "by_plan_adherence": [
                    s.model_dump(mode="json") for s in risk_analytics.by_plan_adherence
                ],
            },
            "matched_trades": [_compact_qa_trade_row(t) for t in recent_closed[:20]],
            "open_matched_trades": [_compact_qa_trade_row(t) for t in recent_open[:10]],
            "supporting_trade_ids": supporting_trade_ids,
        }
        redacted_s2, redactions = redact_context_payload(stage2_verified)
        if q_red:
            redactions.append("redacted_question_sensitive_text")

        # Stage 3: Grounded Synthesis citing verified Stage-2 aggregates & matched trade details.
        # Reuse stage1_res.model_used so Stage 3 avoids re-hitting a congested primary model.
        stage3_res = await gateway.generate_json(
            provider=provider,
            model=stage1_res.model_used,
            api_key=api_key,
            base_url=_get_provider_base_url(settings, provider),
            system_instruction=(
                "You answer trading journal questions strictly from Stage-2 deterministic metrics "
                "and verified matched_trades/open_matched_trades in VERIFIED_DATA_JSON. "
                "Never calculate numbers yourself or invent trades. For entry/exit price or trade "
                "questions, cite exact values from matched_trades/open_matched_trades and their "
                "trade_id in evidence. Always mention sample_size and preserve sample_warnings "
                "cleanly."
            ),
            user_prompt=f"VERIFIED_DATA_JSON: {json.dumps(redacted_s2, separators=(',', ':'))}",
            schema_model=JournalQaResponseReport,
            timeout_seconds=settings.ai_request_timeout_seconds,
        )

        output = _sanitize_evidence_refs(stage3_res.data, valid_ids=all_valid_ids)
        output["question"] = payload.question
        output["query_filters_used"] = stage2_verified["query_filters_used"]
        output["sample_size"] = len(subset)
        out_warnings = list(output.get("sample_warnings") or [])
        for w in deterministic_warnings:
            if w not in out_warnings:
                out_warnings.append(w)
        output["sample_warnings"] = out_warnings

        combined_usage = TokenUsageMetrics(
            input_tokens=stage1_res.token_usage.input_tokens + stage3_res.token_usage.input_tokens,
            output_tokens=(
                stage1_res.token_usage.output_tokens + stage3_res.token_usage.output_tokens
            ),
            total_tokens=stage1_res.token_usage.total_tokens + stage3_res.token_usage.total_tokens,
            estimated_cost_usd=(
                stage1_res.token_usage.estimated_cost_usd
                + stage3_res.token_usage.estimated_cost_usd
            ),
        )
        saved = await _persist_review(
            db,
            user_id=user_id,
            review_type="qa_answer",
            schema_version="1.0.0",
            provider=provider,
            model=stage3_res.model_used,
            trade_ids=[ObjectId(tid) for tid in supporting_trade_ids],
            media_ids=[],
            input_hash=qa_input_hash,
            redactions_applied=sorted(set(redactions)),
            output_json=output,
            token_usage=combined_usage,
        )
    await record_audit_event(
        db,
        user_id=user_id,
        action="ai.qa_answered",
        resource_type="ai_review",
        resource_id=saved.id,
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"sample_size": len(subset), "provider": provider, "model": stage3_res.model_used},
    )
    return saved


async def submit_ai_review_feedback(
    db: Any,
    *,
    user_id: ObjectId,
    review_id: str,
    payload: AiReviewFeedbackRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> AiReviewPublic:
    oid = parse_oid(review_id, "review_id")
    existing = await db["ai_reviews"].find_one({"_id": oid, "user_id": user_id})
    if existing is None:
        raise DomainError("AI review not found", status_code=404)

    feedback_doc = {
        "rating": payload.rating,
        "comment": payload.comment.strip(),
        "updated_at": datetime.now(UTC),
    }
    await db["ai_reviews"].update_one(
        {"_id": oid, "user_id": user_id},
        {"$set": {"feedback": feedback_doc}},
    )
    updated = await db["ai_reviews"].find_one({"_id": oid, "user_id": user_id})
    if updated is None:
        raise DomainError("AI review not found", status_code=404)

    await record_audit_event(
        db,
        user_id=user_id,
        action="ai.feedback_recorded",
        resource_type="ai_review",
        resource_id=review_id,
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"rating": payload.rating},
    )
    return _review_doc_to_public(updated)
