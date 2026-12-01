from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["ok"]
    app_name: str
    environment: str
    version: str


class ReadinessChecks(BaseModel):
    database: Literal["ok", "error"]
    indexes_ready: bool
    encryption_configured: bool


class ReadinessResponse(BaseModel):
    status: Literal["ready", "degraded"]
    environment: str
    checks: ReadinessChecks
