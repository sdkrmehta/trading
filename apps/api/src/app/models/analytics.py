from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.core.decimal_utils import DecimalStr


class AnalyticsAssumptions(BaseModel):
    calculation_version: str
    display_timezone: str
    breakeven_rule: str
    equity_curve_basis: str
    sharpe_return_interval: str
    annualization_days: int
    risk_free_rate: str
    slippage_reference: str
    reporting_currency: str | None = None
    fx_conversion_applied: bool = False
    fx_sources_used: list[str] = Field(default_factory=list)
    fx_missing_pairs: list[str] = Field(default_factory=list)
    multi_leg_grouping_applied: bool = False
    multi_currency_warning: str | None = None
    sample_warnings: list[str] = Field(default_factory=list)


class AnalyticsSummaryKPIs(BaseModel):
    total_closed_trades: int
    open_trades_count: int
    win_count: int
    loss_count: int
    breakeven_count: int
    gross_pnl: DecimalStr
    total_commission: DecimalStr
    total_swap: DecimalStr
    total_other_fees: DecimalStr
    total_taxes: DecimalStr
    total_fees: DecimalStr
    net_pnl: DecimalStr
    win_rate_pct: DecimalStr | None = None
    profit_factor: DecimalStr | None = None
    expectancy: DecimalStr | None = None
    expectancy_r: DecimalStr | None = None
    r_sample_count: int
    avg_win: DecimalStr | None = None
    avg_loss: DecimalStr | None = None
    largest_win: DecimalStr | None = None
    largest_loss: DecimalStr | None = None
    avg_hold_seconds: int | None = None
    max_drawdown: DecimalStr
    max_drawdown_pct: DecimalStr | None = None
    recovery_factor: DecimalStr | None = None
    max_consecutive_wins: int
    max_consecutive_losses: int
    current_streak: int
    sharpe_ratio: DecimalStr | None = None
    sortino_ratio: DecimalStr | None = None
    trading_days_count: int
    sqn: DecimalStr | None = None
    avg_execution_slippage: DecimalStr | None = None
    slippage_sample_count: int
    avg_mae_r: DecimalStr | None = None
    avg_mfe_r: DecimalStr | None = None
    avg_capture_efficiency_pct: DecimalStr | None = None
    excursion_sample_count: int = 0
    currencies_present: list[str] = Field(default_factory=list)


class EquityCurvePoint(BaseModel):
    index: int
    timestamp: datetime
    date_local: str
    trade_id: str | None = None
    symbol: str | None = None
    event_type: Literal["trade", "cash_movement"]
    delta_pnl: DecimalStr
    cumulative_trading_pnl: DecimalStr
    realized_equity: DecimalStr
    cash_flow_delta: DecimalStr
    cash_flow_adjusted_equity: DecimalStr
    drawdown: DecimalStr
    drawdown_pct: DecimalStr | None = None


class SliceBreakdownItem(BaseModel):
    key: str
    label: str
    trade_count: int
    win_count: int
    loss_count: int
    breakeven_count: int
    win_rate_pct: DecimalStr | None = None
    gross_pnl: DecimalStr
    total_fees: DecimalStr
    net_pnl: DecimalStr
    profit_factor: DecimalStr | None = None
    expectancy: DecimalStr | None = None
    avg_r: DecimalStr | None = None
    checklist_adherence_pct: DecimalStr | None = None
    supporting_trade_ids: list[str] = Field(default_factory=list)


class AnalyticsOverviewResponse(BaseModel):
    assumptions: AnalyticsAssumptions
    kpis: AnalyticsSummaryKPIs
    best_setup: SliceBreakdownItem | None = None
    worst_setup: SliceBreakdownItem | None = None
    equity_curve: list[EquityCurvePoint]


class StrategyAnalyticsResponse(BaseModel):
    assumptions: AnalyticsAssumptions
    by_strategy: list[SliceBreakdownItem]
    by_setup: list[SliceBreakdownItem]
    by_tag: list[SliceBreakdownItem]


class TimeAnalyticsResponse(BaseModel):
    assumptions: AnalyticsAssumptions
    by_hour: list[SliceBreakdownItem]
    by_weekday: list[SliceBreakdownItem]
    by_session: list[SliceBreakdownItem]
    by_hold_bucket: list[SliceBreakdownItem]


class RiskExecutionAnalyticsResponse(BaseModel):
    assumptions: AnalyticsAssumptions
    kpis: AnalyticsSummaryKPIs
    by_direction: list[SliceBreakdownItem]
    by_execution_grade: list[SliceBreakdownItem]
    by_plan_adherence: list[SliceBreakdownItem]
    by_account: list[SliceBreakdownItem]
    by_instrument: list[SliceBreakdownItem]
    by_asset_class: list[SliceBreakdownItem]
    by_provenance: list[SliceBreakdownItem]
    by_emotion: list[SliceBreakdownItem] = Field(default_factory=list)
    by_confidence: list[SliceBreakdownItem] = Field(default_factory=list)
    by_mistake_tag: list[SliceBreakdownItem] = Field(default_factory=list)


def zero_decimal() -> Decimal:
    return Decimal("0")
