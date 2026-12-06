from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.decimal_utils import DecimalStr

FxSource = Literal["manual", "broker_settlement", "frankfurter_ecb"]


class FxRateUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_currency: str = Field(min_length=3, max_length=3)
    quote_currency: str = Field(min_length=3, max_length=3)
    rate: DecimalStr = Field(gt=Decimal("0"))
    rate_time: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source: FxSource = "manual"

    @field_validator("base_currency", "quote_currency")
    @classmethod
    def upper_iso(cls, v: str) -> str:
        clean = v.strip().upper()
        if len(clean) != 3 or not clean.isalpha():
            raise ValueError("Currency must be a 3-letter ISO code")
        return clean


class FxRatePublic(BaseModel):
    id: str
    base_currency: str
    quote_currency: str
    rate: DecimalStr
    rate_time: datetime
    source: str
    created_at: datetime


class FxSyncResponse(BaseModel):
    base_currency: str
    synced_count: int
    rates: list[FxRatePublic]
