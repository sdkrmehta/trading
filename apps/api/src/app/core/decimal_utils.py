from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from bson.decimal128 import Decimal128
from pydantic import BeforeValidator, PlainSerializer


def to_decimal(value: Decimal | Decimal128 | int | str) -> Decimal:
    """Convert numeric strings, ints, Decimals, or BSON Decimal128 into exact Decimal.

    Binary floats are explicitly rejected per Blueprint Section 5.1/9.1 to prevent
    IEEE-754 rounding distortion in financial calculations.
    """
    if isinstance(value, float):
        raise TypeError("Binary float is disallowed for financial values; pass str or Decimal")
    if isinstance(value, Decimal128):
        dec = value.to_decimal()
    elif isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, str)) and not isinstance(value, bool):
        try:
            dec = Decimal(str(value).strip())
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal value: {value!r}") from exc
    else:
        raise TypeError(f"Unsupported type for financial decimal: {type(value).__name__}")

    if not dec.is_finite():
        raise ValueError("Non-finite decimal values (NaN/Infinity) are disallowed")
    return dec


def to_decimal128(value: Decimal | Decimal128 | int | str) -> Decimal128:
    """Convert an exact decimal-compatible value into BSON Decimal128 for MongoDB."""
    dec = to_decimal(value)
    return Decimal128(dec)


def decimal_to_str(value: Decimal | Decimal128 | int | str) -> str:
    """Format an exact decimal value without scientific notation for JSON responses."""
    dec = to_decimal(value)
    normalized = dec.normalize()
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _validate_decimal_input(value: Any) -> Decimal:
    return to_decimal(value)


DecimalStr = Annotated[
    Decimal,
    BeforeValidator(_validate_decimal_input),
    PlainSerializer(decimal_to_str, return_type=str, when_used="json"),
]
