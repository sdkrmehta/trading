from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app.core.decimal_utils import to_decimal128
from app.models.instrument import InstrumentCreateRequest, InstrumentPublic
from app.services.account_service import DomainError, parse_oid, validate_tz

DEFAULT_GLOBAL_INSTRUMENTS: list[dict[str, Any]] = [
    {
        "canonical_symbol": "EURUSD",
        "display_name": "Euro / US Dollar",
        "aliases": ["EURUSDm", "EUR/USD", "EURUSD.raw"],
        "asset_class": "forex",
        "quote_currency": "USD",
        "base_currency": "EUR",
        "exchange": "FX",
        "contract_size": "100000",
        "pip_size": "0.0001",
        "tick_size": "0.00001",
        "qty_precision": 2,
        "price_precision": 5,
        "profit_calc_mode": "forex",
        "trading_timezone": "UTC",
    },
    {
        "canonical_symbol": "GBPUSD",
        "display_name": "British Pound / US Dollar",
        "aliases": ["GBPUSDm", "GBP/USD"],
        "asset_class": "forex",
        "quote_currency": "USD",
        "base_currency": "GBP",
        "exchange": "FX",
        "contract_size": "100000",
        "pip_size": "0.0001",
        "tick_size": "0.00001",
        "qty_precision": 2,
        "price_precision": 5,
        "profit_calc_mode": "forex",
        "trading_timezone": "UTC",
    },
    {
        "canonical_symbol": "USDJPY",
        "display_name": "US Dollar / Japanese Yen",
        "aliases": ["USDJPYm", "USD/JPY"],
        "asset_class": "forex",
        "quote_currency": "JPY",
        "base_currency": "USD",
        "exchange": "FX",
        "contract_size": "100000",
        "pip_size": "0.01",
        "tick_size": "0.001",
        "qty_precision": 2,
        "price_precision": 3,
        "profit_calc_mode": "forex",
        "trading_timezone": "UTC",
    },
    {
        "canonical_symbol": "XAUUSD",
        "display_name": "Gold / US Dollar",
        "aliases": ["XAUUSDm", "GOLD", "XAU/USD"],
        "asset_class": "commodities_indices",
        "quote_currency": "USD",
        "base_currency": "XAU",
        "exchange": "OTC",
        "contract_size": "100",
        "pip_size": "0.1",
        "tick_size": "0.01",
        "qty_precision": 2,
        "price_precision": 2,
        "profit_calc_mode": "cfd",
        "trading_timezone": "UTC",
    },
    {
        "canonical_symbol": "BTCUSD",
        "display_name": "Bitcoin / US Dollar CFD",
        "aliases": ["BTCUSDm", "BTCUSDT", "BTC/USD"],
        "asset_class": "crypto_derivatives",
        "quote_currency": "USD",
        "base_currency": "BTC",
        "exchange": "CRYPTO",
        "contract_size": "1",
        "pip_size": "1",
        "tick_size": "0.01",
        "qty_precision": 4,
        "price_precision": 2,
        "profit_calc_mode": "crypto_perp",
        "trading_timezone": "UTC",
    },
    {
        "canonical_symbol": "AAPL",
        "display_name": "Apple Inc.",
        "aliases": ["AAPL.US"],
        "asset_class": "stocks_etfs",
        "quote_currency": "USD",
        "base_currency": "AAPL",
        "exchange": "NASDAQ",
        "contract_size": "1",
        "pip_size": "0.01",
        "tick_size": "0.01",
        "qty_precision": 4,
        "price_precision": 2,
        "profit_calc_mode": "stock",
        "trading_timezone": "America/New_York",
    },
    {
        "canonical_symbol": "US500",
        "display_name": "S&P 500 Index CFD",
        "aliases": ["SPX500", "US500m"],
        "asset_class": "commodities_indices",
        "quote_currency": "USD",
        "base_currency": "US500",
        "exchange": "INDEX",
        "contract_size": "1",
        "pip_size": "0.1",
        "tick_size": "0.1",
        "qty_precision": 2,
        "price_precision": 2,
        "profit_calc_mode": "cfd",
        "trading_timezone": "America/New_York",
    },
    {
        "canonical_symbol": "NQ",
        "display_name": "E-mini Nasdaq-100 Futures",
        "aliases": ["NQ1!", "MNQ"],
        "asset_class": "futures",
        "quote_currency": "USD",
        "base_currency": "NQ",
        "exchange": "CME",
        "contract_size": "20",
        "pip_size": "0.25",
        "tick_size": "0.25",
        "qty_precision": 0,
        "price_precision": 2,
        "profit_calc_mode": "futures",
        "trading_timezone": "America/Chicago",
    },
]


def instrument_doc_to_public(doc: dict[str, Any]) -> InstrumentPublic:
    return InstrumentPublic(
        id=str(doc["_id"]),
        canonical_symbol=doc["canonical_symbol"],
        display_name=doc["display_name"],
        aliases=list(doc.get("aliases", [])),
        asset_class=doc["asset_class"],
        quote_currency=doc["quote_currency"],
        base_currency=doc.get("base_currency"),
        exchange=doc["exchange"],
        contract_size=doc["contract_size"],
        pip_size=doc["pip_size"],
        tick_size=doc["tick_size"],
        qty_precision=doc["qty_precision"],
        price_precision=doc["price_precision"],
        profit_calc_mode=doc["profit_calc_mode"],
        trading_timezone=doc["trading_timezone"],
        scope=doc["scope"],
        user_id=str(doc["user_id"]) if doc.get("user_id") is not None else None,
        created_at=doc["created_at"],
    )


async def ensure_default_instruments(db: Any) -> int:
    """Seed canonical multi-asset instruments idempotently if missing."""
    created = 0
    now = datetime.now(UTC)
    for spec in DEFAULT_GLOBAL_INSTRUMENTS:
        existing = await db["instruments"].find_one(
            {
                "canonical_symbol": spec["canonical_symbol"],
                "scope": "global",
                "user_id": None,
            }
        )
        if existing is not None:
            continue
        doc = {
            **spec,
            "contract_size": to_decimal128(spec["contract_size"]),
            "pip_size": to_decimal128(spec["pip_size"]),
            "tick_size": to_decimal128(spec["tick_size"]),
            "scope": "global",
            "user_id": None,
            "created_at": now,
        }
        try:
            await db["instruments"].insert_one(doc)
            created += 1
        except DuplicateKeyError:
            continue
    return created


async def list_instruments(
    db: Any,
    *,
    user_id: ObjectId,
    search: str | None = None,
) -> list[InstrumentPublic]:
    """Return global instruments plus custom user-defined instruments."""
    global_docs = await db["instruments"].find({"scope": "global"}).to_list(length=500)
    user_docs = (
        await db["instruments"].find({"scope": "user", "user_id": user_id}).to_list(length=500)
    )
    combined = [*user_docs, *global_docs]
    if search:
        needle = search.strip().upper()
        combined = [
            d
            for d in combined
            if needle in d["canonical_symbol"].upper()
            or needle in d["display_name"].upper()
            or any(needle in alias.upper() for alias in d.get("aliases", []))
        ]
    combined.sort(key=lambda d: d["canonical_symbol"])
    return [instrument_doc_to_public(d) for d in combined]


async def get_instrument_for_user(
    db: Any,
    *,
    user_id: ObjectId,
    instrument_id: str,
) -> dict[str, Any]:
    oid = parse_oid(instrument_id, "instrument_id")
    doc = await db["instruments"].find_one({"_id": oid})
    if doc is None:
        raise DomainError("Instrument not found", status_code=404)
    if doc.get("scope") == "user" and doc.get("user_id") != user_id:
        raise DomainError("Instrument not found", status_code=404)
    return dict(doc)


async def create_custom_instrument(
    db: Any,
    *,
    user_id: ObjectId,
    payload: InstrumentCreateRequest,
) -> InstrumentPublic:
    tz = validate_tz(payload.trading_timezone)
    now = datetime.now(UTC)
    doc = {
        "canonical_symbol": payload.canonical_symbol,
        "display_name": payload.display_name.strip(),
        "aliases": payload.aliases,
        "asset_class": payload.asset_class,
        "quote_currency": payload.quote_currency,
        "base_currency": payload.base_currency.strip().upper() if payload.base_currency else None,
        "exchange": payload.exchange.strip().upper(),
        "contract_size": to_decimal128(payload.contract_size),
        "pip_size": to_decimal128(payload.pip_size),
        "tick_size": to_decimal128(payload.tick_size),
        "qty_precision": payload.qty_precision,
        "price_precision": payload.price_precision,
        "profit_calc_mode": payload.profit_calc_mode,
        "trading_timezone": tz,
        "scope": "user",
        "user_id": user_id,
        "created_at": now,
    }
    try:
        res = await db["instruments"].insert_one(doc)
    except DuplicateKeyError as exc:
        raise DomainError(
            f"Custom instrument {payload.canonical_symbol} already exists",
            status_code=409,
        ) from exc
    doc["_id"] = res.inserted_id
    return instrument_doc_to_public(doc)
