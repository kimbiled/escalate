"""ECB rates from Frankfurter: one range request, cached on disk, Decimal math.

Rates are fetched with base=EUR (the raw ECB numbers) and turned into
"USD per 1 unit of currency" here: EUR -> r["USD"], X -> r["USD"] / r[X].
"""

from __future__ import annotations

import bisect
import json
import urllib.error
import urllib.request
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Callable

from .model import Trade

API_URL = "https://api.frankfurter.dev/v1"
SYMBOLS = ("USD", "PLN", "CHF", "GBP")
MAX_HTTP_CALLS = 10
LOOKBACK = timedelta(days=10)  # lets the first trade fall back over a long weekend
USER_AGENT = "ledger-takehome/0.1 (+python urllib)"


class FxError(RuntimeError):
    pass


class FxRates:
    """USD per unit, by ECB publication date."""

    def __init__(self, usd_per_unit: dict[date, dict[str, Decimal]]) -> None:
        self._days = sorted(usd_per_unit)
        self._rates = usd_per_unit

    @classmethod
    def from_eur_base(cls, rates: dict[str, dict[str, Decimal]]) -> FxRates:
        usd_per_unit: dict[date, dict[str, Decimal]] = {}
        for day, row in rates.items():
            usd = row.get("USD")
            if usd is None:
                continue
            converted = {"EUR": Decimal(usd)}
            for currency, per_eur in row.items():
                if currency != "USD":
                    converted[currency] = Decimal(usd) / Decimal(per_eur)
            usd_per_unit[date.fromisoformat(day)] = converted
        return cls(usd_per_unit)

    def lookup(self, currency: str, day: date) -> tuple[Decimal, date]:
        """Rate of the latest publication date <= `day` that has `currency`."""
        index = bisect.bisect_right(self._days, day)
        for rate_day in reversed(self._days[:index]):
            rate = self._rates[rate_day].get(currency)
            if rate is not None:
                return rate, rate_day
        raise FxError(f"no {currency} rate on or before {day}: the fetched range is too short")


def needed_range(trades: list[Trade]) -> tuple[date, date] | None:
    """Dates to fetch: earliest non-USD trade minus the lookback, to the latest one."""
    days = [t.executed_at.date() for t in trades if t.currency != "USD"]
    if not days:
        return None
    return min(days) - LOOKBACK, max(days)


class FrankfurterSource:
    """Fetches one date range, at most MAX_HTTP_CALLS times per run, with a disk cache."""

    def __init__(self, cache_dir: Path, opener: Callable = urllib.request.urlopen, timeout: float = 20) -> None:
        self.cache_dir = cache_dir
        self.opener = opener
        self.timeout = timeout
        self.http_calls = 0

    def rates(self, start: date, end: date) -> FxRates:
        cache_file = self.cache_dir / f"fx_{start}_{end}.json"
        if cache_file.is_file():
            body = cache_file.read_text(encoding="utf-8")
        else:
            body = self._fetch(start, end)
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = cache_file.with_suffix(".tmp")
            tmp.write_text(body, encoding="utf-8")
            tmp.replace(cache_file)
        try:
            payload = json.loads(body, parse_float=Decimal)
            if payload.get("base") != "EUR":
                raise FxError(f"expected base EUR, got {payload.get('base')!r}")
            return FxRates.from_eur_base(payload["rates"])
        except (ValueError, KeyError, TypeError) as exc:
            raise FxError(f"unexpected FX response in {cache_file}: {exc}") from exc

    def _fetch(self, start: date, end: date) -> str:
        if self.http_calls >= MAX_HTTP_CALLS:
            raise FxError(f"refusing to make more than {MAX_HTTP_CALLS} HTTP calls in one run")
        self.http_calls += 1
        url = f"{API_URL}/{start}..{end}?base=EUR&symbols={','.join(SYMBOLS)}"
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with self.opener(request, timeout=self.timeout) as response:
                return response.read().decode("utf-8")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise FxError(f"cannot reach {API_URL} and no cached rates for {start}..{end}: {exc}") from exc


def apply_fx(trades: list[Trade], rates: FxRates | None) -> None:
    """Set fx_rate / fx_date on every trade. USD: rate 1, its own UTC date."""
    for trade in trades:
        day = trade.executed_at.date()
        if trade.currency == "USD":
            trade.fx_rate, trade.fx_date = Decimal(1), day
            continue
        if rates is None:
            raise FxError(f"no FX rates loaded for {trade.trade_id} ({trade.currency})")
        trade.fx_rate, trade.fx_date = rates.lookup(trade.currency, day)
