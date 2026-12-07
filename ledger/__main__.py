"""CLI: python -m ledger --input data/ --out output/"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ledger",
        description="Merge broker exports into one USD ledger with FIFO P&L.",
    )
    parser.add_argument("--input", required=True, type=Path, help="folder with broker_a.csv, broker_b.csv, broker_c.json")
    parser.add_argument("--out", required=True, type=Path, help="folder for ledger.csv, pnl.csv, anomalies.csv")
    args = parser.parse_args(argv)

    if not args.input.is_dir():
        parser.error(f"input folder not found: {args.input}")
    args.out.mkdir(parents=True, exist_ok=True)
    print("not implemented yet", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
