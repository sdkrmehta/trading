from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
)

from app.connectors.exness.client import ExnessApiError, ExnessReadOnlyClient
from app.connectors.exness.signer import (
    ExnessRequestSigner,
    b64url_decode_nopad,
    b64url_nopad,
)
from tests.conftest import create_test_client

# Fixed 32-byte deterministic Ed25519 test seed
_FIXED_SEED_HEX = "01" * 32
_FIXED_SEED_BYTES = bytes.fromhex(_FIXED_SEED_HEX)


def test_ed25519_signer_fixed_test_vector_and_pem_formats() -> None:
    priv_obj = Ed25519PrivateKey.from_private_bytes(_FIXED_SEED_BYTES)
    pub_obj = priv_obj.public_key()
    pub_raw = pub_obj.public_bytes_raw()
    expanded_128_hex = _FIXED_SEED_HEX + pub_raw.hex()
    pem_text = priv_obj.private_bytes(
        encoding=Encoding.PEM,
        format=PrivateFormat.PKCS8,
        encryption_algorithm=NoEncryption(),
    ).decode("utf-8")

    signer_hex = ExnessRequestSigner(
        api_key="exnsk-test-fixed-key",
        private_key_material=_FIXED_SEED_HEX,
    )
    signer_128_hex = ExnessRequestSigner(
        api_key="exnsk-test-fixed-key",
        private_key_material=expanded_128_hex,
    )
    signer_pem = ExnessRequestSigner(
        api_key="exnsk-test-fixed-key",
        private_key_material=pem_text,
    )
    signer_b64 = ExnessRequestSigner(
        api_key="exnsk-test-fixed-key",
        private_key_material=b64url_nopad(_FIXED_SEED_BYTES),
    )

    with pytest.raises(ValueError, match="public key half"):
        ExnessRequestSigner(
            api_key="exnsk-test-fixed-key",
            private_key_material=_FIXED_SEED_HEX + ("ff" * 32),
        )

    headers_hex = signer_hex.sign_request(
        method="GET",
        path_with_query="/v1/configuration/accounts/12345/account",
        timestamp_ms=1773656070123,
    )
    headers_128 = signer_128_hex.sign_request(
        method="GET",
        path_with_query="/v1/configuration/accounts/12345/account",
        timestamp_ms=1773656070123,
    )
    headers_pem = signer_pem.sign_request(
        method="GET",
        path_with_query="/v1/configuration/accounts/12345/account",
        timestamp_ms=1773656070123,
    )
    headers_b64 = signer_b64.sign_request(
        method="GET",
        path_with_query="/v1/configuration/accounts/12345/account",
        timestamp_ms=1773656070123,
    )

    assert headers_hex == headers_128 == headers_pem == headers_b64
    assert headers_hex["EXN-API-KEY"] == "exnsk-test-fixed-key"
    assert headers_hex["EXN-TIMESTAMP"] == "1773656070123"
    assert headers_hex["EXN-SIGN-VERSION"] == "1"

    decoded_payload = b64url_decode_nopad(headers_hex["EXN-DATA"])
    payload_json = json.loads(decoded_payload.decode("utf-8"))
    assert payload_json["method"] == "GET"
    assert payload_json["path"] == "/v1/configuration/accounts/12345/account"
    assert payload_json["body_hash"] == "47DEQpj8HBSa-_TImW-5JCeuQeRkm5NMpJWZG3hSuFU"

    sig_bytes = b64url_decode_nopad(headers_hex["EXN-SIGN"])
    # Cryptographically verify Ed25519 signature against the matching public key
    pub_obj.verify(sig_bytes, decoded_payload)

    # Ensure client exposes only read-only retrieval methods (no order placement)
    assert not hasattr(ExnessReadOnlyClient, "place_order")
    assert not hasattr(ExnessReadOnlyClient, "close_position")


@pytest.mark.asyncio
async def test_exness_structured_error_parsing_and_direct_access_point() -> None:
    signer = ExnessRequestSigner(
        api_key="exnsk-test-fixed-key",
        private_key_material=_FIXED_SEED_HEX,
    )

    def err_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "ap-direct99.exness.com"
        return httpx.Response(
            403,
            json={
                "code": 1002,
                "error_message": "AUTH_PERMISSION_DENIED",
                "description": "missing read scope for account",
            },
        )

    client = ExnessReadOnlyClient(
        access_point_url="https://ap-direct99.exness.com",
        signer=signer,
        transport=httpx.MockTransport(err_handler),
    )
    with pytest.raises(ExnessApiError) as exc_info:
        await client.get_account_details("22000015604")
    assert exc_info.value.status_code == 403
    assert exc_info.value.api_code == 1002
    assert exc_info.value.api_error_message == "AUTH_PERMISSION_DENIED"
    assert "AUTH_PERMISSION_DENIED" in exc_info.value.message
    assert "missing read scope for account" in exc_info.value.message


@pytest.mark.asyncio
async def test_exness_connect_test_incremental_sync_reconcile_and_revoke() -> None:
    priv_b64 = b64url_nopad(_FIXED_SEED_BYTES)
    pub_obj = Ed25519PrivateKey.from_private_bytes(_FIXED_SEED_BYTES).public_key()
    state: dict[str, Any] = {
        "mode": "normal",
        "deals_calls": 0,
        "discovery_calls": 0,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        # Verify signed headers on every outgoing request
        assert "EXN-API-KEY" in request.headers
        assert "EXN-SIGN" in request.headers
        assert "EXN-DATA" in request.headers
        assert request.method == "GET"
        pub_obj.verify(
            b64url_decode_nopad(request.headers["EXN-SIGN"]),
            b64url_decode_nopad(request.headers["EXN-DATA"]),
        )

        if state["mode"] == "rate_limit":
            return httpx.Response(
                429,
                headers={"Retry-After": "45"},
                json={"code": 3015, "error_message": "REQUEST_RATE_LIMIT"},
            )
        if state["mode"] == "unauthorized":
            return httpx.Response(
                401,
                json={"code": 1001, "error_message": "AUTH_INVALID_SIGNATURE"},
            )

        path = request.url.path
        if request.url.host == "api.exness-api.com":
            if path == "/v1/trading/access-point":
                state["discovery_calls"] += 1
                assert request.url.params.get("account_id") == "998877"
                return httpx.Response(
                    200,
                    json={
                        "account_id": "998877",
                        "access_point": "https://ap-test123.exness.com",
                    },
                )
            return httpx.Response(404, text="404 page not found")

        assert request.url.host == "ap-test123.exness.com"

        if path == "/v1/configuration/accounts/998877/account":
            return httpx.Response(
                200,
                json={
                    "account_id": "998877",
                    "account_name": "Pro",
                    "create_date": "2025-01-01T00:00:00+00:00",
                    "settings": {
                        "currency": "USD",
                        "leverage": "200",
                        "account_status": "active",
                        "trade_mode": "enabled",
                        "execution_mode": "market",
                        "accounting_mode": "netting",
                    },
                },
            )
        if path == "/v1/configuration/accounts/998877/limits":
            return httpx.Response(
                200,
                json={
                    "limits": {
                        "rest": {
                            "global_account_rate": {"limit": 100, "window_seconds": 60},
                            "methods": [
                                {
                                    "api_operation_id": "getDealsHistory",
                                    "http_method": "GET",
                                    "path": "/v1/history/accounts/{account_id}/deals",
                                    "rate_limit": {"limit": 60, "window_seconds": 60},
                                    "limits": {"history_age_days": 90, "history_range_days": 30},
                                }
                            ],
                        },
                        "websocket": {"global_account_limits": {}, "endpoints": []},
                    }
                },
            )
        if path == "/v1/history/accounts/998877/deals":
            state["deals_calls"] += 1
            cursor = request.url.params.get("cursor")
            if cursor is not None:
                # OpenAPI v1 forbids combining cursor with from/to
                assert "from" not in request.url.params
                assert "to" not in request.url.params
                if cursor == "cursor-page-2":
                    return httpx.Response(
                        200,
                        json={
                            "items": [
                                {
                                    "event_time": "2026-12-01T10:00:00+00:00",
                                    "deal": {
                                        "deal_id": "EX-102",
                                        "order_id": "ORD-2",
                                        "instrument": "EURUSDm",
                                        "type": "close",
                                        "direction": "sell",
                                        "volume": "0.50",
                                        "price": "1.0840",
                                        "commission": "-3.50",
                                        "swap": "-1.00",
                                        "profit": {"amount": "200.00", "currency": "USD"},
                                        "create_time": "2026-12-01T10:00:00+00:00",
                                    },
                                },
                                {
                                    "event_time": "2026-12-01T11:00:00+00:00",
                                    "deal": {
                                        "deal_id": "EX-103",
                                        "order_id": "ORD-3",
                                        "instrument": "TSLA_UNSUPPORTED",
                                        "type": "open",
                                        "direction": "buy",
                                        "volume": "1.0",
                                        "price": "250.00",
                                        "profit": {"amount": "0.00", "currency": "USD"},
                                        "create_time": "2026-12-01T11:00:00+00:00",
                                    },
                                },
                            ],
                            "has_more": False,
                        },
                    )
                return httpx.Response(200, json={"items": [], "has_more": False})

            from_raw = request.url.params.get("from")
            to_raw = request.url.params.get("to")
            assert from_raw and to_raw
            from_dt = datetime.fromisoformat(from_raw.replace("Z", "+00:00"))
            to_dt = datetime.fromisoformat(to_raw.replace("Z", "+00:00"))
            assert timedelta(seconds=1) <= (to_dt - from_dt) <= timedelta(days=30)

            # Deliver deals only on the most recent window
            if abs((datetime.now(UTC) - to_dt).total_seconds()) < 120:
                return httpx.Response(
                    200,
                    json={
                        "items": [
                            {
                                "event_time": "2026-12-01T06:00:00+00:00",
                                "deal": {
                                    "deal_id": "EX-100",
                                    "type": "balance",
                                    "profit": {"amount": "3000.00", "currency": "USD"},
                                    "create_time": "2026-12-01T06:00:00+00:00",
                                    "comment": "Deposit",
                                },
                            },
                            {
                                "event_time": "2026-12-01T08:00:00+00:00",
                                "deal": {
                                    "deal_id": "EX-101",
                                    "order_id": "ORD-1",
                                    "instrument": "EURUSDm",
                                    "type": "open",
                                    "direction": "buy",
                                    "volume": "0.50",
                                    "price": "1.0800",
                                    "commission": "-3.50",
                                    "swap": "0",
                                    "profit": {"amount": "0.00", "currency": "USD"},
                                    "create_time": "2026-12-01T08:00:00+00:00",
                                },
                            },
                        ],
                        "next_cursor": "cursor-page-2",
                        "has_more": True,
                    },
                )
            return httpx.Response(200, json={"items": [], "has_more": False})
        if path == "/v1/history/accounts/998877/orders":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "event_time": "2026-12-01T08:00:00+00:00",
                            "order": {
                                "order_id": "ORD-1",
                                "instrument": "EURUSDm",
                                "direction": "buy",
                                "order_type": "market",
                                "state": "filled",
                                "volume": "0.50",
                                "create_time": "2026-12-01T08:00:00+00:00",
                            },
                        }
                    ],
                    "has_more": False,
                },
            )
        if path == "/v1/trading/accounts/998877/snapshot":
            # Simulate an open position discrepancy on GBPUSD to verify reconciliation warning
            return httpx.Response(
                200,
                json={
                    "account_state": {
                        "balance": "3192.00",
                        "equity": "3192.00",
                        "used_margin": "0.00",
                    },
                    "orders": [],
                    "positions": [
                        {
                            "position_id": "POS-GBP-1",
                            "direction": "buy",
                            "instrument": "GBPUSD",
                            "volume": "0.10",
                            "state": "open",
                            "create_time": "2026-12-01T09:00:00+00:00",
                        }
                    ],
                },
            )
        return httpx.Response(404)

    async with create_test_client() as (client, _mongo, _settings):
        # Attach mock Exness transport to app.state cleanly via client transport
        app = client._transport.app  # type: ignore[attr-defined]
        app.state.exness_transport_factory = lambda: httpx.MockTransport(handler)

        await client.post(
            "/api/v1/auth/setup",
            json={"email": "exness@example.com", "password": "ExnessPassword123!"},
        )

        # Connect Exness account (encrypted_db mode)
        conn_res = await client.post(
            "/api/v1/connectors/exness/connect",
            json={
                "account_name": "Exness Pro",
                "external_account_id": "998877",
                "access_point_url": "https://api.exness-api.com",
                "credential_mode": "encrypted_db",
                "api_key": "exnsk-live-secret-9988",
                "private_key": priv_b64,
                "read_only_confirmed": True,
            },
        )
        assert conn_res.status_code == 200
        acct_status = conn_res.json()
        assert acct_status["has_credentials"] is True
        assert acct_status["api_key_masked"].endswith("9988")
        assert "secret" not in acct_status["api_key_masked"]
        assert "encrypted_api_key" not in acct_status
        assert "private_key" not in json.dumps(acct_status)

        acct_id = acct_status["account_id"]

        # Test connection -> updates accounting_mode to broker-reported "netting"
        test_res = await client.post(f"/api/v1/connectors/exness/{acct_id}/test")
        assert test_res.status_code == 200
        test_body = test_res.json()
        assert test_body["ok"] is True
        assert test_body["accounting_mode"] == "netting"
        assert test_body["history_max_days"] == 90

        # Run initial incremental sync
        sync1 = await client.post(f"/api/v1/connectors/exness/{acct_id}/sync")
        assert sync1.status_code == 200
        job1 = sync1.json()
        assert job1["status"] == "succeeded"
        assert job1["executions_imported"] == 2
        assert job1["cash_imported"] == 1
        assert job1["reconstructed_trades"] == 1
        assert job1["unknown_symbols"] == ["TSLA_UNSUPPORTED"]
        assert any("GBPUSD" in w for w in job1["reconciliation_warnings"])

        trades = (await client.get("/api/v1/trades")).json()["items"]
        assert len(trades) == 1
        assert trades[0]["provenance"] == "broker"
        assert trades[0]["accounting_mode"] == "netting"
        assert trades[0]["gross_pnl"] == "200"
        assert trades[0]["commission"] == "7"
        assert trades[0]["swap_financing"] == "1"
        assert trades[0]["net_pnl"] == "192"

        # Second sync must be idempotent even if Exness re-delivers overlapping deals
        sync2 = await client.post(f"/api/v1/connectors/exness/{acct_id}/sync")
        assert sync2.status_code == 200
        assert sync2.json()["executions_imported"] == 0
        assert len((await client.get("/api/v1/trades")).json()["items"]) == 1

        # Rate limit failure records sync failure & surfaces in quality dashboard
        state["mode"] = "rate_limit"
        rl_res = await client.post(f"/api/v1/connectors/exness/{acct_id}/sync")
        assert rl_res.status_code == 429

        # Sync health & Data Quality Dashboard
        health_res = await client.get(f"/api/v1/connectors/exness/{acct_id}/health")
        assert health_res.status_code == 200
        assert len(health_res.json()["recent_jobs"]) == 3

        qual_res = await client.get("/api/v1/quality")
        assert qual_res.status_code == 200
        qual = qual_res.json()
        assert qual["total_trades"] == 1
        assert qual["broker_linked_pct"] == "100"
        assert qual["complete_fees_pct"] == "100"
        assert qual["unresolved_symbols"] == ["TSLA_UNSUPPORTED"]
        assert qual["sync_failures_count"] == 1

        # Revoke credentials
        rev_res = await client.delete(f"/api/v1/connectors/exness/{acct_id}/credentials")
        assert rev_res.status_code == 200
        assert rev_res.json()["has_credentials"] is False
        assert rev_res.json()["credential_mode"] == "none"

        # Re-connecting with the same external_account_id (even without passing account_id)
        # updates the existing account cleanly instead of failing with 409 already connected.
        reconn_res = await client.post(
            "/api/v1/connectors/exness/connect",
            json={
                "account_name": "Exness Pro",
                "external_account_id": "998877",
                "access_point_url": "https://api.exness-api.com",
                "credential_mode": "encrypted_db",
                "api_key": "exnsk-rotated-secret-4455",
                "private_key": priv_b64,
                "read_only_confirmed": True,
            },
        )
        assert reconn_res.status_code == 200
        reconn = reconn_res.json()
        assert reconn["account_id"] == acct_id
        assert reconn["has_credentials"] is True
        assert reconn["api_key_masked"].endswith("4455")

        # Switching to env_vars fails cleanly when server EXNESS_* env secrets are absent
        bad_env = await client.post(
            "/api/v1/connectors/exness/connect",
            json={
                "account_id": acct_id,
                "account_name": "Exness Pro",
                "external_account_id": "998877",
                "access_point_url": "https://api.exness-api.com",
                "credential_mode": "env_vars",
                "read_only_confirmed": True,
            },
        )
        assert bad_env.status_code == 400


@pytest.mark.asyncio
async def test_exness_env_vars_mode_updates_live_status_and_syncs() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["EXN-API-KEY"] == "exnsk-render-env-8899"
        if request.url.path == "/v1/trading/access-point":
            return httpx.Response(
                200,
                json={"account_id": "22000015604", "access_point": "https://ap-env.exness.com"},
            )
        if request.url.path == "/v1/configuration/accounts/22000015604/account":
            return httpx.Response(
                200,
                json={
                    "account_id": "22000015604",
                    "account_name": "Exness Live",
                    "settings": {"currency": "USC", "accounting_mode": "hedging"},
                },
            )
        return httpx.Response(
            200,
            json={"limits": {"rest": {"methods": []}}},
        )

    async with create_test_client(
        exness_api_key="exnsk-render-env-8899",
        exness_private_key=_FIXED_SEED_HEX,
    ) as (client, _mongo, _settings):
        app = client._transport.app  # type: ignore[attr-defined]
        app.state.exness_transport_factory = lambda: httpx.MockTransport(handler)

        await client.post(
            "/api/v1/auth/setup",
            json={"email": "exenv@example.com", "password": "ExnessPassword123!"},
        )
        conn_res = await client.post(
            "/api/v1/connectors/exness/connect",
            json={
                "account_name": "Exness Env Account",
                "external_account_id": "22000015604",
                "access_point_url": "https://api.exness-api.com",
                "credential_mode": "env_vars",
                "read_only_confirmed": True,
            },
        )
        assert conn_res.status_code == 200
        body = conn_res.json()
        assert body["credential_mode"] == "env_vars"
        assert body["has_credentials"] is True
        assert body["api_key_masked"].startswith("env:")
        assert body["api_key_masked"].endswith("8899")

        test_res = await client.post(f"/api/v1/connectors/exness/{body['account_id']}/test")
        assert test_res.status_code == 200
        assert test_res.json()["account_currency"] == "USC"


@pytest.mark.asyncio
async def test_exness_standard_cent_usc_recovery_fees_pagination_and_full_sync() -> None:
    """Verify Standard Cent USC currency FX, suffixes, dict fees, recovery, and full_sync."""
    from decimal import Decimal

    from bson import ObjectId

    from app.services.fx_service import FxRateResolver
    from app.services.ledger_engine import reconstruct_roundtrips

    full_sync_calls = {"count": 0}
    deal_calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/trading/access-point":
            return httpx.Response(
                200,
                json={"account_id": "22000015604", "access_point": "https://ap-live.exness.com"},
            )
        if path == "/v1/configuration/accounts/22000015604/account":
            return httpx.Response(
                200,
                json={
                    "account_id": "22000015604",
                    "settings": {"currency": "USC", "accounting_mode": "hedging"},
                },
            )
        if path == "/v1/configuration/accounts/22000015604/limits":
            return httpx.Response(
                200,
                json={
                    "limits": {
                        "rest": {
                            "methods": [
                                {
                                    "api_operation_id": "getDealsHistory",
                                    "limits": {
                                        "history_age_days": 90,
                                        "history_range_days": 30,
                                        "max_items_per_request": 200,
                                    },
                                }
                            ]
                        }
                    }
                },
            )
        if path == "/v1/trading/accounts/22000015604/snapshot":
            # Broker reports cent suffix XAUUSDc open 0.02 lots -> matches canonical XAUUSD
            return httpx.Response(
                200,
                json={"positions": [{"instrument": "XAUUSDc", "volume": "0.02"}]},
            )
        if path == "/v1/history/accounts/22000015604/deals":
            deal_calls["count"] += 1
            cursor_val = request.url.params.get("cursor")
            if cursor_val == "repeat-cursor":
                # Guard against infinite loop if broker echoes the same cursor
                return httpx.Response(
                    200,
                    json={"items": [], "next_cursor": "repeat-cursor", "has_more": True},
                )
            to_raw = request.url.params.get("to")
            to_dt = (
                datetime.fromisoformat(to_raw.replace("Z", "+00:00"))
                if to_raw
                else datetime.now(UTC)
            )
            if abs((datetime.now(UTC) - to_dt).total_seconds()) < 180:
                if full_sync_calls["count"] == 0:
                    return httpx.Response(
                        200,
                        json={
                            "items": [
                                {
                                    "event_time": "2026-12-07T08:00:00+00:00",
                                    "deal": {
                                        "deal_id": "USC-CASH-1",
                                        "type": "DEAL_TYPE_BALANCE",
                                        "profit": {"amount": "2000.00", "currency": "USC"},
                                        "create_time": "2026-12-07T08:00:00+00:00",
                                        "comment": "Cent deposit",
                                    },
                                },
                                {
                                    "event_time": "2026-12-07T09:00:00+00:00",
                                    "deal": {
                                        "deal_id": "USC-OPEN-1",
                                        "position_id": "POS-77",
                                        "instrument": "EURUSDc",
                                        "type": "sell",
                                        "direction": "in",
                                        "volume": "0.10",
                                        "price": "1.08500",
                                        "commission": {"amount": "-4.50", "currency": "USC"},
                                        "swap": "0",
                                        "profit": {"amount": "0.00", "currency": "USC"},
                                        "create_time": "2026-12-07T09:00:00+00:00",
                                    },
                                },
                                {
                                    "event_time": "2026-12-07T10:00:00+00:00",
                                    "deal": {
                                        "deal_id": "USC-CLOSE-1",
                                        "position_id": "POS-77",
                                        "instrument": "EURUSDc",
                                        "type": "buy",
                                        "direction": "out",
                                        "volume": "0.10",
                                        "price": "1.08000",
                                        "commission": {"amount": "-1.50", "currency": "USC"},
                                        "swap": {"amount": "-0.50", "currency": "USC"},
                                        "fee": {"amount": "-0.25", "currency": "USC"},
                                        "profit": {"amount": "500.00", "currency": "USC"},
                                        "create_time": "2026-12-07T10:00:00+00:00",
                                    },
                                },
                                {
                                    "event_time": "2026-12-07T11:00:00+00:00",
                                    "deal": {
                                        "deal_id": "USC-OPEN-XAU",
                                        "position_id": "POS-88",
                                        "instrument": "XAUUSDc",
                                        "type": "open",
                                        "direction": "buy",
                                        "volume": "0.02",
                                        "price": "2650.00",
                                        "profit": {"amount": "0.00", "currency": "USC"},
                                        "create_time": "2026-12-07T11:00:00+00:00",
                                    },
                                },
                            ],
                            "has_more": False,
                        },
                    )
                # Full resync pass corrects USC-CLOSE-1 profit to 520.00 USC
                return httpx.Response(
                    200,
                    json={
                        "items": [
                            {
                                "event_time": "2026-12-07T10:00:00+00:00",
                                "deal": {
                                    "deal_id": "USC-CLOSE-1",
                                    "position_id": "POS-77",
                                    "instrument": "EURUSDc",
                                    "type": "buy",
                                    "direction": "out",
                                    "volume": "0.10",
                                    "price": "1.08000",
                                    "commission": {"amount": "-1.50", "currency": "USC"},
                                    "swap": {"amount": "-0.50", "currency": "USC"},
                                    "fee": {"amount": "-0.25", "currency": "USC"},
                                    "profit": {"amount": "520.00", "currency": "USC"},
                                    "create_time": "2026-12-07T10:00:00+00:00",
                                },
                            }
                        ],
                        "has_more": False,
                    },
                )
            return httpx.Response(200, json={"items": [], "has_more": False})
        if path == "/v1/history/accounts/22000015604/orders":
            return httpx.Response(200, json={"items": [], "has_more": False})
        return httpx.Response(404, json={"message": f"unexpected path {path}"})

    # Verify deterministic USC peg in FxRateResolver & same-second out-before-in hedging sort
    fx = FxRateResolver([])
    rate_usc_to_usd, src_u2d, _ = fx.resolve_rate(
        from_currency="USC", to_currency="USD", at_utc=datetime.now(UTC)
    )
    assert rate_usc_to_usd == Decimal("0.01")
    assert src_u2d == "fixed_cent_peg"
    rate_usd_to_usc, _, _ = fx.resolve_rate(
        from_currency="USD", to_currency="USC", at_utc=datetime.now(UTC)
    )
    assert rate_usd_to_usc == Decimal("100.00000000")

    same_dt = datetime(2026, 12, 7, 12, 0, 0, tzinfo=UTC)
    # Place exit with lexicographically smaller ObjectId before entry at same timestamp
    oid_exit = ObjectId("000000000000000000000001")
    oid_entry = ObjectId("ffffffffffffffffffffffff")
    same_sec_rts = reconstruct_roundtrips(
        [
            {
                "_id": oid_exit,
                "side": "sell",
                "deal_entry_type": "out",
                "qty": Decimal("0.1"),
                "price": Decimal("1.105"),
                "commission": Decimal("0"),
                "swap": Decimal("0"),
                "other_fees": Decimal("0"),
                "taxes": Decimal("0"),
                "broker_reported_pnl": Decimal("50"),
                "event_time": same_dt,
                "position_key": "exness:same-sec",
            },
            {
                "_id": oid_entry,
                "side": "buy",
                "deal_entry_type": "in",
                "qty": Decimal("0.1"),
                "price": Decimal("1.100"),
                "commission": Decimal("0"),
                "swap": Decimal("0"),
                "other_fees": Decimal("0"),
                "taxes": Decimal("0"),
                "broker_reported_pnl": Decimal("0"),
                "event_time": same_dt,
                "position_key": "exness:same-sec",
            },
        ],
        contract_size=Decimal("1000"),
        accounting_mode="hedging",
    )
    assert len(same_sec_rts) == 1
    assert same_sec_rts[0].direction == "long"
    assert same_sec_rts[0].status == "closed"

    async with create_test_client(
        exness_api_key="exnsk-usc-test-9900",
        exness_private_key=_FIXED_SEED_HEX,
    ) as (client, mongo, _settings):
        app = client._transport.app  # type: ignore[attr-defined]
        app.state.exness_transport_factory = lambda: httpx.MockTransport(handler)

        await client.post(
            "/api/v1/auth/setup",
            json={"email": "usc@example.com", "password": "UscPassword123!"},
        )
        conn_res = await client.post(
            "/api/v1/connectors/exness/connect",
            json={
                "account_name": "Exness Cent",
                "external_account_id": "22000015604",
                "access_point_url": "https://api.exness-api.com",
                "credential_mode": "env_vars",
                "read_only_confirmed": True,
            },
        )
        assert conn_res.status_code == 200
        acct_id = conn_res.json()["account_id"]

        # Pre-seed an unmaterialized raw_broker_events deal (simulating prior skipped EURUSDc)
        acct_doc = await mongo.db["broker_accounts"].find_one({"_id": ObjectId(acct_id)})
        assert acct_doc is not None
        await mongo.db["raw_broker_events"].insert_one(
            {
                "user_id": acct_doc["user_id"],
                "account_id": acct_doc["_id"],
                "source_id": "exness_deal:USC-RECOVER-1",
                "source_type": "exness_deal",
                "event_time": datetime(2026, 12, 6, 10, 0, tzinfo=UTC),
                "payload_hash": "priorhash",
                "raw_payload": {
                    "event_time": "2026-12-06T10:00:00+00:00",
                    "deal": {
                        "deal_id": "USC-RECOVER-1",
                        "position_id": "POS-OLD",
                        "instrument": "GBPUSDc",
                        "type": "open",
                        "direction": "buy",
                        "volume": "0.10",
                        "price": "1.2500",
                        "profit": {"amount": "0.00", "currency": "USC"},
                        "create_time": "2026-12-06T10:00:00+00:00",
                    },
                },
                "created_at": datetime.now(UTC),
            }
        )
        await mongo.db["raw_broker_events"].insert_one(
            {
                "user_id": acct_doc["user_id"],
                "account_id": acct_doc["_id"],
                "source_id": "exness_deal:USC-RECOVER-2",
                "source_type": "exness_deal",
                "event_time": datetime(2026, 12, 6, 11, 0, tzinfo=UTC),
                "payload_hash": "priorhash2",
                "raw_payload": {
                    "event_time": "2026-12-06T11:00:00+00:00",
                    "deal": {
                        "deal_id": "USC-RECOVER-2",
                        "position_id": "POS-OLD",
                        "instrument": "GBPUSDc",
                        "type": "close",
                        "direction": "sell",
                        "volume": "0.10",
                        "price": "1.2550",
                        "commission": {"amount": "-1.00", "currency": "USC"},
                        "profit": {"amount": "50.00", "currency": "USC"},
                        "create_time": "2026-12-06T11:00:00+00:00",
                    },
                },
                "created_at": datetime.now(UTC),
            }
        )

        # Also simulate an echoed/repeated saved cursor that should drain then run windows cleanly
        await mongo.db["broker_accounts"].update_one(
            {"_id": acct_doc["_id"]},
            {"$set": {"last_cursor": "repeat-cursor"}},
        )

        sync1 = (await client.post(f"/api/v1/connectors/exness/{acct_id}/sync")).json()
        assert sync1["status"] == "succeeded"
        # 2 recovered GBPUSDc + 3 live trade deals = 5 executions; 1 cash deposit
        assert sync1["executions_imported"] == 5
        assert sync1["cash_imported"] == 1
        # XAUUSDc snapshot matches canonical XAUUSD without false mismatch warning
        assert not any("XAUUSD" in w for w in sync1["reconciliation_warnings"])

        # Check closed EURUSD short trade parsed direction="out" + dict fees accurately
        trades = (await client.get("/api/v1/trades", params={"symbol": "EURUSD"})).json()["items"]
        assert len(trades) == 1
        eur_trade = trades[0]
        assert eur_trade["direction"] == "short"
        assert eur_trade["status"] == "closed"
        assert eur_trade["currency"] == "USC"
        assert Decimal(eur_trade["gross_pnl"]) == Decimal("500")
        assert Decimal(eur_trade["commission"]) == Decimal("6")
        assert Decimal(eur_trade["swap_financing"]) == Decimal("0.5")
        assert Decimal(eur_trade["other_fees"]) == Decimal("0.25")
        assert Decimal(eur_trade["net_pnl"]) == Decimal("493.25")

        # Analytics normalized to USD must convert USC via 0.01 with zero missing FX pairs
        ov_usd = (
            await client.get(
                "/api/v1/analytics/overview", params={"reporting_currency": "USD"}
            )
        ).json()
        assert ov_usd["assumptions"]["fx_missing_pairs"] == []
        # Closed trades: 493.25 USC (EURUSD) + 49.00 USC (GBPUSD) = 542.25 USC = 5.4225 USD
        assert Decimal(ov_usd["kpis"]["net_pnl"]) == Decimal("5.4225")

        # Full resync repairs updated deal profit (500 -> 520 USC) cleanly
        full_sync_calls["count"] = 1
        sync2 = (
            await client.post(f"/api/v1/connectors/exness/{acct_id}/sync?full_sync=true")
        ).json()
        assert sync2["status"] == "succeeded"
        repaired_res = await client.get("/api/v1/trades", params={"symbol": "EURUSD"})
        repaired = repaired_res.json()["items"][0]
        assert Decimal(repaired["gross_pnl"]) == Decimal("520")
        assert Decimal(repaired["net_pnl"]) == Decimal("513.25")
