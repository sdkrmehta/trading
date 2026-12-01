from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
)

from app.connectors.exness.client import ExnessReadOnlyClient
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
    pem_text = priv_obj.private_bytes(
        encoding=Encoding.PEM,
        format=PrivateFormat.PKCS8,
        encryption_algorithm=NoEncryption(),
    ).decode("utf-8")

    signer_hex = ExnessRequestSigner(
        api_key="exnsk-test-fixed-key",
        private_key_material=_FIXED_SEED_HEX,
    )
    signer_pem = ExnessRequestSigner(
        api_key="exnsk-test-fixed-key",
        private_key_material=pem_text,
    )
    signer_b64 = ExnessRequestSigner(
        api_key="exnsk-test-fixed-key",
        private_key_material=b64url_nopad(_FIXED_SEED_BYTES),
    )

    headers_hex = signer_hex.sign_request(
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

    assert headers_hex == headers_pem == headers_b64
    assert headers_hex["EXN-API-KEY"] == "exnsk-test-fixed-key"
    assert headers_hex["EXN-TIMESTAMP"] == "1773656070123"
    assert headers_hex["EXN-SIGN-VERSION"] == "1"

    decoded_payload = b64url_decode_nopad(headers_hex["EXN-DATA"])
    payload_json = json.loads(decoded_payload.decode("utf-8"))
    assert payload_json["method"] == "GET"
    assert payload_json["path"] == "/v1/configuration/accounts/12345/account"
    assert payload_json["body_hash"] == (
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )

    sig_bytes = b64url_decode_nopad(headers_hex["EXN-SIGN"])
    # Cryptographically verify Ed25519 signature against the matching public key
    pub_obj.verify(sig_bytes, decoded_payload)

    # Ensure client exposes only read-only retrieval methods (no order placement)
    assert not hasattr(ExnessReadOnlyClient, "place_order")
    assert not hasattr(ExnessReadOnlyClient, "close_position")


@pytest.mark.asyncio
async def test_exness_connect_test_incremental_sync_reconcile_and_revoke() -> None:
    priv_b64 = b64url_nopad(_FIXED_SEED_BYTES)
    pub_obj = Ed25519PrivateKey.from_private_bytes(_FIXED_SEED_BYTES).public_key()
    state: dict[str, Any] = {"mode": "normal", "deals_calls": 0}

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
            return httpx.Response(429, headers={"Retry-After": "45"}, json={"error": "rate limit"})
        if state["mode"] == "unauthorized":
            return httpx.Response(401, json={"error": "invalid signature"})

        path = request.url.path
        if path == "/v1/configuration/accounts/998877/account":
            return httpx.Response(
                200,
                json={
                    "account": {
                        "account_id": "998877",
                        "currency": "USD",
                        "accounting_mode": "netting",
                        "limits": {"history_max_days": 90, "max_deals_per_request": 200},
                    }
                },
            )
        if path == "/v1/accounts/998877/deals/history":
            state["deals_calls"] += 1
            cursor = request.url.params.get("cursor")
            if cursor is None:
                return httpx.Response(
                    200,
                    json={
                        "deals": [
                            {
                                "deal_id": "EX-100",
                                "type": "balance",
                                "profit": "3000.00",
                                "time": "2026-12-01T06:00:00Z",
                                "comment": "Deposit",
                            },
                            {
                                "deal_id": "EX-101",
                                "order_id": "ORD-1",
                                "symbol": "EURUSDm",
                                "type": "buy",
                                "entry": "in",
                                "volume": "0.50",
                                "price": "1.0800",
                                "commission": "-3.50",
                                "swap": "0",
                                "time": "2026-12-01T08:00:00Z",
                            },
                        ],
                        "next_cursor": "cursor-page-2",
                    },
                )
            if cursor == "cursor-page-2":
                return httpx.Response(
                    200,
                    json={
                        "deals": [
                            {
                                "deal_id": "EX-102",
                                "order_id": "ORD-2",
                                "symbol": "EURUSDm",
                                "type": "sell",
                                "entry": "out",
                                "volume": "0.50",
                                "price": "1.0840",
                                "commission": "-3.50",
                                "swap": "-1.00",
                                "profit": "200.00",
                                "time": "2026-12-01T10:00:00Z",
                            },
                            {
                                "deal_id": "EX-103",
                                "order_id": "ORD-3",
                                "symbol": "TSLA_UNSUPPORTED",
                                "type": "buy",
                                "entry": "in",
                                "volume": "1.0",
                                "price": "250.00",
                                "time": "2026-12-01T11:00:00Z",
                            },
                        ],
                        "next_cursor": "cursor-end",
                    },
                )
            return httpx.Response(200, json={"deals": [], "next_cursor": "cursor-end"})
        if path == "/v1/accounts/998877/orders/history":
            return httpx.Response(
                200,
                json={
                    "orders": [
                        {
                            "order_id": "ORD-1",
                            "symbol": "EURUSDm",
                            "type": "buy",
                            "state": "filled",
                            "volume": "0.50",
                        }
                    ]
                },
            )
        if path == "/v1/accounts/998877/trading-snapshot":
            # Simulate an open position discrepancy on GBPUSD to verify reconciliation warning
            return httpx.Response(
                200,
                json={"positions": [{"symbol": "GBPUSD", "volume": "0.10"}]},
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
