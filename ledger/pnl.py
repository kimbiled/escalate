"""FIFO realized P&L per ticker, across brokers, in ledger order."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal

from .model import Anomaly, Trade

ZERO = Decimal(0)


@dataclass
class TickerPnl:
    ticker: str
    buys: int = 0
    sells: int = 0
    quantity_bought: Decimal = ZERO
    quantity_sold: Decimal = ZERO
    matched_quantity: Decimal = ZERO
    gross_pnl_usd: Decimal = ZERO  # Σ matched_qty × (sell price_usd − lot price_usd)
    fees_usd: Decimal = ZERO
    lots: deque = field(default_factory=deque)  # [remaining quantity, price_usd]

    @property
    def realized_pnl_usd(self) -> Decimal:
        return self.gross_pnl_usd - self.fees_usd

    @property
    def open_quantity(self) -> Decimal:
        return self.quantity_bought - self.matched_quantity


def compute_pnl(trades: list[Trade]) -> tuple[list[TickerPnl], list[Anomaly]]:
    """Match SELLs against the oldest open BUY lots of the same ticker.

    `trades` must be in ledger order with fx_rate set. Unrounded price_usd is
    used throughout. A SELL larger than the open lots keeps its ledger row;
    only its matched part counts, and it is reported as sell_exceeds_holdings.
    Every fee of the ticker is subtracted, including fees of such SELLs.
    """
    books: dict[str, TickerPnl] = {}
    oversold: list[Anomaly] = []
    for trade in trades:
        book = books.setdefault(trade.ticker, TickerPnl(trade.ticker))
        book.fees_usd += trade.fee_usd
        if trade.side == "BUY":
            book.buys += 1
            book.quantity_bought += trade.quantity
            book.lots.append([trade.quantity, trade.price_usd])
            continue

        book.sells += 1
        book.quantity_sold += trade.quantity
        remaining = trade.quantity
        while remaining > 0 and book.lots:
            lot = book.lots[0]
            matched = min(remaining, lot[0])
            book.gross_pnl_usd += matched * (trade.price_usd - lot[1])
            book.matched_quantity += matched
            lot[0] -= matched
            remaining -= matched
            if lot[0] == 0:
                book.lots.popleft()
        if remaining > 0:
            oversold.append(Anomaly(trade.source_file, trade.source_row, "sell_exceeds_holdings", trade.raw))
    return [books[ticker] for ticker in sorted(books)], oversold
