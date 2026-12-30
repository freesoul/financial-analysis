# Data sources, entitlements and caching

The engine treats providers as replaceable evidence sources behind explicit clients. Source rights,
entitlement and acquisition outcome are recorded per observation.

## Source catalogue

| Domain | Sources | Notes |
|---|---|---|
| Company filings (primary) | SEC EDGAR submissions/filings, Inline XBRL, company facts; issuer-hosted ESEF/UK Inline XBRL annual reports; earnings releases/exhibits | Primary evidence; period/accession/scope and publication date checked. Free. |
| Regulatory/geopolitical | Federal Register API, official regulator/government releases | Used for rules/sanctions/export controls; legal applicability to a company still needs product/geography evidence. |
| Macro and commodities | FRED/ALFRED (vintages), EIA | Point-in-time release vintages; frequency-aware freshness. FRED key optional for basic access; EIA needs `EIA_API_KEY`. |
| News discovery | Google News RSS, GDELT, Finnhub news, Federal Reserve/ECB/company feeds | Discovery-only unless a primary excerpt is acquired. Rate limits/outages recorded. |
| Market/reference | Recorded price/FX histories and profiles; OpenFIGI (`OPENFIGI_API_KEY`); provider fundamentals from FMP/EODHD/Marketstack/Alpha Vantage/Finnhub where configured | Entitlements differ by plan; unavailable providers degrade explicitly. |
| Structured enrichment | Equibles REST API (`EQUIBLES_API_KEY`, Free tier) | Filing-derived financial facts, segments/geography, operating KPIs, structured guidance, earnings-call transcripts, dividends/buybacks/splits, insider transactions, risk disclosures, analyst estimates and listing identity fallback. Complements, never replaces, authoritative filings. |
| International identity | EDINET (`EDINET_API_KEY`), OpenDART (`OPENDART_API_KEY`), ESEF/UK sources | Coverage depends on structured filing availability; PDF-only or exempt filers remain unsupported. |
| AI | OpenRouter (default) or OpenAI via `chat_json` client (`OPENROUTER_API_KEY` / `OPENAI_API_KEY`) | Advisory roles only, budgeted, cached, citation-grounded. No AI without explicit key/allowance. Provider/model/reasoning per task are configurable (see below); credentials never cross providers. |
| Brokers (read-only) | IBKR Flex/Web API, eToro API | Import snapshots only; no orders or mutations. See `broker_integration.md`. |

Configuration keys are documented in `.env.example`. Never commit real credentials, broker exports,
account identifiers or private portfolio reports.

AI provider defaults are OpenRouter + `meta/muse-ember-1.1` (OpenAI defaults to `gpt-6.1-terra`).
`INVEST_AI_PROVIDER` (`openai`|`openrouter`), `INVEST_AI_MODEL`, and `INVEST_AI_REASONING_EFFORT`
(`none|minimal|low|medium|high|xhigh`) set the global baseline. `INVEST_AI_TASK_ROUTES` is an
optional JSON object mapping a task/role key to any of `provider`, `model`, `reasoning_effort`,
for example `{"classification_analyst": {"provider": "openai", "reasoning_effort": "high"}}`.
Matching is exact role, then role before `:`, then the base role with a trailing `_repair`
removed. A route switching provider without a model uses that provider's default model; invalid
route configuration fails closed. Dev replay/prompt capture pin the recorded OpenAI fixtures by
default regardless of ambient AI configuration, with `--provider`/`--model` overrides.

## Entitlements and known operational limits

- SEC and free search/news routes cover the large majority of listed equity issuers; paid tiers
  did not add material NAV coverage in prior evaluations and are deliberately optional.
- ESEF/UK structured coverage is incomplete: PDF-only issuers (e.g. Rheinmetall), F-6-only issuers
  (e.g. Hermès) and ambiguous cross-listings can be unsupported. Restricted/inaccessible assets
  (e.g. NOVATEK) are treated as restricted in the portfolio, not as missing research.
- FRED/EIA/GDELT/Finnhub/FMP free tiers have rate limits or missing fields; provider errors are
  isolated, cached separately and disclosed. Some macro/sector series can be stale or discontinued.
- Identity resolution distinguishes resolved/no-match/ambiguous/rate-limited/auth/entitlement/
  provider-outage/network/insufficient-evidence outcomes with separate caches and TTLs, so transient
  failures do not poison verified mappings.
- No external call is made in offline mode: `INVEST_OFFLINE=1` (or `--offline`) raises
  `OfflineViolation` on unexpected network access.

## Caching and privacy

- Persistent caches under `.cache/` hold HTTP responses, AI results, usage/quota ledgers, broker
  snapshots, financial packages and recorded prompts/responses. They are gitignored and must be
  preserved; tests use private cache directories per worker.
- Generated reports, acceptance outputs and temporary experiments belong under `.cache/` (for
  example `.cache/reports/`, `.cache/validation/`, `.cache/benchmarks/`). Do not delete shared
  caches to simulate cold starts; use a fresh scoped directory for cold-start experiments.
- Permanent recorded fixtures live under `fixtures/real/` (real evidence), `fixtures/synthetic/`
  (clearly synthetic), `tests/fixtures/` (minimal regression inputs) and `benchmarks/` (frozen
  labelled benchmarks). `tests/validation/` holds independent reconstruction utilities.
- Provider responses and AI usage ledgers are reused across sessions to avoid paying twice.
  `--refresh` and `--no-ai-cache` are explicit opt-outs; offline replays never mutate caches.
- Commands: `uv run invest providers status`, `uv run invest ai usage`, `scripts/dev.py
  ai-cache-check`, `scripts/dev.py timings`.


## Equibles REST API (Free and Plus tiers)

Base URL `https://api.equibles.com/v1`; authentication is `Authorization: Bearer <EQUIBLES_API_KEY>`.
The key is read through the existing `.env` loading path (`EQUIBLES_API_KEY`; placeholder in
`.env.example`) and is sent only in the request header; it is never written to URLs, cache metadata,
exceptions, diagnostics, evidence or reports. The Equibles Free tier advertises 100 REST requests
per day shared with MCP usage, and Plus advertises 10,000 requests/day, both resetting at 00:00 UTC.
Automated project activity defaults to a local budget of **8,000 requests/day**
(`INVEST_EQUIBLES_DAILY_BUDGET`, clamped to 0–10000), preserving roughly 2,000 requests for
interactive use. Provider `X-RateLimit-Remaining`/`X-RateLimit-Limit`/
`X-RateLimit-Reset` headers are persisted with the cross-process quota ledger and enforced before
the next request. The Equibles ledger defaults to `$INVEST_CACHE_DIR/http/quotas.json` (or
`.cache/invest/http/quotas.json`) so per-ticker analyze cache directories, CLI commands and parallel
workers share one account-wide counter; `INVEST_EQUIBLES_QUOTA_PATH` can override the path. A 429
daily exhaustion is distinguished from a parallel-request throttle; neither triggers automatic retry
storms. Requests are served through the shared `CachedHttpClient` cache, circuit breaker,
negative-cache and offline transport.

**Verified capability ledger (2026-12-27).** "Live verified" means a real Free-account HTTP 200 with
useful payload was observed during this milestone; documented endpoints not probed live are marked
deferred due to the shared daily quota being exhausted by account activity.

| Capability | Advertised | Documented REST route | Live verified | Free accessible | Production integration | Notes / limits |
|---|---|---|---|---|---|---|
| Company profile / identifiers | Yes | `GET /stocks/{ticker}` | Yes (ADBE, ASML, XETR:RHM) | Yes | Identity/profile metadata and fallback | `XETR:RHM` profile resolved; its financial facts returned 404 |
| Exchange listings / identity search | Yes | `GET /listings` | Yes (Hermès and Leonardo ISIN probes) | Likely | Financial acquisition identity fallback (`route=equibles`) with ISIN-country/exchange-aware selection | Prefers local ordinary listing over US/OTC candidate; explicit exchange/market/currency constraints supported; ambiguous or distinct-issuer results return None with candidates |
| Financial facts (all concepts) | Yes | `GET /stocks/{ticker}/financial-facts` | Yes (ADBE, KO, MCD, MELI, O, UNH, RACE, TSM, ASML) | Yes | Canonical actuals/history/claims before reconciliation | Derived from issuer filings (not independent of SEC/ESEF); stale concept aliases rejected for current actuals; package/inputs currency-context mismatches rejected rather than mixed |
| Financial statements by period | Yes | `GET /stocks/{ticker}/financial-statements/{income|balance|cashflow}` | Yes (MELI, MCD, RACE) | Yes | Gap-conditional standard/deep canonical fill before claim preparation | Fills only missing canonical metrics; point-in-time/currency guards; preferred stock explicit zero; lease duplicate-sum disclosed; conflicts retained; income/cashflow require verifiably annual period; partial coverage never inferred as zero |
| Revenue breakdown (segments/geography/products) | Yes | `GET /stocks/{ticker}/revenue-breakdown` | Yes | Yes | Inline dimensional `segment_financials` / `geography_revenue` | Same-period reconciliation required; material differences not used for SOTP |
| Operating KPIs | Yes | `GET /stocks/{ticker}/kpis` | Yes | Yes | Operating-history observations for independent forecast | Definitions/basis/units preserved; no hardcoded KPI list; fiscal-period derivation disclosed |
| Segments & KPIs paginated | Yes | `GET /stocks/{ticker}/segments-and-kpis` | Yes | Yes | Not primary route (revenue-breakdown + kpis are one-call equivalents) | Endpoint caps `limit` at 25; multi-page would consume extra quota |
| Structured guidance | Yes | `GET /stocks/{ticker}/guidance` | Yes | Yes | Existing promise ledger via guided evidence records | Requests up to 8 releases; preserves original/current/actual/verdict and scorecard; deduplicated by metric/period/basis; GAAP vs non-GAAP preserved |
| Non-GAAP reconciliation | Yes | `GET /stocks/{ticker}/non-gaap-bridge` | Yes (ADBE) | Yes | Standard/deep evidence and accounting-quality research | Adjustment totals, recurring labels across periods, arithmetic reconciliation checks; adjusted results never equated with GAAP cash economics |
| Earnings-call transcripts | Yes | `GET /stocks/{ticker}/investor-events` + `/earnings-calls/{fy}/{fq}/speakers` | Yes (ADBE) | Yes | Targeted `earnings_call_transcript_excerpt` evidence | Management testimony, not independently verified fact; compact excerpts only |
| Earnings briefs | Yes | `GET /stocks/{ticker}/earnings-briefs` | Yes | Yes | Deep-depth report context and labelled provider-summary evidence | Provider `tldr` text only, clearly not independent fact |
| Dividends | Yes | `GET /stocks/{ticker}/dividends` | Yes (KO, ADBE) | Yes | Dividend evidence plus existing distribution/expected-return inputs | Regular-cadence events feed DPS/yield classification when filing-derived DPS is absent; filing-derived interim/anchor values take precedence; specials unlabelled and never assumed recurrent |
| Stock splits | Yes | `GET /stocks/{ticker}/splits` | Yes (KO) | Yes | Existing `corporate_actions` input for distribution share adjustment | Respects `priceHistoryAdjusted` limitation |
| Buyback programs / ATM | Yes | `GET /stocks/{ticker}/buyback-programs`, `/atm-programs` | Yes (buybacks ADBE; ATM O) | Yes | Program authorization evidence, executed history merge and per-share economics | Authorizations distinguished from executed repurchases and ATM sales; cutoff filtering and remaining-capacity limitations preserved |
| Insider transactions | Yes | `GET /stocks/{ticker}/insider-transactions` | Yes | Yes | Existing governance scope / insider red-flag inputs | Rule 10b5-1 and non-open-market flags preserved; no misconduct inference |
| Insider ownership / executive compensation / votes | Yes | `/insider-ownership`, `/executive-compensation`, `/shareholder-votes` | Yes (ADBE ownership/comp/vote) | Yes | Standard/deep factual governance research and report context | Aggregates reported holdings, compensation years/award mix and vote outcomes; no moral verdict or misconduct inference; cutoff-filtered |
| Debt profile / covenants | Yes | `GET /stocks/{ticker}/debt-profile` | Yes (ADBE) | Yes | Deep-depth maturity/covenant/instrument evidence and report research | Coverage limits and processed filing dates preserved; partial coverage never reported as absence of debt or covenants |
| Customer concentration | Yes | `GET /stocks/{ticker}/customer-concentration` | Yes | Yes | Existing red-flag business scope for revenue-basis top-customer share | Receivables basis kept separate; missing disclosure remains unknown |
| Going-concern disclosure | Yes | `GET /stocks/{ticker}/going-concern` | Yes | Yes | Filing-excerpt evidence; no new score | Absence is not treated as a clean opinion |
| Analyst estimates / revisions | Yes | `GET /stocks/{ticker}/analyst-estimates` | Yes (ADBE full page) | Yes | Post-freeze revenue and compatible EPS consensus comparison | Point-in-time capture metadata, basis/staleness/range/analyst count preserved; never enters independent forecast |
| Valuation multiples / peer comparisons | Yes | `GET /stocks/{ticker}/valuation-multiples` | Yes (MELI/ADBE) | Yes | Post-freeze comparison context only | EV definition/claims preserved, unknown statuses never zero; industry context shown with bases/dates; not a scoring or forecast input |
| IR news | Yes | `GET /stocks/{ticker}/ir-news` | Yes (ADBE) | Yes | Standard/deep compact issuer-news research context | Cutoff-filtered, document-deduplicated; labelled issuer/press context that may duplicate other evidence |
| Prices / screening / ETF holdings | Yes | `/prices`, `/screener`, `/etf` routes | Documented only | Varies | Not integrated (conditional experiment) | Existing market-data routes retained; no client routes guessed without verified parameters |

**Rights and usage.** Equibles terms permit private/personal research and using the data with an AI
assistant for the user's own analysis; display or redistribution requires Equibles Pro or written
permission. Raw responses are stored only in gitignored `.cache/` directories and are not committed;
derived evidence preserves Equibles attribution and source locators. No private holdings, positions,
broker identifiers or personal preferences are sent to Equibles; queries use public tickers,
issuers and identifier searches only.

**Source independence and deduplication.** Equibles financial facts are extracted from issuer
filings. For SEC/ESEF issuers they are not an independent corroboration of the same filing already
used by the engine; the merge result records `source_independence=issuer_filing_extraction_not_independent_of_issuer_filings`
and preserves existing authoritative values on disagreement. Existing reconciled SEC segment groups
are not replaced by Equibles groups. Equibles guidance/transcript evidence is deduplicated through
existing evidence IDs and the promise-ledger commitment key (metric, period, basis). Transcripts
and management commentary remain testimony, not verified fact.

**Freshness policy.** Company identity/listings 30 days; financial facts/statements/segments/KPIs/
dividends/splits/buybacks/ATM/non-GAAP/risk/debt profile/earnings briefs/compensation 7 days;
guidance/insider transactions/insider ownership/estimates/valuation multiples/IR news/events 1 day;
transcripts and shareholder votes 30 days. Historical facts remain reusable with restatement
selection by latest filing date; point-in-time filtering requires both period end and
filing/capture/publication date at or before the analytical cutoff.
