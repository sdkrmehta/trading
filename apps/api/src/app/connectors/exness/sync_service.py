from __future__ import annotations

import contextlib
import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx
from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app.connectors.exness.client import ExnessApiError, ExnessReadOnlyClient
from app.connectors.exness.signer import ExnessRequestSigner
from app.core.config import Settings
from app.core.decimal_utils import decimal_to_str, to_decimal, to_decimal128
from app.core.security import SecretBox
from app.models.exness import (
    DataQualityDashboardResponse,
    ExnessAccountStatusPublic,
    ExnessConnectionTestResponse,
    ExnessConnectRequest,
    ExnessSyncHealthResponse,
    SyncJobPublic,
)
from app.models.trade import PostTradeReview, PsychologyReport
from app.services.account_service import DomainError, get_user_account
from app.services.audit_service import record_audit_event
from app.services.import_parser import parse_datetime_cell
from app.services.import_service import _load_symbol_lookup
from app.services.ledger_engine import (
    CALCULATION_VERSION,
    compute_r_multiple,
    reconstruct_roundtrips,
)

_CASH_DEAL_TYPES = {
    "balance": "deposit",
    "deposit": "deposit",
    "withdrawal": "withdrawal",
    "credit": "deposit",
    "dividend": "dividend",
    "interest": "interest",
    "charge": "fee_adjustment",
    "correction": "fee_adjustment",
    "agent_commission": "fee_adjustment",
    "swap_fee": "fee_adjustment",
    "admin_fee": "fee_adjustment",
    "null_compensation": "deposit",
    "exness_dollar": "deposit",
}

_UNSUPPORTED_EXNESS_NOTE = (
    "Exness Trading API excludes stocks and indices for trading/market data; "
    "use CSV import for non-supported symbols."
)


def _unwrap_history_item(raw_item: dict[str, Any], inner_key: str) -> tuple[dict[str, Any], Any]:
    """Extract nested `{event_time, <inner_key>}` OpenAPI item or return legacy flat dict."""
    inner = raw_item.get(inner_key)
    if isinstance(inner, dict):
        return inner, raw_item.get("event_time")
    return raw_item, raw_item.get("event_time")


def _extract_profit_amount(raw_profit: Any, fallback: Any = None) -> Decimal | None:
    """Parse Exness `ProfitAmount` (`{amount, currency}`) or bare numeric value."""
    for candidate in (raw_profit, fallback):
        if candidate is None:
            continue
        if isinstance(candidate, dict):
            amount_val = candidate.get("amount")
            if amount_val is not None:
                return to_decimal(str(amount_val))
            continue
        return to_decimal(str(candidate))
    return None


def _resolve_cash_movement_type(
    raw_type: str,
    amt_signed: Decimal,
) -> Literal["deposit", "withdrawal", "dividend", "fee_adjustment", "interest"]:
    """Map Exness cash deal type and sign to a ledger CashMovementType preserving sign."""
    if raw_type in ("balance", "deposit", "withdrawal"):
        if raw_type == "withdrawal" or amt_signed < 0:
            return "withdrawal"
        return "deposit"
    if amt_signed < 0:
        return "fee_adjustment"
    if raw_type == "dividend":
        return "dividend"
    if raw_type in ("interest", "swap_fee"):
        return "interest"
    if raw_type in ("credit", "null_compensation", "exness_dollar"):
        return "deposit"
    if raw_type in ("admin_fee", "correction") and amt_signed > 0:
        return "deposit"
    return "fee_adjustment"


def _iter_time_windows(
    start: datetime,
    end: datetime,
    max_range_days: int,
) -> list[tuple[datetime, datetime]]:
    """Split [start, end] into slices within Exness `history_range_days` (with 1-minute margin)."""
    if end <= start:
        return []
    span = timedelta(days=max(1, max_range_days))
    if max_range_days >= 1 and span > timedelta(minutes=2):
        span -= timedelta(minutes=1)
    windows: list[tuple[datetime, datetime]] = []
    cur = start
    while cur < end:
        nxt = min(end, cur + span)
        windows.append((cur, nxt))
        cur = nxt
    return windows


def _resolve_credentials(
    account_doc: dict[str, Any],
    settings: Settings,
) -> tuple[str, str, str]:
    mode = account_doc.get("credential_mode", "none")
    access_point = str(
        account_doc.get("access_point_url") or settings.exness_access_point_url
    ).rstrip("/")

    if mode == "env_vars":
        if settings.exness_api_key is None or settings.exness_private_key is None:
            raise DomainError(
                "EXNESS_API_KEY and EXNESS_PRIVATE_KEY env secrets are not configured",
                status_code=400,
            )
        return (
            settings.exness_api_key.get_secret_value(),
            settings.exness_private_key.get_secret_value(),
            access_point,
        )

    if mode == "encrypted_db":
        enc_api = account_doc.get("encrypted_api_key")
        enc_priv = account_doc.get("encrypted_private_key")
        if not enc_api or not enc_priv:
            raise DomainError("Exness credentials are missing or revoked", status_code=400)
        box = SecretBox(settings.credentials_encryption_key.get_secret_value())
        return box.decrypt_secret(enc_api), box.decrypt_secret(enc_priv), access_point

    raise DomainError(
        "Exness credentials have not been configured for this account",
        status_code=400,
    )


def _build_exness_client(
    account_doc: dict[str, Any],
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ExnessReadOnlyClient:
    api_key, priv_key, access_point = _resolve_credentials(account_doc, settings)
    resolved_ap = account_doc.get("resolved_access_point_url")
    resolved_ap_str = (
        str(resolved_ap).rstrip("/")
        if isinstance(resolved_ap, str) and resolved_ap.strip()
        else None
    )
    try:
        signer = ExnessRequestSigner(api_key=api_key, private_key_material=priv_key)
    except ValueError as exc:
        raise DomainError(str(exc), status_code=422) from exc
    return ExnessReadOnlyClient(
        access_point_url=access_point,
        signer=signer,
        resolved_access_point_url=resolved_ap_str,
        transport=transport,
    )


def exness_account_status_to_public(doc: dict[str, Any]) -> ExnessAccountStatusPublic:
    mode = doc.get("credential_mode", "none")
    has_creds = (
        mode == "env_vars"
        or (mode == "encrypted_db" and bool(doc.get("encrypted_api_key")))
    )
    return ExnessAccountStatusPublic(
        account_id=str(doc["_id"]),
        account_name=doc["account_name"],
        external_account_id=str(doc.get("external_account_id") or ""),
        access_point_url=str(doc.get("access_point_url") or "https://api.exness-api.com"),
        credential_mode=mode if mode in ("encrypted_db", "env_vars") else "none",
        api_key_masked=doc.get("api_key_masked"),
        has_credentials=has_creds,
        read_only_scope=bool(doc.get("read_only_scope", True)),
        accounting_mode=doc["accounting_mode"],
        account_currency=doc["account_currency"],
        history_max_days=doc.get("history_max_days"),
        last_sync_at=doc.get("last_sync_at"),
        last_sync_status=doc.get("last_sync_status"),
        last_cursor=doc.get("last_cursor"),
        history_coverage_warning=doc.get("history_coverage_warning"),
        reconciliation_warnings=list(doc.get("reconciliation_warnings", [])),
    )


def sync_job_to_public(doc: dict[str, Any]) -> SyncJobPublic:
    return SyncJobPublic(
        id=str(doc["_id"]),
        account_id=str(doc["account_id"]),
        connector=doc["connector"],
        status=doc["status"],
        started_at=doc["started_at"],
        completed_at=doc.get("completed_at"),
        cursor=doc.get("cursor"),
        deals_fetched=int(doc.get("deals_fetched", 0)),
        orders_fetched=int(doc.get("orders_fetched", 0)),
        executions_imported=int(doc.get("executions_imported", 0)),
        cash_imported=int(doc.get("cash_imported", 0)),
        duplicates_skipped=int(doc.get("duplicates_skipped", 0)),
        reconstructed_trades=int(doc.get("reconstructed_trades", 0)),
        unknown_symbols=list(doc.get("unknown_symbols", [])),
        reconciliation_warnings=list(doc.get("reconciliation_warnings", [])),
        errors=list(doc.get("errors", [])),
    )


async def connect_exness_account(
    db: Any,
    settings: Settings,
    *,
    user_id: ObjectId,
    payload: ExnessConnectRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> ExnessAccountStatusPublic:
    if not payload.read_only_confirmed:
        raise DomainError(
            "Confirm read-only API permissions before connecting Exness",
            status_code=422,
        )

    now = datetime.now(UTC)
    enc_api_key: str | None = None
    enc_priv_key: str | None = None
    masked_key: str | None = None

    if payload.credential_mode == "encrypted_db":
        if not payload.api_key or not payload.private_key:
            raise DomainError(
                "api_key and private_key are required for encrypted_db mode",
                status_code=422,
            )
        try:
            ExnessRequestSigner(
                api_key=payload.api_key,
                private_key_material=payload.private_key,
            )
        except ValueError as exc:
            raise DomainError(
                f"Invalid Exness Ed25519 credentials: {exc}",
                status_code=422,
            ) from exc

        box = SecretBox(settings.credentials_encryption_key.get_secret_value())
        enc_api_key = box.encrypt_secret(payload.api_key.strip())
        enc_priv_key = box.encrypt_secret(payload.private_key.strip())
        masked_key = SecretBox.mask_secret(payload.api_key.strip())
    else:
        if settings.exness_api_key is not None:
            masked_key = SecretBox.mask_secret(settings.exness_api_key.get_secret_value())

    if payload.account_id:
        existing = await get_user_account(db, user_id=user_id, account_id=payload.account_id)
        updates: dict[str, Any] = {
            "broker": "exness",
            "external_account_id": payload.external_account_id.strip(),
            "access_point_url": payload.access_point_url,
            "resolved_access_point_url": None,
            "credential_mode": payload.credential_mode,
            "encrypted_api_key": enc_api_key,
            "encrypted_private_key": enc_priv_key,
            "api_key_masked": masked_key,
            "read_only_scope": True,
            "updated_at": now,
        }
        try:
            await db["broker_accounts"].update_one(
                {"_id": existing["_id"], "user_id": user_id},
                {"$set": updates},
            )
        except DuplicateKeyError as exc:
            raise DomainError(
                "Exness external_account_id is already linked",
                status_code=409,
            ) from exc
        updated = await get_user_account(db, user_id=user_id, account_id=payload.account_id)
        acct_oid = existing["_id"]
        doc_result = updated
    else:
        doc: dict[str, Any] = {
            "user_id": user_id,
            "account_name": payload.account_name.strip(),
            "broker": "exness",
            "account_type": "live",
            "account_currency": "USD",
            "timezone": "UTC",
            "starting_balance": to_decimal128("0"),
            "accounting_mode": "hedging",
            "cost_basis_method": "weighted_avg",
            "external_account_id": payload.external_account_id.strip(),
            "access_point_url": payload.access_point_url,
            "credential_mode": payload.credential_mode,
            "encrypted_api_key": enc_api_key,
            "encrypted_private_key": enc_priv_key,
            "api_key_masked": masked_key,
            "read_only_scope": True,
            "status": "active",
            "created_at": now,
            "updated_at": now,
        }
        try:
            res = await db["broker_accounts"].insert_one(doc)
        except DuplicateKeyError as exc:
            raise DomainError(
                "Exness external_account_id is already connected",
                status_code=409,
            ) from exc
        doc["_id"] = res.inserted_id
        acct_oid = res.inserted_id
        doc_result = doc

    await record_audit_event(
        db,
        user_id=user_id,
        action="exness.connected",
        resource_type="broker_account",
        resource_id=str(acct_oid),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={
            "external_account_id": payload.external_account_id.strip(),
            "credential_mode": payload.credential_mode,
        },
    )
    return exness_account_status_to_public(doc_result)


async def revoke_exness_credentials(
    db: Any,
    *,
    user_id: ObjectId,
    account_id: str,
    request_id: str | None,
    ip_hash: str | None,
) -> ExnessAccountStatusPublic:
    acct = await get_user_account(db, user_id=user_id, account_id=account_id)
    await db["broker_accounts"].update_one(
        {"_id": acct["_id"], "user_id": user_id},
        {
            "$set": {
                "credential_mode": "none",
                "encrypted_api_key": None,
                "encrypted_private_key": None,
                "api_key_masked": None,
                "updated_at": datetime.now(UTC),
            }
        },
    )
    updated = await get_user_account(db, user_id=user_id, account_id=account_id)
    await record_audit_event(
        db,
        user_id=user_id,
        action="exness.credentials_revoked",
        resource_type="broker_account",
        resource_id=account_id,
        request_id=request_id,
        ip_hash=ip_hash,
    )
    return exness_account_status_to_public(updated)


async def test_exness_connection(
    db: Any,
    settings: Settings,
    *,
    user_id: ObjectId,
    account_id: str,
    transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
) -> ExnessConnectionTestResponse:
    acct = await get_user_account(db, user_id=user_id, account_id=account_id)
    ext_id = acct.get("external_account_id")
    if not ext_id:
        raise DomainError("Account has no external_account_id configured", status_code=400)

    client = _build_exness_client(
        acct,
        settings,
        transport=transport_factory() if transport_factory else None,
    )
    try:
        info = await client.get_account_details(str(ext_id))
    except ExnessApiError as exc:
        raise DomainError(exc.message, status_code=exc.status_code) from exc

    # Approved Decision #2: Use broker-reported accounting_mode when reported by Exness.
    effective_mode: Literal["hedging", "netting"] = (
        info.reported_accounting_mode or acct.get("accounting_mode") or "hedging"
    )
    account_updates: dict[str, Any] = {
        "account_currency": info.account_currency,
        "history_max_days": info.history_max_days,
        "updated_at": datetime.now(UTC),
    }
    if info.reported_accounting_mode is not None:
        account_updates["accounting_mode"] = info.reported_accounting_mode
    if client.resolved_access_point_url:
        account_updates["resolved_access_point_url"] = client.resolved_access_point_url

    await db["broker_accounts"].update_one(
        {"_id": acct["_id"], "user_id": user_id},
        {"$set": account_updates},
    )

    warnings: list[str] = []
    if info.trade_mode == "trading_disabled":
        warnings.append(
            "Exness reports trade_mode=trading_disabled; history and snapshot sync endpoints "
            "are restricted while trading is disabled on this account."
        )
    if info.history_max_days is not None:
        warnings.append(
            f"API history lookback limit: {info.history_max_days} days; "
            "import older trades via CSV/MT5."
        )

    return ExnessConnectionTestResponse(
        ok=True,
        external_account_id=info.external_account_id,
        account_currency=info.account_currency,
        accounting_mode=effective_mode,
        history_max_days=info.history_max_days,
        max_deals_per_request=info.max_deals_per_request,
        unsupported_markets_note=_UNSUPPORTED_EXNESS_NOTE,
        warnings=warnings,
    )


async def _reconstruct_broker_roundtrips(
    db: Any,
    *,
    user_id: ObjectId,
    account: dict[str, Any],
    instrument: dict[str, Any],
) -> int:
    acct_oid = account["_id"]
    inst_oid = instrument["_id"]

    broker_execs = await db["executions"].find(
        {
            "user_id": user_id,
            "account_id": acct_oid,
            "instrument_id": inst_oid,
            "provenance": "broker",
        }
    ).to_list(length=50000)

    if not broker_execs:
        return 0

    # Exness API history is bounded (e.g. 90 days): skip orphaned hedging close deals whose
    # opening deal predates the history window instead of failing the entire sync.
    if account["accounting_mode"] == "hedging":
        groups_by_pk: dict[str, list[dict[str, Any]]] = {}
        for ex in broker_execs:
            pk = str(ex.get("position_key") or ex["_id"])
            groups_by_pk.setdefault(pk, []).append(ex)
        broker_execs = [
            ex
            for fills in groups_by_pk.values()
            if any(f.get("deal_entry_type", "in") == "in" for f in fills)
            for ex in fills
        ]
        if not broker_execs:
            return 0

    reconstructed = reconstruct_roundtrips(
        broker_execs,
        contract_size=to_decimal(instrument["contract_size"]),
        accounting_mode=account["accounting_mode"],
        cost_basis_method=account["cost_basis_method"],
    )

    existing_broker_rts = await db["positions_roundtrips"].find(
        {
            "user_id": user_id,
            "account_id": acct_oid,
            "instrument_id": inst_oid,
            "provenance": "broker",
        }
    ).to_list(length=10000)

    preserved_by_key: dict[str, dict[str, Any]] = {}
    for old_rt in existing_broker_rts:
        key = (
            f"pk:{old_rt['position_key']}"
            if old_rt.get("position_key")
            else f"nt:{old_rt['direction']}:{old_rt['open_time'].isoformat()}"
        )
        preserved_by_key[key] = old_rt
        await db["positions_roundtrips"].delete_one({"_id": old_rt["_id"], "user_id": user_id})

    now = datetime.now(UTC)
    created_count = 0
    for rt in reconstructed:
        match_key = (
            f"pk:{rt.position_key}"
            if rt.position_key
            else f"nt:{rt.direction}:{rt.open_time.isoformat()}"
        )
        prev = preserved_by_key.get(match_key)
        prev_risk = (
            to_decimal(prev["initial_planned_risk"])
            if prev and prev.get("initial_planned_risk") is not None
            else None
        )
        r_mult = compute_r_multiple(
            net_pnl=rt.net_pnl,
            initial_planned_risk=prev_risk,
            status=rt.status,
        )
        rt_doc: dict[str, Any] = {
            "_id": prev["_id"] if prev else ObjectId(),
            "user_id": user_id,
            "account_id": acct_oid,
            "instrument_id": inst_oid,
            "symbol": instrument["canonical_symbol"],
            "asset_class": instrument["asset_class"],
            "accounting_mode": account["accounting_mode"],
            "cost_basis_method": account["cost_basis_method"],
            "direction": rt.direction,
            "status": rt.status,
            "open_time": rt.open_time,
            "close_time": rt.close_time,
            "hold_duration_seconds": rt.hold_duration_seconds,
            "total_entry_qty": to_decimal128(rt.total_entry_qty),
            "total_exit_qty": to_decimal128(rt.total_exit_qty),
            "remaining_qty": to_decimal128(rt.remaining_qty),
            "avg_entry_price": to_decimal128(rt.avg_entry_price),
            "avg_exit_price": (
                to_decimal128(rt.avg_exit_price) if rt.avg_exit_price is not None else None
            ),
            "planned_stop": prev.get("planned_stop") if prev else None,
            "planned_target": prev.get("planned_target") if prev else None,
            "initial_planned_risk": prev.get("initial_planned_risk") if prev else None,
            "gross_pnl": to_decimal128(rt.gross_pnl),
            "commission": to_decimal128(rt.commission),
            "swap_financing": to_decimal128(rt.swap_financing),
            "other_fees": to_decimal128(rt.other_fees),
            "taxes": to_decimal128(rt.taxes),
            "net_pnl": to_decimal128(rt.net_pnl),
            "broker_reported_pnl": (
                to_decimal128(rt.broker_reported_pnl)
                if rt.broker_reported_pnl is not None
                else None
            ),
            "r_multiple": to_decimal128(r_mult) if r_mult is not None else None,
            "is_breakeven": rt.is_breakeven,
            "currency": account["account_currency"],
            "provenance": "broker",
            "has_user_overrides": bool(prev.get("has_user_overrides", False)) if prev else False,
            "execution_ids": [ObjectId(eid) for eid in rt.execution_ids],
            "position_key": rt.position_key,
            "calculation_version": CALCULATION_VERSION,
            "trade_plan_id": prev.get("trade_plan_id") if prev else None,
            "strategy_id": prev.get("strategy_id") if prev else None,
            "strategy_version": prev.get("strategy_version") if prev else None,
            "setup": prev.get("setup", "") if prev else "",
            "timeframe": prev.get("timeframe", "") if prev else "",
            "notes": prev.get("notes", "") if prev else "",
            "tags": prev.get("tags", []) if prev else [],
            "checklist_responses": prev.get("checklist_responses", []) if prev else [],
            "psychology": prev.get("psychology") if prev else PsychologyReport().model_dump(),
            "post_trade_review": (
                prev.get("post_trade_review") if prev else PostTradeReview().model_dump()
            ),
            "in_trade_comments": prev.get("in_trade_comments", []) if prev else [],
            "screenshot_count": int(prev.get("screenshot_count", 0)) if prev else 0,
            "created_at": prev["created_at"] if prev else now,
            "updated_at": now,
        }
        await db["positions_roundtrips"].insert_one(rt_doc)
        created_count += 1
    return created_count


async def sync_exness_account(
    db: Any,
    settings: Settings,
    *,
    user_id: ObjectId,
    account_id: str,
    request_id: str | None = None,
    ip_hash: str | None = None,
    transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
) -> SyncJobPublic:
    acct = await get_user_account(db, user_id=user_id, account_id=account_id)
    ext_id = acct.get("external_account_id")
    if not ext_id:
        raise DomainError("Account has no external_account_id configured", status_code=400)

    now = datetime.now(UTC)
    lock_until = acct.get("sync_lock_until")
    if lock_until is not None:
        if lock_until.tzinfo is None:
            lock_until = lock_until.replace(tzinfo=UTC)
        if lock_until > now:
            raise DomainError("A sync job is already running for this account", status_code=409)

    await db["broker_accounts"].update_one(
        {"_id": acct["_id"], "user_id": user_id},
        {"$set": {"sync_lock_until": now + timedelta(minutes=5)}},
    )

    job_oid = ObjectId()
    job_doc: dict[str, Any] = {
        "_id": job_oid,
        "user_id": user_id,
        "account_id": acct["_id"],
        "connector": "exness",
        "status": "running",
        "started_at": now,
        "completed_at": None,
        "cursor": acct.get("last_cursor"),
        "deals_fetched": 0,
        "orders_fetched": 0,
        "executions_imported": 0,
        "cash_imported": 0,
        "duplicates_skipped": 0,
        "reconstructed_trades": 0,
        "unknown_symbols": [],
        "reconciliation_warnings": [],
        "errors": [],
    }
    await db["sync_jobs"].insert_one(job_doc)

    try:
        client = _build_exness_client(
            acct,
            settings,
            transport=transport_factory() if transport_factory else None,
        )
        info = await client.get_account_details(str(ext_id))
        account_updates: dict[str, Any] = {
            "account_currency": info.account_currency,
            "history_max_days": info.history_max_days,
        }
        if info.reported_accounting_mode is not None:
            account_updates["accounting_mode"] = info.reported_accounting_mode
            acct["accounting_mode"] = info.reported_accounting_mode
        if client.resolved_access_point_url:
            account_updates["resolved_access_point_url"] = client.resolved_access_point_url
        await db["broker_accounts"].update_one(
            {"_id": acct["_id"], "user_id": user_id},
            {"$set": account_updates},
        )
        acct["account_currency"] = info.account_currency

        history_days = info.history_max_days or 90
        range_days = info.history_range_days or 30
        from_bound = now - timedelta(days=history_days) + timedelta(minutes=2)
        if from_bound >= now:
            from_bound = now - timedelta(seconds=60)
        last_sync = acct.get("last_sync_at")
        if last_sync is not None:
            if last_sync.tzinfo is None:
                last_sync = last_sync.replace(tzinfo=UTC)
            from_time = max(from_bound, last_sync - timedelta(minutes=5))
            if from_time >= now:
                from_time = max(from_bound, now - timedelta(seconds=60))
            history_warning: str | None = None
        else:
            from_time = from_bound
            history_warning = (
                f"Initial Exness sync bounded to last {history_days} days per API limit; "
                "use CSV/MT5 import for older trades."
            )

        symbol_lookup = await _load_symbol_lookup(db, user_id=user_id)
        saved_cursor: str | None = acct.get("last_cursor")
        next_cursor_to_persist: str | None = None
        deals_fetched = 0
        executions_imported = 0
        cash_imported = 0
        duplicates_skipped = 0
        unknown_symbols_set: set[str] = set()
        affected_instruments: dict[ObjectId, dict[str, Any]] = {}

        # 1. Incremental Deals History (split by history_range_days; cursor never mixed w/ from/to)
        deal_windows = _iter_time_windows(from_time, now, range_days)
        win_queue: list[tuple[datetime | None, datetime | None, str | None]] = (
            [(None, None, saved_cursor)]
            if saved_cursor
            else [(w_start, w_end, None) for w_start, w_end in deal_windows]
        )
        pages_used = 0
        max_deal_pages = 50
        win_idx = 0
        while win_idx < len(win_queue) and pages_used < max_deal_pages:
            win_start, win_end, cur = win_queue[win_idx]
            while pages_used < max_deal_pages:
                pages_used += 1
                try:
                    page_res = await client.get_deals_history(
                        str(ext_id),
                        cursor=cur,
                        from_time=win_start if cur is None else None,
                        to_time=win_end if cur is None else None,
                        limit=info.max_deals_per_request,
                    )
                except ExnessApiError as exc:
                    if cur is not None and exc.api_error_message == "REQUEST_INVALID_CURSOR":
                        # Expired cursor: fall back to windowed incremental sync
                        next_cursor_to_persist = None
                        win_queue = [(w_s, w_e, None) for w_s, w_e in deal_windows]
                        win_idx = -1
                        break
                    raise

                if not page_res.items:
                    if page_res.has_more and page_res.next_cursor:
                        next_cursor_to_persist = page_res.next_cursor
                    else:
                        next_cursor_to_persist = None
                    break

                for raw_item in page_res.items:
                    deal, outer_event_time = _unwrap_history_item(raw_item, "deal")
                    deals_fetched += 1
                    deal_id = str(deal.get("deal_id") or deal.get("id") or "")
                    if not deal_id:
                        continue
                    ev_time = parse_datetime_cell(
                        deal.get("create_time")
                        or deal.get("time")
                        or outer_event_time
                        or deal.get("event_time")
                        or deal.get("executed_at"),
                        "UTC",
                    )
                    source_id = f"exness_deal:{deal_id}"
                    raw_payload = json.dumps(raw_item, sort_keys=True, default=str)
                    try:
                        await db["raw_broker_events"].insert_one(
                            {
                                "user_id": user_id,
                                "account_id": acct["_id"],
                                "source_id": source_id,
                                "source_type": "exness_deal",
                                "event_time": ev_time,
                                "payload_hash": hashlib.sha256(
                                    raw_payload.encode("utf-8")
                                ).hexdigest(),
                                "raw_payload": raw_item,
                                "created_at": datetime.now(UTC),
                            }
                        )
                    except DuplicateKeyError:
                        duplicates_skipped += 1
                        continue

                    raw_type = str(deal.get("type") or deal.get("side") or "").strip().lower()
                    if raw_type in _CASH_DEAL_TYPES:
                        amt_signed = (
                            _extract_profit_amount(deal.get("profit"), deal.get("amount"))
                            or Decimal("0")
                        )
                        if amt_signed == 0:
                            continue
                        movement_type = _resolve_cash_movement_type(raw_type, amt_signed)
                        await db["cash_movements"].insert_one(
                            {
                                "user_id": user_id,
                                "account_id": acct["_id"],
                                "movement_type": movement_type,
                                "amount": to_decimal128(abs(amt_signed)),
                                "currency": info.account_currency,
                                "event_time": ev_time,
                                "provenance": "broker",
                                "external_deal_id": deal_id,
                                "source_fingerprint": f"exness_cash:{acct['_id']}:{deal_id}",
                                "notes": str(deal.get("comment") or f"Exness {raw_type}"),
                                "created_at": datetime.now(UTC),
                            }
                        )
                        cash_imported += 1
                        continue

                    raw_dir = str(deal.get("direction") or deal.get("side") or "").strip().lower()
                    if raw_type in ("buy", "sell"):
                        exec_side: str = raw_type
                    elif (raw_type in ("open", "close") or not raw_type) and raw_dir in (
                        "buy",
                        "sell",
                    ):
                        exec_side = raw_dir
                    else:
                        continue

                    sym_raw = str(
                        deal.get("instrument") or deal.get("symbol") or ""
                    ).strip().upper()
                    if not sym_raw or sym_raw not in symbol_lookup:
                        if sym_raw:
                            unknown_symbols_set.add(sym_raw)
                        continue

                    inst = symbol_lookup[sym_raw]
                    affected_instruments[inst["_id"]] = inst
                    qty = to_decimal(str(deal.get("volume") or deal.get("qty") or "0"))
                    price = to_decimal(str(deal.get("price") or "0"))
                    if qty <= 0:
                        continue

                    # Exness/MT5 reports commission and swap as negative cash impacts when charged.
                    comm = -to_decimal(str(deal.get("commission") or "0"))
                    swap = -to_decimal(str(deal.get("swap") or "0"))
                    other = -to_decimal(str(deal.get("fee") or "0"))
                    broker_pnl = _extract_profit_amount(deal.get("profit"))

                    if raw_type == "open":
                        entry_type: Literal["in", "out", "inout", "out_by"] = "in"
                    elif raw_type == "close":
                        entry_type = "out"
                    else:
                        entry_raw = str(
                            deal.get("entry") or deal.get("deal_entry_type") or "in"
                        ).lower()
                        entry_type = (
                            "out"
                            if "out" in entry_raw and "in" not in entry_raw
                            else ("inout" if "inout" in entry_raw else "in")
                        )

                    pos_id = deal.get("position_id") or deal.get("position")
                    pos_key = f"exness:{pos_id}" if pos_id else None
                    order_id = str(deal.get("order_id") or deal.get("order") or "") or None

                    exec_doc: dict[str, Any] = {
                        "_id": ObjectId(),
                        "user_id": user_id,
                        "account_id": acct["_id"],
                        "instrument_id": inst["_id"],
                        "symbol": inst["canonical_symbol"],
                        "side": exec_side,
                        "deal_entry_type": entry_type,
                        "qty": to_decimal128(qty),
                        "price": to_decimal128(price),
                        "commission": to_decimal128(comm),
                        "swap": to_decimal128(swap),
                        "other_fees": to_decimal128(other),
                        "taxes": to_decimal128("0"),
                        "broker_reported_pnl": (
                            to_decimal128(broker_pnl) if broker_pnl is not None else None
                        ),
                        "currency": info.account_currency,
                        "event_time": ev_time,
                        "provenance": "broker",
                        "external_deal_id": deal_id,
                        "external_order_id": order_id,
                        "position_key": pos_key,
                        "note": str(deal.get("comment") or ""),
                        "created_at": datetime.now(UTC),
                    }
                    try:
                        await db["executions"].insert_one(exec_doc)
                        executions_imported += 1
                    except DuplicateKeyError:
                        duplicates_skipped += 1

                if not page_res.has_more or not page_res.next_cursor:
                    next_cursor_to_persist = None
                    break
                cur = page_res.next_cursor
                if pages_used >= max_deal_pages:
                    next_cursor_to_persist = cur
            win_idx += 1

        # 2. Fetch Historical Orders separately (never mixed into executions)
        orders_fetched = 0
        ord_pages_used = 0
        max_order_pages = 25
        for ord_win_start, ord_win_end in deal_windows:
            ord_cursor: str | None = None
            while ord_pages_used < max_order_pages:
                ord_pages_used += 1
                ord_res = await client.get_orders_history(
                    str(ext_id),
                    cursor=ord_cursor,
                    from_time=ord_win_start if ord_cursor is None else None,
                    to_time=ord_win_end if ord_cursor is None else None,
                    limit=200,
                )
                if not ord_res.items:
                    break
                for raw_order in ord_res.items:
                    order, _outer_ord_time = _unwrap_history_item(raw_order, "order")
                    orders_fetched += 1
                    ext_ord_id = str(order.get("order_id") or order.get("id") or "")
                    if not ext_ord_id:
                        continue
                    existing_ord = await db["orders"].find_one(
                        {
                            "user_id": user_id,
                            "account_id": acct["_id"],
                            "external_order_id": ext_ord_id,
                        }
                    )
                    if existing_ord is None:
                        with contextlib.suppress(DuplicateKeyError):
                            await db["orders"].insert_one(
                                {
                                    "user_id": user_id,
                                    "account_id": acct["_id"],
                                    "external_order_id": ext_ord_id,
                                    "symbol": str(
                                        order.get("instrument") or order.get("symbol") or ""
                                    ).upper(),
                                    "side": str(
                                        order.get("direction")
                                        or order.get("type")
                                        or order.get("side")
                                        or ""
                                    ).lower(),
                                    "order_type": str(order.get("order_type") or "market"),
                                    "state": str(order.get("state") or "closed"),
                                    "requested_qty": to_decimal128(
                                        str(order.get("volume") or order.get("qty") or "0")
                                    ),
                                    "created_at": datetime.now(UTC),
                                }
                            )
                if not ord_res.has_more or not ord_res.next_cursor:
                    break
                ord_cursor = ord_res.next_cursor
            if ord_pages_used >= max_order_pages:
                break

        # 3. Reconstruct round trips per affected instrument
        reconstructed_trades = 0
        for inst in affected_instruments.values():
            reconstructed_trades += await _reconstruct_broker_roundtrips(
                db,
                user_id=user_id,
                account=acct,
                instrument=inst,
            )

        # 4. Snapshot reconciliation against open positions
        reconciliation_warnings: list[str] = []
        if unknown_symbols_set:
            reconciliation_warnings.append(
                f"Skipped unsupported/unknown symbols: {', '.join(sorted(unknown_symbols_set))}"
            )
        try:
            snapshot = await client.get_trading_snapshot(str(ext_id))
        except ExnessApiError as exc:
            if info.trade_mode == "trading_disabled" or exc.api_error_message == "ACCOUNT_DISABLED":
                snapshot = {}
                reconciliation_warnings.append(
                    "Live trading snapshot skipped because Exness account trade_mode "
                    "is trading_disabled."
                )
            else:
                raise
        snap_positions = list(snapshot.get("positions") or [])
        open_rts = await db["positions_roundtrips"].find(
            {
                "user_id": user_id,
                "account_id": acct["_id"],
                "provenance": "broker",
                "status": "open",
            }
        ).to_list(length=500)

        snap_qty_by_sym: dict[str, Decimal] = {}
        for sp in snap_positions:
            sym = str(sp.get("instrument") or sp.get("symbol") or "").upper()
            q = to_decimal(str(sp.get("volume") or sp.get("qty") or "0"))
            snap_qty_by_sym[sym] = snap_qty_by_sym.get(sym, Decimal("0")) + q

        recon_qty_by_sym: dict[str, Decimal] = {}
        for rt in open_rts:
            sym = str(rt["symbol"]).upper()
            q = to_decimal(rt["remaining_qty"])
            recon_qty_by_sym[sym] = recon_qty_by_sym.get(sym, Decimal("0")) + q

        for sym in sorted(set(snap_qty_by_sym.keys()) | set(recon_qty_by_sym.keys())):
            s_q = snap_qty_by_sym.get(sym, Decimal("0"))
            r_q = recon_qty_by_sym.get(sym, Decimal("0"))
            if s_q != r_q:
                reconciliation_warnings.append(
                    f"Open position mismatch for {sym}: broker snapshot={decimal_to_str(s_q)} "
                    f"vs reconstructed={decimal_to_str(r_q)}"
                )

        completed_at = datetime.now(UTC)
        await db["sync_jobs"].update_one(
            {"_id": job_oid},
            {
                "$set": {
                    "status": "succeeded",
                    "completed_at": completed_at,
                    "cursor": next_cursor_to_persist,
                    "deals_fetched": deals_fetched,
                    "orders_fetched": orders_fetched,
                    "executions_imported": executions_imported,
                    "cash_imported": cash_imported,
                    "duplicates_skipped": duplicates_skipped,
                    "reconstructed_trades": reconstructed_trades,
                    "unknown_symbols": sorted(unknown_symbols_set),
                    "reconciliation_warnings": reconciliation_warnings,
                }
            },
        )
        await db["broker_accounts"].update_one(
            {"_id": acct["_id"], "user_id": user_id},
            {
                "$set": {
                    "last_sync_at": completed_at,
                    "last_sync_status": "succeeded",
                    "last_cursor": next_cursor_to_persist,
                    "history_coverage_warning": history_warning,
                    "reconciliation_warnings": reconciliation_warnings,
                    "updated_at": completed_at,
                }
            },
        )
        await record_audit_event(
            db,
            user_id=user_id,
            action="exness.sync_completed",
            resource_type="broker_account",
            resource_id=account_id,
            request_id=request_id,
            ip_hash=ip_hash,
            metadata={
                "executions_imported": executions_imported,
                "cash_imported": cash_imported,
                "duplicates_skipped": duplicates_skipped,
                "reconstructed_trades": reconstructed_trades,
            },
        )
    except ExnessApiError as exc:
        fail_status = "rate_limited" if exc.rate_limited else "failed"
        await db["sync_jobs"].update_one(
            {"_id": job_oid},
            {
                "$set": {
                    "status": fail_status,
                    "completed_at": datetime.now(UTC),
                    "errors": [exc.message],
                }
            },
        )
        await db["broker_accounts"].update_one(
            {"_id": acct["_id"], "user_id": user_id},
            {"$set": {"last_sync_status": fail_status, "updated_at": datetime.now(UTC)}},
        )
        raise DomainError(exc.message, status_code=exc.status_code) from exc
    except DomainError:
        await db["sync_jobs"].update_one(
            {"_id": job_oid},
            {"$set": {"status": "failed", "completed_at": datetime.now(UTC)}},
        )
        raise
    finally:
        await db["broker_accounts"].update_one(
            {"_id": acct["_id"], "user_id": user_id},
            {"$set": {"sync_lock_until": None}},
        )

    final_job = await db["sync_jobs"].find_one({"_id": job_oid})
    if final_job is None:
        raise DomainError("Sync job record missing", status_code=500)
    return sync_job_to_public(final_job)


async def get_exness_sync_health(
    db: Any,
    *,
    user_id: ObjectId,
    account_id: str,
) -> ExnessSyncHealthResponse:
    acct = await get_user_account(db, user_id=user_id, account_id=account_id)
    jobs = (
        await db["sync_jobs"]
        .find({"user_id": user_id, "account_id": acct["_id"]})
        .sort("started_at", -1)
        .limit(20)
        .to_list(length=20)
    )
    return ExnessSyncHealthResponse(
        account=exness_account_status_to_public(acct),
        recent_jobs=[sync_job_to_public(j) for j in jobs],
    )


async def get_data_quality_dashboard(
    db: Any,
    *,
    user_id: ObjectId,
) -> DataQualityDashboardResponse:
    """Compute Blueprint Section 13.3 Data Quality Dashboard indicators."""
    trades = await db["positions_roundtrips"].find({"user_id": user_id}).to_list(length=50000)
    total = len(trades)

    if total == 0:
        complete_fees_pct = "0"
        broker_linked_pct = "0"
        unclassified = 0
    else:
        broker_linked = sum(1 for t in trades if t.get("provenance") == "broker")
        has_fees_info = sum(
            1
            for t in trades
            if (
                to_decimal(t.get("commission", "0")) != 0
                or to_decimal(t.get("swap_financing", "0")) != 0
                or to_decimal(t.get("other_fees", "0")) != 0
                or t.get("provenance") == "broker"
            )
        )
        unclassified = sum(
            1
            for t in trades
            if not t.get("strategy_id") and not str(t.get("setup") or "").strip()
        )
        complete_fees_pct = decimal_to_str(
            (Decimal(has_fees_info) * Decimal("100") / Decimal(total)).quantize(Decimal("0.1"))
        )
        broker_linked_pct = decimal_to_str(
            (Decimal(broker_linked) * Decimal("100") / Decimal(total)).quantize(Decimal("0.1"))
        )

    accounts = await db["broker_accounts"].find({"user_id": user_id}).to_list(length=500)
    unknown_tz = 0
    for acct in accounts:
        tz = acct.get("timezone")
        try:
            if not tz:
                unknown_tz += 1
            else:
                ZoneInfo(tz)
        except Exception:
            unknown_tz += 1

    batches = await db["import_batches"].find({"user_id": user_id}).to_list(length=1000)
    sync_jobs = await db["sync_jobs"].find({"user_id": user_id}).to_list(length=1000)

    unresolved: set[str] = set()
    dup_prevented = 0
    for b in batches:
        dup_prevented += int(b.get("skipped_duplicate_count", 0))
        unresolved.update(b.get("unknown_symbols", []))
    sync_failures = 0
    for j in sync_jobs:
        dup_prevented += int(j.get("duplicates_skipped", 0))
        unresolved.update(j.get("unknown_symbols", []))
        if j.get("status") in ("failed", "rate_limited"):
            sync_failures += 1

    return DataQualityDashboardResponse(
        total_trades=total,
        complete_fees_pct=complete_fees_pct,
        broker_linked_pct=broker_linked_pct,
        unresolved_symbols=sorted(unresolved),
        unknown_timezone_accounts=unknown_tz,
        duplicate_events_prevented=dup_prevented,
        unclassified_trades=unclassified,
        sync_failures_count=sync_failures,
    )
