# Invest research engine

Offline-first Python research engine for auditable fundamental and portfolio analysis. It combines recorded real provider snapshots, deterministic calculations, point-in-time evidence selection and replayable manifests, with a small command-line interface.

## Capabilities

- **Evidence and providers**: append-only evidence records, dated caches and resilient acquisition policies — provider-specific rate limits, daily/monthly quotas, concurrency limits, bounded retries with backoff/jitter and Retry-After, timeouts, single-flight deduplication, freshness/stale/negative caches, circuit breakers and metrics. Clients cover SEC EDGAR, GLEIF, OpenFIGI, Marketstack, Finnhub, FMP, EODHD, ECB, ESEF, Taiwan MOPS and public macro/volatility/event sources.
- **Identity**: issuer, security and listing registry derived from recorded provider responses, covering LEI, CIK, ISIN, FIGI, MIC, currency, venues, historical tickers, depositary receipts and delistings. Ambiguous tickers are rejected.
- **Filings and point-in-time facts**: SEC submissions and companyfacts normalization, acceptance-time filtering, balance-sheet reconciliation and recorded real filing excerpts. Global statements support also parses European ESEF xBRL-JSON, Taiwan MOPS inline XBRL, bilingual translated labels, explicit units and corrected-release claim versions.
- **Consolidated cash-flow model**: real-issuer FCFF driver bridge, base/bear/bull scenarios, WACC/terminal-growth sensitivity, input refusals and balance/cash checks.
- **Market data**: dated FX and corporate actions (ticker changes, delistings, splits) with multi-currency lot aggregation by issuer.
- **Valuation**: deterministic FCFF DCF, temporary tariff overlays and dependency graph checks (cycle, unit and WACC validation).
- **Coverage**: pilot market-by-field scorecard with visible gaps, fallbacks and provider/legal notes.
- **Company intelligence**: generic evidence-based business-model classification, segment mix, moat/threats, financial analysis, management/capital allocation, guidance extraction and accuracy, red flags, economic peer discovery with separate baskets, developments, shared-condition integration, and citation-validated AI research with budget/token/cost tracking.
- **Shared conditions**: dated macro, volatility, event-duration and sector-cycle outputs with FRED/ALFRED vintages, recession/crash/financial-stress bands (no uncalibrated probabilities), VX futures and VIX options activity, independent US/Europe/Asia panels, freshness fallbacks, uncertainty bands, staleness/missingness flags and explicit separation from company valuations.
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

# Global statements, translations, corrected release and cash-flow model report
PYTHONPATH=src python3 -m invest statements-case --format text
PYTHONPATH=src python3 -m invest statements-case --format json --output runs/statements-case.json

# Shared macro, volatility, event-duration and sector conditions
PYTHONPATH=src python3 -m invest conditions-case --format text
PYTHONPATH=src python3 -m invest conditions-case --format json --output runs/conditions-case.json

# Company intelligence (offline deterministic; add --live-ai for controlled OpenAI calls)
PYTHONPATH=src python3 -m invest company-case --companies ferrari,salesforce --format text
PYTHONPATH=src python3 -m invest company-case --companies ferrari,salesforce --live-ai --format json --output runs/company-case.json

# Diagnostic provider health, credentials and daily usage
PYTHONPATH=src python3 -m invest providers status --format text
PYTHONPATH=src python3 -m invest providers status --format json

# Replay any saved report from its manifest
PYTHONPATH=src python3 -m invest replay runs/conditions-case.json --format text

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
  valuation/   FCFF DCF, consolidated FCFF model, temporary tariff, dependency graph
  market/      identity registry/resolution, FX and corporate actions, lots
  statements/  ESEF and MOPS parsers, translation evidence, release versions
  conditions/  dated macro series, risk, volatility, event and regional sector models
  data/        evidence, resilient HTTP layer/policies, providers, SEC parser, coverage
  cases/       offline, data/identity, statements and conditions reports
  reporting/   text/JSON renderers
  facts.py, artifacts.py  shared fact fields, hashing, manifests and envelopes
fixtures/real/ recorded real provider responses and evidence excerpts
tests/         unittest suite
```

## Data and verification

`fixtures/real/` contains recorded responses from live public and configured provider APIs with source URLs, retrieval timestamps and digests. This includes SEC annual/interim filings, Ferrari ESEF xBRL-JSON (with recovered publication date; validation messages unavailable), TSMC Taiwan MOPS inline XBRL, corrected-release filing metadata, macro series from ECB/US Treasury/World Bank, Cboe VIX/SPX history, Federal Register event documents and EODHD sector ETF prices. API keys are redacted from stored URLs and cache metadata. Provider coverage gaps — including analyst feeds and unintegrated local filing routes — are reported explicitly rather than filled with fabricated values. The fictional valuation fixture is separate and labelled as illustrative; forecast paths in the real-issuer cash-flow model are explicit illustrative assumptions, not guidance.
