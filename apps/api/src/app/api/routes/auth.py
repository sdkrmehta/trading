from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.api.deps import (
    AuthenticatedPrincipal,
    _extract_bearer_token,
    enforce_origin_on_mutation,
    get_app_settings,
    get_auth_ip_rate_limiter,
    get_client_ip_hash,
    get_current_principal,
    get_db,
    get_rate_limiter,
    get_request_id,
)
from app.core.config import Settings
from app.core.security import SlidingWindowRateLimiter
from app.models.auth import (
    AuthStatusResponse,
    LoginRequest,
    RegisterRequest,
    SetupOwnerRequest,
)
from app.models.user import UserPublic, UserUpdateRequest
from app.services.auth_service import (
    AuthError,
    get_auth_status,
    login_user,
    register_member,
    resolve_user_by_session_token,
    revoke_session,
    setup_owner,
    update_user_profile,
    user_doc_to_public,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_session_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        httponly=True,
        secure=settings.effective_cookie_secure,
        samesite="lax",
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )


async def _enforce_rate_limit(limiter: SlidingWindowRateLimiter, key: str) -> None:
    allowed, retry_after = await limiter.check_and_record(key)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts. Please retry later.",
            headers={"Retry-After": str(retry_after)},
        )


@router.get("/status", response_model=AuthStatusResponse)
async def auth_status(
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> AuthStatusResponse:
    needs_setup, registration_open = await get_auth_status(db, settings)
    return AuthStatusResponse(needs_setup=needs_setup, registration_open=registration_open)


@router.post("/setup", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
async def setup_initial_owner(
    payload: SetupOwnerRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
) -> UserPublic:
    enforce_origin_on_mutation(request, settings)
    ip_hash = get_client_ip_hash(request, settings)
    await _enforce_rate_limit(limiter, f"setup:{ip_hash or 'unknown'}")

    try:
        user, token = await setup_owner(
            db,
            settings,
            payload,
            request_id=get_request_id(request),
            ip_hash=ip_hash,
            user_agent=request.headers.get("user-agent"),
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    _set_session_cookie(response, settings, token)
    return user


@router.post("/register", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
) -> UserPublic:
    enforce_origin_on_mutation(request, settings)
    ip_hash = get_client_ip_hash(request, settings)
    await _enforce_rate_limit(limiter, f"register:{ip_hash or 'unknown'}")

    try:
        user, token = await register_member(
            db,
            settings,
            payload,
            request_id=get_request_id(request),
            ip_hash=ip_hash,
            user_agent=request.headers.get("user-agent"),
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    _set_session_cookie(response, settings, token)
    return user


@router.post("/login", response_model=UserPublic)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    ip_limiter: SlidingWindowRateLimiter = Depends(get_auth_ip_rate_limiter),
) -> UserPublic:
    enforce_origin_on_mutation(request, settings)
    ip_hash = get_client_ip_hash(request, settings)
    ip_rate_key = f"login_ip:{ip_hash or 'unknown'}"
    await _enforce_rate_limit(ip_limiter, ip_rate_key)
    rate_key = f"login:{ip_hash or 'unknown'}:{payload.email.strip().lower()}"
    await _enforce_rate_limit(limiter, rate_key)

    try:
        user, token = await login_user(
            db,
            settings,
            payload,
            request_id=get_request_id(request),
            ip_hash=ip_hash,
            user_agent=request.headers.get("user-agent"),
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    await limiter.reset(rate_key)
    _set_session_cookie(response, settings, token)
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> None:
    enforce_origin_on_mutation(request, settings)
    raw_token = request.cookies.get(settings.session_cookie_name) or _extract_bearer_token(request)
    if raw_token:
        resolved = await resolve_user_by_session_token(db, settings, raw_token)
        if resolved is not None:
            user_doc, _session_doc = resolved
            await revoke_session(
                db,
                settings,
                raw_token,
                user_id=user_doc["_id"],
                request_id=get_request_id(request),
                ip_hash=get_client_ip_hash(request, settings),
            )
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        secure=settings.effective_cookie_secure,
        samesite="lax",
    )


@router.get("/me", response_model=UserPublic)
async def get_me(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> UserPublic:
    return user_doc_to_public(principal.user_doc)


@router.patch("/me", response_model=UserPublic)
async def update_me(
    payload: UserUpdateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    db: Any = Depends(get_db),
) -> UserPublic:
    try:
        return await update_user_profile(
            db,
            user_doc=principal.user_doc,
            payload=payload,
            request_id=get_request_id(request),
            ip_hash=get_client_ip_hash(request, settings),
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
