from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.decimal_utils import DecimalStr

CashMovementType = Literal["deposit", "withdrawal", "dividend", "fee_adjustment", "interest"]


class CashMovementCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: str
    movement_type: CashMovementType
    amount: DecimalStr
    currency: str = Field(min_length=3, max_length=3)
    event_time: datetime
    notes: str = Field(default="", max_length=500)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned.isalpha() or len(cleaned) != 3:
            raise ValueError("currency must be a 3-letter ISO currency code")
        return cleaned


class CashMovementPublic(BaseModel):
    id: str
    user_id: str
    account_id: str
    movement_type: CashMovementType
    amount: DecimalStr
    currency: str
    event_time: datetime
    provenance: str
    notes: str
    created_at: datetime
