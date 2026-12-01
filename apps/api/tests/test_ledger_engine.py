from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.services.ledger_engine import (
    compute_expected_r,
    compute_r_multiple,
    reconstruct_roundtrips,
)


def _ex(
    ex_id: str,
    *,
    side: str,
    qty: str,
    price: str,
    offset_min: int,
    deal_entry_type: str = "in",
    commission: str = "0",
    swap: str = "0",
    other_fees: str = "0",
    taxes: str = "0",
    broker_reported_pnl: str | None = None,
    position_key: str | None = None,
) -> dict[str, object]:
    return {
        "_id": ex_id,
        "side": side,
        "deal_entry_type": deal_entry_type,
        "qty": qty,
        "price": price,
        "commission": commission,
        "swap": swap,
        "other_fees": other_fees,
        "taxes": taxes,
        "broker_reported_pnl": broker_reported_pnl,
        "position_key": position_key,
        "event_time": datetime(2026, 12, 1, 9, 0, tzinfo=UTC) + timedelta(minutes=offset_min),
    }


def test_hedging_concurrent_positions_and_partial_closes() -> None:
    fills = [
        _ex("e1", side="buy", qty="1.0", price="1.0800", offset_min=0, position_key="pos-1"),
        _ex("e2", side="sell", qty="0.5", price="1.0850", offset_min=10, position_key="pos-2"),
        _ex(
            "e3",
            side="sell",
            qty="0.4",
            price="1.0900",
            offset_min=20,
            deal_entry_type="out",
            commission="2.00",
            position_key="pos-1",
        ),
        _ex(
            "e4",
            side="sell",
            qty="0.6",
            price="1.0850",
            offset_min=30,
            deal_entry_type="out",
            commission="3.00",
            swap="1.50",
            position_key="pos-1",
        ),
    ]
    rts = reconstruct_roundtrips(
        fills,
        contract_size=Decimal("100000"),
        accounting_mode="hedging",
    )
    assert len(rts) == 2

    pos1, pos2 = rts[0], rts[1]
    assert pos1.direction == "long"
    assert pos1.status == "closed"
    assert pos1.avg_entry_price == Decimal("1.08")
    assert pos1.avg_exit_price == Decimal("1.087")
    assert pos1.gross_pnl == Decimal("700")
    assert pos1.commission == Decimal("5")
    assert pos1.swap_financing == Decimal("1.5")
    assert pos1.net_pnl == Decimal("693.5")

    assert pos2.direction == "short"
    assert pos2.status == "open"
    assert pos2.remaining_qty == Decimal("0.5")


def test_netting_weighted_avg_vs_fifo_on_scale_in_and_partial_exit() -> None:
    # Out-of-order input to also verify deterministic chronological sorting.
    fills = [
        _ex("e3", side="sell", qty="10", price="120", offset_min=20, deal_entry_type="out"),
        _ex("e1", side="buy", qty="10", price="100", offset_min=0, deal_entry_type="in"),
        _ex("e2", side="buy", qty="10", price="110", offset_min=10, deal_entry_type="in"),
    ]

    wa_rts = reconstruct_roundtrips(
        fills,
        contract_size=Decimal("1"),
        accounting_mode="netting",
        cost_basis_method="weighted_avg",
    )
    assert len(wa_rts) == 1
    assert wa_rts[0].status == "open"
    assert wa_rts[0].remaining_qty == Decimal("10")
    # Weighted avg open = 105; closing 10 @ 120 => 150 realized
    assert wa_rts[0].gross_pnl == Decimal("150")

    fifo_rts = reconstruct_roundtrips(
        fills,
        contract_size=Decimal("1"),
        accounting_mode="netting",
        cost_basis_method="fifo",
    )
    assert len(fifo_rts) == 1
    assert fifo_rts[0].status == "open"
    assert fifo_rts[0].remaining_qty == Decimal("10")
    # FIFO consumes first lot @ 100; closing 10 @ 120 => 200 realized
    assert fifo_rts[0].gross_pnl == Decimal("200")


def test_netting_reversal_splits_fees_exactly_without_losing_pennies() -> None:
    fills = [
        _ex("e1", side="buy", qty="1.0", price="1.0800", offset_min=0, commission="3.00"),
        _ex("e2", side="sell", qty="3.0", price="1.0900", offset_min=15, commission="10.00"),
    ]
    rts = reconstruct_roundtrips(
        fills,
        contract_size=Decimal("100000"),
        accounting_mode="netting",
        cost_basis_method="weighted_avg",
    )
    assert len(rts) == 2

    closed_long, open_short = rts[0], rts[1]
    assert closed_long.status == "closed"
    assert closed_long.direction == "long"
    assert closed_long.total_exit_qty == Decimal("1")
    assert closed_long.gross_pnl == Decimal("1000")

    assert open_short.status == "open"
    assert open_short.direction == "short"
    assert open_short.total_entry_qty == Decimal("2")
    assert open_short.avg_entry_price == Decimal("1.09")

    # Commission split across reversal must sum to exact 13.00 (3.00 + 10.00)
    assert closed_long.commission + open_short.commission == Decimal("13.00")


def test_broker_reported_pnl_is_preserved_over_formula() -> None:
    fills = [
        _ex("e1", side="buy", qty="1", price="2000.00", offset_min=0, position_key="b1"),
        _ex(
            "e2",
            side="sell",
            qty="1",
            price="2010.00",
            offset_min=5,
            commission="7.00",
            broker_reported_pnl="995.50",
            position_key="b1",
        ),
    ]
    rts = reconstruct_roundtrips(
        fills,
        contract_size=Decimal("100"),
        accounting_mode="hedging",
    )
    assert rts[0].gross_pnl == Decimal("995.5")
    assert rts[0].broker_reported_pnl == Decimal("995.5")
    assert rts[0].net_pnl == Decimal("988.5")


def test_r_multiple_and_expected_r_guardrails() -> None:
    assert (
        compute_r_multiple(
            net_pnl=Decimal("250"),
            initial_planned_risk=Decimal("100"),
            status="closed",
        )
        == Decimal("2.5000")
    )
    assert (
        compute_r_multiple(
            net_pnl=Decimal("250"),
            initial_planned_risk=Decimal("0"),
            status="closed",
        )
        is None
    )
    assert (
        compute_r_multiple(
            net_pnl=Decimal("250"),
            initial_planned_risk=Decimal("100"),
            status="open",
        )
        is None
    )
    assert (
        compute_expected_r(
            side="long",
            planned_entry=Decimal("100"),
            planned_stop=Decimal("95"),
            planned_target=Decimal("115"),
        )
        == Decimal("3.0000")
    )
    with pytest.raises(ValueError):
        reconstruct_roundtrips(
            [
                _ex("e1", side="buy", qty="1", price="10", offset_min=0, position_key="p1"),
                _ex("e2", side="sell", qty="2", price="11", offset_min=5, position_key="p1"),
            ],
            contract_size=Decimal("1"),
            accounting_mode="hedging",
        )
