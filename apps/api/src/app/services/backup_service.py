from __future__ import annotations

import gzip
import hashlib
import json
from datetime import datetime
from typing import Any

from bson import ObjectId
from cryptography.fernet import InvalidToken
from pydantic import BaseModel
from pymongo.errors import DuplicateKeyError

from app.core.decimal_utils import to_decimal128
from app.core.security import SecretBox
from app.services.account_service import DomainError
from app.services.audit_service import record_audit_event
from app.services.journal_service import export_full_user_backup_json

_OID_SINGLE_FIELDS = frozenset(
    {
        "_id",
        "user_id",
        "account_id",
        "instrument_id",
        "strategy_id",
        "trade_plan_id",
        "import_batch_id",
        "strategy_group_id",
        "trade_id",
        "media_id",
    }
)
_OID_LIST_FIELDS = frozenset({"execution_ids", "trade_ids", "media_ids", "account_ids"})
_DATETIME_FIELDS = frozenset(
    {
        "created_at",
        "updated_at",
        "open_time",
        "close_time",
        "event_time",
        "rate_time",
        "effective_from",
        "effective_to",
        "last_synced_at",
        "started_at",
        "finished_at",
        "executed_at",
    }
)
_DECIMAL_FIELDS = frozenset(
    {
        "starting_balance",
        "contract_size",
        "pip_size",
        "tick_size",
        "qty",
        "price",
        "total_entry_qty",
        "total_exit_qty",
        "remaining_qty",
        "avg_entry_price",
        "avg_exit_price",
        "gross_pnl",
        "net_pnl",
        "commission",
        "swap",
        "swap_financing",
        "other_fees",
        "taxes",
        "broker_reported_pnl",
        "amount",
        "rate",
        "planned_entry",
        "planned_stop",
        "planned_target",
        "planned_risk_amount",
        "planned_size",
        "initial_planned_risk",
        "expected_r",
        "r_multiple",
        "mae_price",
        "mfe_price",
        "mae_amount",
        "mfe_amount",
        "mae_r",
        "mfe_r",
        "combined_net_pnl",
        "max_daily_loss",
        "max_risk_per_trade",
        "max_total_drawdown",
        "max_trailing_drawdown",
        "max_best_day_profit_share_pct",
        "weekly_pnl_target",
        "weekly_min_adherence_pct",
        "daily_cost_cap_usd",
        "monthly_cost_cap_usd",
        "open",
        "high",
        "low",
        "close",
        "volume",
    }
)


class BackupVerificationResult(BaseModel):
    valid: bool
    export_version: str
    user_id: str
    exported_at_utc: str
    sha256_plaintext: str
    collection_counts: dict[str, int]


class BackupRestoreResult(BaseModel):
    valid: bool
    export_version: str
    user_id: str
    sha256_plaintext: str
    restored_counts: dict[str, int]
    skipped_existing_counts: dict[str, int]


def encrypt_backup_json(json_text: str, *, fernet_key: str) -> bytes:
    """Compress and Fernet-encrypt a full JSON backup archive using primary key."""
    compressed = gzip.compress(json_text.encode("utf-8"), compresslevel=6)
    return SecretBox(fernet_key)._fernet.encrypt(compressed)


def decrypt_and_verify_backup(
    encrypted_bytes: bytes,
    *,
    fernet_key: str,
) -> tuple[dict[str, Any], BackupVerificationResult]:
    """Decrypt (supporting rotated keys) and validate structure + SHA-256 checksum."""
    try:
        compressed = SecretBox(fernet_key)._fernet.decrypt(encrypted_bytes)
        raw_json = gzip.decompress(compressed)
        parsed = json.loads(raw_json.decode("utf-8"))
    except (InvalidToken, OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise DomainError(
            "Unable to decrypt or parse encrypted backup archive with configured key",
            status_code=400,
        ) from exc

    if not isinstance(parsed, dict) or "export_version" not in parsed or "user_id" not in parsed:
        raise DomainError("Backup payload is missing required manifest metadata", status_code=400)

    counts = {
        key: len(val)
        for key, val in parsed.items()
        if isinstance(val, list)
    }
    sha256_hex = hashlib.sha256(raw_json).hexdigest()
    result = BackupVerificationResult(
        valid=True,
        export_version=str(parsed["export_version"]),
        user_id=str(parsed["user_id"]),
        exported_at_utc=str(parsed.get("exported_at_utc", "")),
        sha256_plaintext=sha256_hex,
        collection_counts=counts,
    )
    return parsed, result


async def create_encrypted_user_backup(
    db: Any,
    *,
    user_id: ObjectId,
    fernet_key: str,
) -> tuple[bytes, str]:
    """Generate encrypted archive bytes and its plaintext SHA-256 checksum."""
    json_text = await export_full_user_backup_json(db, user_id=user_id)
    sha256_hex = hashlib.sha256(json_text.encode("utf-8")).hexdigest()
    return encrypt_backup_json(json_text, fernet_key=fernet_key), sha256_hex


def _coerce_restored_value(key: str, val: Any) -> Any:
    if val is None:
        return None
    if key in _OID_SINGLE_FIELDS and isinstance(val, str) and ObjectId.is_valid(val):
        return ObjectId(val)
    if key in _OID_LIST_FIELDS and isinstance(val, list):
        return [
            ObjectId(v) if isinstance(v, str) and ObjectId.is_valid(v) else v
            for v in val
        ]
    if key in _DATETIME_FIELDS and isinstance(val, str):
        try:
            return datetime.fromisoformat(val.replace("Z", "+00:00"))
        except ValueError:
            return val
    if key in _DECIMAL_FIELDS and isinstance(val, (str, int)):
        try:
            return to_decimal128(str(val))
        except (ValueError, TypeError):
            return val
    return val


def _prepare_restored_document(
    collection: str,
    raw_doc: dict[str, Any],
    *,
    target_user_id: ObjectId,
) -> dict[str, Any]:
    doc = {str(k): _coerce_restored_value(str(k), v) for k, v in raw_doc.items()}
    doc["user_id"] = target_user_id
    if "_id" not in doc or not isinstance(doc["_id"], ObjectId):
        doc["_id"] = ObjectId()
    if collection == "broker_accounts":
        for sec in ("encrypted_api_key", "encrypted_private_key"):
            if doc.get(sec) == "***REDACTED***":
                doc[sec] = None
                doc["credential_mode"] = "none"
    if collection == "user_ai_settings":
        for sec in ("encrypted_gemini_key", "encrypted_groq_key", "encrypted_openrouter_key"):
            if doc.get(sec) == "***REDACTED***":
                doc[sec] = None
    if collection == "instruments":
        doc["scope"] = "user"
    return doc


async def restore_encrypted_backup(
    db: Any,
    *,
    encrypted_bytes: bytes,
    fernet_key: str,
    target_user_id: ObjectId,
    request_id: str | None = None,
    ip_hash: str | None = None,
) -> BackupRestoreResult:
    """Decrypt, validate ownership, and idempotently merge user records from a .enc backup."""
    parsed, verification = decrypt_and_verify_backup(encrypted_bytes, fernet_key=fernet_key)
    if verification.user_id != str(target_user_id):
        raise DomainError("Encrypted backup belongs to a different user", status_code=403)

    collection_map: list[tuple[str, str]] = [
        ("broker_accounts", "broker_accounts"),
        ("custom_instruments", "instruments"),
        ("strategies", "strategies"),
        ("trade_plans", "trade_plans"),
        ("orders", "orders"),
        ("import_batches", "import_batches"),
        ("raw_broker_events", "raw_broker_events"),
        ("sync_jobs", "sync_jobs"),
        ("executions", "executions"),
        ("positions_roundtrips", "positions_roundtrips"),
        ("strategy_groups", "strategy_groups"),
        ("journal_entries", "journal_entries"),
        ("goals_rules", "goals_rules"),
        ("tag_definitions", "tag_definitions"),
        ("media_assets", "media_assets"),
        ("cash_movements", "cash_movements"),
        ("ai_reviews", "ai_reviews"),
        ("period_summaries", "period_summaries"),
        ("user_ai_settings", "user_ai_settings"),
        ("fx_rates", "fx_rates"),
        ("market_candles", "market_candles"),
    ]

    restored_counts: dict[str, int] = {}
    skipped_counts: dict[str, int] = {}
    for backup_key, db_collection in collection_map:
        rows = parsed.get(backup_key)
        if not isinstance(rows, list):
            continue
        restored = 0
        skipped = 0
        for row in rows:
            if not isinstance(row, dict):
                continue
            prepared = _prepare_restored_document(
                db_collection,
                row,
                target_user_id=target_user_id,
            )
            existing = await db[db_collection].find_one({"_id": prepared["_id"]})
            if existing is not None:
                skipped += 1
                continue
            try:
                await db[db_collection].insert_one(prepared)
                restored += 1
            except DuplicateKeyError:
                skipped += 1
        restored_counts[backup_key] = restored
        skipped_counts[backup_key] = skipped

    await record_audit_event(
        db,
        user_id=target_user_id,
        action="backup.restored",
        resource_type="backup_archive",
        resource_id=verification.sha256_plaintext[:16],
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"restored_counts": restored_counts, "skipped_counts": skipped_counts},
    )
    return BackupRestoreResult(
        valid=True,
        export_version=verification.export_version,
        user_id=verification.user_id,
        sha256_plaintext=verification.sha256_plaintext,
        restored_counts=restored_counts,
        skipped_existing_counts=skipped_counts,
    )
