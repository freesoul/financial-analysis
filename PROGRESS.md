# Progress

Last updated: 2026-12-22

## Status

- Milestone 0: complete and re-verified.
- Milestone 1: complete.
- Milestone 2: complete.
- Milestone 3: complete.
- Milestone 3.1: complete (analytical coverage improvement).
- Milestone 4: complete (live OpenAI integration tested); focused quality review completed before Milestone 5 with material fixes below.
- Milestone 5: complete (recursive drivers, shared economic factors, graph compilation, transmission, cache invalidation and CLI; live AI dependency run recorded).
- Milestone 5.1: complete (autonomous evidence acquisition, deterministic quantitative estimation hierarchy A–F, empirical safeguards, shared numerical scenarios, real XOM/Delta/TSMC/Ferrari/Salesforce validation and reporting).
- Milestone 6.0 preliminary validation: complete (Ferrari dimensional/spare-parts correction, metric tax-basis taxonomy/consistency guards, empirical range/scope/extrapolation propagation, cold-cache unseen-company research test).
- Test suite: 185 tests pass.
- Static checks: `ruff check .`, `ruff format --check .` and `pylint src tests` pass cleanly; tooling is configured in `pyproject.toml`.
- Milestone 3 fixtures use recorded real public macro, Cboe volatility, Federal Register event and EODHD sector snapshots; uncertainty and missingness are explicit.
- Cost incurred: no new subscriptions. Milestone 5 live AI dependency run cost estimated $0.06215 / €0.058046 (4 calls, 20,200 input + 8,390 output tokens; budget cap €0.50); Milestone 5.1 development totaled 21 successful live AI calls (+1 timed-out attempt, zero captured tokens), 162,392 input + 40,348 output tokens, estimated $0.364132 / €0.340088 against the €3.00 Milestone 5.1 testing budget (remaining ≈ €2.66). Snapshot recorded run: 10 calls, 67,251 input + 18,002 output, $0.157261 / €0.146876. Earlier M4 live AI run remains recorded in its historical report.

## API credential limitation reported before proceeding

- `EDINET_API_KEY` and `OPENDART_API_KEY` are still placeholders in `.env`. Japan EDINET and Korea OpenDART routes were therefore not used.
- Milestone 2 completed the Asian local filing requirement through the public Taiwan MOPS/TWSE route (no API key, no subscription), and the European route through Ferrari N.V. ESEF xBRL-JSON (public filing index, no key).
- `ALPHA_VANTAGE_API_KEY` remains limited to the non-premium tier (`OVERVIEW` refused as premium). No Alpha Vantage upgrade is needed because EODHD/FMP/Marketstack provide required profile/price fields.
- No new API key or subscription is required for milestone 2.

## Milestone 0 acceptance

Verified by tests and CLI:

- FCFF valuation reproduces terminal value 1,648, enterprise value 1,552.293578 and €6.761468 per share.
- 5-point duty on 1,000 customs value with 60% recovery and 25% tax relief gives 15 after tax per year, €0.068807 per share for one year and €0.189847 for three years, with no terminal haircut.
- Two listings of one issuer, dated revision with two evidence versions, shared-input update affecting both companies, isolated recovery override, earlier-cutoff exclusion and zero external calls on unchanged rerun work.
- Same-period cycles, inconsistent units and WACC less than or equal to growth are rejected.
- CLI text/JSON reports and frozen-evidence replay work.

## Milestone 1 acceptance

Verified:

- Pilot scorecard: 12 global issuers × 8 fields = 96 rows with provider, status, cost, delay, legal use, fallback and limitation; 36 gaps visible.
- Real providers recorded in `fixtures/real/provider_responses/`: SEC EDGAR, GLEIF, OpenFIGI, Marketstack, Finnhub, FMP, EODHD and ECB.
- Identity registry derived from real provider responses with LEI, CIK, ISIN, FIGI, MIC, currency, venues, ticker history and corporate actions. Unverified voting rights are explicit; unverified listing dates are null.
- TSMC ADR ratio 5:1 from real 20-F cover text; multi-currency lots use real EOD prices and real FX.
- Meta FB→META from real SEC 8-K; Twitter delisting from SEC 25-NSE/15-12G; Apple split from SEC 8-K Exhibit 99.1.
- Microsoft FY2026 10-K point-in-time facts, balance reconciliation and machine replay verified.

## Milestone 2 acceptance

Acceptance gate: verify interim and annual documents, an Asian and a European local filing, translated evidence, units and a corrected release; run the initial cash-flow model and checks on a real issuer.

Verified with recorded real filing snapshots under `fixtures/real/statements/`:

- **Annual and interim documents**: Microsoft FY2026 10-K (`0001193125-26-323660`, accepted 2026-07-29T20:08:01Z) and Q1 FY2027 10-Q (`0001193125-26-436133`, accepted 2026-10-28T20:07:39Z). Annual revenue 331,839 USD_m, net income 133,749; interim revenue 92,279, net income 36,629; both balance-sheet identities passed with zero difference.
- **European local filing**: Ferrari N.V. 2025 ESEF xBRL-JSON (`filings.xbrl.org`, LEI 549300RIVY5EX8RCON76). Revenue 7,145.768 EUR_m, profit 1,599.516, assets 9,628.352, equity 3,914.742, EquityAndLiabilities 9,628.352 (reconciled difference 0.0), derived liabilities 5,713.610, operating cash flow 2,349.306 and capex 485.210; FY2024 comparative revenue 6,676.668. Original report XHTML URL and response digest recorded.
- **Asian local filing**: TSMC Taiwan MOPS real inline XBRL annual 2025Q4 and interim 2026Q2. Units explicitly read as 新臺幣仟元 / NT$ thousands (scale=3); normalized to TWD_m. Annual revenue 3,809,054.272, assets 7,933,023.878, liabilities 2,472,228.595, equity 5,460,795.283; interim Q2 revenue 1,270,380.250 (standalone quarter), operating cash flow 1,482,341.242 (year-to-date 2026-01-01..2026-06-30). Both balance identities passed with zero difference.
- **Translated evidence**: real Chinese labels preserved next to issuer's official English bilingual labels (e.g. 營業收入合計 → Total operating revenue) with `verified_issuer_bilingual` status and source locators. An unresolved critical translation raises `TranslationError` and blocks calculation (tested).
- **Units**: explicit normalization for USD_m (SEC raw USD / 1e6), EUR_m (ESEF xBRL-JSON EUR / 1e6) and TWD_m (MOPS raw thousand × 1e3 / 1e6); normalization check passed.
- **Corrected release**: real TSMC 6-K (2025-07-17) and 6-K/A (2025-07-21). Earlier cutoff sees `to increase by close to 30%`; later cutoff sees `to increase by around 30%`; corrected claim supersedes the earlier claim version and superseded version remains in history. Original presentation page 9 is an image; original wording is quoted verbatim in the real 6-K/A cover description.
- **Initial real-issuer cash-flow model**: Microsoft FY2026 actual bridge: cash tax rate 12.77% (cash taxes / pretax income), NOPAT 135,414.89, D&A 44,403, capex 115,948, NWC increase 4,895; FCFF from drivers 58,974.89 vs OCF-based FCFF 60,317.31 (difference -1,342.42, 2.2%, within 5% tolerance; passed). Base/bear/bull per-share values USD 155.60 / 87.30 / 220.50; EV 1,123,145.93 USD_m base; terminal value share 84.7% (high dependence explicitly reported); 9-point WACC/terminal-growth sensitivity table; market reference EODHD close 458.76 USD on 2026-12-21 shown but not used in intrinsic value. All 16 checks passed.
- **Replay**: all statements fixtures digests verified; replay reproduces report and fingerprint with zero external calls; tampered digest rejected.

## Infrastructure review (completed before Milestone 3)

Centralized in `src/invest/data/http.py`, `policies.py` and `errors.py`; verified by 14 tests in `tests/test_http_resilience.py`:

- Provider-specific policies (`ProviderPolicy`) for rate limits, quotas, concurrency, timeouts, retries, caching, circuit breakers and cost note/policy note.
- Per-provider min-interval and per-minute sliding-window rate limiting.
- Persistent daily and monthly quota counters with day/month reset and pre-call reservation; retries consume quota and cannot exceed it.
- Per-provider concurrency semaphores.
- Bounded retry loop with exponential backoff, jitter, Retry-After parsing/capping, max-retry cap and no retry for auth/missing/400 responses.
- Configurable connect and read timeouts using `http.client` transport (`RequestTimeouts`).
- Concurrent identical request single-flight with shared result/exception and dedup metrics.
- Persistent cache with provider freshness TTL and stale-retention window; explicit `stale`/`stale_reason` flags on graceful degradation.
- Negative caching with failure-specific TTLs for missing/auth/transient/quota responses and cached 404/auth behavior.
- Circuit breaker closed/open/half-open with cooldown, failure threshold and stale fallback when open.
- Monitoring snapshot with requests, external calls, retries, cache hits (fresh/stale/negative), deduplicated requests, stale served, latency, errors by type, quota/circuit rejections and estimated cost per provider.
- Classified exceptions: `TransientProviderError`, `ResponseTimeoutError`, `MissingDataError`, `AuthenticationError`, `QuotaExhaustedError`, `CircuitOpenError`.
- Provider host resolution maps SEC, GLEIF, OpenFIGI, Marketstack, Finnhub, FMP, EODHD, ECB, MOPS, ESEF and public macro/event hosts to policies.
- Daily metrics persist under `<cache>/http/metrics.json`; quota counters persist under `<cache>/http/quotas.json`.
- Diagnostic CLI `invest providers status` renders per-provider status (Healthy/Degraded/Missing key/Unconfigured), requests today, cache-hit ratio, errors, quota-exhaustion state and notes; supports text Markdown table and JSON.

## ESEF timeout investigation

- `filings.xbrl.org` HTTPS timed out on both resolved IPs (46.235.225.189 and 93.93.129.174); HTTP redirects to unreachable HTTPS. Filing/validation pages returned HTTP 403 via the fetch backend; static index access also failed.
- Recovered publication date `2026-03-04` for the Ferrari 2025 ESEF filing from a secondary public mirror (`etf.market/company/ferrari/`, which reports AFR filed 4 Mar 2026). Marked `secondary_public_reference` in fixture metadata.
- Validation messages/counts could not be recovered. Fixture records `validation_messages_status: unavailable`, null counts and exact attempted URLs/reasons; no warning messages were fabricated.
- ESEF parser now uses recovered publication date as availability time and exposes validation status/counts and recovery attempts in the report.

## Numeric restatement test

- Added `NumericRestatementTests` with three numeric claim versions (100.0 → restated 95.0 → corrected 96.0), point-in-time selection at each cutoff, supersedes chain and full history preservation.

## Milestone 3 acceptance

Acceptance gate: publish dated economic, volatility, event-duration and sector outputs with uncertainty, kept separate from company calculations.

Verified from recorded real snapshots under `fixtures/real/conditions/`:

- **Macro conditions**: ECB deposit facility rate 2.5% on 2026-12-22 (hold); ECB HICP 1.9% for 2025-12 flagged stale (386 days); US Treasury 2Y 4.86%, 10Y 5.02%, slope +0.16pp on 2026-12-21 (normal curve); World Bank 2025: US growth 2.16%/inflation 2.95%/unemployment 4.20%, Euro area 1.23%/2.47%/6.28%, China 4.96%/0.06%/4.62%. Four dated shared scenario path IDs (`GLOBAL_BASELINE`, `GLOBAL_CONTRACTION`, `GLOBAL_INFLATION_SHOCK`, `GLOBAL_STRONGER_GROWTH`) include changed input, exposure/timing, uncertainty and falsifiers.
- **Volatility**: Cboe VIX 17.0 on 2026-12-21, 1d -0.39, 5d -7.61, 3y percentile 55.0%, stress band normal; SPX 20d realized volatility 26.38%, VIX-minus-realized -9.38, SPX drawdown -6.01%; 90% statistical 20d VIX band 13.00–21.00; VIX no-volume note and missing VX futures/options/regional/credit/breadth components flagged.
- **Event duration**: Federal Register documents 2025-05930 (2025-04-03), 2025-07833 (2025-05-02), 2025-18015 (2025-09-17) for US Section 232 automobile tariffs; event age 20.6 months; unweighted resolution branches at 24/30/36 months give expected 30.0 months, median 30.0, range 24–36, conditional remaining 9.4 months, forward survival 2/3 after 6m and 1/3 after 12m; labelled unweighted scenarios, not calibrated probabilities; revision rule and falsifiers published. Hand-checked model test reproduces 4.3 months/70%/20% and conditional 5/7, 2/7.
- **Sector conditions**: 11 US sector ETF proxies plus SPY; benchmark returns 1m 2.51%, 3m -5.11%, 6m 0.29%, 12m 8.00%, drawdown -5.80%; breadth above 200d 63.6%; median relative 6m 2.45%, IQR 11.55%; operating-proxy missing share 63.6% with per-sector reasons. Verified proxies: XLK recovery_candidate (TSMC Q2 2026 revenue +36.0% YoY), XLY expansion (Ferrari FY2025 revenue +7.0%), XLF expansion (US slope +0.16pp), XLE valuation_review (USO 3m -4.3%), others explicitly price-only/missing operating evidence. Statistical 80% 3m return bands and proxy limitations shown.
- **Uncertainty and separation**: statistical bands and unweighted scenarios carry basis labels; conditions report states it does not alter company intrinsic valuations; four condition checks passed; replay verifies all input digests with zero external calls.

## Milestone 3.1 analytical coverage improvement

- **Macro coverage**: integrated FRED/ALFRED client (`FRED_API_KEY` configured) with real recorded series for headline/core CPI and PCE inflation, payrolls, unemployment, initial claims, job openings, hours, industrial production, real/nominal PCE, retail sales, consumer sentiment, real disposable income, 10Y-2Y and 10Y-3M curves, TIPS real yield, HY/IG/Baa credit spreads, C&I lending standards, NFCI, St. Louis financial stress, Fed balance sheet, reverse repo, Sahm rule, NBER indicator and CFNAI.
- **HICP freshness fix**: primary ECB HICP is stale (2025-12, 356 days old) and is flagged; selection selects fresh FRED Euro area HICP index YoY fallback (3.63% for 2026-11) with `primary_stale_fallback_fresh` status. If both sources are stale the selection says so instead of silently using stale data.
- **Separate risk assessments**: current recession, 6m and 12m forward recession risk, market correction/crash risk and financial-system stress are separate explainable panels. Each exposes signals, readings, rules, triggered flags and historical percentiles; no numeric probabilities are published (`probability_published: false`, calibration status explicit). Bands are currently: current recession moderate, 6m elevated, 12m elevated, correction elevated, crash moderate, financial stress high.
- **Volatility/history expansion**: full Cboe VIX/SPX history (9,307 sessions from 1990) replaces the 1,000-row sample; VIX 3y percentile and drawdown/realized-vol percentiles use sufficient samples. Added real Cboe VX front/second standard monthly futures (contango, settle 19.2039/20.0461, volume 2.22× 60-session median) and 60-session VIX options daily activity (latest report 2026-12-21, call 616,910 / put 211,395 volume; OI call 6,168,856 / put 2,729,520; put/call volume 0.34; effective OI date 2026-12-18). 60-session samples are marked insufficient for long-history percentiles; expiry breakdown is explicitly unavailable.
- **Sector cycles**: all 11 US sector proxies now have at least two operating indicators from FRED/ALFRED plus real TSMC/Ferrari filing proxies for tech/discretionary. Market price returns (USD proxy and EUR-converted) are separate from operating-cycle classification and valuation status. Classifications cover contraction/stabilization/recovery/expansion/insufficient evidence plus mixed; XLU contraction, XLB/XLI/XLK expansion, XLC/XLP/XLRE/XLV/XLY stabilization, XLE/XLF mixed. Each sector has opportunities, risks, uncertainty and invalidation conditions; price action alone cannot trigger recovery.
- **Regional coverage**: independent US, Europe and Asia panels and market-risk proxies; Europe uses ECB/FRED/World Bank; Asia uses China World Bank/CPI plus regional ETF proxies with Japan macro gap explicit; no US readings are applied universally.
- **Point-in-time validation**: real ALFRED PAYEMS vintage checks reproduce revisions 159044 → 159128 → 159071 at three cutoffs, hide the observation before first publication, and market-close filtering hides 2026-12-21 closes before 2026-12-22 00:00 UTC.
- **Shared condition invalidation**: dependency-cache demonstration updates US HY OAS and invalidates only `us_recession_panel` and `sector_financials_panel`, leaving `europe_macro_panel` valid; structured condition IDs/risk bands/sector inputs are emitted for downstream company and portfolio use.

## Milestone 4 Company Intelligence

- **Preconditions addressed**: current-only FRED snapshot observations now return `not_point_in_time_current_snapshot` before their last-update timestamp (ALFRED vintages required for historical macro); sector indicators carry explicit economic relevance, geography, reliability and limitations; sector and regional outputs separate instrument currency conversion from underlying geographic exposure.
- **Generic evidence workflow**: works for unseen issuers from fixture evidence without ticker-specific branches; every deterministic claim carries evidence IDs, category labels fact/estimate/assumption/hypothesis/unknown and calculations remain deterministic.
- **Business, segments and competition**: Ferrari classified as luxury automotive/manufacturer (84.0% cars & spare parts, 11.5% sponsorship/brand, 4.5% other; 2025 revenue €7,145.768m) and Salesforce as subscription enterprise cloud software (94.9% subscription/support, 5.1% professional services; FY2026 revenue $41,525m; geography Americas 65%, Europe 25%, Asia Pacific 10%).
- **Financials, management, guidance and red flags**: deterministic metrics computed from real ESEF/SEC facts; management/capital-allocation evidence; guidance ranges extracted (Ferrari FY2026 revenue ~€7.50bn/39.0% EBITDA margin; Salesforce FY27 revenue $45.8-46.2bn) and realized TSM guidance accuracy hit (actual FY2025 revenue growth 31.6% vs ~30% corrected guidance); red flags cover cash conversion, leverage, capex intensity, restructuring and segment concentration with unknown checks where evidence missing.
- **Peer discovery test case**: Ferrari subject excluded; generic business-tag scoring over candidate descriptions yields luxury basket Hermès and automotive basket Toyota, rejects VICI/ASML/Microsoft with reasons; financial sample is explicitly weak (no verified peer metrics) so individual differences are emphasized.
- **News/conditions**: issuer developments from real filings/releases; third-party news feed gap explicit; shared macro/sector/risk/event conditions integrated per company region and sector, with condition IDs/driver hypotheses emitted for Milestone 5/6.
- **AI integration**: model `gpt-6.1-terra` (no pre-GPT-6 models) with 7 research roles per company, strict system guard treating evidence as untrusted data, JSON structured responses, citation validator rejecting invented/empty material citations, one repair attempt, budget reserve guard and actual token/cost logging. Live controlled testing succeeded: final run 14/14 calls, 62,225 input + 11,339 output = 73,564 tokens, estimated cost $0.11892 / €0.11107 (plus earlier development retry/setup runs total estimated ~€0.161); final live report saved at `fixtures/real/company_intelligence/live_ai_report.json`. No subscriptions purchased.
- **Tests/linters**: 123 tests pass, ruff and pylint 10/10; tests cover contrasting business models/geographies, Ferrari peers, unseen Salesforce, red flags, guidance accuracy, citation rejection, prompt-injection guard, budget/auth handling, replay/tamper and preconditions.

## Milestone 4 focused quality review (before Milestone 5)

Reviewed the generated Ferrari and Salesforce company intelligence reports and the live report fixture for analytical usefulness. Material issues addressed:

- **Segments and coverage**: segment basis is now explicit (Ferrari product revenue categories, not reportable operating segments; Salesforce service-offering categories with one operating segment). Coverage records reconciliation ratio, missing segment profitability/assets/capex/customer concentration, absent segment guidance and explicit geographic-value gaps (Ferrari excerpt gives only regional year-over-year changes). Salesforce gross profit/margin by revenue category is derived from filed cost-of-revenue and labelled estimate; Ferrari remains `unknown` rather than inferred.
- **Independent peer discovery**: added a broad independent discovery catalog (`fixtures/real/company_intelligence/discovery_universe.json`, real Wikipedia summaries for Porsche, Mercedes-Benz, Moncler, Richemont, Oracle, SAP, ServiceNow and Adobe with source/digest/CC BY-SA attribution) separate from the five-entry predefined candidate list. The pipeline scans the catalog generically and resolves AI-proposed names/tickers against the catalog and identity registry, recording rejected proposals and identity-verification status. Ferrari discovers Porsche, Moncler, Richemont and Mercedes outside the predefined list; Salesforce discovers Oracle/SAP/ServiceNow/Adobe. Catalog-only leads without verified registry identity are labelled unverified discovery leads; peer financial sample remains explicitly incomplete.
- **AI claim support**: validation now checks textual and numeric support against the text of cited evidence, including scale/unit normalization, derived arithmetic (sums, differences, ratios/percentages) and lexical overlap, not only evidence-ID existence. All M4 live claims pass; tests reject a valid-ID claim with unsupported numbers/topics and accept a derived-margin estimate. Source snapshot replay validates claim grounding too.
- **Analytical quality/specificity**: legal boilerplate (`other brands featured herein...`) no longer creates false `brand` tags or a spurious brand-pricing moat for Salesforce; tag matching uses phrase boundaries (no `car` inside `care`, no `gaming` creating `real_estate` for Microsoft). Deterministic driver hypotheses were replaced with evidence-grounded business drivers (price/volume/mix, FX, tariffs, cost reset, subscription retention) and unsupported claims are labelled hypotheses/unknowns.
- **Visible limitations**: company and report-level limitations explicitly keep missing independent third-party news, unavailable peer financial metrics, incomplete segment profitability/capex/customer coverage and advisory-only AI status visible.
- **Remaining M4 limitations**: news feed and verified peer financial metrics remain unintegrated; the historical M4 `live_ai_report.json` fixture predates the report-field changes (new runs use the corrected builder); catalog discovery leads require identity/financial verification before valuation use.

## Milestone 5 Recursive Drivers and Shared Economic Dependencies

- **Canonical shared factors and reuse**: `dependencies/factors.py` canonicalises `subject/metric/geography/grade/unit/currency/basis/time_bucket`, normalises common aliases, accepts new factor proposals outside any fixed taxonomy, rejects malformed/conflicting-unit identities, and stores append-only dated observations/forecasts/scenarios. Shared conditions integration registered 25 Milestone 3 factors (US/Europe macro, rates, credit, NFCI, Sahm, VIX, 11 sector proxies, Section 232 tariff event duration with range uncertainty) and the four shared scenario path IDs as qualitative scenario observations; company-specific sensitivities stay on edges.
- **Recursive AI discovery**: `dependencies/discovery.py` implements a priority-guided dependency researcher with configurable `max_depth`, `max_new_nodes`, `max_model_calls`, `max_cost_eur`, `max_edges_per_node`, common-cause materiality thresholds and branch limits. Every proposal requires valid evidence IDs whose actual text supports the mechanism; unsupported numeric coefficients are stripped (recorded in `coefficient_rejections`) and the dependency remains qualitative. New factor proposals are structurally validated/canonicalised; existing observed shared factors are reused without new calls; unresolved material dependencies and stop reasons (`depth_limit`, `call_budget_exhausted`, `cost_budget_exhausted`, `no_ai_or_snapshot_available`) are preserved rather than silently dropped.
- **Economic graph**: exploratory `ResearchGraph` accepts hypotheses and cycles; `GraphCompiler` filters validated edges, validates node/factor/effect/sensitivity units (exact custom units allowed, mismatches rejected), removes duplicates, resolves overlapping financial routes (all-in route replaces component route; hedge-offset/independent-invoice additive roles preserved), aggregates small exposures by shared cause before materiality pruning (never equating unknown/critical with immaterial), compiles a time-indexed DAG per scenario and horizon, represents feedback with explicit lags and rejects same-period cycles with `CycleError`.
- **Quantitative transmission**: simulation handles direction, low/base/high sensitivity ranges, affected share, hedge coverage/basis, pricing pass-through, lag/duration, nonlinear thresholds, confidence/contradictory evidence, qualitative dependencies and break-even gaps. Synthetic exact validation: Brent +$10/jet spread +$2 Q1 disruption gives oil producer +$15.0m operating profit, airline -$4.5m (fuel cost +$6.0m), distributor $0 in Q1 and -$3.0m at next reset; hedging only Brent basis gives airline -$5.25m; semiconductor wafer +$100 gives foundry +$60.0m and downstream customer -$40.0m; synthetic luxury FX/tariff gives -$53.825m operating profit (FX -$16.5m revenue, tariff +$40.625m cost); unseen regulated utility shows Q1 $0 (regulatory lag) and Q2 +$22.5m. Unknown grid-queue coefficient stays qualitative with required-sensitivity gap.
- **Cache/invalidation and replay**: `DependencyResultCache` tracks consumer dependency closure, appends factor versions, invalidates all transitive consumers on a shared factor update while preserving unrelated companies, and supports point-in-time replay by factor-version signature. Updating Brent invalidated oil producer, airline and distributor only; updating Milestone 3 US HY OAS invalidated the US panel but not Europe/luxury; replay returned the old version at the earlier cutoff and new version at the later cutoff.
- **Real AI-driven end-to-end discovery**: controlled live run on real Ferrari/Salesforce evidence with model `gpt-6.1-terra`, 4 calls, 20,200 input + 8,390 output = 28,590 tokens, estimated $0.06215 / €0.058046 (cap €0.50), produced 15 evidence-linked edges across 4 researched nodes (Ferrari 2 seeds; Salesforce seed + depth-1 recursive factor). Ferrari reused the existing shared `eur_usd_fx` canonical factor; new factors such as vehicle shipments/realized-price mix, cloud contracted fees, contract count/average fee and geographic reach were proposed and canonicalised. Real evidence did not support quantitative company coefficients, so all real company edges remain explicit qualitative dependencies with unresolved questions; no coefficients were invented. Recorded snapshot: `fixtures/real/dependencies/ai_snapshot.json`; recorded report: `fixtures/real/dependencies/live_ai_dependency_report.json`.
- **Live testing cost accounting**: final recorded run above. Earlier development attempts: (1) first live run with 1,600 completion-token cap made 6 calls / 14,938 input + 4,800 output, estimated $0.038938 / €0.036367, but returned empty content because the cap was consumed by reasoning (fixed with 4,000-token cap); (2) one diagnostic single call 3,202 input + 2,062 output, $0.013512 / €0.012620; (3) one timed-out attempt did not return a usage record, so its actual tokens/cost are not recoverable. Known estimated M5 live cost = ~$0.1146 / ~€0.1070 plus the uncaptured timed-out attempt. Total remains far below the configured €15 monthly AI allowance.
- **Validation matrix**: 13/13 report checks pass: shared factor reuse, independent company sensitivities, multi-level recursion, selective downstream invalidation, cycle detection (time-lagged compiles; same-period rejected), duplicate/overlap prevention, point-in-time historical replay, materiality pruning after shared-cause aggregation, insufficient-evidence handling, semiconductor opposite signs, luxury FX/tariff, unseen regulated-utility generic discovery, and real evidence-linked AI end-to-end. Synthetic fixture is explicitly labelled and separate (`fixtures/synthetic/dependencies/cases.json`).
- **CLI/outputs**: `invest drivers-case --company ... --format text|json|mermaid`, repeatable `--shock FACTOR=SPEC` (`+10`, `+10pct`, `+5pp` with `--shock-duration`), optional `--live-ai`, `--save-ai-snapshot`, budgets/limits, and `invest replay` for saved dependency reports with verified digests/frozen snapshot and zero external calls. Company views include graph slice, strongest exposures, unresolved risks, sources, shocks, break-even gaps and Mermaid flowchart. `structured_outputs_for_valuation_m6` emits versioned factor exposures/segments/scenarios without implementing the valuation framework.
- **Remaining Milestone 5 limitations**: exact numerical coefficients come from explicitly labelled synthetic fixtures (and unit-test assumptions), not real issuer evidence; real AI discovery is small-sample (4 calls) and qualitative due evidence limits; scenario-path compilation uses shared topology with qualitative scenario observations rather than calibrated scenario-specific quantitative overrides; shared-factor reuse across the two real companies was not observed because the live run proposed different company-specific demand factors (Ferrari reused the shared FX factor); research-discovery catalog leads still require identity/financial verification; no news/peer financial metrics; no full valuation engine yet.

## Milestone 5.1 Real-World Quantitative Dependency Research

- **Autonomous research**: implemented an allowlisted AI research planner (`research_planner`) and bounded `ResearchExecutor` covering SEC filings/financial statement notes (`sec_filing_search`), earnings press releases (`sec_earnings_release` via 8-K Item 2.02 exhibits), SEC XBRL company facts and comparable-peer facts (`sec_company_facts`), FRED/ALFRED commodity/FX/rate series (`fred_series`), public RSS news headlines/snippets for context only (`public_news_rss`) and reuse of Milestone 3 shared government/regulatory conditions (`shared_conditions`). Requests reject unknown routes/companies/peer IDs/non-allowlisted FRED IDs and enforce request/item/fetch budgets; every acquired record carries source URL, locator, available/retrieved timestamps, digest and rights, with API keys redacted.
- **What was actually acquired/reused**: initial documents were limited to the existing M4 excerpts for Ferrari (6) and Salesforce (6); XOM/DAL/TSMC started with no documents. AI plans requested 25 bounded source actions across the five companies. Implementation reused 65 previously acquired cached evidence records (42 cached HTTP hits) and AI-planned execution added 63 new evidence records (37 cached HTTP hits, 0 external network calls during recorded execution because SEC/FRED documents were already warm in the persistent cache). 27 unique public source URLs are recorded (SEC 10-K/20-F filings for XOM/DAL/UAL/TSMC/Ferrari/Salesforce; Delta/Salesforce 8-K earnings exhibits; SEC companyfacts; FRED `DCOILBRENTEU`, `DJFUELUSGULF`, `DEXUSEU`, `DEXTAUS`, `DTWEXBGS`, `DHHNGSP`; Ferrari tariff news RSS context; M3 Federal Register/macro conditions). Initial live acquisition during development fetched these public sources externally; the recorded execution demonstrates deterministic cache reuse.
- **Quantitative estimation hierarchy A–F**: AI proposes `estimation_method`, restricted formula, cited inputs, empirical specification or benchmark, and evidence IDs; `DeterministicEstimator` verifies every non-assumption input is present in cited evidence text (strict scale-aware grounding), evaluates only restricted AST arithmetic with named physical constants, rejects unknown constants/negative magnitudes/unsupported citations, recomputes low/base/high, and stores a full calculation audit. Methods: A directly disclosed sensitivity; B deterministic derivation from disclosed operating data; C empirical historical relationship; D comparable-company benchmark; E explicit assumption range anchored on evidence; F qualitative-only refusal with no coefficient. Method A/B/C/F are used in real validation; D is reported as a deterministic UAL-vs-Delta benchmark check; D/E are unit-tested with synthetic/benchmark cases.
- **Empirical safeguards**: deterministic quarterly regression for Brent→jet fuel uses vintage-constrained FRED data (`realtime_start=realtime_end=as_of`, sample `2015-06-30..2025-12-31`, n=43 quarterly observations), tests lag candidates `[0,1,2]` (lag 0 selected, beta 0.04027 USD/gal per USD/bbl → 1.691 USD/bbl per USD/bbl; t=10.07; R²=0.712), checks levels vs differences against spurious trend correlation, reports split-half stability (first half beta 0.0266, second 0.0367; relative instability 0.31), structural break at 2020 (pre n=19 beta 0.0230, post n=24 beta 0.0357), seasonality diagnostics, chronological 70/30 out-of-sample RMSE ratio 0.712 vs naive, and a data-driven nonlinear regime threshold at Brent level 67.862 (high-regime slope 0.04027 vs low 0.02589; multiplier 0.643) with explicit caveat. `causal_status` remains `not_established_by_statistics; used_for_scenario_calibration_only`; correlation is never auto-promoted to causal proof. Insufficient sample, look-ahead vintage, spurious levels/insignificant difference, and sign-instability safeguards are tested for rejection.
- **Real-world validation results (16/16 checks pass after M6.0 audit)**: canonical shared Brent factor affects XOM directly and Delta through a multi-level path. XOM direct disclosure: $700m annual after-tax Upstream earnings per $1/bbl → 175 USD_m per quarter per $1/bbl (plus accepted Henry Hub direct sensitivity). Delta: one cent/gallon → ~$40m annual fuel expense → 23.81 USD_m per $1/bbl per quarter (plus own-gallons derived 25.41 and UAL benchmark 27.76). TSMC direct disclosure: 0.3pp operating margin per 1% USD/TWD depreciation at weighted FX 31.11 → 0.9643pp per TWD/USD; follow-on margin→operating profit uses quarterly revenue (NT$3,809,054m/4/100 = 9,522.6 TWD_m per pp). Ferrari corrected in M6.0 audit: quarterly shipment factor baseline is 3,410 (13,640 annual/4), revenue per shipment is applied directly (no double /4), and spare-parts contamination is explicit: Cars and spare parts €6,005m includes spare parts not tied to new-car shipments; shipment-linked share assumption range 50%/75%/100% gives EUR_m per shipment 0.2201/0.3302/0.4402; -3% annual shipment level = -102.3 cars per quarter (-409.2 annual) → -€135.1m base (range -€90.1m to -€180.2m) in inflation scenario. XOM/Delta/TSMC/Ferrari all propagate under shared scenarios (GLOBAL_INFLATION_SHOCK: XOM upstream earnings +$10,736m; Delta fuel expense +$2,471m and operating profit -$2,471m; TSMC operating profit +NT$36,518m; Ferrari revenue -€135.1m base). Ferrari US tariff and FX net EBIT exposures remain justified qualitative refusals with missing information and break-even required-sensitivity gaps (tariff +10pp → required sensitivity 21.1 EUR_m/pp for 10% EBIT decision threshold); Salesforce FX and enterprise-demand exposures also refused rather than fitted to insufficient numeric evidence; XOM upstream revenue/TTF and Delta standalone crack/EUR refusals preserved. Accepted real dependencies: 18 (methods A=4, B=2, C=1, E=1, F=10; bands high=5, medium=1, low=1, unquantified=11) — counts and estimated materiality reported separately.
- **Shared numerical scenarios**: seven consistent shared paths (`baseline`, `GLOBAL_INFLATION_SHOCK`, `GLOBAL_CONTRACTION`, `GLOBAL_STRONGER_GROWTH`, `SUPPLY_DISRUPTION`, `TARIFF_ESCALATION_PARTIAL_YEAR`, `CHIP_CYCLE_DOWN`) vary Brent/crack, EUR/USD, USD TWI, USD/TWD, US 10Y real yield, software demand, wafer output/utilization, semiconductor capex cycle, Ferrari shipments and US luxury tariff, with pulsed/timed paths and explicit basis. Relationship changes are supported and validated: `SUPPLY_DISRUPTION` applies a 15% fuel-cost pass-through assumption override to Delta (explicit assumption, not disclosure); empirical Brent→jet slope has a regime threshold; `TARIFF_ESCALATION_PARTIAL_YEAR` starts in Q2; `CHIP_CYCLE_DOWN` delays capex cuts two quarters. Scenarios compile to consistent DAGs across companies with no unit errors.
- **Reporting/CLI**: `invest drivers-research --company ... --format text|json|mermaid` produces company-level reports with material dependencies, quantified vs unquantified exposures, methods/formulas/cited inputs, confidence/uncertainty/causal status, scenario-specific financial impacts, break-even gaps, missing information, research coverage/stopping reasons, additional information worth acquiring, source URLs and counts/materiality; `invest replay` replays verified fixtures/frozen snapshot deterministically with zero external calls. Recorded report: `fixtures/real/dependencies/research_report.json`; frozen AI snapshot `research_ai_snapshot.json`; manifest fingerprint `b43eb71f17186cf16c2523895db863414045f02d1e82a27065f6cb8ae206dd27`.
- **Live AI cost accounting**: final recorded snapshot = 10 calls (5 planner + 5 estimator), 67,251 input + 18,002 output = 85,253 tokens, estimated $0.157261 / €0.146876. Milestone 5.1 development total = 21 successful calls + 1 timed-out failed call (zero captured tokens), 162,392 input + 40,348 output = 202,740 tokens, estimated $0.364132 / €0.340088 against €3.00 budget (€2.659912 remaining; four paid estimator-definition runs included). No subscriptions purchased.
- **Remaining Milestone 5.1 limitations**: only 2 of 5 companies had initial documents; AI plan execution was cache-warm (external source acquisition happened during development cache warming, not instrumented per HTTP call in fixture). Real quantitative coverage is uneven: XOM/Delta/TSMC/Ferrari have accepted quantitative edges, Salesforce remains qualitative/unresolved; all method-D/E examples are synthetic/benchmark or scenario-assumption rather than accepted company edges; Ferrari gross tariff upper bound and Salesforce FX sensitivity could be estimated only with assumptions not treated as facts. Empirical Brent→jet fuel uses US Gulf Coast jet fuel as proxy for global jet A1, quarterly averaging smooths intra-quarter lags/seasonality, regime threshold is data-driven/descriptive and may reflect structural mix changes, and FRED vintage isolation uses the analysis-date vintage rather than full ALFRED historical vintages. Quarterly conversion divides annual flow disclosures by four and simplifies intra-quarter inventory/contract timing. News is headline/snippet context only; peer metrics limited to one airline benchmark; `CHIP_CYCLE_DOWN` capacity/investment factor paths have no accepted quantitative transmission edge because TSMC capex/customer sensitivities were refused pending filings; crack-spread and some demand/FX scenario factor paths lack accepted company edges and are shown as assumptions only.

## Milestone 6.0 preliminary validation (before valuation implementation)

- **Ferrari coefficient dimensional audit and fix**: legacy `€0.1101m revenue per shipment per quarter` came from dividing annual segment revenue per shipment (€6,005m / 13,640 = €0.44025m/car) by four while also modeling an annual shipment baseline as quarterly. Corrected model: canonical `ferrari_shipment_volume` factor is quarterly shipment flow with baseline 3,410 cars/quarter (annual 13,640 / 4); edge sensitivity is EUR_m per shipment (annual revenue per shipment basis) with **no further /4**; a -3% annual shipment level → -102.3 cars per quarter, four-quarter cumulative -409.2 cars = -3% of 13,640, and revenue impact = annual shipment change × annual revenue per shipment. Because the disclosed `Cars and spare parts` line (€6,005m) includes spare parts/aftermarket revenue not driven by new-car shipments, the sensitivity is now Method E explicit assumption range with `shipment_linked_revenue_share` 50% / 75% / 100% (100% upper bound): 0.2201 / 0.3302 / 0.4402 EUR_m per shipment, documented as missing information. Unit tests verify no double quarterly normalization, annual/quarterly reconciliation and spare-parts contamination disclosure.
- **Financial metric taxonomy and accounting propagation guard**: new `valuation/metrics.py` classifies revenue, operating expense/cost lines, EBITDA, D&A, EBIT/operating profit, interest, pre-tax income, tax, after-tax net/Upstream earnings, operating cash flow, capex, working capital, FCFF and margins; distinguishes pre-tax vs after-tax basis. `validate_metric_propagation` detects after-tax→pre-tax/EBIT double-taxation risks, pre-tax→after-tax edges lacking explicit tax conversion, margin-to-incompatible-metric propagation and currency/unit mismatch; integrated into M5.1 report (`metric_basis_and_unit_consistency` check passes with 0 errors). XOM Upstream sensitivity remains after-tax and is never added to pre-tax EBIT/taxed again; Delta fuel expense flows as pre-tax operating cost to EBIT; TSMC margin flows via quarterly revenue to EBIT.
- **Empirical range/scope/uncertainty propagation**: empirical audit now exposes observed independent-variable applicable range, dependent/independent geographic scope (US Gulf Coast jet fuel proxy vs global Brent), proxy warning and statistical limitations. Scenario transmission checks each period's factor level against the applicable range, records `empirical_model_usage` with uncertainty low/base/high and `extrapolation_events` when a scenario goes outside the observed range; tested with an out-of-range shock. Real scenarios remain within the observed 2015-2025 Brent range.
- **Controlled cold-cache unseen-company research test**: dynamic SEC `company_tickers.json` resolution implemented (`cold_start.py`); no ticker-specific code or manually predefined dependencies. Live test on **Caterpillar Inc. (CAT) / CIK 18230** started from an empty cache directory and zero pre-populated evidence; AI planner identified missing information and requested 6 bounded research actions; execution made **5 external HTTP fetches** (9 HTTP requests, 4 cache hits) and produced **20evidence records** from SEC filings/facts, M3 shared conditions and one FRED series, with source URLs/locators/digests/rights. Fixture: `fixtures/real/dependencies/cold_cache_unseen_company.json`. One live AI planner call: 1,584 input + 1,896 output tokens, estimated **$0.011064 / €0.010333** (M6 development budget €5.00; remaining ≈ €4.9897).

## Commands

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
ruff check .
ruff format --check .
pylint src tests

PYTHONPATH=src python3 -m invest offline-case --format text
PYTHONPATH=src python3 -m invest offline-case --format json --output runs/m0.json
PYTHONPATH=src python3 -m invest replay runs/m0.json --format text

PYTHONPATH=src python3 -m invest coverage --format text
PYTHONPATH=src python3 -m invest coverage --format json
PYTHONPATH=src python3 -m invest coverage --live --format text --save-snapshot fixtures/real/pilot_coverage.json

PYTHONPATH=src python3 -m invest identity --ticker RACE --mic XNYS --format json
PYTHONPATH=src python3 -m invest identity --isin TW0002330008 --format json

PYTHONPATH=src python3 -m invest data-case --format text
PYTHONPATH=src python3 -m invest data-case --format json --output runs/m1.json
PYTHONPATH=src python3 -m invest replay runs/m1.json --format text

PYTHONPATH=src python3 -m invest statements-case --format text
PYTHONPATH=src python3 -m invest statements-case --format json --output runs/m2.json
PYTHONPATH=src python3 -m invest replay runs/m2.json --format text

PYTHONPATH=src python3 -m invest conditions-case --format text
PYTHONPATH=src python3 -m invest conditions-case --format json --output runs/m3.json
PYTHONPATH=src python3 -m invest replay runs/m3.json --format text

PYTHONPATH=src python3 -m invest company-case --companies ferrari,salesforce --format text
PYTHONPATH=src python3 -m invest company-case --companies ferrari,salesforce --live-ai --format json --output runs/company-case.json
PYTHONPATH=src python3 -m invest replay runs/company-case.json --format text

PYTHONPATH=src python3 -m invest drivers-case --company ferrari,salesforce --format text
PYTHONPATH=src python3 -m invest drivers-case --company airline --format mermaid
PYTHONPATH=src python3 -m invest drivers-case --company oil_producer,airline --format text --shock brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly=+10
PYTHONPATH=src python3 -m invest drivers-case --company ferrari,salesforce --format json --output runs/drivers-case.json
PYTHONPATH=src python3 -m invest replay runs/drivers-case.json --format text

# Milestone 5.1 real-world quantitative dependency research
PYTHONPATH=src python3 -m invest drivers-research --company xom,dal,tsmc,ferrari,salesforce --format text
PYTHONPATH=src python3 -m invest drivers-research --company dal --format mermaid
PYTHONPATH=src python3 -m invest drivers-research --company xom,dal --format json --output runs/research-case.json
PYTHONPATH=src python3 -m invest replay runs/research-case.json --format text

PYTHONPATH=src python3 -m invest providers status --format text
PYTHONPATH=src python3 -m invest providers status --format json
```

## Implementation decisions

- Use official public routes where available; keep all new milestone 2 report-time operations offline and deterministic from recorded real snapshots.
- Parse structured XBRL/iXBRL before OCR or AI: SEC XBRL facts, ESEF xBRL-JSON, MOPS inline XBRL. Preserve raw values, source multipliers, units, periods, labels, source URLs and digests.
- Distinguish period kinds explicitly: `instant`, `standalone` quarter, `year_to_date` cumulative flow and `annual`; never infer standalone quarterly performance by subtracting annual figures.
- Preserve original Chinese text and issuer-provided English labels as translation evidence; unreviewed critical translation blocks calculation.
- Keep claim versions append-only with `available_at`, `first_observed_at`, `version` and `supersedes`; select strictly by cutoff and never overwrite superseded claims.
- Consolidated FCFF model requires named actual inputs, validates WACC > terminal growth and tax/margin ranges, uses cash taxes for NOPAT, reconciles FY drivers to OCF-based FCFF within a visible 5% tolerance, and displays terminal dependence and scenario/sensitivity ranges.
- Forecast assumptions are explicit illustrative drivers anchored to real FY2026 actuals; they are not company guidance or a price target.
- Acquisition layer centralizes provider behavior in policies; cache/stale/negative behavior and retries are bounded and observable rather than ad hoc.
- Conditions outputs are separate from valuation; missing/stale inputs remain visible and uncertainty carries an explicit basis label.
- Acquisition metrics and quota state persist per UTC day so `providers status` reports real usage across CLI processes without triggering network calls.

## Verified versus unverified

Verified with real data:

- Microsoft FY2026 10-K and Q1 FY2027 10-Q facts, periods, acceptance times and balance sheets.
- Ferrari 2025 ESEF xBRL-JSON facts, periods, units, comparative year and balance identity.
- TSMC 2025Q4/2026Q2 MOPS inline XBRL facts, Chinese/English labels, units, scale, cumulative/standalone periods and balances.
- TSMC 6-K → 6-K/A correction wording and supersedes chain from real SEC filings.
- Macro/rate/FX-related public snapshots from ECB, US Treasury and World Bank; Cboe VIX/SPX daily history; Federal Register event documents; EODHD sector ETF prices and selected real filing operating proxies.
- ESEF publication date recovered from secondary public mirror; validation messages unavailable and explicitly recorded as such.

Explicitly limited / unverified:

- European ESEF index metadata page and report XHTML timed out/flaked during capture; xBRL-JSON facts and digests are recorded and original report XHTML URL is preserved, but ESEF validation messages/publication timestamp were not captured.
- Original TSMC presentation page 9 is an image; original wording comes from the issuer's quoted correction in real 6-K/A, not OCR.
- MOPS snapshots use retrieval time as conservative availability timestamp because MOPS page does not expose an exact acceptance timestamp.
- Translations use issuer bilingual labels only; no independent human translation or AI translation review was performed.
- Corrected release is a qualitative outlook wording correction, not a numeric restatement; numeric restatement behavior is covered by dedicated tests.
- ESEF validation messages/counts remain unavailable due host timeouts/403; only publication date was recovered from a secondary source.
- FRED_API_KEY is now configured and used for real FRED/ALFRED macro series and PAYEMS vintage checks; full vintage history is not materialized for every series and most series use the current recorded snapshot.
- Sector conditions use 11 US ETF proxies and partial operating proxies; dated sector membership, full valuation percentiles, revisions and 11-sector operating indicators are not integrated.
- Event-duration branches are unweighted labelled scenarios, not calibrated probabilities; effective dates are missing in Federal Register document metadata for two presidential documents.
- Cboe VIX/SPX are daily index histories; VX futures/options, regional volatility indices and credit/breadth stress groups are not integrated.
- EODHD current key provides about one year of daily history, limiting 200-day breadth/regime history and longer sector analytics.
- Forecast assumptions and scenarios are illustrative; cash-flow bridge residual is within 5% tolerance but not zero because companyfacts does not expose every OCF adjustment line.
- FRED ICE BofA HY/IG credit series currently provide only about three recent years in the recorded snapshot; long-history Baa-10Y spread is included to broaden credit-stress history, and each indicator exposes sample size.
- Most FRED series use the current recorded snapshot; full ALFRED vintage history is demonstrated for PAYEMS (and GDPC1 recorded), not materialized for every series.
- VX futures and VIX options histories are 60 sessions only; VIX options expiry-level breakdown is unavailable in the public daily aggregate, and long-history percentiles are omitted for these panels.
- VIX/SPX history is long, but sector ETF price history is about one year and regional ETF proxies are USD proxies with currency/insufficient-history limitations; regional market risk does not assume US conditions.
- Japan macro remains an explicit Asia gap; Asia panel relies on China macro plus regional market proxies.
- Local non-US filing routes beyond the integrated Ferrari ESEF and TSMC MOPS paths remain unintegrated; Japan EDINET and Korea OpenDART need free keys (`EDINET_API_KEY`, `OPENDART_API_KEY`).
- Analyst views, intraday/bid-ask prices, translated free-text notes and numeric restatement detection remain pending.

## Required and optional API credentials

No paid credential or new subscription was required for milestones 0–3. `.env` is populated locally and gitignored; `.env.example` documents all keys.

| Provider | Required? | Registration / docs | Tier and price | Env var | Free alternative |
| --- | --- | --- | --- | --- | --- |
| SEC EDGAR | Contact required for live requests | https://www.sec.gov/about/developer-resources | Free public; no paid tier; <10 req/s | `SEC_USER_AGENT_CONTACT` | None; official free route |
| GLEIF / ECB | No | https://www.gleif.org/en/lei-data/gleif-api ; https://data.ecb.europa.eu/help/api/overview | Free public | none | None needed |
| OpenFIGI | Optional/free key used | https://www.openfigi.com/api/documentation | Free; key raises limits | `OPENFIGI_API_KEY` | Anonymous OpenFIGI |
| Marketstack / Finnhub / FMP / EODHD | Existing keys used | see `.env.example` registration URLs | Existing plans; no purchase made | respective env keys | Permitted CSV/manual and cross-provider routes |
| Taiwan MOPS / TWSE | No | https://mopsov.twse.com.tw/ | Free public | none | None needed |
| ESEF / filings.xbrl.org | No | https://filings.xbrl.org/ | Free public | none | Issuer/ESEF official report package |
| EDINET | Needed for Japan local route | https://disclosure2.edinet-fsa.go.jp/guide/static/disclosure/WEEK0060.html | Free registration/API key | `EDINET_API_KEY` (placeholder) | JPX/TDnet permitted public pages |
| OpenDART | Needed for Korea local route | https://opendart.fss.or.kr/ | Free API key | `OPENDART_API_KEY` (placeholder) | DART public viewer permitted import |
| FRED / ALFRED | Free key configured and used for macro series/vintages | https://fred.stlouisfed.org/docs/api/api_key.html | Free | `FRED_API_KEY` (configured) | ECB/BIS/World Bank public APIs |
| OpenAI | Configured/validated for live AI | https://platform.openai.com/api-keys | Paid token usage: gpt-6.1-terra $1 input/$5 output per 1M tokens; budget guard ≤ €3/run and €15 monthly allowance | `OPENAI_API_KEY` | Deterministic evidence fallback |
| Alpha Vantage | Optional | https://www.alphavantage.co/support/#api-key | Current key refused `OVERVIEW` (premium-only); premium plans paid | `ALPHA_VANTAGE_API_KEY` | EODHD/FMP/Finnhub already provide needed fields |

Budget controls in `.env.example`: `INVEST_MONTHLY_BUDGET_EUR=50`, `INVEST_FEED_CEILING_EUR=27`, `INVEST_AI_ALLOWANCE_EUR=15`, `INVEST_AI_RESERVE_EUR=5`.

## Outstanding limitations and technical debt

- ESEF index metadata/validation messages and MOPS acceptance timestamps not captured; add cached index metadata where accessible.
- MOPS parser handles consolidated face facts and bilingual labels; notes, segment dimensions and complex tables are not yet parsed.
- ESEF parser supports a mapped IFRS subset; taxonomy extensions and all statement line items are not fully normalized.
- Corrected-release support models textual claims; numeric restatement graph/diff and amendment invalidation across all document types are still pending.
- Translation workflow lacks human/LLM review queue and language detection beyond issuer bilingual labels.
- Cash-flow model forecast assumptions are static illustrative paths; automate driver derivation, longer horizon options, working-capital/segment detail and scenario persistence.
- Terminal value share is 84.7% in the base case; production model needs longer explicit horizon and reverse DCF/expectations bridge.
- No paid analyst feed, intraday/bid-ask data, live consensus or event calendar integrated yet.
- Snapshot refresh is manual; add retry/backoff and recording of source response timestamps for flaky public endpoints.
- `.env` exists locally and is ignored; never commit it or print its values.
- Milestone 5 real AI dependency edges are qualitative because real filing evidence does not support company-specific coefficients; quantitative transmission validation uses synthetic fixtures and explicit test assumptions.
- Shared scenario paths compile with qualitative observations rather than calibrated quantitative scenario overrides; add scenario-specific factor paths when valuation engine consumes them.
- Dependency discovery live test was bounded to 4 calls (budget/limit test); broader recursion needs a larger controlled budget and more canonical cross-company factors.
- Third-party news and verified peer financial metrics remain unintegrated from Milestone 4; independent discovery catalog leads require identity/financial verification.
- Milestone 5.1 real quantitative coverage is uneven: Salesforce remains qualitative, Ferrari only has shipment-volume revenue derivation plus refusals, and TSMC/DAL/XOM disclosures are calendar/rounding-limited; obtain local/industry data (customs values, currency mix, capex/capacity details, supplier/customer contracts) to extend quantitative coverage.
- Milestone 5.1 empirical Brent→jet fuel proxy uses US Gulf Coast jet fuel (not global jet A1/delivered airline cost), quarterly aggregation smooths intra-quarter lags/seasonality, regime threshold is data-driven/descriptive, and FRED vintage isolation uses analysis-date vintages rather than full ALFRED history.
- Milestone 5.1 shared scenario paths are explicit assumptions; several factor paths (crack spread, TSMC utilization/capex, enterprise software demand) have no accepted quantitative edges and are shown transparently as unquantified scenario assumptions.
- Milestone 5.1 public news route stores only RSS headline/snippet metadata for context; full-article licensing/reading and live news discovery for all companies remain outside scope.
- Ferrari spare-parts revenue split is not disclosed; shipment-linked revenue share is an explicit assumptions range, not an observed fact. Cold-cache unseen-company test covers acquisition/discovery only (not a full valuation) and the recorded evidence fixture uses a replayed live planner response into a fresh cold cache.

## Next milestone: 6 — Valuation engine (planned, not started)

Acceptance gate (planned): connect the reviewed dependency graph and shared factors to the valuation framework without premature implementation in Milestone 5. Milestone 5 exposes `structured_outputs_for_valuation_m6` and Milestone 5.1 exposes `structured_outputs_for_valuation_m6` with estimation methods/audits, shared numerical scenario paths, evidence IDs and unresolved gaps, while keeping exploratory hypotheses separate from calculation edges and qualitative refusals free of invented coefficients.
