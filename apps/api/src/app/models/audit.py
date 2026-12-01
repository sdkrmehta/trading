from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class AuditLogEntry(BaseModel):
    id: str
    user_id: str | None
    action: str
    resource_type: str
    resource_id: str | None = None
    request_id: str | None = None
    ip_hash: str | None = None
    metadata: dict[str, Any] = {}
    created_at: datetime


class AuditLogListResponse(BaseModel):
    items: list[AuditLogEntry]
    total: int
