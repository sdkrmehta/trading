from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from bson import ObjectId

from app.core.decimal_utils import decimal_to_str, to_decimal, to_decimal128
from app.models.imports import (
    DecimalFormat,
    ImportBatchPublic,
    ImportComputedTotals,
    ImportPreset,
    ImportPreviewResponse,
    ImportRowPreview,
    StatementExpectedTotals,
)
from app.models.trade import PostTradeReview, PsychologyReport
from app.services.account_service import DomainError, get_user_account, parse_oid
from app.services.audit_service import record_audit_event
from app.services.import_parser import (
    NormalizedCashRow,
    NormalizedExecutionRow,
    ParsedTabularFile,
    build_cash_fingerprint,
    build_execution_fingerprint,
    detect_preset_and_mapping,
    parse_datetime_cell,
    parse_deal_entry_type,
    parse_decimal_cell,
    parse_side,
    parse_tabular_bytes,
)
from app.services.ledger_engine import (
    CALCULATION_VERSION,
    compute_r_multiple,
    reconstruct_roundtrips,
)


@dataclass(slots=True)
class _EvaluatedImport:
    parsed: ParsedTabularFile
    preset_used: Literal["exness_mt5_deals", "generic_executions", "generic_roundtrips"]
    mapping: dict[str, str]
    valid_executions: list[NormalizedExecutionRow]
    valid_cash: list[NormalizedCashRow]
    row_previews: list[ImportRowPreview]
    unknown_symbols: list[str]
    computed_totals: ImportComputedTotals
    reconciliation_warnings: list[str]


async def _load_symbol_lookup(db: Any, *, user_id: ObjectId) -> dict[str, dict[str, Any]]:
    global_docs = await db["instruments"].find({"scope": "global"}).to_list(length=500)
    user_docs = (
        await db["instruments"].find({"scope": "user", "user_id": user_id}).to_list(length=500)
    )
    lookup: dict[str, dict[str, Any]] = {}
    # User-defined instruments take precedence over global aliases if overlapping.
    for doc in [*global_docs, *user_docs]:
        lookup[str(doc["canonical_symbol"]).upper()] = doc
        for alias in doc.get("aliases", []):
            key = str(alias).strip().upper()
            if key and key not in lookup:
                lookup[key] = doc
    return lookup


async def _load_existing_keys(
    db: Any,
    *,
    user_id: ObjectId,
    account_oid: ObjectId,
) -> tuple[set[str], set[str], set[str]]:
    ex_docs = await db["executions"].find(
        {"user_id": user_id, "account_id": account_oid}
    ).to_list(length=50000)
    cash_docs = await db["cash_movements"].find(
        {"user_id": user_id, "account_id": account_oid}
    ).to_list(length=50000)

    ext_deal_ids = {
        str(d["external_deal_id"]) for d in ex_docs if d.get("external_deal_id")
    }
    exec_fingerprints = {
        str(d["source_fingerprint"]) for d in ex_docs if d.get("source_fingerprint")
    }
    cash_fingerprints = {
        str(d["source_fingerprint"]) for d in cash_docs if d.get("source_fingerprint")
    }
    return ext_deal_ids, exec_fingerprints, cash_fingerprints


def _cell(row: dict[str, Any], mapping: dict[str, str], canonical: str) -> Any:
    col = mapping.get(canonical)
    if not col:
        return None
    return row.get(col)


def _stringify_raw_row(row: dict[str, Any]) -> dict[str, str]:
    return {str(k): ("" if v is None else str(v)) for k, v in row.items()}


def _build_reconciliation_warnings(
    *,
    totals: ImportComputedTotals,
    unknown_symbols: list[str],
    expected: StatementExpectedTotals | None,
) -> list[str]:
    warnings: list[str] = []
    if unknown_symbols:
        warnings.append(
            f"Unknown symbols skipped ({len(unknown_symbols)}): {', '.join(unknown_symbols[:10])}"
        )
    if totals.error_rows > 0:
        warnings.append(f"{totals.error_rows} row(s) failed validation and were skipped.")
    if totals.duplicate_rows > 0:
        warnings.append(f"{totals.duplicate_rows} duplicate row(s) detected and skipped.")

    if expected is not None:
        tolerance = Decimal("0.02")
        computed_net = (
            totals.total_broker_pnl
            - totals.total_commission
            - totals.total_swap
            - totals.total_other_fees
        )
        if expected.expected_net_pnl is not None:
            diff = abs(computed_net - expected.expected_net_pnl)
            if diff > tolerance:
                warnings.append(
                    f"Net P&L discrepancy: file net={decimal_to_str(computed_net)} "
                    f"vs expected={decimal_to_str(expected.expected_net_pnl)}"
                )
        if expected.expected_commission is not None:
            diff = abs(totals.total_commission - expected.expected_commission)
            if diff > tolerance:
                warnings.append(
                    f"Commission discrepancy: file={decimal_to_str(totals.total_commission)} "
                    f"vs expected={decimal_to_str(expected.expected_commission)}"
                )
        if expected.expected_swap is not None:
            diff = abs(totals.total_swap - expected.expected_swap)
            if diff > tolerance:
                warnings.append(
                    f"Swap discrepancy: file={decimal_to_str(totals.total_swap)} "
                    f"vs expected={decimal_to_str(expected.expected_swap)}"
                )
        if expected.expected_cash_flow is not None:
            diff = abs(totals.total_cash_flow - expected.expected_cash_flow)
            if diff > tolerance:
                warnings.append(
                    f"Cash flow discrepancy: file={decimal_to_str(totals.total_cash_flow)} "
                    f"vs expected={decimal_to_str(expected.expected_cash_flow)}"
                )
    return warnings


async def _evaluate_import(
    db: Any,
    *,
    user_id: ObjectId,
    account_id: str,
    raw_bytes: bytes,
    filename: str,
    preset: ImportPreset,
    source_timezone: str,
    decimal_format: DecimalFormat,
    sheet_name: str | None = None,
    custom_mapping: dict[str, str] | None = None,
    expected_totals: StatementExpectedTotals | None = None,
) -> _EvaluatedImport:
    account = await get_user_account(db, user_id=user_id, account_id=account_id)
    parsed = parse_tabular_bytes(raw_bytes, filename=filename, sheet_name=sheet_name)
    detected_preset, suggested = detect_preset_and_mapping(parsed.headers, preset=preset)
    mapping = {**suggested, **(custom_mapping or {})}

    symbol_lookup = await _load_symbol_lookup(db, user_id=user_id)
    ext_deal_ids, exec_fps, cash_fps = await _load_existing_keys(
        db,
        user_id=user_id,
        account_oid=account["_id"],
    )

    valid_executions: list[NormalizedExecutionRow] = []
    valid_cash: list[NormalizedCashRow] = []
    previews: list[ImportRowPreview] = []
    unknown_symbols_set: set[str] = set()

    seen_deal_ids_in_file: set[str] = set()
    seen_fp_counts: dict[str, int] = {}
    duplicate_count = 0
    error_count = 0
    unknown_symbol_rows = 0

    total_comm = Decimal("0")
    total_swap = Decimal("0")
    total_other = Decimal("0")
    total_broker_pnl = Decimal("0")
    total_cash_flow = Decimal("0")

    for idx, row in enumerate(parsed.rows, start=1):
        raw_str_row = _stringify_raw_row(row)
        try:
            if detected_preset == "generic_roundtrips":
                sym_raw = str(_cell(row, mapping, "symbol") or "").strip().upper()
                if not sym_raw:
                    raise ValueError("Missing symbol")
                if sym_raw not in symbol_lookup:
                    unknown_symbols_set.add(sym_raw)
                    unknown_symbol_rows += 1
                    previews.append(
                        ImportRowPreview(
                            row_number=idx,
                            status="unknown_symbol",
                            symbol=sym_raw,
                            error=f"Unknown symbol: {sym_raw}",
                        )
                    )
                    continue

                open_dt = parse_datetime_cell(_cell(row, mapping, "open_time"), source_timezone)
                close_dt = parse_datetime_cell(_cell(row, mapping, "close_time"), source_timezone)
                dir_raw = str(_cell(row, mapping, "direction") or "").strip().lower()
                if dir_raw not in ("long", "short", "buy", "sell"):
                    raise ValueError(f"Unsupported direction: {dir_raw!r}")
                is_long = dir_raw in ("long", "buy")
                qty = parse_decimal_cell(_cell(row, mapping, "qty"), decimal_format)
                entry_px = parse_decimal_cell(_cell(row, mapping, "entry_price"), decimal_format)
                exit_px = parse_decimal_cell(_cell(row, mapping, "exit_price"), decimal_format)
                if qty <= 0 or entry_px < 0 or exit_px < 0:
                    raise ValueError("Quantity must be positive and prices non-negative")

                comm_raw = _cell(row, mapping, "commission")
                swap_raw = _cell(row, mapping, "swap")
                other_raw = _cell(row, mapping, "other_fees")
                tax_raw = _cell(row, mapping, "taxes")
                pnl_raw = _cell(row, mapping, "broker_reported_pnl")

                comm = (
                    abs(parse_decimal_cell(comm_raw, decimal_format))
                    if comm_raw not in (None, "")
                    else Decimal("0")
                )
                swap = (
                    parse_decimal_cell(swap_raw, decimal_format)
                    if swap_raw not in (None, "")
                    else Decimal("0")
                )
                other = (
                    abs(parse_decimal_cell(other_raw, decimal_format))
                    if other_raw not in (None, "")
                    else Decimal("0")
                )
                taxes = (
                    abs(parse_decimal_cell(tax_raw, decimal_format))
                    if tax_raw not in (None, "")
                    else Decimal("0")
                )
                broker_pnl = (
                    parse_decimal_cell(pnl_raw, decimal_format)
                    if pnl_raw not in (None, "")
                    else None
                )
                note = str(_cell(row, mapping, "note") or "").strip()

                base_sig = (
                    f"{account_id}|{open_dt.isoformat()}|{close_dt.isoformat()}|"
                    f"{sym_raw}|{qty}|{entry_px}|{exit_px}"
                )
                occ = seen_fp_counts.get(base_sig, 0)
                seen_fp_counts[base_sig] = occ + 1

                open_fp = build_execution_fingerprint(
                    account_id=account_id,
                    event_time=open_dt,
                    symbol=sym_raw,
                    side="buy" if is_long else "sell",
                    qty=qty,
                    price=entry_px,
                    commission=Decimal("0"),
                    swap=Decimal("0"),
                    broker_pnl=None,
                    occurrence_index=occ,
                )
                close_fp = build_execution_fingerprint(
                    account_id=account_id,
                    event_time=close_dt,
                    symbol=sym_raw,
                    side="sell" if is_long else "buy",
                    qty=qty,
                    price=exit_px,
                    commission=comm,
                    swap=swap,
                    broker_pnl=broker_pnl,
                    occurrence_index=occ,
                )

                if open_fp in exec_fps or close_fp in exec_fps:
                    duplicate_count += 1
                    previews.append(
                        ImportRowPreview(
                            row_number=idx,
                            status="duplicate",
                            symbol=sym_raw,
                            side="long" if is_long else "short",
                            qty=decimal_to_str(qty),
                            price=decimal_to_str(entry_px),
                            event_time_utc=open_dt.isoformat(),
                        )
                    )
                    continue

                pos_key_rt = f"csv-rt:{open_fp[:16]}"
                valid_executions.append(
                    NormalizedExecutionRow(
                        row_number=idx,
                        symbol=sym_raw,
                        side="buy" if is_long else "sell",
                        deal_entry_type="in",
                        qty=qty,
                        price=entry_px,
                        commission=Decimal("0"),
                        swap=Decimal("0"),
                        other_fees=Decimal("0"),
                        taxes=Decimal("0"),
                        broker_reported_pnl=None,
                        event_time=open_dt,
                        external_deal_id=None,
                        external_order_id=None,
                        position_key=pos_key_rt,
                        note=note,
                        source_fingerprint=open_fp,
                        raw_row=raw_str_row,
                    )
                )
                valid_executions.append(
                    NormalizedExecutionRow(
                        row_number=idx,
                        symbol=sym_raw,
                        side="sell" if is_long else "buy",
                        deal_entry_type="out",
                        qty=qty,
                        price=exit_px,
                        commission=comm,
                        swap=swap,
                        other_fees=other,
                        taxes=taxes,
                        broker_reported_pnl=broker_pnl,
                        event_time=close_dt,
                        external_deal_id=None,
                        external_order_id=None,
                        position_key=pos_key_rt,
                        note=note,
                        source_fingerprint=close_fp,
                        raw_row=raw_str_row,
                    )
                )
                total_comm += comm
                total_swap += swap
                total_other += other + taxes
                if broker_pnl is not None:
                    total_broker_pnl += broker_pnl
                previews.append(
                    ImportRowPreview(
                        row_number=idx,
                        status="valid",
                        symbol=sym_raw,
                        side="long" if is_long else "short",
                        qty=decimal_to_str(qty),
                        price=f"{decimal_to_str(entry_px)} -> {decimal_to_str(exit_px)}",
                        event_time_utc=close_dt.isoformat(),
                        commission=decimal_to_str(comm),
                        swap=decimal_to_str(swap),
                        broker_reported_pnl=(
                            decimal_to_str(broker_pnl) if broker_pnl is not None else None
                        ),
                    )
                )
                continue

            # Execution / MT5 deals preset
            ev_time = parse_datetime_cell(_cell(row, mapping, "event_time"), source_timezone)
            side_or_balance = parse_side(_cell(row, mapping, "side"))
            note = str(_cell(row, mapping, "note") or "").strip()

            if side_or_balance == "balance":
                pnl_raw = _cell(row, mapping, "broker_reported_pnl")
                amt_signed = parse_decimal_cell(pnl_raw, decimal_format)
                movement_type: Literal["deposit", "withdrawal"] = (
                    "deposit" if amt_signed >= 0 else "withdrawal"
                )
                amount = abs(amt_signed)
                if amount == 0:
                    continue
                cash_sig = f"{account_id}|{ev_time.isoformat()}|{movement_type}|{amount}|{note}"
                c_occ = seen_fp_counts.get(cash_sig, 0)
                seen_fp_counts[cash_sig] = c_occ + 1
                cash_fp = build_cash_fingerprint(
                    account_id=account_id,
                    event_time=ev_time,
                    movement_type=movement_type,
                    amount=amount,
                    notes=note,
                    occurrence_index=c_occ,
                )
                if cash_fp in cash_fps:
                    duplicate_count += 1
                    previews.append(
                        ImportRowPreview(
                            row_number=idx,
                            status="duplicate",
                            side=movement_type,
                            qty=decimal_to_str(amount),
                            event_time_utc=ev_time.isoformat(),
                        )
                    )
                    continue

                valid_cash.append(
                    NormalizedCashRow(
                        row_number=idx,
                        movement_type=movement_type,
                        amount=amount,
                        event_time=ev_time,
                        notes=note or "Imported broker balance operation",
                        source_fingerprint=cash_fp,
                        raw_row=raw_str_row,
                    )
                )
                total_cash_flow += amt_signed
                previews.append(
                    ImportRowPreview(
                        row_number=idx,
                        status="cash_movement",
                        side=movement_type,
                        qty=decimal_to_str(amount),
                        event_time_utc=ev_time.isoformat(),
                    )
                )
                continue

            sym_raw = str(_cell(row, mapping, "symbol") or "").strip().upper()
            if not sym_raw:
                raise ValueError("Missing symbol")
            if sym_raw not in symbol_lookup:
                unknown_symbols_set.add(sym_raw)
                unknown_symbol_rows += 1
                previews.append(
                    ImportRowPreview(
                        row_number=idx,
                        status="unknown_symbol",
                        symbol=sym_raw,
                        error=f"Unknown symbol: {sym_raw}",
                    )
                )
                continue

            qty = parse_decimal_cell(_cell(row, mapping, "qty"), decimal_format)
            price = parse_decimal_cell(_cell(row, mapping, "price"), decimal_format)
            if qty <= 0 or price < 0:
                raise ValueError("Quantity must be positive and price non-negative")

            comm_raw = _cell(row, mapping, "commission")
            swap_raw = _cell(row, mapping, "swap")
            other_raw = _cell(row, mapping, "other_fees")
            tax_raw = _cell(row, mapping, "taxes")
            pnl_raw = _cell(row, mapping, "broker_reported_pnl")

            if detected_preset == "exness_mt5_deals":
                # MT5 reports commission/swap as signed cash impacts (negative = cost paid)
                comm = (
                    -parse_decimal_cell(comm_raw, decimal_format)
                    if comm_raw not in (None, "")
                    else Decimal("0")
                )
                swap = (
                    -parse_decimal_cell(swap_raw, decimal_format)
                    if swap_raw not in (None, "")
                    else Decimal("0")
                )
                other = (
                    -parse_decimal_cell(other_raw, decimal_format)
                    if other_raw not in (None, "")
                    else Decimal("0")
                )
            else:
                comm = (
                    abs(parse_decimal_cell(comm_raw, decimal_format))
                    if comm_raw not in (None, "")
                    else Decimal("0")
                )
                swap = (
                    parse_decimal_cell(swap_raw, decimal_format)
                    if swap_raw not in (None, "")
                    else Decimal("0")
                )
                other = (
                    abs(parse_decimal_cell(other_raw, decimal_format))
                    if other_raw not in (None, "")
                    else Decimal("0")
                )

            taxes = (
                abs(parse_decimal_cell(tax_raw, decimal_format))
                if tax_raw not in (None, "")
                else Decimal("0")
            )
            broker_pnl = (
                parse_decimal_cell(pnl_raw, decimal_format)
                if pnl_raw not in (None, "")
                else None
            )

            deal_entry = parse_deal_entry_type(_cell(row, mapping, "deal_entry_type"))
            ext_deal = str(_cell(row, mapping, "external_deal_id") or "").strip() or None
            ext_order = str(_cell(row, mapping, "external_order_id") or "").strip() or None
            pos_key = str(_cell(row, mapping, "position_key") or "").strip() or None
            if pos_key is None and account["accounting_mode"] == "hedging":
                pos_key = ext_order or f"csv:{sym_raw}"

            sig_key = (
                f"{account_id}|{ev_time.isoformat()}|{sym_raw}|"
                f"{side_or_balance}|{qty}|{price}|{comm}|{swap}"
            )
            occ = seen_fp_counts.get(sig_key, 0)
            seen_fp_counts[sig_key] = occ + 1
            fp = build_execution_fingerprint(
                account_id=account_id,
                event_time=ev_time,
                symbol=sym_raw,
                side=side_or_balance,
                qty=qty,
                price=price,
                commission=comm,
                swap=swap,
                broker_pnl=broker_pnl,
                occurrence_index=occ,
            )

            is_dup = (
                (
                    ext_deal is not None
                    and (ext_deal in ext_deal_ids or ext_deal in seen_deal_ids_in_file)
                )
                or fp in exec_fps
            )
            if is_dup:
                duplicate_count += 1
                previews.append(
                    ImportRowPreview(
                        row_number=idx,
                        status="duplicate",
                        symbol=sym_raw,
                        side=side_or_balance,
                        qty=decimal_to_str(qty),
                        price=decimal_to_str(price),
                        event_time_utc=ev_time.isoformat(),
                    )
                )
                continue

            if ext_deal is not None:
                seen_deal_ids_in_file.add(ext_deal)

            valid_executions.append(
                NormalizedExecutionRow(
                    row_number=idx,
                    symbol=sym_raw,
                    side=side_or_balance,
                    deal_entry_type=deal_entry,
                    qty=qty,
                    price=price,
                    commission=comm,
                    swap=swap,
                    other_fees=other,
                    taxes=taxes,
                    broker_reported_pnl=broker_pnl,
                    event_time=ev_time,
                    external_deal_id=ext_deal,
                    external_order_id=ext_order,
                    position_key=pos_key,
                    note=note,
                    source_fingerprint=fp,
                    raw_row=raw_str_row,
                )
            )
            total_comm += comm
            total_swap += swap
            total_other += other + taxes
            if broker_pnl is not None:
                total_broker_pnl += broker_pnl
            previews.append(
                ImportRowPreview(
                    row_number=idx,
                    status="valid",
                    symbol=sym_raw,
                    side=side_or_balance,
                    qty=decimal_to_str(qty),
                    price=decimal_to_str(price),
                    event_time_utc=ev_time.isoformat(),
                    commission=decimal_to_str(comm),
                    swap=decimal_to_str(swap),
                    broker_reported_pnl=(
                        decimal_to_str(broker_pnl) if broker_pnl is not None else None
                    ),
                )
            )
        except Exception as exc:
            error_count += 1
            previews.append(
                ImportRowPreview(
                    row_number=idx,
                    status="error",
                    error=str(exc),
                )
            )

    unknown_symbols = sorted(unknown_symbols_set)
    totals = ImportComputedTotals(
        execution_rows=len(valid_executions),
        cash_movement_rows=len(valid_cash),
        duplicate_rows=duplicate_count,
        error_rows=error_count,
        unknown_symbol_rows=unknown_symbol_rows,
        total_commission=total_comm,
        total_swap=total_swap,
        total_other_fees=total_other,
        total_broker_pnl=total_broker_pnl,
        total_cash_flow=total_cash_flow,
    )
    warnings = _build_reconciliation_warnings(
        totals=totals,
        unknown_symbols=unknown_symbols,
        expected=expected_totals,
    )
    return _EvaluatedImport(
        parsed=parsed,
        preset_used=detected_preset,
        mapping=mapping,
        valid_executions=valid_executions,
        valid_cash=valid_cash,
        row_previews=previews,
        unknown_symbols=unknown_symbols,
        computed_totals=totals,
        reconciliation_warnings=warnings,
    )


async def preview_import(
    db: Any,
    *,
    user_id: ObjectId,
    account_id: str,
    raw_bytes: bytes,
    filename: str,
    preset: ImportPreset = "auto",
    source_timezone: str = "UTC",
    decimal_format: DecimalFormat = "dot",
    sheet_name: str | None = None,
    custom_mapping: dict[str, str] | None = None,
    expected_totals: StatementExpectedTotals | None = None,
) -> ImportPreviewResponse:
    evaluated = await _evaluate_import(
        db,
        user_id=user_id,
        account_id=account_id,
        raw_bytes=raw_bytes,
        filename=filename,
        preset=preset,
        source_timezone=source_timezone,
        decimal_format=decimal_format,
        sheet_name=sheet_name,
        custom_mapping=custom_mapping,
        expected_totals=expected_totals,
    )
    return ImportPreviewResponse(
        filename=evaluated.parsed.filename,
        file_hash=evaluated.parsed.file_hash,
        detected_preset=evaluated.preset_used,
        sheet_names=evaluated.parsed.sheet_names,
        selected_sheet=evaluated.parsed.selected_sheet,
        headers=evaluated.parsed.headers,
        suggested_mapping=evaluated.mapping,
        total_rows=len(evaluated.parsed.rows),
        unknown_symbols=evaluated.unknown_symbols,
        computed_totals=evaluated.computed_totals,
        reconciliation_warnings=evaluated.reconciliation_warnings,
        sample_rows=evaluated.row_previews[:50],
        raw_sample_rows=[_stringify_raw_row(r) for r in evaluated.parsed.rows[:10]],
    )


async def _reconstruct_csv_roundtrips_for_instrument(
    db: Any,
    *,
    user_id: ObjectId,
    account: dict[str, Any],
    instrument: dict[str, Any],
    batch_oid: ObjectId | None,
) -> int:
    """Re-reconstruct CSV-sourced roundtrips cleanly for one (account, instrument)."""
    acct_oid = account["_id"]
    inst_oid = instrument["_id"]

    # Remove prior non-manual CSV roundtrips for this (account, instrument) and rebuild from ledger.
    existing_csv_rts = await db["positions_roundtrips"].find(
        {
            "user_id": user_id,
            "account_id": acct_oid,
            "instrument_id": inst_oid,
            "provenance": "csv",
        }
    ).to_list(length=10000)

    # Index existing CSV roundtrips by (position_key or direction+open_time) to preserve
    # user journal notes, tags, plans, and screenshot links across incremental imports.
    preserved_by_key: dict[str, dict[str, Any]] = {}
    for old_rt in existing_csv_rts:
        key = (
            f"pk:{old_rt['position_key']}"
            if old_rt.get("position_key")
            else f"nt:{old_rt['direction']}:{old_rt['open_time'].isoformat()}"
        )
        preserved_by_key[key] = old_rt
        await db["positions_roundtrips"].delete_one({"_id": old_rt["_id"], "user_id": user_id})

    csv_execs = await db["executions"].find(
        {
            "user_id": user_id,
            "account_id": acct_oid,
            "instrument_id": inst_oid,
            "provenance": "csv",
        }
    ).to_list(length=50000)

    if not csv_execs:
        return 0

    reconstructed = reconstruct_roundtrips(
        csv_execs,
        contract_size=to_decimal(instrument["contract_size"]),
        accounting_mode=account["accounting_mode"],
        cost_basis_method=account["cost_basis_method"],
    )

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
            "provenance": "csv",
            "has_user_overrides": bool(prev.get("has_user_overrides", False)) if prev else False,
            "import_batch_id": prev.get("import_batch_id") if prev else batch_oid,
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


def batch_doc_to_public(doc: dict[str, Any]) -> ImportBatchPublic:
    ct = doc["computed_totals"]
    exp = doc.get("statement_expected_totals")
    return ImportBatchPublic(
        id=str(doc["_id"]),
        user_id=str(doc["user_id"]),
        account_id=str(doc["account_id"]),
        filename=doc["filename"],
        file_hash=doc["file_hash"],
        preset_used=doc["preset_used"],
        source_timezone=doc["source_timezone"],
        decimal_format=doc["decimal_format"],
        status=doc["status"],
        total_rows=doc["total_rows"],
        imported_executions_count=doc["imported_executions_count"],
        imported_cash_count=doc["imported_cash_count"],
        reconstructed_trades_count=doc["reconstructed_trades_count"],
        skipped_duplicate_count=doc["skipped_duplicate_count"],
        error_row_count=doc["error_row_count"],
        unknown_symbols=list(doc.get("unknown_symbols", [])),
        skipped_rows=[ImportRowPreview(**r) for r in doc.get("skipped_rows", [])],
        computed_totals=ImportComputedTotals(**ct),
        statement_expected_totals=StatementExpectedTotals(**exp) if exp else None,
        reconciliation_warnings=list(doc.get("reconciliation_warnings", [])),
        created_at=doc["created_at"],
        rolled_back_at=doc.get("rolled_back_at"),
    )


async def commit_import(
    db: Any,
    *,
    user_id: ObjectId,
    account_id: str,
    raw_bytes: bytes,
    filename: str,
    preset: ImportPreset = "auto",
    source_timezone: str = "UTC",
    decimal_format: DecimalFormat = "dot",
    sheet_name: str | None = None,
    custom_mapping: dict[str, str] | None = None,
    expected_totals: StatementExpectedTotals | None = None,
    request_id: str | None = None,
    ip_hash: str | None = None,
) -> ImportBatchPublic:
    account = await get_user_account(db, user_id=user_id, account_id=account_id)
    evaluated = await _evaluate_import(
        db,
        user_id=user_id,
        account_id=account_id,
        raw_bytes=raw_bytes,
        filename=filename,
        preset=preset,
        source_timezone=source_timezone,
        decimal_format=decimal_format,
        sheet_name=sheet_name,
        custom_mapping=custom_mapping,
        expected_totals=expected_totals,
    )
    symbol_lookup = await _load_symbol_lookup(db, user_id=user_id)
    batch_oid = ObjectId()
    now = datetime.now(UTC)

    affected_instruments: dict[ObjectId, dict[str, Any]] = {}

    for ex in evaluated.valid_executions:
        inst = symbol_lookup[ex.symbol]
        affected_instruments[inst["_id"]] = inst
        raw_json = json.dumps(ex.raw_row, sort_keys=True)
        await db["raw_broker_events"].insert_one(
            {
                "user_id": user_id,
                "account_id": account["_id"],
                "source_id": f"csv:{batch_oid}:{ex.row_number}:{ex.source_fingerprint[:12]}",
                "source_type": "csv_row",
                "event_time": ex.event_time,
                "payload_hash": hashlib.sha256(raw_json.encode("utf-8")).hexdigest(),
                "raw_payload": ex.raw_row,
                "import_batch_id": batch_oid,
                "created_at": now,
            }
        )
        exec_doc: dict[str, Any] = {
            "_id": ObjectId(),
            "user_id": user_id,
            "account_id": account["_id"],
            "instrument_id": inst["_id"],
            "symbol": inst["canonical_symbol"],
            "side": ex.side,
            "deal_entry_type": ex.deal_entry_type,
            "qty": to_decimal128(ex.qty),
            "price": to_decimal128(ex.price),
            "commission": to_decimal128(ex.commission),
            "swap": to_decimal128(ex.swap),
            "other_fees": to_decimal128(ex.other_fees),
            "taxes": to_decimal128(ex.taxes),
            "broker_reported_pnl": (
                to_decimal128(ex.broker_reported_pnl)
                if ex.broker_reported_pnl is not None
                else None
            ),
            "currency": account["account_currency"],
            "event_time": ex.event_time,
            "provenance": "csv",
            "import_batch_id": batch_oid,
            "source_fingerprint": ex.source_fingerprint,
            "position_key": ex.position_key,
            "note": ex.note,
            "created_at": now,
        }
        if ex.external_deal_id is not None:
            exec_doc["external_deal_id"] = ex.external_deal_id
        if ex.external_order_id is not None:
            exec_doc["external_order_id"] = ex.external_order_id
        await db["executions"].insert_one(exec_doc)

    for cm in evaluated.valid_cash:
        await db["cash_movements"].insert_one(
            {
                "user_id": user_id,
                "account_id": account["_id"],
                "movement_type": cm.movement_type,
                "amount": to_decimal128(cm.amount),
                "currency": account["account_currency"],
                "event_time": cm.event_time,
                "provenance": "csv",
                "import_batch_id": batch_oid,
                "source_fingerprint": cm.source_fingerprint,
                "notes": cm.notes,
                "created_at": now,
            }
        )

    reconstructed_count = 0
    for inst in affected_instruments.values():
        reconstructed_count += await _reconstruct_csv_roundtrips_for_instrument(
            db,
            user_id=user_id,
            account=account,
            instrument=inst,
            batch_oid=batch_oid,
        )

    skipped_rows = [
        r.model_dump()
        for r in evaluated.row_previews
        if r.status in ("duplicate", "error", "unknown_symbol")
    ][:100]

    ct = evaluated.computed_totals
    batch_doc: dict[str, Any] = {
        "_id": batch_oid,
        "user_id": user_id,
        "account_id": account["_id"],
        "filename": evaluated.parsed.filename,
        "file_hash": evaluated.parsed.file_hash,
        "preset_used": evaluated.preset_used,
        "source_timezone": source_timezone,
        "decimal_format": decimal_format,
        "column_mapping": evaluated.mapping,
        "status": "committed",
        "total_rows": len(evaluated.parsed.rows),
        "imported_executions_count": len(evaluated.valid_executions),
        "imported_cash_count": len(evaluated.valid_cash),
        "reconstructed_trades_count": reconstructed_count,
        "skipped_duplicate_count": ct.duplicate_rows,
        "error_row_count": ct.error_rows,
        "unknown_symbols": evaluated.unknown_symbols,
        "skipped_rows": skipped_rows,
        "affected_instrument_ids": list(affected_instruments.keys()),
        "computed_totals": {
            "execution_rows": ct.execution_rows,
            "cash_movement_rows": ct.cash_movement_rows,
            "duplicate_rows": ct.duplicate_rows,
            "error_rows": ct.error_rows,
            "unknown_symbol_rows": ct.unknown_symbol_rows,
            "total_commission": to_decimal128(ct.total_commission),
            "total_swap": to_decimal128(ct.total_swap),
            "total_other_fees": to_decimal128(ct.total_other_fees),
            "total_broker_pnl": to_decimal128(ct.total_broker_pnl),
            "total_cash_flow": to_decimal128(ct.total_cash_flow),
        },
        "statement_expected_totals": (
            {
                "expected_net_pnl": (
                    to_decimal128(expected_totals.expected_net_pnl)
                    if expected_totals.expected_net_pnl is not None
                    else None
                ),
                "expected_commission": (
                    to_decimal128(expected_totals.expected_commission)
                    if expected_totals.expected_commission is not None
                    else None
                ),
                "expected_swap": (
                    to_decimal128(expected_totals.expected_swap)
                    if expected_totals.expected_swap is not None
                    else None
                ),
                "expected_cash_flow": (
                    to_decimal128(expected_totals.expected_cash_flow)
                    if expected_totals.expected_cash_flow is not None
                    else None
                ),
            }
            if expected_totals is not None
            else None
        ),
        "reconciliation_warnings": evaluated.reconciliation_warnings,
        "created_at": now,
        "rolled_back_at": None,
    }
    await db["import_batches"].insert_one(batch_doc)
    await record_audit_event(
        db,
        user_id=user_id,
        action="import.committed",
        resource_type="import_batch",
        resource_id=str(batch_oid),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={
            "filename": evaluated.parsed.filename,
            "executions": len(evaluated.valid_executions),
            "cash_movements": len(evaluated.valid_cash),
            "duplicates_skipped": ct.duplicate_rows,
        },
    )
    return batch_doc_to_public(batch_doc)


async def list_import_batches(db: Any, *, user_id: ObjectId) -> list[ImportBatchPublic]:
    docs = (
        await db["import_batches"]
        .find({"user_id": user_id})
        .sort("created_at", -1)
        .to_list(length=100)
    )
    return [batch_doc_to_public(d) for d in docs]


async def rollback_import_batch(
    db: Any,
    *,
    user_id: ObjectId,
    batch_id: str,
    request_id: str | None = None,
    ip_hash: str | None = None,
) -> ImportBatchPublic:
    batch_oid = parse_oid(batch_id, "batch_id")
    batch = await db["import_batches"].find_one({"_id": batch_oid, "user_id": user_id})
    if batch is None:
        raise DomainError("Import batch not found", status_code=404)
    if batch["status"] == "rolled_back":
        raise DomainError("Import batch has already been rolled back", status_code=409)

    account = await get_user_account(
        db, user_id=user_id, account_id=str(batch["account_id"])
    )

    # Collect affected instrument IDs from executions belonging to this batch
    batch_execs = await db["executions"].find(
        {"user_id": user_id, "import_batch_id": batch_oid}
    ).to_list(length=50000)
    affected_inst_ids = {
        *(ex["instrument_id"] for ex in batch_execs),
        *batch.get("affected_instrument_ids", []),
    }

    for ex in batch_execs:
        await db["executions"].delete_one({"_id": ex["_id"], "user_id": user_id})

    batch_cash = await db["cash_movements"].find(
        {"user_id": user_id, "import_batch_id": batch_oid}
    ).to_list(length=50000)
    for cm in batch_cash:
        await db["cash_movements"].delete_one({"_id": cm["_id"], "user_id": user_id})

    # Reconstruct remaining CSV executions for every affected instrument cleanly
    for inst_oid in affected_inst_ids:
        inst = await db["instruments"].find_one({"_id": inst_oid})
        if inst is not None:
            await _reconstruct_csv_roundtrips_for_instrument(
                db,
                user_id=user_id,
                account=account,
                instrument=inst,
                batch_oid=None,
            )

    now = datetime.now(UTC)
    await db["import_batches"].update_one(
        {"_id": batch_oid, "user_id": user_id},
        {"$set": {"status": "rolled_back", "rolled_back_at": now}},
    )
    updated = await db["import_batches"].find_one({"_id": batch_oid, "user_id": user_id})
    if updated is None:
        raise DomainError("Import batch not found", status_code=404)

    await record_audit_event(
        db,
        user_id=user_id,
        action="import.rolled_back",
        resource_type="import_batch",
        resource_id=batch_id,
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"filename": batch["filename"]},
    )
    return batch_doc_to_public(updated)
