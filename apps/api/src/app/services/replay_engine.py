from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from app.core.decimal_utils import to_decimal
from app.models.instrument import ProfitCalcMode
from app.services.import_parser import parse_datetime_cell
from app.services.ledger_engine import calculate_leg_gross_pnl, compute_r_multiple

_QUANT_8 = Decimal("0.00000001")


def _q8(value: Decimal) -> Decimal:
    return value.quantize(_QUANT_8, rounding=ROUND_HALF_UP)


@dataclass(slots=True)
class ParsedCandle:
    timestamp: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


@dataclass(slots=True)
class SimulatedReplayResult:
    bars: list[dict[str, Any]]
    actual_net_pnl: Decimal
    actual_r_multiple: Decimal | None
    simulated_exit_time: datetime | None
    simulated_exit_price: Decimal | None
    simulated_exit_reason: Literal["stop", "target", "trailing_stop", "end_of_window", "no_bars"]
    simulated_gross_pnl: Decimal
    simulated_fees: Decimal
    simulated_net_pnl: Decimal
    simulated_r_multiple: Decimal | None
    delta_net_pnl: Decimal
    bar_conflict_count: int
    limitations: list[str]


def _parse_required_decimal(raw: str | None, *, row_num: int, col_name: str) -> Decimal:
    if raw is None or not raw.strip():
        raise ValueError(f"Row {row_num} is missing value for '{col_name}'")
    try:
        return to_decimal(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Row {row_num} has invalid '{col_name}': {exc}") from exc


def parse_ohlc_csv(raw_bytes: bytes, *, timezone_name: str = "UTC") -> list[ParsedCandle]:
    """Parse an OHLC CSV file deterministically using Decimal precision."""
    text = raw_bytes.decode("utf-8-sig", errors="strict")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("OHLC CSV is missing a header row")

    normalized_headers = {h.strip().lower(): h for h in reader.fieldnames if h}
    ts_col = next(
        (
            normalized_headers[k]
            for k in ("timestamp", "time", "datetime", "date")
            if k in normalized_headers
        ),
        None,
    )
    open_col = normalized_headers.get("open")
    high_col = normalized_headers.get("high")
    low_col = normalized_headers.get("low")
    close_col = normalized_headers.get("close")
    vol_col = normalized_headers.get("volume") or normalized_headers.get("vol")

    if not ts_col or not open_col or not high_col or not low_col or not close_col:
        raise ValueError(
            "OHLC CSV must include timestamp/time, open, high, low, and close columns"
        )

    parsed: list[ParsedCandle] = []
    for row_num, row in enumerate(reader, start=2):
        ts_raw = (row.get(ts_col) or "").strip()
        if not ts_raw:
            continue
        ts = parse_datetime_cell(ts_raw, source_timezone=timezone_name).astimezone(UTC)
        o = _parse_required_decimal(row.get(open_col), row_num=row_num, col_name="open")
        h = _parse_required_decimal(row.get(high_col), row_num=row_num, col_name="high")
        low_val = _parse_required_decimal(row.get(low_col), row_num=row_num, col_name="low")
        c = _parse_required_decimal(row.get(close_col), row_num=row_num, col_name="close")
        vol_raw = row.get(vol_col) if vol_col else None
        v = to_decimal((vol_raw or "0").strip() or "0")
        if o <= 0 or h <= 0 or low_val <= 0 or c <= 0 or v < 0:
            raise ValueError(f"Row {row_num} has non-positive price or negative volume")
        if h < max(o, c, low_val) or low_val > min(o, c, h):
            raise ValueError(
                f"Row {row_num} violates OHLC bounds (high < low or outside open/close)"
            )
        parsed.append(
            ParsedCandle(timestamp=ts, open=o, high=h, low=low_val, close=c, volume=v)
        )

    parsed.sort(key=lambda bar: bar.timestamp)
    return parsed


def _bar_pnl(
    *,
    direction: Literal["long", "short"],
    entry_price: Decimal,
    exit_price: Decimal,
    qty: Decimal,
    contract_size: Decimal,
    fees: Decimal,
    profit_calc_mode: ProfitCalcMode = "cfd",
    quote_to_account_rate: Decimal | None = None,
    quote_currency: str | None = None,
    base_currency: str | None = None,
    account_currency: str | None = None,
) -> tuple[Decimal, Decimal]:
    gross = _q8(
        calculate_leg_gross_pnl(
            entry_price=entry_price,
            exit_price=exit_price,
            qty=qty,
            contract_size=contract_size,
            direction=direction,
            profit_calc_mode=profit_calc_mode,
            quote_to_account_rate=quote_to_account_rate,
            quote_currency=quote_currency,
            base_currency=base_currency,
            account_currency=account_currency,
        )
    )
    return gross, _q8(gross - fees)


def _apply_slippage(
    raw_exit: Decimal,
    *,
    direction: Literal["long", "short"],
    slippage_points: Decimal,
) -> Decimal:
    """Apply adverse exit slippage against the closing side."""
    if slippage_points <= 0:
        return raw_exit
    return _q8(raw_exit - slippage_points if direction == "long" else raw_exit + slippage_points)


def _check_static_stop_target(
    *,
    bar: ParsedCandle,
    direction: Literal["long", "short"],
    stop_price: Decimal | None,
    target_price: Decimal | None,
    conservative_stop_first: bool,
) -> tuple[Literal["none", "stop", "target"], Decimal | None, bool]:
    if direction == "long":
        hit_stop = stop_price is not None and bar.low <= stop_price
        hit_target = target_price is not None and bar.high >= target_price
    else:
        hit_stop = stop_price is not None and bar.high >= stop_price
        hit_target = target_price is not None and bar.low <= target_price

    if hit_stop and hit_target:
        if conservative_stop_first:
            return "stop", stop_price, True
        return "target", target_price, True
    if hit_stop:
        return "stop", stop_price, False
    if hit_target:
        return "target", target_price, False
    return "none", None, False


def _update_trailing_stop(
    *,
    bar: ParsedCandle,
    direction: Literal["long", "short"],
    trailing_distance: Decimal,
    best_price: Decimal,
    active_stop: Decimal,
) -> tuple[Decimal, Decimal, bool]:
    """Update trailing stop watermark and report whether the bar hit the active trail."""
    if direction == "long":
        if bar.low <= active_stop:
            return best_price, active_stop, True
        new_best = max(best_price, bar.high)
        new_stop = max(active_stop, new_best - trailing_distance)
        return new_best, new_stop, False

    if bar.high >= active_stop:
        return best_price, active_stop, True
    new_best = min(best_price, bar.low)
    new_stop = min(active_stop, new_best + trailing_distance)
    return new_best, new_stop, False


def simulate_trade_replay(
    *,
    candles: Sequence[ParsedCandle],
    direction: Literal["long", "short"],
    open_time: datetime,
    entry_price: Decimal,
    qty: Decimal,
    contract_size: Decimal,
    actual_net_pnl: Decimal,
    actual_fees: Decimal,
    initial_planned_risk: Decimal | None,
    hypothetical_stop_price: Decimal | None = None,
    hypothetical_target_price: Decimal | None = None,
    trailing_stop_points: Decimal | None = None,
    slippage_points: Decimal = Decimal("0"),
    simulated_commission: Decimal | None = None,
    conservative_stop_first: bool = True,
    profit_calc_mode: ProfitCalcMode = "cfd",
    quote_to_account_rate: Decimal | None = None,
    quote_currency: str | None = None,
    base_currency: str | None = None,
    account_currency: str | None = None,
) -> SimulatedReplayResult:
    """Run deterministic candle-by-candle replay and what-if exit evaluation."""
    fees = simulated_commission if simulated_commission is not None else actual_fees
    actual_r = compute_r_multiple(
        net_pnl=actual_net_pnl,
        initial_planned_risk=initial_planned_risk,
        status="closed",
    )

    limitations = [
        "Bar-level OHLC only; intrabar tick sequence is unknown without licensed tick data.",
        "What-if exits are deterministic hypothetical simulations, not execution guarantees.",
    ]

    if not candles:
        return SimulatedReplayResult(
            bars=[],
            actual_net_pnl=actual_net_pnl,
            actual_r_multiple=actual_r,
            simulated_exit_time=None,
            simulated_exit_price=None,
            simulated_exit_reason="no_bars",
            simulated_gross_pnl=Decimal("0"),
            simulated_fees=fees,
            simulated_net_pnl=actual_net_pnl,
            simulated_r_multiple=actual_r,
            delta_net_pnl=Decimal("0"),
            bar_conflict_count=0,
            limitations=[*limitations, "No historical OHLC bars loaded for symbol/timeframe."],
        )

    bar_conflict_count = 0
    exited = False
    sim_exit_time: datetime | None = None
    sim_exit_price: Decimal | None = None
    sim_exit_reason: Literal["stop", "target", "trailing_stop", "end_of_window", "no_bars"] = (
        "end_of_window"
    )
    sim_gross = Decimal("0")
    sim_net = Decimal("0")

    trail_best = entry_price
    trail_stop: Decimal | None = None
    if trailing_stop_points is not None and trailing_stop_points > 0:
        trail_stop = (
            entry_price - trailing_stop_points
            if direction == "long"
            else entry_price + trailing_stop_points
        )

    output_bars: list[dict[str, Any]] = []
    for idx, bar in enumerate(candles):
        event: Literal["none", "stop", "target", "trailing_stop", "end_of_window"] = "none"
        mark_price = bar.close

        if not exited and bar.timestamp >= open_time:
            static_event, raw_trigger, conflict = _check_static_stop_target(
                bar=bar,
                direction=direction,
                stop_price=hypothetical_stop_price,
                target_price=hypothetical_target_price,
                conservative_stop_first=conservative_stop_first,
            )
            if conflict:
                bar_conflict_count += 1

            if static_event != "none" and raw_trigger is not None:
                exited = True
                event = static_event
                sim_exit_reason = static_event
                sim_exit_time = bar.timestamp
                sim_exit_price = _apply_slippage(
                    raw_trigger, direction=direction, slippage_points=slippage_points
                )
                mark_price = sim_exit_price
            elif trail_stop is not None and trailing_stop_points is not None:
                trail_best, trail_stop, trail_hit = _update_trailing_stop(
                    bar=bar,
                    direction=direction,
                    trailing_distance=trailing_stop_points,
                    best_price=trail_best,
                    active_stop=trail_stop,
                )
                if trail_hit:
                    exited = True
                    event = "trailing_stop"
                    sim_exit_reason = "trailing_stop"
                    sim_exit_time = bar.timestamp
                    sim_exit_price = _apply_slippage(
                        trail_stop, direction=direction, slippage_points=slippage_points
                    )
                    mark_price = sim_exit_price

        if exited and sim_exit_price is not None:
            gross_now, net_now = _bar_pnl(
                direction=direction,
                entry_price=entry_price,
                exit_price=sim_exit_price,
                qty=qty,
                contract_size=contract_size,
                fees=fees,
                profit_calc_mode=profit_calc_mode,
                quote_to_account_rate=quote_to_account_rate,
                quote_currency=quote_currency,
                base_currency=base_currency,
                account_currency=account_currency,
            )
        else:
            gross_now, net_now = _bar_pnl(
                direction=direction,
                entry_price=entry_price,
                exit_price=mark_price,
                qty=qty,
                contract_size=contract_size,
                fees=fees,
                profit_calc_mode=profit_calc_mode,
                quote_to_account_rate=quote_to_account_rate,
                quote_currency=quote_currency,
                base_currency=base_currency,
                account_currency=account_currency,
            )
            if idx == len(candles) - 1 and not exited:
                event = "end_of_window"
                sim_exit_time = bar.timestamp
                sim_exit_price = _apply_slippage(
                    bar.close, direction=direction, slippage_points=slippage_points
                )
                gross_now, net_now = _bar_pnl(
                    direction=direction,
                    entry_price=entry_price,
                    exit_price=sim_exit_price,
                    qty=qty,
                    contract_size=contract_size,
                    fees=fees,
                    profit_calc_mode=profit_calc_mode,
                    quote_to_account_rate=quote_to_account_rate,
                    quote_currency=quote_currency,
                    base_currency=base_currency,
                    account_currency=account_currency,
                )

        if idx == len(candles) - 1 or (exited and event != "none"):
            sim_gross = gross_now
            sim_net = net_now

        running_r = compute_r_multiple(
            net_pnl=net_now,
            initial_planned_risk=initial_planned_risk,
            status="closed",
        )
        output_bars.append(
            {
                "index": idx + 1,
                "timestamp": bar.timestamp,
                "open": bar.open,
                "high": bar.high,
                "low": bar.low,
                "close": bar.close,
                "volume": bar.volume,
                "running_pnl": net_now,
                "running_r": running_r,
                "triggered_event": event,
            }
        )

    if bar_conflict_count > 0:
        ordering = "stop-first (conservative)" if conservative_stop_first else "target-first"
        limitations.append(
            f"{bar_conflict_count} candle(s) hit both stop and target; resolved {ordering}."
        )

    sim_r = compute_r_multiple(
        net_pnl=sim_net,
        initial_planned_risk=initial_planned_risk,
        status="closed",
    )
    return SimulatedReplayResult(
        bars=output_bars,
        actual_net_pnl=_q8(actual_net_pnl),
        actual_r_multiple=actual_r,
        simulated_exit_time=sim_exit_time,
        simulated_exit_price=sim_exit_price,
        simulated_exit_reason=sim_exit_reason,
        simulated_gross_pnl=sim_gross,
        simulated_fees=_q8(fees),
        simulated_net_pnl=sim_net,
        simulated_r_multiple=sim_r,
        delta_net_pnl=_q8(sim_net - actual_net_pnl),
        bar_conflict_count=bar_conflict_count,
        limitations=limitations,
    )
