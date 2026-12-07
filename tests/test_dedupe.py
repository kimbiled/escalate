from datetime import datetime, timedelta, timezone
from decimal import Decimal

from ledger.model import Trade
from ledger.pipeline import dedupe, sort_trades

T0 = datetime(2026, 4, 13, 10, 49, 2, tzinfo=timezone.utc)


def trade(row, broker="C", seconds=0, quantity="10", price="104.98"):
    return Trade(
        broker=broker, source_file=f"broker_{broker.lower()}", source_row=row, raw=f"raw {row}",
        executed_at=T0 + timedelta(seconds=seconds), ticker="AZN", side="BUY",
        quantity=Decimal(quantity), price=Decimal(price), currency="GBP", fee=Decimal("0.42"),
    )


def run(*trades):
    kept, dups = dedupe(sort_trades(list(trades)))
    return [t.trade_id for t in kept], [(d.source_row, d.reason) for d in dups]


def test_exact_copy_is_duplicate():
    assert run(trade(6), trade(7)) == (["C-6"], [(7, "duplicate")])


def test_one_second_later_is_duplicate():
    assert run(trade(6), trade(9, seconds=1), trade(10, seconds=1)) == (["C-6"], [(10, "duplicate"), (9, "duplicate")])


def test_two_seconds_later_is_kept():
    assert run(trade(6), trade(9, seconds=2)) == (["C-6", "C-9"], [])


def test_same_values_from_another_broker_are_kept():
    assert run(trade(6, broker="C"), trade(6, broker="A")) == (["A-6", "C-6"], [])


def test_different_quantity_is_kept():
    assert run(trade(6), trade(8, quantity="15")) == (["C-6", "C-8"], [])


def test_equal_decimals_with_different_scale_match():
    assert run(trade(6, quantity="10"), trade(7, quantity="10.0")) == (["C-6"], [(7, "duplicate")])


def test_far_away_copy_is_matched_regardless_of_file_order():
    # broker A line 43 repeats line 16 but sits far below it in the file
    assert run(trade(43, broker="A"), trade(17, broker="A", seconds=3600), trade(16, broker="A")) == (
        ["A-16", "A-17"],
        [(43, "duplicate")],
    )


def test_sort_uses_plain_string_trade_id():
    assert [t.trade_id for t in sort_trades([trade(9), trade(10)])] == ["C-10", "C-9"]
