from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Any

import structlog
from bson import ObjectId
from fastapi import Depends, HTTPException, Request, status

from app.core.config import Settings, normalize_origin_url
from app.core.security import SlidingWindowRateLimiter, hash_ip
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


def get_request_id(request: Request) -> str | None:
    req_id = getattr(request.state, "request_id", None)
    return str(req_id) if req_id is not None else None


def get_client_ip_hash(request: Request, settings: Settings) -> str | None:
    forwarded_for = request.headers.get("x-forwarded-for")
    client_ip = forwarded_for.split(",")[0].strip() if forwarded_for else None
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
    """Validate Origin/Referer on browser mutating requests to mitigate CSRF."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return

    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    allowed = {
        norm
        for item in settings.cors_origins
        if (norm := normalize_origin_url(item))
    }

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
