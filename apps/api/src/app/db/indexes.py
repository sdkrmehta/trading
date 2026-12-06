from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import structlog
from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.errors import OperationFailure

logger = structlog.get_logger(__name__)

# Complete Phase 0 + core Phase 1+ collection index specification.
# Keeps all user-owned collections strictly scoped by user_id from day one.
COLLECTION_INDEXES: dict[str, list[IndexModel]] = {
    "users": [
        IndexModel([("email", ASCENDING)], unique=True, name="uq_users_email"),
    ],
    "auth_sessions": [
        IndexModel([("token_hash", ASCENDING)], unique=True, name="uq_sessions_token_hash"),
        IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="idx_sessions_user"),
        IndexModel(
            [("expires_at", ASCENDING)],
            expireAfterSeconds=0,
            name="ttl_sessions_expiry",
        ),
    ],
    "audit_logs": [
        IndexModel(
            [("user_id", ASCENDING), ("created_at", DESCENDING)],
            name="idx_audit_user_time",
        ),
        IndexModel(
            [("action", ASCENDING), ("created_at", DESCENDING)],
            name="idx_audit_action_time",
        ),
    ],
    "broker_accounts": [
        IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="idx_accounts_user"),
        IndexModel(
            [("user_id", ASCENDING), ("broker", ASCENDING), ("external_account_id", ASCENDING)],
            unique=True,
            partialFilterExpression={"external_account_id": {"$type": "string"}},
            name="uq_accounts_user_broker_ext",
        ),
    ],
    "sync_jobs": [
        IndexModel(
            [("user_id", ASCENDING), ("account_id", ASCENDING), ("started_at", DESCENDING)],
            name="idx_sync_user_acct",
        ),
        IndexModel([("status", ASCENDING), ("started_at", DESCENDING)], name="idx_sync_status"),
    ],
    "raw_broker_events": [
        IndexModel(
            [("user_id", ASCENDING), ("account_id", ASCENDING), ("source_id", ASCENDING)],
            unique=True,
            name="uq_raw_events_source",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("account_id", ASCENDING), ("event_time", DESCENDING)],
            name="idx_raw_events_time",
        ),
    ],
    "orders": [
        IndexModel(
            [("user_id", ASCENDING), ("account_id", ASCENDING), ("external_order_id", ASCENDING)],
            unique=True,
            partialFilterExpression={"external_order_id": {"$type": "string"}},
            name="uq_orders_ext",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("account_id", ASCENDING), ("created_at", DESCENDING)],
            name="idx_orders_user_acct",
        ),
    ],
    "executions": [
        IndexModel(
            [("user_id", ASCENDING), ("account_id", ASCENDING), ("external_deal_id", ASCENDING)],
            unique=True,
            partialFilterExpression={"external_deal_id": {"$type": "string"}},
            name="uq_executions_ext_deal",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("account_id", ASCENDING), ("source_fingerprint", ASCENDING)],
            unique=True,
            partialFilterExpression={"source_fingerprint": {"$type": "string"}},
            name="uq_executions_fingerprint",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("import_batch_id", ASCENDING)],
            name="idx_executions_batch",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("account_id", ASCENDING), ("event_time", DESCENDING)],
            name="idx_executions_time",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("symbol", ASCENDING), ("event_time", DESCENDING)],
            name="idx_executions_symbol",
        ),
    ],
    "positions_roundtrips": [
        IndexModel(
            [("user_id", ASCENDING), ("close_time", DESCENDING)],
            name="idx_trades_user_close",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("account_id", ASCENDING), ("close_time", DESCENDING)],
            name="idx_trades_acct_close",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("instrument_id", ASCENDING), ("close_time", DESCENDING)],
            name="idx_trades_instr_close",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("strategy_id", ASCENDING), ("close_time", DESCENDING)],
            name="idx_trades_strat_close",
        ),
        IndexModel(
            [
                ("user_id", ASCENDING),
                ("tags.tag_type", ASCENDING),
                ("tags.value", ASCENDING),
                ("close_time", DESCENDING),
            ],
            name="idx_trades_tags_close",
        ),
    ],
    "import_batches": [
        IndexModel(
            [("user_id", ASCENDING), ("created_at", DESCENDING)],
            name="idx_import_batches_user",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("account_id", ASCENDING), ("status", ASCENDING)],
            name="idx_import_batches_status",
        ),
    ],
    "instruments": [
        IndexModel(
            [("canonical_symbol", ASCENDING), ("scope", ASCENDING), ("user_id", ASCENDING)],
            unique=True,
            name="uq_instruments_symbol_scope",
        ),
        IndexModel([("aliases", ASCENDING)], name="idx_instruments_aliases"),
    ],
    "trade_plans": [
        IndexModel(
            [("user_id", ASCENDING), ("status", ASCENDING), ("created_at", DESCENDING)],
            name="idx_plans_user_status",
        ),
        IndexModel([("user_id", ASCENDING), ("trade_id", ASCENDING)], name="idx_plans_trade"),
    ],
    "strategies": [
        IndexModel(
            [("user_id", ASCENDING), ("strategy_key", ASCENDING), ("version", DESCENDING)],
            unique=True,
            name="uq_strategies_version",
        ),
    ],
    "journal_entries": [
        IndexModel(
            [("user_id", ASCENDING), ("date", DESCENDING), ("session", ASCENDING)],
            name="idx_journal_user_date",
        ),
    ],
    "tag_definitions": [
        IndexModel(
            [("user_id", ASCENDING), ("tag_type", ASCENDING), ("value", ASCENDING)],
            unique=True,
            name="uq_tag_def_user",
        ),
    ],
    "media_assets": [
        IndexModel(
            [("user_id", ASCENDING), ("object_key", ASCENDING)],
            unique=True,
            name="uq_media_object_key",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("trade_id", ASCENDING), ("created_at", DESCENDING)],
            name="idx_media_trade",
        ),
    ],
    "ai_reviews": [
        IndexModel(
            [("user_id", ASCENDING), ("trade_ids", ASCENDING), ("created_at", DESCENDING)],
            name="idx_ai_reviews_trades",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("review_type", ASCENDING), ("created_at", DESCENDING)],
            name="idx_ai_reviews_user_type",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("input_hash", ASCENDING)],
            name="idx_ai_reviews_cache",
        ),
    ],
    "user_ai_settings": [
        IndexModel([("user_id", ASCENDING)], unique=True, name="uq_user_ai_settings_user"),
    ],
    "goals_rules": [
        IndexModel(
            [("user_id", ASCENDING), ("account_id", ASCENDING), ("effective_from", DESCENDING)],
            name="idx_goals_rules_user",
        ),
    ],
    "cash_movements": [
        IndexModel(
            [("user_id", ASCENDING), ("account_id", ASCENDING), ("event_time", DESCENDING)],
            name="idx_cash_user_acct",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("account_id", ASCENDING), ("source_fingerprint", ASCENDING)],
            unique=True,
            partialFilterExpression={"source_fingerprint": {"$type": "string"}},
            name="uq_cash_fingerprint",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("import_batch_id", ASCENDING)],
            name="idx_cash_batch",
        ),
    ],
    "fx_rates": [
        IndexModel(
            [
                ("user_id", ASCENDING),
                ("base_currency", ASCENDING),
                ("quote_currency", ASCENDING),
                ("rate_time", DESCENDING),
                ("source", ASCENDING),
            ],
            unique=True,
            name="uq_fx_rates_pair_time",
        ),
    ],
    "strategy_groups": [
        IndexModel(
            [("user_id", ASCENDING), ("created_at", DESCENDING)],
            name="idx_strategy_groups_user",
        ),
    ],
    "period_summaries": [
        IndexModel(
            [("user_id", ASCENDING), ("period_type", ASCENDING), ("period_start", DESCENDING)],
            unique=True,
            name="uq_period_summary",
        ),
    ],
    "background_jobs": [
        IndexModel([("status", ASCENDING), ("run_after", ASCENDING)], name="idx_jobs_poll"),
        IndexModel(
            [("status", ASCENDING), ("lease_expires_at", ASCENDING), ("run_after", ASCENDING)],
            name="idx_jobs_lease",
        ),
        IndexModel(
            [("job_type", ASCENDING), ("schedule_key", ASCENDING)],
            unique=True,
            partialFilterExpression={"schedule_key": {"$type": "string"}},
            name="uq_jobs_schedule_key",
        ),
        IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="idx_jobs_user"),
    ],
    "market_candles": [
        IndexModel(
            [
                ("user_id", ASCENDING),
                ("symbol", ASCENDING),
                ("timeframe", ASCENDING),
                ("source", ASCENDING),
                ("timestamp", ASCENDING),
            ],
            unique=True,
            name="uq_market_candles_series",
        ),
        IndexModel(
            [
                ("user_id", ASCENDING),
                ("symbol", ASCENDING),
                ("timeframe", ASCENDING),
                ("timestamp", ASCENDING),
            ],
            name="idx_market_candles_lookup",
        ),
    ],
}


def _normalize_index_key(raw_key: Any) -> list[tuple[str, Any]]:
    """Normalize index key specs from PyMongo IndexModel SON or index_information lists."""
    items = raw_key.items() if isinstance(raw_key, Mapping) else raw_key
    if not isinstance(items, (list, tuple)) and not isinstance(raw_key, Mapping):
        return []
    normalized: list[tuple[str, Any]] = []
    for k, v in items:
        norm_v = int(v) if isinstance(v, float) and v.is_integer() else v
        normalized.append((str(k), norm_v))
    return normalized


def _index_specs_match(existing: Mapping[str, Any], desired_doc: Mapping[str, Any]) -> bool:
    """Return True when existing MongoDB index metadata matches the requested IndexModel spec."""
    if _normalize_index_key(existing.get("key")) != _normalize_index_key(desired_doc.get("key")):
        return False
    if bool(existing.get("unique", False)) != bool(desired_doc.get("unique", False)):
        return False
    if existing.get("partialFilterExpression") != desired_doc.get("partialFilterExpression"):
        return False
    return bool(existing.get("expireAfterSeconds") == desired_doc.get("expireAfterSeconds"))


async def _reconcile_collection_indexes(
    coll: Any,
    *,
    collection_name: str,
    indexes: Sequence[IndexModel],
) -> None:
    """Drop stale indexes whose key/options conflict with current schema before create_indexes."""
    if not (hasattr(coll, "index_information") and hasattr(coll, "drop_index")):
        return

    try:
        existing_info: dict[str, Any] = await coll.index_information()
    except OperationFailure as exc:
        if exc.code == 26:  # NamespaceNotFound: collection not yet created
            return
        raise

    for idx_model in indexes:
        desired_doc = idx_model.document
        desired_name = str(desired_doc.get("name") or "")
        desired_key = _normalize_index_key(desired_doc.get("key"))

        names_to_drop: list[str] = []
        if (
            desired_name
            and desired_name in existing_info
            and not _index_specs_match(existing_info[desired_name], desired_doc)
        ):
            names_to_drop.append(desired_name)

        for existing_name, existing_meta in existing_info.items():
            if existing_name == "_id_" or existing_name == desired_name:
                continue
            if _normalize_index_key(existing_meta.get("key")) == desired_key and not (
                _index_specs_match(existing_meta, desired_doc)
            ):
                names_to_drop.append(str(existing_name))

        for stale_name in names_to_drop:
            try:
                logger.warning(
                    "Dropping superseded MongoDB index before recreating",
                    collection=collection_name,
                    index_name=stale_name,
                )
                await coll.drop_index(stale_name)
                existing_info.pop(stale_name, None)
            except OperationFailure as drop_exc:
                if drop_exc.code != 27:  # IndexNotFound from concurrent worker/API startup
                    raise


async def ensure_indexes(db: Any) -> int:
    """Create and migrate all required MongoDB indexes idempotently."""
    total = 0
    for collection_name, indexes in COLLECTION_INDEXES.items():
        if not indexes:
            continue
        coll = db[collection_name]
        await _reconcile_collection_indexes(
            coll,
            collection_name=collection_name,
            indexes=indexes,
        )
        try:
            await coll.create_indexes(indexes)
        except OperationFailure as exc:
            if exc.code not in (85, 86):
                raise
            await _reconcile_collection_indexes(
                coll,
                collection_name=collection_name,
                indexes=indexes,
            )
            await coll.create_indexes(indexes)
        total += len(indexes)
    return total
