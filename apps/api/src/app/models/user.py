from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.decimal_utils import DecimalStr


class UserPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: Literal["dark", "light"] = "dark"
    default_risk_percent: DecimalStr = Field(default=Decimal("1.0"))


class UserPublic(BaseModel):
    id: str
    email: EmailStr
    display_name: str
    role: Literal["owner", "member"] = "owner"
    timezone: str
    base_currency: str
    preferences: UserPreferences
    created_at: datetime
    last_login_at: datetime | None = None


class UserUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    base_currency: str | None = Field(default=None, min_length=3, max_length=3)
    preferences: UserPreferences | None = None

    @field_validator("base_currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if not cleaned.isalpha() or len(cleaned) != 3:
            raise ValueError("base_currency must be a 3-letter ISO currency code")
        return cleaned
