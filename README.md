# Multi-broker trade ledger

Requires Python 3.11+. The app uses the standard library only; tests need `pytest`.

```bash
python -m ledger --input data/ --out output/   # writes ledger.csv, pnl.csv, anomalies.csv
pip install -r requirements-dev.txt && python -m pytest -q   # offline tests
```

FX rates come from api.frankfurter.dev (one request, cached in `.cache/`). Decisions and assumptions: [NOTES.md](NOTES.md).
