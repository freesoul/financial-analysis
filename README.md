# invest — global investment research and valuation engine

`invest` is a Python package and CLI for **auditable, reproducible investment
research**. It runs a full analytical workflow — from macroeconomic conditions
down to individual stocks, and back up from a stock's economic dependencies to
a valuation and into a whole-portfolio view — with every result tied back to its
source and every saved report replayable from a frozen manifest.

The workflow the tool is built around:

1. **Top-down.** Read dated macroeconomic, volatility, event and sector-cycle
   conditions, then narrow to sectors and individual companies.
2. **Bottom-up.** Trace each company's economics through its dependency graph
   (macro drivers, commodities, suppliers, customers, rates, FX, …) so a
   valuation reflects real transmission, not just reported history.
3. **Valuation.** Run versioned valuation models with explicit assumptions,
   scenarios and sensitivities.
4. **Red flags.** Layer governance, accounting-quality, capital-allocation,
   guidance/history and thesis checks on top of the valuation.
5. **Portfolio.** Aggregate holdings into risk, stress, performance,
   look-through and strategic/tactical allocation views.

The design principles enforced throughout the code:

- **Evidence first.** Each observation is stored once with its source,
  availability time and digest; dated evidence and frozen reports are never
  overwritten.
- **Deterministic core, advisory AI.** Fundamental and valuation maths never
  depend on AI. AI outputs are budget-capped, citation/grounding-validated and
  used only to propose, never to fabricate, material inputs.
- **Explicit units and status.** Currency, unit, period kind, tax basis and
  claim status are preserved; missing material inputs cause a refusal rather
  than a silent zero.

## Milestone 7.3.6.1 status (financial correctness)

The current branch `feat/financial-correctness` repairs the material analytical defects exposed by
the 7.3.6 independent review and holdouts: REIT missing-assumption crashes now become structured
named-input refusals; annual 10-K/20-F filings (and latest earnings releases) are acquired instead
of silently skipped; guidance ranges/actuals/periods and forecast baselines are parsed and aligned
correctly (no single-year broadcast); economic classification distinguishes managed care, banks,
airlines, railroads, semiconductor foundries/equipment suppliers and commodity producers; segment
identities reconcile generically; current inline-XBRL debt components replace stale observations
(which are never treated as conservative bounds); ISO geography/domicile and ADR currency bases are
handled explicitly; reinvestment assumptions are anchored to disclosed history and material
inconsistencies block authoritative point estimates; and execution success, mathematical
computation, financial defensibility, publication and downstream portfolio eligibility are separate
machine-readable states. See `docs/02_development_plan/milestone_7.3.6.1.md` and
`docs/audit/m7_3_6_1_*.md`.

## Milestone 7.4 status (integrated research-to-portfolio system)

Branch `feat/portfolio-integration` merges the frozen 7.3.1 correctness line and integrates the
complete research-to-portfolio workflow: automatic budgeted/progressive portfolio research
orchestration with offline cache discovery; one identity/research contract (issuer vs
instrument/listing, ADR, currency, trading venue) and schema-compatibility validation; a coverage
funnel with separate denominators and NAV-weighted missing-coverage root causes; reconciled
expected-return bases (price-only vs total return, distribution provenance, share-count audit,
withheld incompatible/insufficient-research recommendations); annualized covariance wired into the
optimizer with explicit stress-correlation semantics; integrated economic exposure and
shared-factor stress; strategic soft/hard/user-target modes; constraint enforcement statuses; and
a unified read-only `portfolio analyze` command rendering one canonical 22-section report to
JSON/Markdown/Excel under the private gitignored `.cache/rebuild/portfolio/`.

Offline acceptance on the real book (zero live spend/AI, no broker mutation): 153 test modules
green; 69/69 independent reconstruction checks; 28 integrated scenarios with all executable
invariants passing; company-specific expected return covers 6.91% of covered expected-return weight
(8/55 issuers) so active recommendations are withheld as insufficient-research rather than claiming
optimality. See `docs/audit/m7_4_acceptance.md`, `m7_4_analytical_contracts.md`,
`m7_4_research_coverage.md`, `m7_4_expected_return_validation.md`, `m7_4_risk_reconciliation.md`,
`m7_4_integration_review.md` and `m7_4_recommended_next_priorities.md`. Not merged into `main`.

## Milestone 7.5.2 status (global financial data acquisition and statement completeness)

Branch `feat/financial-data-acquisition` improves reliable financial statement acquisition across the real
portfolio and unseen international issuers without new AI spend or paid provider upgrades. It adds verified
issuer identity/cross-listing reuse (broker WKN/local symbol → verified canonical issuer, duplicate merge,
fuzzy-collision rejection), a lightweight issuer-level `scripts/dev.py acquire-financials` pipeline (documents,
annual, interim and statements modes; SEC EDGAR + issuer-hosted ESEF/Inline XBRL), generic IFRS/ESEF statement
extraction/reconciliation with business-model-aware completeness (industrial/bank/REIT), explicit
currency/ADS/instrument translation treatment shared by production and isolated revalidation, historical
market-data coverage propagation, and explicit INSPECT/VALIDATE/RECOMPUTE component modes.

Measured against the 7.5.1 baseline (24/55 rows with statements, 44.98% NAV; 5 publishable valuations and 3
FX/ADS refusals): 23 of the 31 missing rows were recovered from existing caches via verified identity reuse
(17 distinct issuers + 6 duplicate listings); 3 new issuers (BNP Paribas, Rolls-Royce, W. P. Carey) and a stale
AEM cache refresh were acquired from free public primary documents with 0 AI calls and €0.00 live AI spend.
Research-eligible operating issuers are 47 (6 duplicates merged, 1 fund excluded, 1 acknowledged inaccessible
restricted asset NOVATEK excluded from research/actionable denominators while accounting NAV and historical
records are preserved); 44/47 now have annual statements. Basic research-ready strict packages cover
**41/47 issuers (87.23%) and 88.57% of research-eligible NAV** (94.54% NAV including one partial legacy
package); separate business-model-aware capability readiness is reported for reconciliation, historical
cash-flow, conventional FCFF and specialized methodology (no total-liabilities-as-debt; banks/REITs do not
inherit industrial capex). The 3 FX/ADS blockers are resolved and the previous 5 publishable valuations remain
publishable; the integrated report shows 10 publishable valuations across 10 distinct economic issuers
(8 frozen cached full analyses plus MSFT and META recovered via verified identity). All 5 independent
primary-document accuracy cases plus the interim/TTM case match; offline component demonstrations use
0 external calls, 0 AI calls and <1.2 s each. Three investable issuers (5.46% NAV: Rheinmetall PDF-only,
Hermès F-6-only/no structured ESEF, Leonardo ambiguous identity) remain genuinely unsupported; the BNP/Rolls-Royce
source registry contains manually verified locators and does not yet demonstrate autonomous international report
discovery. No paid provider entitlement is required for the remaining gaps.

Documentation: `docs/02_development_plan/milestone_7.5.2.md`, `docs/audit/m7_5_2_acceptance.md`,
`m7_5_2_financial_coverage.md`, `m7_5_2_acquisition_root_causes.md`, `m7_5_2_financial_accuracy.md`,
`m7_5_2_component_testing.md`, `m7_5_2_component_testing_guide.md` and `m7_5_2_publishable_provenance.json`.

### Milestone 7.5.3 status (operating economics, management intelligence and business-driven forecasting)

Operating research extends beyond statement extrapolation: new cached primary-filing KPI acquisition,
company-specific business-model/KPI/guidance interpretation, independent guidance benchmark
(79 primary-source examples across 8 issuers: 100% detection precision, 100% recall, 98.46% full
interpretation, zero numerical errors/future leakage), promise-ledger revision and range-width
corrections, governance evidence acquisition, multi-year capital-allocation intelligence
(ROIC/incremental ROIC, buybacks vs SBC/net dilution), and operating-driver/guidance forecast
transmission with valuation attribution for four real businesses (NFLX -49.4%, ADBE -17.4%,
ASML +42.0%, TSM +16.4%). Peer-derived claim bounds were corrected (WP1): peer percentiles are
conditional sensitivity estimates only and cannot establish publishability; honest publication
reduction **7 → 5** valuations (30.43% → 23.10% NAV; AMZN/AVGO withheld), expected returns 7 → 5,
allocation eligibility remains 0. Offline portfolio coverage over 47 research-eligible issuers:
44 documents loaded; 11 with operating KPIs; 6 with interpreted guidance; 44 with capital-allocation
tables; component stages 0 AI/€0, max 2.66 s. Independent guidance acquisition CLI
`scripts/dev.py acquire-guidance`; new stages operating_kpis/guidance/guidance_reconciliation/
management_evidence/management_redflags/capital_allocation/operating_forecast/
valuation_attribution/dependency_transmission documented in `docs/audit/m7_5_2_component_testing_guide.md`.
Specification: `docs/02_development_plan/milestone_7.5.3.md`; audit artifacts
`docs/audit/m7_5_3_*` (+ machine-readable JSON). Residual misses are reported honestly: management
evidence category coverage 18/36, operating KPI independent ≥80% target not established, pure
operating-driver-only trend paths refused due single-period KPI definitions, and segment structured
coverage remains 3/14.

insert### Milestone 7.5.2B correctness pass (absence evidence, cutoff, production integration)

Correctness-only pass: absence of claim terminology no longer becomes verified zero/economic inapplicability; absence
is accepted only when corroborated by complete primary statements/equity composition. Hardcoded `2026-12-25` cutoff
fallback removed (missing/malformed cutoffs fail explicitly; current mode needs an explicit timestamp). Shared
production preparation now connects recovery, reconciliation, claim assessment and completeness into ordinary
`invest analyze`, `acquire-financials` and cached-loading paths. Honest before/after: independent reconciliation
36/47 (79.35% NAV; 37 grade A plus one reported UNH NCI inconsistency), minority resolved 28 (73.09% NAV), preferred
resolved 29 (66.55% NAV), conventional FCFF 9/38 applicable (36.68% applicable NAV), publishable valuations 7
(30.43% NAV); ASML/MSFT/META withheld because previous eligibility relied on absence-only preferred inference.
Details: `docs/audit/m7_5_2b_correctness_pass.md`.

## Requirements

- Python **3.11+**
- **No runtime dependencies** — standard library only.
- Dev tooling (optional): [`uv`](https://docs.astral.sh/uv/) with the `dev`
  extra (`ruff`, `pylint`).

## Install

```bash
# with uv (recommended for development)
uv sync --extra dev

# or plain pip / editable install
python3 -m pip install -e .
```

Add a `.env` next to the working directory (copy `.env.example`) for live
providers and brokers. Common keys:

| Key | Purpose |
| --- | --- |
| `SEC_USER_AGENT_CONTACT` | Real contact email required by the SEC EDGAR API |
| `OPENFIGI_API_KEY`, `FRED_API_KEY`, `EODHD_API_KEY`, `MARKETSTACK_API_KEY`, `FINNHUB_API_KEY`, `FMP_API_KEY`, `ALPHA_VANTAGE_API_KEY` | Optional provider credentials |
| `OPENAI_API_KEY` | Optional AI reasoning (budget-guarded, advisory only) |
| `INVEST_REPORTING_CURRENCY` | Reporting/base currency (default `EUR`) |
| `INVEST_MONTHLY_BUDGET_EUR`, `INVEST_AI_ALLOWANCE_EUR`, … | Global cost guardrails |
| `IBKR_*`, `ETORO_*` | Read-only broker connectors (see below) |

Every CLI command accepts `--cache-dir` (default `.cache/invest`, overridable with
`INVEST_CACHE_DIR`). `.cache/` is git-ignored.

## Data sources

SEC EDGAR (10-K/10-Q/XBRL), GLEIF (LEI), OpenFIGI, ECB (FX), FRED/ALFRED,
Marketstack, Finnhub, FMP and EODHD, plus ESEF and MOPS statement routes. Live
access is opt-in and cost-guarded. Recorded provider snapshot fixtures ship in
the repo so the same workflow can be reviewed and replayed without external
calls.

Broker support is **strictly read-only** — no trading or account-changing calls:

- **IBKR** via the local Client Portal Gateway (opt-in, manual browser login
  once per UTC day) or Flex Web Service reports.
- **eToro** via a personal API key with read-only permissions.

Private broker evidence is written outside the Git tree (`INVEST_PRIVATE_DATA_DIR`).

## Workflow

### 1. Top-down: conditions → companies

Read dated macro/volatility/event/sector-cycle conditions, then evaluate
companies and dependencies for a sector or name.

```bash
python3 -m invest conditions-case --format text            # macro, volatility, events, sector cycles
python3 -m invest identity --ticker AAPL                   # resolve issuer/security/listing
python3 -m invest company-case --companies ferrari,salesforce --format json
```

### 2. Bottom-up: dependencies back to macro and commodities

Trace a company's economic drivers (macro factors, commodities, suppliers,
customers, rates, FX), inspect shock transmission, and use recursive discovery
to research dependencies from real evidence.

```bash
python3 -m invest drivers-case --company dhl --format text     # dependency graph and factors
python3 -m invest drivers-case --company tsmc --shock brent=+10  # apply a factor shock
python3 -m invest drivers-research --company xom,dal --format text  # evidence-based research
```

### 3. Valuation

Run the research + valuation pipeline for any SEC-supported ticker, or a
standalone valuation case with scenarios, sensitivity and Excel export.

```bash
python3 -m invest analyze AAPL NVDA --research-depth standard --format text
python3 -m invest valuation-stock --ticker AAPL,MSFT --format json
python3 -m invest valuation-case --company ferrari --xlsx /tmp/valuation.xlsx
python3 -m invest valuation-templates
```

### 4. Red flags, governance and theses

Layer red-flag rules (accounting quality, capital allocation, business
deterioration, governance, industry-specific diagnostics), governance and
management-integrity extraction, a management promise / guidance ledger, and
investment-thesis monitoring on top of the analysis.

```bash
python3 -m invest red-flags AAPL --format text
python3 -m invest management AAPL --no-governance --format text
python3 -m invest capital-allocation AAPL --format text
python3 -m invest guidance-history ASML --format markdown
python3 -m invest thesis AAPL --thesis-file .cache/redflags/thesis.json --format text
```

### 5. Portfolio

Import broker statements or add manual assets, then run risk, stress,
performance, look-through and allocation views. `portfolio` operates on either
a JSON portfolio (`--portfolio <file>`) or the latest consolidated broker sync
(`--latest`).

```bash
# Import a statement (read-only) and inspect it
python3 -m invest portfolio import --broker generic --file statement.csv --portfolio out.json
python3 -m invest portfolio overview --portfolio out.json --format text
python3 -m invest portfolio data-quality --portfolio out.json

# Risk, stress and performance
python3 -m invest portfolio risk --latest --format text
python3 -m invest portfolio correlations --latest
python3 -m invest portfolio stress --latest --scenario custom
python3 -m invest portfolio factors --latest
python3 -m invest portfolio liquidity --latest
python3 -m invest portfolio performance --latest
python3 -m invest portfolio risk-report --latest --report /tmp/risk.md --xlsx /tmp/risk.xlsx

# NAV and look-through
python3 -m invest portfolio nav-bridge --latest
python3 -m invest portfolio lookthrough --latest
python3 -m invest portfolio readiness --latest

# Strategic / tactical allocation
python3 -m invest portfolio policy --preset balanced
python3 -m invest portfolio strategic-allocation --latest --preset balanced
python3 -m invest portfolio tactical-allocation --latest
python3 -m invest portfolio allocation-report --latest --report /tmp/allocation.md --xlsx /tmp/allocation.xlsx

# Manual external assets (add --real to target the live portfolio) and broker refresh
python3 -m invest portfolio asset add --kind gold --weight-grams 100 --spot-price-per-gram 60 --portfolio-id demo
python3 -m invest portfolio asset list
python3 -m invest portfolio refresh            # sync configured brokers, show consolidated view

# Portfolio-wide red-flag / thesis roll-ups
python3 -m invest portfolio red-flags --latest --format json
python3 -m invest portfolio thesis-changes --latest --format markdown
python3 -m invest portfolio management --latest --offline

# International / non-SEC issuer identification and acquisition
# Identifiers resolve via verified broker IDs -> OpenFIGI (ISIN/FIGI) -> SEC registry ->
# free Finnhub global search -> FMP; a listing venue never implies the issuer's domicile.
# Statements for non-SEC EU/UK issuers use ESEF (filings.xbrl.org) + GLEIF when reachable,
# and fund/ETF holdings are acquired for economic look-through. Classified outcomes reserve
# negative caching to temporary failures only, so a transient 429 cannot poison resolution.
python3 -m invest portfolio guidance-history --latest

# Milestone 7.3 — individual security optimization and actionable rebalancing (read-only)
# Conditional expected returns (1/3/5/10y convergence scenarios), security-level optimization,
# broker/tax-lot/cost-aware rebalancing and a decision report. Private reports (balances, tax lots)
# are written under .cache/rebuild/portfolio/; only aggregated numbers reach the console. No orders
# are placed. Missing evidence is "insufficient evidence", never a forced sale or fabricated buy.
python3 -m invest portfolio security-assessment --market-data .cache/reports/market_data.json
python3 -m invest portfolio opportunities-existing --format markdown
python3 -m invest portfolio optimize --latest
python3 -m invest portfolio rebalance --latest --what-if --jurisdiction LU
python3 -m invest portfolio actions --latest --high-confidence-only
python3 -m invest portfolio decision-report --latest --contributions-only --output-format markdown
```

Milestone 7.4 — unified read-only integrated analysis (private reports under `.cache/rebuild/portfolio/`):
```bash
python3 -m invest portfolio analyze --latest --offline --market-data .cache/reports/market_data.json \
  --research-depth auto --budget 0 --format markdown
python3 -m invest portfolio analyze --latest --offline --plan-only --format json --report /tmp/analyze.json
python3 -m invest portfolio analyze --latest --offline --mode strategic_soft_preference \
  --strategic-allocation strat.json --scenario equity_decline_20
```

Milestone 7.3.1 adds strategic-allocation modes and a cost/covariance override for experiments:
```bash
# Strategic allocation: implement a 7.2 equity target/band, or keep the current sleeve (default)
python3 -m invest portfolio decision-report --latest --mode implement_strategic_allocation --strategic-allocation strat.json
# Independent reconstruction + sanitized real-portfolio acceptance experiments
python3 docs/audit/m7_3_1_reconstruction.py
python3 docs/audit/m7_3_1_experiments.py
```

Note: broker synchronization is done through `brokers sync` or `portfolio refresh`
(there is no `portfolio sync` subcommand).

### Supporting commands

```bash
python3 -m invest offline-case --format text   # self-contained demo case
python3 -m invest coverage --live              # provider coverage scorecard
python3 -m invest providers status
python3 -m invest replay report.json           # replay a saved report from its frozen manifest
```

### AI usage, budget and cost efficiency (Milestone 7.3.5)

AI expenditure and cache reuse are observable without any billable inference:

```bash
python3 -m invest ai usage                       # calls, tokens (incl. cached/reasoning), cost, retries
python3 -m invest ai usage --period month --by role
python3 -m invest ai usage --by stage            # per-analytical-stage cost attribution
python3 -m invest ai budget                      # cap vs ledger spend and remaining
python3 -m invest ai cache-stats                 # local HTTP cache hit rate + AI cache-source counts
python3 -m invest ai estimate NFLX --research-depth deep   # dry-run EUR estimate (no inference)
python3 -m invest ai diagnostics                 # ledger/model/budget config (privacy-safe)
python3 -m invest ai benchmark --cache-root <response-cache>  # reconstruct cost offline
```

`analyze` gains `--estimate-only` (dry-run, constructs no AI client), `--no-ai-cache` (bypass the
result cache; fresh provider calls), and `--max-ai-calls N` (hard call cap). Each analysis reports an
`ai_efficiency` block (calls, calls-avoided-by-cache, cached/reasoning tokens, cost, local-cache savings,
expensive stages, budget remaining). AI spend is tracked in a persistent, concurrency-safe ledger
(`.cache/invest/ai/usage/ledger.jsonl`, override with `INVEST_AI_USAGE_ROOT`); entries contain only
role/model/public ticker/tokens/cost — never prompts, evidence text, holdings or credentials. Provider
prompt caching is exploited by keeping a stable prefix (the company-role shared context) and a stable
`prompt_cache_key`, and a deterministic result cache keyed by analytical identity serves identical repeats at
zero cost. `estimate`/`usage` never make billable calls.


Most commands accept `--format text|json` (some add `markdown`/`mermaid`),
`--output <file>` and `--as-of <ISO>` for point-in-time cutoffs. Run
`invest <command> --help` for the full flag set (tolerances, covariance methods,
horizon, presets, budgets, etc.).

## Tests and checks

Tests use the standard-library `unittest` and live under `tests/` (mirroring the
package layout; ~900 tests).

The suite runs each test module in its own interpreter across parallel workers,
which brings the full run to roughly 5 seconds. Always go through the wrapper:
it takes a shared advisory `flock` on `.testlock` so concurrent agents/worktrees
never share backend state.

```bash
# Full suite (fast, parallel, serialized under the lock)
scripts/run-tests.sh                 # default: one worker per CPU (min 4)
scripts/run-tests.sh -j 8            # explicit worker count
scripts/run-tests.sh -k allocation   # only modules whose name contains "allocation"

# Wrap any other check under the same lock
scripts/run-tests.sh uv run ruff check
scripts/run-tests.sh uv run ruff format --check
scripts/run-tests.sh uv run pylint src tests
```

Without `uv`/the wrapper, the equivalent serial run is:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -q
```

Static checks (with the `dev` extra): `ruff check .`, `ruff format --check .`,
`pylint src tests`.

## Project structure

```text
src/invest/
  cli.py, config.py        CLI entry point, .env/config loading, errors, units
  conditions/              dated macro/volatility/event/sector panels
  dependencies/            shared economic factors and dependency graphs
  market/                  identity registry/resolution, FX, corporate actions
  statements/              ESEF and MOPS statement parsers
  analysis/                unified research + valuation pipeline and its stages
  valuation/               valuation templates, cost of capital, scenarios, XLSX
  redflags/                red-flag rules, governance, guidance ledger, theses
  portfolio/               accounting, risk/stress, allocation, NAV, reporting
  company/                 company intelligence and the grounded AI client
  data/                    evidence store, resilient HTTP, providers, SEC parser
  brokers/                 read-only IBKR and eToro connectors, sync, consolidation
  cases/, reporting/       report cases and text/JSON/Markdown renderers

scripts/                   test runner and data-generation utilities
tests/                     unittest suite (mirrors the package layout)
fixtures/                  recorded and synthetic fixture data
docs/                      narrative docs; docs/audit/ holds historical audit artifacts
```

Recorded network responses live in `fixtures/real/` (with URLs, timestamps and
digests); `fixtures/synthetic/` holds hand-checked numeric fixtures. `docs/audit/`
and `fixtures/` contain large generated artifacts — query them explicitly rather
than reading them wholesale.

### Developing and validating efficiently (offline-first)

Set `INVEST_OFFLINE=1` (or pass `analyze --offline`) to replay recorded provider and AI caches with zero
external calls; any cache miss fails explicitly. Use `python scripts/dev.py test|report|revalue|redflags|timings`
for fast targeted validation and `python scripts/dev.py offline-replay NFLX --cache-dir .cache/invest/dev/analyze`
for a full offline pipeline replay. Never delete shared caches to simulate cold starts. See `AGENTS.md`
("Development and validation workflow") and `docs/audit/m7_3_5_dev_workflow_acceptance.md`.

### Economic peer intelligence (Milestone 7.5.4A)

Offline-first peer analysis components are wired into `scripts/dev.py`. They never launch a full company
analysis for peers and use no live AI in offline mode:

```bash
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage economic_profile --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_discovery --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_baskets --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_metrics --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_operating_comparison --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_forecast_challenge --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_relative_valuation --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_beta --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_integration --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py acquire-peers --ticker ADBE --limit 8
```

`acquire-peers` is cache-only by default; `--live` permits public HTTP financial acquisition only (no research or
AI). See `docs/audit/m7_5_4a_component_testing.md` for all stage/CLI examples, and
`docs/audit/m7_5_4a_acceptance.md` for benchmark coverage, independent verification and limitations. Peer
candidate suggestions from AI remain unverified hypotheses; numerical acquisition/normalization/scoring and
valuation eligibility are deterministic and auditable. Peer relative valuation is separate from standalone DCF.

