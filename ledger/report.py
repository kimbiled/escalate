"""CSV writers. The only place where numbers are rounded."""

from __future__ import annotations

import csv
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .model import Anomaly, Trade
from .pnl import TickerPnl

LEDGER_COLUMNS = [
    "trade_id", "broker", "executed_at_utc", "ticker", "side", "quantity", "price", "currency",
    "fee", "price_usd", "fee_usd", "fx_rate", "fx_date", "source_file", "source_row",
]
PNL_COLUMNS = [
    "ticker", "buys", "sells", "quantity_bought", "quantity_sold", "realized_pnl_usd", "fees_usd", "open_quantity",
]
ANOMALY_COLUMNS = ["source_file", "source_row", "reason", "raw"]


def fmt(value: Decimal, places: int | None = None) -> str:
    """Plain decimal text: no exponent, `.` as the point, no thousands separators.

    With `places`, round half up first. A rounded zero never prints as "-0.00".
    """
    if places is not None:
        value = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        if value == 0:
            value = abs(value)
    return format(value, "f")


def _write(path: Path, columns: list[str], rows: list[list]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def write_ledger(path: Path, trades: list[Trade]) -> None:
    _write(path, LEDGER_COLUMNS, [
        [
            t.trade_id, t.broker, t.executed_at_utc, t.ticker, t.side, fmt(t.quantity), fmt(t.price), t.currency,
            fmt(t.fee), fmt(t.price_usd, 4), fmt(t.fee_usd, 4), fmt(t.fx_rate, 6), t.fx_date.isoformat(),
            t.source_file, t.source_row,
        ]
        for t in trades
    ])


def write_pnl(path: Path, books: list[TickerPnl]) -> None:
    _write(path, PNL_COLUMNS, [
        [
            b.ticker, b.buys, b.sells, fmt(b.quantity_bought), fmt(b.quantity_sold),
            fmt(b.realized_pnl_usd, 2), fmt(b.fees_usd, 2), fmt(b.open_quantity),
        ]
        for b in sorted(books, key=lambda b: b.ticker)
    ])


def write_anomalies(path: Path, anomalies: list[Anomaly]) -> None:
    ordered = sorted(anomalies, key=lambda a: (a.source_file, a.source_row))
    _write(path, ANOMALY_COLUMNS, [[a.source_file, a.source_row, a.reason, a.raw] for a in ordered])
