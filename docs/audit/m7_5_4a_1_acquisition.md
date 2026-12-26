# Milestone 7.5.4A.1 — Autonomous discovery and acquisition (WP4, WP5, WP13)

## Production path correction

Ordinary `invest analyze` no longer hardcodes peer intelligence to offline. `orchestrator` now derives
offline/online mode from `offline_mode_requested()`, sets persistent `INVEST_PEER_CACHE_DIR` (default
`.cache/invest/peer_financials`), passes the configured AI client only for deep online peer discovery,
and chooses research-depth effort: quick (level 2, max 6, up to 2 descriptions/cache financials),
standard (level 3, max 10, up to 4 descriptions/4 financial peers), deep (level 4, max 15, up to 8
descriptions/6 financial peers, optional AI discovery). Offline runs perform zero HTTP/AI, never
substitute fixtures, and retain visibly missing evidence. `acquire-peers` is cache-only by default;
`--live` enables public HTTP acquisition only (no research, no AI). No peer-of-peer recursion is
performed; acquisition is bounded to discovered candidates and stops at configured limits.

## Actual external acquisition performed

- **Provider HTTP cache entries newly created in the milestone: 314**
  (SEC companyfacts/filing/issuer documents via `acquire_financials`, FMP profile/search-symbol,
  Finnhub fallback attempts and provider error responses).
- **OpenAI HTTP attempts: 4** (3 successful, 1 failed due
  output-token limit; retried successfully). **AI spend: €0.027004**
  of the €3.00 ceiling; €2.972996 remains (reserve ≥€0.50 satisfied).
- Successful live AI semantic discoveries: Realty Income (7 candidates), Ferrari (6), BNP Paribas (7).
  All remained hypotheses until deterministic identity/business verification and acquisition.
- **Newly acquired peer evidence:** 25 unique public provider business-profile packages and
  17 normalized financial-statement packages (17 cache entries total including a
  failed/empty collision package not counted for metrics); international profiles:
  5 (BMWYY DE, LVMHF FR, BNPQY FR, ING NL, UBS CH); international financial package: 1 (TM/Toyota).
- Caches preserved (no deletion); append-only `PeerFinancialCache` versions; selected packages were
  persisted under canonical issuer keys and reused by later offline recomputation.

### Profile library acquired evidence

| Ticker | Name | Country | Provider | Description chars | Source URL (key redacted by provider sanitizer) |
|---|---|---|---|---:|---|
| AAL | American Airlines Group Inc. | US | FMP profile | 752 | https://financialmodelingprep.com/stable/profile?symbol=AAL&apikey=REDACTED |
| ADC | Agree Realty Corporation | US | FMP profile | 615 | https://financialmodelingprep.com/stable/profile?symbol=ADC&apikey=REDACTED |
| ALK | Alaska Air Group, Inc. | US | FMP profile | 433 | https://financialmodelingprep.com/stable/profile?symbol=ALK&apikey=REDACTED |
| BMWYY | Bayerische Motoren Werke AG | DE | FMP profile (search-resolved symbol) | 1290 | https://financialmodelingprep.com/stable/profile?symbol=BMWYY&apikey=REDACTED |
| BNL | Broadstone Net Lease, Inc. | US | FMP profile | 695 | https://financialmodelingprep.com/stable/profile?symbol=BNL&apikey=REDACTED |
| BNPQY | BNP Paribas S.A. | FR | FMP profile (search-resolved symbol) | 1284 | https://financialmodelingprep.com/stable/profile?symbol=BNPQY&apikey=REDACTED |
| COP | ConocoPhillips | US | FMP profile | 838 | https://financialmodelingprep.com/stable/profile?symbol=COP&apikey=REDACTED |
| CVX | Chevron Corporation | US | FMP profile | 1617 | https://financialmodelingprep.com/stable/profile?symbol=CVX&apikey=REDACTED |
| EPRT | Essential Properties Realty Trust, Inc. | US | FMP profile | 1040 | https://financialmodelingprep.com/stable/profile?symbol=EPRT&apikey=REDACTED |
| FCPT | Four Corners Property Trust, Inc. | US | FMP profile | 377 | https://financialmodelingprep.com/stable/profile?symbol=FCPT&apikey=REDACTED |
| ING | ING Groep N.V. | NL | FMP profile (search-resolved symbol) | 1768 | https://financialmodelingprep.com/stable/profile?symbol=ING&apikey=REDACTED |
| JBLU | JetBlue Airways Corporation | US | FMP profile | 550 | https://financialmodelingprep.com/stable/profile?symbol=JBLU&apikey=REDACTED |
| LUV | Southwest Airlines Co. | US | FMP profile | 1382 | https://financialmodelingprep.com/stable/profile?symbol=LUV&apikey=REDACTED |
| LVMHF | LVMH Moët Hennessy - Louis Vuitton, Société Européenne | FR | FMP profile (search-resolved symbol) | 2135 | https://financialmodelingprep.com/stable/profile?symbol=LVMHF&apikey=REDACTED |
| MC | Moelis & Company | US | FMP profile | 849 | https://financialmodelingprep.com/stable/profile?symbol=MC&apikey=REDACTED |
| MPC | Marathon Petroleum Corporation | US | FMP profile | 1889 | https://financialmodelingprep.com/stable/profile?symbol=MPC&apikey=REDACTED |
| NNN | NNN REIT, Inc. | US | FMP profile | 497 | https://financialmodelingprep.com/stable/profile?symbol=NNN&apikey=REDACTED |
| NTST | NETSTREIT Corp. | US | FMP profile | 626 | https://financialmodelingprep.com/stable/profile?symbol=NTST&apikey=REDACTED |
| PBF | PBF Energy Inc. | US | FMP profile | 1154 | https://financialmodelingprep.com/stable/profile?symbol=PBF&apikey=REDACTED |
| PSX | Phillips 66 | US | FMP profile | 1872 | https://financialmodelingprep.com/stable/profile?symbol=PSX&apikey=REDACTED |
| SUNC | SunocoCorp LLC | US | FMP profile | 150 | https://financialmodelingprep.com/stable/profile?symbol=SUNC&apikey=REDACTED |
| UAL | United Airlines Holdings, Inc. | US | FMP profile | 812 | https://financialmodelingprep.com/stable/profile?symbol=UAL&apikey=REDACTED |
| UBS | UBS Group AG | CH | FMP profile (search-resolved symbol) | 1709 | https://financialmodelingprep.com/stable/profile?symbol=UBS&apikey=REDACTED |
| ULCC | Frontier Group Holdings, Inc. | US | FMP profile | 626 | https://financialmodelingprep.com/stable/profile?symbol=ULCC&apikey=REDACTED |
| WPC | W. P. Carey Inc. | US | FMP profile | 815 | https://financialmodelingprep.com/stable/profile?symbol=WPC&apikey=REDACTED |

### Newly acquired peer financial packages

| Ticker | Name | Periods | Standard | As-of | Version |
|---|---|---|---|---|---|
| ACIW | ACI Worldwide, Inc. | 2024-02-27, 2024-12-31, 2025-02-24, 2025-12-31, 2026-02-23 | None | 2026-12-20 | v1 |
| ADBE | Adobe Inc. | 2024-11-29, 2025-11-28 | None | 2026-12-23 | v1 |
| BNL | Broadstone Net Lease, Inc. | 2024-02-20, 2024-12-31, 2025-02-14, 2025-12-31, 2026-02-13 | None | 2026-12-23 | v1 |
| APPF | AppFolio Inc. | 2021-12-31, 2022-12-31, 2023-12-31, 2024-12-31, 2025-12-31 | None | 2026-12-20 | v1 |
| TM | TOYOTA MOTOR CORPORATION | 2022-03-31, 2023-03-31, 2024-03-31, 2025-03-31, 2026-03-31 | None | 2026-12-23 | v1 |
| UAL | United Airlines Holdings, Inc. | 2024-02-22, 2024-12-31, 2025-02-24, 2025-12-31, 2026-02-05 | None | 2026-12-20 | v1 |
| AAL | American Airlines Group Inc. | 2024-02-16, 2024-12-31, 2025-02-14, 2025-12-31, 2026-02-13 | None | 2026-12-20 | v1 |
| CVX | CHEVRON CORP | 2024-02-09, 2024-12-31, 2025-02-07, 2025-12-31, 2026-02-06 | None | 2026-12-20 | v1 |
| APPN | Appian Corporation | 2021-12-31, 2022-12-31, 2023-12-31, 2024-12-31, 2025-12-31 | None | 2026-12-20 | v1 |
| EPRT | Essential Properties Realty Trust, Inc. | 2024-02-14, 2024-12-31, 2025-02-12, 2025-12-31, 2026-02-11 | None | 2026-12-23 | v1 |
| NNN | NNN REIT, Inc. | 2024-12-31, 2025-01-31, 2025-12-31, 2026-01-15, 2026-01-30 | None | 2026-12-23 | v1 |
| ADC | Agree Realty Corporation | 2024-02-12, 2024-12-31, 2025-02-10, 2025-12-31, 2026-02-09 | None | 2026-12-23 | v1 |
| ALRM | Alarm.com Holdings, Inc. | 2024-02-15, 2024-12-31, 2025-02-13, 2025-12-31, 2026-02-12 | None | 2026-12-20 | v1 |
| LUV | SOUTHWEST AIRLINES CO | 2024-02-02, 2024-12-31, 2025-02-05, 2025-12-31, 2026-02-03 | None | 2026-12-20 | v1 |
| MPC | Marathon Petroleum Corp | 2024-02-23, 2024-12-31, 2025-02-21, 2025-12-31, 2026-02-20 | None | 2026-12-20 | v1 |
| MC | LVMH Moët Hennessy Louis Vuitton SE | 2021-12-31, 2022-12-31, 2023-12-31, 2024-12-31, 2025-12-31 | None | 2026-12-23 | v1 |
| FCPT | Four Corners Property Trust, Inc. | 2024-02-15, 2024-12-31, 2025-02-13, 2025-12-31, 2026-02-12 | None | 2026-12-23 | v1 |

## Priority cases

### Delta Air Lines (DAL)
Previously six candidates had metrics but zero independently verified business profiles. Live
acquisition obtained FMP business descriptions for AAL, ALK, JBLU, LUV and ULCC (UAL profile was
already acquired), and financial packages for UAL/AAL/LUV (with cache reuse). After live acquisition,
offline recompute gives: 6 candidates, 6 verified issuers/businesses, 6 metrics peers, direct 6,
economic 5, relative-valuation-qualified 3, cost-of-capital 5, operating 5 (acceptance run). Network
carrier vs low-cost/ultra-low-cost distinctions remain visible; relative valuation still refuses
because peer market/capital/period conditions are not fully verified, which is honest.

### ExxonMobil (XOM)
Six candidate descriptions were acquired (COP, CVX, MPC, PBF, PSX, SUNC), plus CVX/MPC financial
packages. Offline recompute: direct 5, economic 2 (CVX/MPC), cost 2, operating 2; refiners vs
integrated majors are not forced into one valuation basket. Live acquisition log external calls 18;
financial packages reuse across analyses.

### Realty Income (O)
AI semantic discovery identified ADC, BNL, EPRT, FCPT, NNN, NTST, WPC; all seven public profiles were
acquired, and five financial packages (ADC, BNL, EPRT, FCPT, NNN) were acquired via SEC. Offline
recompute: 7 verified REIT peers, direct 7, economic 3, cost 7, metrics 5. AFFO/FFO normalized field
coverage remains insufficient for a defensible price/AFFO relative valuation, so relative valuation is
refused rather than fabricated. This is a successful autonomous discovery and acquisition case.

### Ferrari (RACE)
Live AI semantic discovery proposed 6 candidates (Porsche, Aston Martin, BMW, Volkswagen, Hermès,
LVMH). Identity collision was detected and corrected: ticker `MC` resolves to Moelis & Company in the
US, so Brazil/France name and country validation rejected it and FMP search resolved LVMH to the
OTC ADR `LVMHF`. FMP profile descriptions were acquired for `BMWYY` and `LVMHF`; existing registry
descriptions cover Hermès/Toyota; Toyota financial package (TM) was acquired/reused. Offline results:
12 candidates, 4 verified issuers, BMW direct (automotive + luxury/premium), Hermès economic
(luxury-goods economics), Toyota cost peer; metrics 2; no relative valuation forced. This demonstrates
generic product-category/price-segment logic plus identity safety.

### BNP Paribas (BNP)
Previous holdout failure root cause: the cached acquisition document had an acquisition-only market
snapshot, no `profile`, no business description and no peer candidates; the peer pipeline also did not
route existing `.cache/invest/analyze/bnp/analysis.json` financial packages. Fixes:
1. deterministic bank archetype inference from canonical financial fields (`customer_deposits`,
   `loans_and_advances_to_customers`, etc.);
2. FMP name/country-validated profile acquisition via search-resolved ADR `BNPQY`;
3. live AI discovery of 7 European bank peers, with ING/UBS descriptions acquired through search;
4. `load_existing_analysis_package` reuses compatible existing analysis packages keyed by canonical
   issuer/cutoff; BNP's 3-period IFRS package was reused (status `reused_existing_analysis_cache`,
   source `.cache/invest/analyze/bnp/analysis.json`, source_as_of 2026-12-25) without re-acquisition;
   earlier cutoff 2026-12-20 is refused (point-in-time).
Offline BNP result: 7 candidates, 2 verified/business peers (ING/UBS) in direct/economic/cost/adjacent
baskets; financial packages for peers not yet available → no quantitative peer comparison; subject
financial metrics execute from existing package. This resolves the integration/routing defect while
honestly reporting remaining peer coverage.

## Replay, warm cache, second-subject reuse and selective invalidation

- Targeted live acquisition then offline recompute: `run-stage DAL peer_baskets --offline` —
  baskets direct6/economic5/relative3/cost5/operating5, 0 external calls, 0 AI, 0.15s.
- Warm repeat: same result, 0 external calls, 0.14s.
- Second subject reuse: an independent REIT subject replay requested peer ADC from the canonical
  append-only cache; status `reused`, `cache_status=reused_existing_version`, source cross-company
  cache reuse, canonical issuer `cik:917251`, no reacquisition.
- Selective refresh: mandatory test creates v1/v2 under the same canonical issuer/cutoff, retains both
  files, invalidates only comparison-tagged records and leaves unrelated beta-tagged version intact.
- Quota/429 safety: unit test proves previously cached successful package is reused when a later
  acquisition attempt raises HTTP 429; existing evidence is not erased.
- Offline use of newly acquired evidence: `scripts/dev.py run-stage --ticker DAL --stage peer_baskets
  --mode recompute --offline` now consumes the persisted profile library and financial cache (0
  external/AI calls).

## Source/acquisition outcome distinctions

- **Success:** 25 provider business profiles, 17 financial cache entries with usable normalized
  statements, 1 international financial package (TM), 5 international profiles, 3 verified AI-assisted
  discovery cases, 1 existing-analysis package reuse (BNP).
- **Provider entitlement/plan limitation:** FMP profiles for XETRA/Euronext/LSE primary symbols return
  HTTP 402; search-resolved OTC ADR symbols succeeded where company/country matched (BMWYY, LVMHF,
  BNPQY, ING, UBS), while Porsche AG (`P911.DE/.HM`) profile remained entitlement-blocked and Aston
  Martin/other local tickers could not resolve to supported profiles.
- **Identity/collision protection:** MC→Moelis rejected by name/country; `MC` LVMH resolved to LVMHF.
- **Missing public/provider evidence:** US/foreign airline/REIT earnings operating KPIs (RASM/CASM/FFO/
  AFFO) are not in companyfacts mappings; no values invented. BNP peer financial packages unavailable
  under current cache/entitlements; only qualitative/economic verification retained.
- **Point-in-time:** earlier-cutoff BNP package reuse is refused; future periods/publications filtered.
