"""Field-level parsers. Each one raises ParseError(reason) on bad input."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

# Plain space, no-break space, narrow no-break space, thin space.
_NUMBER_SPACES = (" ", " ", " ", " ")
_NUMBER_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")
_DATE_FORMATS = {"us": "%m/%d/%Y", "eu": "%d.%m.%Y"}


class ParseError(ValueError):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


def parse_number(value: Any, decimal_comma: bool = False) -> Decimal:
    """Parse a quantity, price or fee into a Decimal.

    Accepts Decimal/int (already parsed JSON) and strings. For EU input
    (`decimal_comma=True`) spaces are thousands separators and `,` is the
    decimal point: "1 179,46" -> Decimal("1179.46").
    """
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return Decimal(value)
    if not isinstance(value, str):
        raise ParseError("unparseable_number", repr(value))

    text = value.strip()
    if decimal_comma:
        for space in _NUMBER_SPACES:
            text = text.replace(space, "")
        text = text.replace(",", ".")
    if not _NUMBER_RE.match(text):
        raise ParseError("unparseable_number", repr(value))
    try:
        return Decimal(text)
    except InvalidOperation:  # pragma: no cover - the regex already guards this
        raise ParseError("unparseable_number", repr(value)) from None


def parse_side(value: Any) -> str:
    """BUY / buy / B -> "BUY", SELL / Sell / S -> "SELL", anything else fails."""
    text = value.strip().lower() if isinstance(value, str) else ""
    if text in ("buy", "b"):
        return "BUY"
    if text in ("sell", "s"):
        return "SELL"
    raise ParseError("bad_side", repr(value))


def normalize_ticker(value: Any) -> str:
    """" sap.de " -> "SAP", "AAPL.US" -> "AAPL". Empty -> missing_ticker."""
    text = value.strip() if isinstance(value, str) else ""
    ticker = text.split(".", 1)[0].strip().upper()
    if not ticker:
        raise ParseError("missing_ticker", repr(value))
    return ticker


def to_utc(value: Any, fmt: str) -> datetime:
    """Parse a broker timestamp into an aware UTC datetime.

    fmt "us" = MM/DD/YYYY, "eu" = DD.MM.YYYY (both date only, so midnight UTC),
    "iso" = ISO 8601. An ISO timestamp needs an offset (or Z) unless it is a
    plain date; a naive date-time is ambiguous and rejected.
    """
    if not isinstance(value, str) or not value.strip():
        raise ParseError("bad_date", repr(value))
    text = value.strip()
    try:
        if fmt in _DATE_FORMATS:
            parsed = datetime.strptime(text, _DATE_FORMATS[fmt])
            return parsed.replace(tzinfo=timezone.utc)
        if fmt == "iso":
            parsed = datetime.fromisoformat(text)
            if len(text) == 10:  # YYYY-MM-DD
                return parsed.replace(tzinfo=timezone.utc)
            if parsed.tzinfo is None:
                raise ParseError("bad_date", f"no UTC offset: {text!r}")
            # Whole seconds, like executed_at_utc, so sorting, the 1 s duplicate
            # window and the written value all see the same time.
            return parsed.astimezone(timezone.utc).replace(microsecond=0)
    except (ValueError, OverflowError) as exc:
        if isinstance(exc, ParseError):
            raise
        raise ParseError("bad_date", repr(value)) from None
    raise ValueError(f"unknown timestamp format: {fmt}")
