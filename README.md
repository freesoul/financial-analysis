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
docs/                      narrative docs: docs/plans/ (prompts and general plans), docs/milestones/ (milestone specs and records), docs/audit/ (historical audit artifacts)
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

## Event intelligence, source routing and portfolio event exposure (Milestone 7.5.4B)

Source-routed news/event research with canonical events, append-only versions, point-in-time reconstruction,
claim-dependent evidence quality, duration/scenario analysis, evidence-graded economic transmission and a
deterministic private portfolio event briefing. No full-company analysis is launched and no paid AI is used by
these commands unless explicitly requested:

```bash
# Acquisition is cache-only by default; --live permits bounded public HTTP only (no research or AI).
python scripts/dev.py acquire-news --ticker ASML --source sec_edgar --source federal_register --source google_news_rss --probe
python scripts/dev.py acquire-news --ticker ASML --cik 937966 --as-of 2026-12-25 --live
python scripts/dev.py acquire-events --ticker ASML --offline

# Isolated production components on frozen/cached evidence (16 stages, all offline 0 external/0 AI calls).
python scripts/dev.py run-stage --stage news_discovery --ticker ASML
python scripts/dev.py run-stage --stage event_deduplication --ticker ASML
python scripts/dev.py run-stage --stage event_verification --ticker ASML
python scripts/dev.py run-stage --stage event_duration --ticker ASML
python scripts/dev.py run-stage --stage geopolitical_exposure --ticker ASML
python scripts/dev.py run-stage --stage economic_transmission --ticker ASML
python scripts/dev.py run-stage --stage event_financial_impact --ticker ASML
python scripts/dev.py run-stage --stage event_valuation_impact --ticker ASML
python scripts/dev.py run-stage --stage beneficiary_discovery --ticker ASML
python scripts/dev.py run-stage --stage thesis_changes --ticker ASML
python scripts/dev.py run-stage --stage event_cache_reuse --ticker ASML
python scripts/dev.py run-stage --stage event_portfolio_exposure --evidence <portfolio_event_document.json>

# Production CLI
python -m invest news ASML --evidence .cache/reports/research/asml.json --offline --format json
python -m invest events ASML --evidence .cache/reports/research/asml.json --offline --format json
python -m invest portfolio news --portfolio <computed_portfolio.json> --events-file <portfolio_event_assessments.json> --offline
python -m invest portfolio events --portfolio <computed_portfolio.json> --events-file <portfolio_event_assessments.json> --offline
python -m invest portfolio thesis-changes --event-driven --portfolio <computed_portfolio.json> --events-file <portfolio_event_assessments.json> --offline
```

Discovery feeds (GDELT, Google News RSS, provider news metadata) are discovery-only and never establish a
material quantitative claim on their own. Provider policies and newly added policies (GDELT, Federal Reserve,
ECB, EIA) run through the existing `CachedHttpClient`; offline cache misses raise `OfflineViolation` explicitly.
Optional credentials: `FRED_API_KEY`, `FINNHUB_API_KEY`, `FMP_API_KEY`, `ALPHA_VANTAGE_API_KEY`, `EODHD_API_KEY`,
`EIA_API_KEY`, `EDINET_API_KEY`, `OPENDART_API_KEY` (missing credentials are reported per provider without
invalidating others; `SEC_USER_AGENT_CONTACT` remains required for SEC requests).

Forecast challenge methodology was corrected: historical peer divergence produces an investigative question, not a
material contradiction; comparable forward peer evidence or traceable economic evidence is required for a material
challenge. Optional inputs (`forecast_challenge_inputs` on config/document: `subject_growth_history`,
`forward_peer_growth`, `comparability`, `competitive_evidence`) feed the corrected classification.

See `docs/audit/m7_5_4b_acceptance.md`, `m7_5_4b_event_case_studies.md`, `m7_5_4b_economic_transmission.md`,
`m7_5_4b_source_entitlements.md`, `m7_5_4b_component_testing.md`, `m7_5_4b_peer_forecast_reconciliation.md` and
`m7_5_4b_portfolio_event_briefing.md` for acceptance evidence and limitations. New tests:
`tests/analysis/test_m7_5_4b_*.py` (98 tests), free of external/AI calls.
