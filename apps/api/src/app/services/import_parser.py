from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from zoneinfo import ZoneInfo

import openpyxl

from app.models.imports import DecimalFormat, ImportPreset
from app.services.account_service import DomainError, validate_tz

MAX_IMPORT_BYTES = 15 * 1024 * 1024  # 15 MB

_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "event_time": ("event_time", "time", "timestamp", "date", "exec_time", "execution_time"),
    "open_time": ("open_time", "opened_at", "entry_time"),
    "close_time": ("close_time", "closed_at", "exit_time"),
    "symbol": ("symbol", "instrument", "ticker", "pair", "market"),
    "side": ("side", "type", "action", "order_side"),
    "direction": ("direction", "trade_direction"),
    "deal_entry_type": ("deal_entry_type", "entry_type", "entry", "in_out"),
    "qty": ("qty", "quantity", "volume", "lots", "size", "shares", "contracts"),
    "price": ("price", "fill_price", "exec_price", "execution_price"),
    "entry_price": ("entry_price", "open_price", "avg_entry"),
    "exit_price": ("exit_price", "close_price", "avg_exit"),
    "commission": ("commission", "comm", "commissions"),
    "swap": ("swap", "financing", "funding", "rollover"),
    "other_fees": ("other_fees", "fee", "fees", "exchange_fee"),
    "taxes": ("taxes", "tax"),
    "broker_reported_pnl": ("broker_reported_pnl", "profit", "pnl", "realized_pnl", "gross_pnl"),
    "external_deal_id": (
        "external_deal_id",
        "deal",
        "deal_id",
        "execution_id",
        "trade_id",
        "ticket",
    ),
    "external_order_id": ("external_order_id", "order", "order_id"),
    "position_key": ("position_key", "position", "position_id", "pos_id"),
    "note": ("note", "comment", "notes"),
    "row_type": ("row_type", "record_type"),
}

_DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y.%m.%d %H:%M:%S",
    "%Y.%m.%d %H:%M",
    "%Y.%m.%d",
    "%d.%m.%Y %H:%M:%S",
    "%d.%m.%Y %H:%M",
    "%m/%d/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d-%m-%Y %H:%M:%S",
    "%d-%m-%Y %H:%M",
)


@dataclass(slots=True)
class ParsedTabularFile:
    filename: str
    file_hash: str
    headers: list[str]
    rows: list[dict[str, Any]]
    sheet_names: list[str]
    selected_sheet: str | None


@dataclass(slots=True)
class NormalizedCashRow:
    row_number: int
    movement_type: Literal["deposit", "withdrawal", "dividend", "fee_adjustment", "interest"]
    amount: Decimal
    event_time: datetime
    notes: str
    source_fingerprint: str
    raw_row: dict[str, str]


@dataclass(slots=True)
class NormalizedExecutionRow:
    row_number: int
    symbol: str
    side: Literal["buy", "sell"]
    deal_entry_type: Literal["in", "out", "inout", "out_by"]
    qty: Decimal
    price: Decimal
    commission: Decimal
    swap: Decimal
    other_fees: Decimal
    taxes: Decimal
    broker_reported_pnl: Decimal | None
    event_time: datetime
    external_deal_id: str | None
    external_order_id: str | None
    position_key: str | None
    note: str
    source_fingerprint: str
    raw_row: dict[str, str]


def _normalize_header_name(header: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", header.strip().lower()).strip("_")


def parse_tabular_bytes(
    raw_bytes: bytes,
    *,
    filename: str,
    sheet_name: str | None = None,
) -> ParsedTabularFile:
    """Parse CSV/TSV or XLSX bytes into normalized headers and row dictionaries."""
    if not raw_bytes:
        raise DomainError("Uploaded import file is empty", status_code=400)
    if len(raw_bytes) > MAX_IMPORT_BYTES:
        raise DomainError("Import file exceeds 15 MB limit", status_code=413)

    file_hash = hashlib.sha256(raw_bytes).hexdigest()
    lower_name = filename.lower()

    if lower_name.endswith((".xlsx", ".xlsm")):
        try:
            wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        except Exception as exc:
            raise DomainError("Unable to parse Excel workbook", status_code=400) from exc

        sheet_names = list(wb.sheetnames)
        if not sheet_names:
            raise DomainError("Excel workbook has no sheets", status_code=400)
        target_sheet = sheet_name if sheet_name in sheet_names else sheet_names[0]
        ws = wb[target_sheet]

        raw_rows = list(ws.iter_rows(values_only=True))
        wb.close()
        if not raw_rows:
            raise DomainError("Selected Excel sheet is empty", status_code=400)

        headers = [
            str(cell).strip() if cell is not None else f"col_{i}"
            for i, cell in enumerate(raw_rows[0])
        ]
        rows: list[dict[str, Any]] = []
        for row_vals in raw_rows[1:]:
            if all(v is None or str(v).strip() == "" for v in row_vals):
                continue
            row_dict = {
                headers[i]: (row_vals[i] if i < len(row_vals) else None)
                for i in range(len(headers))
            }
            rows.append(row_dict)

        return ParsedTabularFile(
            filename=filename,
            file_hash=file_hash,
            headers=headers,
            rows=rows,
            sheet_names=sheet_names,
            selected_sheet=target_sheet,
        )

    # CSV / TSV parsing
    decoded: str | None = None
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            decoded = raw_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if decoded is None:
        raise DomainError("Unable to decode CSV text encoding", status_code=400)

    sample = decoded[:4096]
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        if sample.count(";") > sample.count(","):
            delimiter = ";"
        elif sample.count("\t") > sample.count(","):
            delimiter = "\t"

    reader = csv.DictReader(io.StringIO(decoded), delimiter=delimiter)
    if not reader.fieldnames:
        raise DomainError("CSV file has no header row", status_code=400)

    headers = [h.strip() for h in reader.fieldnames if h is not None]
    rows = []
    for raw_row in reader:
        if not raw_row:
            continue
        cleaned = {(k.strip() if k else ""): v for k, v in raw_row.items() if k is not None}
        if all(v is None or str(v).strip() == "" for v in cleaned.values()):
            continue
        rows.append(cleaned)

    if not rows:
        raise DomainError("CSV file contains headers but no data rows", status_code=400)

    return ParsedTabularFile(
        filename=filename,
        file_hash=file_hash,
        headers=headers,
        rows=rows,
        sheet_names=[],
        selected_sheet=None,
    )


def detect_preset_and_mapping(
    headers: list[str],
    preset: ImportPreset = "auto",
) -> tuple[Literal["exness_mt5_deals", "generic_executions", "generic_roundtrips"], dict[str, str]]:
    """Suggest canonical column mappings and identify broker/generic preset."""
    norm_to_raw = {_normalize_header_name(h): h for h in headers}
    mapping: dict[str, str] = {}

    for canonical_field, aliases in _HEADER_ALIASES.items():
        for alias in aliases:
            if alias in norm_to_raw:
                mapping[canonical_field] = norm_to_raw[alias]
                break

    if preset != "auto":
        return preset, mapping

    # Round-trip detection
    if "entry_price" in mapping and "exit_price" in mapping:
        return "generic_roundtrips", mapping
    if "open_time" in mapping and "close_time" in mapping and "direction" in mapping:
        return "generic_roundtrips", mapping

    # Exness / MT5 Deals signature
    has_mt5_deal = "external_deal_id" in mapping and norm_to_raw.get("deal") is not None
    has_mt5_cols = (
        "broker_reported_pnl" in mapping
        and "qty" in mapping
        and ("direction" in mapping or "deal_entry_type" in mapping or "side" in mapping)
    )
    if has_mt5_deal or (has_mt5_cols and "swap" in mapping and "commission" in mapping):
        # MT5 uses "Direction" for in/out/inout and "Type" for buy/sell/balance
        if "type" in norm_to_raw and "direction" in norm_to_raw:
            mapping["side"] = norm_to_raw["type"]
            mapping["deal_entry_type"] = norm_to_raw["direction"]
        return "exness_mt5_deals", mapping

    return "generic_executions", mapping


def parse_decimal_cell(raw_val: Any, decimal_format: DecimalFormat) -> Decimal:
    """Parse formatted decimal numbers (dot or European comma separator) safely."""
    if raw_val is None:
        raise ValueError("Missing numeric value")
    if isinstance(raw_val, Decimal):
        val = raw_val
    elif isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
        val = Decimal(str(raw_val))
    else:
        text = str(raw_val).strip()
        if not text:
            raise ValueError("Empty numeric value")
        # Strip currency symbols and spaces/NBSP
        text = re.sub(r"[\s\u00a0$€£₹]", "", text)
        if decimal_format == "comma":
            # 1.234,56 -> 1234.56
            if "," in text:
                text = text.replace(".", "").replace(",", ".")
        else:
            # 1,234.56 -> 1234.56
            if "," in text and "." in text:
                text = text.replace(",", "")
            elif "," in text and "." not in text:
                # Only treat comma as thousands grouping when formatted as N,NNN[,NNN]
                if re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+", text):
                    text = text.replace(",", "")
                else:
                    raise ValueError(
                        f"Comma decimal {raw_val!r} requires decimal_format='comma'"
                    )
        try:
            val = Decimal(text)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid number: {raw_val!r}") from exc

    if not val.is_finite():
        raise ValueError("Non-finite number is disallowed")
    return val


def parse_datetime_cell(raw_val: Any, source_timezone: str) -> datetime:
    """Parse Excel datetime cells or string timestamps into timezone-aware UTC datetimes."""
    tz = ZoneInfo(validate_tz(source_timezone))

    if isinstance(raw_val, datetime):
        dt = raw_val
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return dt.astimezone(UTC)

    if isinstance(raw_val, date):
        dt = datetime(raw_val.year, raw_val.month, raw_val.day, 0, 0, 0, tzinfo=tz)
        return dt.astimezone(UTC)

    text = str(raw_val or "").strip()
    if not text:
        raise ValueError("Missing timestamp")

    # Numeric epoch seconds/milliseconds
    if re.fullmatch(r"\d{10}(?:\.\d+)?", text):
        return datetime.fromtimestamp(float(text), tz=UTC)
    if re.fullmatch(r"\d{13}", text):
        return datetime.fromtimestamp(int(text) / 1000.0, tz=UTC)

    # ISO-8601 attempt
    iso_candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        dt = datetime.fromisoformat(iso_candidate)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return dt.astimezone(UTC)
    except ValueError:
        pass

    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(text, fmt).replace(tzinfo=tz)
            return dt.astimezone(UTC)
        except ValueError:
            continue

    raise ValueError(f"Unrecognized date/time format: {text!r}")


def parse_side(raw_val: Any) -> Literal["buy", "sell", "balance"]:
    text = str(raw_val or "").strip().lower()
    if text in ("buy", "long", "b", "0"):
        return "buy"
    if text in ("sell", "short", "s", "1"):
        return "sell"
    if text in ("balance", "deposit", "withdrawal", "credit", "dividend", "interest", "fee"):
        return "balance"
    raise ValueError(f"Unsupported side/type: {raw_val!r}")


def parse_deal_entry_type(raw_val: Any) -> Literal["in", "out", "inout", "out_by"]:
    text = str(raw_val or "").strip().lower().replace("/", "").replace(" ", "_")
    if text in ("", "in", "open", "entry"):
        return "in"
    if text in ("out", "close", "exit"):
        return "out"
    if text in ("inout", "in_out", "reverse"):
        return "inout"
    if text in ("out_by", "outby", "close_by"):
        return "out_by"
    return "in"


def build_execution_fingerprint(
    *,
    account_id: str,
    event_time: datetime,
    symbol: str,
    side: str,
    qty: Decimal,
    price: Decimal,
    commission: Decimal,
    swap: Decimal,
    broker_pnl: Decimal | None,
    occurrence_index: int,
) -> str:
    payload = "|".join(
        [
            account_id,
            event_time.astimezone(UTC).isoformat(),
            symbol.upper(),
            side,
            str(qty.normalize()),
            str(price.normalize()),
            str(commission.normalize()),
            str(swap.normalize()),
            str(broker_pnl.normalize()) if broker_pnl is not None else "",
            str(occurrence_index),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_cash_fingerprint(
    *,
    account_id: str,
    event_time: datetime,
    movement_type: str,
    amount: Decimal,
    notes: str,
    occurrence_index: int,
) -> str:
    payload = "|".join(
        [
            account_id,
            event_time.astimezone(UTC).isoformat(),
            movement_type,
            str(amount.normalize()),
            notes.strip(),
            str(occurrence_index),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
