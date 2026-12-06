from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
import structlog
from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import (
    accounts,
    ai,
    analytics,
    audit,
    auth,
    cash,
    exness,
    exports,
    fx,
    health,
    imports,
    instruments,
    journal,
    media,
    plans,
    replay,
    rules,
    strategies,
    trades,
)
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.security import SlidingWindowRateLimiter
from app.db.indexes import ensure_indexes
from app.db.mongo import MongoManager
from app.db.seed import bootstrap_owner_from_env
from app.services.account_service import DomainError
from app.services.ai_gateway import AIProviderProtocol, ToolFreeHttpAiGateway
from app.services.instrument_service import ensure_default_instruments
from app.services.media_storage import ObjectStorageProtocol, build_object_storage

logger = structlog.get_logger(__name__)


def create_app(
    settings_override: Settings | None = None,
    mongo_override: MongoManager | None = None,
    storage_override: ObjectStorageProtocol | None = None,
    ai_gateway_override: AIProviderProtocol | None = None,
    fx_transport_override: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = settings_override or get_settings()
    configure_logging(settings)

    mongo_manager = mongo_override or MongoManager(settings)
    object_storage = storage_override or build_object_storage(settings)
    ai_gateway: AIProviderProtocol = ai_gateway_override or ToolFreeHttpAiGateway()
    rate_limiter = SlidingWindowRateLimiter(
        max_attempts=settings.auth_rate_limit_max_attempts,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    auth_ip_max = (
        settings.auth_ip_rate_limit_max_attempts
        if settings.auth_ip_rate_limit_max_attempts is not None
        else max(settings.auth_rate_limit_max_attempts * 3, 25)
    )
    auth_ip_rate_limiter = SlidingWindowRateLimiter(
        max_attempts=auth_ip_max,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    heavy_rate_limiter = SlidingWindowRateLimiter(
        max_attempts=settings.heavy_rate_limit_max_attempts,
        window_seconds=settings.heavy_rate_limit_window_seconds,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await mongo_manager.connect()
        app.state.indexes_ready = False
        try:
            index_count = await ensure_indexes(mongo_manager.db)
            app.state.indexes_ready = True
            await bootstrap_owner_from_env(mongo_manager.db, settings)
            seeded_instruments = await ensure_default_instruments(mongo_manager.db)
            logger.info(
                "Application startup complete",
                app_env=settings.app_env,
                indexes_verified=index_count,
                instruments_seeded=seeded_instruments,
            )
        except Exception as exc:
            # Keep process alive for liveness reporting while readiness reports degraded.
            logger.error("Database startup initialization failed", error=str(exc))

        yield

        await mongo_manager.close()
        logger.info("Application shutdown complete")

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        docs_url="/docs" if settings.app_env == "development" else None,
        redoc_url="/redoc" if settings.app_env == "development" else None,
        openapi_url="/openapi.json" if settings.app_env == "development" else None,
        lifespan=lifespan,
    )

    app.state.settings = settings
    app.state.mongo = mongo_manager
    app.state.object_storage = object_storage
    app.state.ai_gateway = ai_gateway
    app.state.fx_transport = fx_transport_override
    app.state.rate_limiter = rate_limiter
    app.state.auth_ip_rate_limiter = auth_ip_rate_limiter
    app.state.heavy_rate_limiter = heavy_rate_limiter
    app.state.indexes_ready = False

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-Requested-With"],
    )

    @app.exception_handler(DomainError)
    async def handle_domain_error(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @app.middleware("http")
    async def request_context_and_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        request.state.request_id = request_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            app_env=settings.app_env,
            method=request.method,
            path=request.url.path,
        )
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("Unhandled application error")
            response = JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={"detail": "Internal server error", "request_id": request_id},
            )

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if settings.app_env in ("staging", "production"):
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path.startswith(
            (
                "/api/v1/auth",
                "/api/v1/audit-logs",
                "/api/v1/exports",
                "/api/v1/trades",
                "/api/v1/accounts",
                "/api/v1/ai",
                "/api/v1/connectors",
            )
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.include_router(health.router, prefix="/api/v1")
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(audit.router, prefix="/api/v1")
    app.include_router(accounts.router, prefix="/api/v1")
    app.include_router(instruments.router, prefix="/api/v1")
    app.include_router(strategies.router, prefix="/api/v1")
    app.include_router(plans.router, prefix="/api/v1")
    app.include_router(trades.router, prefix="/api/v1")
    app.include_router(journal.router, prefix="/api/v1")
    app.include_router(media.router, prefix="/api/v1")
    app.include_router(cash.router, prefix="/api/v1")
    app.include_router(exports.router, prefix="/api/v1")
    app.include_router(imports.router, prefix="/api/v1")
    app.include_router(exness.router, prefix="/api/v1")
    app.include_router(analytics.router, prefix="/api/v1")
    app.include_router(ai.router, prefix="/api/v1")
    app.include_router(rules.router, prefix="/api/v1")
    app.include_router(fx.router, prefix="/api/v1")
    app.include_router(replay.router, prefix="/api/v1")
    return app


app = create_app()
