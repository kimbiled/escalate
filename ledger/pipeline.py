"""validate -> sort -> dedupe -> FX -> FIFO."""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from .model import Anomaly, Trade

DUPLICATE_WINDOW = timedelta(seconds=1)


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
    """
    kept: list[Trade] = []
    duplicates: list[Anomaly] = []
    kept_times = defaultdict(list)  # key -> executed_at of kept rows
    for trade in trades:
        key = (trade.broker, trade.ticker, trade.side, trade.quantity, trade.price)
        if any(abs(trade.executed_at - seen) <= DUPLICATE_WINDOW for seen in kept_times[key]):
            duplicates.append(Anomaly(trade.source_file, trade.source_row, "duplicate", trade.raw))
            continue
        kept_times[key].append(trade.executed_at)
        kept.append(trade)
    return kept, duplicates
