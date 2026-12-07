# CLAUDE.md

Take-home: a CLI that merges three messy broker exports into one USD ledger, computes FIFO realized P&L per ticker and logs every data problem. The full spec is in `TASK.md`. If anything here disagrees with `TASK.md`, `TASK.md` wins — point out the conflict to the user.

## Commands

```bash
python -m ledger --input data/ --out output/   # writes ledger.csv, pnl.csv, anomalies.csv
python -m pytest -q                            # must pass offline
```

## Ground rules

- Python 3.11+. The app uses the standard library only (`csv`, `json`, `decimal`, `datetime`, `urllib`, `argparse`). `pytest` is the only dev dependency (`requirements-dev.txt`).
- Money and quantities are `decimal.Decimal` end to end, never `float`. Build them from strings; for JSON numbers use `Decimal(str(x))` or `json.loads(..., parse_float=Decimal)`.
- Round only in the writers, `ROUND_HALF_UP`: `fx_rate` 6 dp, `price_usd` / `fee_usd` 4 dp, P&L columns 2 dp. All math, P&L included, uses unrounded values.
- Write decimals with `format(d, "f")`, never `str(d)`: no exponent notation (`1E+2`), `.` as the decimal point, no thousands separators.
- Time box is about 3 hours. Simple, readable functions over abstractions. No pandas.
- Reviewers read the commit history: small commits, one logical step each, pushed as you go (see Git).
- Tests never touch the network. The FX source must be injectable (a rates dict or a fake provider).

## Layout

```
ledger/
  __main__.py   CLI (argparse): --input, --out
  model.py      Trade and Anomaly dataclasses, REASONS
  parse.py      parse_number, parse_side, normalize_ticker, to_utc
  brokers.py    read_broker_a / read_broker_b / read_broker_c -> (trades, anomalies)
  fx.py         Frankfurter range fetch, disk cache, lookup with fallback
  pipeline.py   validate -> sort -> dedupe -> FX -> FIFO
  pnl.py        FIFO matching
  report.py     CSV writers
tests/
data/           input files from data.zip, committed as provided
output/         generated files, committed
```

## What is actually in the data

Checked against the provided `data.zip`. Line numbers are physical lines (header = 1).

### broker_a.csv (US)
- UTF-8 **with BOM**: open with `encoding="utf-8-sig"`, otherwise the first column is `﻿Date`.
- Header `Date,Symbol,Side,Quantity,Price,Commission`. Dates `MM/DD/YYYY`, date only, so `T00:00:00Z`. No currency column: everything is USD. `Commission` is the fee.
- Lines 36–37 are blank (they still count for `source_row`).
- Line 33: `13/45/2026` → `bad_date`.
- Line 45: quantity `0` → `non_positive_quantity`.
- Exact copies: line 8 = 7, line 43 = 16, line 49 = 24 → `duplicate` for 8, 43, 49. The last two sit far from their originals, so dedupe must not rely on adjacent rows.

### broker_b.csv (EU)
- `;`-separated, ASCII. Header `Trade Date;Instrument;Direction;Quantity;Price;Currency;Fee`.
- Dates `DD.MM.YYYY`. Decimal comma **and a space as the thousands separator** in ASML prices: `1 179,46` → `1179.46`. Remove spaces inside numbers (also ` `, ` `) before swapping `,` for `.`.
- Exchange suffixes: `ASML.NL`, `SAP.DE`, `NESN.CH`, `CDR.PL`, `AAPL.US` → cut from the first `.`, upper-case. `AAPL.US` becomes `AAPL` and shares one FIFO queue with broker A's AAPL (broker B sells it in EUR; P&L works on `price_usd`, so that's fine).
- Line 12 ` sap.de ` and line 50 `sap.de` → strip and upper-case → `SAP`.
- `Direction` is `Buy` / `Sell`.
- Line 15: price `-5` → `non_positive_price`.
- Line 40: currency `XYZ` → `unknown_currency`.
- Line 42: empty instrument → `missing_ticker`.

### broker_c.json
- Shape: `{"account", "exported_at", "orders": [{order_id, symbol, side, currency, fills: [{fill_id, executed_at, quantity, price, fee}]}]}`. Symbol, side and currency live on the order; each fill is one trade. 55 fills; `source_row` = 1-based fill index across all orders in document order, and `trade_id` is `C-<that index>`, not the `fill_id` field.
- Sides seen: `BUY`, `buy`, `B`, `SELL`, `Sell`, `S`, `hold`. Case-insensitive {`buy`, `b`} → BUY, {`sell`, `s`} → SELL, anything else → `bad_side` (fill 24, `hold`).
- `quantity` is a string; fill 19 has `"1O"` (letter O) → `unparseable_number`.
- `executed_at` has `Z` or `+02:00` offsets; convert to UTC. Fill 34 `2026-05-05T00:40:00+02:00` is `2026-05-04T22:40:00Z`, so its FX date is 2026-05-04.
- Fills 7, 9 and 10 repeat fill 6 (same `fill_id` `C-1003-1`). Fills 9 and 10 are exactly **1 s** later, so the window must be inclusive (`Δt <= 1 s`) or they slip through. `fill_id` is not part of the duplicate key; use the key from the spec.
- Currencies: USD, GBP (AZN), EUR (ADS).

### FX calendar traps
The ECB publishes no rates on weekends or TARGET holidays (checked: the API has no 2026-04-03 or 2026-04-06).
- B line 5, `06.04.2026` (Easter Monday, PLN): 04-03 to 04-06 have no rate → `fx_date` 2026-04-02.
- B line 9, `11.04.2026` (Saturday, PLN) → `fx_date` 2026-04-10.

### Expected results (a cross-check, not ground truth)
Worked out by reading the data, not by running code. If the output differs, find out why before changing anything, and never tune code to hit these numbers.
- `ledger.csv`: 159 rows (A 58, B 51, C 50).
- `anomalies.csv`: 14 rows. A: 8, 33, 43, 45, 49. B: 15, 40, 42. C: 7, 9, 10, 13, 19, 24.
- The only `sell_exceeds_holdings` should be C fill 13: TSLA holds 30 and sells 50, so 30 are matched and 20 are left out of P&L.
- `pnl.csv`: 10 tickers: AAPL, ADS, ASML, AZN, CDR, MSFT, NESN, NVDA, SAP, TSLA.

## Decisions the spec leaves open

Use these, and record each one in NOTES.md when it's made.

1. Duplicates: the 1 s window is inclusive. Compare only against kept rows of the same broker, walking in ledger order (`executed_at_utc`, then `trade_id`). Every later match, exact copies included, is logged as `duplicate`.
2. Validation runs before dedupe, so an invalid row is never the "kept row" a duplicate points to.
3. One reason per anomaly row. When a row has several problems, the first failing check wins in this order: `bad_date`, `missing_ticker`, `bad_side`, `unparseable_number`, `non_positive_quantity`, `non_positive_price`, `unknown_currency`. An empty fee is 0; a fee that doesn't parse is `unparseable_number`.
4. A `sell_exceeds_holdings` row stays in `ledger.csv` and is also listed in `anomalies.csv`.
5. Blank lines are skipped silently (they aren't anomalies) but still count for `source_row`. The header is never an anomaly.
6. `raw`: for CSV, the physical line exactly as in the file, minus the line ending and the BOM. For JSON, the fill object as compact JSON, `json.dumps(fill, ensure_ascii=False, separators=(",", ":"))`, keys in original order.
7. `anomalies.csv` is sorted by `source_file`, then `source_row` (numeric).
8. The `trade_id` tie-break is plain string order, so `A-10` comes before `A-9`. Don't "fix" this: the spec asks for it, and FIFO runs in this order.
9. P&L uses unrounded `price_usd`. Every fee of the ticker is subtracted, including the fee of an over-sized SELL.
10. FX: fetch with `base=EUR` (the raw ECB numbers) and compute USD per unit yourself in Decimal: EUR → `r["USD"]`, other currencies → `r["USD"] / r[CCY]`. This avoids a second rounding by the API.

## FX details

- One request: `GET https://api.frankfurter.dev/v1/{start}..{end}?base=EUR&symbols=USD,PLN,CHF,GBP`. The response looks like `{"amount":1.0,"base":"EUR","start_date":...,"end_date":...,"rates":{"2026-04-02":{"CHF":0.9213,"GBP":0.87253,"PLN":4.2855,"USD":1.1525},...}}`. Parse it with `parse_float=Decimal`.
- `start` = earliest non-USD UTC trade date minus 10 days, so the first trade can fall back too. `end` = latest trade date.
- One HTTP call on a cold cache, zero on a warm one. Cache the raw response at `.cache/fx_{start}_{end}.json` (gitignored). Keep a hard counter and raise if a run would go past 10 calls.
- Use `urllib.request` with a timeout and a `User-Agent` header.
- Lookup: the latest date `<=` the trade's UTC date that has the currency. If there is none, the range is wrong: raise, don't guess.
- USD trades: `fx_rate = 1`, `fx_date` = their UTC date, no lookup.
- If the API can't be reached and there is no cache, stop with a clear error. Never hard-code or invent rates in the app; fixture rates belong in tests only.

## Tests

A handful, fast and offline:
- Parsing: `1 179,46` → `1179.46`; ` sap.de ` → `SAP`; side mapping including `hold` → `bad_side`; `"1O"` → `unparseable_number`; a `+02:00` timestamp that crosses midnight UTC; date-only → `T00:00:00Z`; BOM header; `source_row` with blank lines.
- Dedupe: exact copy → duplicate; +1 s → duplicate; +2 s → kept; same values from another broker → kept.
- FX: weekend and Easter fallback against a fake rates dict.
- FIFO: a SELL that spans two lots; a SELL larger than holdings (only the matched part counts, row flagged); fees subtracted; `open_quantity`.

## Git

- `.gitignore`: `__pycache__/`, `.pytest_cache/`, `.venv/`, `.cache/`. Don't ignore `output/`.
- Commit and push after each step, imperative English messages. Roughly:
  1. Add task spec, project notes and input data
  2. Scaffold ledger package and CLI
  3. Parse broker A, B and C exports (with tests)
  4. Validate rows and log anomalies
  5. Detect duplicates within 1 second
  6. Convert to USD with cached ECB rates
  7. Compute FIFO realized P&L (with tests)
  8. Write output files and commit results for the provided data
  9. Add README and NOTES
- Don't squash or rewrite pushed history.

## NOTES.md and README.md

- NOTES.md has three sections: assumptions the data forced (the decisions above plus the data quirks), what I'd do next, time spent. Add to it while working, not at the end. Ask the user for the real time spent; don't make it up.
- README.md is at most 10 lines: requirements, install, run, test.

## Done when

- [ ] `python -m ledger --input data/ --out output/` works from a clean clone
- [ ] `pytest` passes with no network
- [ ] `output/` regenerated with the final code and committed
- [ ] Column names and order match TASK.md exactly, header row included
- [ ] Every `reason` is from the allowed list
- [ ] README ≤ 10 lines; NOTES.md has assumptions, next steps and time spent
- [ ] Pushed to a public GitHub repo
