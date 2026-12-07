"""Turn RawRecords into Trades, or into Anomalies when a field is invalid.

One reason per row: the first failing check wins, in this order:
malformed row (logged as unparseable_number), bad_date, missing_ticker, bad_side, unparseable_number (quantity, price, fee),
non_positive_quantity, non_positive_price, unknown_currency.
"""

from __future__ import annotations

from decimal import Decimal

from .model import Anomaly, RawRecord, Trade
from .parse import ParseError, normalize_ticker, parse_number, parse_side, to_utc

KNOWN_CURRENCIES = ("USD", "EUR", "PLN", "CHF", "GBP")


def _parse_fee(record: RawRecord) -> Decimal:
    if record.fee is None or (isinstance(record.fee, str) and not record.fee.strip()):
        return parse_number("0")
    return parse_number(record.fee, record.decimal_comma)


def validate(record: RawRecord) -> Trade | Anomaly:
    try:
        if record.malformed:
            raise ParseError("unparseable_number", "row does not match the file's structure")
        executed_at = to_utc(record.timestamp, record.timestamp_format)
        ticker = normalize_ticker(record.ticker)
        side = parse_side(record.side)
        quantity = parse_number(record.quantity, record.decimal_comma)
        price = parse_number(record.price, record.decimal_comma)
        fee = _parse_fee(record)
        if quantity <= 0:
            raise ParseError("non_positive_quantity")
        if price <= 0:
            raise ParseError("non_positive_price")
        currency = record.currency.strip().upper() if isinstance(record.currency, str) else ""
        if currency not in KNOWN_CURRENCIES:
            raise ParseError("unknown_currency", repr(record.currency))
    except ParseError as err:
        return Anomaly(record.source_file, record.source_row, err.reason, record.raw)

    return Trade(
        broker=record.broker,
        source_file=record.source_file,
        source_row=record.source_row,
        raw=record.raw,
        executed_at=executed_at,
        ticker=ticker,
        side=side,
        quantity=quantity,
        price=price,
        currency=currency,
        fee=fee,
    )


def validate_all(records: list[RawRecord]) -> tuple[list[Trade], list[Anomaly]]:
    trades: list[Trade] = []
    anomalies: list[Anomaly] = []
    for record in records:
        result = validate(record)
        (trades if isinstance(result, Trade) else anomalies).append(result)
    return trades, anomalies
