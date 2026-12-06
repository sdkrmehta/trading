from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.decimal_utils import DecimalStr
from app.models.plan import ChecklistResponseItem, TradeDirection

ExecutionSide = Literal["buy", "sell"]
DealEntryType = Literal["in", "out", "inout", "out_by"]
TradeStatus = Literal["open", "closed"]
Provenance = Literal["manual", "csv", "broker"]
TagType = Literal[
    "setup",
    "session",
    "mistake",
    "emotion",
    "market_regime",
    "catalyst",
    "custom",
]


class TradeTagItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tag_type: TagType
    value: str = Field(min_length=1, max_length=64)
    source: Literal["user", "ai"] = "user"


class ExecutionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    side: ExecutionSide
    deal_entry_type: DealEntryType = "in"
    qty: DecimalStr
    price: DecimalStr
    commission: DecimalStr = Field(default=Decimal("0"))
    swap: DecimalStr = Field(default=Decimal("0"))
    other_fees: DecimalStr = Field(default=Decimal("0"))
    taxes: DecimalStr = Field(default=Decimal("0"))
    broker_reported_pnl: DecimalStr | None = None
    event_time: datetime
    note: str = Field(default="", max_length=500)


class ManualTradeCreateRequest(BaseModel):
    """Supports both quick single-round-trip logging and explicit multi-fill manual entry."""

    model_config = ConfigDict(extra="forbid")

    account_id: str
    instrument_id: str
    direction: TradeDirection | None = None
    # Quick entry fields (used when executions list is empty):
    qty: DecimalStr | None = None
    entry_price: DecimalStr | None = None
    exit_price: DecimalStr | None = None
    open_time: datetime | None = None
    close_time: datetime | None = None
    commission: DecimalStr = Field(default=Decimal("0"))
    swap: DecimalStr = Field(default=Decimal("0"))
    other_fees: DecimalStr = Field(default=Decimal("0"))
    taxes: DecimalStr = Field(default=Decimal("0"))
    # Explicit multi-fill entry:
    executions: list[ExecutionInput] = Field(default_factory=list)

    # Plan & journal context
    trade_plan_id: str | None = None
    strategy_id: str | None = None
    planned_stop: DecimalStr | None = None
    planned_target: DecimalStr | None = None
    initial_planned_risk: DecimalStr | None = None
    setup: str = Field(default="", max_length=120)
    timeframe: str = Field(default="", max_length=24)
    notes: str = Field(default="", max_length=5000)
    tags: list[TradeTagItem] = Field(default_factory=list)
    checklist_responses: list[ChecklistResponseItem] = Field(default_factory=list)


class PsychologyReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    emotion_pre: str = Field(default="", max_length=64)
    emotion_during: str = Field(default="", max_length=64)
    emotion_post: str = Field(default="", max_length=64)
    confidence_score: int | None = Field(default=None, ge=1, le=5)
    fatigue_level: int | None = Field(default=None, ge=1, le=5)
    rule_followed: bool | None = None
    psychology_notes: str = Field(default="", max_length=2000)


class PostTradeReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_grade: Literal["A", "B", "C", "D", "F"] | None = None
    plan_adherence: Literal["followed", "partial", "violated", "no_plan"] | None = None
    exit_quality: Literal["planned", "early", "late", "stopped", "manual"] | None = None
    what_went_well: str = Field(default="", max_length=2000)
    what_failed: str = Field(default="", max_length=2000)
    lesson: str = Field(default="", max_length=2000)
    next_action: str = Field(default="", max_length=1000)


class TradeCommentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_type: Literal[
        "management",
        "stop_move",
        "partial_exit",
        "add_on",
        "missed_action",
        "note",
    ] = "note"
    comment: str = Field(min_length=1, max_length=2000)
    event_time: datetime | None = None


class TradeCommentPublic(BaseModel):
    id: str
    event_type: str
    comment: str
    event_time: datetime
    created_at: datetime


class TradeUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy_id: str | None = None
    setup: str | None = Field(default=None, max_length=120)
    timeframe: str | None = Field(default=None, max_length=24)
    planned_stop: DecimalStr | None = None
    planned_target: DecimalStr | None = None
    initial_planned_risk: DecimalStr | None = None
    notes: str | None = Field(default=None, max_length=5000)
    tags: list[TradeTagItem] | None = None
    checklist_responses: list[ChecklistResponseItem] | None = None
    psychology: PsychologyReport | None = None
    post_trade_review: PostTradeReview | None = None
    mae_price: DecimalStr | None = None
    mfe_price: DecimalStr | None = None
    mae_amount: DecimalStr | None = None
    mfe_amount: DecimalStr | None = None


class ExecutionPublic(BaseModel):
    id: str
    account_id: str
    instrument_id: str
    symbol: str
    side: ExecutionSide
    deal_entry_type: DealEntryType
    qty: DecimalStr
    price: DecimalStr
    commission: DecimalStr
    swap: DecimalStr
    other_fees: DecimalStr
    taxes: DecimalStr
    broker_reported_pnl: DecimalStr | None = None
    currency: str
    event_time: datetime
    provenance: Provenance
    position_key: str | None = None
    note: str = ""


class TradeRoundTripPublic(BaseModel):
    id: str
    user_id: str
    account_id: str
    instrument_id: str
    symbol: str
    asset_class: str
    accounting_mode: str
    cost_basis_method: str
    direction: TradeDirection
    status: TradeStatus
    open_time: datetime
    close_time: datetime | None = None
    hold_duration_seconds: int | None = None
    total_entry_qty: DecimalStr
    total_exit_qty: DecimalStr
    remaining_qty: DecimalStr
    avg_entry_price: DecimalStr
    avg_exit_price: DecimalStr | None = None
    planned_stop: DecimalStr | None = None
    planned_target: DecimalStr | None = None
    initial_planned_risk: DecimalStr | None = None
    mae_price: DecimalStr | None = None
    mfe_price: DecimalStr | None = None
    mae_amount: DecimalStr | None = None
    mfe_amount: DecimalStr | None = None
    mae_r: DecimalStr | None = None
    mfe_r: DecimalStr | None = None
    strategy_group_id: str | None = None
    strategy_group_name: str | None = None
    strategy_group_type: str | None = None
    gross_pnl: DecimalStr
    commission: DecimalStr
    swap_financing: DecimalStr
    other_fees: DecimalStr
    taxes: DecimalStr
    net_pnl: DecimalStr
    broker_reported_pnl: DecimalStr | None = None
    r_multiple: DecimalStr | None = None
    is_breakeven: bool
    currency: str
    provenance: Provenance
    has_user_overrides: bool
    calculation_version: str
    trade_plan_id: str | None = None
    strategy_id: str | None = None
    strategy_version: int | None = None
    setup: str
    timeframe: str
    notes: str
    tags: list[TradeTagItem]
    checklist_responses: list[ChecklistResponseItem]
    psychology: PsychologyReport
    post_trade_review: PostTradeReview
    in_trade_comments: list[TradeCommentPublic]
    execution_ids: list[str]
    screenshot_count: int = 0
    created_at: datetime
    updated_at: datetime


class TradeListResponse(BaseModel):
    items: list[TradeRoundTripPublic]
    total: int


StrategyGroupType = Literal[
    "vertical_spread",
    "iron_condor",
    "straddle",
    "strangle",
    "calendar",
    "basket",
    "custom",
]


class StrategyGroupCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    group_type: StrategyGroupType = "vertical_spread"
    trade_ids: list[str] = Field(min_length=2, max_length=20)
    notes: str = Field(default="", max_length=1000)


class StrategyGroupPublic(BaseModel):
    id: str
    user_id: str
    name: str
    group_type: StrategyGroupType
    trade_ids: list[str]
    combined_net_pnl: DecimalStr
    currency: str
    notes: str
    created_at: datetime


class BulkTradeUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trade_ids: list[str] = Field(min_length=1, max_length=200)
    strategy_id: str | None = None
    setup: str | None = Field(default=None, max_length=120)
    timeframe: str | None = Field(default=None, max_length=32)
    add_tags: list[TradeTagItem] = Field(default_factory=list, max_length=20)
    remove_tag_values: list[str] = Field(default_factory=list, max_length=20)


class BulkTradeUpdateResponse(BaseModel):
    updated_count: int
    trade_ids: list[str]
