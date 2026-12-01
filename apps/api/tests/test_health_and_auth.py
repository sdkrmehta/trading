from __future__ import annotations

import pytest

from app.db.indexes import COLLECTION_INDEXES
from tests.conftest import create_test_client


@pytest.mark.asyncio
async def test_health_and_readiness_endpoints() -> None:
    async with create_test_client() as (client, mongo_manager, _settings):
        res = await client.get("/api/v1/health")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "ok"
        assert body["environment"] == "development"
        assert "X-Request-ID" in res.headers
        assert res.headers["X-Content-Type-Options"] == "nosniff"
        assert res.headers["X-Frame-Options"] == "DENY"

        ready_res = await client.get("/api/v1/health/ready")
        assert ready_res.status_code == 200
        ready = ready_res.json()
        assert ready["status"] == "ready"
        assert ready["checks"]["database"] == "ok"
        assert ready["checks"]["indexes_ready"] is True
        assert ready["checks"]["encryption_configured"] is True
        assert len(COLLECTION_INDEXES) >= 20

        # Simulate DB failure on readiness check
        if hasattr(mongo_manager.db, "fail_ping"):
            mongo_manager.db.fail_ping = True
            degraded_res = await client.get("/api/v1/health/ready")
            assert degraded_res.status_code == 503
            assert degraded_res.json()["status"] == "degraded"


@pytest.mark.asyncio
async def test_owner_setup_login_preferences_logout_and_audit_flow() -> None:
    async with create_test_client() as (client, _mongo, _settings):
        status_res = await client.get("/api/v1/auth/status")
        assert status_res.status_code == 200
        assert status_res.json() == {"needs_setup": True, "registration_open": False}

        setup_res = await client.post(
            "/api/v1/auth/setup",
            json={
                "email": "Owner@Example.com",
                "password": "StrongTradingPassword123!",
                "display_name": "Alex Trader",
                "timezone": "Asia/Kolkata",
                "base_currency": "inr",
            },
        )
        assert setup_res.status_code == 201
        user = setup_res.json()
        assert user["email"] == "owner@example.com"
        assert user["base_currency"] == "INR"
        assert user["timezone"] == "Asia/Kolkata"
        assert "password_hash" not in user
        assert setup_res.headers.get("cache-control") == "no-store"

        # Second setup attempt must be rejected
        dup_setup = await client.post(
            "/api/v1/auth/setup",
            json={
                "email": "second@example.com",
                "password": "AnotherStrongPassword123!",
            },
        )
        assert dup_setup.status_code == 409

        # Open registration is disabled by default
        reg_res = await client.post(
            "/api/v1/auth/register",
            json={"email": "outsider@example.com", "password": "OutsidePassword123!"},
        )
        assert reg_res.status_code == 403

        # Authenticated /me works via cookie set at setup
        me_res = await client.get("/api/v1/auth/me")
        assert me_res.status_code == 200
        assert me_res.json()["email"] == "owner@example.com"

        # Update preferences & verify timezone validation + Decimal string serialization
        bad_tz = await client.patch("/api/v1/auth/me", json={"timezone": "Mars/Olympus"})
        assert bad_tz.status_code == 422

        patch_res = await client.patch(
            "/api/v1/auth/me",
            json={
                "timezone": "America/New_York",
                "base_currency": "USD",
                "preferences": {"theme": "light", "default_risk_percent": "0.75"},
            },
        )
        assert patch_res.status_code == 200
        updated = patch_res.json()
        assert updated["timezone"] == "America/New_York"
        assert updated["preferences"]["theme"] == "light"
        assert updated["preferences"]["default_risk_percent"] == "0.75"

        # Verify immutable audit log entries
        audit_res = await client.get("/api/v1/audit-logs")
        assert audit_res.status_code == 200
        actions = [item["action"] for item in audit_res.json()["items"]]
        assert "auth.setup_owner" in actions
        assert "user.preferences_updated" in actions

        # Logout revokes session
        logout_res = await client.post("/api/v1/auth/logout")
        assert logout_res.status_code == 204
        assert (await client.get("/api/v1/auth/me")).status_code == 401

        # Re-login succeeds
        login_res = await client.post(
            "/api/v1/auth/login",
            json={"email": "owner@example.com", "password": "StrongTradingPassword123!"},
        )
        assert login_res.status_code == 200
        assert (await client.get("/api/v1/auth/me")).status_code == 200


@pytest.mark.asyncio
async def test_login_rate_limiting_and_csrf_origin_guard() -> None:
    async with create_test_client(auth_rate_limit_max_attempts=3) as (client, _mongo, _settings):
        await client.post(
            "/api/v1/auth/setup",
            json={"email": "trader@example.com", "password": "ValidPassword123!"},
        )
        # CSRF check blocks evil origin on cookie-authenticated mutation
        csrf_res = await client.patch(
            "/api/v1/auth/me",
            json={"display_name": "Hacked"},
            headers={"Origin": "https://evil.attacker.example"},
        )
        assert csrf_res.status_code == 403

        await client.post("/api/v1/auth/logout")

        for _ in range(3):
            bad_login = await client.post(
                "/api/v1/auth/login",
                json={"email": "trader@example.com", "password": "wrong-password"},
            )
            assert bad_login.status_code == 401

        throttled = await client.post(
            "/api/v1/auth/login",
            json={"email": "trader@example.com", "password": "ValidPassword123!"},
        )
        assert throttled.status_code == 429
        assert "Retry-After" in throttled.headers


@pytest.mark.asyncio
async def test_user_data_isolation_across_multiple_users() -> None:
    async with create_test_client(allow_open_registration=True) as (client, _mongo, _settings):
        r1 = await client.post(
            "/api/v1/auth/setup",
            json={"email": "user1@example.com", "password": "UserOnePassword123!"},
        )
        assert r1.status_code == 201
        await client.patch("/api/v1/auth/me", json={"display_name": "User One Updated"})
        await client.post("/api/v1/auth/logout")

        r2 = await client.post(
            "/api/v1/auth/register",
            json={"email": "user2@example.com", "password": "UserTwoPassword123!"},
        )
        assert r2.status_code == 201
        user2_id = r2.json()["id"]

        audit_res = await client.get("/api/v1/audit-logs")
        assert audit_res.status_code == 200
        items = audit_res.json()["items"]
        assert len(items) >= 1
        assert all(item["user_id"] == user2_id for item in items)
        assert all(item["action"] != "auth.setup_owner" for item in items)
