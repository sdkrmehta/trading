from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from bson import ObjectId

from app.connectors.exness.client import ExnessApiError
from app.connectors.exness.sync_service import _UNSUPPORTED_EXNESS_NOTE, _build_exness_client
from app.core.config import Settings
from app.core.decimal_utils import decimal_to_str, to_decimal, to_decimal128
from app.models.replay import (
    CandleBarPublic,
    CandleImportResponse,
    CandleSource,
    CandleTimeframe,
    ReplayBarPoint,
    ReplayFillMarker,
    ReplaySimulateRequest,
    ReplaySimulationResponse,
    WhatIfComparison,
)
from app.services.account_service import DomainError, get_user_account, parse_oid
from app.services.fx_service import resolve_quote_to_account_rate
from app.services.import_parser import parse_datetime_cell
from app.services.replay_engine import ParsedCandle, parse_ohlc_csv, simulate_trade_replay
from app.services.trade_service import get_trade_detail

_EXNESS_EXCLUDED_INDICES = {
    "US30",
    "US500",
    "SPX500",
    "SPX",
    "NAS100",
    "USTEC",
    "NDX",
    "UK100",
    "GER40",
    "DE40",
    "DAX",
    "JP225",
}


async def _upsert_candles(
    db: Any,
    *,
    user_id: ObjectId,
    symbol: str,
    timeframe: CandleTimeframe,
    source: CandleSource,
    license_note: str,
    bars: list[ParsedCandle],
) -> tuple[int, int]:
    inserted = 0
    updated = 0
    now = datetime.now(UTC)
    upper_symbol = symbol.strip().upper()

    for bar in bars:
        query = {
            "user_id": user_id,
            "symbol": upper_symbol,
            "timeframe": timeframe,
            "source": source,
            "timestamp": bar.timestamp,
        }
        payload = {
            "user_id": user_id,
            "symbol": upper_symbol,
            "timeframe": timeframe,
            "source": source,
            "license_note": license_note.strip() or f"User-supplied ({source})",
            "timestamp": bar.timestamp,
            "open": to_decimal128(bar.open),
            "high": to_decimal128(bar.high),
            "low": to_decimal128(bar.low),
            "close": to_decimal128(bar.close),
            "volume": to_decimal128(bar.volume),
            "updated_at": now,
        }
        existing = await db["market_candles"].find_one(query)
        if existing is None:
            payload["created_at"] = now
            await db["market_candles"].insert_one(payload)
            inserted += 1
        else:
            await db["market_candles"].update_one({"_id": existing["_id"]}, {"$set": payload})
            updated += 1

    return inserted, updated


async def import_candles_csv(
    db: Any,
    *,
    user_id: ObjectId,
    symbol: str,
    timeframe: CandleTimeframe,
    source: CandleSource,
    license_note: str,
    raw_bytes: bytes,
    timezone_name: str = "UTC",
) -> CandleImportResponse:
    """Validate and idempotently store historical OHLC candles from CSV."""
    try:
        bars = parse_ohlc_csv(raw_bytes, timezone_name=timezone_name)
    except ValueError as exc:
        raise DomainError(str(exc), status_code=400) from exc

    if not bars:
        raise DomainError("Uploaded OHLC CSV contains no valid candle rows", status_code=400)

    clean_license = license_note.strip() or "User-imported OHLC CSV (personal historical data)"
    inserted, updated = await _upsert_candles(
        db,
        user_id=user_id,
        symbol=symbol,
        timeframe=timeframe,
        source=source,
        license_note=clean_license,
        bars=bars,
    )
    return CandleImportResponse(
        symbol=symbol.strip().upper(),
        timeframe=timeframe,
        source=source,
        license_note=clean_license,
        inserted_count=inserted,
        updated_count=updated,
    )


async def list_candles(
    db: Any,
    *,
    user_id: ObjectId,
    symbol: str,
    timeframe: CandleTimeframe = "15m",
    start_time: datetime | None = None,
    end_time: datetime | None = None,
) -> list[CandleBarPublic]:
    query: dict[str, Any] = {
        "user_id": user_id,
        "symbol": symbol.strip().upper(),
        "timeframe": timeframe,
    }
    if start_time is not None or end_time is not None:
        range_filter: dict[str, Any] = {}
        if start_time is not None:
            range_filter["$gte"] = start_time
        if end_time is not None:
            range_filter["$lte"] = end_time
        query["timestamp"] = range_filter

    docs = await db["market_candles"].find(query).sort("timestamp", 1).to_list(length=5000)
    return [
        CandleBarPublic(
            timestamp=d["timestamp"],
            open=to_decimal(d["open"]),
            high=to_decimal(d["high"]),
            low=to_decimal(d["low"]),
            close=to_decimal(d["close"]),
            volume=to_decimal(d.get("volume", "0")),
            source=d.get("source", "csv_import"),
            license_note=str(d.get("license_note", "Historical OHLC bar")),
        )
        for d in docs
    ]


async def fetch_exness_candles_for_trade(
    db: Any,
    settings: Settings,
    *,
    user_id: ObjectId,
    trade_id: str,
    timeframe: CandleTimeframe = "15m",
    transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
) -> CandleImportResponse:
    """Fetch read-only OHLC candle history from Exness for eligible instruments."""
    trade, _executions = await get_trade_detail(db, user_id=user_id, trade_id=trade_id)
    symbol = trade.symbol.upper()
    if trade.asset_class == "stocks_etfs" or any(
        symbol.startswith(prefix) for prefix in _EXNESS_EXCLUDED_INDICES
    ):
        raise DomainError(_UNSUPPORTED_EXNESS_NOTE, status_code=400)

    account_doc = await get_user_account(db, user_id=user_id, account_id=trade.account_id)
    if account_doc.get("broker") != "exness" or account_doc.get("credential_mode") == "none":
        raise DomainError(
            "Trade account does not have active Exness API credentials; import OHLC CSV instead.",
            status_code=400,
        )

    window_start = trade.open_time - timedelta(hours=2)
    window_end = (trade.close_time or datetime.now(UTC)) + timedelta(hours=2)

    transport = transport_factory() if transport_factory else None
    client = _build_exness_client(account_doc, settings, transport=transport)
    ext_id = str(account_doc.get("external_account_id") or "")
    try:
        raw_bars = await client.get_candle_history(
            external_account_id=ext_id,
            symbol=symbol,
            timeframe=timeframe,
            from_time=window_start,
            to_time=window_end,
        )
    except ExnessApiError as exc:
        raise DomainError(exc.message, status_code=exc.status_code) from exc

    def _bar_num(bar: dict[str, Any], primary: str, fallback: str) -> str:
        val = bar.get(primary)
        if val is None:
            val = bar.get(fallback)
        return str(val) if val is not None else "0"

    parsed_bars: list[ParsedCandle] = []
    for row in raw_bars:
        ts_raw = row.get("timestamp") or row.get("time") or row.get("t")
        if ts_raw is None:
            continue
        ts = parse_datetime_cell(ts_raw, source_timezone="UTC").astimezone(UTC)
        parsed_bars.append(
            ParsedCandle(
                timestamp=ts,
                open=to_decimal(_bar_num(row, "open", "o")),
                high=to_decimal(_bar_num(row, "high", "h")),
                low=to_decimal(_bar_num(row, "low", "l")),
                close=to_decimal(_bar_num(row, "close", "c")),
                volume=to_decimal(_bar_num(row, "volume", "v")),
            )
        )

    if not parsed_bars:
        raise DomainError(
            f"Exness returned 0 {timeframe} candles for {symbol} in that trade window.",
            status_code=404,
        )

    license_note = (
        "Exness Trading API Market Data (read-only personal research; subject to history limits)"
    )
    inserted, updated = await _upsert_candles(
        db,
        user_id=user_id,
        symbol=symbol,
        timeframe=timeframe,
        source="exness_candles",
        license_note=license_note,
        bars=parsed_bars,
    )
    return CandleImportResponse(
        symbol=symbol,
        timeframe=timeframe,
        source="exness_candles",
        license_note=license_note,
        inserted_count=inserted,
        updated_count=updated,
    )


async def _load_instrument_spec(
    db: Any,
    *,
    user_id: ObjectId,
    symbol: str,
    instrument_id: str | None,
) -> tuple[Decimal, dict[str, Any]]:
    if instrument_id:
        inst = await db["instruments"].find_one(
            {
                "_id": parse_oid(instrument_id, "instrument_id"),
                "$or": [{"scope": "global"}, {"user_id": user_id}],
            }
        )
        if inst and inst.get("contract_size") is not None:
            return to_decimal(inst["contract_size"]), inst

    by_symbol = await db["instruments"].find_one(
        {
            "canonical_symbol": symbol.upper(),
            "$or": [{"scope": "global"}, {"user_id": user_id}],
        }
    )
    if by_symbol and by_symbol.get("contract_size") is not None:
        return to_decimal(by_symbol["contract_size"]), by_symbol
    return Decimal("1"), {
        "canonical_symbol": symbol.upper(),
        "profit_calc_mode": "cfd",
        "quote_currency": None,
        "base_currency": None,
    }


async def run_trade_replay_simulation(
    db: Any,
    *,
    user_id: ObjectId,
    trade_id: str,
    request: ReplaySimulateRequest,
) -> ReplaySimulationResponse:
    """Assemble trade fills, historical OHLC bars, and deterministic what-if simulation."""
    trade, executions = await get_trade_detail(db, user_id=user_id, trade_id=trade_id)
    symbol = trade.symbol.upper()
    open_time = trade.open_time
    close_time = trade.close_time or (open_time + timedelta(hours=24))

    window_start = open_time - timedelta(hours=6)
    window_end = close_time + timedelta(hours=24)

    candle_docs = (
        await db["market_candles"]
        .find(
            {
                "user_id": user_id,
                "symbol": symbol,
                "timeframe": request.timeframe,
                "timestamp": {"$gte": window_start, "$lte": window_end},
            }
        )
        .sort("timestamp", 1)
        .to_list(length=5000)
    )
    outside_window_count = 0
    if not candle_docs:
        outside_window_count = await db["market_candles"].count_documents(
            {
                "user_id": user_id,
                "symbol": symbol,
                "timeframe": request.timeframe,
            }
        )

    parsed_candles = [
        ParsedCandle(
            timestamp=d["timestamp"],
            open=to_decimal(d["open"]),
            high=to_decimal(d["high"]),
            low=to_decimal(d["low"]),
            close=to_decimal(d["close"]),
            volume=to_decimal(d.get("volume", "0")),
        )
        for d in candle_docs
    ]

    provenance_set = sorted({str(d.get("source", "csv_import")) for d in candle_docs})
    license_list = sorted({str(d.get("license_note", "Historical OHLC bar")) for d in candle_docs})

    contract_size, inst_doc = await _load_instrument_spec(
        db, user_id=user_id, symbol=symbol, instrument_id=trade.instrument_id
    )
    account_doc = await get_user_account(db, user_id=user_id, account_id=trade.account_id)
    profit_mode = inst_doc.get("profit_calc_mode", "cfd")
    quote_ccy = inst_doc.get("quote_currency")
    base_ccy = inst_doc.get("base_currency")
    acct_ccy = account_doc.get("account_currency") or trade.currency
    q_rate = await resolve_quote_to_account_rate(
        db,
        user_id=user_id,
        instrument=inst_doc,
        account=account_doc,
        at_utc=trade.close_time or open_time,
    )

    entry_price = trade.avg_entry_price
    qty = trade.total_entry_qty
    actual_net_pnl = trade.net_pnl
    actual_fees = trade.commission + trade.swap_financing + trade.other_fees + trade.taxes
    planned_risk = trade.initial_planned_risk

    hyp_stop = (
        request.hypothetical_stop_price
        if request.hypothetical_stop_price is not None
        else trade.planned_stop
    )
    hyp_target = (
        request.hypothetical_target_price
        if request.hypothetical_target_price is not None
        else trade.planned_target
    )

    sim = simulate_trade_replay(
        candles=parsed_candles,
        direction=trade.direction,
        open_time=open_time,
        entry_price=entry_price,
        qty=qty,
        contract_size=contract_size,
        actual_net_pnl=actual_net_pnl,
        actual_fees=actual_fees,
        initial_planned_risk=planned_risk,
        hypothetical_stop_price=hyp_stop,
        hypothetical_target_price=hyp_target,
        trailing_stop_points=request.trailing_stop_points,
        slippage_points=request.slippage_points,
        simulated_commission=request.simulated_commission,
        conservative_stop_first=request.conservative_stop_first,
        profit_calc_mode=profit_mode,
        quote_to_account_rate=q_rate,
        quote_currency=quote_ccy,
        base_currency=base_ccy,
        account_currency=acct_ccy,
    )
    limitations = list(sim.limitations)
    if outside_window_count > 0:
        limitations.append(
            f"{outside_window_count} stored {request.timeframe} bars for {symbol} fall outside "
            f"this trade's window ({window_start.isoformat()} to {window_end.isoformat()})."
        )
    if (
        quote_ccy
        and acct_ccy
        and str(quote_ccy).upper() != str(acct_ccy).upper()
        and q_rate is None
    ):
        limitations.append(
            f"No FX rate found for {quote_ccy}/{acct_ccy} at trade time; "
            "replay P&L may use price-time conversion."
        )

    fill_markers = [
        ReplayFillMarker(
            execution_id=ex.id,
            event_time=ex.event_time,
            side=ex.side,
            deal_entry_type=ex.deal_entry_type,
            qty=ex.qty,
            price=ex.price,
            commission=ex.commission,
        )
        for ex in executions
    ]

    assumptions = {
        "timeframe": request.timeframe,
        "contract_size": decimal_to_str(contract_size),
        "profit_calc_mode": str(profit_mode),
        "quote_to_account_rate": (
            decimal_to_str(q_rate) if q_rate is not None else "price_or_unconverted"
        ),
        "slippage_points": decimal_to_str(request.slippage_points),
        "simulated_fees": decimal_to_str(sim.simulated_fees),
        "same_bar_ordering": (
            "stop_first_conservative" if request.conservative_stop_first else "target_first"
        ),
        "entry_price_basis": f"avg_entry_price ({decimal_to_str(entry_price)})",
    }

    return ReplaySimulationResponse(
        trade_id=trade_id,
        symbol=symbol,
        direction=trade.direction,
        timeframe=request.timeframe,
        candles=[ReplayBarPoint(**b) for b in sim.bars],
        fill_markers=fill_markers,
        comparison=WhatIfComparison(
            actual_net_pnl=sim.actual_net_pnl,
            actual_r_multiple=sim.actual_r_multiple,
            simulated_exit_time=sim.simulated_exit_time,
            simulated_exit_price=sim.simulated_exit_price,
            simulated_exit_reason=sim.simulated_exit_reason,
            simulated_gross_pnl=sim.simulated_gross_pnl,
            simulated_fees=sim.simulated_fees,
            simulated_net_pnl=sim.simulated_net_pnl,
            simulated_r_multiple=sim.simulated_r_multiple,
            delta_net_pnl=sim.delta_net_pnl,
            bar_conflict_count=sim.bar_conflict_count,
        ),
        data_provenance=provenance_set or ["none"],
        license_notices=license_list
        or ["No market data loaded. Import OHLC CSV or fetch eligible Exness candles."],
        assumptions=assumptions,
        limitations=limitations,
    )
