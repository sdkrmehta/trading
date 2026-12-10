from __future__ import annotations

from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from app.core.decimal_utils import to_decimal
from app.models.instrument import ProfitCalcMode

CALCULATION_VERSION = "1.0.0"
_QUANT_8 = Decimal("0.00000001")
_QUANT_4 = Decimal("0.0001")

_LINEAR_MULTIPLIER_MODES: frozenset[ProfitCalcMode] = frozenset(
    {"forex", "cfd", "futures", "stock", "option", "crypto_spot", "crypto_perp"}
)


def calculate_leg_gross_pnl(
    *,
    entry_price: Decimal,
    exit_price: Decimal,
    qty: Decimal,
    contract_size: Decimal,
    direction: Literal["long", "short"],
    profit_calc_mode: ProfitCalcMode = "cfd",
    quote_to_account_rate: Decimal | None = None,
    quote_currency: str | None = None,
    base_currency: str | None = None,
    account_currency: str | None = None,
) -> Decimal:
    """Compute gross P&L using explicit asset profit_calc_mode and quote-to-account conversion."""
    if profit_calc_mode not in _LINEAR_MULTIPLIER_MODES:
        raise ValueError(f"Unsupported profit_calc_mode: {profit_calc_mode}")

    sign = Decimal("1") if direction == "long" else Decimal("-1")
    q_ccy = quote_currency.strip().upper() if quote_currency else None
    b_ccy = base_currency.strip().upper() if base_currency else None
    a_ccy = account_currency.strip().upper() if account_currency else None

    if (
        profit_calc_mode == "crypto_perp"
        and b_ccy
        and a_ccy
        and q_ccy
        and b_ccy == a_ccy != q_ccy
        and entry_price > 0
        and exit_price > 0
    ):
        # Inverse coin-margined perpetual contract settled in base asset
        return qty * contract_size * sign * (
            (Decimal("1") / entry_price) - (Decimal("1") / exit_price)
        )

    quote_pnl = (exit_price - entry_price) * qty * contract_size * sign
    if quote_to_account_rate is not None:
        return quote_pnl * quote_to_account_rate
    if (
        profit_calc_mode == "forex"
        and b_ccy
        and a_ccy
        and q_ccy
        and b_ccy == a_ccy != q_ccy
        and exit_price > 0
    ):
        return quote_pnl / exit_price
    return quote_pnl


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
    quote_to_account_rate: Decimal | None = None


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
    opening_broker_pnl_sum: Decimal = Decimal("0")
    closing_legs_count: int = 0
    closing_legs_with_pnl: int = 0
    commission: Decimal = Decimal("0")
    swap_financing: Decimal = Decimal("0")
    other_fees: Decimal = Decimal("0")
    taxes: Decimal = Decimal("0")
    execution_ids: list[str] = field(default_factory=list)
    last_exit_time: datetime | None = None
    last_quote_rate: Decimal | None = None


def _execution_sort_key(ex: Mapping[str, Any]) -> tuple[datetime, int, str]:
    entry_type = str(ex.get("deal_entry_type") or "in").lower()
    entry_priority = 0 if entry_type in ("in", "inout") else 1
    return (ex["event_time"], entry_priority, str(ex["_id"]))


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
    has_broker_pnl = (
        state.closing_legs_count > 0
        and state.closing_legs_with_pnl == state.closing_legs_count
    )
    total_broker_pnl = state.broker_pnl_sum + state.opening_broker_pnl_sum
    gross_pnl = _q8(total_broker_pnl if has_broker_pnl else state.realized_gross_pnl)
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
        broker_reported_pnl=_q8(total_broker_pnl) if has_broker_pnl else None,
        is_breakeven=is_closed and net_pnl == Decimal("0"),
        execution_ids=list(state.execution_ids),
        position_key=None,
        quote_to_account_rate=state.last_quote_rate,
    )


def _reconstruct_hedging(
    sorted_executions: Sequence[Mapping[str, Any]],
    *,
    contract_size: Decimal,
    profit_calc_mode: ProfitCalcMode = "cfd",
    quote_to_account_rate: Decimal | None = None,
    quote_currency: str | None = None,
    base_currency: str | None = None,
    account_currency: str | None = None,
    resolve_quote_rate: Callable[[datetime], Decimal | None] | None = None,
) -> list[ReconstructedRoundTrip]:
    groups: dict[str, list[Mapping[str, Any]]] = {}
    for ex in sorted_executions:
        key = str(ex.get("position_key") or ex["_id"])
        groups.setdefault(key, []).append(ex)

    roundtrips: list[ReconstructedRoundTrip] = []
    for pos_key, fills in groups.items():
        open_candidates = [f for f in fills if f.get("deal_entry_type", "in") == "in"]
        anchor_fill = open_candidates[0] if open_candidates else fills[0]
        first_side = anchor_fill["side"]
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
        opening_broker_pnl = Decimal("0")
        closing_broker_pnl = Decimal("0")
        closing_fills_count = 0
        closing_fills_with_pnl = 0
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

            execution_ids.append(str(ex["_id"]))
            is_open_fill = ex["side"] == open_side and ex.get("deal_entry_type", "in") == "in"
            raw_broker_pnl = ex.get("broker_reported_pnl")
            if is_open_fill:
                total_entry_qty += qty
                entry_notional += qty * price
                if raw_broker_pnl is not None:
                    opening_broker_pnl += to_decimal(raw_broker_pnl)
            else:
                total_exit_qty += qty
                exit_notional += qty * price
                last_exit_time = ex["event_time"]
                closing_fills_count += 1
                if raw_broker_pnl is not None:
                    closing_fills_with_pnl += 1
                    closing_broker_pnl += to_decimal(raw_broker_pnl)

        if total_entry_qty <= 0:
            raise ValueError("Hedging position must include at least one opening fill")
        if total_exit_qty > total_entry_qty:
            raise ValueError("Closing quantity exceeds open hedging position quantity")

        remaining_qty = total_entry_qty - total_exit_qty
        avg_entry = _q8(entry_notional / total_entry_qty)
        avg_exit = _q8(exit_notional / total_exit_qty) if total_exit_qty > 0 else None

        has_broker_pnl = (
            closing_fills_count > 0 and closing_fills_with_pnl == closing_fills_count
        )
        total_broker_pnl = opening_broker_pnl + closing_broker_pnl
        eff_q_rate = (
            resolve_quote_rate(last_exit_time or open_time)
            if resolve_quote_rate is not None
            else quote_to_account_rate
        )

        if has_broker_pnl:
            gross_pnl = _q8(total_broker_pnl)
        elif total_exit_qty > 0 and avg_exit is not None:
            gross_pnl = _q8(
                calculate_leg_gross_pnl(
                    entry_price=avg_entry,
                    exit_price=avg_exit,
                    qty=total_exit_qty,
                    contract_size=contract_size,
                    direction=direction,
                    profit_calc_mode=profit_calc_mode,
                    quote_to_account_rate=eff_q_rate,
                    quote_currency=quote_currency,
                    base_currency=base_currency,
                    account_currency=account_currency,
                )
            )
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
                broker_reported_pnl=_q8(total_broker_pnl) if has_broker_pnl else None,
                is_breakeven=is_closed and net_pnl == Decimal("0"),
                execution_ids=execution_ids,
                position_key=pos_key,
                quote_to_account_rate=eff_q_rate,
            )
        )

    roundtrips.sort(key=lambda rt: rt.open_time)
    return roundtrips


def _reconstruct_netting(
    sorted_executions: Sequence[Mapping[str, Any]],
    *,
    contract_size: Decimal,
    cost_basis_method: Literal["weighted_avg", "fifo"],
    profit_calc_mode: ProfitCalcMode = "cfd",
    quote_to_account_rate: Decimal | None = None,
    quote_currency: str | None = None,
    base_currency: str | None = None,
    account_currency: str | None = None,
    resolve_quote_rate: Callable[[datetime], Decimal | None] | None = None,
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
                active.opening_broker_pnl_sum += broker_pnl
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
                active.opening_broker_pnl_sum += broker_pnl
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
        active.closing_legs_count += 1
        if broker_pnl is not None:
            broker_close, broker_rev = _split_proportionally(broker_pnl, close_qty, ex_qty)
            active.closing_legs_with_pnl += 1
            active.broker_pnl_sum += broker_close

        eff_q_rate = (
            resolve_quote_rate(ex["event_time"])
            if resolve_quote_rate is not None
            else quote_to_account_rate
        )
        active.last_quote_rate = eff_q_rate

        if cost_basis_method == "weighted_avg":
            open_notional = sum((lot.qty * lot.price for lot in active.open_lots), Decimal("0"))
            avg_open_price = open_notional / open_qty
            active.realized_gross_pnl += calculate_leg_gross_pnl(
                entry_price=avg_open_price,
                exit_price=ex_price,
                qty=close_qty,
                contract_size=contract_size,
                direction=active.direction,
                profit_calc_mode=profit_calc_mode,
                quote_to_account_rate=eff_q_rate,
                quote_currency=quote_currency,
                base_currency=base_currency,
                account_currency=account_currency,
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
                active.realized_gross_pnl += calculate_leg_gross_pnl(
                    entry_price=head.price,
                    exit_price=ex_price,
                    qty=used,
                    contract_size=contract_size,
                    direction=active.direction,
                    profit_calc_mode=profit_calc_mode,
                    quote_to_account_rate=eff_q_rate,
                    quote_currency=quote_currency,
                    base_currency=base_currency,
                    account_currency=account_currency,
                )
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
                active.opening_broker_pnl_sum += broker_rev

    if active is not None:
        if active.last_quote_rate is None and resolve_quote_rate is not None:
            active.last_quote_rate = resolve_quote_rate(active.open_time)
        completed.append(_finalize_netting_roundtrip(active, is_closed=False))

    return completed


def reconstruct_roundtrips(
    executions: Sequence[Mapping[str, Any]],
    *,
    contract_size: Decimal,
    accounting_mode: Literal["hedging", "netting"],
    cost_basis_method: Literal["weighted_avg", "fifo"] = "weighted_avg",
    profit_calc_mode: ProfitCalcMode = "cfd",
    quote_to_account_rate: Decimal | None = None,
    quote_currency: str | None = None,
    base_currency: str | None = None,
    account_currency: str | None = None,
    resolve_quote_rate: Callable[[datetime], Decimal | None] | None = None,
) -> list[ReconstructedRoundTrip]:
    """Reconstruct deterministic round-trip trades from raw/normalized executions."""
    if not executions:
        return []
    if contract_size <= 0:
        raise ValueError("Instrument contract_size must be positive")

    sorted_executions = sorted(executions, key=_execution_sort_key)
    if accounting_mode == "hedging":
        return _reconstruct_hedging(
            sorted_executions,
            contract_size=contract_size,
            profit_calc_mode=profit_calc_mode,
            quote_to_account_rate=quote_to_account_rate,
            quote_currency=quote_currency,
            base_currency=base_currency,
            account_currency=account_currency,
            resolve_quote_rate=resolve_quote_rate,
        )
    return _reconstruct_netting(
        sorted_executions,
        contract_size=contract_size,
        cost_basis_method=cost_basis_method,
        profit_calc_mode=profit_calc_mode,
        quote_to_account_rate=quote_to_account_rate,
        quote_currency=quote_currency,
        base_currency=base_currency,
        account_currency=account_currency,
        resolve_quote_rate=resolve_quote_rate,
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
