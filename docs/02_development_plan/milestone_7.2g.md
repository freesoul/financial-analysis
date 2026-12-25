# Milestone 7.2G — Autonomous Equity Research Quality & Valuation Integration

Status: **authoritative plan** (gate before implementation). Code changes follow in separate,
independently reviewable commits, one per work package. This document records the audit,
root causes, the generic corrections, acceptance criteria and coordination constraints.

Companion/overlapping plan: `docs/02_development_plan/hardcoded_data_refactor_plan.md` (`invest-path`
refactor). Where they overlap (classification, reference data, template dispatch, forecast
constraints, benchmarks, validation matrix) 7.2G adopts the refactor plan's invariants verbatim so
there is **one** implementation, not two. 7.2G adds the research-quality layer: evidence
propagation, period consistency/freshness, unified red flags, management/guidance integration,
autonomous research loop, dependency quantification/transmission, macro/sector/news quality,
accounting treatment, uncertainty construction, peer similarity and report redesign.

## 0. Non-goals / constraints

- No Milestone 7.3, screener, trading or broker changes.
- No parallel re-implementations of existing services; extend what exists.
- No ticker/company-specific logic in production paths. No hardcoded economic assumptions
  (only mathematical invariants, deterministic protections, and provider technical mappings — see
  refactor plan guiding invariant).
- Never fabricate values; prefer explicit refusal to a misleading valuation.
- Preserve evidence provenance and point-in-time semantics; preserve rate limits/quotas/redaction.
- Live OpenAI budget for this milestone: **≤ €5 total** (tracked). Reuse frozen snapshots for
  regression; reserve live calls for genuine validation.
- Test lock: every test/build run goes through `scripts/run-tests.sh`.

## 1. Baseline audit — actual execution graph of `invest analyze`

Entry: `invest/__main__.py → cli.main → cli._handle_analyze → analysis.orchestrator.analyze_ticker`.

Orchestrator stages (current, from source):

1. Identity: `resolve_unseen_company`.
2. Market profile: `acquisition._profile_snapshot` (routed prices via `analysis/market_data.py`).
3. Financial package: `financials.acquire_financial_package` (SEC companyfacts + FMP reconciliation
   + FX/ADS); FX-unverified ⇒ hard raise.
4. Peers: `peers.discover_peers` (SEC SIC Atom + registry + FMP profile similarity).
5. Beta: `acquisition.estimate_robust_beta` (Yahoo monthly + EODHD daily windows + peers).
6. Evidence: `evidence.run_initial_acquisition` (SEC filings/facts, FRED, news RSS, shared conditions).
7. Sensitivities, generic dependency research (`dependencies.run_generic_dependency_research`).
8. Operating-company guard (positive revenue/op income + `archetype == "operating company"`).
9. Company research: `research.build_company_research` (business/segments/management/guidance/
   red flags/news/geopolitical/sector; AI roles).
10. Cost of capital: `inputs.build_cost_of_capital`.
11. AI forecast proposal `valuation.forecast_ai.propose_forecast_assumptions` + `methods.build_base_assumptions`.
12. Economic validation + adversarial review.
13. Valuation `valuation.engine.value_company` (+ isolated factor valuations).
14. Claims bounds (`reliability._compute_claim_bounds`), freeze-before-external.
15. External analyst checks (FMP/Finnhub) after freeze.
16. Confidence/uncertainty/eligibility, red-flag integration (`_integrate_redflags`).
17. Report: `analysis/reporting.render_company_report` + comparison table + banner.

### 1.1 Verified root causes of the 19 reported defects

| # | Defect | Root cause (file:line) | Class |
|---|---|---|---|
| 1 | NFLX "enterprise cloud software" | `company/analysis.py:1022 _tag_text` keyword-matches **all** evidence text; `BUSINESS_MODEL_RULES:860 {software,subscription}` fires on footnote/risk mentions | keyword contamination |
| 2 | NFLX & ADBE → Materials/XLB | `analysis/research.py:59 _conditions_summary`: substring match on `market["sector"]`, then **`sector = sectors[0]`** (first = Materials/XLB) | silent first-sector fallback |
| 3 | Irrelevant business tags | same `_tag_text` over concatenated corpus (suppliers/customers/risks) | keyword contamination |
| 4 | NFLX guidance missed | role evidence selection by first-N excerpts; guidance release not routed to guidance role | evidence routing |
| 5 | ADBE FY2027 $11B OCF target missed | guidance extraction lacks forward-period cash-flow targets / not propagated | acquisition+propagation |
| 6 | ADBE stale August baseline | `financials` anchors to latest XBRL 10-Q; newer Dec earnings release not reconciled | financial freshness |
| 7 | NFLX cash conversion 0.69 vs 0.92 | two diagnostic engines (M4 `_financial_metrics` vs 7.2E `context_builder`) with different period bases (annual vs TTM mix) | period consistency / duplicate diagnostics |
| 8 | ADBE forecast rebuild fails on evidence ID in JSON | `valuation/forecasting.py:202` rejects assumption whose `evidence_ids` are absent from `evidence_by_id` (registry desync between acquisition and forecast) | evidence registry sync |
| 9 | Only Method E dependencies | `dependencies/estimation.py` accepts explicit-assumption-range (E) without attempting A–D acquisition | estimation quality / research loop |
| 10 | NFLX scenarios all $41.31 | shared macro scenarios have near-zero overlay and no company transmission; `GENERIC_SCENARIOS` overlay ±1–3% ⇒ sub-cent | scenario transmission |
| 11 | ADBE scenarios differ ~$0.16 | same — overlay too small / no company-specific scenario family | scenario transmission |
| 12 | NFLX implied incremental ROIC 257% | content cash investment not in capex/FCFF base; content treated as amortization-only | accounting (streaming) |
| 13 | ADBE negative reinvestment throughout | forecast forces capex<DA/NWC release without economic basis | economic validation |
| 14 | Zero claim upper bounds | `_compute_claim_bounds` peer-ratio×revenue with 0 peer ratio ⇒ 0 bound; missing≠zero | claim bounds |
| 15 | Red-flag coverage 31%, business risk 100/100 | legacy M4 flags counted; 7.2E service not authoritative; unknown⇒"low risk" | unified red flags / semantics |
| 16 | Valuation range excludes WACC sensitivity | range = min/max of scenarios+methods only, not sensitivity grid | uncertainty construction |
| 17 | Filing addresses as news | news builder includes any evidence matching address tokens | news quality |
| 18 | Raw dicts/internal IDs in Markdown | `reporting.py` dumps dicts and evidence IDs inline | report presentation |
| 19 | Depth ≈ quick cost/activity | `DEPTH_HORIZONS` only changes horizon; orchestration identical | depth orchestration |

These are consistent with the refactor-plan findings (it flags `_sector_from_sic`,
`_classify_archetype`, `sectors[0]`, keyword buckets, ticker allowlists, etc.).

## 2. Work packages, corrections and acceptance

Each package: root cause → generic fix → regression tests → demonstrated behavior → its own commit.
Statuses are updated as work lands.

### A. Research architecture & shared context
- Add a **versioned, immutable-by-period `CompanyResearchContext`** (`analysis/context.py`) assembled
  once per run and consumed read-only by research/forecast/validation/valuation/reporting. Reuses
  existing domain models; not one god-object: sub-documents (identity, financial_periods,
  classification, segments, geography, management, guidance, dependencies, conditions, news, peers,
  assumptions, red_flags, evidence_refs, open_questions, quality{confidence,freshness,coverage}).
- Record stage I/O coverage so "implemented but unused / computed but discarded / retrieved but not
  presented / AI never consumed" is detectable and testable.
- **Acceptance**: a test asserts every evidence ID referenced by a forecast/valuation exists in the
  context registry; a test asserts no stage input is silently dropped.

### B. Evidence acquisition & propagation
- **Unified evidence registry** (extend existing `evidence`/`EvidenceGraph`): stable id, issuer, url,
  publisher, doc type, publication/availability timestamps, period, retrieved_at, currency/units,
  excerpt/table locator, fingerprint, reliability, supersession. A single `resolve_evidence_ids` used
  by forecasting/dependency/reporting ⇒ fixes #8 (Adobe `unknown_evidence_ids`), or explicit refusal
  when truly unresolvable.
- **Document preprocessing** (`evidence/preprocess.py` or extend existing): semantic sections,
  financial tables with headers/period alignment/units, footnote linkage, segment disclosure,
  guidance tables, historical comparators, commentary; strip addresses/phones/TOC/legal boilerplate
  /duplicate excerpts (#17). Preserve original docs + provenance.
- **Evidence routing**: role-relevant retrieval + relevance ranking + controlled re-acquisition rather
  than first-N; a "did we already have it?" check before accepting an AI "not available" claim.
- **Acceptance tests**: ADBE FY2027 OCF guidance reaches management+forecasting; NFLX operating-income
  growth outlook reaches guidance; NFLX disclosed drivers reach dependency researcher; period info
  reaches adversarial reviewer.

### C. Financial correctness & freshness
- **Period semantics** on every metric (`annual|quarter|year_to_date|ttm|instant|forecast`);
  `financials._sec_interim_ttm` extended to OCF/capex/DA/SBC/cash-taxes/acquisitions; **no annual
  cash-flow × TTM earnings mixing** (#7). Expose period on each observation; all red-flag/valuation
  consumers read the same reconciled view.
- **Freshness**: detect material post-annual information (8-K 2.02 / 6-K exhibits, earnings releases,
  presentations); reconcile newer results, distinguish audited/unaudited/preliminary; point-in-time
  safe (#6).
- **Integrity**: balance/cash-flow reconciliation, share-count/split, basic vs diluted, ADR, currency,
  debt/lease, preferred, minority, pension, restricted cash, non-operating assets, capitalized
  intangibles, acquisition cash flows, non-recurring; **missing ≠ zero**; zero claim bound requires
  affirmative evidence or immateriality basis (#14).
- **Acceptance**: metamorphic tests — annual+TTM cannot silently mix; missing obs not zero; newer
  release considered; period exposed on metrics.

### D. Classification & business understanding (adopts refactor §3/§4)
- Evidence-grounded, **open-vocabulary** classifier (`analysis/classification.py`): primary/secondary
  activity, sector/industry, revenue model, customers, geo exposure, cost structure, pricing,
  competitive position, capital intensity, leverage, cyclicality, regulation, KPIs, archetype,
  candidate methods. Segment-level support. **Suppliers/customers/technologies/risks never become the
  company's own classification** (#1,#3). Moat claims carry supporting + contradictory evidence.
- Deterministic offline baseline tagged `offline_heuristic`; AI proposals must cite evidence.
- **Acceptance**: reordering sector data cannot change classification; boilerplate cannot create tags;
  unknown sector stays unresolved (never Materials); NFLX≠Adobe classification; unfamiliar business
  → new concept not forced.

### E. Autonomous research & depth control
- Budget-aware loop (`analysis/research_loop.py` or extend existing planner): plan → cached-evidence
  check → propose source requests → policy validate → acquire/preprocess → reconcile → update context
  → new questions → reassess. Stop only on material sufficiency / low value / unavailability / budget
  / safety limits; **record stopping reasons** (#19). Quick/standard/deep differ by objectives/stopping
  criteria, not a fixed call count; depth must not mechanically change the economically appropriate
  horizon.
- **Acceptance**: controlled quick/standard/deep run on same cutoff shows measurable marginal cost and
  benefit; documented stopping reasons.

### F. Management, governance & guidance (wire 7.2E promise ledger)
- Integrate `redflags/promise_ledger`, `governance_fetch` into `analyze`: tenure, turnover, insider
  ownership/trades, compensation vs outcomes, board independence, related-party, capital allocation
  (buybacks/dilution/debt/M&A), guidance ledger (original/revisions/actual/error), and how current
  guidance feeds assumptions + where internal model disagrees (#4,#5).
- **Acceptance**: guidance present in evidence reaches role; NFLX/ADBE guidance surfaced.

### G. Recursive economic dependencies
- Operator-driven decomposition (revenue/cost drivers) from evidence, deterministically validated;
  recursive dependency graph; estimation hierarchy A–F with **A–D attempted before accepting E** for
  material dependencies; no fabricated coefficients; absence ≠ zero exposure (#9).
- **Valuation transmission**: report factor→mechanism→evidence→method→shock→exposure→sensitivity→
  duration→lag→statement→FCFF→intrinsic; lifecycle discovered/supported/quantified/compiled/
  activated/affects-statements/affects-value; audit %-vs-fraction/annualization/currency/scaling
  (#10,#11).
- **Acceptance**: removing a dependency changes only its consumers; shock-sign consistency; larger
  shock consistent; scenario transmission materiality reconciles with valuation.

### H. Macro, sectors, geopolitics & news
- Use dated observations/valid cached conditions; select by economic exposure not listing venue;
  **never silently pick sectors[0]** (#2); correct sector/subsector with explicit unresolved state.
- Genuine company/dependency news research with source reliability labels; distinguish discovery
  snippet vs verified evidence; events with what/when/dates/countries/channels/duration/reversibility/
  valuation impact/monitoring; no boilerplate/addresses as news; disclose no-news gap (#17).
- **Acceptance**: unknown sector unresolved; boilerplate not news; news quality test.

### I. Industry-specific accounting & valuation
- Template library: applicability contracts (adopts refactor §5), required/optional inputs, accounting
  adjustments, refusal conditions, alternatives, uncertainty. Streaming & software mandatory deep-dive:
  reconcile content additions/amortization/cash/liabilities/commitments/tangible capex/working capital
  (#12); ARR/retention/deferred revenue/SBC/repurchases/capitalized software/acquired intangibles/
  negative-reinvestment sustainability (#13).
- **Acceptance**: streaming content investment neither omitted nor double-counted; software negative
  reinvestment justified or refused.

### J. Forecasts, scenarios, uncertainty
- Every material assumption: historical basis, evidence, guidance, peers, mechanism, dependencies,
  confidence, alternatives, evidence IDs, origin. Material departures require explicit mechanism.
  Reject/resolve material challenges (#13).
- **Scenario families**: shared macro, company-specific operating, isolated factor, accounting/model,
  structural. Company bear/bull emerge from research; shared macro not mechanically reordered (#10,#11).
- **Uncertainty**: central vs conditional; operating range; discount-rate sensitivity; terminal
  sensitivity; model disagreement; unresolved claims; AI instability; combined plausible range.
  Sensitivity outcomes reconciled with published range (#16). Coherent joint sensitivity.
- **Reverse DCF** narrative, not raw solver dump.
- **Acceptance**: failed forecast reconstruction cannot silently produce a valuation; range includes
  WACC sensitivity; sensitivity reconciles; replay deterministic.

### K. Peer & external comparison
- Economic similarity (products/customers/model/pricing/growth/capital/profitability/geo/competition);
  baskets: direct competitors, economic peers, financial comps, segment peers; validate share class/
  currency/accounting/period/EV/cap/debt/cash/multiples/outliers; require credible comparables before
  peer valuation (#11 peers like BSQKZ/NETTF). Preserve freeze-before-external.
- **Acceptance**: peer identity/relevance test; insufficient comparables ⇒ no peer value.

### L. Unified red flags & reliability
- Make `invest.redflags` authoritative in `analyze`; remove contradictory legacy diagnostics once
  covered; matching periods, industry applicability, governance, guidance history, evidence-based
  severity, lifecycle, coverage-aware eligibility (#7,#15). Report separately financial-data-quality /
  research-coverage / business-risk / management-risk / model-uncertainty / valuation-confidence /
  attractiveness; unknown ⇒ never excellent (#15). Publication states: complete /
  complete_with_limitations / partial_research / conditional_valuation / valuation_refused /
  insufficient_evidence / failed. Execution success ≠ analytical completeness.
- **Acceptance**: red-flag engines cannot contradict; missing evidence cannot improve confidence;
  statuses distinguish partial vs complete.

### M. Professional report redesign
- Sectioned Markdown (exec summary, business economics, financial analysis, management & governance,
  macro & sector, news & geopolitics, peers, dependencies, forecasts & valuation, market-implied,
  red flags, thesis monitoring, sources & limitations). No raw dicts/internal IDs in prose; clickable
  citations; charts where helpful (revenue/profit, margins, cash conversion, forecast-vs-history,
  sensitivity heatmap, scenario values, dependency graph). Full diagnostics stay in JSON.
  Single-company report has no cross-company reuse section (#18).
- **Acceptance**: report contains no raw Python dict literals/evidence IDs in normal prose; contains
  actual analysis (valuation where supported, dependencies, red flags).

### N. Validation & acceptance
- Before/after NFLX & ADBE across quick/standard/deep at fixed cutoff, decomposed valuation changes.
- ≥6 diverse companies (financial, capital-intensive industrial, commodity, consumer, non-US, unseen
  unusual model), ≥3 unseen/fixtures-free, cold cache. Explicit partial/refused acceptable.
- Metamorphic/regression test suite (see spec N3 list), independent numerical reconstruction of a
  selected valuation and dependency path without importing the functions under test.

## 3. Sequencing & gates

`A → B → C → {D, E, F} → {G, H, I, J, K, L} → M → N`, implemented along the refactor plan's dependency
order where shared. Commit per package; update README/PROGRESS; run full suite + `ruff check` +
`ruff format --check` + unfiltered `pylint` under the test lock. Finish with an independent review
(financial correctness, economic plausibility, evidence propagation, silent fallbacks, units/periods,
artificial completeness, hallucination, generalization) and repair material findings.

## 4. Acceptance definition

The milestone is complete only when `invest analyze` independently produces a coherent, economically
meaningful, transparent, appropriately cautious report for an unfamiliar company, and the before/after
baselines demonstrate the listed defects are resolved with regression tests — not merely when the
work packages have code or the suite passes. Live-AI acceptance experiments that exceed the €5 budget
are reported as outstanding, with all deterministic implementation/testing completed independently.

## 5. Status log

| Package | Status | Notes |
|---|---|---|
| A research context | not started | |
| B evidence propagation | **in progress** | fixes #8 (economic-validation rebuild uses full evidence registry); #4, #5, #17 open (routing/preprocessing) |
| C financial correctness | **in progress** | fixes #7, #14, #6; TTM cash-flow bridging + metric_periods + mixed-period refusal; missing-peer->unbounded claim bounds; newer-earnings-release freshness disclosure. |
| D classification | **done** | fixes #1, #3; evidence-scoped revenue-model classifier + generic economic reconciliation (segment revenue composition, primary-activity narrative, provider/SIC as supporting evidence, customer/supplier/input discrimination, ambiguity+confidence, multi-business secondary archetypes, corroboration guard). Verified on unseen issuers incl. CAT-/ADBE-/NFLX-/LLY-/KO-/MCD-/MELI-style regressions. |
| E research depth | **done** | fixes #19; horizon from business economics, independent of depth; autonomous VOI research loop (`analysis/research_loop.py`) with material stopping criteria; quick/std/deep differ by objectives/thresholds. |
| F management/guidance | **done** | fixes #4, #5; `analysis/guidance.py` builds structured guidance from the promise ledger, credibility (Laplace-smoothed hit rate), assumption hints, agree/differ/incomparable vs the model, and management-quality; wired into analyze_ticker. |
| G dependencies | **in progress** | fixes #10, #11 (scenario transmission now material; overlay applies alongside schedule). Canonical-factor channel reconciliation (R1). #9 (A-D before E): research loop + estimation hierarchy improved; residual A–D-before-E enforcement tracked. |
| H macro/sector/news | **in progress** | fixes #2 (sector) and #17; structured news evidence assessment (`analysis/news.py`, source tiers, corroboration, numeric_use_allowed=false) and company-specific geopolitical exposure (`analysis/geopolitical.py`). RSS news bodies limited at cutoff (disclosed). |
| I accounting/valuation | **done** | fixes #12, #13; accounting bridge propagates into FCFF (verified via `verify_accounting_bridge_effect` counterfactual: bridged-vs-unbridged FCFF delta, `verification_failed` if zero). |
| J forecasts/uncertainty | **in progress** | fixes #16 (valuation range reconciles with WACC/terminal sensitivity); R1 mechanism reconciliation; operating-driver forecast integration. |
| K peers | **done** | economic peer validation gate (`peers.assess_economic_similarity`/`validate_peer_baskets`): SIC/industry/size alone insufficient; fabricated fallback removed; dissimilar peers excluded from beta/multiples. |
| L red flags | **in progress** | fixes #15; coverage-aware business risk; 7.2E authoritative in report (R6). Red-flag coverage remains partial (~16–31%) at SEC-only acquisition. |
| M report | **in progress** | fixes #18 (readable status/coverage header; no raw dict/tuple dumps); guidance/geopolitical/news blocks surfaced. Full 13-section redesign + charts tracked. |
| N validation | **done (with disclosed limitations)** | runner `scripts/run_package_n.py`; NFLX/ADBE quick/std/deep + 6 diverse (≥3 unseen); acceptance + attribution in `docs/audit/m7_2g_package_n_acceptance.md`. |

## 6. Post-review acceptance requirements (independent review through 5f50f5e)

The following are additional acceptance requirements layered on the milestone, tracked here.

| # | Requirement | Status |
|---|---|---|
| R1 | Mechanism-level overlay vs dependency reconciliation (not winner-takes-all), decompositions, lifecycle alignment. | **DONE** — canonical-factor channel identity (factor × mechanism × exposure/segment × timing × accounting basis) replaces line-name matching; independent mechanisms on the same line preserved, same mechanism across lines de-duplicated; unresolved identity disclosed (`double_count_status="unresolved"`) with independent-vs-deduplicated deltas, never claiming proven elimination. 10 mechanism tests (`test_mechanism_reconciliation.py`). |
| R2/R3a | Production macro/sector acquisition + fallback hierarchy (no case-study fixtures in production). | **DONE** — conditions/production.py live FRED+ETF; evidence fallback = cache/live/alt-provider/stale/unavailable (never fixtures). |
| R3 | Structured guidance extraction + 7.2E promise-ledger integration reaching all roles with agree/differ/incomparable vs guidance. | **DONE** — `analysis/guidance.py` reuses the promise ledger; credibility + assumption hints reach the forecast proposer; post-valuation agree/differ/incomparable comparison never forces the model; management quality derived from ledger hit rate; structured block replaces the unstructured research guidance. |
| R4 | Financial freshness must update the analytical baseline (preliminary/unaudited reconciliation), not just disclose. | **DONE** — `_parse_earnings_release_bridge` deterministically parses a post-anchor 8-K/6-K 2.02 release and bridges a preliminary/unaudited TTM into actuals (metric_periods `ttm_preliminary`), point-in-time safe, audited anchor preserved, material discrepancies flagged; disclose-only retained on parse failure. |
| R5 | Report the reconciled uncertainty ranges (operating scenario, method, sensitivity, claim, combined) in the Markdown exec summary; include claim-bound endpoints; not presented as statistical CI. | **DONE** — plausible range reconciles WACC/terminal sensitivity; surfaced in the report (earlier commit). |
| R6 | Make 7.2E red-flag service authoritative; retire/migrate legacy `_red_flags` consumption; no competing conclusions; consistent periods/severity/coverage/eligibility. | **DONE** — 7.2E red-flag service authoritative in the report; coverage-aware business risk; unknown never "low". |
| R7 | Forecast validation distinguishes recoverable warnings from material failures → repair/conditional/refusal (not silent success). | **DONE** — forecast reconstruction failure is material (conditional/refusal), not a silent warning. |
| R8 | Verify classify_company propagation (sector, conditions, model, red-flag scopes, peers, dependencies, drivers, template, forecast); make classify_company & classify_business consistent, not competing; remove evidence.py first-sector fallback. | **DONE** — classification consistency + no first-sector fallback; confidence/ambiguity/secondary/segment_financials propagate into profile+market; corroboration guard prevents forced specialized labels. |
| R9 | Preserve remaining objectives (research loop, operating drivers, content/software accounting, peer discovery, geopolitics, news, quick/std/deep, unseen generalization) — demonstrate via real end-to-end results. | **DONE (deterministic) + demonstrated** — `research_loop` (VOI stopping), `operating_drivers` (volume×price, refusal-honest), `peers.assess_economic_similarity` gate (SIC/size alone insufficient, fabricated fallback removed), `geopolitical` (structured exposure, HQ≠revenue), `news` (evidence-quality verdicts, numeric_use_allowed=false), `verify_accounting_bridge_effect` (counterfactual FCFF proof). Package N: NFLX/ADBE quick/std/deep + 6 diverse incl ≥3 unseen; see `docs/audit/m7_2g_package_n_acceptance.md`. Outstanding (disclosed): guidance/news/geography refusals at the chosen cutoff; JPM/MCD valuation refusals for missing specialized inputs. |

Post-review landing: R2, R3, R4, R5, R6, R7, R8, R9 and Objective 1 (generic classification reconciliation)
and Objective 2 (R1 canonical-factor reconciliation) committed. Package N acceptance recorded in
`docs/audit/m7_2g_package_n_acceptance.md`.

## 7. 7.2G.2 — evidence ownership, semantic guidance, content accounting, classification generalization

Continuation of 7.2G after the 7.2G.1 acceptance. Work packages (each a commit, all green):

- **#1 Evidence ownership/scope** (`analysis/evidence_scope.py`): deterministic
  ownership (subject/peer/industry-benchmark/macro/external) + scope (consolidated/segment/subsidiary/
  instrument). Peer/foreign/unknown records can never become subject metrics. Affirmative ownership is
  required (company_id == subject, or a truly global/issuer-owned kind without a conflicting owner); scope
  keywords only refine an already-subject record. Enforced in operating drivers, guidance and the shared
  ledger boundary (raw evidence + explicit disclosures filtered; unresolved subject refused).
- **#2 Semantic guidance** (`redflags/promise_ledger.py`, `analysis/guidance.py`, `redflags/ledger.py`):
  typed change_type (level/growth_reported/growth_fx_neutral/pp_change/bps_impact/relative_change/
  prior_guidance_revision/consensus_comparison/...); FX-neutral vs reported growth separated (both-side and
  comma qualifiers); non-GAAP never reconciled/comparable to GAAP actuals/forecast; commitment identity
  includes accounting/FX basis; one-sided "below" revisions are None-safe; colon-split keeps context;
  FX-neutral levels surfaced as incomparable (not dropped); `midpoint_bias` suppressed on mismatch.
- **#3 Monetary-unit normalization + financial-vs-operating separation** (`analysis/operating_drivers.py`):
  values carry value_scale/currency/period_type; unscaled absolutes are partial not validated; consolidated
  revenue is a financial observation, not an operating KPI (counts block surfaced).
- **#4 Content/software accounting** (`analysis/accounting.py`, `analysis/financials.py`,
  `valuation/forecasting.py`, `valuation/inputs.py`, `analysis/orchestrator.py`): table-aware extraction;
  reconciliation identity `additions − increase_in_liabilities (+adjustments) ≈ cash paid` (amortization
  removed from the identity); **affirmative overlap evidence required** (else refuse); FX-translated content
  observations; reconciled bridge **propagates into FCFF** (verified −90 delta, lower intrinsic value, no
  double count) and is **reverted if verification against the final assumptions fails**.
- **Objective 1 generalization** (`analysis/classification.py`): incidental software does not make a
  manufacturer SaaS; metadata-only specialized labels stay unresolved; consumer "equipment" is not
  industrial; commodity revenue composition dominates and is depth-stable; labels serialized as clean
  strings. Verified on unseen GE (→industrial_equipment), DE (→industrial_equipment, graceful refusal),
  NKE (→consumer_staples), FCX (→stable commodity_producer), AIG (→insurer), NVS (→pharmaceuticals).
- **Robustness** (`analysis/orchestrator.py`): a missing required valuation input degrades to an explicit
  refusal (research retained) instead of aborting; conversion narrowed to recognised missing-input errors.

Acceptance record: `docs/audit/m7_2g2_acceptance.md` (Package N matrix, post-fix re-verification, three
independent reviews + repairs, ten verifications, budget ≈ €4.94/€5, honest limitations). All six diverse
issuers are genuinely unseen; Caterpillar is excluded from the unseen count. Isolated from 7.3.1; no 7.3.
