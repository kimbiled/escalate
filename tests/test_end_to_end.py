"""Whole pipeline on the provided data/ with made-up flat FX rates (no network)."""

import csv
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from ledger.fx import FxRates
from ledger.pipeline import run
from ledger.report import LEDGER_COLUMNS, fmt, write_anomalies, write_ledger, write_pnl

DATA = Path(__file__).resolve().parent.parent / "data"


class FlatRates:
    """Every weekday has the same made-up rate; weekends have none."""

    def __init__(self):
        self.calls = []

    def rates(self, start, end):
        self.calls.append((start, end))
        days = (start + timedelta(n) for n in range((end - start).days + 1))
        row = {"USD": Decimal("1.1"), "PLN": Decimal("4.4"), "CHF": Decimal("0.9"), "GBP": Decimal("0.8")}
        return FxRates.from_eur_base({d.isoformat(): row for d in days if d.weekday() < 5})


def test_provided_data():
    source = FlatRates()
    result = run(DATA, source)

    assert len(source.calls) == 1
    assert Counter(t.broker for t in result.ledger) == {"A": 58, "B": 51, "C": 50}
    assert [(a.source_file[:8], a.source_row, a.reason) for a in result.anomalies] == [
        ("broker_a", 8, "duplicate"),
        ("broker_a", 33, "bad_date"),
        ("broker_a", 43, "duplicate"),
        ("broker_a", 45, "non_positive_quantity"),
        ("broker_a", 49, "duplicate"),
        ("broker_b", 15, "non_positive_price"),
        ("broker_b", 40, "unknown_currency"),
        ("broker_b", 42, "missing_ticker"),
        ("broker_c", 7, "duplicate"),
        ("broker_c", 9, "duplicate"),
        ("broker_c", 10, "duplicate"),
        ("broker_c", 13, "sell_exceeds_holdings"),
        ("broker_c", 19, "unparseable_number"),
        ("broker_c", 24, "bad_side"),
    ]
    assert [b.ticker for b in result.pnl] == ["AAPL", "ADS", "ASML", "AZN", "CDR", "MSFT", "NESN", "NVDA", "SAP", "TSLA"]
    assert "C-13" in {t.trade_id for t in result.ledger}  # the over-sized SELL stays in the ledger

    by_id = {t.trade_id: t for t in result.ledger}
    assert by_id["B-9"].fx_date == date(2026, 4, 10)  # Saturday
    assert by_id["C-34"].executed_at_utc == "2026-05-04T22:40:00Z"
    assert by_id["A-2"].raw == "04/01/2026,AAPL,BUY,80,231.29,1.00"  # no BOM


def test_fmt_rounds_half_up_without_exponent_or_negative_zero():
    assert fmt(Decimal("0.00005"), 4) == "0.0001"
    assert fmt(Decimal("1E+2")) == "100"
    assert fmt(Decimal("-0.001"), 2) == "0.00"
    assert fmt(Decimal("1179.46")) == "1179.46"


def test_writers_headers_and_order(tmp_path):
    result = run(DATA, FlatRates())
    write_ledger(tmp_path / "ledger.csv", result.ledger)
    write_pnl(tmp_path / "pnl.csv", result.pnl)
    write_anomalies(tmp_path / "anomalies.csv", result.anomalies)

    rows = list(csv.reader((tmp_path / "ledger.csv").open(encoding="utf-8")))
    assert rows[0] == LEDGER_COLUMNS
    keys = [(r[2], r[0]) for r in rows[1:]]
    assert keys == sorted(keys)
    assert (tmp_path / "pnl.csv").read_text().splitlines()[0] == (
        "ticker,buys,sells,quantity_bought,quantity_sold,realized_pnl_usd,fees_usd,open_quantity"
    )
    assert (tmp_path / "anomalies.csv").read_text().splitlines()[0] == "source_file,source_row,reason,raw"


def test_every_input_row_is_in_the_ledger_or_dropped_with_a_reason():
    from ledger.brokers import read_all

    records = {(r.source_file, r.source_row) for r in read_all(DATA)}
    result = run(DATA, FlatRates())
    in_ledger = {(t.source_file, t.source_row) for t in result.ledger}
    dropped = {(a.source_file, a.source_row) for a in result.anomalies if a.reason != "sell_exceeds_holdings"}
    assert in_ledger.isdisjoint(dropped)
    assert in_ledger | dropped == records


def test_cli_reports_an_unwritable_output_folder_without_a_traceback(tmp_path, capsys):
    from ledger.__main__ import main

    cache = tmp_path / "cache"  # stays empty: USD-only input needs no FX request
    not_a_dir = tmp_path / "out.csv"
    not_a_dir.write_text("I am a file", encoding="utf-8")

    data = tmp_path / "in"
    data.mkdir()
    (data / "broker_a.csv").write_text("Date,Symbol,Side,Quantity,Price,Commission\n04/01/2026,AAPL,BUY,1,1.00,0\n", encoding="utf-8")
    (data / "broker_b.csv").write_text("Trade Date;Instrument;Direction;Quantity;Price;Currency;Fee\n", encoding="utf-8")
    (data / "broker_c.json").write_text('{"orders": []}', encoding="utf-8")

    code = main(["--input", str(data), "--out", str(not_a_dir), "--cache-dir", str(cache)])
    assert code == 2
    err = capsys.readouterr().err
    assert err.startswith("error: cannot write output to") and "Traceback" not in err
    assert not_a_dir.read_text(encoding="utf-8") == "I am a file"
