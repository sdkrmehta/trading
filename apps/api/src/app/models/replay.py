from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.decimal_utils import DecimalStr

CandleSource = Literal["csv_import", "manual", "exness_candles", "other"]
CandleTimeframe = Literal["1m", "5m", "15m", "1h", "4h", "1d"]


class CandleBarPublic(BaseModel):
    timestamp: datetime
    open: DecimalStr
    high: DecimalStr
    low: DecimalStr
    close: DecimalStr
    volume: DecimalStr
    source: CandleSource
    license_note: str


class CandleImportResponse(BaseModel):
    symbol: str
    timeframe: CandleTimeframe
    source: CandleSource
    license_note: str
    inserted_count: int
    updated_count: int


class ReplayFillMarker(BaseModel):
    execution_id: str
    event_time: datetime
    side: str
    deal_entry_type: str
    qty: DecimalStr
    price: DecimalStr
    commission: DecimalStr


class ReplaySimulateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timeframe: CandleTimeframe = "15m"
    hypothetical_stop_price: DecimalStr | None = None
    hypothetical_target_price: DecimalStr | None = None
    trailing_stop_points: DecimalStr | None = None
    slippage_points: DecimalStr = Field(default=Decimal("0"))
    simulated_commission: DecimalStr | None = None
    conservative_stop_first: bool = True


class ReplayBarPoint(BaseModel):
    index: int
    timestamp: datetime
    open: DecimalStr
    high: DecimalStr
    low: DecimalStr
    close: DecimalStr
    volume: DecimalStr
    running_pnl: DecimalStr
    running_r: DecimalStr | None
    triggered_event: Literal["none", "stop", "target", "trailing_stop", "end_of_window"]


class WhatIfComparison(BaseModel):
    actual_net_pnl: DecimalStr
    actual_r_multiple: DecimalStr | None
    simulated_exit_time: datetime | None
    simulated_exit_price: DecimalStr | None
    simulated_exit_reason: Literal[
        "stop", "target", "trailing_stop", "end_of_window", "no_bars"
    ]
    simulated_gross_pnl: DecimalStr
    simulated_fees: DecimalStr
    simulated_net_pnl: DecimalStr
    simulated_r_multiple: DecimalStr | None
    delta_net_pnl: DecimalStr
    bar_conflict_count: int


class ReplaySimulationResponse(BaseModel):
    trade_id: str
    symbol: str
    direction: Literal["long", "short"]
    timeframe: CandleTimeframe
    candles: list[ReplayBarPoint]
    fill_markers: list[ReplayFillMarker]
    comparison: WhatIfComparison
    data_provenance: list[str]
    license_notices: list[str]
    assumptions: dict[str, str]
    limitations: list[str]
