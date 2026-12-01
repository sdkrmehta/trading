from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.decimal_utils import DecimalStr

ImportPreset = Literal["auto", "exness_mt5_deals", "generic_executions", "generic_roundtrips"]
DecimalFormat = Literal["dot", "comma"]
BatchStatus = Literal["committed", "rolled_back"]


class StatementExpectedTotals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_net_pnl: DecimalStr | None = None
    expected_commission: DecimalStr | None = None
    expected_swap: DecimalStr | None = None
    expected_cash_flow: DecimalStr | None = None


class ImportRowPreview(BaseModel):
    row_number: int
    status: Literal["valid", "duplicate", "error", "unknown_symbol", "cash_movement"]
    symbol: str = ""
    side: str = ""
    qty: str = ""
    price: str = ""
    event_time_utc: str = ""
    commission: str = "0"
    swap: str = "0"
    broker_reported_pnl: str | None = None
    error: str | None = None


class ImportComputedTotals(BaseModel):
    execution_rows: int
    cash_movement_rows: int
    duplicate_rows: int
    error_rows: int
    unknown_symbol_rows: int
    total_commission: DecimalStr = Field(default=Decimal("0"))
    total_swap: DecimalStr = Field(default=Decimal("0"))
    total_other_fees: DecimalStr = Field(default=Decimal("0"))
    total_broker_pnl: DecimalStr = Field(default=Decimal("0"))
    total_cash_flow: DecimalStr = Field(default=Decimal("0"))


class ImportPreviewResponse(BaseModel):
    filename: str
    file_hash: str
    detected_preset: Literal["exness_mt5_deals", "generic_executions", "generic_roundtrips"]
    sheet_names: list[str]
    selected_sheet: str | None = None
    headers: list[str]
    suggested_mapping: dict[str, str]
    total_rows: int
    unknown_symbols: list[str]
    computed_totals: ImportComputedTotals
    reconciliation_warnings: list[str]
    sample_rows: list[ImportRowPreview]
    raw_sample_rows: list[dict[str, str]]


class ImportBatchPublic(BaseModel):
    id: str
    user_id: str
    account_id: str
    filename: str
    file_hash: str
    preset_used: str
    source_timezone: str
    decimal_format: DecimalFormat
    status: BatchStatus
    total_rows: int
    imported_executions_count: int
    imported_cash_count: int
    reconstructed_trades_count: int
    skipped_duplicate_count: int
    error_row_count: int
    unknown_symbols: list[str]
    skipped_rows: list[ImportRowPreview]
    computed_totals: ImportComputedTotals
    statement_expected_totals: StatementExpectedTotals | None = None
    reconciliation_warnings: list[str]
    created_at: datetime
    rolled_back_at: datetime | None = None
