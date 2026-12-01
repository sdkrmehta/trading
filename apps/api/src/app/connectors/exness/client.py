from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlencode

import httpx

from app.connectors.exness.signer import ExnessRequestSigner


class ExnessApiError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 502,
        rate_limited: bool = False,
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.rate_limited = rate_limited
        self.retry_after_seconds = retry_after_seconds


@dataclass(slots=True)
class ExnessAccountInfo:
    external_account_id: str
    account_currency: str
    accounting_mode: Literal["hedging", "netting"]
    history_max_days: int | None
    max_deals_per_request: int


@dataclass(slots=True)
class ExnessPagedResult:
    items: list[dict[str, Any]]
    next_cursor: str | None


class ExnessReadOnlyClient:
    """Strict read-only Exness Trading API REST client (GET endpoints only)."""

    def __init__(
        self,
        *,
        access_point_url: str,
        signer: ExnessRequestSigner,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self._base_url = access_point_url.rstrip("/")
        self._signer = signer
        self._transport = transport
        self._timeout = timeout_seconds

    async def _signed_get(
        self,
        path: str,
        params: dict[str, str | int] | None = None,
    ) -> dict[str, Any]:
        query_items = [(k, str(v)) for k, v in (params or {}).items() if v is not None]
        query_str = urlencode(query_items)
        path_with_query = f"{path}?{query_str}" if query_str else path
        headers = self._signer.sign_request(method="GET", path_with_query=path_with_query)

        async with httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self._timeout,
            transport=self._transport,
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

        if response.status_code == 401:
            raise ExnessApiError(
                "Exness authentication failed: check API key, Ed25519 signature, or clock skew",
                status_code=401,
            )
        if response.status_code == 403:
            raise ExnessApiError(
                "Exness access denied: verify read-only account scope and IP allowlist",
                status_code=403,
            )
        if response.status_code == 429:
            retry_raw = response.headers.get("retry-after")
            retry_after = int(retry_raw) if retry_raw and retry_raw.isdigit() else 60
            raise ExnessApiError(
                "Exness API rate limit reached",
                status_code=429,
                rate_limited=True,
                retry_after_seconds=retry_after,
            )
        if response.status_code >= 400:
            raise ExnessApiError(
                f"Exness API returned error status {response.status_code}",
                status_code=502,
            )

        data = response.json()
        if isinstance(data, dict):
            return data
        return {"items": data}

    async def get_account_details(self, external_account_id: str) -> ExnessAccountInfo:
        data = await self._signed_get(
            f"/v1/configuration/accounts/{external_account_id}/account"
        )
        payload = data.get("account", data)
        currency = str(payload.get("currency", "USD")).upper()[:3]

        raw_mode = str(
            payload.get("accounting_mode")
            or payload.get("margin_mode")
            or payload.get("position_mode")
            or ""
        ).lower()
        if "net" in raw_mode:
            accounting_mode: Literal["hedging", "netting"] = "netting"
        elif "hedg" in raw_mode:
            accounting_mode = "hedging"
        elif payload.get("hedging") is False:
            accounting_mode = "netting"
        else:
            accounting_mode = "hedging"

        limits = payload.get("limits") or data.get("limits") or {}
        raw_days = limits.get("history_max_days") or payload.get("history_max_days")
        history_max_days = int(raw_days) if raw_days is not None else 90
        raw_limit = limits.get("max_deals_per_request") or 200
        max_deals = min(200, max(1, int(raw_limit)))

        return ExnessAccountInfo(
            external_account_id=str(payload.get("account_id", external_account_id)),
            account_currency=currency,
            accounting_mode=accounting_mode,
            history_max_days=history_max_days,
            max_deals_per_request=max_deals,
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
        capped_limit = min(200, max(1, limit))
        params: dict[str, str | int] = {"limit": capped_limit}
        if cursor:
            params["cursor"] = cursor
        if from_time:
            params["from"] = from_time.isoformat()
        if to_time:
            params["to"] = to_time.isoformat()

        data = await self._signed_get(
            f"/v1/accounts/{external_account_id}/deals/history",
            params=params,
        )
        items = list(data.get("deals") or data.get("items") or [])
        next_cursor = data.get("next_cursor") or data.get("cursor")
        return ExnessPagedResult(
            items=items,
            next_cursor=str(next_cursor) if next_cursor else None,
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
        capped_limit = min(200, max(1, limit))
        params: dict[str, str | int] = {"limit": capped_limit}
        if cursor:
            params["cursor"] = cursor
        if from_time:
            params["from"] = from_time.isoformat()
        if to_time:
            params["to"] = to_time.isoformat()

        data = await self._signed_get(
            f"/v1/accounts/{external_account_id}/orders/history",
            params=params,
        )
        items = list(data.get("orders") or data.get("items") or [])
        next_cursor = data.get("next_cursor") or data.get("cursor")
        return ExnessPagedResult(
            items=items,
            next_cursor=str(next_cursor) if next_cursor else None,
        )

    async def get_trading_snapshot(self, external_account_id: str) -> dict[str, Any]:
        return await self._signed_get(
            f"/v1/accounts/{external_account_id}/trading-snapshot"
        )

    async def get_candle_history(
        self,
        *,
        symbol: str,
        timeframe: str,
        from_time: datetime,
        to_time: datetime,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Read-only candle history for Exness-supported symbols (excludes stocks/indices)."""
        capped_limit = min(500, max(1, limit))
        params: dict[str, str | int] = {
            "symbol": symbol,
            "timeframe": timeframe,
            "from": from_time.isoformat(),
            "to": to_time.isoformat(),
            "limit": capped_limit,
        }
        data = await self._signed_get("/v1/market-data/candles", params=params)
        return list(data.get("candles") or data.get("bars") or data.get("items") or [])
