from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExnessConnectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: str | None = Field(default=None, description="Existing internal account ID to link")
    account_name: str = Field(default="Exness Trading Account", min_length=1, max_length=100)
    external_account_id: str = Field(min_length=1, max_length=64)
    access_point_url: str = Field(
        default="https://api.exness-api.com",
        min_length=8,
        max_length=200,
    )
    credential_mode: Literal["encrypted_db", "env_vars"] = "encrypted_db"
    api_key: str | None = Field(default=None, max_length=256)
    private_key: str | None = Field(default=None, max_length=4096)
    read_only_confirmed: bool = True

    @field_validator("access_point_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not (cleaned.startswith("https://") or cleaned.startswith("http://localhost")):
            raise ValueError("access_point_url must use https://")
        return cleaned


class ExnessAccountStatusPublic(BaseModel):
    account_id: str
    account_name: str
    external_account_id: str
    access_point_url: str
    credential_mode: Literal["encrypted_db", "env_vars", "none"]
    api_key_masked: str | None = None
    has_credentials: bool
    read_only_scope: bool
    accounting_mode: Literal["hedging", "netting"]
    account_currency: str
    history_max_days: int | None = None
    last_sync_at: datetime | None = None
    last_sync_status: str | None = None
    last_cursor: str | None = None
    history_coverage_warning: str | None = None
    reconciliation_warnings: list[str] = Field(default_factory=list)


class ExnessConnectionTestResponse(BaseModel):
    ok: bool
    external_account_id: str
    account_currency: str
    accounting_mode: Literal["hedging", "netting"]
    history_max_days: int | None = None
    max_deals_per_request: int = 200
    unsupported_markets_note: str
    warnings: list[str] = Field(default_factory=list)


class SyncJobPublic(BaseModel):
    id: str
    account_id: str
    connector: str
    status: Literal["running", "succeeded", "failed", "rate_limited"]
    started_at: datetime
    completed_at: datetime | None = None
    cursor: str | None = None
    deals_fetched: int = 0
    orders_fetched: int = 0
    executions_imported: int = 0
    cash_imported: int = 0
    duplicates_skipped: int = 0
    reconstructed_trades: int = 0
    unknown_symbols: list[str] = Field(default_factory=list)
    reconciliation_warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class ExnessSyncHealthResponse(BaseModel):
    account: ExnessAccountStatusPublic
    recent_jobs: list[SyncJobPublic]


class DataQualityDashboardResponse(BaseModel):
    total_trades: int
    complete_fees_pct: str
    broker_linked_pct: str
    unresolved_symbols: list[str]
    unknown_timezone_accounts: int
    duplicate_events_prevented: int
    unclassified_trades: int
    sync_failures_count: int
