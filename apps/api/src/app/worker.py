from __future__ import annotations

import argparse
import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import structlog
from bson import ObjectId
from pymongo import ASCENDING, ReturnDocument

from app.connectors.exness.sync_service import sync_exness_account
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.indexes import ensure_indexes
from app.db.mongo import MongoManager
from app.services.backup_service import create_encrypted_user_backup
from app.services.fx_service import sync_frankfurter_rates
from app.services.media_storage import ObjectStorageProtocol, build_object_storage

logger = structlog.get_logger(__name__)


async def enqueue_background_job(
    db: Any,
    *,
    job_type: str,
    user_id: ObjectId | None = None,
    payload: dict[str, Any] | None = None,
    run_after: datetime | None = None,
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
        "last_error": None,
        "run_after": run_after or now,
        "created_at": now,
        "updated_at": now,
    }
    res = await db["background_jobs"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return doc


async def claim_next_job(
    db: Any,
    *,
    worker_id: str,
    job_type: str | None = None,
    lease_seconds: int = 300,
) -> dict[str, Any] | None:
    """Atomically claim one eligible job or expired lease using Mongo find_one_and_update."""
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
    return claimed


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


async def fail_job(db: Any, *, job_id: ObjectId, error_message: str) -> None:
    now = datetime.now(UTC)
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


async def run_scheduled_maintenance(
    db: Any,
    settings: Settings,
    storage: ObjectStorageProtocol,
    *,
    worker_id: str = "render-cron",
    fx_transport: httpx.AsyncBaseTransport | None = None,
    exness_transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
) -> dict[str, Any]:
    """Run one lease-locked cycle: FX sync, incremental Exness sync, and encrypted backup."""
    now = datetime.now(UTC)
    await enqueue_background_job(
        db,
        job_type="scheduled_maintenance",
        run_after=now,
    )
    claimed = await claim_next_job(db, worker_id=worker_id, lease_seconds=600)
    if claimed is None:
        return {"skipped": True, "reason": "No claimable job"}

    summary: dict[str, Any] = {
        "worker_id": worker_id,
        "fx_synced": 0,
        "exness_accounts_synced": 0,
        "exness_errors": [],
        "backups_written": 0,
        "backup_errors": [],
    }

    try:
        try:
            fx_res = await sync_frankfurter_rates(db, base_currency="USD", transport=fx_transport)
            summary["fx_synced"] = fx_res.synced_count
        except Exception as exc:
            summary["fx_error"] = str(exc)

        accounts = await db["broker_accounts"].find(
            {"broker": "exness", "status": "active"}
        ).to_list(length=200)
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
                summary["exness_errors"].append(f"{acct['_id']}: {exc}")

        users = await db["users"].find({}).to_list(length=50)
        date_key = now.strftime("%Y-%m-%d")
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
                summary["backup_errors"].append(f"{uid}: {exc}")

        await complete_job(db, job_id=claimed["_id"], result_summary=summary)
        return summary
    except Exception as exc:
        await fail_job(db, job_id=claimed["_id"], error_message=str(exc))
        raise


async def _run_cli_async(*, once: bool, interval_seconds: int) -> None:
    settings = get_settings()
    configure_logging(settings)
    mongo = MongoManager(settings)
    storage = build_object_storage(settings)
    await mongo.connect()
    try:
        await ensure_indexes(mongo.db)
        while True:
            result = await run_scheduled_maintenance(
                mongo.db,
                settings,
                storage,
                worker_id="worker-cron" if once else "worker-daemon",
            )
            logger.info("Scheduled worker maintenance cycle complete", summary=result)
            if once:
                break
            await asyncio.sleep(max(60, interval_seconds))
    finally:
        await mongo.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Trading Journal background & cron worker")
    parser.add_argument(
        "--once", action="store_true", help="Run a single maintenance cycle and exit"
    )
    parser.add_argument("--interval-seconds", type=int, default=900, help="Loop sleep duration")
    args = parser.parse_args()
    asyncio.run(_run_cli_async(once=args.once, interval_seconds=args.interval_seconds))


if __name__ == "__main__":
    main()
