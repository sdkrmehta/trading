from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from bson import ObjectId

from app.models.audit import AuditLogEntry, AuditLogListResponse


async def record_audit_event(
    db: Any,
    *,
    user_id: ObjectId | None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    request_id: str | None = None,
    ip_hash: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> str:
    """Append an immutable audit log record."""
    doc = {
        "user_id": user_id,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "request_id": request_id,
        "ip_hash": ip_hash,
        "metadata": metadata or {},
        "created_at": datetime.now(UTC),
    }
    result = await db["audit_logs"].insert_one(doc)
    return str(result.inserted_id)


async def list_user_audit_logs(
    db: Any,
    *,
    user_id: ObjectId,
    limit: int = 50,
    offset: int = 0,
) -> AuditLogListResponse:
    """Return paginated audit log events strictly scoped to user_id."""
    query = {"user_id": user_id}
    total = await db["audit_logs"].count_documents(query)
    cursor = (
        db["audit_logs"]
        .find(query)
        .sort("created_at", -1)
        .skip(offset)
        .limit(limit)
    )
    rows = await cursor.to_list(length=limit)
    items = [
        AuditLogEntry(
            id=str(row["_id"]),
            user_id=str(row["user_id"]) if row.get("user_id") is not None else None,
            action=row["action"],
            resource_type=row["resource_type"],
            resource_id=row.get("resource_id"),
            request_id=row.get("request_id"),
            ip_hash=row.get("ip_hash"),
            metadata=row.get("metadata", {}),
            created_at=row["created_at"],
        )
        for row in rows
    ]
    return AuditLogListResponse(items=items, total=total)
