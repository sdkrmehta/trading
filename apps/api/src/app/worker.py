from __future__ import annotations

import argparse
import asyncio
import os
import signal
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import structlog
from bson import ObjectId
from pymongo import ASCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.connectors.exness.sync_service import sync_exness_account
from app.core.config import Settings, get_settings
from app.core.cron import CronSchedule
from app.core.logging import configure_logging
from app.db.indexes import ensure_indexes
from app.db.mongo import MongoManager
from app.services.backup_service import create_encrypted_user_backup
from app.services.fx_service import sync_frankfurter_rates
from app.services.media_storage import (
    CloudinaryMediaStorage,
    ObjectStorageProtocol,
    build_object_storage,
)

logger = structlog.get_logger(__name__)


async def enqueue_background_job(
    db: Any,
    *,
    job_type: str,
    user_id: ObjectId | None = None,
    payload: dict[str, Any] | None = None,
    run_after: datetime | None = None,
    schedule_key: str | None = None,
    max_attempts: int = 3,
) -> dict[str, Any]:
    """Insert a pending background job into MongoDB background_jobs queue."""
    now = datetime.now(UTC)
    doc: dict[str, Any] = {
        "user_id": user_id,
        "job_type": job_type,
        "payload": payload or {},
        "status": "pending",
        "worker_id": None,
        "lease_expires_at": None,
        "attempts": 0,
        "max_attempts": max(1, max_attempts),
        "last_error": None,
        "run_after": run_after or now,
        "created_at": now,
        "updated_at": now,
    }
    if schedule_key is not None:
        doc["schedule_key"] = schedule_key
    res = await db["background_jobs"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return doc


async def enqueue_scheduled_slot_if_missing(
    db: Any,
    *,
    job_type: str = "scheduled_maintenance",
    slot_utc: datetime,
    run_after: datetime | None = None,
    max_attempts: int = 3,
) -> dict[str, Any] | None:
    """Atomically enqueue a scheduled cron slot once; returns None if already scheduled."""
    slot_normalized = (
        slot_utc.astimezone(UTC) if slot_utc.tzinfo is not None else slot_utc.replace(tzinfo=UTC)
    )
    schedule_key = slot_normalized.strftime("%Y-%m-%dT%H:%MZ")
    existing = await db["background_jobs"].find_one(
        {"job_type": job_type, "schedule_key": schedule_key}
    )
    if existing is not None:
        return None
    try:
        return await enqueue_background_job(
            db,
            job_type=job_type,
            payload={"scheduled_at_utc": slot_normalized.isoformat()},
            run_after=run_after or datetime.now(UTC),
            schedule_key=schedule_key,
            max_attempts=max_attempts,
        )
    except DuplicateKeyError:
        return None


async def claim_next_job(
    db: Any,
    *,
    worker_id: str,
    job_type: str | None = None,
    lease_seconds: int = 300,
) -> dict[str, Any] | None:
    """Atomically claim one eligible job or expired lease using Mongo find_one_and_update."""
    for _ in range(10):
        now = datetime.now(UTC)
        lease_until = now + timedelta(seconds=max(30, lease_seconds))
        query: dict[str, Any] = {
            "run_after": {"$lte": now},
            "$or": [
                {"status": "pending"},
                {"status": "running", "lease_expires_at": {"$lte": now}},
            ],
        }
        if job_type:
            query["job_type"] = job_type

        claimed: dict[str, Any] | None = await db["background_jobs"].find_one_and_update(
            query,
            {
                "$set": {
                    "status": "running",
                    "worker_id": worker_id,
                    "lease_expires_at": lease_until,
                    "updated_at": now,
                },
                "$inc": {"attempts": 1},
            },
            sort=[("run_after", ASCENDING)],
            return_document=ReturnDocument.AFTER,
        )
        if claimed is None:
            return None

        max_attempts = int(claimed.get("max_attempts") or 3)
        if int(claimed.get("attempts") or 1) > max_attempts:
            await fail_job(
                db,
                job_id=claimed["_id"],
                error_message="Job exceeded max_attempts after interrupted lease",
            )
            continue
        return claimed
    return None


async def complete_job(db: Any, *, job_id: ObjectId, result_summary: dict[str, Any]) -> None:
    now = datetime.now(UTC)
    await db["background_jobs"].update_one(
        {"_id": job_id},
        {
            "$set": {
                "status": "succeeded",
                "lease_expires_at": None,
                "result": result_summary,
                "completed_at": now,
                "updated_at": now,
            }
        },
    )


async def fail_job(
    db: Any,
    *,
    job_id: ObjectId,
    error_message: str,
    retry_delay_seconds: int | None = None,
    max_attempts: int | None = None,
    current_attempts: int | None = None,
) -> bool:
    """Mark job failed or reschedule with backoff; returns True if permanently failed."""
    now = datetime.now(UTC)
    if (
        retry_delay_seconds is not None
        and max_attempts is not None
        and current_attempts is not None
        and current_attempts < max_attempts
    ):
        delay = max(1, retry_delay_seconds) * (2 ** max(0, current_attempts - 1))
        await db["background_jobs"].update_one(
            {"_id": job_id},
            {
                "$set": {
                    "status": "pending",
                    "lease_expires_at": None,
                    "run_after": now + timedelta(seconds=delay),
                    "last_error": error_message[:500],
                    "updated_at": now,
                }
            },
        )
        return False

    await db["background_jobs"].update_one(
        {"_id": job_id},
        {
            "$set": {
                "status": "failed",
                "lease_expires_at": None,
                "last_error": error_message[:500],
                "updated_at": now,
            }
        },
    )
    return True


async def _fetch_all_matching(
    db: Any,
    collection: str,
    query: dict[str, Any],
    *,
    batch_size: int = 500,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        batch = (
            await db[collection]
            .find(query)
            .skip(offset)
            .limit(batch_size)
            .to_list(length=batch_size)
        )
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < batch_size:
            break
        offset += len(batch)
    return rows


async def _execute_claimed_maintenance_job(
    db: Any,
    settings: Settings,
    storage: ObjectStorageProtocol,
    *,
    claimed: dict[str, Any],
    worker_id: str,
    now_utc: datetime,
    fx_transport: httpx.AsyncBaseTransport | None = None,
    exness_transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
    retry_on_error: bool = False,
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "worker_id": worker_id,
        "schedule_key": claimed.get("schedule_key"),
        "fx_synced": 0,
        "exness_accounts_synced": 0,
        "exness_errors": [],
        "backups_written": 0,
        "backups_skipped": 0,
        "backup_errors": [],
    }

    try:
        try:
            fx_res = await sync_frankfurter_rates(db, base_currency="USD", transport=fx_transport)
            summary["fx_synced"] = fx_res.synced_count
        except Exception as exc:
            summary["fx_error"] = str(exc)
            logger.warning("Scheduled FX sync failed", error=str(exc), worker_id=worker_id)

        accounts = await _fetch_all_matching(
            db,
            "broker_accounts",
            {"broker": "exness", "status": "active"},
        )
        for acct in accounts:
            if acct.get("credential_mode", "none") == "none":
                continue
            try:
                await sync_exness_account(
                    db,
                    settings,
                    user_id=acct["user_id"],
                    account_id=str(acct["_id"]),
                    request_id=f"cron-{worker_id}",
                    ip_hash=None,
                    transport_factory=exness_transport_factory,
                )
                summary["exness_accounts_synced"] += 1
            except Exception as exc:
                err_text = f"{acct['_id']}: {exc}"
                summary["exness_errors"].append(err_text)
                logger.warning(
                    "Scheduled Exness sync failed",
                    account_id=str(acct["_id"]),
                    error=str(exc),
                    worker_id=worker_id,
                )

        if isinstance(storage, CloudinaryMediaStorage) and not settings.cloudinary_configured:
            logger.info(
                "Skipping scheduled encrypted backups because Cloudinary is not configured",
                worker_id=worker_id,
            )
            users = await _fetch_all_matching(db, "users", {})
            summary["backups_skipped"] = len(users)
        else:
            users = await _fetch_all_matching(db, "users", {})
            date_key = now_utc.strftime("%Y-%m-%d")
            fernet_key = settings.credentials_encryption_key.get_secret_value()
            for user in users:
                uid = user["_id"]
                try:
                    encrypted_bytes, sha256_hex = await create_encrypted_user_backup(
                        db,
                        user_id=uid,
                        fernet_key=fernet_key,
                    )
                    object_key = f"backups/{uid}/{date_key}-{sha256_hex[:12]}.json.gz.enc"
                    await storage.put_bytes(object_key, encrypted_bytes, "application/octet-stream")
                    summary["backups_written"] += 1
                except Exception as exc:
                    err_text = f"{uid}: {exc}"
                    summary["backup_errors"].append(err_text)
                    logger.warning(
                        "Scheduled encrypted backup failed",
                        user_id=str(uid),
                        error=str(exc),
                        worker_id=worker_id,
                    )

        step_failures: list[str] = []
        if summary.get("fx_error"):
            step_failures.append(f"fx: {summary['fx_error']}")
        if summary["exness_errors"]:
            step_failures.append(f"exness: {'; '.join(summary['exness_errors'])}")
        if summary["backup_errors"]:
            step_failures.append(f"backup: {'; '.join(summary['backup_errors'])}")

        if step_failures and retry_on_error:
            raise RuntimeError("; ".join(step_failures))

        await complete_job(db, job_id=claimed["_id"], result_summary=summary)
        return summary
    except Exception as exc:
        max_attempts = int(claimed.get("max_attempts") or settings.worker_max_retries)
        attempts = int(claimed.get("attempts") or 1)
        permanently_failed = await fail_job(
            db,
            job_id=claimed["_id"],
            error_message=str(exc),
            retry_delay_seconds=settings.worker_retry_backoff_seconds if retry_on_error else None,
            max_attempts=max_attempts if retry_on_error else None,
            current_attempts=attempts if retry_on_error else None,
        )
        logger.error(
            "Background job execution failed",
            job_id=str(claimed["_id"]),
            attempts=attempts,
            max_attempts=max_attempts,
            permanently_failed=permanently_failed,
            error=str(exc),
        )
        raise


async def run_scheduled_maintenance(
    db: Any,
    settings: Settings,
    storage: ObjectStorageProtocol,
    *,
    worker_id: str = "render-cron",
    fx_transport: httpx.AsyncBaseTransport | None = None,
    exness_transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
) -> dict[str, Any]:
    """Run one immediate lease-locked maintenance cycle (FX sync, Exness sync, encrypted backup)."""
    now = datetime.now(UTC)
    await enqueue_background_job(
        db,
        job_type="scheduled_maintenance",
        run_after=now,
        max_attempts=settings.worker_max_retries,
    )
    claimed = await claim_next_job(
        db,
        worker_id=worker_id,
        job_type="scheduled_maintenance",
        lease_seconds=settings.worker_job_lease_seconds,
    )
    if claimed is None:
        return {"skipped": True, "reason": "No claimable job"}

    return await _execute_claimed_maintenance_job(
        db,
        settings,
        storage,
        claimed=claimed,
        worker_id=worker_id,
        now_utc=now,
        fx_transport=fx_transport,
        exness_transport_factory=exness_transport_factory,
        retry_on_error=False,
    )


async def sync_schedule_and_run_due_jobs(
    db: Any,
    settings: Settings,
    storage: ObjectStorageProtocol,
    *,
    worker_id: str,
    now_utc: datetime | None = None,
    startup_utc: datetime | None = None,
    fx_transport: httpx.AsyncBaseTransport | None = None,
    exness_transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
) -> list[dict[str, Any]]:
    """Evaluate cron schedule, enqueue at most once per slot, and run any due jobs."""
    current_utc = now_utc or datetime.now(UTC)
    if current_utc.tzinfo is None:
        current_utc = current_utc.replace(tzinfo=UTC)

    schedule = CronSchedule.parse(settings.worker_schedule_cron)
    latest_slot = schedule.latest_occurrence(current_utc, settings.worker_timezone)

    if latest_slot is not None:
        cutoff_utc = current_utc - timedelta(hours=24)
        if startup_utc is not None and not settings.worker_run_missed_on_startup:
            cutoff_utc = max(
                cutoff_utc,
                startup_utc.astimezone(UTC).replace(second=0, microsecond=0),
            )
        if latest_slot >= cutoff_utc:
            enqueued = await enqueue_scheduled_slot_if_missing(
                db,
                job_type="scheduled_maintenance",
                slot_utc=latest_slot,
                run_after=current_utc,
                max_attempts=settings.worker_max_retries,
            )
            if enqueued is not None:
                logger.info(
                    "Enqueued scheduled maintenance slot",
                    schedule_key=enqueued.get("schedule_key"),
                    worker_timezone=settings.worker_timezone,
                    cron=settings.worker_schedule_cron,
                )

    results: list[dict[str, Any]] = []
    while True:
        claimed = await claim_next_job(
            db,
            worker_id=worker_id,
            job_type="scheduled_maintenance",
            lease_seconds=settings.worker_job_lease_seconds,
        )
        if claimed is None:
            break
        try:
            summary = await _execute_claimed_maintenance_job(
                db,
                settings,
                storage,
                claimed=claimed,
                worker_id=worker_id,
                now_utc=current_utc,
                fx_transport=fx_transport,
                exness_transport_factory=exness_transport_factory,
                retry_on_error=True,
            )
            results.append(summary)
        except Exception as exc:
            results.append({"job_id": str(claimed["_id"]), "error": str(exc)})
    return results


async def _wait_for_stop_or_timeout(stop_event: asyncio.Event, seconds: float) -> bool:
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=max(0.1, seconds))
        return True
    except TimeoutError:
        return False


def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()

    def _trigger_stop() -> None:
        if not stop_event.is_set():
            logger.info("Worker shutdown signal received; draining gracefully")
            stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _trigger_stop)
        except NotImplementedError:
            # Windows event loops may not support add_signal_handler; fall back safely.
            signal.signal(sig, lambda _signum, _frame: _trigger_stop())


async def _run_cli_async(*, once: bool, interval_seconds: int | None) -> None:
    settings = get_settings()
    configure_logging(settings)
    stop_event = asyncio.Event()
    _install_signal_handlers(stop_event)

    worker_id = (
        f"worker-once-{os.getpid()}" if once else f"worker-unified-{os.getpid()}"
    )

    if not once and not settings.worker_enabled:
        logger.info("Background worker is disabled via WORKER_ENABLED=false; idling")
        await stop_event.wait()
        return

    mongo = MongoManager(settings)
    storage = build_object_storage(settings)

    if once:
        await mongo.connect()
        try:
            await ensure_indexes(mongo.db)
            result = await run_scheduled_maintenance(
                mongo.db,
                settings,
                storage,
                worker_id=worker_id,
            )
            logger.info("Scheduled worker maintenance cycle complete", summary=result)
        finally:
            await mongo.close()
        return

    poll_seconds = (
        max(10, interval_seconds)
        if interval_seconds is not None
        else settings.worker_poll_interval_seconds
    )
    startup_utc = datetime.now(UTC)
    indexes_ensured = False

    await mongo.connect()
    try:
        logger.info(
            "Unified background scheduler started",
            worker_id=worker_id,
            cron=settings.worker_schedule_cron,
            timezone=settings.worker_timezone,
            poll_interval_seconds=poll_seconds,
            run_missed_on_startup=settings.worker_run_missed_on_startup,
            max_retries=settings.worker_max_retries,
        )
        while not stop_event.is_set():
            try:
                if not indexes_ensured:
                    await ensure_indexes(mongo.db)
                    indexes_ensured = True
                summaries = await sync_schedule_and_run_due_jobs(
                    mongo.db,
                    settings,
                    storage,
                    worker_id=worker_id,
                    startup_utc=startup_utc,
                )
                for summary in summaries:
                    logger.info("Scheduled worker maintenance cycle complete", summary=summary)
            except Exception as exc:
                logger.error(
                    "Worker scheduler tick failed; retrying on next poll",
                    error=str(exc),
                    worker_id=worker_id,
                )

            if await _wait_for_stop_or_timeout(stop_event, poll_seconds):
                break
    finally:
        await mongo.close()
        logger.info("Unified background scheduler stopped cleanly", worker_id=worker_id)


def main() -> None:
    parser = argparse.ArgumentParser(description="Trading Journal unified background & cron worker")
    parser.add_argument(
        "--once", action="store_true", help="Run a single maintenance cycle and exit"
    )
    parser.add_argument(
        "--interval-seconds",
        type=int,
        default=None,
        help="Override WORKER_POLL_INTERVAL_SECONDS for scheduler tick loop",
    )
    args = parser.parse_args()
    asyncio.run(_run_cli_async(once=args.once, interval_seconds=args.interval_seconds))


if __name__ == "__main__":
    main()
