from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from app.core.decimal_utils import to_decimal

CALCULATION_VERSION = "1.0.0"
_QUANT_8 = Decimal("0.00000001")
_QUANT_4 = Decimal("0.0001")


def _q8(val: Decimal) -> Decimal:
    return val.quantize(_QUANT_8, rounding=ROUND_HALF_UP)


def _split_proportionally(
    total_amount: Decimal,
    part_qty: Decimal,
    whole_qty: Decimal,
) -> tuple[Decimal, Decimal]:
    """Split a monetary value across a reversal fill while preserving exact sum."""
    if whole_qty <= 0 or part_qty <= 0:
        return Decimal("0"), total_amount
    if part_qty >= whole_qty:
        return total_amount, Decimal("0")
    first_part = (total_amount * part_qty / whole_qty).quantize(_QUANT_8, rounding=ROUND_HALF_UP)
    second_part = total_amount - first_part
    return first_part, second_part


@dataclass(slots=True)
class ReconstructedRoundTrip:
    direction: Literal["long", "short"]
    status: Literal["open", "closed"]
    open_time: datetime
    close_time: datetime | None
    hold_duration_seconds: int | None
    total_entry_qty: Decimal
    total_exit_qty: Decimal
    remaining_qty: Decimal
    avg_entry_price: Decimal
    avg_exit_price: Decimal | None
    gross_pnl: Decimal
    commission: Decimal
    swap_financing: Decimal
    other_fees: Decimal
    taxes: Decimal
    net_pnl: Decimal
    broker_reported_pnl: Decimal | None
    is_breakeven: bool
    execution_ids: list[str]
    position_key: str | None = None


@dataclass(slots=True)
class _OpenLot:
    qty: Decimal
    price: Decimal


@dataclass(slots=True)
class _ActiveNettingRoundTrip:
    direction: Literal["long", "short"]
    open_time: datetime
    open_lots: deque[_OpenLot] = field(default_factory=deque)
    total_entry_qty: Decimal = Decimal("0")
    entry_notional: Decimal = Decimal("0")
    total_exit_qty: Decimal = Decimal("0")
    exit_notional: Decimal = Decimal("0")
    realized_gross_pnl: Decimal = Decimal("0")
    broker_pnl_sum: Decimal = Decimal("0")
    has_broker_pnl: bool = False
    commission: Decimal = Decimal("0")
    swap_financing: Decimal = Decimal("0")
    other_fees: Decimal = Decimal("0")
    taxes: Decimal = Decimal("0")
    execution_ids: list[str] = field(default_factory=list)
    last_exit_time: datetime | None = None


def _execution_sort_key(ex: Mapping[str, Any]) -> tuple[datetime, str]:
    return (ex["event_time"], str(ex["_id"]))


def _finalize_netting_roundtrip(
    state: _ActiveNettingRoundTrip,
    *,
    is_closed: bool,
) -> ReconstructedRoundTrip:
    remaining_qty = sum((lot.qty for lot in state.open_lots), Decimal("0"))
    avg_entry = _q8(state.entry_notional / state.total_entry_qty)
    avg_exit = (
        _q8(state.exit_notional / state.total_exit_qty)
        if state.total_exit_qty > 0
        else None
    )
    gross_pnl = _q8(state.broker_pnl_sum if state.has_broker_pnl else state.realized_gross_pnl)
    total_fees = state.commission + state.swap_financing + state.other_fees + state.taxes
    net_pnl = _q8(gross_pnl - total_fees)
    close_time = state.last_exit_time if is_closed else None
    hold_seconds = (
        max(0, int((close_time - state.open_time).total_seconds()))
        if close_time is not None
        else None
    )
    return ReconstructedRoundTrip(
        direction=state.direction,
        status="closed" if is_closed else "open",
        open_time=state.open_time,
        close_time=close_time,
        hold_duration_seconds=hold_seconds,
        total_entry_qty=_q8(state.total_entry_qty),
        total_exit_qty=_q8(state.total_exit_qty),
        remaining_qty=_q8(remaining_qty),
        avg_entry_price=avg_entry,
        avg_exit_price=avg_exit,
        gross_pnl=gross_pnl,
        commission=_q8(state.commission),
        swap_financing=_q8(state.swap_financing),
        other_fees=_q8(state.other_fees),
        taxes=_q8(state.taxes),
        net_pnl=net_pnl,
        broker_reported_pnl=_q8(state.broker_pnl_sum) if state.has_broker_pnl else None,
        is_breakeven=is_closed and net_pnl == Decimal("0"),
        execution_ids=list(state.execution_ids),
        position_key=None,
    )


def _reconstruct_hedging(
    sorted_executions: Sequence[Mapping[str, Any]],
    *,
    contract_size: Decimal,
) -> list[ReconstructedRoundTrip]:
    groups: dict[str, list[Mapping[str, Any]]] = {}
    for ex in sorted_executions:
        key = str(ex.get("position_key") or ex["_id"])
        groups.setdefault(key, []).append(ex)

    roundtrips: list[ReconstructedRoundTrip] = []
    for pos_key, fills in groups.items():
        first_side = fills[0]["side"]
        direction: Literal["long", "short"] = "long" if first_side == "buy" else "short"
        open_side = "buy" if direction == "long" else "sell"

        total_entry_qty = Decimal("0")
        entry_notional = Decimal("0")
        total_exit_qty = Decimal("0")
        exit_notional = Decimal("0")
        commission = Decimal("0")
        swap = Decimal("0")
        other_fees = Decimal("0")
        taxes = Decimal("0")
        broker_pnl_sum = Decimal("0")
        has_broker_pnl = False
        execution_ids: list[str] = []
        open_time = fills[0]["event_time"]
        last_exit_time: datetime | None = None

        for ex in fills:
            qty = to_decimal(ex["qty"])
            price = to_decimal(ex["price"])
            if qty <= 0 or price < 0:
                raise ValueError("Execution quantity must be positive and price non-negative")

            commission += to_decimal(ex.get("commission", "0"))
            swap += to_decimal(ex.get("swap", "0"))
            other_fees += to_decimal(ex.get("other_fees", "0"))
            taxes += to_decimal(ex.get("taxes", "0"))
            if ex.get("broker_reported_pnl") is not None:
                has_broker_pnl = True
                broker_pnl_sum += to_decimal(ex["broker_reported_pnl"])

            execution_ids.append(str(ex["_id"]))
            if ex["side"] == open_side and ex.get("deal_entry_type", "in") == "in":
                total_entry_qty += qty
                entry_notional += qty * price
            else:
                total_exit_qty += qty
                exit_notional += qty * price
                last_exit_time = ex["event_time"]

        if total_entry_qty <= 0:
            raise ValueError("Hedging position must include at least one opening fill")
        if total_exit_qty > total_entry_qty:
            raise ValueError("Closing quantity exceeds open hedging position quantity")

        remaining_qty = total_entry_qty - total_exit_qty
        avg_entry = _q8(entry_notional / total_entry_qty)
        avg_exit = _q8(exit_notional / total_exit_qty) if total_exit_qty > 0 else None

        if has_broker_pnl:
            gross_pnl = _q8(broker_pnl_sum)
        elif total_exit_qty > 0 and avg_exit is not None:
            sign = Decimal("1") if direction == "long" else Decimal("-1")
            gross_pnl = _q8((avg_exit - avg_entry) * total_exit_qty * contract_size * sign)
        else:
            gross_pnl = Decimal("0")

        total_fees = commission + swap + other_fees + taxes
        net_pnl = _q8(gross_pnl - total_fees)
        is_closed = remaining_qty == Decimal("0") and total_exit_qty > 0
        close_time = last_exit_time if is_closed else None
        hold_seconds = (
            max(0, int((close_time - open_time).total_seconds()))
            if close_time is not None
            else None
        )

        roundtrips.append(
            ReconstructedRoundTrip(
                direction=direction,
                status="closed" if is_closed else "open",
                open_time=open_time,
                close_time=close_time,
                hold_duration_seconds=hold_seconds,
                total_entry_qty=_q8(total_entry_qty),
                total_exit_qty=_q8(total_exit_qty),
                remaining_qty=_q8(remaining_qty),
                avg_entry_price=avg_entry,
                avg_exit_price=avg_exit,
                gross_pnl=gross_pnl,
                commission=_q8(commission),
                swap_financing=_q8(swap),
                other_fees=_q8(other_fees),
                taxes=_q8(taxes),
                net_pnl=net_pnl,
                broker_reported_pnl=_q8(broker_pnl_sum) if has_broker_pnl else None,
                is_breakeven=is_closed and net_pnl == Decimal("0"),
                execution_ids=execution_ids,
                position_key=pos_key,
            )
        )

    roundtrips.sort(key=lambda rt: rt.open_time)
    return roundtrips


def _reconstruct_netting(
    sorted_executions: Sequence[Mapping[str, Any]],
    *,
    contract_size: Decimal,
    cost_basis_method: Literal["weighted_avg", "fifo"],
) -> list[ReconstructedRoundTrip]:
    completed: list[ReconstructedRoundTrip] = []
    active: _ActiveNettingRoundTrip | None = None

    for ex in sorted_executions:
        ex_id = str(ex["_id"])
        ex_qty = to_decimal(ex["qty"])
        ex_price = to_decimal(ex["price"])
        if ex_qty <= 0 or ex_price < 0:
            raise ValueError("Execution quantity must be positive and price non-negative")

        ex_dir: Literal["long", "short"] = "long" if ex["side"] == "buy" else "short"
        comm = to_decimal(ex.get("commission", "0"))
        swap = to_decimal(ex.get("swap", "0"))
        other = to_decimal(ex.get("other_fees", "0"))
        taxes = to_decimal(ex.get("taxes", "0"))
        broker_pnl = (
            to_decimal(ex["broker_reported_pnl"])
            if ex.get("broker_reported_pnl") is not None
            else None
        )

        # Case 1: Flat -> open new round trip
        if active is None:
            active = _ActiveNettingRoundTrip(
                direction=ex_dir,
                open_time=ex["event_time"],
                open_lots=deque([_OpenLot(qty=ex_qty, price=ex_price)]),
                total_entry_qty=ex_qty,
                entry_notional=ex_qty * ex_price,
                commission=comm,
                swap_financing=swap,
                other_fees=other,
                taxes=taxes,
                execution_ids=[ex_id],
            )
            if broker_pnl is not None:
                active.has_broker_pnl = True
                active.broker_pnl_sum += broker_pnl
            continue

        # Case 2: Same direction -> scale-in
        if ex_dir == active.direction:
            active.open_lots.append(_OpenLot(qty=ex_qty, price=ex_price))
            active.total_entry_qty += ex_qty
            active.entry_notional += ex_qty * ex_price
            active.commission += comm
            active.swap_financing += swap
            active.other_fees += other
            active.taxes += taxes
            active.execution_ids.append(ex_id)
            if broker_pnl is not None:
                active.has_broker_pnl = True
                active.broker_pnl_sum += broker_pnl
            continue

        # Case 3: Opposite direction -> partial close, full close, or reversal
        open_qty = sum((lot.qty for lot in active.open_lots), Decimal("0"))
        close_qty = min(ex_qty, open_qty)
        reversal_qty = ex_qty - close_qty

        comm_close, comm_rev = _split_proportionally(comm, close_qty, ex_qty)
        swap_close, swap_rev = _split_proportionally(swap, close_qty, ex_qty)
        other_close, other_rev = _split_proportionally(other, close_qty, ex_qty)
        tax_close, tax_rev = _split_proportionally(taxes, close_qty, ex_qty)

        broker_close: Decimal | None = None
        broker_rev: Decimal | None = None
        if broker_pnl is not None:
            broker_close, broker_rev = _split_proportionally(broker_pnl, close_qty, ex_qty)
            active.has_broker_pnl = True
            active.broker_pnl_sum += broker_close

        sign = Decimal("1") if active.direction == "long" else Decimal("-1")

        if cost_basis_method == "weighted_avg":
            open_notional = sum((lot.qty * lot.price for lot in active.open_lots), Decimal("0"))
            avg_open_price = open_notional / open_qty
            active.realized_gross_pnl += (
                (ex_price - avg_open_price) * close_qty * contract_size * sign
            )
            remaining_after = open_qty - close_qty
            active.open_lots.clear()
            if remaining_after > 0:
                active.open_lots.append(_OpenLot(qty=remaining_after, price=avg_open_price))
        else:
            # FIFO lot matching
            to_consume = close_qty
            while to_consume > 0 and active.open_lots:
                head = active.open_lots[0]
                used = min(head.qty, to_consume)
                active.realized_gross_pnl += (ex_price - head.price) * used * contract_size * sign
                head.qty -= used
                to_consume -= used
                if head.qty == 0:
                    active.open_lots.popleft()

        active.total_exit_qty += close_qty
        active.exit_notional += close_qty * ex_price
        active.commission += comm_close
        active.swap_financing += swap_close
        active.other_fees += other_close
        active.taxes += tax_close
        active.execution_ids.append(ex_id)
        active.last_exit_time = ex["event_time"]

        remaining_open = sum((lot.qty for lot in active.open_lots), Decimal("0"))
        if remaining_open == 0:
            completed.append(_finalize_netting_roundtrip(active, is_closed=True))
            active = None

        if reversal_qty > 0:
            active = _ActiveNettingRoundTrip(
                direction=ex_dir,
                open_time=ex["event_time"],
                open_lots=deque([_OpenLot(qty=reversal_qty, price=ex_price)]),
                total_entry_qty=reversal_qty,
                entry_notional=reversal_qty * ex_price,
                commission=comm_rev,
                swap_financing=swap_rev,
                other_fees=other_rev,
                taxes=tax_rev,
                execution_ids=[ex_id],
            )
            if broker_rev is not None:
                active.has_broker_pnl = True
                active.broker_pnl_sum += broker_rev

    if active is not None:
        completed.append(_finalize_netting_roundtrip(active, is_closed=False))

    return completed


def reconstruct_roundtrips(
    executions: Sequence[Mapping[str, Any]],
    *,
    contract_size: Decimal,
    accounting_mode: Literal["hedging", "netting"],
    cost_basis_method: Literal["weighted_avg", "fifo"] = "weighted_avg",
) -> list[ReconstructedRoundTrip]:
    """Reconstruct deterministic round-trip trades from raw/normalized executions."""
    if not executions:
        return []
    if contract_size <= 0:
        raise ValueError("Instrument contract_size must be positive")

    sorted_executions = sorted(executions, key=_execution_sort_key)
    if accounting_mode == "hedging":
        return _reconstruct_hedging(sorted_executions, contract_size=contract_size)
    return _reconstruct_netting(
        sorted_executions,
        contract_size=contract_size,
        cost_basis_method=cost_basis_method,
    )


def compute_r_multiple(
    *,
    net_pnl: Decimal,
    initial_planned_risk: Decimal | None,
    status: Literal["open", "closed"],
) -> Decimal | None:
    """Compute realized R-multiple only for closed trades with positive initial planned risk."""
    if status != "closed" or initial_planned_risk is None or initial_planned_risk <= 0:
        return None
    return (net_pnl / initial_planned_risk).quantize(_QUANT_4, rounding=ROUND_HALF_UP)


def compute_expected_r(
    *,
    side: Literal["long", "short"],
    planned_entry: Decimal | None,
    planned_stop: Decimal | None,
    planned_target: Decimal | None,
) -> Decimal | None:
    """Compute planned reward-to-risk ratio from pre-trade plan levels."""
    if planned_entry is None or planned_stop is None or planned_target is None:
        return None
    if side == "long":
        risk = planned_entry - planned_stop
        reward = planned_target - planned_entry
    else:
        risk = planned_stop - planned_entry
        reward = planned_entry - planned_target
    if risk <= 0:
        return None
    return (reward / risk).quantize(_QUANT_4, rounding=ROUND_HALF_UP)
