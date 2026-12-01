from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.decimal_utils import DecimalStr

AssetClass = Literal[
    "forex",
    "cfd",
    "stocks_etfs",
    "futures",
    "options",
    "crypto_spot",
    "crypto_derivatives",
    "commodities_indices",
]

ProfitCalcMode = Literal[
    "forex",
    "cfd",
    "futures",
    "stock",
    "option",
    "crypto_spot",
    "crypto_perp",
]


class InstrumentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    canonical_symbol: str = Field(min_length=1, max_length=40)
    display_name: str = Field(min_length=1, max_length=120)
    aliases: list[str] = Field(default_factory=list, max_length=25)
    asset_class: AssetClass
    quote_currency: str = Field(min_length=2, max_length=10)
    base_currency: str | None = Field(default=None, max_length=10)
    exchange: str = Field(default="OTC", min_length=1, max_length=40)
    contract_size: DecimalStr = Field(default=Decimal("1"))
    pip_size: DecimalStr = Field(default=Decimal("0.0001"))
    tick_size: DecimalStr = Field(default=Decimal("0.0001"))
    qty_precision: int = Field(default=2, ge=0, le=8)
    price_precision: int = Field(default=5, ge=0, le=8)
    profit_calc_mode: ProfitCalcMode = "cfd"
    trading_timezone: str = Field(default="UTC", min_length=1, max_length=64)

    @field_validator("canonical_symbol", "quote_currency")
    @classmethod
    def uppercase_symbol(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("aliases")
    @classmethod
    def normalize_aliases(cls, values: list[str]) -> list[str]:
        return [v.strip().upper() for v in values if v.strip()]


class InstrumentPublic(BaseModel):
    id: str
    canonical_symbol: str
    display_name: str
    aliases: list[str]
    asset_class: AssetClass
    quote_currency: str
    base_currency: str | None = None
    exchange: str
    contract_size: DecimalStr
    pip_size: DecimalStr
    tick_size: DecimalStr
    qty_precision: int
    price_precision: int
    profit_calc_mode: ProfitCalcMode
    trading_timezone: str
    scope: Literal["global", "user"]
    user_id: str | None = None
    created_at: datetime
