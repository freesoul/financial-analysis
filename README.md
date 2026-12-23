# Invest research engine

Offline-first Python research engine for auditable fundamental and portfolio analysis. It combines recorded real provider snapshots, deterministic calculations, point-in-time evidence selection and replayable manifests, with a small command-line interface.

## Capabilities

- **Evidence and providers**: append-only evidence records, dated caches and resilient acquisition policies — provider-specific rate limits, daily/monthly quotas, concurrency limits, bounded retries with backoff/jitter and Retry-After, timeouts, single-flight deduplication, freshness/stale/negative caches, circuit breakers and metrics. Clients cover SEC EDGAR, GLEIF, OpenFIGI, Marketstack, Finnhub, FMP, EODHD, ECB, ESEF, Taiwan MOPS and public macro/volatility/event sources.
- **Identity**: issuer, security and listing registry derived from recorded provider responses, covering LEI, CIK, ISIN, FIGI, MIC, currency, venues, historical tickers, depositary receipts and delistings. Ambiguous tickers are rejected.
- **Filings and point-in-time facts**: SEC submissions and companyfacts normalization, acceptance-time filtering, balance-sheet reconciliation and recorded real filing excerpts. Global statements support also parses European ESEF xBRL-JSON, Taiwan MOPS inline XBRL, bilingual translated labels, explicit units and corrected-release claim versions.
- **Consolidated cash-flow model**: real-issuer FCFF driver bridge, base/bear/bull scenarios, WACC/terminal-growth sensitivity, input refusals and balance/cash checks.
- **Market data**: dated FX and corporate actions (ticker changes, delistings, splits) with multi-currency lot aggregation by issuer.
- **Valuation framework (6.1/6.2)**: 17 versioned production/experimental templates with eligibility/refusal contracts, transparent currency-matched cost of capital, FCFF/fade/high-growth/reverse DCF, relative/peer/SOTP, bank residual income, REIT NAV/AFFO and other specialist models; deterministic forecasts with evidence/provenance validation, consistency checks and M5.1 dependency propagation.
- **Coverage**: pilot market-by-field scorecard with visible gaps, fallbacks and provider/legal notes.
- **Company intelligence**: generic evidence-based business-model classification, segment mix, moat/threats, financial analysis, management/capital allocation, guidance extraction and accuracy, red flags, economic peer discovery over a broad independent discovery catalog plus predefined candidates, developments, shared-condition integration, and citation/grounding-validated AI research with budget/token/cost tracking.
- **Economic dependencies**: canonical shared economic factors with dated observations and Milestone 3 condition integration; recursive AI-assisted driver discovery with validation, coefficients rejection, materiality/recursion budgets and unresolved-risk preservation; exploratory research graph separated from time-indexed calculation DAGs per scenario/horizon; hedge/pass-through/lag/threshold shock transmission and break-even gaps; selective downstream invalidation, historical versions and point-in-time replay; company inspection CLI with Mermaid export and factor shocks.
- **Real quantitative dependency research (5.1)**: autonomous bounded research planner/executor over allowlisted SEC filings/excerpts, 8-K earnings releases, SEC XBRL facts/peers, FRED commodity/FX/rate series, public RSS context (headline/snippet only) and Milestone 3 shared conditions; deterministic estimation hierarchy A–F (direct disclosures, disclosed-data derivations, safeguarded empirical relationships, peer benchmarks, explicit assumption ranges, qualitative refusals); full calculation audits with cited inputs and restricted formulas; shared numerical scenario paths with timing and relationship overrides; real validation across XOM/Delta/TSMC/Ferrari/Salesforce with company reports, counts/materiality distinction, replay and cost/cache reporting.
- **Preliminary Milestone 6 audits (6.0)**: financial metric taxonomy/tax-basis propagation guards (`valuation/metrics.py`), corrected quarterly-flow snowball/Ferrari shipment sensitivity with explicit spare-parts assumption range, empirical applicable-range/geographic-scope/extrapolation propagation, and dynamic SEC ticker resolution with a cold-cache unseen-company autonomous research test (Caterpillar/CAT).
- **Independent valuations and decision analysis (6)**: real-world coverage of Microsoft, Ferrari, XOM, Delta, TSMC, Salesforce, JPMorgan, VICI and unseen Caterpillar; scenarios, two-way sensitivities, break-even and market-implied expectations, driver contributions, terminal dependence, confidence/uncertainty, explicit data gaps and no mechanical cross-basis averaging. Internal valuations are frozen (fingerprinted) before external analyst cross-checks; frozen comparisons and differences are reported without altering intrinsic value. Dependency-free Excel workbook export (`--xlsx`) and zero-external-call replay are supported.
- **Unified generic research and valuation**: `invest analyze TICKER [TICKERS...]` integrates identity resolution, annual/interim/TTM financial reconciliation, business/management/governance/guidance/red-flag/news/geopolitical/sector research, shared macro/sector conditions, automatic SEC-SIC/industry peer discovery with multiple baskets, recursive M5.1 dependency research and shared-scenario transmission, economic validation + independent adversarial review, repeated-run AI stability diagnostics, independent DCF/fade/peer/reverse valuation, uncertainty/claim-bound ranges and external analyst cross-checks (when provider access permits). Supports `--exchange`, `--as-of`, `--reporting-currency`, `--research-depth quick|standard|deep`, `--budget`, `--refresh`, `--cache-dir`, `--output`, `--report`, `--format`, and `--stability-runs/--stability-tickers`. Bank/REIT/insurer archetypes, loss-making turnarounds and unsupported FX/ADR mismatches are explicitly refused rather than approximated. See `docs/05_generic_research_reliability.md` for full methodology, five-company generalization evidence, costs and readiness assessment; `invest valuation-stock` remains a backward-compatible simpler wrapper.
- **Valuation reliability (pre-M7 A)**: issuer **6-K exhibit interim/TTM extraction** for foreign issuers (ASML/NVO verified, annual anchors superseded when newer interim exists), Blume shrinkage for noisy short-window fallback betas, economic validation with required mechanisms and historical-anchor resets, explicit capability/eligibility statuses (research, reconciled, valuation, conditional, portfolio-risk, allocation, manual review), per-ticker selective cache refresh (`--refresh-tickers`), FMP quota/429 diagnostics with circuit-breaker fallback, and provider/cost comparison (FMP Basic quota vs Starter/Premium/Ultimate, EODHD, Alpha Vantage, Finnhub, SEC/FRED). See `docs/06_valuation_reliability_improvements.md` for the ASML independent reconstruction/reverse-DCF attribution, AI-stability investigation, dependency shared-factor tests and recommendations.
- **Integration correctness repair (post-M7.0 review)**: fixed dependency deduplication so quantitative refinements are preserved over qualitative routes with evidence/provenance retained and duplicate/alternative/overlap relationships classified; added explicit lifecycle reporting (discovered/validated/quantified/compiled active/affecting statements/affecting valuation); made economic direction canonical (`-1/0/+1` plus unknown/ambiguous with factor/affected-variable/accounting-sign/profit-impact separation) and fixed inverse fuel-cost sign transmission; replaced unreliable negative/short-window beta selection with multi-window monthly/daily regression, peer betas, reliability-weighted shrinkage, non-clamped uncertainty ranges and explicit WACC-terminal spread/sensitivity refusal gates; verified isolated shared-factor paths with generic overlays held at zero; repaired consecutive broker-statement snapshot replacement/as-of accounting. See `docs/08_dependency_valuation_correctness_repair.md` and the snapshot section of `docs/07_portfolio_inventory.md`.
- **Portfolio correctness, historical validation and allocation readiness (Milestone 7.1.1)**: corrected investor XIRR signs, Modified Dietz/exact-pre-flow TWR, period-restricted cash flows/internal-transfer exclusion, hypothetical return indexing, separate local/base/FX attribution and historical holdings weights, missing-data/coverage gates (no zero volatility for MMF/short duration), PSD covariance validation, CVaR tail-sample reliability, separated A/B/C stress methodologies with explicit fundamental transmission, reconciled factor/currency/account attribution and verified-sensitivity precedence. Added real-market-data reconstructed reference validation, independent numerical reconstruction script/comparisons, and machine-readable allocation readiness statuses. See `docs/10_portfolio_correctness_and_allocation_readiness.md`; corrected artifacts are `docs/audit/m7_1_risk_report_*.{json,md,xlsx}` and `docs/audit/m7_1_1_risk_report_real_market.*`.
- **Portfolio risk analysis and stress testing (Milestone 7.1)**: `invest portfolio risk|correlations|stress|factors|liquidity|performance|risk-report` adds historical TWR/XIRR actual-vs-hypothetical performance, volatility/downside/drawdown/VaR/CVaR/beta/Sharpe/Sortino/Calmar/tracking-error/rolling metrics, correlation/stress-correlation/stabilized covariance/risk-contribution/diversification analysis, shared-graph look-through economic factor exposure, multi-asset fixed-income/gold/crypto/cash models, historical and hypothetical stress scenarios with A/B/C methodology reconciliation, liquidity/survivability under stress, and JSON/Markdown/XLSX/SVG exports. Preliminary corrections cover scenario factor-direction vs company outcome labeling, point-in-time FX/price integrity, cross-listing price isolation and direct disclosed filing sensitivities. See `docs/09_portfolio_risk_and_stress_testing.md`.
- **Read-only portfolio inventory & accounting (Milestone 7.0)**: `invest portfolio import|validate|overview|accounts|asset-classes|currencies|exposures|issuers|data-quality` imports synthetic/real IBKR Activity Statement CSV, eToro CSV, generic CSV/JSON and manual asset JSON into a canonical multi-account/multi-currency portfolio preserving raw rows and SHA-256 provenance. Consecutive broker statements use full position-snapshot replacement per account with append-only snapshot history and as-of reconstruction (older statements never override newer active state; transaction-only imports do not wipe positions). Separates issuer/instrument/listing/account/lot identities, supports tax lots, stocks/ETFs/funds/bonds/money-market/physical and listed precious metals/crypto/external wallets, dividends/fees/deposits/withdrawals, pending/reserved/locked/unsettled assets, splits/ticker corporate actions, FX translation, broker reconciliation, data-quality/missing-information exposure, no-double-count fund look-through and optional company-analysis enrichment without requiring valuation for every position. No trading, broker writes, optimization or allocation recommendations. See `docs/07_portfolio_inventory.md`.
- **Shared conditions**: dated macro, volatility, event-duration and sector-cycle outputs with FRED/ALFRED vintages, recession/crash/financial-stress bands (no uncalibrated probabilities), VX futures and VIX options activity, independent US/Europe/Asia panels, freshness fallbacks, uncertainty bands, staleness/missingness flags and explicit separation from company valuations.
- **Reports and replay**: text/JSON CLI reports with evidence, diagnostics, cost summary and manifests; replay verifies recorded input digests with zero external calls.

Detailed status, decisions, limitations and next tasks are tracked in `PROGRESS.md`.

**Milestone 7.1.2 in progress:** Broker API synchronization and live validation are not yet available. The read-only connector scaffold and [portfolio broker setup appendix](docs/07_2_broker_integration.md) are preparatory only; existing statement imports remain separate. Do not treat scaffold capability entries as evidence of account access or reconciliation.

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

# Economic dependency graphs, strongest exposures, unresolved risks, shocks and Mermaid export
PYTHONPATH=src python3 -m invest drivers-case --company ferrari,salesforce --format text
PYTHONPATH=src python3 -m invest drivers-case --company airline --format mermaid
PYTHONPATH=src python3 -m invest drivers-case --company oil_producer,airline --format text --shock brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly=+10
PYTHONPATH=src python3 -m invest drivers-case --company ferrari,salesforce --format json --output runs/drivers-case.json
PYTHONPATH=src python3 -m invest replay runs/drivers-case.json --format text

# Real-world quantitative dependency research (5.1)
PYTHONPATH=src python3 -m invest drivers-research --company xom,dal,tsmc,ferrari,salesforce --format text
PYTHONPATH=src python3 -m invest drivers-research --company dal --format mermaid
PYTHONPATH=src python3 -m invest drivers-research --company xom,dal --format json --output runs/research-case.json
PYTHONPATH=src python3 -m invest replay runs/research-case.json --format text

# Diagnostic provider health, credentials and daily usage
PYTHONPATH=src python3 -m invest providers status --format text
PYTHONPATH=src python3 -m invest providers status --format json

# Milestone 6 independent valuations, template library, scenarios, external cross-check and Excel export
PYTHONPATH=src python3 -m invest valuation-case --format text
PYTHONPATH=src python3 -m invest valuation-case --company microsoft,ferrari,xom,delta,tsmc,salesforce,jpmorgan,vici,caterpillar --format json --output fixtures/real/valuation/live_valuation_report.json --xlsx fixtures/real/valuation/live_valuation_report.xlsx
PYTHONPATH=src python3 -m invest valuation-templates --format text
PYTHONPATH=src python3 -m invest valuation-templates --format json

# Read-only portfolio inventory and accounting (Milestone 7.0)
PYTHONPATH=src python3 -m invest portfolio import --broker ibkr --file fixtures/synthetic/portfolio/ibkr_statement.csv --portfolio /tmp/portfolio.json --fx-rates fixtures/synthetic/portfolio/fx_rates.json
PYTHONPATH=src python3 -m invest portfolio overview --portfolio /tmp/portfolio.json --format text
PYTHONPATH=src python3 -m invest portfolio validate --portfolio /tmp/portfolio.json --format json

# Milestone 7.1 read-only portfolio risk, correlations, stress, factors, liquidity, performance and consolidated report
PYTHONPATH=src python3 -m invest portfolio performance --portfolio fixtures/synthetic/portfolio/diversified_portfolio.json --market-data fixtures/synthetic/portfolio/risk_market_data.json --analysis-results docs/audit/wp_a_dependency_results_v2.json --as-of 2026-12-22 --format json
PYTHONPATH=src python3 -m invest portfolio risk --portfolio fixtures/synthetic/portfolio/diversified_portfolio.json --market-data fixtures/synthetic/portfolio/risk_market_data.json --as-of 2026-12-22 --confidence 0.95 --window 60
PYTHONPATH=src python3 -m invest portfolio correlations --portfolio fixtures/synthetic/portfolio/diversified_portfolio.json --market-data fixtures/synthetic/portfolio/risk_market_data.json --as-of 2026-12-22 --format json
PYTHONPATH=src python3 -m invest portfolio stress --portfolio fixtures/synthetic/portfolio/diversified_portfolio.json --market-data fixtures/synthetic/portfolio/risk_market_data.json --analysis-results docs/audit/wp_a_dependency_results_v2.json --scenario recession --format json
PYTHONPATH=src python3 -m invest portfolio stress --portfolio fixtures/synthetic/portfolio/diversified_portfolio.json --market-data fixtures/synthetic/portfolio/risk_market_data.json --analysis-results docs/audit/wp_a_dependency_results_v2.json --scenario taiwan --format json
PYTHONPATH=src python3 -m invest portfolio factors --portfolio fixtures/synthetic/portfolio/diversified_portfolio.json --market-data fixtures/synthetic/portfolio/risk_market_data.json --analysis-results docs/audit/wp_a_dependency_results_v2.json --format json
PYTHONPATH=src python3 -m invest portfolio liquidity --portfolio fixtures/synthetic/portfolio/diversified_portfolio.json --market-data fixtures/synthetic/portfolio/risk_market_data.json --scenario equity_decline_35 --format json
PYTHONPATH=src python3 -m invest portfolio risk-report --portfolio fixtures/synthetic/portfolio/diversified_portfolio.json --market-data fixtures/synthetic/portfolio/risk_market_data.json --analysis-results docs/audit/wp_a_dependency_results_v2.json --as-of 2026-12-22 --output docs/audit/m7_1_risk_report_diversified.json --report docs/audit/m7_1_risk_report_diversified.md --xlsx docs/audit/m7_1_risk_report_diversified.xlsx --visualizations-dir docs/audit/m7_1_visuals_diversified

# Unified generic research + valuation for arbitrary supported tickers
PYTHONPATH=src python3 -m invest analyze NVDA,V,NFLX,ASML,NVO --research-depth standard --budget 5.0 --cache-dir /tmp/invest_analyze_cache --format json --output docs/audit/generic_analysis_results_final.json --report docs/audit/generic_analysis_report_final.md
PYTHONPATH=src python3 -m invest analyze ASML --research-depth quick --budget 1.0 --format text

# Legacy simpler generic cold-cache valuation wrapper
PYTHONPATH=src python3 -m invest valuation-stock --ticker ADBE,KO,NVS --format json --cache-dir /tmp/invest_generic_cache --budget-eur 3.0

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
  valuation/   versioned templates, cost of capital, forecasts, general/specialised models, decision analysis, external cross-checks, data extraction and XLSX writer
  analysis/    unified production pipeline: acquisition/financials, evidence/research, peers, dependencies, economic validation, stability, eligibility, reliability, reporting and orchestration
  portfolio/   read-only statement importers, canonical accounting/reconciliation, exposures and inventory reporting
  market/      identity registry/resolution, FX and corporate actions, lots
  statements/  ESEF and MOPS parsers, translation evidence, release versions
  conditions/  dated macro series, risk, volatility, event and regional sector models
  dependencies/ canonical shared factors, recursive discovery, autonomous research acquisition, deterministic estimation/safeguards, shared scenarios, research graph/DAG compiler, transmission, cache, views
  data/        evidence, resilient HTTP layer/policies, providers, SEC parser, coverage
  cases/       offline, data/identity, statements, conditions, company and dependency reports
  reporting/   text/JSON renderers
  facts.py, artifacts.py  shared fact fields, hashing, manifests and envelopes
fixtures/real/ recorded real provider responses, evidence excerpts and recorded AI snapshots
fixtures/synthetic/ explicitly synthetic fixtures for exact numerical validation
tests/         unittest suite
```

## Data and verification

`fixtures/real/` contains recorded responses from live public and configured provider APIs with source URLs, retrieval timestamps and digests. This includes SEC annual/interim/current filings and XBRL facts (XOM, Delta, United, TSMC, Ferrari, Salesforce and peers), Delta/Salesforce 8-K earnings exhibits, FRED/ALFRED commodity/FX/macro series (`DCOILBRENTEU`, `DJFUELUSGULF`, `DEXUSEU`, `DEXTAUS`, `DTWEXBGS`, `DHHNGSP` and Milestone 3 macro/rate/credit series), Ferrari ESEF xBRL-JSON (with recovered publication date; validation messages unavailable), TSMC Taiwan MOPS inline XBRL, corrected-release filing metadata, macro series from ECB/US Treasury/World Bank, Cboe VIX/SPX history, Federal Register event documents, EODHD sector ETF prices, Wikipedia summaries used only as discovery context (CC BY-SA attribution retained), public Google News RSS headline/snippet metadata (publisher links retained; no article bodies) and recorded live AI dependency/research snapshots and reports. Bound public excerpts are stored for citation and deterministic replay; API keys are redacted from stored URLs/cache metadata. `fixtures/synthetic/dependencies/cases.json` and unit-test synthetic series are explicitly labelled synthetic fixtures for exact numerical/empirical validation only. Milestone 6 valuation fixtures live under `fixtures/real/valuation/` (company inputs, assumptions, cost-of-capital data, peer metrics, recorded AI forecast snapshot, external cross-checks, saved full report and XLSX workbook) plus synthetic hand-calculation/refusal fixtures under `fixtures/synthetic/valuation/`. Provider coverage gaps — including analyst feeds, full-news licensing, customs/currency-mix disclosures and unintegrated local filing routes — are reported explicitly rather than filled with fabricated values. The fictional valuation fixture is separate and labelled as illustrative; forecast paths in the real-issuer cash-flow model, shared scenario paths and synthetic dependency sensitivities are explicit illustrative assumptions, not guidance.
