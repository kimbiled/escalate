"""CLI: python -m ledger --input data/ --out output/"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .brokers import InputError
from .fx import FrankfurterSource, FxError
from .pipeline import run
from .report import write_anomalies, write_ledger, write_pnl


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ledger",
        description="Merge broker exports into one USD ledger with FIFO P&L.",
    )
    parser.add_argument("--input", required=True, type=Path, help="folder with broker_a.csv, broker_b.csv, broker_c.json")
    parser.add_argument("--out", required=True, type=Path, help="folder for ledger.csv, pnl.csv, anomalies.csv")

    parser.add_argument("--cache-dir", type=Path, default=Path(".cache"), help="where FX responses are cached (default .cache)")
    args = parser.parse_args(argv)

    if not args.input.is_dir():
        parser.error(f"input folder not found: {args.input}")

    source = FrankfurterSource(args.cache_dir)
    try:
        result = run(args.input, source)
    except (FxError, InputError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2

    try:
        args.out.mkdir(parents=True, exist_ok=True)
        write_ledger(args.out / "ledger.csv", result.ledger)
        write_pnl(args.out / "pnl.csv", result.pnl)
        write_anomalies(args.out / "anomalies.csv", result.anomalies)
    except OSError as err:  # --out is a file, not writable, disk full, ...
        print(f"error: cannot write output to {args.out}: {err.strerror or err}", file=sys.stderr)
        return 2
    print(
        f"ledger: {len(result.ledger)} trades, pnl: {len(result.pnl)} tickers, "
        f"anomalies: {len(result.anomalies)}, FX HTTP calls: {source.http_calls} -> {args.out}/"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
