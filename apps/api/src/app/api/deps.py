from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Any

import structlog
from bson import ObjectId
from fastapi import Depends, HTTPException, Request, UploadFile, status

from app.core.config import Settings, normalize_origin_url
from app.core.security import SlidingWindowRateLimiter, hash_ip
from app.services.account_service import DomainError
from app.services.auth_service import resolve_user_by_session_token

logger = structlog.get_logger(__name__)


@dataclass(slots=True)
class AuthenticatedPrincipal:
    user_id: ObjectId
    user_doc: dict[str, Any]
    session_token: str | None


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_db(request: Request) -> Any:
    return request.app.state.mongo.db


def get_rate_limiter(request: Request) -> SlidingWindowRateLimiter:
    limiter: SlidingWindowRateLimiter = request.app.state.rate_limiter
    return limiter


def get_auth_ip_rate_limiter(request: Request) -> SlidingWindowRateLimiter:
    limiter: SlidingWindowRateLimiter = request.app.state.auth_ip_rate_limiter
    return limiter


def enforce_heavy_rate_limit(scope: str) -> Any:
    """Dependency enforcing per-user/IP sliding-window limits on expensive endpoints."""

    async def _guard(
        request: Request,
        settings: Settings = Depends(get_app_settings),
        principal: AuthenticatedPrincipal = Depends(get_current_principal),
    ) -> AuthenticatedPrincipal:
        limiter: SlidingWindowRateLimiter | None = getattr(
            request.app.state, "heavy_rate_limiter", None
        )
        if limiter is not None:
            ip_hash = get_client_ip_hash(request, settings) or "unknown"
            key = f"{scope}:{principal.user_id}:{ip_hash}"
            allowed, retry_after = await limiter.check_and_record(key)
            if not allowed:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded for this operation. Please retry shortly.",
                    headers={"Retry-After": str(retry_after)},
                )
        return principal

    return _guard


def get_request_id(request: Request) -> str | None:
    req_id = getattr(request.state, "request_id", None)
    return str(req_id) if req_id is not None else None


def get_client_ip_hash(request: Request, settings: Settings) -> str | None:
    forwarded_for = request.headers.get("x-forwarded-for")
    hops = (
        [part.strip() for part in forwarded_for.split(",") if part.strip()]
        if forwarded_for
        else []
    )
    client_ip = hops[-1] if hops else (request.headers.get("x-real-ip") or "").strip() or None
    if not client_ip and request.client is not None:
        client_ip = request.client.host
    return hash_ip(client_ip, settings.session_secret.get_secret_value())


def _has_verified_proxy_origin(
    request: Request,
    settings: Settings,
    candidate_origin: str,
) -> bool:
    """Verify HMAC proof attached by the same-container Next.js BFF proxy for same-origin calls."""
    proxy_origin = normalize_origin_url(request.headers.get("x-tj-proxy-origin") or "")
    proxy_sig = (request.headers.get("x-tj-proxy-sig") or "").strip()
    if not proxy_origin or not proxy_sig or proxy_origin != candidate_origin:
        return False
    secret = settings.session_secret.get_secret_value().strip()
    if not secret:
        return False
    expected_sig = hmac.new(
        secret.encode("utf-8"),
        f"tj-proxy-origin:{proxy_origin}".encode(),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(proxy_sig, expected_sig)


def enforce_origin_on_mutation(request: Request, settings: Settings) -> None:
    """Validate Origin/Referer/CSRF headers on mutating requests to mitigate CSRF."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return

    sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if sec_fetch_site == "cross-site":
        logger.warning("Blocked cross-site mutating request via Sec-Fetch-Site")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-site mutation not permitted",
        )

    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    allowed = {
        norm
        for item in settings.cors_origins
        if (norm := normalize_origin_url(item))
    }

    has_session_cookie = bool(request.cookies.get(settings.session_cookie_name))
    has_bearer_only = bool(_extract_bearer_token(request)) and not has_session_cookie

    if origin:
        norm_origin = normalize_origin_url(origin)
        if not norm_origin or (
            norm_origin not in allowed
            and not _has_verified_proxy_origin(request, settings, norm_origin)
        ):
            logger.warning(
                "Blocked mutating request with unpermitted Origin",
                origin=norm_origin,
                allowed_origins=sorted(allowed),
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Origin not permitted",
            )
        return

    if referer:
        referer_origin = normalize_origin_url(referer)
        if not referer_origin or (
            referer_origin not in allowed
            and not _has_verified_proxy_origin(request, settings, referer_origin)
        ):
            logger.warning(
                "Blocked mutating request with unpermitted Referer",
                referer_origin=referer_origin,
                allowed_origins=sorted(allowed),
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Referer origin not permitted",
            )
        return

    if (
        settings.app_env in ("staging", "production")
        and not has_bearer_only
        and (request.headers.get("x-requested-with") or "").strip() != "TradingJournal"
    ):
        logger.warning(
            "Blocked mutating request missing Origin/Referer in strict environment",
            path=request.url.path,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Origin or Referer header required",
        )


def _extract_bearer_token(request: Request) -> str | None:
    auth_header = request.headers.get("authorization")
    if not auth_header:
        return None
    parts = auth_header.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


async def get_current_principal(
    request: Request,
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> AuthenticatedPrincipal:
    enforce_origin_on_mutation(request, settings)

    raw_token = request.cookies.get(settings.session_cookie_name) or _extract_bearer_token(request)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    resolved = await resolve_user_by_session_token(db, settings, raw_token)
    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is invalid or expired",
        )

    user_doc, _session_doc = resolved
    return AuthenticatedPrincipal(
        user_id=user_doc["_id"],
        user_doc=user_doc,
        session_token=raw_token,
    )


async def read_upload_bytes_limited(
    upload: UploadFile,
    *,
    max_bytes: int,
    error_message: str,
    chunk_size: int = 262_144,
) -> bytes:
    """Read an uploaded file in bounded chunks so oversized payloads fail fast without OOM."""
    if upload.size is not None and upload.size > max_bytes:
        raise DomainError(error_message, status_code=413)

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise DomainError(error_message, status_code=413)
        chunks.append(chunk)
    return b"".join(chunks)
