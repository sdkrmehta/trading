from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ChecklistItemDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=200)
    required: bool = True


class StrategyCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    entry_rules: list[str] = Field(default_factory=list, max_length=30)
    exit_rules: list[str] = Field(default_factory=list, max_length=30)
    invalidation_rules: list[str] = Field(default_factory=list, max_length=30)
    checklist_items: list[ChecklistItemDef] = Field(default_factory=list, max_length=30)
    preferred_market_conditions: list[str] = Field(default_factory=list, max_length=20)
    preferred_timeframes: list[str] = Field(default_factory=list, max_length=10)


class StrategyUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    entry_rules: list[str] | None = Field(default=None, max_length=30)
    exit_rules: list[str] | None = Field(default=None, max_length=30)
    invalidation_rules: list[str] | None = Field(default=None, max_length=30)
    checklist_items: list[ChecklistItemDef] | None = Field(default=None, max_length=30)
    preferred_market_conditions: list[str] | None = Field(default=None, max_length=20)
    preferred_timeframes: list[str] | None = Field(default=None, max_length=10)
    is_active: bool | None = None


class StrategyPublic(BaseModel):
    id: str
    user_id: str
    strategy_key: str
    version: int
    is_active: bool
    name: str
    description: str
    entry_rules: list[str]
    exit_rules: list[str]
    invalidation_rules: list[str]
    checklist_items: list[ChecklistItemDef]
    preferred_market_conditions: list[str]
    preferred_timeframes: list[str]
    created_at: datetime
