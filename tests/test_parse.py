from datetime import datetime, timezone
from decimal import Decimal

import pytest

from ledger.brokers import read_broker_a, read_broker_b, read_broker_c
from ledger.parse import ParseError, normalize_ticker, parse_number, parse_side, to_utc


@pytest.mark.parametrize(
    "text, expected",
    [
        ("1 179,46", "1179.46"),
        ("1 179,46", "1179.46"),
        ("82,80", "82.80"),
        (" 5 ", "5"),
    ],
)
def test_parse_number_eu(text, expected):
    assert parse_number(text, decimal_comma=True) == Decimal(expected)


def test_parse_number_keeps_decimals_from_json():
    assert parse_number(Decimal("5.6")) == Decimal("5.6")
    assert parse_number(3) == Decimal(3)


@pytest.mark.parametrize("text", ["1O", "", "abc", "1,5", "NaN", "1e5", None, True])
def test_parse_number_rejects_garbage(text):
    with pytest.raises(ParseError) as err:
        parse_number(text)
    assert err.value.reason == "unparseable_number"


def test_normalize_ticker():
    assert normalize_ticker(" sap.de ") == "SAP"
    assert normalize_ticker("AAPL.US") == "AAPL"
    assert normalize_ticker("msft") == "MSFT"
    for empty in ("", "  ", None):
        with pytest.raises(ParseError) as err:
            normalize_ticker(empty)
        assert err.value.reason == "missing_ticker"


@pytest.mark.parametrize("text", ["BUY", "buy", "B", " b ", "Buy"])
def test_parse_side_buy(text):
    assert parse_side(text) == "BUY"


@pytest.mark.parametrize("text", ["SELL", "Sell", "S", "s"])
def test_parse_side_sell(text):
    assert parse_side(text) == "SELL"


@pytest.mark.parametrize("text", ["hold", "", None, "BS"])
def test_parse_side_bad(text):
    with pytest.raises(ParseError) as err:
        parse_side(text)
    assert err.value.reason == "bad_side"


def test_offset_timestamp_crosses_midnight_utc():
    assert to_utc("2026-05-05T00:40:00+02:00", "iso") == datetime(2026, 5, 4, 22, 40, tzinfo=timezone.utc)
    assert to_utc("2026-04-02T11:16:04Z", "iso") == datetime(2026, 4, 2, 11, 16, 4, tzinfo=timezone.utc)


def test_date_only_is_midnight_utc():
    assert to_utc("04/01/2026", "us") == datetime(2026, 4, 1, tzinfo=timezone.utc)
    assert to_utc("06.04.2026", "eu") == datetime(2026, 4, 6, tzinfo=timezone.utc)


@pytest.mark.parametrize("text, fmt", [("13/45/2026", "us"), ("31.02.2026", "eu"), ("2026-04-02T11:16:04", "iso"), ("", "us")])
def test_bad_dates(text, fmt):
    with pytest.raises(ParseError) as err:
        to_utc(text, fmt)
    assert err.value.reason == "bad_date"


def test_broker_a_bom_header_and_blank_lines(tmp_path):
    path = tmp_path / "broker_a.csv"
    path.write_bytes(
        "﻿Date,Symbol,Side,Quantity,Price,Commission\r\n"
        "04/01/2026,AAPL,BUY,80,231.29,1.00\r\n"
        "\r\n"
        "\r\n"
        "04/02/2026,AAPL,SELL,28,236.37,1.00\r\n".encode("utf-8")
    )
    records = read_broker_a(path)
    assert [r.source_row for r in records] == [2, 5]
    assert records[0].timestamp == "04/01/2026"  # BOM did not leak into the header
    assert records[0].raw == "04/01/2026,AAPL,BUY,80,231.29,1.00"
    assert records[0].currency == "USD"


def test_broker_b_fields(tmp_path):
    path = tmp_path / "broker_b.csv"
    path.write_text(
        "Trade Date;Instrument;Direction;Quantity;Price;Currency;Fee\n"
        "01.04.2026;ASML.NL;Buy;78;1 179,46;EUR;82,80\n",
        encoding="ascii",
    )
    (record,) = read_broker_b(path)
    assert (record.source_row, record.ticker, record.price, record.currency) == (2, "ASML.NL", "1 179,46", "EUR")
    assert record.decimal_comma


def test_broker_c_fill_numbering_and_raw(tmp_path):
    path = tmp_path / "broker_c.json"
    path.write_text(
        '{"orders": ['
        '{"symbol": "MSFT", "side": "BUY", "currency": "USD", "fills": ['
        '{"fill_id": "x", "executed_at": "2026-04-02T11:16:04Z", "quantity": "34", "price": 411.57, "fee": 5.6}]},'
        '{"symbol": "AZN", "side": "B", "currency": "GBP", "fills": ['
        '{"fill_id": "y", "executed_at": "2026-04-13T12:49:02+02:00", "quantity": "1O", "price": 104.98, "fee": 1.0}]}'
        "]}",
        encoding="utf-8",
    )
    records = read_broker_c(path)
    assert [r.source_row for r in records] == [1, 2]
    assert records[1].ticker == "AZN" and records[1].currency == "GBP"
    assert records[0].price == Decimal("411.57")
    assert records[0].raw == '{"fill_id":"x","executed_at":"2026-04-02T11:16:04Z","quantity":"34","price":411.57,"fee":5.6}'
