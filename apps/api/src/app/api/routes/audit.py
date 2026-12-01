from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.api.deps import AuthenticatedPrincipal, get_current_principal, get_db
from app.models.audit import AuditLogListResponse
from app.services.audit_service import list_user_audit_logs

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("", response_model=AuditLogListResponse)
async def get_my_audit_logs(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Any = Depends(get_db),
) -> AuditLogListResponse:
    """Return audit trail scoped strictly to the authenticated user."""
    return await list_user_audit_logs(db, user_id=principal.user_id, limit=limit, offset=offset)
