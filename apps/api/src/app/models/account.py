from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.decimal_utils import DecimalStr

AccountType = Literal["live", "demo", "paper", "manual"]
AccountingMode = Literal["hedging", "netting"]
CostBasisMethod = Literal["weighted_avg", "fifo"]
AccountStatus = Literal["active", "archived"]


class AccountCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_name: str = Field(min_length=1, max_length=100)
    broker: str = Field(default="manual", min_length=1, max_length=64)
    account_type: AccountType = "manual"
    account_currency: str = Field(default="USD", min_length=3, max_length=3)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    starting_balance: DecimalStr = Field(default=Decimal("0"))
    # Approved decision: manual accounts default to hedging; netting defaults to weighted_avg.
    accounting_mode: AccountingMode | None = None
    cost_basis_method: CostBasisMethod = "weighted_avg"
    external_account_id: str | None = Field(default=None, max_length=100)

    @field_validator("account_currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned.isalpha() or len(cleaned) != 3:
            raise ValueError("account_currency must be a 3-letter ISO currency code")
        return cleaned


class AccountUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_name: str | None = Field(default=None, min_length=1, max_length=100)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    starting_balance: DecimalStr | None = None
    accounting_mode: AccountingMode | None = None
    cost_basis_method: CostBasisMethod | None = None
    status: AccountStatus | None = None


class AccountPublic(BaseModel):
    id: str
    user_id: str
    account_name: str
    broker: str
    account_type: AccountType
    account_currency: str
    timezone: str
    starting_balance: DecimalStr
    accounting_mode: AccountingMode
    cost_basis_method: CostBasisMethod
    external_account_id: str | None = None
    status: AccountStatus
    created_at: datetime
    updated_at: datetime
