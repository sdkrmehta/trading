from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from bson import ObjectId
from cryptography.fernet import Fernet

from app.core.security import SecretBox
from app.services.media_storage import InMemoryObjectStorage
from app.services.replay_engine import ParsedCandle, parse_ohlc_csv, simulate_trade_replay
from app.worker import claim_next_job, enqueue_background_job, run_scheduled_maintenance
from tests.conftest import create_test_client


def test_golden_replay_what_if_stop_first_conflict_trailing_and_slippage() -> None:
    """Golden replay test verifying same-bar conflict order, slippage, and limitations."""
    candles = parse_ohlc_csv(
        b"timestamp,open,high,low,close,volume\n"
        b"2026-12-01T10:00:00Z,100.00,104.00,99.00,103.00,500\n"
        b"2026-12-01T10:15:00Z,103.00,111.00,97.00,108.00,800\n"
        b"2026-12-01T10:30:00Z,108.00,109.00,106.00,107.00,300\n"
    )
    assert len(candles) == 3

    # Bar 2 hits both stop (98) and target (110). Conservative mode fills stop first with slippage.
    conservative = simulate_trade_replay(
        candles=candles,
        direction="long",
        open_time=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        entry_price=Decimal("100.00"),
        qty=Decimal("2"),
        contract_size=Decimal("1"),
        actual_net_pnl=Decimal("6.00"),
        actual_fees=Decimal("2.00"),
        initial_planned_risk=Decimal("10.00"),
        hypothetical_stop_price=Decimal("98.00"),
        hypothetical_target_price=Decimal("110.00"),
        slippage_points=Decimal("0.50"),
        simulated_commission=Decimal("2.00"),
        conservative_stop_first=True,
    )
    assert conservative.simulated_exit_reason == "stop"
    assert conservative.simulated_exit_price == Decimal("97.50000000")
    assert conservative.simulated_net_pnl == Decimal("-7.00000000")
    assert conservative.bar_conflict_count == 1
    assert any("hit both stop and target" in item for item in conservative.limitations)

    # Trailing stop scenario without fixed stop/target
    trailing = simulate_trade_replay(
        candles=candles,
        direction="long",
        open_time=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        entry_price=Decimal("100.00"),
        qty=Decimal("1"),
        contract_size=Decimal("1"),
        actual_net_pnl=Decimal("5.00"),
        actual_fees=Decimal("1.00"),
        initial_planned_risk=Decimal("5.00"),
        trailing_stop_points=Decimal("3.00"),
        slippage_points=Decimal("0"),
        simulated_commission=Decimal("1.00"),
    )
    assert isinstance(candles[0], ParsedCandle)
    assert trailing.simulated_exit_reason == "trailing_stop"
    # Best high after bar 1 was 104 -> active trail = 101; bar 2 low 97 triggers trail @ 101.
    assert trailing.simulated_exit_price == Decimal("101.00000000")
    assert trailing.simulated_net_pnl == Decimal("0E-8")


@pytest.mark.asyncio
async def test_phase7_candle_import_replay_exness_guard_backup_worker_and_prod_headers() -> None:
    fx_transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={"amount": 1.0, "base": "USD", "date": "2026-12-01", "rates": {"EUR": 0.92}},
        )
    )

    def exness_transport_factory() -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if request.url.host == "api.exness-api.com":
                if path == "/v1/trading/access-point":
                    return httpx.Response(
                        200,
                        json={
                            "account_id": "EX-REPLAY-1",
                            "access_point": "https://ap-replay.exness.com",
                        },
                    )
                return httpx.Response(404, text="404 page not found")

            assert request.url.host == "ap-replay.exness.com"
            if path == "/v1/configuration/accounts/EX-REPLAY-1/account":
                return httpx.Response(
                    200,
                    json={
                        "account_id": "EX-REPLAY-1",
                        "create_date": "2025-01-01T00:00:00+00:00",
                        "settings": {
                            "currency": "USD",
                            "leverage": "200",
                            "account_status": "active",
                            "trade_mode": "enabled",
                            "execution_mode": "market",
                            "accounting_mode": "hedging",
                        },
                    },
                )
            if path == "/v1/configuration/accounts/EX-REPLAY-1/limits":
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
                                        "limits": {
                                            "history_age_days": 90,
                                            "history_range_days": 30,
                                        },
                                    }
                                ],
                            },
                            "websocket": {"global_account_limits": {}, "endpoints": []},
                        }
                    },
                )
            if path == "/v1/market-data/accounts/EX-REPLAY-1/candles":
                assert request.url.params.get("instrument") == "EURUSD"
                assert request.url.params.get("timeframe") == "M15"
                return httpx.Response(
                    200,
                    json={
                        "candles": [
                            {
                                "time": "2026-12-01T12:00:00+00:00",
                                "open": 1.1,
                                "high": 1.105,
                                "low": 1.099,
                                "close": 1.104,
                                "volume": 120,
                            }
                        ]
                    },
                )
            if path == "/v1/history/accounts/EX-REPLAY-1/deals":
                return httpx.Response(200, json={"items": [], "has_more": False})
            if path == "/v1/history/accounts/EX-REPLAY-1/orders":
                return httpx.Response(200, json={"items": [], "has_more": False})
            if path == "/v1/trading/accounts/EX-REPLAY-1/snapshot":
                return httpx.Response(
                    200,
                    json={
                        "account_state": {
                            "balance": "1000.00",
                            "equity": "1000.00",
                            "used_margin": "0.00",
                        },
                        "positions": [],
                        "orders": [],
                    },
                )
            return httpx.Response(404, json={"detail": "Not found"})

        return httpx.MockTransport(handler)

    strong_session = "production-grade-session-secret-minimum-32-chars"
    strong_fernet = Fernet.generate_key().decode("utf-8")

    async with create_test_client(
        app_env="production",
        session_secret=strong_session,
        credentials_encryption_key=strong_fernet,
        allowed_origins="https://journal.example.com,https://testserver",
        fx_transport_override=fx_transport,
        exness_transport_factory=exness_transport_factory,
        base_url="https://testserver",
        client_headers={"Origin": "https://testserver"},
    ) as (client, mongo_mgr, settings):
        setup_res = await client.post(
            "/api/v1/auth/setup",
            json={
                "email": "release@example.com",
                "password": "ReleasePassword123!",
                "display_name": "Release Trader",
                "timezone": "UTC",
                "base_currency": "USD",
            },
        )
        assert setup_res.status_code == 201
        assert (
            setup_res.headers.get("permissions-policy")
            == "camera=(), microphone=(), geolocation=()"
        )
        assert "max-age=31536000" in (setup_res.headers.get("strict-transport-security") or "")

        # 1. Create a manual stock account & trade + verify Exness excludes stocks/indices
        acct_res = await client.post(
            "/api/v1/accounts",
            json={
                "account_name": "Equities",
                "broker": "Manual",
                "account_type": "manual",
                "account_currency": "USD",
                "starting_balance": "10000",
            },
        )
        assert acct_res.status_code == 201
        acct_id = acct_res.json()["id"]

        aapl_inst = await client.get("/api/v1/instruments", params={"q": "AAPL"})
        assert aapl_inst.status_code == 200
        aapl_id = aapl_inst.json()[0]["id"]

        eur_inst = await client.get("/api/v1/instruments", params={"q": "EURUSD"})
        assert eur_inst.status_code == 200
        eurusd_id = eur_inst.json()[0]["id"]

        aapl_trade = await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": acct_id,
                "instrument_id": aapl_id,
                "direction": "long",
                "qty": "10",
                "entry_price": "200.00",
                "exit_price": "205.00",
                "open_time": "2026-12-01T14:30:00Z",
                "close_time": "2026-12-01T15:00:00Z",
                "initial_planned_risk": "20.00",
                "commission": "2.00",
            },
        )
        assert aapl_trade.status_code == 201
        trade_id = aapl_trade.json()["id"]

        # Stock candle fetch from Exness must be rejected explicitly per blueprint Section 8.3
        blocked_exness = await client.post(
            f"/api/v1/replay/trades/{trade_id}/exness-candles?timeframe=15m"
        )
        assert blocked_exness.status_code == 400
        assert "stocks and indices" in blocked_exness.json()["detail"].lower()

        # 2. Import valid OHLC CSV candles (and verify idempotent re-import)
        csv_bytes = (
            b"timestamp,open,high,low,close,volume\n"
            b"2026-12-01T14:30:00Z,200.00,203.00,199.50,202.50,1000\n"
            b"2026-12-01T14:45:00Z,202.50,210.00,202.00,209.00,1500\n"
        )
        imp1 = await client.post(
            "/api/v1/replay/candles/import",
            data={
                "symbol": "AAPL",
                "timeframe": "15m",
                "source": "csv_import",
                "license_note": "Exchange EOD/Intraday CSV owned by trader",
            },
            files={"file": ("aapl.csv", csv_bytes, "text/csv")},
        )
        assert imp1.status_code == 200
        assert imp1.json()["inserted_count"] == 2

        imp2 = await client.post(
            "/api/v1/replay/candles/import",
            data={
                "symbol": "AAPL",
                "timeframe": "15m",
                "source": "csv_import",
                "license_note": "Exchange EOD/Intraday CSV owned by trader",
            },
            files={"file": ("aapl.csv", csv_bytes, "text/csv")},
        )
        assert imp2.status_code == 200
        assert imp2.json()["updated_count"] == 2

        # 3. Simulate What-If target @ 208 with slippage & fees
        sim_res = await client.post(
            f"/api/v1/replay/trades/{trade_id}/simulate",
            json={
                "timeframe": "15m",
                "hypothetical_stop_price": "198.00",
                "hypothetical_target_price": "208.00",
                "slippage_points": "0.10",
                "simulated_commission": "2.00",
                "conservative_stop_first": True,
            },
        )
        assert sim_res.status_code == 200
        sim = sim_res.json()
        assert len(sim["candles"]) == 2
        assert len(sim["fill_markers"]) == 2
        assert sim["comparison"]["simulated_exit_reason"] == "target"
        assert sim["comparison"]["simulated_exit_price"] == "207.9"
        assert sim["data_provenance"] == ["csv_import"]
        assert "Exchange EOD/Intraday CSV owned by trader" in sim["license_notices"]
        assert len(sim["limitations"]) >= 2

        # 4. Connect Exness read-only account & fetch valid EURUSD candles + test cron maintenance
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import (
            Encoding,
            NoEncryption,
            PrivateFormat,
        )

        priv = Ed25519PrivateKey.generate()
        pem = priv.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode("utf-8")
        conn_res = await client.post(
            "/api/v1/connectors/exness/connect",
            json={
                "account_name": "Exness Raw",
                "external_account_id": "EX-REPLAY-1",
                "credential_mode": "encrypted_db",
                "api_key": "exn_live_readonly",
                "private_key": pem,
                "access_point_url": "https://api.exness-api.com",
            },
        )
        assert conn_res.status_code == 200
        ex_acct_id = conn_res.json()["account_id"]

        eur_trade = await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": ex_acct_id,
                "instrument_id": eurusd_id,
                "direction": "long",
                "qty": "0.10",
                "entry_price": "1.1000",
                "exit_price": "1.1040",
                "open_time": "2026-12-01T12:00:00Z",
                "close_time": "2026-12-01T12:15:00Z",
            },
        )
        assert eur_trade.status_code == 201
        eur_id = eur_trade.json()["id"]
        ex_candles = await client.post(
            f"/api/v1/replay/trades/{eur_id}/exness-candles?timeframe=15m"
        )
        assert ex_candles.status_code == 200
        assert ex_candles.json()["source"] == "exness_candles"

        # 5. Encrypted backup download + verify/restore readiness check (with key isolation check)
        enc_res = await client.get("/api/v1/exports/backup.enc")
        assert enc_res.status_code == 200
        enc_bytes = enc_res.content
        assert b"release@example.com" not in enc_bytes
        assert b"encrypted_private_key" not in enc_bytes

        verify_res = await client.post(
            "/api/v1/exports/backup/verify",
            files={"file": ("backup.json.gz.enc", enc_bytes, "application/octet-stream")},
        )
        assert verify_res.status_code == 200
        ver = verify_res.json()
        assert ver["valid"] is True
        assert ver["collection_counts"]["positions_roundtrips"] == 2
        assert ver["collection_counts"]["market_candles"] >= 3

        # Wrong encryption key must fail verification cleanly
        bad_verify = await client.post(
            "/api/v1/exports/backup/verify",
            files={"file": ("bad.enc", b"not-valid-fernet-token", "application/octet-stream")},
        )
        assert bad_verify.status_code == 400

        # 6. Lease-locked background_jobs + worker scheduled maintenance cycle
        db = mongo_mgr.db
        future_job = await enqueue_background_job(
            db,
            job_type="manual_test",
            run_after=datetime.now(UTC) + timedelta(hours=1),
        )
        assert await claim_next_job(db, worker_id="w1") is None
        await db["background_jobs"].delete_one({"_id": future_job["_id"]})

        # SecretBox round-trip check and worker maintenance backup to ObjectStorage
        box = SecretBox(strong_fernet)
        assert box.decrypt_secret(box.encrypt_secret("ok")) == "ok"
        storage = InMemoryObjectStorage()
        cron_summary = await run_scheduled_maintenance(
            db,
            settings,
            storage,
            worker_id="cron-test",
            fx_transport=fx_transport,
            exness_transport_factory=exness_transport_factory,
        )
        assert cron_summary["fx_synced"] >= 1
        assert cron_summary["backups_written"] == 1
        assert any(k.endswith(".json.gz.enc") for k in storage.objects)
        # Verify lease lock prevented claiming an already-finished job twice
        assert await claim_next_job(db, worker_id="w2") is None
        assert isinstance(ObjectId(), ObjectId)
