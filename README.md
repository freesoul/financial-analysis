# invest

**Trace an economic event from the source document to a company's cash flows, then find out where the same risk appears across a portfolio.**

`invest` is a Python research engine and command-line toolkit for fundamental equity analysis, valuation and multi-asset portfolio decisions. Start with a company, a macroeconomic question or a set of holdings. Inspect the evidence, change an assumption and see which conclusions survive.

[Try it offline](#try-it-offline) · [How to use it](#how-to-use-it-in-practice) · [Research a company](#research-a-company) · [Analyze a portfolio](#analyze-a-portfolio) · [Inspect the evidence](#inspect-the-evidence) · [Develop offline](#develop-offline)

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

## CLI progress output

Long-running and shorter CLI commands report what they are doing on **stderr**, without
polluting stdout or `--format json` output. Each task shows numbered current steps, elapsed
times and a periodic heartbeat for long steps:

```text
[invest] analyze > starting
[invest] analyze > research depth=standard, budget EUR 0.00, offline=False, tickers=1
[invest] ASML (1/1) > starting
[invest] ASML (1/1) > [1] 1/19 identity and market profile ...
[invest] ASML (1/1) > [1] 1/19 identity and market profile — done (0.3s)
[invest] ASML (1/1) > [2] 2/19 financial statements, reconciliation and claims ...
...
[invest] ASML (1/1) > [19] 19/19 assemble research report — done (0.1s)
[invest] ASML (1/1) > done (12.4s)
[invest] analyze > done (12.5s)
```

Coverage includes `analyze` (19 pipeline stages per ticker), `portfolio analyze`,
`portfolio refresh`, `portfolio` risk/security commands, `briefing`, `brokers sync`,
`news`/`events`, red-flag/thesis/guidance commands, and AI calls/cache hits inside longer
research runs. Progress lines never include credentials, prompts, portfolio amounts or
provider payloads.

Progress is enabled automatically when stderr is an interactive terminal. Control it via
environment variables (shell examples):

```bash
INVEST_PROGRESS=always uv run invest analyze ASML --research-depth quick --budget 0   # show in logs/pipes too
INVEST_PROGRESS=never  uv run invest briefing --offline                              # disable
INVEST_PROGRESS=auto   uv run invest portfolio analyze --latest                      # default
INVEST_PROGRESS_HEARTBEAT_SECONDS=10 uv run invest analyze ASML --research-depth standard --budget 1
INVEST_QUIET=1 uv run invest ...                                                     # disable all progress
```

`--offline`, `--format json`, and `--output` behavior remain unchanged; progress is written
only to stderr.

## How to use it in practice

The project has three layers, and each should be used on a different cadence:

| Layer | Purpose | Cost | Cadence |
|---|---|---|---|
| **Evidence and research** (`analyze`, `portfolio analyze`, `news`/`events`, red flags, guidance, thesis) | Acquire and reconcile filings, macro data, events and company valuations | Providers, optional AI; slowest | Initially, then weekly/monthly or when something material happens |
| **Portfolio accounting** (`portfolio refresh`, `validate`, `overview`, `nav-bridge`, `readiness`) | Keep holdings, cash, restricted assets and FX authoritative | Read-only broker/provider sync | Daily or on any trade/contribution |
| **Daily briefing** (`briefing`) | Incrementally compare current evidence with the previous briefing, prioritize what matters and point to the next research | Free offline; `--refresh` uses free providers, no paid AI | Daily |

The briefing is a monitoring and coordination layer. It reads the research and
portfolio evidence produced by the other layers; it does **not** automatically re-run
full company analysis. Use the full refresh pipeline below when you want to update the
whole evidence chain, or the cadence below for routine use.


### What `invest briefing --refresh` does and does not refresh

| Evidence | `briefing --refresh` | How to refresh with the full framework |
|---|---|---|
| Saved broker snapshot | Yes, bounded read-only sync of selected brokers; preserves last snapshot on failure | `invest portfolio refresh` |
| Macro and sector conditions | Yes, live production conditions (FRED/ECB/EIA when configured) with explicit fallback/staleness | `invest briefing --refresh`; production conditions also flow through `invest analyze` |
| Company filings, forecasts and valuations | **No** — reuses cached analyses | `invest analyze TICKER --refresh ...` or `invest portfolio analyze --latest --refresh-missing ...` |
| Event registry / news | **No** — reuses cached registry | `invest portfolio analyze` (automatic news/events refresh; skip with `--no-news` / `--no-events`), or per-ticker `invest news TICKER --live` / `invest events TICKER --live` |
| Red flags, guidance ledger, thesis evidence | **No** — reuses cached/stored evidence | `invest red-flags/thesis/guidance-history TICKER` or portfolio red-flags/thesis-changes/guidance-history commands |
| Market price/FX history file | **No** — reuses recorded market data | Existing portfolio/risk analysis acquisition paths (`--market-data` can supply a refreshed file) |
| Risk, valuation comparison, opportunities, decisions | Recomputed from available inputs | Periodic `invest portfolio analyze`, `risk-report`, `decision-report`, `rebalance --what-if` |

### Full refresh pipeline: first run vs subsequent days or weeks

No single command refreshes everything. `invest briefing --refresh` is the economical
default: it syncs brokers and refreshes macro/sector conditions, but it reuses cached
news/events and cached company analyses. `invest portfolio analyze` refreshes the news
and events pipelines automatically for research-eligible holdings, so no separate
per-ticker news/events step is required.

**First run (initial research coverage):**

```bash
# 0. IBKR Gateway only: authenticate once per UTC day before syncing.
#    Requires IBKR_GATEWAY_ENABLED=true in local `.env` and Java installed.
#    `invest brokers gateway` provisions a trusted localhost certificate on first use.
uv run invest brokers gateway
uv run invest brokers login ibkr

# 1. Bounded broker sync, live macro/sector conditions and initial briefing
uv run invest briefing --refresh --session morning

# 2. Initial research, automatic news/events refresh and integrated report
#    (preview first with --plan-only if you want to inspect cost/scope)
uv run invest portfolio analyze --latest --refresh-all \
  --research-depth standard --budget 3 --format markdown \
  --report .cache/reports/portfolio/analysis.md

# 3. Replay the briefing against the refreshed evidence
uv run invest briefing --offline --changes-only
```

**Subsequent days or weeks (incremental):**

```bash
# Daily: bounded broker sync + macro/sector refresh + prioritised briefing
uv run invest briefing --refresh --session morning

# When you want refreshed research, automatic news/events and an integrated report
uv run invest portfolio analyze --latest --refresh-missing \
  --research-depth standard --budget 3 --format markdown \
  --report .cache/reports/portfolio/analysis.md

# Replay the briefing
uv run invest briefing --offline --changes-only
```

Pipeline notes:

- `portfolio analyze` defaults to online provider/AI acquisition within the
  `--budget` cap (default 3 EUR). Use `--offline` for cache-only/no-network
  execution and `--no-ai` (or `--budget 0`) to disable paid AI. `--allow-network`
  remains accepted as a compatibility alias for the default online mode.
- `portfolio analyze` triggers both the news and events pipelines automatically by
  default in online runs. Use `--no-news` to skip the news pipeline and `--no-events`
  to skip the events pipeline. `--offline` and `--research-depth cached` reuse cached
  evidence only; `--plan-only` does not acquire anything. Standalone
  `invest news TICKER --live` and `invest events TICKER --live` remain available for
  ad-hoc per-ticker refreshes and write to the shared event cache
  (`.cache/invest/events`).
- `--research-depth standard` or `deep` enables bounded live news/event acquisition
  inside company analysis; `quick` reuses cached event intelligence.
- `--refresh-missing` refreshes stale or partial research (statements-only, incomplete
  or below requested depth); use `--refresh-all` for every holding or
  `--refresh-tickers A,B,C` for explicit names.
- `--parallelize` runs per-company research concurrently (default 4 companies when passed
  without a value; `--parallelize N` sets the bound). Provider rate limits automatically
  reduce the concurrency and retry the affected companies with bounded backoff.
- `portfolio analyze` writes the private integrated report under `--out-dir`
  (default `.cache/rebuild/portfolio/`) as JSON, Markdown, Excel and a standalone
  interactive HTML file, then prints only the generated file paths. Use
  `--report PATH` for an additional copy (a sibling `.html` is written for
  Markdown targets), `--html PATH` for the HTML destination, or `--format json`
  to keep structured JSON on stdout for machine consumers.
- `portfolio analyze` ranks the research plan by NAV weight, concentration, staleness,
  missing evidence and cost. With `--research-depth auto` (the default for this
  command), a versioned policy selects the target depth from eligible exposure, risk,
  severity, decision impact and evidence-backed news/volume signals; achieved depth is
  validated from artifact stages and coverage is reported separately from the target
  (uncovered, baseline-complete upgrade pending, target met, blocked). Refused or
  diagnostic cases remain in targeted-evidence triage without an automatic paid rerun.
  The report separates estimated reservations from settled AI spend, run completion from
  research completeness, and publication/withheld/eligibility status. The briefing's
  research priorities also incorporate risk, red flags and events; pass those tickers
  explicitly with `--refresh-tickers A,B,C` when you want its ranking followed.
- `briefing --refresh` already performs the bounded broker sync; run
  `portfolio refresh` and `validate` explicitly when you want the standalone
  accounting view and reconciliation checks.

### Initial setup (one time, 30–60 minutes)

1. **Environment and credentials.** Install dependencies and configure only the
   providers you use. Never commit `.env`, broker exports or reports.

   ```bash
   uv sync --extra dev
   cp .env.example .env          # optional; edit only the providers you use
   uv run invest providers status
   uv run invest ai usage --period month --by role
   ```

2. **Make the portfolio authoritative.** Import a statement or configure read-only
   brokers, then verify accounting before using any decision feature. See
   [Analyze a portfolio](#analyze-a-portfolio) for import details.

   ```bash
   uv run invest portfolio refresh                 # read-only broker sync (if configured)
   uv run invest portfolio validate --latest
   uv run invest portfolio overview --latest
   uv run invest portfolio nav-bridge --latest
   uv run invest portfolio readiness --latest
   ```

   If a broker is unavailable, the last valid stored snapshot is preserved. The
   briefing always discloses snapshot age.

3. **Build initial research coverage.** Preview the research plan first, then fill
   missing/stale company research through the existing production pipeline. The same
   command triggers the news and events pipelines automatically for research-eligible
   holdings (`--no-news` / `--no-events` skip them). AI research is enabled by default
   within `--budget` (default 3 EUR); use `--no-ai` or `--budget 0` for
   deterministic/no-paid-AI work.

   ```bash
   uv run invest portfolio analyze --latest --offline --plan-only --format json
   uv run invest portfolio analyze --latest \
     --refresh-missing --research-depth standard --budget 3 \
     --format markdown --report .cache/reports/portfolio/initial_analysis.md
   ```

   Or research individual holdings/watchlist names with separate reports:

   ```bash
   mkdir -p .cache/reports/research
   uv run invest analyze ASML --research-depth quick --budget 0 \
     --report .cache/reports/research/ASML.md \
     --output .cache/reports/research/ASML.json
   ```

   `--estimate-only` / `--plan-only` preview cost/scope. `--offline` replays caches
   with no network.

4. **Create the private watchlist and baseline risk views.** Watchlist entries are
   local tickers only; keep them out of Git.

   ```bash
   uv run python - <<'PY'
   from invest.briefing.watchlist import upsert_entry
   upsert_entry({"ticker": "ASML", "name": "ASML Holding", "notes": "EUV exposure"})
   upsert_entry({"ticker": "NVDA", "notes": "AI infrastructure"})
   PY

   uv run invest portfolio red-flags --latest --offline
   uv run invest portfolio thesis-changes --latest --offline
   uv run invest portfolio guidance-history --latest --offline
   ```

   For individual companies, `invest red-flags TICKER`, `invest thesis TICKER`,
   `invest guidance-history TICKER`, `invest management TICKER` and
   `invest capital-allocation TICKER` expose the same production evidence.

5. **Establish the briefing baseline.** The first briefing records the baseline and
   should not claim existing conditions are new. Run it twice initially: the second
   run verifies incremental comparison and cache reuse.

   ```bash
   uv run invest briefing --offline --session morning
   uv run invest briefing --offline --session morning
   uv run invest briefing --offline --plan-only   # preview next research priorities
   ```

6. **Optional: configure policy and allocation preferences** before relying on
   optimization/rebalancing output: use `invest portfolio policy` (or a preset),
   `invest portfolio assumptions`, `strategic-allocation`, `tactical-allocation` and
   `allocation-report`. No command places orders or mutates a broker account.

### Daily routine (2–10 minutes)

1. **Refresh portfolio/conditions and run the briefing.** With network access:

   ```bash
   uv run invest briefing --refresh --session morning
   ```

   `--refresh` attempts a bounded read-only broker snapshot sync and live
   macro/sector conditions refresh. Company research, events and valuation inputs are
   still reused from cache. Without network (or for zero cost) use:

   ```bash
   uv run invest briefing --offline --session morning
   ```

2. **Read the executive output first.** Check in order: Executive assessment → What
   deserves attention → Portfolio implications → Opportunities → Risks → Upcoming
   events → Research priorities → Decision assessment → Data freshness & limitations.
   A quiet day should be short; no developments are manufactured.

   Detailed private reports are written to:

   ```text
   .cache/reports/briefing/latest_executive.md
   .cache/reports/briefing/latest_executive.html  # interactive, self-contained
   .cache/reports/briefing/latest.md
   .cache/reports/briefing/latest.json
   .cache/reports/briefing/briefings/<date>/
   ```

3. **Act only on the research priorities that matter.** If the briefing names a
   stale/missing holding or watchlist name and you want its valuation/thesis updated
   today, refresh that name selectively through the existing pipeline, then replay
   the briefing:

   ```bash
   uv run invest analyze TICKER --refresh-tickers TICKER --research-depth quick \
     --budget 0 --report .cache/reports/research/TICKER.md \
     --output .cache/reports/research/TICKER.json
   uv run invest briefing --offline --changes-only
   ```

   This is intentionally selective; do not re-run the full portfolio pipeline every
   morning.

4. **News and events are refreshed automatically.** `portfolio analyze` triggers the
   news and events pipelines for research-eligible holdings by default; use
   `--no-news` and/or `--no-events` to skip them. For an ad-hoc single ticker:

   ```bash
   uv run invest news TICKER --live --depth standard --format markdown \
     --output .cache/reports/research/TICKER_news.md
   uv run invest events TICKER --live --format markdown \
     --output .cache/reports/research/TICKER_events.md
   ```

   Review the detected events and applicability before treating a headline as an
   established company fact.

5. **After market close (optional).**

   ```bash
   uv run invest briefing --refresh --session close
   ```

6. **If you are busy:** at minimum run `uv run invest briefing --refresh` in the
   morning and read the executive section. Do deeper research on a weekly cadence.

### Weekly routine (30–60 minutes)

```bash
# 1. Longer-window comparison
uv run invest briefing --offline --since 7d --format markdown \
  --output .cache/reports/briefing/weekly_$(date +%F).md

# 2. Portfolio risk, thesis and guidance review on the latest snapshot
uv run invest portfolio risk-report --latest --format json \
  --report .cache/reports/portfolio/risk_weekly.json
uv run invest portfolio red-flags --latest --offline --format markdown \
  --report .cache/reports/portfolio/redflags_weekly.md
uv run invest portfolio thesis-changes --latest --offline --format markdown \
  --report .cache/reports/portfolio/thesis_weekly.md
uv run invest portfolio guidance-history --latest --offline --format markdown \
  --report .cache/reports/portfolio/guidance_weekly.md

# 3. Refresh research for the highest-value priorities or watchlist names
uv run invest analyze TICKER --refresh-tickers TICKER --research-depth quick \
  --budget 0 --report .cache/reports/research/TICKER.md \
  --output .cache/reports/research/TICKER.json
```

Review the watchlist, preserve/update investor-authored theses, and archive private
reports locally. Do not commit private outputs or watchlists.

### Monthly and periodic routine (after results seasons or when decisions matter)

For full analytical depth, use the existing integrated portfolio and decision tools
rather than expecting the daily briefing to re-run everything:

```bash
# Preview the research/analysis plan and scope
uv run invest portfolio analyze --latest --offline --plan-only --format json

# Refresh stale/missing research, news/events and the integrated analysis
# (--no-news / --no-events skip the automatic news/events pipelines)
uv run invest portfolio analyze --latest --refresh-missing \
  --research-depth standard --budget 0 --format markdown \
  --report .cache/reports/portfolio/analysis_monthly.md

# Read-only decision support and rebalancing simulation (never submits orders)
uv run invest portfolio decision-report --latest --offline --format markdown \
  --report .cache/reports/portfolio/decisions_monthly.md
uv run invest portfolio rebalance --latest --offline --what-if \
  --format markdown --report .cache/reports/portfolio/rebalance_monthly.md

# Refresh the briefing after the research update
uv run invest briefing --offline --since 30d
```

Use `--no-ai` (or `--budget 0`) to disable paid AI; AI is enabled by default within
`--budget` when online. Check `uv run invest ai estimate TICKER` / `invest ai usage`
before raising the cap. Provider requests and AI spending are separate; `--offline`
forbids both.

For a results-season or full refresher of all holdings, preview first and then use
`--refresh-all` with a deliberate provider/AI budget:

```bash
uv run invest portfolio analyze --latest --refresh-all \
  --research-depth standard --budget 0 --plan-only
```

Then review `decision-report`, `optimize` / `rebalance --what-if`,
`allocation-report` and `allocation-stress` when you are considering portfolio
changes. These tools may withhold conclusions when research/accounting is
insufficient; that is a finding, not a default "do nothing" recommendation.


### Minimum viable routine

- **Daily:** `uv run invest briefing --refresh` → read `latest_executive.md` or the interactive `latest_executive.html` (auto-opened, `--no-open` to suppress); investigate only flagged priorities.
- **Weekly:** `uv run invest briefing --offline --since 7d` → review risk/thesis/red-flag reports → selectively refresh research for the few names that matter.
- **Monthly / results season:** `invest portfolio analyze --latest --refresh-missing` (automatic news/events included; preview with `--plan-only`) → `decision-report` / `rebalance --what-if` → rerun briefing.
- **Always:** no orders are submitted; stale or missing evidence is disclosed; decision support with insufficient research is withheld, not treated as a default no-change recommendation.

### Housekeeping and privacy

```bash
uv run invest providers status
uv run invest ai usage --period month --by role
```

- Keep `.cache/` (caches, state, reports) private and out of Git. Never delete the
  briefing state or shared evidence caches during normal operation; use a fresh
  scoped path for experiments.
- The daily terminal/executive briefing is sanitized (no absolute portfolio
  amounts, quantities or account ids). Detailed private reports contain full figures.
- Failed, dry-run, plan-only, historical and partial briefing runs do not advance
  the authoritative baseline. Authoritative briefing state is scoped to the
  portfolio source/brokers/currency; changing scope establishes a new baseline.
- Boundaries worth remembering: a market price decline is not evidence of thesis
  failure; a cheap valuation is not automatically an opportunity; a withheld
  decision is not proof that the current portfolio is optimal; a discovery headline
  is not an established fact.

## Research a company

For live acquisition, copy [`.env.example`](.env.example) to `.env` if you do not already have one. Set `SEC_USER_AGENT_CONTACT` before SEC requests. Check provider configuration and estimate AI usage before starting a live run.

```bash
uv run invest providers status
uv run invest ai estimate NFLX --research-depth deep
```

The following example permits up to **€1 of additional AI usage** with a configured API key. Data providers have separate quotas and entitlements. Use `--offline` to prevent network access when replaying a populated cache.

```bash
uv run invest analyze NFLX --research-depth deep --budget 1
```

By default `analyze` writes the report in three formats under `.cache/reports/research/`
(`<ticker>.md`, `<ticker>.html` and `<ticker>.json`) and prints clickable `file://` links
to each generated file instead of dumping the full report to the terminal. Open the HTML
or Markdown file for the investment case, counterarguments and limitations. Use the JSON
to inspect evidence IDs, forecast paths, source dates, calculations and publication
decisions. Check run errors and coverage first: a provider failure can leave a comparison
with no completed company rows.

Override individual destinations with `--report PATH` (Markdown), `--html PATH` (HTML)
and `--output PATH` (JSON), or set the default directory with `--report-dir DIR`
(or `INVEST_REPORT_DIR`). `--format json` still prints the structured JSON to stdout for
machine consumers while also writing the files.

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

For configured brokers, `portfolio refresh` retrieves account data and updates local snapshots. IBKR Gateway requires an authenticated session. Import or sync the portfolio once, then verify accounting:

```bash
uv run invest portfolio refresh
uv run invest portfolio nav-bridge --latest
uv run invest portfolio readiness --latest
```

**First run (initial research and news/events coverage):**

```bash
# Preview scope/cost first if desired: add --plan-only (no acquisition or AI)
mkdir -p .cache/rebuild/portfolio
uv run invest portfolio analyze --latest --refresh-all \
  --research-depth standard --budget 3 --format markdown \
  --report .cache/rebuild/portfolio/analysis.md
```

**Subsequent days or weeks (incremental):**

```bash
uv run invest portfolio analyze --latest --refresh-missing \
  --research-depth standard --budget 3 --format markdown \
  --report .cache/rebuild/portfolio/analysis.md
```

Both online runs trigger the news and events pipelines automatically for
research-eligible holdings; add `--no-news` and/or `--no-events` to skip them. For a
cache-only replay with a prepared market-data file:

```bash
uv run invest portfolio analyze --latest --offline \
  --market-data .cache/reports/market_data.json --format markdown \
  --report .cache/rebuild/portfolio/analysis.md
```

The run also writes `analysis.html` next to the Markdown report as a standalone
interactive version with sortable tables, section filters and collapsible sections.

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
  `latest_executive.md`, interactive `latest_executive.html`, dated `briefings/<date>/...`,
  state under `state/`). The CLI prints the HTML path and attempts to open it in the browser
  (`--no-open`/`INVEST_NO_BROWSER` suppress); the interactive page is self-contained and works
  offline from `file://`. Terminal and default executive output never print absolute portfolio
  amounts, quantities or account ids.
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
| [Equibles REST API](https://equibles.com) (optional; Free or Plus tier) | Structured financial-fact enrichment, segment/geography and KPI observations, guidance/transcript evidence, dividends/buybacks/splits, insider and risk disclosures, and post-freeze analyst-estimate comparison |

International coverage varies by issuer. Some report locations require manual verification. Historical analysis is limited by the publication dates and vintages available for each input. See [data sources and entitlements](docs/data_sources.md).

AI can propose research questions, interpret excerpts and challenge forecasts. Deterministic code checks citations, validates numerical inputs and performs the financial calculations. A supported citation still leaves room for a mistaken economic interpretation.

- Configure only the providers you need. `OPENAI_API_KEY` enables paid AI research. `EQUIBLES_API_KEY` enables optional Equibles enrichment (Free tier: 100 requests/day shared with MCP; Plus: 10,000 requests/day; automated local budget default 8,000/day via `INVEST_EQUIBLES_DAILY_BUDGET`). Inspect usage with `uv run invest ai usage --period month --by role` and `uv run invest providers status`.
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
