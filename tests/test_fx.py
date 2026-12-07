import io
import json
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from ledger.fx import FrankfurterSource, FxError, FxRates, apply_fx, needed_range
from ledger.model import Trade

# Made-up EUR-based rates. No rows for Good Friday 04-03, the weekend, Easter Monday 04-06,
# or the weekend of 04-11/12, like the real ECB calendar.
ECB = {
    "2026-04-01": {"USD": Decimal("1.10"), "PLN": Decimal("4.40"), "CHF": Decimal("0.90"), "GBP": Decimal("0.80")},
    "2026-04-02": {"USD": Decimal("1.20"), "PLN": Decimal("4.00"), "CHF": Decimal("0.96"), "GBP": Decimal("0.75")},
    "2026-04-07": {"USD": Decimal("1.30"), "PLN": Decimal("5.20"), "CHF": Decimal("1.00"), "GBP": Decimal("0.65")},
    "2026-04-10": {"USD": Decimal("1.25"), "PLN": Decimal("5.00"), "CHF": Decimal("1.00"), "GBP": Decimal("1.00")},
}


def trade(day, currency, row=1):
    return Trade(
        broker="B", source_file="broker_b.csv", source_row=row, raw="", executed_at=day,
        ticker="CDR", side="BUY", quantity=Decimal(1), price=Decimal("243.41"), currency=currency, fee=Decimal("5.04"),
    )


def test_cross_rate_is_usd_per_unit():
    rates = FxRates.from_eur_base(ECB)
    assert rates.lookup("EUR", date(2026, 4, 2)) == (Decimal("1.20"), date(2026, 4, 2))
    assert rates.lookup("PLN", date(2026, 4, 2)) == (Decimal("0.3"), date(2026, 4, 2))  # 1.20 / 4.00


def test_easter_monday_falls_back_to_thursday():
    rate, fx_date = FxRates.from_eur_base(ECB).lookup("PLN", date(2026, 4, 6))
    assert fx_date == date(2026, 4, 2)


def test_saturday_falls_back_to_friday():
    rate, fx_date = FxRates.from_eur_base(ECB).lookup("PLN", date(2026, 4, 11))
    assert (rate, fx_date) == (Decimal("0.25"), date(2026, 4, 10))


def test_no_earlier_rate_is_an_error_not_a_guess():
    with pytest.raises(FxError):
        FxRates.from_eur_base(ECB).lookup("PLN", date(2026, 3, 31))


def test_apply_fx_usd_and_late_evening_utc_date():
    usd = trade(datetime(2026, 4, 4, tzinfo=timezone.utc), "USD")
    # 2026-04-07T22:40Z is 04-08 in Warsaw, but the rule uses the UTC date
    pln = trade(datetime(2026, 4, 7, 22, 40, tzinfo=timezone.utc), "PLN")
    apply_fx([usd, pln], FxRates.from_eur_base(ECB))
    assert (usd.fx_rate, usd.fx_date) == (Decimal(1), date(2026, 4, 4))
    assert (pln.fx_rate, pln.fx_date) == (Decimal("0.25"), date(2026, 4, 7))
    assert pln.price_usd == Decimal("243.41") * Decimal("0.25")
    assert pln.fee_usd == Decimal("1.26")


def test_needed_range_ignores_usd_and_looks_back():
    trades = [trade(datetime(2026, 3, 1, tzinfo=timezone.utc), "USD"), trade(datetime(2026, 4, 6, tzinfo=timezone.utc), "PLN"),
              trade(datetime(2026, 4, 11, tzinfo=timezone.utc), "EUR")]
    assert needed_range(trades) == (date(2026, 3, 27), date(2026, 4, 11))


class FakeOpener:
    def __init__(self):
        self.urls = []

    def __call__(self, request, timeout):
        self.urls.append(request.full_url)
        return io.BytesIO(json.dumps({"base": "EUR", "rates": {"2026-04-02": {"USD": 1.1525, "PLN": 4.2855}}}).encode())


def test_source_makes_one_call_then_uses_cache(tmp_path):
    opener = FakeOpener()
    first = FrankfurterSource(tmp_path, opener=opener)
    rates = first.rates(date(2026, 3, 22), date(2026, 5, 29))
    assert opener.urls == ["https://api.frankfurter.dev/v1/2026-03-22..2026-05-29?base=EUR&symbols=USD,PLN,CHF,GBP"]
    assert rates.lookup("EUR", date(2026, 4, 2)) == (Decimal("1.1525"), date(2026, 4, 2))

    second = FrankfurterSource(tmp_path, opener=opener)
    second.rates(date(2026, 3, 22), date(2026, 5, 29))
    assert second.http_calls == 0 and len(opener.urls) == 1


def test_source_refuses_more_than_ten_calls(tmp_path):
    source = FrankfurterSource(tmp_path, opener=FakeOpener())
    for day in range(1, 11):
        source.rates(date(2026, 3, day), date(2026, 5, 29))
    with pytest.raises(FxError):
        source.rates(date(2026, 3, 11), date(2026, 5, 29))


def test_source_unreachable_without_cache_is_a_clear_error(tmp_path):
    def offline(request, timeout):
        raise OSError("network down")

    with pytest.raises(FxError, match="failed and no cached rates"):
        FrankfurterSource(tmp_path, opener=offline).rates(date(2026, 3, 22), date(2026, 5, 29))


class BodyOpener:
    def __init__(self, body):
        self.body = body

    def __call__(self, request, timeout):
        return io.BytesIO(self.body.encode())


@pytest.mark.parametrize("body", ['{"message": "not found"}', "<html>", '{"base": "EUR", "rates": {"2026-04-02": {"USD": 0}}}'])
def test_bad_response_is_an_error_and_never_cached(tmp_path, body):
    with pytest.raises(FxError):
        FrankfurterSource(tmp_path, opener=BodyOpener(body)).rates(date(2026, 3, 22), date(2026, 5, 29))
    assert list(tmp_path.iterdir()) == []


def test_corrupt_cache_file_names_itself(tmp_path):
    (tmp_path / "fx_2026-03-22_2026-05-29.json").write_text("{oops", encoding="utf-8")
    with pytest.raises(FxError, match="delete it"):
        FrankfurterSource(tmp_path, opener=BodyOpener("unused")).rates(date(2026, 3, 22), date(2026, 5, 29))


def test_easter_monday_through_apply_fx():
    pln = trade(datetime(2026, 4, 6, tzinfo=timezone.utc), "PLN")
    apply_fx([pln], FxRates.from_eur_base(ECB))
    assert (pln.fx_rate, pln.fx_date) == (Decimal("0.3"), date(2026, 4, 2))


@pytest.mark.parametrize(
    "rates",
    [
        '{"2026-04-02": {"PLN": 4.2855}}',                       # no USD at all
        '{"2026-04-02": {"USD": 1.15}, "2026-04-03": {"PLN": 4.2}}',  # one day without USD
        '{"2026-04-02": {"USD": "1.15"}}',                       # string rate
        '{"2026-04-02": {"USD": true}}',                         # bool rate
        '{"2026-04-02": {"USD": -1.15}}',                        # negative rate
        '{"not-a-date": {"USD": 1.15}}',                         # bad date key
        '{"2026-04-02": [1.15]}',                                # row is not an object
    ],
)
def test_unusable_rates_are_rejected_and_never_cached(tmp_path, rates):
    body = '{"base": "EUR", "rates": ' + rates + "}"
    with pytest.raises(FxError):
        FrankfurterSource(tmp_path, opener=BodyOpener(body)).rates(date(2026, 3, 22), date(2026, 5, 29))
    assert list(tmp_path.iterdir()) == []
