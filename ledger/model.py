"""Data types shared by every stage of the pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

REASONS = (
    "duplicate",
    "bad_date",
    "missing_ticker",
    "non_positive_quantity",
    "non_positive_price",
    "unknown_currency",
    "bad_side",
    "unparseable_number",
    "sell_exceeds_holdings",
)


@dataclass
class RawRecord:
    """One row or fill as the broker wrote it, before any validation.

    `timestamp_format` tells `to_utc` how to read `timestamp`:
    "us" (MM/DD/YYYY), "eu" (DD.MM.YYYY) or "iso" (ISO 8601 with offset).
    """

    broker: str
    source_file: str
    source_row: int
    raw: str
    timestamp: Any
    timestamp_format: str
    ticker: Any
    side: Any
    quantity: Any
    price: Any
    currency: Any
    fee: Any
    decimal_comma: bool = False
    # The row's shape is broken (wrong number of CSV fields, a fill that is not
    # an object), so its fields cannot be trusted at all.
    malformed: bool = False


@dataclass
class Trade:
    broker: str
    source_file: str
    source_row: int
    raw: str
    executed_at: datetime  # timezone-aware, UTC
    ticker: str
    side: str  # "BUY" or "SELL"
    quantity: Decimal
    price: Decimal
    currency: str
    fee: Decimal
    fx_rate: Decimal | None = None
    fx_date: date | None = None

    @property
    def trade_id(self) -> str:
        return f"{self.broker}-{self.source_row}"

    @property
    def executed_at_utc(self) -> str:
        return self.executed_at.strftime("%Y-%m-%dT%H:%M:%SZ")

    @property
    def price_usd(self) -> Decimal:
        return self.price * self.fx_rate

    @property
    def fee_usd(self) -> Decimal:
        return self.fee * self.fx_rate


@dataclass
class Anomaly:
    source_file: str
    source_row: int
    reason: str
    raw: str

    def __post_init__(self) -> None:
        if self.reason not in REASONS:
            raise ValueError(f"unknown anomaly reason: {self.reason}")
