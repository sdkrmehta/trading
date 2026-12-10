from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import httpx
from bson import ObjectId

from app.core.decimal_utils import to_decimal, to_decimal128
from app.models.fx import FxRatePublic, FxRateUpsertRequest, FxSyncResponse
from app.services.account_service import DomainError

_Q8 = Decimal("0.00000001")
_Q4 = Decimal("0.0001")


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def fx_doc_to_public(doc: Mapping[str, Any]) -> FxRatePublic:
    return FxRatePublic(
        id=str(doc["_id"]),
        base_currency=str(doc["base_currency"]),
        quote_currency=str(doc["quote_currency"]),
        rate=doc["rate"],
        rate_time=doc["rate_time"],
        source=str(doc.get("source", "manual")),
        created_at=doc["created_at"],
    )


async def list_fx_rates(
    db: Any,
    *,
    user_id: ObjectId | None = None,
    base_currency: str | None = None,
    quote_currency: str | None = None,
) -> list[FxRatePublic]:
    query: dict[str, Any] = {}
    if user_id is not None:
        query["user_id"] = {"$in": [user_id, None]}
    if base_currency:
        query["base_currency"] = base_currency.strip().upper()
    if quote_currency:
        query["quote_currency"] = quote_currency.strip().upper()
    docs = await db["fx_rates"].find(query).sort("rate_time", -1).to_list(length=1000)
    return [fx_doc_to_public(d) for d in docs]


async def upsert_fx_rate(
    db: Any,
    *,
    payload: FxRateUpsertRequest,
    user_id: ObjectId | None = None,
) -> FxRatePublic:
    if payload.base_currency == payload.quote_currency:
        raise DomainError("Base and quote currency must differ", status_code=422)
    r_time = _ensure_utc(payload.rate_time)
    now = datetime.now(UTC)
    existing = await db["fx_rates"].find_one(
        {
            "user_id": user_id,
            "base_currency": payload.base_currency,
            "quote_currency": payload.quote_currency,
            "rate_time": r_time,
            "source": payload.source,
        }
    )
    if existing is not None:
        await db["fx_rates"].update_one(
            {"_id": existing["_id"]},
            {"$set": {"rate": to_decimal128(payload.rate), "updated_at": now}},
        )
        updated = await db["fx_rates"].find_one({"_id": existing["_id"]})
        if updated is None:
            raise DomainError("FX rate update failed", status_code=500)
        return fx_doc_to_public(updated)

    doc: dict[str, Any] = {
        "user_id": user_id,
        "base_currency": payload.base_currency,
        "quote_currency": payload.quote_currency,
        "rate": to_decimal128(payload.rate),
        "rate_time": r_time,
        "source": payload.source,
        "created_at": now,
    }
    res = await db["fx_rates"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return fx_doc_to_public(doc)


async def sync_frankfurter_rates(
    db: Any,
    *,
    base_currency: str,
    user_id: ObjectId | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FxSyncResponse:
    """Fetch latest daily ECB reference FX rates via Frankfurter API and cache into fx_rates."""
    base = base_currency.strip().upper()
    async with httpx.AsyncClient(timeout=15.0, transport=transport) as client:
        try:
            resp = await client.get(
                "https://api.frankfurter.dev/v1/latest",
                params={"base": base},
            )
        except httpx.TimeoutException as exc:
            raise DomainError("Frankfurter FX API timed out", status_code=504) from exc
        except httpx.HTTPError as exc:
            raise DomainError("Unable to reach Frankfurter FX API", status_code=502) from exc

    if resp.status_code >= 400:
        raise DomainError(f"FX API returned HTTP {resp.status_code}", status_code=502)

    body = resp.json()
    rates_map = body.get("rates") or {}
    date_str = str(body.get("date") or datetime.now(UTC).strftime("%Y-%m-%d"))
    rate_dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC)

    saved: list[FxRatePublic] = []
    for quote, val in rates_map.items():
        q_code = str(quote).strip().upper()
        if len(q_code) != 3 or q_code == base:
            continue
        pub = await upsert_fx_rate(
            db,
            user_id=user_id,
            payload=FxRateUpsertRequest(
                base_currency=base,
                quote_currency=q_code,
                rate=to_decimal(str(val)),
                rate_time=rate_dt,
                source="frankfurter_ecb",
            ),
        )
        saved.append(pub)

    return FxSyncResponse(base_currency=base, synced_count=len(saved), rates=saved)


_CENT_UNITS_PER_USD = Decimal("100")
_USD_PER_CENT_UNIT = Decimal("0.01")


def _normalize_cent_currency(ccy: str) -> tuple[str, Decimal]:
    """Map US Cent ('USC') to USD with its fixed 1 USD = 100 USC peg."""
    cleaned = ccy.strip().upper()
    if cleaned == "USC":
        return "USD", _USD_PER_CENT_UNIT
    return cleaned, Decimal("1")


class FxRateResolver:
    """Deterministic FX resolver converting between account currencies and reporting currency."""

    def __init__(self, rates: Sequence[Mapping[str, Any]]) -> None:
        self._by_pair: dict[tuple[str, str], list[tuple[datetime, int, Decimal, str]]] = {}
        for row in rates:
            pair = (str(row["base_currency"]).upper(), str(row["quote_currency"]).upper())
            r_dt = _ensure_utc(row["rate_time"])
            r_val = to_decimal(row["rate"])
            src = str(row.get("source", "manual"))
            is_user_scoped = 1 if row.get("user_id") is not None else 0
            self._by_pair.setdefault(pair, []).append((r_dt, is_user_scoped, r_val, src))
        for entries in self._by_pair.values():
            entries.sort(key=lambda e: (e[0], e[1]))

    def _lookup_direct_or_inverse(
        self,
        from_ccy: str,
        to_ccy: str,
        at_utc: datetime,
    ) -> tuple[Decimal, str, datetime] | None:
        target_dt = _ensure_utc(at_utc)

        direct = self._by_pair.get((from_ccy, to_ccy))
        if direct:
            prior = [e for e in direct if e[0] <= target_dt]
            chosen = prior[-1] if prior else direct[0]
            return chosen[2], chosen[3], chosen[0]

        inverse = self._by_pair.get((to_ccy, from_ccy))
        if inverse:
            prior = [e for e in inverse if e[0] <= target_dt]
            chosen = prior[-1] if prior else inverse[0]
            if chosen[2] > Decimal("0"):
                inv_rate = (Decimal("1") / chosen[2]).quantize(_Q8, rounding=ROUND_HALF_UP)
                return inv_rate, f"{chosen[3]}:inverse", chosen[0]

        return None

    def resolve_rate(
        self,
        *,
        from_currency: str,
        to_currency: str,
        at_utc: datetime,
    ) -> tuple[Decimal | None, str | None, datetime | None]:
        src_orig = from_currency.strip().upper()
        dst_orig = to_currency.strip().upper()
        if src_orig == dst_orig:
            return Decimal("1"), "identity", None

        # Explicit DB pair takes precedence if a user stored an override directly.
        exact = self._lookup_direct_or_inverse(src_orig, dst_orig, at_utc)
        if exact is not None:
            return exact

        src, src_to_usd_factor = _normalize_cent_currency(src_orig)
        dst, dst_to_usd_factor = _normalize_cent_currency(dst_orig)
        cent_scale = (src_to_usd_factor / dst_to_usd_factor).quantize(
            _Q8, rounding=ROUND_HALF_UP
        )

        if src == dst:
            return cent_scale, "fixed_cent_peg", _ensure_utc(at_utc)

        direct = self._lookup_direct_or_inverse(src, dst, at_utc)
        if direct is not None:
            scaled = (direct[0] * cent_scale).quantize(_Q8, rounding=ROUND_HALF_UP)
            return scaled, direct[1], direct[2]

        # Cross triangulation via USD if both legs exist
        if src != "USD" and dst != "USD":
            leg1 = self._lookup_direct_or_inverse(src, "USD", at_utc)
            leg2 = self._lookup_direct_or_inverse("USD", dst, at_utc)
            if leg1 is not None and leg2 is not None:
                cross_rate = (leg1[0] * leg2[0] * cent_scale).quantize(
                    _Q8, rounding=ROUND_HALF_UP
                )
                src_label = f"{leg1[1]}+{leg2[1]}_via_USD"
                ts = max(leg1[2], leg2[2])
                return cross_rate, src_label, ts

        return None, None, None


def compute_excursion_metrics(
    *,
    direction: str,
    avg_entry_price: Decimal,
    total_exit_qty: Decimal,
    contract_size: Decimal,
    initial_planned_risk: Decimal | None,
    mae_price: Decimal | None,
    mfe_price: Decimal | None,
    mae_amount: Decimal | None = None,
    mfe_amount: Decimal | None = None,
    quote_to_account_rate: Decimal = Decimal("1"),
) -> tuple[Decimal | None, Decimal | None, Decimal | None, Decimal | None]:
    """Compute (mae_amount, mfe_amount, mae_r, mfe_r) in account currency & R cleanly."""
    sign = Decimal("1") if direction == "long" else Decimal("-1")

    calc_mae_amt = mae_amount
    if calc_mae_amt is None and mae_price is not None and total_exit_qty > Decimal("0"):
        adverse_move = (avg_entry_price - mae_price) * sign
        calc_mae_amt = max(
            Decimal("0"),
            adverse_move * total_exit_qty * contract_size * quote_to_account_rate,
        ).quantize(_Q4, rounding=ROUND_HALF_UP)

    calc_mfe_amt = mfe_amount
    if calc_mfe_amt is None and mfe_price is not None and total_exit_qty > Decimal("0"):
        fav_move = (mfe_price - avg_entry_price) * sign
        calc_mfe_amt = max(
            Decimal("0"),
            fav_move * total_exit_qty * contract_size * quote_to_account_rate,
        ).quantize(_Q4, rounding=ROUND_HALF_UP)

    mae_r: Decimal | None = None
    mfe_r: Decimal | None = None
    if initial_planned_risk is not None and initial_planned_risk > Decimal("0"):
        if calc_mae_amt is not None:
            mae_r = (calc_mae_amt / initial_planned_risk).quantize(_Q4, rounding=ROUND_HALF_UP)
        if calc_mfe_amt is not None:
            mfe_r = (calc_mfe_amt / initial_planned_risk).quantize(_Q4, rounding=ROUND_HALF_UP)

    return calc_mae_amt, calc_mfe_amt, mae_r, mfe_r


async def load_fx_resolver(
    db: Any,
    *,
    user_id: ObjectId | None = None,
) -> FxRateResolver:
    query: dict[str, Any] = {"user_id": {"$in": [user_id, None]}} if user_id is not None else {}
    docs = await db["fx_rates"].find(query).to_list(length=5000)
    return FxRateResolver(docs)


async def resolve_quote_to_account_rate(
    db: Any,
    *,
    user_id: ObjectId,
    instrument: Mapping[str, Any],
    account: Mapping[str, Any],
    at_utc: datetime,
) -> Decimal | None:
    """Resolve instrument quote_currency -> account_currency rate when currencies differ."""
    quote_ccy = str(instrument.get("quote_currency") or "").strip().upper()
    acct_ccy = str(account.get("account_currency") or "").strip().upper()
    if not quote_ccy or not acct_ccy or quote_ccy == acct_ccy:
        return Decimal("1")
    resolver = await load_fx_resolver(db, user_id=user_id)
    rate, _src, _ts = resolver.resolve_rate(
        from_currency=quote_ccy,
        to_currency=acct_ccy,
        at_utc=at_utc,
    )
    return rate
