# invest — offline-first global investment research engine

`invest` is a Python package and CLI for **auditable, reproducible investment
research**. It turns recorded provider snapshots and point-in-time evidence into
deterministic fundamental analysis, company intelligence, valuation, portfolio
accounting, risk/stress and allocation analytics — with every result tied back
to its source, and every saved report replayable from a frozen manifest.

The design principles, enforced throughout the code:

- **Evidence first.** Each observation is stored once with its source,
  availability time and digest; dated evidence and frozen reports are never
  overwritten.
- **Offline by default.** The suite and the sample cases run entirely on
  recorded fixtures. Any live network or AI call is strictly opt-in.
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

Add a `.env` next to the working directory (copy `.env.example`). It is only
needed for live providers/brokers; the offline cases and the test suite need
none of it. Common keys:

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

## Capabilities

### Company & fundamental research
Unified research pipeline for any SEC-supported ticker: acquisition, financial
statements, evidence, research, peers, economic dependencies, validation,
stability checks, eligibility and reporting. Outputs text, JSON, Markdown
reports and comparison tables.

### Valuation
Versioned valuation templates (FCFF/DCF, multi-stage fades, high-growth, reverse
DCF, relative/peer/SOTP, bank residual income, REIT NAV/AFFO), currency-matched
cost of capital, scenarios, sensitivity tables and break-even analysis, Excel
workbook export, and external cross-checks. Missing or inconsistent inputs are
refused rather than silently filled.

### Portfolio analytics
Read-only accounting, reconciliation and data-quality views over imported broker
statements or manual assets, plus non-trivial analytics:

- Performance: TWR, XIRR, FX and benchmark attribution, flows.
- Risk: volatility, downside, drawdown, VaR/CVaR, beta, Sharpe/Sortino/Calmar,
  correlations, risk contributions, covariance methods.
- Stress testing: historical, hypothetical and custom scenarios with methodology
  reconciliation.
- Factor look-through, liquidity/forced-sale survivability, NAV bridge and
  allocation-readiness audit.
- Strategic and tactical allocation with capital-market assumptions, investor
  policy presets and comparable allocation reports.

### Red flags, governance & theses
A versioned red-flag rule set (accounting quality — Beneish/Altman/Piotroski/
accruals — plus capital allocation, business deterioration, governance and
industry-specific diagnostics), governance and management-integrity extraction
from filings, a management promise / guidance ledger, investment-thesis
monitoring with history, and portfolio-wide roll-ups of all of the above.

### Providers & brokers
SEC EDGAR (10-K/10-Q/XBRL), GLEIF (LEI), OpenFIGI, ECB (FX), FRED/ALFRED,
Marketstack, Finnhub, FMP and EODHD, plus ESEF and MOPS statement routes. Live
access is opt-in and cost-guarded.

Broker support is **strictly read-only** — no trading or account-changing calls:

- **IBKR** via the local Client Portal Gateway (opt-in, manual browser login
  once per UTC day) or Flex Web Service reports.
- **eToro** via a personal API key with read-only permissions.

Private broker evidence is written outside the Git tree (`INVEST_PRIVATE_DATA_DIR`).

### AI (advisory only)
AI reasoning is optional (`--live-ai`, `--ai`), runs behind a pre-call budget
check, and every claim is validated against cited evidence before use. It never
replaces a deterministic calculation or an evidence point.

## Commands

Run via `uv run invest …` (after `uv sync`) or `PYTHONPATH=src python3 -m invest …`.
Most commands accept `--format text|json` (some add `markdown`/`mermaid`),
`--output <file>` and `--as-of <ISO>` for point-in-time cutoffs.

```bash
# Offline demo and reports (no network, no credentials)
python3 -m invest offline-case --format text
python3 -m invest identity --ticker AAPL
python3 -m invest data-case
python3 -m invest statements-case
python3 -m invest conditions-case
python3 -m invest company-case --companies ferrari,salesforce --format json
python3 -m invest drivers-case --company dhl --format text
python3 -m invest drivers-research --company xom,dal --format text
python3 -m invest valuation-case --company ferrari --xlsx /tmp/valuation.xlsx
python3 -m invest valuation-templates

# Coverage and providers
python3 -m invest coverage                 # add --live to probe providers
python3 -m invest providers status

# Generic research + valuation for any SEC-supported ticker
python3 -m invest analyze AAPL NVDA --research-depth standard --format text
python3 -m invest valuation-stock --ticker AAPL,MSFT --format json

# Replay a saved report from its frozen manifest (verifies digests, no network)
python3 -m invest replay report.json

# Advanced red flags / thesis / governance (per issuer)
python3 -m invest red-flags AAPL --format text
python3 -m invest management AAPL --no-governance --format text
python3 -m invest guidance-history ASML --format markdown
python3 -m invest capital-allocation AAPL --format text
python3 -m invest thesis AAPL --thesis-file .cache/redflags/thesis.json --format text
```

### Portfolio

`portfolio` operates on either a JSON portfolio (`--portfolio <file>`) or the
latest consolidated broker sync (`--latest`).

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
python3 -m invest portfolio guidance-history --latest
```

Note: broker synchronization is done through `brokers sync` or `portfolio refresh`
(there is no `portfolio sync` subcommand). Run `invest brokers --help` and
`invest portfolio <sub> --help` for the full flag set (tolerances, covariance
methods, horizon, presets, etc.).

## Tests and checks

Tests use the standard-library `unittest` and live under `tests/` (mirroring the
package layout; ~900 offline tests).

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
  analysis/                unified research + valuation pipeline and its stages
  valuation/               valuation templates, cost of capital, scenarios, XLSX
  portfolio/               accounting, risk/stress, allocation, NAV, reporting
  redflags/                red-flag rules, governance, guidance ledger, theses
  market/                  identity registry/resolution, FX, corporate actions
  statements/              ESEF and MOPS statement parsers
  conditions/              dated macro/volatility/event/sector panels
  dependencies/            shared economic factors and dependency graphs
  company/                 company intelligence and the grounded AI client
  data/                    evidence store, resilient HTTP, providers, SEC parser
  brokers/                 read-only IBKR and eToro connectors, sync, consolidation
  cases/, reporting/       report cases and text/JSON/Markdown renderers

scripts/                   test runner and data-generation utilities
tests/                     unittest suite (mirrors the package layout)
fixtures/                  recorded (real/) and explicitly synthetic fixture data
docs/                      narrative docs; docs/audit/ holds historical audit artifacts
```

Recorded network responses live in `fixtures/real/` (with URLs, timestamps and
digests); `fixtures/synthetic/` holds hand-checked numeric fixtures. `docs/audit/`
and `fixtures/` contain large generated artifacts — query them explicitly rather
than reading them wholesale.
