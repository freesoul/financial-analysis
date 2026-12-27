# invest

**Trace an economic event from the source document to a company's cash flows, then find out where the same risk appears across a portfolio.**

`invest` is a Python research engine and command-line toolkit for fundamental equity analysis, valuation and multi-asset portfolio decisions. Start with a company, a macroeconomic question or a set of holdings. Inspect the evidence, change an assumption and see which conclusions survive.

[Try it offline](#try-it-offline) · [Research a company](#research-a-company) · [Analyze a portfolio](#analyze-a-portfolio) · [Inspect the evidence](#inspect-the-evidence) · [Develop offline](#develop-offline)

## One oil shock, two businesses

Suppose Brent crude rises **$5 per barrel for one year**. How much does that matter to an oil producer and an airline?

In a recorded case study (preserved in Git history), the engine applied the same shock to two companies, held terminal value fixed and recalculated each valuation. The current event rules are in [research and evidence](docs/research_and_evidence.md).

| Company | How the shock reaches the business | Modeled annual effect | Change in intrinsic value per share |
|---|---|---:|---:|
| ExxonMobil | The company disclosed how upstream earnings respond to Brent, excluding derivatives. | +$3.50B after-tax earnings | **+$0.78** |
| Delta Air Lines | A historical model translates Brent into jet fuel prices. Fuel consumption determines the expense. | +$859.6M fuel expense | **−$0.89** |

The distinction matters. Exxon's estimate starts with a company disclosure. Delta's depends on how closely jet fuel follows crude. Remove that relationship and the engine withholds the numerical estimate for Delta. Extend the shock to five years and the modeled Delta impact grows to **−$3.71 per share**, even with the same terminal value.

These are conditional changes to frozen valuations. The scenario assigns no probability to the shock and makes no prediction about tomorrow's share prices.

## Try it offline

From the repository root, use Python 3.11 or newer and [uv](https://docs.astral.sh/uv/). Installation may download development tools. The first example runs on bundled data without credentials, broker access or paid AI calls.

```bash
uv sync --extra dev
uv run invest offline-case --format text
```

Explore the individual models with recorded examples.

```bash
uv run invest conditions-case --format text
uv run invest drivers-research --company xom,dal --format text
uv run invest valuation-case --company ferrari --xlsx ferrari.xlsx
```

The example commands demonstrate specific stages. The linked oil study includes additional scenario assumptions and a separate reconstruction. For current research on a ticker, use `analyze`.

## Research a company

For live acquisition, copy [`.env.example`](.env.example) to `.env` if you do not already have one. Set `SEC_USER_AGENT_CONTACT` before SEC requests. Check provider configuration and estimate AI usage before starting a live run.

```bash
uv run invest providers status
uv run invest ai estimate NFLX --research-depth deep
```

The following example permits up to **€1 of additional AI usage** with a configured API key. Data providers have separate quotas and entitlements. Use `--offline` to prevent network access when replaying a populated cache.

```bash
mkdir -p .cache/reports/research
uv run invest analyze NFLX \
  --research-depth deep \
  --budget 1 \
  --report .cache/reports/research/NFLX.md \
  --output .cache/reports/research/NFLX.json
```

Open the Markdown report for the investment case, counterarguments and limitations. Use the JSON to inspect evidence IDs, forecast paths, source dates, calculations and publication decisions. Check run errors and coverage first. A provider failure can leave a comparison with no completed company rows.

Pass several tickers to compare businesses. Choose `quick`, `standard` or `deep` to control research effort. The business and valuation method determine the forecast horizon.

```bash
uv run invest analyze ADBE MSFT --research-depth standard --budget 1
```

### What the research examines

| Question | What to inspect |
|---|---|
| What earns the money? | Segment revenue, geography, pricing, volumes, operating KPIs and the portion of revenue those drivers explain. |
| Do the accounts reconcile? | Annual and interim statements, trailing periods, debt, leases, minority interests, preferred equity, share counts and currency conversion. |
| What would the business do without management's guidance? | An independent operating forecast frozen before guidance enters the comparison. The report explains disagreement, incompatible periods and any adopted changes. |
| Has management delivered? | Original promises, revisions, comparable actuals, capital allocation, dilution, insider activity and governance evidence where available. |
| Which competitors make a fair comparison? | Economic peer groups with separate tests for operating metrics, beta estimation and valuation multiples. |
| What could change the thesis? | Accounting anomalies, operational deterioration, corporate events, policy changes and evidence that supports or weakens a recorded belief. |
| What does the price imply? | Intrinsic value scenarios, reverse DCF, discount-rate sensitivity, reinvestment needs and the assumptions required to justify the market price. |

For a narrower review, run an individual command. These may acquire live evidence.

```bash
uv run invest red-flags AAPL --format text
uv run invest guidance-history ASML --format markdown
uv run invest capital-allocation AAPL --format text
uv run invest valuation-templates
```

### From macro conditions to company value

The engine tracks regional growth, inflation, employment, credit, rates, volatility and sector cycles. It distinguishes a sector's operating performance from its market return. A contraction can lower an airline's fuel bill even as it weakens passenger demand. The report separates the direction of each factor from the company's overall outcome.

Research can follow a driver through several businesses or financial lines. Before calculation, the engine checks units, timing, overlapping effects and circular dependencies. A contract, hedge or delayed pass-through can change when a shock reaches earnings.

Each relationship carries an evidence basis.

| Method | Basis | Example |
|---|---|---|
| A | Company disclosure | Earnings sensitivity per dollar of Brent |
| B | Calculation from reported inputs | Fuel expense per cent per gallon from annual consumption |
| C | Historical estimate | Relationship between crude and jet fuel prices |
| D | Comparable-company evidence | A peer range with explicit comparability limits |
| E | Analyst assumption | A stress test for a specified share of exposed revenue |
| F | Qualitative only | A plausible channel with no defensible coefficient |

A headline can initiate research. A regulation can establish that a rule exists. Applying it to a particular company also requires evidence about products, jurisdictions and effective dates. The [event methodology](docs/research_and_evidence.md) shows how the engine handles both supported effects and unresolved applicability.

### How to read a valuation

The engine supports discounted cash flow, bank equity models, REIT cash-flow and asset-value methods, and peer comparisons where comparable data exists. It freezes internal estimates before retrieving external analyst comparisons.

Three decisions remain separate.

1. **Can the model calculate a value?** A diagnostic calculation can help investigate an assumption even when evidence is incomplete.
2. **Can the report publish it?** Missing senior claims, inconsistent accounting or unsupported economics can withhold the headline estimate.
3. **Can the portfolio use it?** A published estimate can still require manual review. A price-only return must remain distinguishable from a shareholder total return.

A missing disclosure stays unknown. A peer estimate can illustrate sensitivity without proving that a claim is immaterial. A red flag can trigger review without imposing an arbitrary valuation haircut.

## Analyze a portfolio

`invest` consolidates accounts, lots, cash, pending orders and manually recorded assets. It supports read-only Interactive Brokers and eToro connections as well as statement imports. **It does not place orders.**

Start with a local statement in the supported generic CSV schema.

```bash
mkdir -p .cache/portfolio
uv run invest portfolio import --broker generic --file statement.csv \
  --portfolio .cache/portfolio/example.json
uv run invest portfolio overview --portfolio .cache/portfolio/example.json
```

For configured brokers, `portfolio refresh` retrieves account data and updates local snapshots. IBKR Gateway requires an authenticated session. The following commands use the latest consolidated snapshot.

```bash
uv run invest portfolio refresh
uv run invest portfolio nav-bridge --latest
uv run invest portfolio readiness --latest
uv run invest portfolio analyze --latest --offline --plan-only --format json
```

Review the research plan and coverage gaps before running the integrated report. With cached evidence and a prepared market-data file, an offline run looks like this.

```bash
mkdir -p .cache/rebuild/portfolio
uv run invest portfolio analyze --latest --offline \
  --market-data .cache/reports/market_data.json \
  --research-depth auto --budget 0 --format markdown \
  --report .cache/rebuild/portfolio/analysis.md
```

| Portfolio question | Available analysis |
|---|---|
| What do I own, and what can I deploy? | Broker reconciliation, independent prices, settled cash, restricted assets, FX and fund look-through without counting holdings twice. |
| Where is the risk concentrated? | Component risk contributions, correlations, drawdowns, liquidity and exposure to shared economic drivers across issuers. |
| What happens under stress? | Historical and hypothetical shocks, with immediate market losses, intrinsic-value changes and multi-period cash flows reported separately. |
| How did the portfolio perform? | Time-weighted and money-weighted returns, cash flows, FX attribution and benchmarks when account history supports them. |
| Would a different allocation help? | Strategic and tactical alternatives, simulated real wealth, drawdown distributions and sensitivity to assumptions. |
| Could I implement the change? | Post-trade holdings, available funding by account, position restrictions, rounding, turnover, costs and tax-lot uncertainty. |

**Two distinctions matter when reading the result.** A simulation using today's holdings is hypothetical performance. Actual investor returns require dated holdings and cash flows. Likewise, a decision withheld for insufficient research says the system cannot justify a change. It does not establish that the current portfolio is optimal.

## Daily investment briefing

Milestone 7.6 adds a stateful, incremental morning briefing over the existing research and
portfolio engine. It reuses cached company research, macro/sector conditions, the event
registry, portfolio accounting/risk, thesis/red-flag monitoring and decision gates; it does
not re-run the complete research pipeline.

```bash
invest briefing                              # economical default: saved snapshot + cached evidence
invest briefing --offline                    # no network, no AI; explicit freshness limits
invest briefing --refresh                    # bounded free-source refresh; failure preserves snapshot
invest briefing --since yesterday|7d|session|week|<ISO date>
invest briefing --as-of 2026-12-27T08:00:00+01:00 --session morning
invest briefing --ticker ASML --watchlist    # ad-hoc ticker + persistent local watchlist
invest briefing --changes-only --format markdown
invest briefing --plan-only                  # research preview; no acquisition or baseline update
invest briefing --format json                # full structured report (local/private)
```

- Default timezone is `Europe/Luxembourg` (or `INVEST_TIMEZONE`); market session/calendar
  status handles weekends, holidays, pre/regular/after-hours and DST.
- Private reports are saved under `.cache/reports/briefing/` (`latest.json`, `latest.md`,
  `latest_executive.md`, dated `briefings/<date>/...`, state under `state/`). Terminal and
  default executive output never print absolute portfolio amounts, quantities or account ids.
- The first briefing establishes a baseline; repeated identical briefings issue no new
  events and warm runs reuse research/FX caches (zero AI cost). Failed, dry-run, plan-only
  and historical-cutoff runs never advance the authoritative baseline.
- `--budget` records a per-run AI cap (max EUR 1.00); the deterministic briefing makes no
  paid AI calls and offline runs refuse AI expenditure. No broker orders or mutations are
  performed; an unavailable broker gateway preserves the last stored snapshot and discloses
  its age.
- Watchlist entries are private ticker-only JSON at `.cache/reports/briefing/watchlist.json`
  (load/save helpers in `invest.briefing.watchlist`).
- Methodology/operations: `docs/daily_briefing.md`; component stages: `briefing_*` in
  `data/dev/dev_stage_aliases.json` (e.g. `run-stage --stage briefing_run --evidence ...`).

## Data, AI and privacy

| Source | Role |
|---|---|
| SEC EDGAR, issuer filings and earnings releases | Statements, filing text, guidance, ownership and governance |
| ESEF and other supported international reports | Financial statements where an issuer and filing can be verified |
| FRED, ALFRED, ECB and EIA | Economic observations, historical vintages where available, foreign exchange and energy data |
| OpenFIGI, GLEIF and market-data providers | Issuer and listing resolution, quotes, history and cross-checks |
| Official releases and news feeds | Event verification and discovery leads, with different evidence requirements |
| Equibles REST API (optional, Free tier) | Structured financial-fact enrichment, segment/geography and KPI observations, guidance/transcript evidence, dividends/buybacks/splits, insider and risk disclosures, and post-freeze analyst-estimate comparison |

International coverage varies by issuer. Some report locations require manual verification. Historical analysis is limited by the publication dates and vintages available for each input. See [data sources and entitlements](docs/data_sources.md).

AI can propose research questions, interpret excerpts and challenge forecasts. Deterministic code checks citations, validates numerical inputs and performs the financial calculations. A supported citation still leaves room for a mistaken economic interpretation.

- Configure only the providers you need. `OPENAI_API_KEY` enables paid AI research. `EQUIBLES_API_KEY` enables optional Equibles enrichment (Free tier: 100 requests/day shared with MCP; automated local budget default 80/day via `INVEST_EQUIBLES_DAILY_BUDGET`). Inspect usage with `uv run invest ai usage --period month --by role` and `uv run invest providers status`.
- Ordinary analysis reuses a persistent cache. `--no-ai-cache` bypasses AI result reuse while preserving source evidence. `--refresh` can incur fresh provider and AI costs.
- Keep credentials, broker exports, account identifiers, caches and private reports out of Git. Review exports before sharing them.
- Use `--as-of` for a dated analysis. Use `--offline` for network isolation. A cached response still needs a valid publication date for historical use.

## Inspect the evidence

These records show how the project tests conclusions and corrects mistakes. Each describes a particular dataset and code revision.

| Document | What it records |
|---|---|
| [Financial methodology](docs/financial_methodology.md) | Point-in-time evidence, reconciliation, translation, valuation, forecasting and publication rules |
| [Research and evidence](docs/research_and_evidence.md) | Source hierarchy, event intelligence, AI boundaries and independent benchmarks |
| [Portfolio methodology](docs/portfolio_methodology.md) | Accounting, coverage, covariance, expected returns and allocation safeguards |
| [Data sources](docs/data_sources.md) | Provider entitlements, caching and privacy |
| [Known limitations](docs/known_limitations.md) | Current financial, research and operational gaps |
| [Development](docs/development.md) | Offline validation tiers, component runners and fixtures |

These documents describe current rules and limitations. Historical acceptance audits remain available in Git history. The tests and rules do not establish predictive accuracy or excess investment returns.

## Develop offline

Use the smallest stage that exercises the change. With the relevant recorded inputs available, recompute a peer comparison or inspect a single event without launching company research.

```bash
INVEST_OFFLINE=1 uv run python scripts/dev.py run-stage \
  --ticker ADBE --stage peer_operating_comparison --mode recompute --offline

INVEST_OFFLINE=1 uv run python scripts/dev.py run-stage \
  --ticker ASML --stage event_verification --offline
```

A missing recording requires a separate acquisition step. Keep existing caches intact so before-and-after comparisons use the same evidence.

```bash
scripts/run-tests.sh -j 8
scripts/run-tests.sh uv run ruff check .
scripts/run-tests.sh uv run ruff format --check .
```

See the [development guide](docs/development.md), [engineering instructions](AGENTS.md) and [project status](PROGRESS.md). Use `uv run invest --help` or append `--help` to a subcommand for the full CLI reference.
