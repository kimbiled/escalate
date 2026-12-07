from datetime import datetime, timedelta, timezone
from decimal import Decimal

from ledger.model import Trade
from ledger.pnl import compute_pnl

T0 = datetime(2026, 4, 1, tzinfo=timezone.utc)


def trade(row, side, quantity, price, fee="0", ticker="TSLA", fx_rate="1"):
    return Trade(
        broker="C", source_file="broker_c.json", source_row=row, raw=f"fill {row}",
        executed_at=T0 + timedelta(days=row), ticker=ticker, side=side,
        quantity=Decimal(quantity), price=Decimal(price), currency="USD", fee=Decimal(fee),
        fx_rate=Decimal(fx_rate),
    )


def test_sell_spans_two_lots():
    (book,), oversold = compute_pnl([
        trade(1, "BUY", "10", "100"),
        trade(2, "BUY", "10", "110"),
        trade(3, "SELL", "15", "120"),
    ])
    # 10 × (120 − 100) + 5 × (120 − 110)
    assert book.realized_pnl_usd == Decimal("250")
    assert (book.buys, book.sells, book.quantity_bought, book.quantity_sold) == (2, 1, 10 + 10, 15)
    assert book.open_quantity == Decimal("5")
    assert oversold == []


def test_sell_larger_than_holdings_counts_only_matched_part():
    (book,), oversold = compute_pnl([
        trade(12, "BUY", "30", "213.78", fee="2.57"),
        trade(13, "SELL", "50", "216.19", fee="4.32"),
    ])
    assert book.realized_pnl_usd == Decimal("30") * (Decimal("216.19") - Decimal("213.78")) - Decimal("2.57") - Decimal("4.32")
    assert book.quantity_sold == Decimal("50")
    assert book.open_quantity == Decimal("0")
    assert [(a.source_row, a.reason, a.raw) for a in oversold] == [(13, "sell_exceeds_holdings", "fill 13")]


def test_lots_bought_after_an_oversell_do_not_cover_it():
    (book,), oversold = compute_pnl([
        trade(1, "SELL", "5", "100"),
        trade(2, "BUY", "5", "90"),
    ])
    assert book.realized_pnl_usd == Decimal("0")
    assert book.open_quantity == Decimal("5")
    assert len(oversold) == 1


def test_fees_and_fx_use_usd_values():
    (book,), _ = compute_pnl([
        trade(1, "BUY", "2", "100", fee="1", fx_rate="1.5"),  # lot price_usd 150
        trade(2, "SELL", "2", "110", fee="1", fx_rate="1.5"),  # sell price_usd 165
    ])
    assert book.fees_usd == Decimal("3")
    assert book.realized_pnl_usd == Decimal("2") * Decimal("15") - Decimal("3")


def test_tickers_are_separate_and_sorted():
    books, _ = compute_pnl([
        trade(1, "BUY", "1", "10", ticker="MSFT"),
        trade(2, "BUY", "1", "10", ticker="AAPL"),
        trade(3, "SELL", "1", "12", ticker="MSFT"),
    ])
    assert [(b.ticker, b.open_quantity, b.realized_pnl_usd) for b in books] == [("AAPL", 1, 0), ("MSFT", 0, 2)]
