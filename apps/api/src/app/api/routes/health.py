from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status

from app.api.deps import get_app_settings
from app.core.config import Settings
from app.core.security import SecretBox
from app.models.health import HealthResponse, ReadinessChecks, ReadinessResponse

router = APIRouter(prefix="/health", tags=["health"])


@router.get("", response_model=HealthResponse)
@router.head("", include_in_schema=False)
async def liveness(settings: Settings = Depends(get_app_settings)) -> HealthResponse:
    """Fast process liveness endpoint for Render and load balancers."""
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        environment=settings.app_env,
        version=settings.app_version,
    )


@router.get("/ready", response_model=ReadinessResponse)
async def readiness(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_app_settings),
) -> ReadinessResponse:
    """Readiness check confirming MongoDB ping, index bootstrap, and encryption key setup."""
    mongo = request.app.state.mongo
    db_ok = False
    try:
        db_ok = await mongo.ping()
    except Exception:
        db_ok = False

    indexes_ready = bool(getattr(request.app.state, "indexes_ready", False))

    encryption_ok = False
    try:
        SecretBox(settings.credentials_encryption_key.get_secret_value())
        encryption_ok = True
    except Exception:
        encryption_ok = False

    is_ready = db_ok and encryption_ok
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return ReadinessResponse(
        status="ready" if is_ready else "degraded",
        environment=settings.app_env,
        checks=ReadinessChecks(
            database="ok" if db_ok else "error",
            indexes_ready=indexes_ready,
            encryption_configured=encryption_ok,
        ),
    )
