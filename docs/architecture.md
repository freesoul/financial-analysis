# Architecture

`invest` is a read-only fundamental research and portfolio-analysis engine. The repository is
organized around a staged pipeline whose outputs carry evidence provenance, explicit refusal states
and point-in-time cutoffs. Production behavior is defined by `src/invest/` and its executable tests;
methodology documents describe the intended rules.

## Layers

- `src/invest/data/` — HTTP/SEC/provider clients (including the Equibles REST adapter), offline
  transport, caching, quotas and market reference data. Provider calls are confined to this layer.
- `src/invest/statements/`, `src/invest/analysis/` — filing and statement extraction, reconciliation,
  classification, operating economics, guidance, forecasts, dependencies, events, peer comparison
  and adversarial validation.
- `src/invest/valuation/` — versioned valuation templates, forecast construction, cost of capital,
  specialized models (industrial, bank, REIT, insurer, commodity, utility, asset-based) and
  publication eligibility.
- `src/invest/redflags/` — red-flag lifecycle and severity, issuer identity, portfolio research
  library and coverage.
- `src/invest/company/` — company research orchestration, evidence grounding and report
  presentation.
- `src/invest/dependencies/`, `src/invest/conditions/` — economic factor and dependency mapping.
- `src/invest/portfolio/` — portfolio identity/accounting, performance and risk, coverage,
  expected returns, covariance, optimization, rebalancing/counterfactuals and integrated reports.
- `src/invest/events/` / `src/invest/analysis/event_*.py` — canonical event registry, source
  routing, duration, transmission and portfolio exposure.
- `src/invest/dev/` and `scripts/dev.py` — offline replay, frozen checkpoints, isolated component
  stages, prompt/role evaluation and timing tools.
- `src/invest/brokers/` — read-only broker snapshot ingestion; never places orders or mutates broker
  state.
- `data/` — versioned data tables and schemas grouped by domain (`analysis/`, `valuation/`,
  `portfolio/`, `dependencies/`, `redflags/`, `company/`, `conditions/`, `statements/`, `dev/`,
  `shared/`). Avoid analytics literals in Python where a table exists.
- `fixtures/`, `tests/`, `benchmarks/`, `tests/validation/` — recorded evidence, regression tests,
  independently labelled benchmarks and independent numerical reconstruction utilities.

## Analysis pipeline

1. **Acquire** filings, statements, market data, macro series and news under an explicit `as_of`
   cutoff and budget. Acquisition is cached and bounded.
2. **Normalize / reconcile** statements and claims into a financial package with units, periods,
   currencies, provenance and explicit missing/verified states. Optional structured enrichment
   (Equibles) is normalized in `analysis/equibles.py`: facts fill missing canonical metrics/history
   before reconciliation, reconciled segment/geography groups reuse the inline dimensional model,
   KPI points feed the existing operating-history observations, guidance uses the existing promise
   ledger, and analyst estimates are fetched only after the independent forecast/valuation freeze
   for comparison. Equibles is a complement to authoritative filings, never a parallel financial,
   valuation, guidance, peer or red-flag engine.
3. **Understand the business** — issuer/instrument/listing identity, business archetypes, segments,
   geography, operating KPIs, management evidence and guidance.
4. **Forecast** operating economics from reported drivers (guidance-blind) and compare guidance
   separately without automatic adoption.
5. **Value** through the applicable versioned template, economic validation, capital claims and
   publication gates. Diagnostic calculations that fail publication remain visible with reasons.
6. **Challenge** forecasts, peers, dependencies, events and red flags; preserve unresolved
   disagreements and manual-review states.
7. **Report** structured JSON plus Markdown/Excel/visual exports. Private portfolio reports remain
   under gitignored `.cache/`.
8. **Portfolio** layer consumes research by issuer, applies instrument-specific accounting and risk,
   computes expected returns and covariance, and produces conditional allocation/rebalancing
   analysis without executing trades.

Isolated components in `src/invest/dev/stages.py` and the orchestrator share the same production
helpers; parity is tested. Stage execution is available through `python scripts/dev.py run-stage`
or the `portfolio analyze`/`invest analyze` entry points.

## Contracts and invariants

- **Identity:** issuer, instrument, listing, share class/ADS ratio, reporting/trading/portfolio
  currency and economic exposure are distinct. Research reuses by issuer; prices, FX, restrictions
  and lots stay instrument/listing-specific.
- **Decision states are separate:** calculation succeeded ≠ publishable ≠ risk-eligible ≠
  allocation-eligible ≠ purchasable. Every gate returns an explicit reason.
- **Point-in-time:** publication dates and vintages are filtered at the analytical cutoff; future
  documents are rejected; cache compatibility and schema version are checked.
- **Evidence and refusal:** numeric claims require traceable evidence; missing evidence is never
  converted to zero; unsupported models return explicit refusals rather than fabricated estimates.
- **Reproducibility:** outputs include schema versions, fingerprints where applicable, usage/cost
  accounting and deterministic offline replay paths.
- **Read-only:** no order placement, broker mutation or automatic allocation; AI roles are advisory
  and citation-grounded.

## Runtime and data boundaries

- `INVEST_OFFLINE=1` enforces cache-only clients; unexpected network access raises
  `OfflineViolation`.
- Permanent regression inputs live under `fixtures/real/`, `fixtures/synthetic/` and
  `tests/fixtures/`. Reusable benchmarks live under `benchmarks/`; independent numerical checks
  live under `tests/validation/`.
- Temporary experiments, generated reports, acceptance outputs and checkpoints belong under the
  gitignored `.cache/` tree. Shared user caches and personal portfolio data are never deleted or
  committed.
