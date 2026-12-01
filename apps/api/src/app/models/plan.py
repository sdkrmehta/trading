from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.decimal_utils import DecimalStr

PlanStatus = Literal["draft", "watching", "taken", "skipped", "expired"]
TradeDirection = Literal["long", "short"]


class ChecklistResponseItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1, max_length=64)
    label_snapshot: str = Field(min_length=1, max_length=200)
    checked: bool = False
    note: str = Field(default="", max_length=500)


class TradePlanCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: str
    instrument_id: str
    strategy_id: str | None = None
    side: TradeDirection
    thesis: str = Field(min_length=1, max_length=3000)
    market_context: str = Field(default="", max_length=2000)
    setup: str = Field(default="", max_length=120)
    entry_trigger: str = Field(default="", max_length=500)
    invalidation: str = Field(default="", max_length=500)
    skip_criteria: str = Field(default="", max_length=500)
    planned_entry: DecimalStr | None = None
    planned_stop: DecimalStr | None = None
    planned_target: DecimalStr | None = None
    planned_risk_amount: DecimalStr | None = None
    planned_size: DecimalStr | None = None
    checklist_responses: list[ChecklistResponseItem] = Field(default_factory=list)
    status: PlanStatus = "watching"


class TradePlanUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy_id: str | None = None
    side: TradeDirection | None = None
    thesis: str | None = Field(default=None, min_length=1, max_length=3000)
    market_context: str | None = Field(default=None, max_length=2000)
    setup: str | None = Field(default=None, max_length=120)
    entry_trigger: str | None = Field(default=None, max_length=500)
    invalidation: str | None = Field(default=None, max_length=500)
    skip_criteria: str | None = Field(default=None, max_length=500)
    planned_entry: DecimalStr | None = None
    planned_stop: DecimalStr | None = None
    planned_target: DecimalStr | None = None
    planned_risk_amount: DecimalStr | None = None
    planned_size: DecimalStr | None = None
    checklist_responses: list[ChecklistResponseItem] | None = None
    status: PlanStatus | None = None
    trade_id: str | None = None


class TradePlanPublic(BaseModel):
    id: str
    user_id: str
    account_id: str
    instrument_id: str
    symbol: str
    strategy_id: str | None = None
    strategy_version: int | None = None
    trade_id: str | None = None
    side: TradeDirection
    thesis: str
    market_context: str
    setup: str
    entry_trigger: str
    invalidation: str
    skip_criteria: str
    planned_entry: DecimalStr | None = None
    planned_stop: DecimalStr | None = None
    planned_target: DecimalStr | None = None
    planned_risk_amount: DecimalStr | None = None
    planned_size: DecimalStr | None = None
    expected_r: DecimalStr | None = None
    checklist_responses: list[ChecklistResponseItem]
    status: PlanStatus
    created_at: datetime
    updated_at: datetime
