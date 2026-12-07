"""validate -> sort -> dedupe -> FX -> FIFO."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Protocol

from .brokers import read_all
from .fx import FxRates, apply_fx, needed_range
from .model import Anomaly, Trade
from .pnl import TickerPnl, compute_pnl
from .validate import validate_all

DUPLICATE_WINDOW = timedelta(seconds=1)


class RateSource(Protocol):
    def rates(self, start: date, end: date) -> FxRates: ...


@dataclass
class Result:
    ledger: list[Trade]
    pnl: list[TickerPnl]
    anomalies: list[Anomaly]


def run(input_dir: Path, rate_source: RateSource) -> Result:
    trades, anomalies = validate_all(read_all(input_dir))
    ledger, duplicates = dedupe(sort_trades(trades))
    span = needed_range(ledger)
    apply_fx(ledger, rate_source.rates(*span) if span else None)
    books, oversold = compute_pnl(ledger)
    all_anomalies = sorted(anomalies + duplicates + oversold, key=lambda a: (a.source_file, a.source_row))
    return Result(ledger, books, all_anomalies)


def sort_trades(trades: list[Trade]) -> list[Trade]:
    """Ledger order: executed_at_utc, then trade_id as a plain string ("A-10" < "A-9")."""
    return sorted(trades, key=lambda t: (t.executed_at_utc, t.trade_id))


def dedupe(trades: list[Trade]) -> tuple[list[Trade], list[Anomaly]]:
    """Drop rows that repeat a kept row of the same broker.

    Same broker, ticker, side, quantity and price, and executed within 1 s
    (inclusive) of a kept row -> duplicate. `trades` must be in ledger order,
    so the first one is kept and every later match, exact copies included,
    is logged. Rows are compared with kept rows only, never with other
    duplicates, and never with rows of another broker.

    Because `trades` is in time order, the latest kept row of a key is the
    closest one: if it is more than 1 s away, every earlier kept row is too.
    So one timestamp per key is enough, which keeps this linear.
    """
    kept: list[Trade] = []
    duplicates: list[Anomaly] = []
    last_kept: dict[tuple, datetime] = {}  # key -> executed_at of the latest kept row
    for trade in trades:
        key = (trade.broker, trade.ticker, trade.side, trade.quantity, trade.price)
        previous = last_kept.get(key)
        if previous is not None and trade.executed_at < previous:
            raise ValueError("dedupe() needs trades in ledger order; call sort_trades() first")
        if previous is not None and trade.executed_at - previous <= DUPLICATE_WINDOW:
            duplicates.append(Anomaly(trade.source_file, trade.source_row, "duplicate", trade.raw))
            continue
        last_kept[key] = trade.executed_at
        kept.append(trade)
    return kept, duplicates
