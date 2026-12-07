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
- ISO timestamps must carry an offset or `Z`; a naive date-time would be `bad_date` (ambiguous). A plain date is midnight UTC, like A and B. Fractional seconds are truncated on read, so sorting, the 1 s window and the written `executed_at_utc` agree.
- Broken shapes (none in the provided data, found in review): a CSV line whose field count differs from the header, or a broker C fill that is not an object, is logged as `unparseable_number` (the closest allowed reason) instead of being guessed: a short row would otherwise get fee 0, a long one a shifted price. A missing header column, invalid UTF-8/JSON or a broker C document without an `orders` list stops the run with a clear error (exit 2), since no row of that file can be trusted.

### Validation
- Validation runs before dedupe, so an invalid row is never the "kept row" a duplicate points to.
- One reason per anomaly row; the first failing check wins: broken shape (`unparseable_number`), `bad_date`, `missing_ticker`, `bad_side`, `unparseable_number` (quantity, price, fee), `non_positive_quantity`, `non_positive_price`, `unknown_currency`.
- An empty fee is 0; a fee that does not parse is `unparseable_number`. Negative fees are kept as given (could be rebates); none occur.

### Duplicates
- The 1 s window is inclusive (`Δt <= 1 s`). It has to be: C fills 9 and 10 repeat fill 6 exactly one second later.
- A row is compared only with *kept* rows of the same broker, walking in ledger order (`executed_at_utc`, then `trade_id`). The first is kept; every later match, exact copies included, is logged as `duplicate`.
- Dedupe does not rely on neighbouring rows: A 43 and A 49 repeat A 16 and A 24 from far up the file.
- In time order the latest kept row of a key is the closest one, so dedupe keeps one timestamp per key and stays linear (the first version compared with every kept row: 20k rows sharing a key took 12 s).
- Quantity and price compare as numbers (`10` == `10.0`). `fill_id` is not part of the key.
- The `trade_id` tie-break is plain string order (`A-10` before `A-9`), as the spec asks. FIFO runs in the same order.

### FX
- One request: `/v1/{start}..{end}?base=EUR&symbols=USD,PLN,CHF,GBP`, where `start` = earliest non-USD UTC trade date − 10 days (so the first trade can fall back over a long weekend) and `end` = latest non-USD trade date. USD trades need no rate.
- I fetch raw ECB numbers (base EUR) and compute USD per unit in Decimal: EUR → `USD`, X → `USD / X`. Asking the API for `base=USD` would add a second, hidden rounding.
- The raw response is cached in `.cache/fx_{start}_{end}.json` (gitignored): 1 HTTP call on a cold cache, 0 on a warm one. A hard counter refuses an 11th call. If the API is down and there is no cache, the run stops with a clear error; rates are never invented.
- Lookup: the latest publication date `<=` the trade's UTC date. The ECB has no 2026-04-03 (Good Friday) or 2026-04-06 (Easter Monday), so B 5 (06.04, PLN) uses 2026-04-02; B 9 (Saturday 11.04) uses 2026-04-10. C 34 `2026-05-05T00:40+02:00` is 2026-05-04 in UTC and uses that day's rate.
- If no earlier date exists the run fails instead of guessing.
- A response is validated (base EUR, a non-empty `rates` object, a valid date and a USD rate on every day, every rate a JSON number > 0) *before* it is cached, so a 200 with an error body cannot poison later runs. A corrupt cache file fails with its path and "delete it to fetch again".

### P&L
- FIFO per ticker across all brokers, in ledger order. Lots carry unrounded `price_usd`; rounding happens only in the writers.
- A SELL larger than the open lots stays in `ledger.csv` and is also listed in `anomalies.csv` as `sell_exceeds_holdings`. Only its matched part is in P&L; the rest does not open a short, and later BUYs do not cover it. Only C 13 hits this: TSLA holds 30 and sells 50.
- `realized_pnl_usd` subtracts every fee of the ticker, BUY fees and the over-sized SELL's fee included.
- Date-only trades (A, B) sit at `T00:00:00Z`, so on the same day they come before broker C's timed fills. That decides which lot a SELL matches; it is a consequence of the spec's ordering rule, not a choice.

## What I'd do next

- Keep broker C `raw` byte-exact: today a fill is re-serialised, so `2.50` would print as `2.5` (no such value in the data). Slicing the fill's text from the source would fix it.
- Cut exchange suffixes for broker B only. Today `.` is cut for every broker, so a US symbol like `BRK.B` from A or C would become `BRK`.
- Cap the FX fallback (e.g. 5 days) and flag stale rates; today an odd gap falls back without limit (visible in `fx_date`, but not flagged).
- Write output files atomically (temp file + rename) so a failed run never leaves a mix of old and new files.
- Support quoted CSV fields with embedded newlines (needs a line-tracking reader).
- A summary line per broker (rows read / kept / dropped) in the CLI output, and a `--offline` flag that only uses the cache.
- Code was reviewed by two independent agent passes (spec correctness with hand-recomputed rows, and silent-failure hunting), then by a per-module QA pass. Their robustness findings that were cheap to fix are fixed (malformed rows, FX response validation, linear dedupe, clean exit code 2 for unwritable `--out`, oversized CSV fields, unreadable JSON); the rest is this list.
- The assignment text (`TASK.md`) is deliberately not committed: it is the issuer's material. `CLAUDE.md` refers to it by name.

## Time spent

About 1.5 hours in total.
