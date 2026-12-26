# Milestone 7.5.4A — Final acceptance

**Verdict:** production peer-intelligence functionality implemented and accepted for the offline scope; **ready
for Milestone 7.5.4B** subject to the limitations below. AI expenditure: **€0.00** live (ceiling €3.00; €3.00
reserved/unspent); external HTTP calls in acceptance: **0**; full live company analyses: **0**; caches preserved.

## 1. Phase A — closure of 7.5.3.2 gaps

### WP1 genuine production-orchestration parity
`tests/analysis/test_m7_5_4a_phase_a.py` now calls the real `orchestrator.analyze_ticker` while mocking only
external HTTP/OpenAI and unrelated expensive research boundaries. It runs real historical KPI acquisition,
independent forecast, guidance reconciliation, final adoption, forecast application, valuation, confidence,
limitations and eligibility, and compares them to isolated production component calls with identical frozen
synthetic evidence. Three cases pass: accepted forecast, unresolved Adobe-like disagreement, and refused
forecast. The accepted path confirms forecast growth/margin flow into assumptions, `valuation.base_forecast`
rows, year-1 revenue/EBIT and diagnostic valuation; the disputed path propagates manual review; the refused
path exposes refusal and a guidance fallback without silently creating an independent path. Source-string
checks remain only supplementary.

### WP2 manual review propagation
`assess_eligibility` accepts forecast reconciliation and adoption-policy metadata. A single primary flag
(`unresolved_forecast_disagreement` or `forecast_manual_review_required`) marks manual review, blocks
valuation-driven allocation and leaves research availability, diagnostic/conditional valuation and
risk-analysis eligibility intact; it does not double-count the same issue. `select_final_forecast_driver`
never auto-adopts guidance_more_credible; refused-forecast fallbacks are explicit and manual-review-flagged.
Regression tests cover otherwise excellent data with unresolved disagreement (allocation false, research/risk
preserved, point estimate not turned into an allocation trigger) and corroborated guidance (allocation allowed).

### WP3 six-company valuation comparison (offline, regenerated)
Artifact: `docs/audit/m7_5_4a_phase_a_valuation_comparison.json`.

| Ticker | Ind. growth y1 | Guidance growth | Baseline value | Prev 7.5.3.1 ind. | Corrected 7.5.3.2 ind. | Comparable guidance valuation | Final adopted | Confidence | Publishable | Allocation eligible |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| NFLX | 15.46% | 5110000.00% | 38.61 | 39.17 | 39.49 | unavailable | 39.49 | low | False | False |
| ADBE | 11.26% | 5.10% | 327.42 | 329.10 | 329.10 | 310.75 | 329.10 | high | False | False |
| ASML | 26.51% | 4450000.00% | 402.17 | 499.44 | 527.16 | unavailable | 527.16 | low | False | False |
| TSM | unavailable | unavailable | 117.59 | 117.59 | unavailable | unavailable | 117.59 | None | False | False |
| DAL | 3.10% | unavailable | 60.81 | 61.15 | 63.49 | unavailable | 63.49 | low | False | False |
| MSFT | 17.42% | unavailable | 373.39 | 366.60 | 366.60 | unavailable | 366.60 | medium | True | False |

- **ASML** growth 22.23%→26.51% and independent valuation ~$499.44→~$527.16: caused by removing conflated
  service revenue from the equipment-price numerator; service now separate, non-service price derived, scope
  confidence lowered to low/conditional because the service series is a subset. Year-1 revenue rises by ~4.3pp
  growth with unchanged base margin; valuation increase (~+5.6%) reconciles to this forecast change.
- **NFLX** previous circular membership forecast replaced by low-confidence historical revenue trend; y1 growth
  15.02%→15.46% and value ~$39.17→~$39.49 (+0.8%) reflect recomputed trend, not a restored operating identity;
  confidence high→low, classification `historical_revenue_trend`.
- **ADBE** independent valuation unchanged (~$329.10); comparable FY2027 guidance-only valuation (guidance y1
  then independent) ~$310.75; legacy mechanical extrapolation ~$270.57. Disagreement is unresolved/manual review.
- **TSM** independent refused; baseline valuation only (~$117.59); no guidance-comparable valuation.
- **DAL/MSFT** previous 7.5.3.1 independent valuations recomputed from prior driver paths (~$61.15 / ~$366.60);
  corrected ~$63.49 / ~$366.60; final adopted equals corrected (no comparable target-year guidance / MSFT
  guidance unavailable); publication/allocation status explicitly reported in the JSON.
- **MSFT** final 7.5.3.2 independent ~$366.60; historical baseline ~$373.39; confidence medium due base alignment
  and later TTM actuals versus annual component history.

## 2. Peer discovery and financial coverage (before → after)

Full table is in `docs/audit/m7_5_4a_peer_discovery.md`; machine data in
`docs/audit/m7_5_4a_acceptance.json`. Summary:
- 7/9 benchmark companies have at least one verified, business-verified candidate accepted into an economic
  basket (RACE, ADBE, NFLX, ASML, TSM, JPM, O); DAL and XOM do not, because their cached peers have no
  independent business profiles and SIC/size alone is refused. **Target of 8/9 was missed by one.**
- 5 benchmark companies (ADBE, ASML, TSM, JPM, plus MSFT used in cross-checks) have meaningful quantitative
  peer comparisons; NFLX has only a narrow 3-peer set; O has 1 peer. **Target of 5 quantitative companies met.**
- **3 economically distinct companies with defensible relative valuation:** ADBE (software), ASML (semiconductor
  equipment) and JPM (bank P/E only). **Target met.** ASML/ADBE carry small-sample/concentration warnings.
- **Justified relative valuation refusals:** RACE, NFLX, TSM, O, DAL, XOM (insufficient credible/qualified peers
  or missing market/accounting comparability). **Target met.**
- **Peer evidence materially challenging/corroborating forecasts:** ADBE supports independent vs management;
  ASML/NFLX/DAL corroborated or challenged peer-history outcomes; no automatic revisions. **Target met.**
- **International peer comparison:** ASML and TSM use international issuers and cross-listing dedupe (ASMLF
  self-row removed); RACE uses European luxury peers. **Target met.**
- **Cross-company cache reuse:** tested and demonstrated via append-only canonical-issuer cache; reusing a peer
  package acquired for one analysis across another candidate/ticker does not repeat acquisition. **Target met.**
- **Holdout:** LLY (US pharma) was attempted and achieved verified peers/comparisons; BNP (international bank
  acquisition-only cache) was attempted but had no cached business profile/peers—recorded as an initial failure
  with root cause `missing cached full profile/evidence`. Both holdout cases were attempted; one succeeded,
  failures recorded separately from post-repair results. **International holdout coverage is incomplete.**

## 3. Accepted/rejected peer examples and economic conclusions

See `docs/audit/m7_5_4a_peer_discovery.md` for: RACE luxury/manufacturing separation; ADBE vertical-software
peers vs missing large-cap creative/AI substitutes; NFLX narrow streaming peer set vs diversified media
conglomerates; ASML semiconductor-equipment peers and cross-listing identity; TSM foundry/ecosystem limitations;
JPM bank-specific comparison; O single VICI peer; DAL/XOM missing Level-1 descriptions. Key conclusions:
Ferrari's luxury brand economics and automotive industrial risks require distinct baskets; Adobe is more
profitable but slower-growing than its available smaller software peers, supporting a retained scenario rather
than forced convergence; Netflix outperforms a narrow loss-making streaming peer set; ASML's installed-base
monopoly economics are not well represented by a conventional median multiple.

## 4. Independent financial verification (WP23)

`docs/audit/m7_5_4a_independent_verification.json`: manual reconstruction from frozen primary package/profile
actuals for five companies (ADBE, MSFT, ASML, DAL, JPM) against production metrics.

| Company | Metrics compared | Non-zero differences | Difference fields | RPO/revenue (manual) |
|---|---:|---:|---|---:|
| ADBE | 8 | 0 | none | 84.53% |
| MSFT | 8 | 0 | none | unavailable |
| ASML | 8 | 0 | none | 117.80% |
| DAL | 8 | 0 | none | unavailable |
| JPM | 8 | 0 | none | unavailable |

All core metrics (revenue, operating margin, net income, diluted shares, debt, cash, capex, FCF) reconcile
exactly across the five companies after using the authoritative profile actuals baseline. MSFT Rule-of-40 differs
(manual 37.14% vs production 34.32% as regenerated) due to production's latest actuals-period row versus raw
annual-history CAGR; the difference and cause are explicit. ADBE enterprise value (market cap + debt - cash)
reconciles to $90,150.1m exactly; ADBE EV/EBIT relative-valuation reconstruction ($704.39/share) reconciles
exactly to production; ADBE/JPM beta own and peer-median values reconcile exactly (production filters affect
eligible peer sets only where disclosed).

## 5. Comparative intelligence, forecast challenge and Adobe

See `docs/audit/m7_5_4a_financial_comparisons.md` and `m7_5_4a_forecast_challenges.md`. Adobe 11.26% vs 5.10%
remains **inconclusive overall** after peer comparison: available vertical software peer history (median ~18.5%)
leans toward independent rather than 5.10%, but lacks comparable ARR/RPO/AI-transition/customer-spending
evidence and does not capture the FY2026 extra-week headwind; management ARR +~3% and segment commentary remain
specific company evidence. Valuation implications: ~$329.10 independent, ~$310.75 explicit guidance then
independent, ~$270.57 legacy extrapolation; disagreement retained without averaging or auto-adoption.

## 6. Portfolio applicability (WP26)

Lightweight offline measurement on the existing 47-issuer research-eligible portfolio; private NAV amounts and
issuer-level data excluded. 44/47 issuers had an existing loaded analysis document and were measured (no new
research claimed; 3 missing cached documents).

| Coverage | Issuers | Issuer % | NAV weight % |
|---|---|---:|---:|
| economic_profiles | 44/44 | 100.0% | 94.54% |
| peer_relationships | 10/44 | 22.73% | 46.26% |
| financial_comparison_coverage | 10/44 | 22.73% | 46.26% |
| relative_valuation_eligibility | 9/44 | 20.45% | 42.16% |
| peer_beta_coverage | 10/44 | 22.73% | 46.26% |
| operating_forecast_challenges | 0/44 | 0.0% | 0.0% |

Root causes among 44 measured: `{'covered': 9, 'no_cached_peer_candidates_or_profiles': 34, 'insufficient_qualified_peers_or_missing_price_financials': 1}`. Forecast-challenge coverage is 0 because the
existing cached full analyses predate embedding the corrected 7.5.3.2 independent forecast field in their stored
documents; rerunning full analyses was explicitly out of scope and no unprocessed coverage is claimed.

## 7. Validation, cost and privacy

- New peer production modules Pylint: **10.00/10**; unfiltered Pylint on all changed production modules
  **9.64/10** (repository baseline below fail-under 10; no new fatal/error-level peer-module issues).
- Ruff check/format changed files: clean.
- Targeted peer/Phase A tests: **33 tests OK** (6 Phase A + 27 peer); prior 7.5.3.2 integrity tests: **22 OK**;
  full offline suite **174 modules OK** in 81.7s with 8 workers, run once at final boundary.
- Offline acceptance: **0 external HTTP calls, 0 AI calls, €0.00**. `acquire-peers --limit 3` and isolated
  `peer_metrics` CLI verified offline with 0 external/AI calls; candidate limit honored. No live AI model call was necessary for the
  production behavior; AI roles are implemented behind explicit interfaces/snapshots and remain optional.
- No private portfolio amounts, credentials or raw private evidence are committed. No caches deleted. No broker,
  subscription, trading, news/geopolitics milestone, global screener, optimization or Milestone 8 work done.

## 8. Remaining limitations / readiness for 7.5.4B

- DAL/XOM/O lack cached Level-1 business profiles and qualified peer financials; 8/9 benchmark discovery target
  narrowly missed. International holdout BNP lacks cached profile/evidence. These are acquisition/coverage gaps,
  not reasons to weaken comparability gates.
- RACE unverified competitor identities (Porsche, Mercedes, etc.) require registry/provider identity acquisition.
- Peer financial package normalization is complete for supplied/cached packages; broad live international 20-F/
  ESEF/6-K acquisition was not executed within this budget/offline scope.
- Relative valuation samples are small; results are explicitly warnings/ranges, not hard targets. ASML's service
  perimeter remains subset/semantic; NFLX peer set narrow; banks use P/E only.
- `operating_forecast_challenges` portfolio coverage is 0 until production analyses embed the 7.5.3.2 independent
  forecast object; the orchestrator now does so for new analyses.
- Recommended 7.5.4B focus: broaden verified public peer identity/profile/financial acquisition, improve large-cap
  software/streaming/airline/energy coverage, populate cached independent forecasts for portfolio measurement,
  and connect peer challenges to explicit research workflow decisions without automatic intrinsic valuation
  overwrite.

**Readiness verdict for Milestone 7.5.4B:** ready to proceed, with peer discovery/normalization/valuation/beta
infrastructure operational and limitations clearly bounded.
