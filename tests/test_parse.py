from datetime import datetime, timezone
from decimal import Decimal

import pytest

from ledger.brokers import InputError, read_broker_a, read_broker_b, read_broker_c
from ledger.model import Anomaly, RawRecord, Trade
from ledger.parse import ParseError, normalize_ticker, parse_number, parse_side, to_utc
from ledger.validate import validate


def raw_record(**overrides):
    fields = dict(
        broker="B", source_file="broker_b.csv", source_row=2, raw="line",
        timestamp="01.04.2026", timestamp_format="eu", ticker="ASML.NL", side="Buy",
        quantity="78", price="1 179,46", currency="EUR", fee="82,80", decimal_comma=True,
    )
    fields.update(overrides)
    return RawRecord(**fields)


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


def test_validate_good_row():
    trade = validate(raw_record())
    assert isinstance(trade, Trade)
    assert (trade.trade_id, trade.ticker, trade.side) == ("B-2", "ASML", "BUY")
    assert (trade.quantity, trade.price, trade.fee) == (Decimal("78"), Decimal("1179.46"), Decimal("82.80"))


def test_validate_empty_fee_is_zero():
    assert validate(raw_record(fee="")).fee == Decimal("0")


@pytest.mark.parametrize(
    "overrides, reason",
    [
        ({"timestamp": "31.02.2026"}, "bad_date"),
        ({"ticker": ""}, "missing_ticker"),
        ({"side": "hold"}, "bad_side"),
        ({"quantity": "1O"}, "unparseable_number"),
        ({"fee": "x"}, "unparseable_number"),
        ({"quantity": "0"}, "non_positive_quantity"),
        ({"price": "-5"}, "non_positive_price"),
        ({"currency": "XYZ"}, "unknown_currency"),
        # several problems: the first check in the fixed order wins
        ({"timestamp": "bad", "ticker": "", "price": "-5"}, "bad_date"),
        ({"quantity": "0", "currency": "XYZ"}, "non_positive_quantity"),
    ],
)
def test_validate_reasons(overrides, reason):
    result = validate(raw_record(**overrides))
    assert isinstance(result, Anomaly)
    assert (result.reason, result.source_row, result.raw) == (reason, 2, "line")


def test_csv_rows_with_wrong_field_count_are_logged_not_guessed(tmp_path):
    path = tmp_path / "broker_a.csv"
    path.write_text(
        "Date,Symbol,Side,Quantity,Price,Commission\n"
        "04/01/2026,AAPL,BUY,80,231.29\n"           # short: fee would silently become 0
        "04/01/2026,AAPL,BUY,80,1,179.46,1.00\n",   # long: price would silently become 1
        encoding="utf-8",
    )
    results = [validate(r) for r in read_broker_a(path)]
    assert [(a.source_row, a.reason) for a in results] == [(2, "unparseable_number"), (3, "unparseable_number")]


def test_csv_header_missing_a_column_stops_the_run(tmp_path):
    path = tmp_path / "broker_a.csv"
    path.write_text("Date,Symbol,Side,Quantity,Price,Fees\n", encoding="utf-8")
    with pytest.raises(InputError, match="Commission"):
        read_broker_a(path)


def test_broker_c_fill_that_is_not_an_object_is_counted_and_logged(tmp_path):
    path = tmp_path / "broker_c.json"
    path.write_text(
        '{"orders": [{"symbol": "MSFT", "side": "BUY", "currency": "USD", "fills": [null, "x"]},'
        ' {"symbol": "MSFT", "side": "BUY", "currency": "USD", "fills": null}]}',
        encoding="utf-8",
    )
    results = [validate(r) for r in read_broker_c(path)]
    assert [(a.source_row, a.reason, a.raw) for a in results] == [(1, "unparseable_number", "null"), (2, "unparseable_number", '"x"')]


@pytest.mark.parametrize("body", ['[]', '{"orders": null}', '{"orders": [1]}', '{"orders": [{"fills": 5}]}'])
def test_broker_c_bad_structure_is_a_clear_error(tmp_path, body):
    path = tmp_path / "broker_c.json"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(InputError):
        read_broker_c(path)


def test_sub_second_timestamps_are_truncated():
    assert to_utc("2026-04-13T12:49:02.900+02:00", "iso") == datetime(2026, 4, 13, 10, 49, 2, tzinfo=timezone.utc)


def test_oversized_csv_field_is_one_anomaly_not_a_crash(tmp_path):
    path = tmp_path / "broker_a.csv"
    path.write_text(
        "Date,Symbol,Side,Quantity,Price,Commission\n"
        f'04/01/2026,"{"X" * 200_000}",BUY,1,1.00,0\n'
        "04/02/2026,AAPL,BUY,1,1.00,0\n",
        encoding="utf-8",
    )
    results = [validate(r) for r in read_broker_a(path)]
    assert [(r.source_row, getattr(r, "reason", "kept")) for r in results] == [(2, "unparseable_number"), (3, "kept")]


@pytest.mark.parametrize("body", ["[" * 100_000 + "]" * 100_000, '{"orders": [], "n": ' + "9" * 5000 + "}"])
def test_unreadable_json_is_a_clear_input_error(tmp_path, body):
    from ledger.brokers import read_all

    (tmp_path / "broker_a.csv").write_text("Date,Symbol,Side,Quantity,Price,Commission\n", encoding="utf-8")
    (tmp_path / "broker_b.csv").write_text("Trade Date;Instrument;Direction;Quantity;Price;Currency;Fee\n", encoding="utf-8")
    (tmp_path / "broker_c.json").write_text(body, encoding="utf-8")
    with pytest.raises(InputError, match="broker_c.json"):
        read_all(tmp_path)
