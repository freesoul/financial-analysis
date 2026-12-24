# Invest research engine

Offline-first Python research engine for auditable fundamental and portfolio analysis: recorded real provider snapshots, deterministic calculations, point-in-time evidence and replayable manifests, with a small CLI.

**Milestone 7.2 complete (A–D + reliability audit):** strategic and adaptive asset allocation, built on the live read-only IBKR/eToro sync (100% instrument identity coverage, cross-broker consolidation, dated snapshots, revision-aware history, manual external assets). Investor profiles and capital market assumptions are anchored on automatically sourced, provenance-tagged macro inputs (live FRED); strategic allocation spans nine audited methodologies over asset classes with capital-vs-risk decomposition and hard constraints; empirical/shrinkage/stress/forward covariance is estimated from benchmark histories; tactical overlays derive from the M3 macro/risk/valuation conditions with hysteresis and persistence; Monte-Carlo/block-bootstrap drawdown, multi-period projections, 14 stress scenarios and a transparent multi-criteria selection (with the current portfolio as a candidate) feed a comprehensive report; constrained AI interpretation is opt-in and privacy-guarded. See the [allocation record](docs/15_strategic_and_adaptive_allocation.md), the [reliability acceptance report](docs/16_allocation_reliability_acceptance.md), the [broker setup appendix](docs/07_2_broker_integration.md) and the [sanitized implementation audit](docs/07_3_broker_implementation_audit.md). Milestone 7.2E (advanced red flags / thesis monitoring) is scoped but not started.

## Capabilities

- **Evidence/providers:** append-only evidence, dated caches, rate limits/quotas, concurrency, bounded retries/backoff, timeouts, single-flight deduplication, stale/negative caching, circuit breakers and metrics; clients for SEC, GLEIF, OpenFIGI, Marketstack, Finnhub, FMP, EODHD, ECB, ESEF, MOPS and public macro/volatility/event sources.
- **Identity/statements:** issuer/instrument/listing registry (LEI, CIK, ISIN, FIGI, MIC, tickers, ADRs, delistings); SEC 10-K/10-Q, ESEF xBRL-JSON, MOPS inline XBRL, bilingual labels/units, corrected-release versions and out-of-scope SSE/EDINET/OpenDART notes.
- **Conditions:** dated macro, volatility, event-duration and sector-cycle panels with FRED/ALFRED vintages, recession/crash/stress bands, freshness fallbacks and explicit uncertainty/missingness.
- **Company intelligence:** generic business/segment/financial/management/guidance/red-flag/peer/condition research with grounded AI citations, claim validation, budget/token accounting and deterministic replay.
- **Economic dependencies:** canonical shared factors, recursive discovery, research graph/calculation DAG compilation, shock transmission, cache invalidation, deterministic estimation hierarchy A–F, shared numerical scenarios and company inspection CLI/Mermaid.
- **Valuation:** 17 versioned templates, currency-matched cost of capital, FCFF/fade/high-growth/reverse DCF, relative/peer/SOTP, bank residual income, REIT NAV/AFFO and specialist models; scenarios, sensitivities, break-even/market-implied analysis, frozen-before-external cross-checks, XLSX export and replay.
- **Generic research/valuation:** `invest analyze TICKER [...]` unifies identity, annual/interim/TTM financials, business/management/guidance/red-flag/peer/dependency research, shared conditions, adversarial review, AI stability diagnostics, valuation, claim bounds and external checks. See [generic research report](docs/05_generic_research_reliability.md).
- **Portfolio inventory:** `invest portfolio import|validate|overview|...` imports IBKR/eToro/generic/manual statements into canonical multi-account/multi-currency accounting with raw provenance, lots, corporate actions, reconciliation, optional analysis enrichment and no look-through double counting. See [portfolio inventory](docs/07_portfolio_inventory.md).
- **Portfolio risk/stress:** `invest portfolio risk|correlations|stress|factors|liquidity|performance|risk-report` provides TWR/XIRR performance, risk/correlation/risk-contribution analytics, factor look-through, multi-asset models, historical/hypothetical/custom stress, liquidity/survivability and JSON/Markdown/XLSX/SVG exports. See [risk report](docs/09_portfolio_risk_and_stress_testing.md) and [correctness/readiness](docs/10_portfolio_correctness_and_allocation_readiness.md).
- **Strategic/adaptive allocation:** `invest portfolio policy|assumptions|strategic-allocation|tactical-allocation|allocation-compare|allocation-stress|allocation-report` provides investor profiles, auto-sourced capital market assumptions with provenance, nine allocation methodologies with capital-vs-risk decomposition, empirical covariance, condition-derived tactical overlays, Monte-Carlo/bootstrap drawdown and constraint audits, transparent multi-criteria selection, and a consolidated Markdown/JSON/Excel report. See [allocation record](docs/15_strategic_and_adaptive_allocation.md) and [reliability acceptance](docs/16_allocation_reliability_acceptance.md).
- **Reports/replay:** text/JSON CLI reports with evidence, diagnostics, cost summaries and manifests; replay verifies input digests with zero external calls.

Detailed status/decisions/limitations are in `PROGRESS.md`; historical audit reports are in `docs/04`–`docs/16` and `docs/audit/`.

## Requirements

- Python 3.11+
- No runtime dependencies; tests use standard-library `unittest`
- Copy `.env.example` to `.env` for live provider probes (`.env` is gitignored)

## Commands

```bash
# Offline fictional valuation/tariff fixture
PYTHONPATH=src python3 -m invest offline-case --format text

# Provider coverage, identity, data/statements and conditions reports
PYTHONPATH=src python3 -m invest coverage --format text
PYTHONPATH=src python3 -m invest identity --ticker RACE --mic XNYS --format json
PYTHONPATH=src python3 -m invest data-case --format text
PYTHONPATH=src python3 -m invest statements-case --format text
PYTHONPATH=src python3 -m invest conditions-case --format text

# Company intelligence and economic dependencies
PYTHONPATH=src python3 -m invest company-case --companies ferrari,salesforce --format text
PYTHONPATH=src python3 -m invest drivers-case --company ferrari,salesforce --format text
PYTHONPATH=src python3 -m invest drivers-research --company xom,dal,tsmc,ferrari,salesforce --format text
PYTHONPATH=src python3 -m invest providers status --format text

# Valuation cases, templates and replay
PYTHONPATH=src python3 -m invest valuation-case --format text
PYTHONPATH=src python3 -m invest valuation-templates --format json
PYTHONPATH=src python3 -m invest replay fixtures/real/valuation/live_valuation_report.json --format text

# Generic research + valuation for arbitrary supported tickers
PYTHONPATH=src python3 -m invest analyze NVDA,V,NFLX,ASML,NVO --research-depth standard --budget 5.0 --cache-dir /tmp/invest_analyze_cache --format json
PYTHONPATH=src python3 -m invest valuation-stock --ticker ADBE,KO,NVS --format json --cache-dir /tmp/invest_generic_cache --budget-eur 3.0

# Portfolio inventory (Milestone 7.0)
PYTHONPATH=src python3 -m invest portfolio import --broker ibkr --file fixtures/synthetic/portfolio/ibkr_statement.csv --portfolio /tmp/portfolio.json --fx-rates fixtures/synthetic/portfolio/fx_rates.json
PYTHONPATH=src python3 -m invest portfolio overview --portfolio /tmp/portfolio.json --format text
PYTHONPATH=src python3 -m invest portfolio validate --portfolio /tmp/portfolio.json --format json

# Portfolio risk/stress (Milestone 7.1)
PYTHONPATH=src python3 -m invest portfolio performance --portfolio fixtures/synthetic/portfolio/diversified_portfolio.json --market-data fixtures/synthetic/portfolio/risk_market_data.json --analysis-results docs/audit/wp_a_dependency_results_v2.json --as-of 2026-12-22 --format json
PYTHONPATH=src python3 -m invest portfolio risk-report --portfolio fixtures/synthetic/portfolio/diversified_portfolio.json --market-data fixtures/synthetic/portfolio/risk_market_data.json --analysis-results docs/audit/wp_a_dependency_results_v2.json --as-of 2026-12-22 --output docs/audit/m7_1_risk_report_diversified.json --report docs/audit/m7_1_risk_report_diversified.md --xlsx docs/audit/m7_1_risk_report_diversified.xlsx --visualizations-dir docs/audit/m7_1_visuals_diversified

# Strategic and adaptive allocation (Milestone 7.2; --latest uses the synced real portfolio)
PYTHONPATH=src python3 -m invest portfolio policy --preset balanced --format text
PYTHONPATH=src python3 -m invest portfolio assumptions --cmas-source auto --format text
PYTHONPATH=src python3 -m invest portfolio strategic-allocation --latest --covariance empirical --format json
PYTHONPATH=src python3 -m invest portfolio tactical-allocation --latest --format text
PYTHONPATH=src python3 -m invest portfolio allocation-compare --latest --format text
PYTHONPATH=src python3 -m invest portfolio allocation-report --latest --report /tmp/allocation.md --xlsx /tmp/allocation.xlsx --format json

# Advanced red flags, thesis and promise monitoring (Milestone 7.2E)
PYTHONPATH=src python3 -m invest red-flags AAPL --format text            # auto-analyses cached company research; no --context needed
PYTHONPATH=src python3 -m invest red-flags AAPL --context ctx.json --format json   # replay a normalized context/fixture
PYTHONPATH=src python3 -m invest management AAPL --no-governance --format text
PYTHONPATH=src python3 -m invest guidance-history ASML --format markdown
PYTHONPATH=src python3 -m invest thesis AAPL --thesis-file .cache/redflags/thesis.json --format text

# Portfolio red-flag, thesis, management and guidance reports (private MD/JSON/XLSX) from the latest sync
PYTHONPATH=src python3 -m invest portfolio red-flags --latest --out-dir .cache/redflags/portfolio --format json
PYTHONPATH=src python3 -m invest portfolio thesis-changes --latest --format markdown
PYTHONPATH=src python3 -m invest portfolio management --latest --offline --format text
PYTHONPATH=src python3 -m invest portfolio guidance-history --latest --format text

# Tests and static checks
PYTHONPATH=src python3 -m unittest discover -s tests -q
ruff check .
ruff format --check .
pylint src tests
```

Development environment uses `uv`: `uv sync --extra dev`, then run commands as `uv run invest ...` or `uv run python -m unittest ...`. The `.venv` and `uv.lock` are local tooling artifacts; commit `uv.lock` and keep `.venv` ignored.

## Project structure

```text
src/invest/
  cli.py, config.py, errors.py, units.py
  valuation/   templates, cost of capital, forecasts, models, decision/external checks, data, XLSX
  analysis/    unified production pipeline: acquisition/financials, evidence/research, peers, dependencies, validation, stability, eligibility, reporting, orchestrator
  portfolio/   read-only statement importers, accounting/reconciliation, risk/stress, reporting
  market/      identity registry/resolution, FX, corporate actions, lots
  statements/  ESEF/MOPS parsers, translation evidence, release versions
  conditions/  dated macro, risk, volatility, event and sector models
  dependencies/ shared factors, recursive discovery, research workflow, estimation, scenarios, graph/DAG, transmission, cache, views
  data/        evidence, resilient HTTP/policies, providers, SEC parser, coverage
  brokers/     read-only broker connectors and sync scaffolding
  cases/       offline, data/identity, statements, conditions, company, dependency and valuation reports
  reporting/   text/JSON renderers
  facts.py, artifacts.py  shared fact fields, hashing, manifests and envelopes
fixtures/real/ recorded real provider responses, evidence excerpts and AI snapshots
fixtures/synthetic/ explicitly synthetic fixtures for exact numerical validation
tests/         unittest suite
```

## Data and verification

`fixtures/real/` contains recorded public/configured-provider responses with source URLs, timestamps and digests: SEC filings/XBRL facts, FRED/ALFRED and macro series, Ferrari ESEF, TSMC MOPS, volatility/event/sector snapshots, disclosure excerpts, peer discovery context (CC BY-SA attribution retained), public RSS headline/snippet metadata (no article bodies), and recorded AI dependency/research snapshots. Synthetic fixtures are explicitly labelled. Provider coverage gaps (analyst feeds, full-news licensing, unintegrated local filing routes, FMP quotas) are reported rather than fabricated. `docs/audit/wp_a_dependency_results_v2.json` is required by risk tests; large generated artifacts are excluded from repository-wide search via `.rgignore` and should be queried explicitly with Python/jq-style code.
