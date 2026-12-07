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


def _csv_lines(path: Path, delimiter: str) -> Iterator[tuple[int, str, dict[str, str]]]:
    """Yield (physical line number, raw line, fields by header) for each data line.

    The file is read line by line so line numbers are physical (header = 1,
    blank lines count). `utf-8-sig` drops a leading BOM. Quoted fields with
    embedded newlines are not supported: none of the exports use them.
    """
    with path.open(encoding="utf-8-sig", newline="") as handle:
        header: list[str] | None = None
        for line_no, line in enumerate(handle, start=1):
            raw = line.rstrip("\r\n")
            if not raw.strip():
                continue
            fields = next(csv.reader([raw], delimiter=delimiter))
            if header is None:
                header = [name.strip() for name in fields]
                continue
            yield line_no, raw, dict(zip(header, fields))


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
        )
        for line_no, raw, row in _csv_lines(path, delimiter=",")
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
        )
        for line_no, raw, row in _csv_lines(path, delimiter=";")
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


def read_broker_c(path: Path) -> list[RawRecord]:
    """JSON orders with fills. Symbol, side and currency live on the order.

    `source_row` is the 1-based index of the fill across all orders in
    document order; the `fill_id` field is not used (it repeats in the data).
    """
    document = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal)
    records: list[RawRecord] = []
    fill_no = 0
    for order in document.get("orders", []):
        for fill in order.get("fills", []):
            fill_no += 1
            records.append(
                RawRecord(
                    broker="C",
                    source_file=path.name,
                    source_row=fill_no,
                    raw=json.dumps(_as_plain_json(fill), ensure_ascii=False, separators=(",", ":")),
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
            raise FileNotFoundError(f"expected input file is missing: {path}")
        records.extend(reader(path))
    return records
