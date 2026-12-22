# Invest research engine

Offline-first Python research engine for auditable fundamental and portfolio analysis. It combines recorded real provider snapshots, deterministic calculations, point-in-time evidence selection and replayable manifests, with a small command-line interface.

## Capabilities

- **Evidence and providers**: append-only evidence records, dated caches, HTTP snapshot caching with redacted credentials, and clients for SEC EDGAR, GLEIF, OpenFIGI, Marketstack, Finnhub, FMP, EODHD and ECB.
- **Identity**: issuer, security and listing registry derived from recorded provider responses, covering LEI, CIK, ISIN, FIGI, MIC, currency, venues, historical tickers, depositary receipts and delistings. Ambiguous tickers are rejected.
- **Filings and point-in-time facts**: SEC submissions and companyfacts normalization, acceptance-time filtering, balance-sheet reconciliation and recorded real filing excerpts.
- **Market data**: dated FX and corporate actions (ticker changes, delistings, splits) with multi-currency lot aggregation by issuer.
- **Valuation**: deterministic FCFF DCF, temporary tariff overlays and dependency graph checks (cycle, unit and WACC validation).
- **Coverage**: pilot market-by-field scorecard with visible gaps, fallbacks and provider/legal notes.
- **Reports and replay**: text/JSON CLI reports with evidence, diagnostics, cost summary and manifests; replay verifies recorded input digests with zero external calls.

Detailed status, decisions, limitations and next tasks are tracked in `PROGRESS.md`.

## Requirements

- Python 3.11+
- No runtime dependencies; tests use the standard library `unittest`
- Copy `.env.example` to `.env` for live provider probes; `.env` is gitignored

## Commands

```bash
# Fictional valuation and tariff fixture
PYTHONPATH=src python3 -m invest offline-case --format text
PYTHONPATH=src python3 -m invest offline-case --format json --output runs/offline.json

# Pilot coverage scorecard (recorded snapshot; --live refreshes via providers)
PYTHONPATH=src python3 -m invest coverage --format text
PYTHONPATH=src python3 -m invest coverage --live --format json

# Identity resolution
PYTHONPATH=src python3 -m invest identity --ticker RACE --mic XNYS --format json
PYTHONPATH=src python3 -m invest identity --isin TW0002330008 --format json
PYTHONPATH=src python3 -m invest identity --ticker FB --mic XNAS --format json

# Combined data and identity report
PYTHONPATH=src python3 -m invest data-case --format text
PYTHONPATH=src python3 -m invest data-case --format json --output runs/data-case.json

# Replay any saved report from its manifest
PYTHONPATH=src python3 -m invest replay runs/data-case.json --format text

# Tests and static checks
PYTHONPATH=src python3 -m unittest discover -s tests -v
ruff check .
ruff format --check .
pylint src tests
```

Optional editable install:

```bash
python3 -m pip install -e ".[dev]" --no-build-isolation
invest data-case --format text
```

## Project structure

```text
src/invest/
  cli.py, config.py, errors.py, units.py
  valuation/   FCFF DCF, temporary tariff overlay, dependency graph
  market/      identity registry/resolution, FX and corporate actions, lots
  data/        evidence, HTTP cache, provider clients, SEC parser, coverage
  cases/       fictional offline case, real-data identity report
  reporting/   text/JSON renderers
fixtures/real/ recorded real provider responses and evidence excerpts
tests/         unittest suite
```

## Data and verification

`fixtures/real/` contains recorded responses from live public and configured provider APIs with source URLs, retrieval timestamps and digests. API keys are redacted from stored URLs and cache metadata. Provider coverage gaps — including local non-US filing routes, analyst feeds and some local-market price/FX lines — are reported explicitly rather than filled with fabricated values. The fictional valuation fixture is separate and labelled as illustrative.
