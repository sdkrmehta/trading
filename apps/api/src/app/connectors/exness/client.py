from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlencode, urlsplit

import httpx

from app.connectors.exness.signer import ExnessRequestSigner

_TIMEFRAME_MAP: dict[str, str] = {
    "1s": "S1",
    "s1": "S1",
    "5s": "S5",
    "s5": "S5",
    "15s": "S15",
    "s15": "S15",
    "1m": "M1",
    "m1": "M1",
    "3m": "M3",
    "m3": "M3",
    "5m": "M5",
    "m5": "M5",
    "10m": "M10",
    "m10": "M10",
    "15m": "M15",
    "m15": "M15",
    "30m": "M30",
    "m30": "M30",
    "1h": "H1",
    "h1": "H1",
    "2h": "H2",
    "h2": "H2",
    "4h": "H4",
    "h4": "H4",
    "1d": "D1",
    "d1": "D1",
    "1w": "W1",
    "w1": "W1",
    "1mn": "MN",
    "mn": "MN",
    "1mo": "MN",
}

_TIMEFRAME_SECONDS: dict[str, int] = {
    "S1": 1,
    "S5": 5,
    "S15": 15,
    "M1": 60,
    "M3": 180,
    "M5": 300,
    "M10": 600,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H2": 7200,
    "H4": 14400,
    "D1": 86400,
    "W1": 604800,
    "MN": 2592000,
}


def _format_exness_datetime(dt: datetime) -> str:
    """Format an instant as UTC RFC 3339 with whole-second precision and Z suffix."""
    utc_dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return utc_dt.isoformat(timespec="seconds").replace("+00:00", "Z")


_ALLOWED_EXNESS_HOST_SUFFIXES = ("exness.com", "exness-api.com")


def validate_exness_base_url(url: str) -> str:
    """Enforce strict HTTPS Exness domain allowlist to mitigate SSRF."""
    cleaned = url.strip().rstrip("/")
    parsed = urlsplit(cleaned)
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("access_point_url must be a clean https:// Exness host URL")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("access_point_url must use a valid Exness domain name, not an IP address")
    if not any(
        host == suffix or host.endswith(f".{suffix}")
        for suffix in _ALLOWED_EXNESS_HOST_SUFFIXES
    ):
        raise ValueError(
            "access_point_url host must belong to exness-api.com or exness.com"
        )
    return f"https://{parsed.netloc}"


def _normalize_base_url(url: str) -> str:
    try:
        return validate_exness_base_url(url)
    except ValueError as exc:
        raise ExnessApiError(str(exc), status_code=400) from exc


def _is_direct_access_point_host(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host.startswith("ap-")


class ExnessApiError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 502,
        rate_limited: bool = False,
        retry_after_seconds: int | None = None,
        api_code: int | None = None,
        api_error_message: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.rate_limited = rate_limited
        self.retry_after_seconds = retry_after_seconds
        self.api_code = api_code
        self.api_error_message = api_error_message


@dataclass(slots=True)
class ExnessAccountInfo:
    external_account_id: str
    account_currency: str
    accounting_mode: Literal["hedging", "netting"]
    history_max_days: int | None
    max_deals_per_request: int
    history_range_days: int = 30
    max_candles_per_request: int | None = None
    reported_accounting_mode: Literal["hedging", "netting"] | None = None
    trade_mode: str | None = None
    account_status: str | None = None


@dataclass(slots=True)
class ExnessAccountLimits:
    history_age_days: int = 90
    history_range_days: int = 30
    max_deals_per_request: int = 200
    max_candles_per_request: int = 500


@dataclass(slots=True)
class ExnessPagedResult:
    items: list[dict[str, Any]]
    next_cursor: str | None
    has_more: bool = False


class ExnessReadOnlyClient:
    """Strict read-only Exness Trading API REST client (GET endpoints only)."""

    def __init__(
        self,
        *,
        access_point_url: str,
        signer: ExnessRequestSigner,
        resolved_access_point_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self._gateway_url = _normalize_base_url(access_point_url)
        self._signer = signer
        self._transport = transport
        self._timeout = timeout_seconds
        self._is_direct_access_point = _is_direct_access_point_host(self._gateway_url)
        self._discovered_this_session = False

        if self._is_direct_access_point:
            self._resolved_access_point_url: str | None = self._gateway_url
        elif resolved_access_point_url and resolved_access_point_url.strip():
            self._resolved_access_point_url = _normalize_base_url(resolved_access_point_url)
        else:
            self._resolved_access_point_url = None

    @property
    def resolved_access_point_url(self) -> str | None:
        """Return the account's resolved Access Point base URL once discovered."""
        return self._resolved_access_point_url

    @staticmethod
    def _extract_error_details(response: httpx.Response) -> tuple[int | None, str | None, str]:
        """Parse Exness ErrorResponse JSON (`code`, `error_message`, `description`) if present."""
        try:
            body = response.json()
        except Exception:
            text = (response.text or "")[:300]
            if "cloudflare" in text.lower() or "attention required" in text.lower():
                return None, "CLOUDFLARE_BLOCKED", "Blocked by upstream WAF / Cloudflare"
            return None, None, ""
        if not isinstance(body, dict):
            return None, None, ""
        raw_code = body.get("code")
        api_code = int(raw_code) if isinstance(raw_code, int) else None
        err_msg = body.get("error_message") or body.get("message")
        api_err = str(err_msg) if err_msg else None
        desc = str(body.get("description") or "").strip()
        return api_code, api_err, desc

    @staticmethod
    def _build_api_error(response: httpx.Response) -> ExnessApiError:
        api_code, api_err, desc = ExnessReadOnlyClient._extract_error_details(response)
        detail_parts = []
        if api_err:
            detail_parts.append(f"{api_err} (code {api_code})" if api_code is not None else api_err)
        if desc:
            detail_parts.append(desc)
        detail_suffix = f" [{' - '.join(detail_parts)}]" if detail_parts else ""

        if response.status_code == 401:
            return ExnessApiError(
                "Exness authentication failed: check API key, Ed25519 signature, or clock skew"
                f"{detail_suffix}",
                status_code=401,
                api_code=api_code,
                api_error_message=api_err,
            )
        if response.status_code == 403:
            return ExnessApiError(
                "Exness access denied: verify read-only account scope and IP allowlist"
                f"{detail_suffix}",
                status_code=403,
                api_code=api_code,
                api_error_message=api_err,
            )
        if response.status_code == 429:
            retry_raw = response.headers.get("retry-after")
            retry_after = int(retry_raw) if retry_raw and retry_raw.isdigit() else 60
            return ExnessApiError(
                f"Exness API rate limit reached{detail_suffix}",
                status_code=429,
                rate_limited=True,
                retry_after_seconds=retry_after,
                api_code=api_code,
                api_error_message=api_err,
            )
        return ExnessApiError(
            f"Exness API returned error status {response.status_code}{detail_suffix}",
            status_code=502,
            api_code=api_code,
            api_error_message=api_err,
        )

    async def _signed_get_url(
        self,
        *,
        base_url: str,
        path: str,
        params: dict[str, str | int] | None = None,
    ) -> dict[str, Any]:
        query_items = [(k, str(v)) for k, v in (params or {}).items() if v is not None]
        query_str = urlencode(query_items)
        path_with_query = f"{path}?{query_str}" if query_str else path
        headers = self._signer.sign_request(method="GET", path_with_query=path_with_query)

        async with httpx.AsyncClient(
            base_url=base_url,
            timeout=self._timeout,
            transport=self._transport,
            follow_redirects=False,
        ) as client:
            try:
                response = await client.get(path_with_query, headers=headers)
            except httpx.TimeoutException as exc:
                raise ExnessApiError(
                    "Exness API request timed out",
                    status_code=504,
                ) from exc
            except httpx.HTTPError as exc:
                raise ExnessApiError(
                    "Unable to reach Exness API access point",
                    status_code=502,
                ) from exc

        if response.status_code >= 400:
            raise self._build_api_error(response)

        data = response.json()
        if isinstance(data, dict):
            return data
        return {"items": data}

    async def resolve_access_point(
        self,
        external_account_id: str,
        *,
        force_refresh: bool = False,
    ) -> str:
        """Resolve and cache the account-specific Exness Access Point host via the Gateway."""
        if self._is_direct_access_point:
            return self._gateway_url
        if self._resolved_access_point_url and not force_refresh:
            return self._resolved_access_point_url

        data = await self._signed_get_url(
            base_url=self._gateway_url,
            path="/v1/trading/access-point",
            params={"account_id": external_account_id},
        )
        raw_ap = str(data.get("access_point") or "").strip()
        if not raw_ap:
            raise ExnessApiError(
                "Exness discovery response did not include an access_point URL",
                status_code=502,
            )
        resolved = _normalize_base_url(raw_ap)
        self._resolved_access_point_url = resolved
        self._discovered_this_session = True
        return resolved

    async def _signed_get(
        self,
        external_account_id: str,
        path: str,
        params: dict[str, str | int] | None = None,
    ) -> dict[str, Any]:
        ap_url = await self.resolve_access_point(external_account_id)
        try:
            return await self._signed_get_url(base_url=ap_url, path=path, params=params)
        except ExnessApiError as exc:
            # Refresh discovery once if a previously cached AP became unreachable or 404.
            can_refresh = (
                not self._is_direct_access_point
                and not self._discovered_this_session
                and exc.status_code not in (401, 403, 429)
                and exc.api_error_message in (None, "ACCOUNT_NOT_FOUND")
            )
            if not can_refresh:
                raise
            refreshed_ap = await self.resolve_access_point(external_account_id, force_refresh=True)
            return await self._signed_get_url(base_url=refreshed_ap, path=path, params=params)

    async def get_account_limits(self, external_account_id: str) -> ExnessAccountLimits:
        """Fetch effective REST history age/range and candle limits for the account."""
        data = await self._signed_get(
            external_account_id,
            f"/v1/configuration/accounts/{external_account_id}/limits",
        )
        rest_limits = (data.get("limits") or {}).get("rest") or {}
        methods = rest_limits.get("methods") or []

        history_age_days = 90
        history_range_days = 30
        max_deals_per_request = 200
        max_candles = 500
        for method in methods:
            if not isinstance(method, dict):
                continue
            op_id = str(method.get("api_operation_id") or "")
            op_path = str(method.get("path") or "")
            op_limits = method.get("limits") or {}
            if not isinstance(op_limits, dict):
                continue
            if op_id == "getDealsHistory" or op_path.endswith("/deals"):
                if op_limits.get("history_age_days") is not None:
                    history_age_days = max(1, int(op_limits["history_age_days"]))
                if op_limits.get("history_range_days") is not None:
                    history_range_days = max(1, int(op_limits["history_range_days"]))
                raw_max_deals = (
                    op_limits.get("max_items_per_request") or op_limits.get("max_limit")
                )
                if raw_max_deals is not None:
                    max_deals_per_request = min(200, max(1, int(raw_max_deals)))
            elif (
                (op_id == "getCandleHistory" or op_path.endswith("/candles"))
                and op_limits.get("max_candles_per_request") is not None
            ):
                max_candles = max(1, int(op_limits["max_candles_per_request"]))

        return ExnessAccountLimits(
            history_age_days=history_age_days,
            history_range_days=history_range_days,
            max_deals_per_request=max_deals_per_request,
            max_candles_per_request=max_candles,
        )

    async def get_account_details(self, external_account_id: str) -> ExnessAccountInfo:
        data = await self._signed_get(
            external_account_id,
            f"/v1/configuration/accounts/{external_account_id}/account",
        )
        # Exness API v1 returns top-level {account_id, settings: {currency, trade_mode, ...}}.
        # Keep fallback to wrapped "account" for compatibility with unit fixtures.
        raw_account = data.get("account")
        payload: dict[str, Any] = raw_account if isinstance(raw_account, dict) else data
        raw_settings = payload.get("settings")
        settings_block: dict[str, Any] = raw_settings if isinstance(raw_settings, dict) else {}

        raw_currency = (
            settings_block.get("currency")
            or payload.get("currency")
            or "USD"
        )
        currency = str(raw_currency).strip().upper()[:3] or "USD"

        raw_mode = str(
            settings_block.get("accounting_mode")
            or payload.get("accounting_mode")
            or payload.get("margin_mode")
            or payload.get("position_mode")
            or ""
        ).lower()
        reported_mode: Literal["hedging", "netting"] | None = None
        if "net" in raw_mode:
            reported_mode = "netting"
        elif "hedg" in raw_mode:
            reported_mode = "hedging"
        elif payload.get("hedging") is False:
            reported_mode = "netting"
        elif payload.get("hedging") is True:
            reported_mode = "hedging"

        accounting_mode: Literal["hedging", "netting"] = reported_mode or "hedging"
        trade_mode_raw = settings_block.get("trade_mode") or payload.get("trade_mode")
        account_status_raw = settings_block.get("account_status") or payload.get("account_status")

        limits_info = ExnessAccountLimits()
        embedded_limits = payload.get("limits") or data.get("limits") or {}
        if (
            isinstance(embedded_limits, dict)
            and embedded_limits.get("history_max_days") is not None
        ):
            limits_info.history_age_days = int(embedded_limits["history_max_days"])
        else:
            try:
                limits_info = await self.get_account_limits(external_account_id)
            except ExnessApiError as exc:
                if exc.status_code in (401, 403, 429):
                    raise

        resolved_ext_id = str(
            payload.get("account_id") or data.get("account_id") or external_account_id
        )
        return ExnessAccountInfo(
            external_account_id=resolved_ext_id,
            account_currency=currency,
            accounting_mode=accounting_mode,
            reported_accounting_mode=reported_mode,
            history_max_days=limits_info.history_age_days,
            history_range_days=limits_info.history_range_days,
            max_candles_per_request=limits_info.max_candles_per_request,
            max_deals_per_request=limits_info.max_deals_per_request,
            trade_mode=str(trade_mode_raw) if trade_mode_raw is not None else None,
            account_status=str(account_status_raw) if account_status_raw is not None else None,
        )

    async def _get_history_page(
        self,
        *,
        external_account_id: str,
        path: str,
        legacy_key: str,
        cursor: str | None = None,
        from_time: datetime | None = None,
        to_time: datetime | None = None,
        limit: int = 200,
    ) -> ExnessPagedResult:
        capped_limit = min(200, max(1, limit))
        params: dict[str, str | int] = {"limit": capped_limit}
        # OpenAPI v1 forbids combining cursor with from/to filters.
        if cursor:
            params["cursor"] = cursor
        else:
            if from_time is not None:
                params["from"] = _format_exness_datetime(from_time)
            if to_time is not None:
                params["to"] = _format_exness_datetime(to_time)

        data = await self._signed_get(external_account_id, path, params=params)
        items = list(data.get("items") or data.get(legacy_key) or [])
        raw_pag = data.get("pagination")
        pagination_block = raw_pag if isinstance(raw_pag, dict) else {}
        next_cursor = (
            data.get("next_cursor")
            or data.get("cursor")
            or pagination_block.get("next_cursor")
            or pagination_block.get("cursor")
        )
        cursor_str = str(next_cursor) if next_cursor else None
        has_more = (
            bool(data.get("has_more"))
            if "has_more" in data
            else (
                bool(pagination_block.get("has_more"))
                if "has_more" in pagination_block
                else bool(cursor_str)
            )
        )
        return ExnessPagedResult(
            items=items,
            next_cursor=cursor_str,
            has_more=has_more,
        )

    async def get_deals_history(
        self,
        external_account_id: str,
        *,
        cursor: str | None = None,
        from_time: datetime | None = None,
        to_time: datetime | None = None,
        limit: int = 200,
    ) -> ExnessPagedResult:
        return await self._get_history_page(
            external_account_id=external_account_id,
            path=f"/v1/history/accounts/{external_account_id}/deals",
            legacy_key="deals",
            cursor=cursor,
            from_time=from_time,
            to_time=to_time,
            limit=limit,
        )

    async def get_orders_history(
        self,
        external_account_id: str,
        *,
        cursor: str | None = None,
        from_time: datetime | None = None,
        to_time: datetime | None = None,
        limit: int = 200,
    ) -> ExnessPagedResult:
        return await self._get_history_page(
            external_account_id=external_account_id,
            path=f"/v1/history/accounts/{external_account_id}/orders",
            legacy_key="orders",
            cursor=cursor,
            from_time=from_time,
            to_time=to_time,
            limit=limit,
        )

    async def get_trading_snapshot(self, external_account_id: str) -> dict[str, Any]:
        return await self._signed_get(
            external_account_id,
            f"/v1/trading/accounts/{external_account_id}/snapshot",
        )

    async def get_candle_history(
        self,
        *,
        external_account_id: str,
        symbol: str,
        timeframe: str,
        from_time: datetime,
        to_time: datetime,
        price_type: Literal["bid", "ask", "both"] = "bid",
        max_candles_per_request: int | None = None,
    ) -> list[dict[str, Any]]:
        """Read-only candle history for Exness-supported symbols (excludes stocks/indices)."""
        mapped_tf = _TIMEFRAME_MAP.get(timeframe.strip().lower(), timeframe.strip().upper())
        tf_seconds = _TIMEFRAME_SECONDS.get(mapped_tf, 900)
        candle_cap = max(1, min(max_candles_per_request or 500, 1000))
        max_span = timedelta(seconds=tf_seconds * candle_cap)

        candles: list[dict[str, Any]] = []
        cursor_start = (
            from_time.replace(tzinfo=UTC)
            if from_time.tzinfo is None
            else from_time.astimezone(UTC)
        )
        end_utc = to_time.replace(tzinfo=UTC) if to_time.tzinfo is None else to_time.astimezone(UTC)
        if end_utc <= cursor_start:
            end_utc = cursor_start + timedelta(seconds=tf_seconds)

        while cursor_start < end_utc:
            chunk_end = min(end_utc, cursor_start + max_span)
            params: dict[str, str | int] = {
                "instrument": symbol,
                "timeframe": mapped_tf,
                "price_type": price_type,
                "from": _format_exness_datetime(cursor_start),
                "to": _format_exness_datetime(chunk_end),
            }
            data = await self._signed_get(
                external_account_id,
                f"/v1/market-data/accounts/{external_account_id}/candles",
                params=params,
            )
            candles.extend(list(data.get("candles") or data.get("bars") or data.get("items") or []))
            cursor_start = chunk_end

        return candles
