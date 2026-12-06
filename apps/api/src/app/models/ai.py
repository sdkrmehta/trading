from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.decimal_utils import DecimalStr
from app.models.plan import TradeDirection

ProviderName = Literal["gemini", "groq", "openrouter"]
ReviewType = Literal[
    "screenshot_extract",
    "trade_review",
    "session_summary",
    "qa_answer",
]
ConfidenceLevel = Literal["high", "medium", "low"]
AiReviewFeedbackRating = Literal["useful", "wrong", "uncertain"]


class AiReviewFeedback(BaseModel):
    rating: AiReviewFeedbackRating
    comment: str = ""
    updated_at: datetime


class AiReviewFeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: AiReviewFeedbackRating
    comment: str = Field(default="", max_length=1000)


class EvidenceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ref_type: Literal[
        "trade",
        "execution",
        "screenshot",
        "trade_plan",
        "journal_entry",
        "strategy",
        "period_summary",
        "aggregate_slice",
    ]
    ref_id: str
    label: str


class ExtractedCandidateField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str | None = None
    confidence: ConfidenceLevel = "low"
    needs_confirmation: bool = True
    rationale: str = ""


class ScreenshotExtractionData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0.0"
    media_id: str = ""
    detected_symbol: ExtractedCandidateField = Field(default_factory=ExtractedCandidateField)
    detected_direction: ExtractedCandidateField = Field(default_factory=ExtractedCandidateField)
    detected_timeframe: ExtractedCandidateField = Field(default_factory=ExtractedCandidateField)
    chart_timestamp_text: ExtractedCandidateField = Field(default_factory=ExtractedCandidateField)
    timezone_warning: str | None = None
    candidate_entry_price: ExtractedCandidateField = Field(default_factory=ExtractedCandidateField)
    candidate_stop_loss: ExtractedCandidateField = Field(default_factory=ExtractedCandidateField)
    candidate_take_profit: ExtractedCandidateField = Field(default_factory=ExtractedCandidateField)
    candidate_exit_price: ExtractedCandidateField = Field(default_factory=ExtractedCandidateField)
    visible_annotations: list[str] = Field(default_factory=list)
    chart_structure_observations: list[str] = Field(default_factory=list)
    broker_cross_check: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    pii_redaction_notice: str = (
        "Ensure chart screenshots crop out visible broker account IDs, balances, and emails."
    )


class TradeReviewReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0.0"
    summary: str
    what_went_well: list[str] = Field(default_factory=list)
    what_went_wrong: list[str] = Field(default_factory=list)
    checklist_alignment: list[str] = Field(default_factory=list)
    screenshot_observations: list[str] = Field(default_factory=list)
    broker_cross_check: list[str] = Field(default_factory=list)
    psychology_flags: list[str] = Field(default_factory=list)
    uncertainty: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    next_action: str
    suggested_tags: list[str] = Field(default_factory=list)


class SessionSummaryReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0.0"
    period_label: str
    summary: str
    key_metrics_cited: dict[str, str] = Field(default_factory=dict)
    strengths: list[str] = Field(default_factory=list)
    leaks_and_risks: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    sample_warnings: list[str] = Field(default_factory=list)
    next_focus: str


class JournalQaQueryPlan(BaseModel):
    """Stage-1 structured filter plan extracted from user question (never raw DB syntax)."""

    model_config = ConfigDict(extra="forbid")

    symbol: str | None = None
    direction: TradeDirection | None = None
    weekday: Literal[
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
        "Friday",
        "Saturday",
        "Sunday",
    ] | None = None
    session: str | None = None
    strategy_name: str | None = None
    tag: str | None = None
    provenance: Literal["manual", "csv", "broker"] | None = None
    focus_dimension: Literal[
        "overall",
        "weekday",
        "session",
        "strategy",
        "symbol",
        "direction",
        "execution_grade",
        "plan_adherence",
        "hold_bucket",
    ] = "overall"


class JournalQaResponseReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0.0"
    question: str = ""
    query_filters_used: dict[str, Any] = Field(default_factory=dict)
    answer: str
    key_findings: list[str] = Field(default_factory=list)
    sample_size: int = 0
    sample_warnings: list[str] = Field(default_factory=list)
    uncertainty: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)


class TokenUsageMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: DecimalStr = Decimal("0")


class AiReviewPublic(BaseModel):
    id: str
    user_id: str
    review_type: ReviewType
    schema_version: str
    provider: ProviderName
    model: str
    status: Literal["succeeded", "failed"]
    cached: bool = False
    trade_ids: list[str] = Field(default_factory=list)
    media_ids: list[str] = Field(default_factory=list)
    input_hash: str
    redactions_applied: list[str] = Field(default_factory=list)
    output_json: dict[str, Any] = Field(default_factory=dict)
    token_usage: TokenUsageMetrics
    error_message: str | None = None
    feedback: AiReviewFeedback | None = None
    created_at: datetime


class ExtractScreenshotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: str
    trade_id: str | None = None
    trade_plan_id: str | None = None
    provider: ProviderName | None = None
    model: str | None = Field(default=None, max_length=120)
    force_refresh: bool = False


class ApplyExtractionRequest(BaseModel):
    """Apply confirmed screenshot levels into a draft plan or non-execution trade metadata."""

    model_config = ConfigDict(extra="forbid")

    media_id: str
    review_id: str | None = None
    account_id: str | None = None
    trade_id: str | None = None
    trade_plan_id: str | None = None
    symbol: str | None = Field(default=None, max_length=32)
    direction: TradeDirection | None = None
    timeframe: str | None = Field(default=None, max_length=24)
    planned_entry: DecimalStr | None = None
    planned_stop: DecimalStr | None = None
    planned_target: DecimalStr | None = None
    notes: str = Field(default="", max_length=4000)


class ApplyExtractionResponse(BaseModel):
    target_type: Literal["draft_plan", "trade_plan", "trade_metadata"]
    target_id: str
    message: str


class AnalyzeTradeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: ProviderName | None = None
    model: str | None = Field(default=None, max_length=120)
    include_screenshots: bool = True
    focus_prompt: str = Field(default="", max_length=500)
    force_refresh: bool = False


class SummarizePeriodRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date_from: datetime | None = None
    date_to: datetime | None = None
    account_id: str | None = None
    symbol: str | None = Field(default=None, max_length=32)
    strategy_id: str | None = None
    period_label: str = Field(default="Selected Period", min_length=1, max_length=80)
    provider: ProviderName | None = None
    model: str | None = Field(default=None, max_length=120)
    force_refresh: bool = False


class JournalQaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=1000)
    date_from: datetime | None = None
    date_to: datetime | None = None
    account_id: str | None = None
    provider: ProviderName | None = None
    model: str | None = Field(default=None, max_length=120)
    force_refresh: bool = False


class AiSettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_provider: ProviderName = "gemini"
    default_model: str = Field(default="gemini-3.8-flash", min_length=2, max_length=120)
    daily_cost_cap_usd: DecimalStr = Field(default=Decimal("2.00"), ge=Decimal("0"))
    monthly_cost_cap_usd: DecimalStr = Field(default=Decimal("25.00"), ge=Decimal("0"))
    gemini_api_key: str | None = Field(default=None, max_length=512)
    groq_api_key: str | None = Field(default=None, max_length=512)
    openrouter_api_key: str | None = Field(default=None, max_length=512)
    clear_gemini_key: bool = False
    clear_groq_key: bool = False
    clear_openrouter_key: bool = False


class AiUsageSummaryPublic(BaseModel):
    daily_spend_usd: DecimalStr
    daily_cap_usd: DecimalStr
    monthly_spend_usd: DecimalStr
    monthly_cap_usd: DecimalStr
    total_reviews: int
    cached_hits: int
    total_input_tokens: int
    total_output_tokens: int
    total_tokens: int


class AiSettingsPublic(BaseModel):
    default_provider: ProviderName
    default_model: str
    daily_cost_cap_usd: DecimalStr
    monthly_cost_cap_usd: DecimalStr
    has_gemini_key: bool
    gemini_key_masked: str | None = None
    gemini_key_source: Literal["db", "env", "none"]
    has_groq_key: bool
    groq_key_masked: str | None = None
    groq_key_source: Literal["db", "env", "none"]
    has_openrouter_key: bool
    openrouter_key_masked: str | None = None
    openrouter_key_source: Literal["db", "env", "none"]
    usage: AiUsageSummaryPublic
    updated_at: datetime | None = None


class AiConnectionTestResponse(BaseModel):
    ok: bool
    provider: ProviderName
    model: str
    latency_ms: int
    message: str
    token_usage: TokenUsageMetrics
