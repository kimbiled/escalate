"""Readers for the three broker exports.

Each reader returns RawRecords (one per trade row or fill) and does no
validation: that happens in one place, `validate.py`, for all brokers.
Blank lines are skipped but still count for `source_row`.
"""

from __future__ import annotations

import csv
import json
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator

from .model import RawRecord

A_COLUMNS = ("Date", "Symbol", "Side", "Quantity", "Price", "Commission")
B_COLUMNS = ("Trade Date", "Instrument", "Direction", "Quantity", "Price", "Currency", "Fee")


class InputError(ValueError):
    """An input file cannot be read at all (bad encoding, JSON, header or shape)."""


def _csv_lines(
    path: Path, delimiter: str, columns: tuple[str, ...]
) -> Iterator[tuple[int, str, dict[str, str], bool]]:
    """Yield (physical line number, raw line, fields by header, malformed) per data line.

    The file is read line by line so line numbers are physical (header = 1,
    blank lines count). `utf-8-sig` drops a leading BOM. Quoted fields with
    embedded newlines are not supported: none of the exports use them.
    A line whose field count differs from the header's is `malformed`: its
    values may be shifted, so none of them can be trusted.
    """
    with path.open(encoding="utf-8-sig", newline="") as handle:
        header: list[str] | None = None
        for line_no, line in enumerate(handle, start=1):
            raw = line.rstrip("\r\n")
            if not raw.strip():
                continue
            try:
                fields = next(csv.reader([raw], delimiter=delimiter))
            except csv.Error as err:  # e.g. a field over the csv module's 128 KiB limit
                if header is None:
                    raise InputError(f"{path.name}: cannot read the header ({err})") from err
                yield line_no, raw, {}, True
                continue
            if header is None:
                header = [name.strip() for name in fields]
                missing = [name for name in columns if name not in header]
                if missing:
                    raise InputError(f"{path.name}: header lacks column(s) {', '.join(missing)}")
                continue
            yield line_no, raw, dict(zip(header, fields)), len(fields) != len(header)


def read_broker_a(path: Path) -> list[RawRecord]:
    """US export: MM/DD/YYYY, everything in USD, Commission is the fee."""
    return [
        RawRecord(
            broker="A",
            source_file=path.name,
            source_row=line_no,
            raw=raw,
            timestamp=row.get("Date"),
            timestamp_format="us",
            ticker=row.get("Symbol"),
            side=row.get("Side"),
            quantity=row.get("Quantity"),
            price=row.get("Price"),
            currency="USD",
            fee=row.get("Commission"),
            malformed=malformed,
        )
        for line_no, raw, row, malformed in _csv_lines(path, ",", A_COLUMNS)
    ]


def read_broker_b(path: Path) -> list[RawRecord]:
    """EU export: `;`, DD.MM.YYYY, decimal comma, space as thousands separator."""
    return [
        RawRecord(
            broker="B",
            source_file=path.name,
            source_row=line_no,
            raw=raw,
            timestamp=row.get("Trade Date"),
            timestamp_format="eu",
            ticker=row.get("Instrument"),
            side=row.get("Direction"),
            quantity=row.get("Quantity"),
            price=row.get("Price"),
            currency=row.get("Currency"),
            fee=row.get("Fee"),
            decimal_comma=True,
            malformed=malformed,
        )
        for line_no, raw, row, malformed in _csv_lines(path, ";", B_COLUMNS)
    ]


def _as_plain_json(value: Any) -> Any:
    """Turn Decimals back into floats so a fill can be dumped as compact JSON."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {key: _as_plain_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_as_plain_json(item) for item in value]
    return value


def _dump_fill(fill: Any) -> str:
    return json.dumps(_as_plain_json(fill), ensure_ascii=False, separators=(",", ":"))


def _malformed_fill(path: Path, fill_no: int, fill: Any) -> RawRecord:
    return RawRecord(
        broker="C", source_file=path.name, source_row=fill_no, raw=_dump_fill(fill),
        timestamp=None, timestamp_format="iso", ticker=None, side=None,
        quantity=None, price=None, currency=None, fee=None, malformed=True,
    )


def read_broker_c(path: Path) -> list[RawRecord]:
    """JSON orders with fills. Symbol, side and currency live on the order.

    `source_row` is the 1-based index of the fill across all orders in
    document order; the `fill_id` field is not used (it repeats in the data).
    """
    document = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal)
    orders = document.get("orders") if isinstance(document, dict) else None
    if not isinstance(orders, list):
        raise InputError(f"{path.name}: expected an object with an 'orders' list")
    records: list[RawRecord] = []
    fill_no = 0
    for order_no, order in enumerate(orders, start=1):
        if not isinstance(order, dict):
            raise InputError(f"{path.name}: order #{order_no} is not an object")
        fills = order.get("fills") or []
        if not isinstance(fills, list):
            raise InputError(f"{path.name}: order #{order_no} has 'fills' that is not a list")
        for fill in fills:
            fill_no += 1
            if not isinstance(fill, dict):
                # Counted (it has a fill number) and logged, never silently skipped.
                records.append(_malformed_fill(path, fill_no, fill))
                continue
            records.append(
                RawRecord(
                    broker="C",
                    source_file=path.name,
                    source_row=fill_no,
                    raw=_dump_fill(fill),
                    timestamp=fill.get("executed_at"),
                    timestamp_format="iso",
                    ticker=order.get("symbol"),
                    side=order.get("side"),
                    quantity=fill.get("quantity"),
                    price=fill.get("price"),
                    currency=order.get("currency"),
                    fee=fill.get("fee"),
                )
            )
    return records


READERS = {
    "broker_a.csv": read_broker_a,
    "broker_b.csv": read_broker_b,
    "broker_c.json": read_broker_c,
}


def read_all(input_dir: Path) -> list[RawRecord]:
    """Read every known export in `input_dir`. A missing file is an error."""
    records: list[RawRecord] = []
    for name, reader in READERS.items():
        path = input_dir / name
        if not path.is_file():
            raise InputError(f"expected input file is missing: {path}")
        try:
            records.extend(reader(path))
        except UnicodeDecodeError as err:
            raise InputError(f"{name}: not valid UTF-8 ({err.reason} at byte {err.start})") from err
        except json.JSONDecodeError as err:
            raise InputError(f"{name}: invalid JSON ({err.msg}, line {err.lineno})") from err
        except InputError:
            raise
        except RecursionError as err:
            raise InputError(f"{name}: JSON is nested too deeply to read") from err
        except ValueError as err:  # e.g. an integer longer than Python's digit limit
            raise InputError(f"{name}: unreadable value ({err})") from err
    return records
