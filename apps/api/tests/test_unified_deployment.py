from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core.config import Settings
from app.core.cron import CronSchedule
from app.core.preflight import validate_runtime_environment
from app.core.security import verify_password
from app.db.indexes import ensure_indexes
from app.db.seed import bootstrap_owner_from_env
from app.services.media_storage import InMemoryObjectStorage
from app.worker import (
    enqueue_scheduled_slot_if_missing,
    fail_job,
    sync_schedule_and_run_due_jobs,
)
from tests.conftest import InMemoryMongoManager, create_test_client, make_test_settings


def test_cron_schedule_latest_and_next_occurrence() -> None:
    sched = CronSchedule.parse("0 2 * * *")
    before = datetime(2026, 12, 1, 1, 59, tzinfo=UTC)
    assert sched.latest_occurrence(before, "UTC") == datetime(2026, 11, 30, 2, 0, tzinfo=UTC)
    assert sched.next_occurrence(before, "UTC") == datetime(2026, 12, 1, 2, 0, tzinfo=UTC)

    at_slot = datetime(2026, 12, 1, 2, 0, 30, tzinfo=UTC)
    assert sched.latest_occurrence(at_slot, "UTC") == datetime(2026, 12, 1, 2, 0, tzinfo=UTC)
    assert sched.next_occurrence(at_slot, "UTC") == datetime(2026, 12, 2, 2, 0, tzinfo=UTC)

    with pytest.raises(ValueError):
        CronSchedule.parse("0 2 * *")
    with pytest.raises(ValueError):
        CronSchedule.parse("99 2 * * *")


def test_unified_settings_validation_and_render_origin_fallback() -> None:
    prod_key = Fernet.generate_key().decode("utf-8")

    # Render automatically sets RENDER_EXTERNAL_URL; ALLOWED_ORIGINS can be omitted cleanly.
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="production",
        session_secret="strong-production-random-session-secret-64-chars-xyz",
        credentials_encryption_key=prod_key,
        render_external_url="https://trading-journal-app.onrender.com/",
    )
    assert settings.cors_origins == ["https://trading-journal-app.onrender.com"]

    # Missing all origin inputs in production fails cleanly.
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="production",
            session_secret="strong-production-random-session-secret-64-chars-xyz",
            credentials_encryption_key=prod_key,
        )

    # Partial Cloudinary config fails cleanly.
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            cloudinary_cloud_name="demo-cloud",
        )

    # Partial Exness env config fails cleanly.
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            exness_api_key="only-key",
        )

    # Invalid worker timezone or cron fails cleanly.
    with pytest.raises(ValidationError):
        Settings(_env_file=None, worker_timezone="Mars/Olympus")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        Settings(_env_file=None, worker_schedule_cron="bad cron")  # type: ignore[call-arg]

    # Placeholder Mongo URI is rejected.
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            mongodb_uri="mongodb+srv://<db_user>:<db_password>@<cluster>.mongodb.net/",
        )


def test_preflight_requires_explicit_prod_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    get_settings.cache_clear()
    prod_key = Fernet.generate_key().decode("utf-8")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SESSION_SECRET", "strong-production-random-session-secret-64-chars-xyz")
    monkeypatch.setenv("CREDENTIALS_ENCRYPTION_KEY", prod_key)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://trading-journal.onrender.com")
    monkeypatch.delenv("MONGODB_URI", raising=False)

    with pytest.raises(ValueError, match="MONGODB_URI"):
        validate_runtime_environment()

    monkeypatch.setenv("MONGODB_URI", "mongodb+srv://user:pass@cluster0.mongodb.net/db")
    get_settings.cache_clear()
    validated = validate_runtime_environment()
    assert validated.app_env == "production"
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_unified_worker_deduplicates_restarts_and_handles_missed_slots_and_retries() -> None:
    settings = make_test_settings(
        worker_schedule_cron="0 2 * * *",
        worker_timezone="UTC",
        worker_max_retries=2,
        worker_retry_backoff_seconds=30,
        worker_run_missed_on_startup=True,
    )
    mongo = InMemoryMongoManager(settings)
    await mongo.connect()
    await ensure_indexes(mongo.db)
    storage = InMemoryObjectStorage()

    fx_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            json={"amount": 1.0, "base": "USD", "date": "2026-12-01", "rates": {"EUR": 0.92}},
        )
    )

    # 1. Container boots at 05:30 UTC after missing 02:00 UTC -> runs missed slot ONCE.
    missed_boot = datetime(2026, 12, 1, 5, 30, tzinfo=UTC)
    first_run = await sync_schedule_and_run_due_jobs(
        mongo.db,
        settings,
        storage,
        worker_id="w-restart-1",
        now_utc=missed_boot,
        startup_utc=missed_boot,
        fx_transport=fx_transport,
    )
    assert len(first_run) == 1
    assert first_run[0]["schedule_key"] == "2026-12-01T02:00Z"
    assert first_run[0]["fx_synced"] == 1

    # 2. Container restarts / ticks later the same day -> MUST NOT run again.
    later_tick = datetime(2026, 12, 1, 14, 45, tzinfo=UTC)
    second_run = await sync_schedule_and_run_due_jobs(
        mongo.db,
        settings,
        storage,
        worker_id="w-restart-2",
        now_utc=later_tick,
        startup_utc=later_tick,
        fx_transport=fx_transport,
    )
    assert second_run == []

    # 3. Duplicate enqueue attempt for the same slot is blocked atomically.
    dup = await enqueue_scheduled_slot_if_missing(
        mongo.db,
        slot_utc=datetime(2026, 12, 1, 2, 0, tzinfo=UTC),
    )
    assert dup is None

    # 4. Next day 02:00 UTC slot runs cleanly; when run_missed_on_startup=False, past slot skipped.
    no_catchup = make_test_settings(
        worker_schedule_cron="0 2 * * *",
        worker_timezone="UTC",
        worker_run_missed_on_startup=False,
    )
    day2_missed = datetime(2026, 12, 2, 4, 0, tzinfo=UTC)
    skipped = await sync_schedule_and_run_due_jobs(
        mongo.db,
        no_catchup,
        storage,
        worker_id="w-no-catchup",
        now_utc=day2_missed,
        startup_utc=day2_missed,
        fx_transport=fx_transport,
    )
    assert skipped == []

    # 5. Retry backoff transitions pending -> failed after max_attempts.
    slot_day3 = datetime(2026, 12, 3, 2, 0, tzinfo=UTC)
    job = await enqueue_scheduled_slot_if_missing(
        mongo.db,
        slot_utc=slot_day3,
        max_attempts=2,
    )
    assert job is not None
    perm1 = await fail_job(
        mongo.db,
        job_id=job["_id"],
        error_message="transient error",
        retry_delay_seconds=60,
        max_attempts=2,
        current_attempts=1,
    )
    assert perm1 is False
    retried_doc = await mongo.db["background_jobs"].find_one({"_id": job["_id"]})
    assert retried_doc is not None
    assert retried_doc["status"] == "pending"
    assert retried_doc["run_after"] >= datetime.now(UTC) + timedelta(seconds=30)

    perm2 = await fail_job(
        mongo.db,
        job_id=job["_id"],
        error_message="persistent error",
        retry_delay_seconds=60,
        max_attempts=2,
        current_attempts=2,
    )
    assert perm2 is True
    failed_doc = await mongo.db["background_jobs"].find_one({"_id": job["_id"]})
    assert failed_doc is not None
    assert failed_doc["status"] == "failed"

    await mongo.close()


@pytest.mark.asyncio
async def test_health_head_probe_and_empty_bootstrap_guard() -> None:
    async with create_test_client(
        bootstrap_owner_email="",
        bootstrap_owner_password="",
    ) as (client, _mongo, _settings):
        head_res = await client.head("/api/v1/health")
        assert head_res.status_code == 200
        status_res = await client.get("/api/v1/auth/status")
        assert status_res.status_code == 200
        assert status_res.json()["needs_setup"] is True


def test_origin_normalization_handles_literal_quotes_and_merges_render_url() -> None:
    prod_key = Fernet.generate_key().decode("utf-8")

    # Literal quotes '""' entered into Render dashboard must not override RENDER_EXTERNAL_URL.
    settings_quoted_empty = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="production",
        session_secret="strong-production-random-session-secret-64-chars-xyz",
        credentials_encryption_key=prod_key,
        allowed_origins='""',
        render_external_url="https://trading-journal-abc.onrender.com/",
    )
    assert settings_quoted_empty.cors_origins == ["https://trading-journal-abc.onrender.com"]

    # Custom ALLOWED_ORIGINS merges alongside RENDER_EXTERNAL_URL and normalizes paths/quotes.
    settings_merged = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="production",
        session_secret="strong-production-random-session-secret-64-chars-xyz",
        credentials_encryption_key=prod_key,
        allowed_origins='"https://journal.example.com/login"',
        render_external_hostname="trading-journal-abc.onrender.com",
    )
    assert settings_merged.cors_origins == [
        "https://journal.example.com",
        "https://trading-journal-abc.onrender.com",
    ]

    # Malformed non-URL origins fail loudly at preflight rather than failing silently at login.
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="production",
            session_secret="strong-production-random-session-secret-64-chars-xyz",
            credentials_encryption_key=prod_key,
            allowed_origins="not-a-valid-origin",
        )


@pytest.mark.asyncio
async def test_signed_bff_proxy_origin_allows_custom_domain_and_blocks_spoofed_csrf() -> None:
    prod_secret = "production-grade-session-secret-minimum-32-chars"
    prod_key = Fernet.generate_key().decode("utf-8")
    custom_origin = "https://custom.trader-domain.com"
    sig = hmac.new(
        prod_secret.encode("utf-8"),
        f"tj-proxy-origin:{custom_origin}".encode(),
        hashlib.sha256,
    ).hexdigest()

    async with create_test_client(
        app_env="production",
        session_secret=prod_secret,
        credentials_encryption_key=prod_key,
        allowed_origins="https://trading-journal.onrender.com",
    ) as (client, _mongo, _settings):
        # 1. Same-origin custom domain verified by BFF proxy HMAC succeeds
        setup_res = await client.post(
            "/api/v1/auth/setup",
            json={
                "email": "owner@example.com",
                "password": "StrongPassword123!",
                "display_name": "Owner",
            },
            headers={
                "Origin": custom_origin,
                "x-tj-proxy-origin": custom_origin,
                "x-tj-proxy-sig": sig,
            },
        )
        assert setup_res.status_code == 201

        # 2. Forged signature or cross-site origin is still rejected with 403
        bad_sig_res = await client.post(
            "/api/v1/auth/login",
            json={"email": "owner@example.com", "password": "StrongPassword123!"},
            headers={
                "Origin": "https://evil.attacker.example",
                "x-tj-proxy-origin": custom_origin,
                "x-tj-proxy-sig": sig,
            },
        )
        assert bad_sig_res.status_code == 403
        assert bad_sig_res.json()["detail"] == "Origin not permitted"


@pytest.mark.asyncio
async def test_bootstrap_owner_reset_and_quoted_fernet_key() -> None:
    prod_key = Fernet.generate_key().decode("utf-8")
    settings_quoted = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="production",
        session_secret="strong-production-random-session-secret-64-chars-xyz",
        credentials_encryption_key=f'"{prod_key}"',
        render_external_url="https://trading-journal.onrender.com",
        bootstrap_owner_reset='""',  # type: ignore[arg-type]
    )
    assert settings_quoted.credentials_encryption_key.get_secret_value() == prod_key
    assert settings_quoted.bootstrap_owner_reset is False

    async with create_test_client(
        bootstrap_owner_email="old-owner@example.com",
        bootstrap_owner_password="OldStrongPassword123!",
        bootstrap_owner_reset=False,
    ) as (client, mongo, _settings):
        # Owner created on initial boot; changing BOOTSTRAP_OWNER_PASSWORD updates password
        login_init = await client.post(
            "/api/v1/auth/login",
            json={"email": "old-owner@example.com", "password": "OldStrongPassword123!"},
        )
        assert login_init.status_code == 200

        sync_pass_settings = make_test_settings(
            bootstrap_owner_email="old-owner@example.com",
            bootstrap_owner_password="RotatedStrongPassword123!",
            bootstrap_owner_reset=False,
        )
        synced = await bootstrap_owner_from_env(mongo.db, sync_pass_settings)
        assert synced is True
        # Existing sessions are revoked and new password works while old password is rejected
        assert (await client.get("/api/v1/auth/me")).status_code == 401
        assert (
            await client.post(
                "/api/v1/auth/login",
                json={"email": "old-owner@example.com", "password": "OldStrongPassword123!"},
            )
        ).status_code == 401
        login_rotated = await client.post(
            "/api/v1/auth/login",
            json={"email": "old-owner@example.com", "password": "RotatedStrongPassword123!"},
        )
        assert login_rotated.status_code == 200
        # Re-running with matching password does NOT revoke active sessions
        assert await bootstrap_owner_from_env(mongo.db, sync_pass_settings) is False
        assert (await client.get("/api/v1/auth/me")).status_code == 200

        # Non-reset bootstrap to a different email still leaves existing owner untouched
        no_reset_settings = make_test_settings(
            bootstrap_owner_email="new-owner@example.com",
            bootstrap_owner_password="NewStrongPassword123!",
            bootstrap_owner_reset=False,
        )
        changed = await bootstrap_owner_from_env(mongo.db, no_reset_settings)
        assert changed is False
        existing = await mongo.db["users"].find_one({"role": "owner"})
        assert existing is not None
        assert existing["email"] == "old-owner@example.com"
        assert verify_password(existing["password_hash"], "RotatedStrongPassword123!")

        # Explicit BOOTSTRAP_OWNER_RESET=true updates owner email/password cleanly
        reset_settings = make_test_settings(
            bootstrap_owner_email="new-owner@example.com",
            bootstrap_owner_password="NewStrongPassword123!",
            bootstrap_owner_reset=True,
        )
        reset_done = await bootstrap_owner_from_env(mongo.db, reset_settings)
        assert reset_done is True

        login_old = await client.post(
            "/api/v1/auth/login",
            json={"email": "old-owner@example.com", "password": "RotatedStrongPassword123!"},
        )
        assert login_old.status_code == 401

        login_new = await client.post(
            "/api/v1/auth/login",
            json={"email": "new-owner@example.com", "password": "NewStrongPassword123!"},
        )
        assert login_new.status_code == 200
        assert login_new.json()["email"] == "new-owner@example.com"


def test_dev_settings_do_not_use_hardcoded_credentials() -> None:
    s1 = Settings(_env_file=None)  # type: ignore[call-arg]
    s2 = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s1.session_secret.get_secret_value() != s2.session_secret.get_secret_value()
    assert (
        s1.credentials_encryption_key.get_secret_value()
        != s2.credentials_encryption_key.get_secret_value()
    )



