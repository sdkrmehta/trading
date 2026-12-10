from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app.core.decimal_utils import decimal_to_str, to_decimal, to_decimal128
from app.models.plan import ChecklistResponseItem
from app.models.trade import (
    BulkTradeUpdateRequest,
    BulkTradeUpdateResponse,
    ExecutionInput,
    ExecutionPublic,
    ManualTradeCreateRequest,
    PostTradeReview,
    PsychologyReport,
    StrategyGroupCreateRequest,
    StrategyGroupPublic,
    TradeCommentCreateRequest,
    TradeCommentPublic,
    TradeListResponse,
    TradeRoundTripPublic,
    TradeTagItem,
    TradeUpdateRequest,
)
from app.services.account_service import DomainError, get_user_account, parse_oid
from app.services.audit_service import record_audit_event
from app.services.fx_service import (
    compute_excursion_metrics,
    load_fx_resolver,
    resolve_quote_to_account_rate,
)
from app.services.instrument_service import get_instrument_for_user
from app.services.ledger_engine import (
    CALCULATION_VERSION,
    ReconstructedRoundTrip,
    compute_r_multiple,
    reconstruct_roundtrips,
)
from app.services.strategy_service import get_user_strategy


def execution_doc_to_public(doc: dict[str, Any]) -> ExecutionPublic:
    return ExecutionPublic(
        id=str(doc["_id"]),
        account_id=str(doc["account_id"]),
        instrument_id=str(doc["instrument_id"]),
        symbol=doc["symbol"],
        side=doc["side"],
        deal_entry_type=doc["deal_entry_type"],
        qty=doc["qty"],
        price=doc["price"],
        commission=doc.get("commission", "0"),
        swap=doc.get("swap", "0"),
        other_fees=doc.get("other_fees", "0"),
        taxes=doc.get("taxes", "0"),
        broker_reported_pnl=doc.get("broker_reported_pnl"),
        currency=doc["currency"],
        event_time=doc["event_time"],
        provenance=doc["provenance"],
        position_key=doc.get("position_key"),
        note=doc.get("note", ""),
    )


def roundtrip_doc_to_public(doc: dict[str, Any]) -> TradeRoundTripPublic:
    psych = doc.get("psychology") or {}
    review = doc.get("post_trade_review") or {}
    return TradeRoundTripPublic(
        id=str(doc["_id"]),
        user_id=str(doc["user_id"]),
        account_id=str(doc["account_id"]),
        instrument_id=str(doc["instrument_id"]),
        symbol=doc["symbol"],
        asset_class=doc["asset_class"],
        accounting_mode=doc["accounting_mode"],
        cost_basis_method=doc["cost_basis_method"],
        direction=doc["direction"],
        status=doc["status"],
        open_time=doc["open_time"],
        close_time=doc.get("close_time"),
        hold_duration_seconds=doc.get("hold_duration_seconds"),
        total_entry_qty=doc["total_entry_qty"],
        total_exit_qty=doc["total_exit_qty"],
        remaining_qty=doc["remaining_qty"],
        avg_entry_price=doc["avg_entry_price"],
        avg_exit_price=doc.get("avg_exit_price"),
        planned_stop=doc.get("planned_stop"),
        planned_target=doc.get("planned_target"),
        initial_planned_risk=doc.get("initial_planned_risk"),
        mae_price=doc.get("mae_price"),
        mfe_price=doc.get("mfe_price"),
        mae_amount=doc.get("mae_amount"),
        mfe_amount=doc.get("mfe_amount"),
        mae_r=doc.get("mae_r"),
        mfe_r=doc.get("mfe_r"),
        strategy_group_id=(
            str(doc["strategy_group_id"]) if doc.get("strategy_group_id") is not None else None
        ),
        strategy_group_name=doc.get("strategy_group_name"),
        strategy_group_type=doc.get("strategy_group_type"),
        gross_pnl=doc["gross_pnl"],
        commission=doc["commission"],
        swap_financing=doc["swap_financing"],
        other_fees=doc["other_fees"],
        taxes=doc["taxes"],
        net_pnl=doc["net_pnl"],
        broker_reported_pnl=doc.get("broker_reported_pnl"),
        r_multiple=doc.get("r_multiple"),
        is_breakeven=bool(doc.get("is_breakeven", False)),
        currency=doc["currency"],
        provenance=doc["provenance"],
        has_user_overrides=bool(doc.get("has_user_overrides", False)),
        calculation_version=doc.get("calculation_version", CALCULATION_VERSION),
        trade_plan_id=str(doc["trade_plan_id"]) if doc.get("trade_plan_id") is not None else None,
        strategy_id=str(doc["strategy_id"]) if doc.get("strategy_id") is not None else None,
        strategy_version=doc.get("strategy_version"),
        setup=doc.get("setup", ""),
        timeframe=doc.get("timeframe", ""),
        notes=doc.get("notes", ""),
        tags=[TradeTagItem(**t) for t in doc.get("tags", [])],
        checklist_responses=[
            ChecklistResponseItem(**c) for c in doc.get("checklist_responses", [])
        ],
        psychology=PsychologyReport(**psych),
        post_trade_review=PostTradeReview(**review),
        in_trade_comments=[
            TradeCommentPublic(**c) for c in doc.get("in_trade_comments", [])
        ],
        execution_ids=[str(eid) for eid in doc.get("execution_ids", [])],
        screenshot_count=int(doc.get("screenshot_count", 0)),
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


async def _upsert_tag_definitions(
    db: Any,
    *,
    user_id: ObjectId,
    tags: list[TradeTagItem],
) -> None:
    now = datetime.now(UTC)
    for tag in tags:
        clean_val = tag.value.strip()
        if not clean_val:
            continue
        existing = await db["tag_definitions"].find_one(
            {"user_id": user_id, "tag_type": tag.tag_type, "value": clean_val}
        )
        if existing is None:
            try:
                await db["tag_definitions"].insert_one(
                    {
                        "user_id": user_id,
                        "tag_type": tag.tag_type,
                        "value": clean_val,
                        "created_at": now,
                    }
                )
            except DuplicateKeyError:
                continue


def _build_execution_docs(
    *,
    user_id: ObjectId,
    account: dict[str, Any],
    instrument: dict[str, Any],
    inputs: list[ExecutionInput],
    position_key: str | None,
) -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    docs: list[dict[str, Any]] = []
    for item in inputs:
        event_time = item.event_time
        if event_time.tzinfo is None:
            event_time = event_time.replace(tzinfo=UTC)
        docs.append(
            {
                "_id": ObjectId(),
                "user_id": user_id,
                "account_id": account["_id"],
                "instrument_id": instrument["_id"],
                "symbol": instrument["canonical_symbol"],
                "side": item.side,
                "deal_entry_type": item.deal_entry_type,
                "qty": to_decimal128(item.qty),
                "price": to_decimal128(item.price),
                "commission": to_decimal128(item.commission),
                "swap": to_decimal128(item.swap),
                "other_fees": to_decimal128(item.other_fees),
                "taxes": to_decimal128(item.taxes),
                "broker_reported_pnl": (
                    to_decimal128(item.broker_reported_pnl)
                    if item.broker_reported_pnl is not None
                    else None
                ),
                "currency": account["account_currency"],
                "event_time": event_time,
                "provenance": "manual",
                "position_key": position_key,
                "note": item.note.strip(),
                "created_at": now,
            }
        )
    return docs


def _roundtrip_fields_from_reconstructed(
    rt: ReconstructedRoundTrip,
    *,
    initial_planned_risk: Decimal | None,
) -> dict[str, Any]:
    r_mult = compute_r_multiple(
        net_pnl=rt.net_pnl,
        initial_planned_risk=initial_planned_risk,
        status=rt.status,
    )
    return {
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
        "execution_ids": [ObjectId(eid) for eid in rt.execution_ids],
        "position_key": rt.position_key,
        "calculation_version": CALCULATION_VERSION,
    }


def _optional_decimal(doc: Mapping[str, Any] | None, key: str) -> Decimal | None:
    if doc is None or doc.get(key) is None:
        return None
    return to_decimal(doc[key])


def effective_contract_size_for_account(
    instrument: Mapping[str, Any],
    account: Mapping[str, Any],
) -> Decimal:
    """Scale standard global instrument lot size by 1/100 for US Cent ('USC') accounts."""
    contract_size = to_decimal(instrument["contract_size"])
    acct_ccy = str(account.get("account_currency") or "").strip().upper()
    canonical = str(instrument.get("canonical_symbol") or "").strip().upper()
    scope = str(instrument.get("scope") or "global").strip().lower()
    if acct_ccy == "USC" and scope == "global" and not canonical.endswith("C"):
        return contract_size / Decimal("100")
    return contract_size


async def reconstruct_for_instrument(
    db: Any,
    *,
    user_id: ObjectId,
    account: Mapping[str, Any],
    instrument: Mapping[str, Any],
    executions: Sequence[Mapping[str, Any]],
) -> tuple[list[ReconstructedRoundTrip], Decimal]:
    """Reconstruct round trips using per-trade timestamp FX conversion & asset calc mode."""
    quote_ccy = str(instrument.get("quote_currency") or "").strip().upper()
    acct_ccy = str(account.get("account_currency") or "").strip().upper()
    need_fx = bool(quote_ccy and acct_ccy and quote_ccy != acct_ccy)
    fx_resolver = await load_fx_resolver(db, user_id=user_id) if need_fx else None

    def _resolve_rate(at_utc: datetime) -> Decimal | None:
        if not need_fx or fx_resolver is None:
            return Decimal("1")
        rate, _src, _ts = fx_resolver.resolve_rate(
            from_currency=quote_ccy,
            to_currency=acct_ccy,
            at_utc=at_utc,
        )
        return rate

    latest_time = max(
        (ex["event_time"] for ex in executions if ex.get("event_time") is not None),
        default=datetime.now(UTC),
    )
    q_rate = _resolve_rate(latest_time)
    contract_size = effective_contract_size_for_account(instrument, account)
    profit_mode = instrument.get("profit_calc_mode", "cfd")
    rts = reconstruct_roundtrips(
        executions,
        contract_size=contract_size,
        accounting_mode=account["accounting_mode"],
        cost_basis_method=account["cost_basis_method"],
        profit_calc_mode=profit_mode,
        quote_to_account_rate=q_rate,
        quote_currency=instrument.get("quote_currency"),
        base_currency=instrument.get("base_currency"),
        account_currency=account.get("account_currency"),
        resolve_quote_rate=_resolve_rate,
    )
    return rts, (q_rate if q_rate is not None else Decimal("1"))


def build_reconstructed_roundtrip_doc(
    *,
    user_id: ObjectId,
    account: Mapping[str, Any],
    instrument: Mapping[str, Any],
    contract_size: Decimal,
    rt: ReconstructedRoundTrip,
    provenance: Literal["manual", "csv", "broker"],
    prev: Mapping[str, Any] | None,
    now: datetime,
    import_batch_id: ObjectId | None = None,
    quote_to_account_rate: Decimal = Decimal("1"),
) -> dict[str, Any]:
    """Build a persisted round-trip document preserving user annotations, excursions & groups."""
    prev_risk = _optional_decimal(prev, "initial_planned_risk")
    metrics_fields = _roundtrip_fields_from_reconstructed(
        rt,
        initial_planned_risk=prev_risk,
    )
    eff_q_rate = (
        rt.quote_to_account_rate if rt.quote_to_account_rate is not None else quote_to_account_rate
    )
    if (
        rt.quote_to_account_rate is None
        and instrument.get("profit_calc_mode") == "forex"
        and str(instrument.get("base_currency") or "").upper()
        == str(account.get("account_currency") or "").upper()
        and str(instrument.get("quote_currency") or "").upper()
        != str(account.get("account_currency") or "").upper()
        and (rt.avg_exit_price or rt.avg_entry_price) > 0
    ):
        eff_q_rate = Decimal("1") / (rt.avg_exit_price or rt.avg_entry_price)

    prev_mae_price = _optional_decimal(prev, "mae_price")
    prev_mfe_price = _optional_decimal(prev, "mfe_price")
    prev_mae_amt = _optional_decimal(prev, "mae_amount")
    prev_mfe_amt = _optional_decimal(prev, "mfe_amount")
    if (
        prev_mae_price is not None
        or prev_mfe_price is not None
        or prev_mae_amt is not None
        or prev_mfe_amt is not None
    ):
        c_mae, c_mfe, c_mae_r, c_mfe_r = compute_excursion_metrics(
            direction=rt.direction,
            avg_entry_price=rt.avg_entry_price,
            total_exit_qty=rt.total_exit_qty,
            contract_size=contract_size,
            initial_planned_risk=prev_risk,
            mae_price=prev_mae_price,
            mfe_price=prev_mfe_price,
            mae_amount=prev_mae_amt if prev_mae_price is None else None,
            mfe_amount=prev_mfe_amt if prev_mfe_price is None else None,
            quote_to_account_rate=eff_q_rate,
        )
    else:
        c_mae, c_mfe, c_mae_r, c_mfe_r = None, None, None, None

    doc: dict[str, Any] = {
        "_id": prev["_id"] if prev else ObjectId(),
        "user_id": user_id,
        "account_id": account["_id"],
        "instrument_id": instrument["_id"],
        "symbol": instrument["canonical_symbol"],
        "asset_class": instrument["asset_class"],
        "accounting_mode": account["accounting_mode"],
        "cost_basis_method": account["cost_basis_method"],
        **metrics_fields,
        "planned_stop": prev.get("planned_stop") if prev else None,
        "planned_target": prev.get("planned_target") if prev else None,
        "initial_planned_risk": prev.get("initial_planned_risk") if prev else None,
        "mae_price": prev.get("mae_price") if prev else None,
        "mfe_price": prev.get("mfe_price") if prev else None,
        "mae_amount": to_decimal128(c_mae) if c_mae is not None else None,
        "mfe_amount": to_decimal128(c_mfe) if c_mfe is not None else None,
        "mae_r": to_decimal128(c_mae_r) if c_mae_r is not None else None,
        "mfe_r": to_decimal128(c_mfe_r) if c_mfe_r is not None else None,
        "strategy_group_id": prev.get("strategy_group_id") if prev else None,
        "strategy_group_name": prev.get("strategy_group_name") if prev else None,
        "strategy_group_type": prev.get("strategy_group_type") if prev else None,
        "currency": account["account_currency"],
        "provenance": provenance,
        "has_user_overrides": bool(prev.get("has_user_overrides", False)) if prev else False,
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
    if import_batch_id is not None or (prev and prev.get("import_batch_id") is not None):
        existing_batch = prev.get("import_batch_id") if prev else None
        doc["import_batch_id"] = (
            existing_batch if existing_batch is not None else import_batch_id
        )
    return doc


async def _find_linked_strategy_groups(
    db: Any,
    *,
    user_id: ObjectId,
    trade_ids: Sequence[ObjectId],
) -> list[dict[str, Any]]:
    target_set = set(trade_ids)
    if not target_set:
        return []
    groups = await db["strategy_groups"].find({"user_id": user_id}).to_list(length=500)
    return [g for g in groups if any(tid in target_set for tid in g.get("trade_ids", []))]


async def refresh_strategy_groups_for_trades(
    db: Any,
    *,
    user_id: ObjectId,
    trade_ids: Sequence[ObjectId],
    now: datetime,
) -> None:
    """Recompute combined_net_pnl on any strategy_groups referencing `trade_ids`."""
    groups = await _find_linked_strategy_groups(db, user_id=user_id, trade_ids=trade_ids)
    for grp in groups:
        leg_ids = list(grp.get("trade_ids", []))
        legs = await db["positions_roundtrips"].find(
            {"_id": {"$in": leg_ids}, "user_id": user_id}
        ).to_list(length=50)
        combined = sum((to_decimal(leg["net_pnl"]) for leg in legs), Decimal("0"))
        await db["strategy_groups"].update_one(
            {"_id": grp["_id"], "user_id": user_id},
            {"$set": {"combined_net_pnl": to_decimal128(combined), "updated_at": now}},
        )


def _synthesize_quick_executions(payload: ManualTradeCreateRequest) -> list[ExecutionInput]:
    if payload.direction is None or payload.qty is None or payload.entry_price is None:
        raise DomainError(
            "Provide either explicit executions or direction, qty, entry_price, and open_time",
            status_code=422,
        )
    if payload.open_time is None:
        raise DomainError("open_time is required for manual trade entry", status_code=422)

    open_side = "buy" if payload.direction == "long" else "sell"
    close_side = "sell" if payload.direction == "long" else "buy"

    has_exit = payload.exit_price is not None
    if has_exit and payload.close_time is None:
        raise DomainError("close_time is required when exit_price is provided", status_code=422)
    if payload.close_time is not None and payload.close_time < payload.open_time:
        raise DomainError("close_time cannot be earlier than open_time", status_code=422)

    if not has_exit:
        return [
            ExecutionInput(
                side=open_side,
                deal_entry_type="in",
                qty=payload.qty,
                price=payload.entry_price,
                commission=payload.commission,
                swap=payload.swap,
                other_fees=payload.other_fees,
                taxes=payload.taxes,
                event_time=payload.open_time,
                note="Manual open fill",
            )
        ]

    if payload.exit_price is None or payload.close_time is None:
        raise DomainError("exit_price and close_time must both be provided", status_code=422)
    return [
        ExecutionInput(
            side=open_side,
            deal_entry_type="in",
            qty=payload.qty,
            price=payload.entry_price,
            event_time=payload.open_time,
            note="Manual entry fill",
        ),
        ExecutionInput(
            side=close_side,
            deal_entry_type="out",
            qty=payload.qty,
            price=payload.exit_price,
            commission=payload.commission,
            swap=payload.swap,
            other_fees=payload.other_fees,
            taxes=payload.taxes,
            event_time=payload.close_time,
            note="Manual exit fill",
        ),
    ]


async def create_manual_trade(
    db: Any,
    *,
    user_id: ObjectId,
    payload: ManualTradeCreateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> TradeRoundTripPublic:
    account = await get_user_account(db, user_id=user_id, account_id=payload.account_id)
    instrument = await get_instrument_for_user(
        db, user_id=user_id, instrument_id=payload.instrument_id
    )

    strategy_oid: ObjectId | None = None
    strategy_version: int | None = None
    if payload.strategy_id:
        strat = await get_user_strategy(db, user_id=user_id, strategy_id=payload.strategy_id)
        strategy_oid = strat["_id"]
        strategy_version = int(strat["version"])

    plan_oid: ObjectId | None = None
    if payload.trade_plan_id:
        plan_oid = parse_oid(payload.trade_plan_id, "trade_plan_id")
        plan_doc = await db["trade_plans"].find_one({"_id": plan_oid, "user_id": user_id})
        if plan_doc is None:
            raise DomainError("Linked trade_plan_id not found", status_code=404)

    exec_inputs = (
        payload.executions if payload.executions else _synthesize_quick_executions(payload)
    )
    trade_oid = ObjectId()
    pos_key = f"manual:{trade_oid}" if account["accounting_mode"] == "hedging" else None
    exec_docs = _build_execution_docs(
        user_id=user_id,
        account=account,
        instrument=instrument,
        inputs=exec_inputs,
        position_key=pos_key,
    )

    existing_open_rts: list[dict[str, Any]] = []
    prior_execs: list[dict[str, Any]] = []
    if account["accounting_mode"] == "netting":
        existing_open_rts = (
            await db["positions_roundtrips"]
            .find(
                {
                    "user_id": user_id,
                    "account_id": account["_id"],
                    "instrument_id": instrument["_id"],
                    "provenance": "manual",
                    "status": "open",
                }
            )
            .sort("open_time", 1)
            .to_list(length=50)
        )
        if existing_open_rts:
            prior_exec_ids = [
                eid for open_rt in existing_open_rts for eid in open_rt.get("execution_ids", [])
            ]
            if prior_exec_ids:
                prior_execs = (
                    await db["executions"]
                    .find({"_id": {"$in": prior_exec_ids}, "user_id": user_id})
                    .to_list(length=500)
                )

    all_execs_for_calc = [*prior_execs, *exec_docs]
    try:
        reconstructed, _fx_rate = await reconstruct_for_instrument(
            db,
            user_id=user_id,
            account=account,
            instrument=instrument,
            executions=all_execs_for_calc,
        )
    except ValueError as exc:
        raise DomainError(str(exc), status_code=422) from exc

    if not reconstructed:
        raise DomainError("Could not reconstruct a trade from executions", status_code=422)

    for doc in exec_docs:
        await db["executions"].insert_one(doc)

    clean_tags = [
        TradeTagItem(tag_type=t.tag_type, value=t.value.strip(), source=t.source)
        for t in payload.tags
        if t.value.strip()
    ]
    await _upsert_tag_definitions(db, user_id=user_id, tags=clean_tags)

    now = datetime.now(UTC)
    created_docs: list[dict[str, Any]] = []

    if existing_open_rts:
        anchor = existing_open_rts[0]
        anchor_id = anchor["_id"]
        anchor_risk = (
            payload.initial_planned_risk
            if payload.initial_planned_risk is not None
            else _optional_decimal(anchor, "initial_planned_risk")
        )
        first_fields = _roundtrip_fields_from_reconstructed(
            reconstructed[0],
            initial_planned_risk=anchor_risk,
        )
        update_set: dict[str, Any] = {**first_fields, "updated_at": now}
        if payload.planned_stop is not None:
            update_set["planned_stop"] = to_decimal128(payload.planned_stop)
        if payload.planned_target is not None:
            update_set["planned_target"] = to_decimal128(payload.planned_target)
        if payload.initial_planned_risk is not None:
            update_set["initial_planned_risk"] = to_decimal128(payload.initial_planned_risk)
        if clean_tags:
            merged_tags = [*anchor.get("tags", []), *(t.model_dump() for t in clean_tags)]
            update_set["tags"] = merged_tags
        if payload.notes.strip():
            existing_notes = str(anchor.get("notes", "")).strip()
            new_notes = payload.notes.strip()
            update_set["notes"] = (
                f"{existing_notes}\n{new_notes}" if existing_notes else new_notes
            )
        await db["positions_roundtrips"].update_one(
            {"_id": anchor_id, "user_id": user_id},
            {"$set": update_set},
        )
        updated_anchor = await db["positions_roundtrips"].find_one(
            {"_id": anchor_id, "user_id": user_id}
        )
        if updated_anchor is not None:
            created_docs.append(updated_anchor)
        for extra_open in existing_open_rts[1:]:
            await db["positions_roundtrips"].delete_one(
                {"_id": extra_open["_id"], "user_id": user_id}
            )
        remaining_rts = reconstructed[1:]
    else:
        remaining_rts = reconstructed

    for idx, rt in enumerate(remaining_rts):
        is_first_new = not existing_open_rts and idx == 0
        rt_id = trade_oid if is_first_new else ObjectId()
        metrics_fields = _roundtrip_fields_from_reconstructed(
            rt,
            initial_planned_risk=payload.initial_planned_risk if is_first_new else None,
        )
        rt_doc: dict[str, Any] = {
            "_id": rt_id,
            "user_id": user_id,
            "account_id": account["_id"],
            "instrument_id": instrument["_id"],
            "symbol": instrument["canonical_symbol"],
            "asset_class": instrument["asset_class"],
            "accounting_mode": account["accounting_mode"],
            "cost_basis_method": account["cost_basis_method"],
            **metrics_fields,
            "planned_stop": (
                to_decimal128(payload.planned_stop)
                if is_first_new and payload.planned_stop is not None
                else None
            ),
            "planned_target": (
                to_decimal128(payload.planned_target)
                if is_first_new and payload.planned_target is not None
                else None
            ),
            "initial_planned_risk": (
                to_decimal128(payload.initial_planned_risk)
                if is_first_new and payload.initial_planned_risk is not None
                else None
            ),
            "currency": account["account_currency"],
            "provenance": "manual",
            "has_user_overrides": False,
            "trade_plan_id": plan_oid if is_first_new else None,
            "strategy_id": strategy_oid,
            "strategy_version": strategy_version,
            "setup": payload.setup.strip(),
            "timeframe": payload.timeframe.strip(),
            "notes": payload.notes.strip() if is_first_new else "",
            "tags": [t.model_dump() for t in clean_tags],
            "checklist_responses": [c.model_dump() for c in payload.checklist_responses],
            "psychology": PsychologyReport().model_dump(),
            "post_trade_review": PostTradeReview().model_dump(),
            "in_trade_comments": [],
            "screenshot_count": 0,
            "created_at": now,
            "updated_at": now,
        }
        await db["positions_roundtrips"].insert_one(rt_doc)
        created_docs.append(rt_doc)

    primary = created_docs[0]
    if plan_oid is not None:
        await db["trade_plans"].update_one(
            {"_id": plan_oid, "user_id": user_id},
            {"$set": {"trade_id": primary["_id"], "status": "taken", "updated_at": now}},
        )

    await record_audit_event(
        db,
        user_id=user_id,
        action="trade.manual_created",
        resource_type="position_roundtrip",
        resource_id=str(primary["_id"]),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={
            "symbol": primary["symbol"],
            "accounting_mode": account["accounting_mode"],
            "executions_count": len(exec_docs),
            "roundtrips_created": len(created_docs),
        },
    )
    return roundtrip_doc_to_public(primary)


async def get_trade_detail(
    db: Any,
    *,
    user_id: ObjectId,
    trade_id: str,
) -> tuple[TradeRoundTripPublic, list[ExecutionPublic]]:
    oid = parse_oid(trade_id, "trade_id")
    doc = await db["positions_roundtrips"].find_one({"_id": oid, "user_id": user_id})
    if doc is None:
        raise DomainError("Trade not found", status_code=404)

    exec_ids = doc.get("execution_ids", [])
    executions: list[dict[str, Any]] = []
    if exec_ids:
        executions = (
            await db["executions"]
            .find({"_id": {"$in": exec_ids}, "user_id": user_id})
            .sort("event_time", 1)
            .to_list(length=500)
        )
    return roundtrip_doc_to_public(doc), [execution_doc_to_public(e) for e in executions]


async def list_trades(
    db: Any,
    *,
    user_id: ObjectId,
    account_id: str | None = None,
    symbol: str | None = None,
    direction: str | None = None,
    status_filter: str | None = None,
    strategy_id: str | None = None,
    tag_value: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> TradeListResponse:
    query: dict[str, Any] = {"user_id": user_id}
    if account_id:
        query["account_id"] = parse_oid(account_id, "account_id")
    if symbol:
        query["symbol"] = symbol.strip().upper()
    if direction:
        query["direction"] = direction
    if status_filter:
        query["status"] = status_filter
    if strategy_id:
        query["strategy_id"] = parse_oid(strategy_id, "strategy_id")
    if tag_value:
        query["tags.value"] = tag_value.strip()
    if date_from or date_to:
        time_cond: dict[str, Any] = {}
        if date_from:
            time_cond["$gte"] = date_from
        if date_to:
            time_cond["$lte"] = date_to
        query["open_time"] = time_cond

    total = await db["positions_roundtrips"].count_documents(query)
    docs = (
        await db["positions_roundtrips"]
        .find(query)
        .sort("open_time", -1)
        .skip(offset)
        .limit(limit)
        .to_list(length=limit)
    )
    return TradeListResponse(
        items=[roundtrip_doc_to_public(d) for d in docs],
        total=total,
    )


async def update_trade(
    db: Any,
    *,
    user_id: ObjectId,
    trade_id: str,
    payload: TradeUpdateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> TradeRoundTripPublic:
    oid = parse_oid(trade_id, "trade_id")
    existing = await db["positions_roundtrips"].find_one({"_id": oid, "user_id": user_id})
    if existing is None:
        raise DomainError("Trade not found", status_code=404)

    updates: dict[str, Any] = {}
    changed_fields: list[str] = []

    if payload.strategy_id is not None:
        changed_fields.append("strategy_id")
        if payload.strategy_id == "":
            updates["strategy_id"] = None
            updates["strategy_version"] = None
        else:
            strat = await get_user_strategy(db, user_id=user_id, strategy_id=payload.strategy_id)
            updates["strategy_id"] = strat["_id"]
            updates["strategy_version"] = int(strat["version"])

    for text_field in ("setup", "timeframe", "notes"):
        val = getattr(payload, text_field)
        if val is not None:
            updates[text_field] = val.strip()
            changed_fields.append(text_field)

    fields_set = payload.model_fields_set
    for dec_field in (
        "planned_stop",
        "planned_target",
        "initial_planned_risk",
        "mae_price",
        "mfe_price",
        "mae_amount",
        "mfe_amount",
    ):
        if dec_field in fields_set:
            val = getattr(payload, dec_field)
            updates[dec_field] = to_decimal128(val) if val is not None else None
            changed_fields.append(dec_field)

    if any(
        k in changed_fields
        for k in ("initial_planned_risk", "mae_price", "mfe_price", "mae_amount", "mfe_amount")
    ):
        eff_risk = (
            payload.initial_planned_risk
            if "initial_planned_risk" in fields_set
            else _optional_decimal(existing, "initial_planned_risk")
        )
        eff_mae_price = (
            payload.mae_price
            if "mae_price" in fields_set
            else _optional_decimal(existing, "mae_price")
        )
        eff_mfe_price = (
            payload.mfe_price
            if "mfe_price" in fields_set
            else _optional_decimal(existing, "mfe_price")
        )
        if "mae_amount" in fields_set:
            eff_mae_amt = payload.mae_amount
        elif "mae_price" in fields_set:
            eff_mae_amt = None
        else:
            eff_mae_amt = _optional_decimal(existing, "mae_amount")

        if "mfe_amount" in fields_set:
            eff_mfe_amt = payload.mfe_amount
        elif "mfe_price" in fields_set:
            eff_mfe_amt = None
        else:
            eff_mfe_amt = _optional_decimal(existing, "mfe_amount")

        instr = await get_instrument_for_user(
            db, user_id=user_id, instrument_id=str(existing["instrument_id"])
        )
        acct_doc = await get_user_account(
            db, user_id=user_id, account_id=str(existing["account_id"])
        )
        q_rate = await resolve_quote_to_account_rate(
            db,
            user_id=user_id,
            instrument=instr,
            account=acct_doc,
            at_utc=existing.get("close_time") or existing["open_time"],
        )
        c_mae, c_mfe, c_mae_r, c_mfe_r = compute_excursion_metrics(
            direction=str(existing["direction"]),
            avg_entry_price=to_decimal(existing["avg_entry_price"]),
            total_exit_qty=to_decimal(existing["total_exit_qty"]),
            contract_size=to_decimal(instr["contract_size"]),
            initial_planned_risk=eff_risk,
            mae_price=eff_mae_price,
            mfe_price=eff_mfe_price,
            mae_amount=eff_mae_amt,
            mfe_amount=eff_mfe_amt,
            quote_to_account_rate=q_rate if q_rate is not None else Decimal("1"),
        )
        updates["mae_amount"] = to_decimal128(c_mae) if c_mae is not None else None
        updates["mfe_amount"] = to_decimal128(c_mfe) if c_mfe is not None else None
        updates["mae_r"] = to_decimal128(c_mae_r) if c_mae_r is not None else None
        updates["mfe_r"] = to_decimal128(c_mfe_r) if c_mfe_r is not None else None

    if "initial_planned_risk" in fields_set:
        r_mult = compute_r_multiple(
            net_pnl=to_decimal(existing["net_pnl"]),
            initial_planned_risk=payload.initial_planned_risk,
            status=existing["status"],
        )
        updates["r_multiple"] = to_decimal128(r_mult) if r_mult is not None else None

    if payload.tags is not None:
        clean_tags = [
            TradeTagItem(tag_type=t.tag_type, value=t.value.strip(), source=t.source)
            for t in payload.tags
            if t.value.strip()
        ]
        await _upsert_tag_definitions(db, user_id=user_id, tags=clean_tags)
        updates["tags"] = [t.model_dump() for t in clean_tags]
        changed_fields.append("tags")

    if payload.checklist_responses is not None:
        updates["checklist_responses"] = [c.model_dump() for c in payload.checklist_responses]
        changed_fields.append("checklist_responses")

    if payload.psychology is not None:
        updates["psychology"] = payload.psychology.model_dump()
        changed_fields.append("psychology")

    if payload.post_trade_review is not None:
        updates["post_trade_review"] = payload.post_trade_review.model_dump()
        changed_fields.append("post_trade_review")

    if not updates:
        return roundtrip_doc_to_public(existing)

    if existing.get("provenance") != "manual" and any(
        f in changed_fields for f in ("planned_stop", "planned_target", "initial_planned_risk")
    ):
        updates["has_user_overrides"] = True

    updates["updated_at"] = datetime.now(UTC)
    await db["positions_roundtrips"].update_one(
        {"_id": oid, "user_id": user_id},
        {"$set": updates},
    )
    updated = await db["positions_roundtrips"].find_one({"_id": oid, "user_id": user_id})
    if updated is None:
        raise DomainError("Trade not found", status_code=404)

    await record_audit_event(
        db,
        user_id=user_id,
        action="trade.updated",
        resource_type="position_roundtrip",
        resource_id=trade_id,
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"changed_fields": changed_fields},
    )
    return roundtrip_doc_to_public(updated)


async def add_execution_to_manual_trade(
    db: Any,
    *,
    user_id: ObjectId,
    trade_id: str,
    payload: ExecutionInput,
    request_id: str | None,
    ip_hash: str | None,
) -> TradeRoundTripPublic:
    oid = parse_oid(trade_id, "trade_id")
    existing = await db["positions_roundtrips"].find_one({"_id": oid, "user_id": user_id})
    if existing is None:
        raise DomainError("Trade not found", status_code=404)
    if existing.get("provenance") != "manual":
        raise DomainError(
            "Cannot manually append executions to a broker-synced trade",
            status_code=409,
        )

    account = await get_user_account(
        db, user_id=user_id, account_id=str(existing["account_id"])
    )
    instrument = await get_instrument_for_user(
        db, user_id=user_id, instrument_id=str(existing["instrument_id"])
    )

    prior_execs = (
        await db["executions"]
        .find({"_id": {"$in": existing.get("execution_ids", [])}, "user_id": user_id})
        .to_list(length=500)
    )
    new_exec_docs = _build_execution_docs(
        user_id=user_id,
        account=account,
        instrument=instrument,
        inputs=[payload],
        position_key=existing.get("position_key"),
    )
    all_execs = [*prior_execs, *new_exec_docs]

    try:
        reconstructed, _fx_rate = await reconstruct_for_instrument(
            db,
            user_id=user_id,
            account=account,
            instrument=instrument,
            executions=all_execs,
        )
    except ValueError as exc:
        raise DomainError(str(exc), status_code=422) from exc

    if not reconstructed:
        raise DomainError("Execution failed round-trip reconstruction", status_code=422)

    for doc in new_exec_docs:
        await db["executions"].insert_one(doc)

    now = datetime.now(UTC)
    risk = (
        to_decimal(existing["initial_planned_risk"])
        if existing.get("initial_planned_risk") is not None
        else None
    )
    first_fields = _roundtrip_fields_from_reconstructed(reconstructed[0], initial_planned_risk=risk)
    first_fields["updated_at"] = now
    await db["positions_roundtrips"].update_one(
        {"_id": oid, "user_id": user_id},
        {"$set": first_fields},
    )
    await refresh_strategy_groups_for_trades(
        db,
        user_id=user_id,
        trade_ids=[oid],
        now=now,
    )

    for extra_rt in reconstructed[1:]:
        extra_fields = _roundtrip_fields_from_reconstructed(extra_rt, initial_planned_risk=None)
        await db["positions_roundtrips"].insert_one(
            {
                "_id": ObjectId(),
                "user_id": user_id,
                "account_id": account["_id"],
                "instrument_id": instrument["_id"],
                "symbol": instrument["canonical_symbol"],
                "asset_class": instrument["asset_class"],
                "accounting_mode": account["accounting_mode"],
                "cost_basis_method": account["cost_basis_method"],
                **extra_fields,
                "planned_stop": None,
                "planned_target": None,
                "initial_planned_risk": None,
                "currency": account["account_currency"],
                "provenance": "manual",
                "has_user_overrides": False,
                "trade_plan_id": None,
                "strategy_id": existing.get("strategy_id"),
                "strategy_version": existing.get("strategy_version"),
                "setup": existing.get("setup", ""),
                "timeframe": existing.get("timeframe", ""),
                "notes": "Reversal leg created from netting execution",
                "tags": existing.get("tags", []),
                "checklist_responses": [],
                "psychology": PsychologyReport().model_dump(),
                "post_trade_review": PostTradeReview().model_dump(),
                "in_trade_comments": [],
                "screenshot_count": 0,
                "created_at": now,
                "updated_at": now,
            }
        )

    updated = await db["positions_roundtrips"].find_one({"_id": oid, "user_id": user_id})
    if updated is None:
        raise DomainError("Trade not found", status_code=404)
    await record_audit_event(
        db,
        user_id=user_id,
        action="trade.execution_added",
        resource_type="position_roundtrip",
        resource_id=trade_id,
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={
            "side": payload.side,
            "qty": decimal_to_str(payload.qty),
            "price": decimal_to_str(payload.price),
        },
    )
    return roundtrip_doc_to_public(updated)


async def add_in_trade_comment(
    db: Any,
    *,
    user_id: ObjectId,
    trade_id: str,
    payload: TradeCommentCreateRequest,
) -> TradeRoundTripPublic:
    oid = parse_oid(trade_id, "trade_id")
    existing = await db["positions_roundtrips"].find_one({"_id": oid, "user_id": user_id})
    if existing is None:
        raise DomainError("Trade not found", status_code=404)

    now = datetime.now(UTC)
    ev_time = payload.event_time or now
    if ev_time.tzinfo is None:
        ev_time = ev_time.replace(tzinfo=UTC)

    comment_doc = {
        "id": str(ObjectId()),
        "event_type": payload.event_type,
        "comment": payload.comment.strip(),
        "event_time": ev_time,
        "created_at": now,
    }
    comments = [*list(existing.get("in_trade_comments", [])), comment_doc]
    await db["positions_roundtrips"].update_one(
        {"_id": oid, "user_id": user_id},
        {"$set": {"in_trade_comments": comments, "updated_at": now}},
    )
    updated = await db["positions_roundtrips"].find_one({"_id": oid, "user_id": user_id})
    if updated is None:
        raise DomainError("Trade not found", status_code=404)
    return roundtrip_doc_to_public(updated)


async def cleanup_removed_trade_references(
    db: Any,
    *,
    user_id: ObjectId,
    trade_ids: Sequence[ObjectId],
    now: datetime,
) -> None:
    """Clean up strategy groups, trade plans, and media links for deleted round trips."""
    unique_ids = list(dict.fromkeys(trade_ids))
    if not unique_ids:
        return
    removed_set = set(unique_ids)

    linked_groups = await _find_linked_strategy_groups(db, user_id=user_id, trade_ids=unique_ids)
    for grp in linked_groups:
        remaining_ids = [tid for tid in grp.get("trade_ids", []) if tid not in removed_set]
        if len(remaining_ids) < 2:
            for rem_tid in remaining_ids:
                await db["positions_roundtrips"].update_one(
                    {"_id": rem_tid, "user_id": user_id},
                    {
                        "$set": {
                            "strategy_group_id": None,
                            "strategy_group_name": None,
                            "strategy_group_type": None,
                            "updated_at": now,
                        }
                    },
                )
            await db["strategy_groups"].delete_one({"_id": grp["_id"], "user_id": user_id})
        else:
            rem_legs = await db["positions_roundtrips"].find(
                {"_id": {"$in": remaining_ids}, "user_id": user_id}
            ).to_list(length=50)
            combined = sum((to_decimal(leg["net_pnl"]) for leg in rem_legs), Decimal("0"))
            await db["strategy_groups"].update_one(
                {"_id": grp["_id"], "user_id": user_id},
                {
                    "$set": {
                        "trade_ids": remaining_ids,
                        "combined_net_pnl": to_decimal128(combined),
                        "updated_at": now,
                    }
                },
            )

    linked_plans = await db["trade_plans"].find(
        {"user_id": user_id, "trade_id": {"$in": unique_ids}}
    ).to_list(length=500)
    for plan in linked_plans:
        await db["trade_plans"].update_one(
            {"_id": plan["_id"], "user_id": user_id},
            {"$set": {"trade_id": None, "updated_at": now}},
        )

    linked_media = await db["media_assets"].find(
        {"user_id": user_id, "trade_id": {"$in": unique_ids}}
    ).to_list(length=1000)
    for asset in linked_media:
        await db["media_assets"].update_one(
            {"_id": asset["_id"], "user_id": user_id},
            {"$set": {"trade_id": None, "updated_at": now}},
        )


async def delete_manual_trade(
    db: Any,
    *,
    user_id: ObjectId,
    trade_id: str,
    request_id: str | None,
    ip_hash: str | None,
) -> None:
    oid = parse_oid(trade_id, "trade_id")
    existing = await db["positions_roundtrips"].find_one({"_id": oid, "user_id": user_id})
    if existing is None:
        raise DomainError("Trade not found", status_code=404)
    if existing.get("provenance") != "manual":
        raise DomainError("Only manual trades can be deleted directly", status_code=409)

    await db["positions_roundtrips"].delete_one({"_id": oid, "user_id": user_id})
    for ex_id in existing.get("execution_ids", []):
        await db["executions"].delete_one({"_id": ex_id, "user_id": user_id})

    now = datetime.now(UTC)
    await cleanup_removed_trade_references(db, user_id=user_id, trade_ids=[oid], now=now)

    await record_audit_event(
        db,
        user_id=user_id,
        action="trade.deleted",
        resource_type="position_roundtrip",
        resource_id=trade_id,
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"symbol": existing["symbol"]},
    )


async def list_user_tags(db: Any, *, user_id: ObjectId) -> list[dict[str, str]]:
    docs = (
        await db["tag_definitions"]
        .find({"user_id": user_id})
        .sort("value", 1)
        .to_list(length=500)
    )
    return [{"tag_type": d["tag_type"], "value": d["value"]} for d in docs]


def strategy_group_doc_to_public(doc: dict[str, Any]) -> StrategyGroupPublic:
    return StrategyGroupPublic(
        id=str(doc["_id"]),
        user_id=str(doc["user_id"]),
        name=doc["name"],
        group_type=doc["group_type"],
        trade_ids=[str(tid) for tid in doc.get("trade_ids", [])],
        combined_net_pnl=doc["combined_net_pnl"],
        currency=doc["currency"],
        notes=doc.get("notes", ""),
        created_at=doc["created_at"],
    )


async def list_strategy_groups(db: Any, *, user_id: ObjectId) -> list[StrategyGroupPublic]:
    docs = (
        await db["strategy_groups"]
        .find({"user_id": user_id})
        .sort("created_at", -1)
        .to_list(length=200)
    )
    return [strategy_group_doc_to_public(d) for d in docs]


async def create_strategy_group(
    db: Any,
    *,
    user_id: ObjectId,
    payload: StrategyGroupCreateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> StrategyGroupPublic:
    unique_ids = list(dict.fromkeys(payload.trade_ids))
    if len(unique_ids) < 2:
        raise DomainError("Select at least 2 distinct leg trades to group", status_code=422)

    oids = [parse_oid(tid, "trade_id") for tid in unique_ids]
    legs = await db["positions_roundtrips"].find(
        {"_id": {"$in": oids}, "user_id": user_id}
    ).to_list(length=50)
    if len(legs) != len(oids):
        raise DomainError("One or more selected trades were not found", status_code=404)

    currencies = {str(leg["currency"]) for leg in legs}
    if len(currencies) > 1:
        raise DomainError(
            "All legs in a strategy group must share the same currency", status_code=422
        )

    combined_net = sum((to_decimal(leg["net_pnl"]) for leg in legs), Decimal("0"))
    now = datetime.now(UTC)
    group_oid = ObjectId()
    doc: dict[str, Any] = {
        "_id": group_oid,
        "user_id": user_id,
        "name": payload.name.strip(),
        "group_type": payload.group_type,
        "trade_ids": oids,
        "combined_net_pnl": to_decimal128(combined_net),
        "currency": next(iter(currencies)),
        "notes": payload.notes.strip(),
        "created_at": now,
    }
    await db["strategy_groups"].insert_one(doc)
    for leg in legs:
        await db["positions_roundtrips"].update_one(
            {"_id": leg["_id"], "user_id": user_id},
            {
                "$set": {
                    "strategy_group_id": group_oid,
                    "strategy_group_name": doc["name"],
                    "strategy_group_type": doc["group_type"],
                    "updated_at": now,
                }
            },
        )
    await record_audit_event(
        db,
        user_id=user_id,
        action="strategy_group.created",
        resource_type="strategy_group",
        resource_id=str(group_oid),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"name": doc["name"], "legs": len(oids)},
    )
    return strategy_group_doc_to_public(doc)


async def delete_strategy_group(
    db: Any,
    *,
    user_id: ObjectId,
    group_id: str,
    request_id: str | None,
    ip_hash: str | None,
) -> None:
    oid = parse_oid(group_id, "group_id")
    existing = await db["strategy_groups"].find_one({"_id": oid, "user_id": user_id})
    if existing is None:
        raise DomainError("Strategy group not found", status_code=404)
    now = datetime.now(UTC)
    for tid in existing.get("trade_ids", []):
        await db["positions_roundtrips"].update_one(
            {"_id": tid, "user_id": user_id},
            {
                "$set": {
                    "strategy_group_id": None,
                    "strategy_group_name": None,
                    "strategy_group_type": None,
                    "updated_at": now,
                }
            },
        )
    await db["strategy_groups"].delete_one({"_id": oid, "user_id": user_id})
    await record_audit_event(
        db,
        user_id=user_id,
        action="strategy_group.deleted",
        resource_type="strategy_group",
        resource_id=group_id,
        request_id=request_id,
        ip_hash=ip_hash,
    )


async def bulk_update_trades(
    db: Any,
    *,
    user_id: ObjectId,
    payload: BulkTradeUpdateRequest,
    request_id: str | None,
    ip_hash: str | None,
) -> BulkTradeUpdateResponse:
    """Apply bulk strategy, setup, timeframe, or tag updates to selected user trades."""
    unique_ids = list(dict.fromkeys(payload.trade_ids))
    oids = [parse_oid(tid, "trade_id") for tid in unique_ids]
    trades = await db["positions_roundtrips"].find(
        {"_id": {"$in": oids}, "user_id": user_id}
    ).to_list(length=250)
    if len(trades) != len(oids):
        raise DomainError("One or more selected trades were not found", status_code=404)

    fields_set = payload.model_fields_set
    strategy_oid: ObjectId | None = None
    strategy_version: int | None = None
    has_strategy_update = False
    if "strategy_id" in fields_set:
        has_strategy_update = True
        if payload.strategy_id:
            strat = await get_user_strategy(db, user_id=user_id, strategy_id=payload.strategy_id)
            strategy_oid = strat["_id"]
            strategy_version = int(strat["version"])

    clean_add_tags = [
        TradeTagItem(tag_type=t.tag_type, value=t.value.strip(), source=t.source)
        for t in payload.add_tags
        if t.value.strip()
    ]
    if clean_add_tags:
        await _upsert_tag_definitions(db, user_id=user_id, tags=clean_add_tags)
    remove_values = {v.strip().lower() for v in payload.remove_tag_values if v.strip()}

    now = datetime.now(UTC)
    updated_count = 0
    for trade in trades:
        updates: dict[str, Any] = {}
        if has_strategy_update:
            updates["strategy_id"] = strategy_oid
            updates["strategy_version"] = strategy_version
        if "setup" in fields_set and payload.setup is not None:
            updates["setup"] = payload.setup.strip()
        if "timeframe" in fields_set and payload.timeframe is not None:
            updates["timeframe"] = payload.timeframe.strip()

        if clean_add_tags or remove_values:
            existing_tags = [
                dict(t)
                for t in trade.get("tags", [])
                if str(t.get("value", "")).strip().lower() not in remove_values
            ]
            seen = {
                (str(t.get("tag_type", "")), str(t.get("value", "")).strip().lower())
                for t in existing_tags
            }
            for tag in clean_add_tags:
                key = (tag.tag_type, tag.value.lower())
                if key not in seen:
                    seen.add(key)
                    existing_tags.append(tag.model_dump())
            updates["tags"] = existing_tags

        if updates:
            updates["updated_at"] = now
            await db["positions_roundtrips"].update_one(
                {"_id": trade["_id"], "user_id": user_id},
                {"$set": updates},
            )
            updated_count += 1

    await record_audit_event(
        db,
        user_id=user_id,
        action="trade.bulk_updated",
        resource_type="position_roundtrip",
        resource_id=",".join(unique_ids[:10]),
        request_id=request_id,
        ip_hash=ip_hash,
        metadata={"updated_count": updated_count, "total_selected": len(unique_ids)},
    )
    return BulkTradeUpdateResponse(updated_count=updated_count, trade_ids=unique_ids)
