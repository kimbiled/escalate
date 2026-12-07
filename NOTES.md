# Notes

## Assumptions the data forced

### Reading the files
- `broker_a.csv` starts with a UTF-8 BOM; files are opened as `utf-8-sig`. `raw` never contains the BOM.
- `source_row` for CSV is the physical line (header = 1). Blank lines (A 36–37) are skipped silently but still counted; they are not anomalies. The header is never an anomaly.
- CSV lines are read one at a time, so a quoted field with an embedded newline would break the line count. No export has one.
- Broker A has no currency column: everything is USD. `Commission` is the fee.
- Broker B: `;`, `DD.MM.YYYY`, decimal comma **and** a space as thousands separator (`1 179,46` → `1179.46`). Spaces (also no-break and thin spaces) are removed only for B, before `,` → `.`. For A a `,` in a number is `unparseable_number`, not a guessed separator.
- Tickers: strip, cut at the first `.`, upper-case. ` sap.de ` → `SAP`; `AAPL.US` → `AAPL`, so broker B's AAPL sells share one FIFO queue with broker A's AAPL buys.
- Broker C: symbol, side and currency live on the order, each fill is one trade. `source_row` is the 1-based fill index across all orders; `fill_id` is ignored (it repeats: fills 6, 7, 9, 10 are all `C-1003-1`).
- Broker C `raw` is the fill as compact JSON (`separators=(",", ":")`, keys in file order). Numbers are re-printed by Python, so `1.0` stays `1.0` but a hypothetical `1.10` would become `1.1`.
- Sides: case-insensitive `buy`/`b` → BUY, `sell`/`s` → SELL, anything else (`hold`) → `bad_side`.
- ISO timestamps must carry an offset or `Z`; a naive date-time would be `bad_date` (ambiguous). A plain date is midnight UTC, like A and B.

### Validation
- Validation runs before dedupe, so an invalid row is never the "kept row" a duplicate points to.
- One reason per anomaly row; the first failing check wins: `bad_date`, `missing_ticker`, `bad_side`, `unparseable_number` (quantity, price, fee), `non_positive_quantity`, `non_positive_price`, `unknown_currency`.
- An empty fee is 0; a fee that does not parse is `unparseable_number`. Negative fees are kept as given (could be rebates); none occur.

### Duplicates
- The 1 s window is inclusive (`Δt <= 1 s`). It has to be: C fills 9 and 10 repeat fill 6 exactly one second later.
- A row is compared only with *kept* rows of the same broker, walking in ledger order (`executed_at_utc`, then `trade_id`). The first is kept; every later match, exact copies included, is logged as `duplicate`.
- Dedupe does not rely on neighbouring rows: A 43 and A 49 repeat A 16 and A 24 from far up the file.
- Quantity and price compare as numbers (`10` == `10.0`). `fill_id` is not part of the key.
- The `trade_id` tie-break is plain string order (`A-10` before `A-9`), as the spec asks. FIFO runs in the same order.

## What I'd do next

## Time spent
