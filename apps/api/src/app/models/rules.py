from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.decimal_utils import DecimalStr

RuleSeverity = Literal["critical", "warning"]
BreachScope = Literal["day", "trade", "habit"]


class TradingRuleSetCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=100)
    account_id: str | None = None
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    close_previous: bool = True

    max_daily_loss: DecimalStr | None = Field(default=None, gt=Decimal("0"))
    max_trades_per_day: int | None = Field(default=None, ge=1, le=200)
    max_consecutive_losses_per_day: int | None = Field(default=None, ge=1, le=50)
    max_risk_per_trade: DecimalStr | None = Field(default=None, gt=Decimal("0"))
    max_total_drawdown: DecimalStr | None = Field(default=None, gt=Decimal("0"))
    max_trailing_drawdown: DecimalStr | None = Field(default=None, gt=Decimal("0"))
    max_best_day_profit_share_pct: DecimalStr | None = Field(
        default=None, gt=Decimal("0"), le=Decimal("100")
    )

    require_stop_loss: bool = False
    require_initial_risk: bool = False
    require_playbook: bool = False
    require_pre_trade_checklist: bool = False
    require_post_trade_review: bool = False
    require_daily_journal: bool = False

    weekly_pnl_target: DecimalStr | None = Field(default=None, gt=Decimal("0"))
    weekly_min_adherence_pct: DecimalStr = Field(
        default=Decimal("85"), ge=Decimal("0"), le=Decimal("100")
    )
    is_active: bool = True


class TradingRuleSetUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=100)
    effective_to: datetime | None = None
    max_daily_loss: DecimalStr | None = Field(default=None, gt=Decimal("0"))
    max_trades_per_day: int | None = Field(default=None, ge=1, le=200)
    max_consecutive_losses_per_day: int | None = Field(default=None, ge=1, le=50)
    max_risk_per_trade: DecimalStr | None = Field(default=None, gt=Decimal("0"))
    max_total_drawdown: DecimalStr | None = Field(default=None, gt=Decimal("0"))
    max_trailing_drawdown: DecimalStr | None = Field(default=None, gt=Decimal("0"))
    max_best_day_profit_share_pct: DecimalStr | None = Field(
        default=None, gt=Decimal("0"), le=Decimal("100")
    )
    require_stop_loss: bool | None = None
    require_initial_risk: bool | None = None
    require_playbook: bool | None = None
    require_pre_trade_checklist: bool | None = None
    require_post_trade_review: bool | None = None
    require_daily_journal: bool | None = None
    weekly_pnl_target: DecimalStr | None = Field(default=None, gt=Decimal("0"))
    weekly_min_adherence_pct: DecimalStr | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("100")
    )
    is_active: bool | None = None


class TradingRuleSetPublic(BaseModel):
    id: str
    user_id: str
    account_id: str | None = None
    name: str
    effective_from: datetime
    effective_to: datetime | None = None
    max_daily_loss: DecimalStr | None = None
    max_trades_per_day: int | None = None
    max_consecutive_losses_per_day: int | None = None
    max_risk_per_trade: DecimalStr | None = None
    max_total_drawdown: DecimalStr | None = None
    max_trailing_drawdown: DecimalStr | None = None
    max_best_day_profit_share_pct: DecimalStr | None = None
    require_stop_loss: bool
    require_initial_risk: bool
    require_playbook: bool
    require_pre_trade_checklist: bool
    require_post_trade_review: bool
    require_daily_journal: bool
    weekly_pnl_target: DecimalStr | None = None
    weekly_min_adherence_pct: DecimalStr
    is_active: bool
    created_at: datetime
    updated_at: datetime


class RuleBreachItem(BaseModel):
    rule_code: str
    severity: RuleSeverity
    scope: BreachScope
    date_local: str
    trade_id: str | None = None
    account_id: str | None = None
    rule_set_name: str
    message: str


class DayRuleEvaluation(BaseModel):
    date: str
    trade_count: int
    net_pnl: DecimalStr
    adherence_score_pct: DecimalStr
    breach_count: int
    critical_breach_count: int
    breaches: list[RuleBreachItem] = Field(default_factory=list)
    has_pre_market_done: bool = False
    has_post_market_done: bool = False
    has_daily_journal: bool = False


class TopViolatedRuleItem(BaseModel):
    rule_code: str
    count: int
    label: str


class HabitCompletionMetrics(BaseModel):
    pre_market_pct: DecimalStr | None = None
    post_market_pct: DecimalStr | None = None
    post_review_pct: DecimalStr | None = None
    checklist_pct: DecimalStr | None = None
    trading_days: int
    closed_trades: int


class CoachingLoopSummary(BaseModel):
    window_label: str
    date_from: str
    date_to: str
    display_timezone: str
    active_rule_set_names: list[str]
    total_trading_days: int
    green_days_no_breach: int
    current_clean_day_streak: int
    best_clean_day_streak: int
    overall_adherence_score_pct: DecimalStr
    total_breaches: int
    critical_breaches: int
    top_violated_rules: list[TopViolatedRuleItem]
    habit_completion: HabitCompletionMetrics
    weekly_pnl: DecimalStr
    weekly_pnl_target: DecimalStr | None = None
    weekly_target_progress_pct: DecimalStr | None = None
    day_evaluations: list[DayRuleEvaluation]
    action_items: list[str]
