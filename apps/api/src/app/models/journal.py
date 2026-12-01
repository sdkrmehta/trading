from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.decimal_utils import DecimalStr

JournalSession = Literal["pre_market", "asia", "london", "new_york", "daily", "other"]


class JournalEntryUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    session: JournalSession = "daily"
    account_ids: list[str] = Field(default_factory=list)
    preparation: str = Field(default="", max_length=3000)
    watchlist_notes: str = Field(default="", max_length=2000)
    market_conditions: str = Field(default="", max_length=2000)
    session_plan: str = Field(default="", max_length=2000)
    emotional_state: str = Field(default="", max_length=200)
    fatigue_level: int | None = Field(default=None, ge=1, le=5)
    daily_review: str = Field(default="", max_length=3000)
    lessons: str = Field(default="", max_length=2000)
    tomorrows_focus: str = Field(default="", max_length=1500)
    daily_loss_limit: DecimalStr | None = None
    max_trades_limit: int | None = Field(default=None, ge=0, le=500)
    rule_violations: list[str] = Field(default_factory=list, max_length=20)
    pre_market_checklist_done: bool = False
    post_market_review_done: bool = False

    @field_validator("date")
    @classmethod
    def validate_iso_date(cls, value: str) -> str:
        datetime.strptime(value, "%Y-%m-%d")
        return value


class JournalEntryPublic(BaseModel):
    id: str
    user_id: str
    date: str
    session: JournalSession
    account_ids: list[str]
    preparation: str
    watchlist_notes: str
    market_conditions: str
    session_plan: str
    emotional_state: str
    fatigue_level: int | None = None
    daily_review: str
    lessons: str
    tomorrows_focus: str
    daily_loss_limit: DecimalStr | None = None
    max_trades_limit: int | None = None
    rule_violations: list[str]
    pre_market_checklist_done: bool
    post_market_review_done: bool
    created_at: datetime
    updated_at: datetime


class CalendarDaySummary(BaseModel):
    date: str
    trade_count: int
    win_count: int
    loss_count: int
    breakeven_count: int
    gross_pnl: DecimalStr
    net_pnl: DecimalStr
    daily_r: DecimalStr | None = None
    screenshot_count: int
    rule_violation_count: int
    critical_breach_count: int = 0
    adherence_score_pct: DecimalStr = Decimal("100")
    breach_codes: list[str] = Field(default_factory=list)
    breach_messages: list[str] = Field(default_factory=list)
    pre_market_done: bool = False
    post_market_done: bool = False
    has_journal_entry: bool
    trade_ids: list[str]


class CalendarMonthResponse(BaseModel):
    year: int
    month: int
    timezone: str
    total_trades: int
    total_net_pnl: DecimalStr
    days: list[CalendarDaySummary]
