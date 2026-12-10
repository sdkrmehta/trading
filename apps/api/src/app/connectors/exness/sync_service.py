from __future__ import annotations

import contextlib
import hashlib
import json
from collections.abc import Callable, Mapping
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
from app.services.account_service import DomainError, get_user_account
from app.services.audit_service import record_audit_event
from app.services.import_parser import parse_datetime_cell
from app.services.import_service import _load_symbol_lookup, resolve_symbol_from_lookup
from app.services.trade_service import (
    build_reconstructed_roundtrip_doc,
    cleanup_removed_trade_references,
    effective_contract_size_for_account,
    reconstruct_for_instrument,
    refresh_strategy_groups_for_trades,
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
    "commission_daily": "fee_adjustment",
    "commission_monthly": "fee_adjustment",
    "commission_agent_daily": "fee_adjustment",
    "commission_agent_monthly": "fee_adjustment",
    "swap_fee": "fee_adjustment",
    "admin_fee": "fee_adjustment",
    "null_compensation": "deposit",
    "exness_dollar": "deposit",
    "bonus": "deposit",
    "rebate": "deposit",
    "transfer": "deposit",
    "internal_transfer": "deposit",
    "cash_in": "deposit",
    "cash_out": "withdrawal",
}

_UNSUPPORTED_EXNESS_NOTE = (
    "Exness Trading API excludes stocks and indices for trading/market data; "
    "use CSV import for non-supported symbols."
)

_EXNESS_SIDE_ALIASES: dict[str, Literal["buy", "sell"]] = {
    "buy": "buy",
    "long": "buy",
    "bid": "buy",
    "0": "buy",
    "sell": "sell",
    "short": "sell",
    "ask": "sell",
    "1": "sell",
}
_EXNESS_ENTRY_ALIASES: dict[str, Literal["in", "out", "inout", "out_by"]] = {
    "in": "in",
    "open": "in",
    "entry": "in",
    "0": "in",
    "out": "out",
    "close": "out",
    "exit": "out",
    "close_by": "out_by",
    "out_by": "out_by",
    "outby": "out_by",
    "inout": "inout",
    "in_out": "inout",
    "reverse": "inout",
}
_ALLOWED_TRADE_TYPES: frozenset[str] = frozenset(
    {
        "",
        "buy",
        "sell",
        "long",
        "short",
        "0",
        "1",
        "open",
        "close",
        "in",
        "out",
        "inout",
        "out_by",
        "close_by",
        "trade",
        "market",
        "limit",
        "stop",
        "sl",
        "tp",
        "stop_out",
    }
)


def _unwrap_history_item(raw_item: dict[str, Any], inner_key: str) -> tuple[dict[str, Any], Any]:
    """Extract nested `{event_time, <inner_key>}` OpenAPI item or return legacy flat dict."""
    inner = raw_item.get(inner_key)
    if isinstance(inner, dict):
        return inner, raw_item.get("event_time")
    return raw_item, raw_item.get("event_time")


def _normalize_exness_token(raw: Any) -> str:
    token = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    for prefix in (
        "deal_type_",
        "deal_entry_",
        "deal_direction_",
        "order_type_",
        "deal_",
    ):
        if token.startswith(prefix):
            token = token[len(prefix) :]
    return token


def _extract_decimal_amount(
    raw_val: Any,
    fallback: Any = None,
    *,
    default: Decimal | None = None,
) -> Decimal | None:
    """Parse Exness scalar numeric/string or `{amount, currency}` dict into exact Decimal."""
    for candidate in (raw_val, fallback):
        if candidate is None or candidate == "":
            continue
        if isinstance(candidate, dict):
            nested = (
                candidate.get("amount")
                if candidate.get("amount") is not None
                else candidate.get("value")
            )
            if nested is not None and nested != "":
                return to_decimal(str(nested))
            continue
        return to_decimal(str(candidate))
    return default


def _extract_profit_amount(raw_profit: Any, fallback: Any = None) -> Decimal | None:
    """Parse Exness `ProfitAmount` (`{amount, currency}`) or bare numeric value."""
    return _extract_decimal_amount(raw_profit, fallback, default=None)


def _parse_deal_side_and_entry(
    deal: Mapping[str, Any],
) -> tuple[Literal["buy", "sell"] | None, Literal["in", "out", "inout", "out_by"]]:
    raw_type = _normalize_exness_token(
        deal.get("type") or deal.get("deal_type") or deal.get("operation_type") or deal.get("side")
    )
    if raw_type not in _ALLOWED_TRADE_TYPES:
        return None, "in"

    raw_side = _normalize_exness_token(deal.get("side"))
    raw_dir = _normalize_exness_token(deal.get("direction"))
    raw_entry = _normalize_exness_token(deal.get("entry") or deal.get("deal_entry_type"))

    exec_side = (
        _EXNESS_SIDE_ALIASES.get(raw_side)
        or _EXNESS_SIDE_ALIASES.get(raw_type)
        or _EXNESS_SIDE_ALIASES.get(raw_dir)
    )
    if exec_side is None:
        return None, "in"

    entry_type: Literal["in", "out", "inout", "out_by"] = (
        _EXNESS_ENTRY_ALIASES.get(raw_entry)
        or _EXNESS_ENTRY_ALIASES.get(raw_dir)
        or _EXNESS_ENTRY_ALIASES.get(raw_type)
        or "in"
    )
    return exec_side, entry_type


def _resolve_cash_movement_type(
    raw_type: str,
    amt_signed: Decimal,
) -> Literal["deposit", "withdrawal", "dividend", "fee_adjustment", "interest"]:
    """Map Exness cash deal type and sign to a ledger CashMovementType preserving sign."""
    if raw_type in (
        "balance",
        "deposit",
        "withdrawal",
        "cash_in",
        "cash_out",
        "transfer",
        "internal_transfer",
    ):
        if raw_type in ("withdrawal", "cash_out") or amt_signed < 0:
            return "withdrawal"
        return "deposit"
    if amt_signed < 0:
        return "fee_adjustment"
    if raw_type == "dividend":
        return "dividend"
    if raw_type in ("interest", "swap_fee"):
        return "interest"
    if raw_type in ("credit", "null_compensation", "exness_dollar", "bonus", "rebate"):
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


def exness_account_status_to_public(
    doc: dict[str, Any],
    settings: Settings | None = None,
) -> ExnessAccountStatusPublic:
    mode = doc.get("credential_mode", "none")
    api_key_masked = doc.get("api_key_masked")
    if mode == "env_vars":
        if settings is not None:
            has_creds = bool(
                settings.exness_api_key is not None
                and settings.exness_api_key.get_secret_value().strip()
                and settings.exness_private_key is not None
                and settings.exness_private_key.get_secret_value().strip()
            )
            api_key_masked = (
                f"env:{SecretBox.mask_secret(settings.exness_api_key.get_secret_value().strip())}"
                if settings.exness_api_key is not None
                and settings.exness_api_key.get_secret_value().strip()
                else None
            )
        else:
            has_creds = True
    else:
        has_creds = mode == "encrypted_db" and bool(doc.get("encrypted_api_key"))

    return ExnessAccountStatusPublic(
        account_id=str(doc["_id"]),
        account_name=doc["account_name"],
        external_account_id=str(doc.get("external_account_id") or ""),
        access_point_url=str(doc.get("access_point_url") or "https://api.exness-api.com"),
        credential_mode=mode if mode in ("encrypted_db", "env_vars") else "none",
        api_key_masked=api_key_masked,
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
        if (
            settings.exness_api_key is None
            or not settings.exness_api_key.get_secret_value().strip()
            or settings.exness_private_key is None
            or not settings.exness_private_key.get_secret_value().strip()
        ):
            raise DomainError(
                "EXNESS_API_KEY and EXNESS_PRIVATE_KEY env secrets are not configured "
                "on the server",
                status_code=400,
            )
        env_api = settings.exness_api_key.get_secret_value().strip()
        env_priv = settings.exness_private_key.get_secret_value().strip()
        try:
            ExnessRequestSigner(api_key=env_api, private_key_material=env_priv)
        except ValueError as exc:
            raise DomainError(
                f"Invalid server EXNESS_API_KEY / EXNESS_PRIVATE_KEY credentials: {exc}",
                status_code=422,
            ) from exc
        masked_key = f"env:{SecretBox.mask_secret(env_api)}"

    ext_id = payload.external_account_id.strip()
    existing: dict[str, Any] | None = None
    if payload.account_id:
        existing = await get_user_account(db, user_id=user_id, account_id=payload.account_id)
    else:
        existing = await db["broker_accounts"].find_one(
            {
                "user_id": user_id,
                "broker": "exness",
                "external_account_id": ext_id,
            }
        )

    if existing is not None:
        target_account_id = str(existing["_id"])
        updates: dict[str, Any] = {
            "broker": "exness",
            "account_name": payload.account_name.strip() or existing["account_name"],
            "external_account_id": ext_id,
            "access_point_url": payload.access_point_url,
            "resolved_access_point_url": None,
            "credential_mode": payload.credential_mode,
            "encrypted_api_key": enc_api_key,
            "encrypted_private_key": enc_priv_key,
            "api_key_masked": masked_key,
            "read_only_scope": True,
            "last_cursor": None,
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
        updated = await get_user_account(db, user_id=user_id, account_id=target_account_id)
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
            "external_account_id": ext_id,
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
            "external_account_id": ext_id,
            "credential_mode": payload.credential_mode,
        },
    )
    return exness_account_status_to_public(doc_result, settings=settings)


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

    # Exness API history is bounded (e.g. 90 days): skip orphaned hedging close deals whose
    # opening deal predates the history window instead of failing the entire sync.
    if broker_execs and account["accounting_mode"] == "hedging":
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

    existing_broker_rts = await db["positions_roundtrips"].find(
        {
            "user_id": user_id,
            "account_id": acct_oid,
            "instrument_id": inst_oid,
            "provenance": "broker",
        }
    ).to_list(length=10000)

    preserved_by_key: dict[str, dict[str, Any]] = {}
    old_ids: list[ObjectId] = []
    for old_rt in existing_broker_rts:
        old_ids.append(old_rt["_id"])
        key = (
            f"pk:{old_rt['position_key']}"
            if old_rt.get("position_key")
            else f"nt:{old_rt['direction']}:{old_rt['open_time'].isoformat()}"
        )
        preserved_by_key[key] = old_rt
        await db["positions_roundtrips"].delete_one({"_id": old_rt["_id"], "user_id": user_id})

    now = datetime.now(UTC)
    if not broker_execs:
        if old_ids:
            await cleanup_removed_trade_references(db, user_id=user_id, trade_ids=old_ids, now=now)
        return 0

    contract_size = effective_contract_size_for_account(instrument, account)
    reconstructed, q_rate = await reconstruct_for_instrument(
        db,
        user_id=user_id,
        account=account,
        instrument=instrument,
        executions=broker_execs,
    )

    created_count = 0
    touched_ids: list[ObjectId] = []
    for rt in reconstructed:
        match_key = (
            f"pk:{rt.position_key}"
            if rt.position_key
            else f"nt:{rt.direction}:{rt.open_time.isoformat()}"
        )
        prev = preserved_by_key.get(match_key)
        rt_doc = build_reconstructed_roundtrip_doc(
            user_id=user_id,
            account=account,
            instrument=instrument,
            contract_size=contract_size,
            rt=rt,
            provenance="broker",
            prev=prev,
            now=now,
            quote_to_account_rate=q_rate,
        )
        await db["positions_roundtrips"].insert_one(rt_doc)
        touched_ids.append(rt_doc["_id"])
        created_count += 1
    surviving_ids = set(touched_ids)
    removed_ids = [oid for oid in old_ids if oid not in surviving_ids]
    if removed_ids:
        await cleanup_removed_trade_references(db, user_id=user_id, trade_ids=removed_ids, now=now)
    await refresh_strategy_groups_for_trades(
        db, user_id=user_id, trade_ids=touched_ids, now=now
    )
    return created_count


async def _ensure_raw_broker_event(
    db: Any,
    *,
    user_id: ObjectId,
    account_id: ObjectId,
    source_id: str,
    event_time: datetime,
    raw_item: dict[str, Any],
) -> None:
    """Persist or refresh raw broker event without blocking re-ingestion of unmaterialized deals."""
    raw_payload = json.dumps(raw_item, sort_keys=True, default=str)
    payload_hash = hashlib.sha256(raw_payload.encode("utf-8")).hexdigest()
    try:
        await db["raw_broker_events"].insert_one(
            {
                "user_id": user_id,
                "account_id": account_id,
                "source_id": source_id,
                "source_type": "exness_deal",
                "event_time": event_time,
                "payload_hash": payload_hash,
                "raw_payload": raw_item,
                "created_at": datetime.now(UTC),
            }
        )
    except DuplicateKeyError:
        await db["raw_broker_events"].update_one(
            {
                "user_id": user_id,
                "account_id": account_id,
                "source_id": source_id,
            },
            {
                "$set": {
                    "event_time": event_time,
                    "payload_hash": payload_hash,
                    "raw_payload": raw_item,
                }
            },
        )


def _exec_needs_repair(existing: Mapping[str, Any], candidate: Mapping[str, Any]) -> bool:
    """Detect if a previously ingested execution has stale/mis-parsed fields."""
    if existing.get("instrument_id") != candidate.get("instrument_id"):
        return True
    for str_field in ("symbol", "side", "deal_entry_type", "currency", "position_key"):
        if existing.get(str_field) != candidate.get(str_field):
            return True
    for dec_field in ("qty", "price", "commission", "swap", "other_fees", "broker_reported_pnl"):
        old_val = existing.get(dec_field)
        new_val = candidate.get(dec_field)
        if (old_val is None) != (new_val is None):
            return True
        if (
            old_val is not None
            and new_val is not None
            and to_decimal(old_val) != to_decimal(new_val)
        ):
            return True
    return False


async def _ingest_exness_deal_record(
    db: Any,
    *,
    user_id: ObjectId,
    acct: Mapping[str, Any],
    account_currency: str,
    raw_item: dict[str, Any],
    symbol_lookup: Mapping[str, dict[str, Any]],
    existing_exec_by_deal: dict[str, dict[str, Any]],
    existing_cash_deal_ids: set[str],
    affected_instruments: dict[ObjectId, dict[str, Any]],
    unknown_symbols_set: set[str],
    allow_repair: bool,
    count_duplicate: bool,
) -> tuple[int, int, int]:
    """Normalize and materialize one Exness deal into cash_movements or executions.

    Returns `(executions_imported_delta, cash_imported_delta, duplicates_skipped_delta)`.
    """
    deal, outer_event_time = _unwrap_history_item(raw_item, "deal")
    deal_id = str(deal.get("deal_id") or deal.get("id") or deal.get("ticket") or "").strip()
    if not deal_id:
        return 0, 0, 0

    raw_ts = (
        deal.get("create_time")
        or deal.get("time")
        or deal.get("event_time")
        or outer_event_time
        or deal.get("executed_at")
        or deal.get("update_time")
    )
    ev_time = parse_datetime_cell(raw_ts, "UTC")
    source_id = f"exness_deal:{deal_id}"
    await _ensure_raw_broker_event(
        db,
        user_id=user_id,
        account_id=acct["_id"],
        source_id=source_id,
        event_time=ev_time,
        raw_item=raw_item,
    )

    raw_type = _normalize_exness_token(
        deal.get("type") or deal.get("deal_type") or deal.get("operation_type") or deal.get("side")
    )
    if raw_type in _CASH_DEAL_TYPES:
        amt_signed = (
            _extract_decimal_amount(
                deal.get("profit"),
                deal.get("amount") if deal.get("amount") is not None else deal.get("value"),
                default=Decimal("0"),
            )
            or Decimal("0")
        )
        if amt_signed == 0:
            return 0, 0, 0
        if deal_id in existing_cash_deal_ids:
            return 0, 0, (1 if count_duplicate else 0)
        movement_type = _resolve_cash_movement_type(raw_type, amt_signed)
        try:
            await db["cash_movements"].insert_one(
                {
                    "user_id": user_id,
                    "account_id": acct["_id"],
                    "movement_type": movement_type,
                    "amount": to_decimal128(abs(amt_signed)),
                    "currency": account_currency,
                    "event_time": ev_time,
                    "provenance": "broker",
                    "external_deal_id": deal_id,
                    "source_fingerprint": f"exness_cash:{acct['_id']}:{deal_id}",
                    "notes": str(deal.get("comment") or f"Exness {raw_type}"),
                    "created_at": datetime.now(UTC),
                }
            )
            existing_cash_deal_ids.add(deal_id)
            return 0, 1, 0
        except DuplicateKeyError:
            existing_cash_deal_ids.add(deal_id)
            return 0, 0, (1 if count_duplicate else 0)

    exec_side, entry_type = _parse_deal_side_and_entry(deal)
    if exec_side is None:
        return 0, 0, 0

    sym_raw = str(deal.get("instrument") or deal.get("symbol") or "").strip().upper()
    if not sym_raw:
        return 0, 0, 0
    inst = resolve_symbol_from_lookup(sym_raw, symbol_lookup)
    if inst is None:
        unknown_symbols_set.add(sym_raw)
        return 0, 0, 0

    qty = (
        _extract_decimal_amount(deal.get("volume"), deal.get("qty"), default=Decimal("0"))
        or Decimal("0")
    )
    price = _extract_decimal_amount(deal.get("price"), default=Decimal("0")) or Decimal("0")
    if qty <= 0 or price < 0:
        return 0, 0, 0

    # Exness/MT5 reports commission and swap as negative cash impacts when charged.
    comm = -(_extract_decimal_amount(deal.get("commission"), default=Decimal("0")) or Decimal("0"))
    swap = -(_extract_decimal_amount(deal.get("swap"), default=Decimal("0")) or Decimal("0"))
    other = -(
        _extract_decimal_amount(deal.get("fee"), deal.get("other_fees"), default=Decimal("0"))
        or Decimal("0")
    )
    broker_pnl = _extract_profit_amount(deal.get("profit"))

    pos_id = deal.get("position_id") or deal.get("position")
    pos_key = f"exness:{pos_id}" if pos_id else None
    order_id = str(deal.get("order_id") or deal.get("order") or "").strip() or None

    candidate_fields: dict[str, Any] = {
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
        "currency": account_currency,
        "event_time": ev_time,
        "external_order_id": order_id,
        "position_key": pos_key,
        "note": str(deal.get("comment") or ""),
    }

    existing_exec = existing_exec_by_deal.get(deal_id)
    if existing_exec is not None:
        if allow_repair and _exec_needs_repair(existing_exec, candidate_fields):
            await db["executions"].update_one(
                {"_id": existing_exec["_id"], "user_id": user_id},
                {"$set": candidate_fields},
            )
            existing_exec.update(candidate_fields)
            affected_instruments[inst["_id"]] = inst
        return 0, 0, (1 if count_duplicate else 0)

    exec_doc: dict[str, Any] = {
        "_id": ObjectId(),
        "user_id": user_id,
        "account_id": acct["_id"],
        "provenance": "broker",
        "external_deal_id": deal_id,
        "created_at": datetime.now(UTC),
        **candidate_fields,
    }
    try:
        await db["executions"].insert_one(exec_doc)
        existing_exec_by_deal[deal_id] = exec_doc
        affected_instruments[inst["_id"]] = inst
        return 1, 0, 0
    except DuplicateKeyError:
        existing_exec_by_deal.setdefault(deal_id, exec_doc)
        return 0, 0, (1 if count_duplicate else 0)


async def sync_exness_account(
    db: Any,
    settings: Settings,
    *,
    user_id: ObjectId,
    account_id: str,
    full_sync: bool = False,
    request_id: str | None = None,
    ip_hash: str | None = None,
    transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
) -> SyncJobPublic:
    acct = await get_user_account(db, user_id=user_id, account_id=account_id)
    ext_id = acct.get("external_account_id")
    if not ext_id:
        raise DomainError("Account has no external_account_id configured", status_code=400)

    now = datetime.now(UTC)
    locked_acct = await db["broker_accounts"].find_one_and_update(
        {
            "_id": acct["_id"],
            "user_id": user_id,
            "$or": [
                {"sync_lock_until": None},
                {"sync_lock_until": {"$lte": now}},
            ],
        },
        {"$set": {"sync_lock_until": now + timedelta(minutes=5)}},
        return_document=True,
    )
    if locked_acct is None:
        raise DomainError("A sync job is already running for this account", status_code=409)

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
        query_end = now + timedelta(seconds=1)
        last_sync = acct.get("last_sync_at")
        prior_failed = acct.get("last_sync_status") in ("failed", "rate_limited")
        if last_sync is not None and not full_sync and not prior_failed:
            if last_sync.tzinfo is None:
                last_sync = last_sync.replace(tzinfo=UTC)
            from_time = max(from_bound, last_sync - timedelta(minutes=30))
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
        existing_execs = await db["executions"].find(
            {"user_id": user_id, "account_id": acct["_id"]}
        ).to_list(length=50000)
        existing_exec_by_deal: dict[str, dict[str, Any]] = {
            str(ex["external_deal_id"]): ex
            for ex in existing_execs
            if ex.get("external_deal_id")
        }
        existing_cash_docs = await db["cash_movements"].find(
            {"user_id": user_id, "account_id": acct["_id"]}
        ).to_list(length=50000)
        existing_cash_deal_ids: set[str] = set()
        cash_fp_prefix = f"exness_cash:{acct['_id']}:"
        for cm in existing_cash_docs:
            if cm.get("external_deal_id"):
                existing_cash_deal_ids.add(str(cm["external_deal_id"]))
            fp = str(cm.get("source_fingerprint") or "")
            if fp.startswith(cash_fp_prefix):
                existing_cash_deal_ids.add(fp[len(cash_fp_prefix) :])

        saved_cursor: str | None = None if full_sync else acct.get("last_cursor")
        next_cursor_to_persist: str | None = None
        deals_fetched = 0
        executions_imported = 0
        cash_imported = 0
        duplicates_skipped = 0
        unknown_symbols_set: set[str] = set()
        affected_instruments: dict[ObjectId, dict[str, Any]] = {}

        if full_sync:
            for ex in existing_execs:
                if ex.get("provenance") == "broker" and ex.get("symbol"):
                    matched_inst = resolve_symbol_from_lookup(str(ex["symbol"]), symbol_lookup)
                    if matched_inst is not None:
                        affected_instruments[matched_inst["_id"]] = matched_inst

        # Recover any previously saved raw broker deals that failed/skipped ingestion earlier.
        prior_raw_events = await db["raw_broker_events"].find(
            {
                "user_id": user_id,
                "account_id": acct["_id"],
                "source_type": "exness_deal",
            }
        ).to_list(length=50000)
        for raw_ev in prior_raw_events:
            src_id = str(raw_ev.get("source_id") or "")
            raw_did = src_id[len("exness_deal:") :] if src_id.startswith("exness_deal:") else src_id
            if not raw_did or raw_did in existing_exec_by_deal or raw_did in existing_cash_deal_ids:
                continue
            payload_doc = raw_ev.get("raw_payload")
            if isinstance(payload_doc, dict):
                ex_imp, cm_imp, _dup = await _ingest_exness_deal_record(
                    db,
                    user_id=user_id,
                    acct=acct,
                    account_currency=info.account_currency,
                    raw_item=payload_doc,
                    symbol_lookup=symbol_lookup,
                    existing_exec_by_deal=existing_exec_by_deal,
                    existing_cash_deal_ids=existing_cash_deal_ids,
                    affected_instruments=affected_instruments,
                    unknown_symbols_set=unknown_symbols_set,
                    allow_repair=True,
                    count_duplicate=False,
                )
                executions_imported += ex_imp
                cash_imported += cm_imp

        # 1. Incremental Deals History (drain saved_cursor first, then scan window slices)
        deal_windows = _iter_time_windows(from_time, query_end, range_days)
        window_entries: list[tuple[datetime | None, datetime | None, str | None]] = [
            (w_start, w_end, None) for w_start, w_end in deal_windows
        ]
        win_queue: list[tuple[datetime | None, datetime | None, str | None]] = (
            [(None, None, saved_cursor), *window_entries]
            if saved_cursor
            else window_entries
        )
        pages_used = 0
        max_deal_pages = 200
        pagination_truncated = False
        seen_cursors: set[str] = set()
        win_idx = 0
        while win_idx < len(win_queue) and pages_used < max_deal_pages:
            win_start, win_end, cur = win_queue[win_idx]
            while pages_used < max_deal_pages:
                if cur:
                    if cur in seen_cursors:
                        next_cursor_to_persist = None
                        break
                    seen_cursors.add(cur)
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
                        # Expired cursor: fall back to full bounded windowed sync
                        next_cursor_to_persist = None
                        full_windows = _iter_time_windows(from_bound, query_end, range_days)
                        win_queue = [(w_s, w_e, None) for w_s, w_e in full_windows]
                        seen_cursors.clear()
                        win_idx = -1
                        break
                    raise

                if not page_res.items:
                    if page_res.has_more and page_res.next_cursor and page_res.next_cursor != cur:
                        next_cursor_to_persist = page_res.next_cursor
                    else:
                        next_cursor_to_persist = None
                    break

                for raw_item in page_res.items:
                    deals_fetched += 1
                    ex_imp, cm_imp, dup_cnt = await _ingest_exness_deal_record(
                        db,
                        user_id=user_id,
                        acct=acct,
                        account_currency=info.account_currency,
                        raw_item=raw_item,
                        symbol_lookup=symbol_lookup,
                        existing_exec_by_deal=existing_exec_by_deal,
                        existing_cash_deal_ids=existing_cash_deal_ids,
                        affected_instruments=affected_instruments,
                        unknown_symbols_set=unknown_symbols_set,
                        allow_repair=True,
                        count_duplicate=True,
                    )
                    executions_imported += ex_imp
                    cash_imported += cm_imp
                    duplicates_skipped += dup_cnt

                if not page_res.has_more or not page_res.next_cursor or page_res.next_cursor == cur:
                    next_cursor_to_persist = None
                    break
                cur = page_res.next_cursor
                if pages_used >= max_deal_pages:
                    next_cursor_to_persist = cur
                    pagination_truncated = True
                    break
            else:
                if cur is not None:
                    pagination_truncated = True
            win_idx += 1

        if win_idx < len(win_queue) and pages_used >= max_deal_pages:
            pagination_truncated = True

        # 2. Fetch Historical Orders separately (never mixed into executions)
        orders_fetched = 0
        ord_pages_used = 0
        max_order_pages = 50
        for ord_win_start, ord_win_end in deal_windows:
            ord_cursor: str | None = None
            ord_seen_cursors: set[str] = set()
            while ord_pages_used < max_order_pages:
                if ord_cursor:
                    if ord_cursor in ord_seen_cursors:
                        break
                    ord_seen_cursors.add(ord_cursor)
                ord_pages_used += 1
                ord_res = await client.get_orders_history(
                    str(ext_id),
                    cursor=ord_cursor,
                    from_time=ord_win_start if ord_cursor is None else None,
                    to_time=ord_win_end if ord_cursor is None else None,
                    limit=info.max_deals_per_request,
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
                        ord_qty = (
                            _extract_decimal_amount(
                                order.get("volume"), order.get("qty"), default=Decimal("0")
                            )
                            or Decimal("0")
                        )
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
                                    "requested_qty": to_decimal128(ord_qty),
                                    "created_at": datetime.now(UTC),
                                }
                            )
                if (
                    not ord_res.has_more
                    or not ord_res.next_cursor
                    or ord_res.next_cursor == ord_cursor
                ):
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
        if pagination_truncated:
            reconciliation_warnings.append(
                "Exness sync reached page limit before exhausting all windows; "
                "run Sync Now to continue."
            )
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
            sym_raw = str(sp.get("instrument") or sp.get("symbol") or "").strip().upper()
            resolved_inst = resolve_symbol_from_lookup(sym_raw, symbol_lookup)
            sym = str(resolved_inst["canonical_symbol"]).upper() if resolved_inst else sym_raw
            q = (
                _extract_decimal_amount(sp.get("volume"), sp.get("qty"), default=Decimal("0"))
                or Decimal("0")
            )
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
        last_sync_to_store = (
            acct.get("last_sync_at") if pagination_truncated else now
        )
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
                    "last_sync_at": last_sync_to_store,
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
    except DomainError as exc:
        await db["sync_jobs"].update_one(
            {"_id": job_oid},
            {
                "$set": {
                    "status": "failed",
                    "completed_at": datetime.now(UTC),
                    "errors": [exc.message],
                }
            },
        )
        await db["broker_accounts"].update_one(
            {"_id": acct["_id"], "user_id": user_id},
            {"$set": {"last_sync_status": "failed", "updated_at": datetime.now(UTC)}},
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
    settings: Settings | None = None,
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
        account=exness_account_status_to_public(acct, settings=settings),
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
