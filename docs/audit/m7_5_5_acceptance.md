# Milestone 7.5.5 — Acceptance report

**Status:** implemented, executed, independently verified (40/41 checks pass, 1 transparent warning, 0 failures). **No trade or order was placed.** Production publication/allocation safeguards remained active.

- Analytical cutoff: **2026-12-26T19:20:00Z**
- Frozen snapshot sha256: `52eeaa1f588c4e52795f906ebc5c644b717a101336e8ecd14c5ce8e4071f76d5`
- Manifest sha256: `45708a4031fd9feb26b403ad39393fd59d84e1a27a2efe4856c01c96663d45e7` (immutable; base git commit at freeze 9b69edd73f1fd16a90a4d64eb8b47025ddfee893)
- Private investor report: `.cache/reports/portfolio/7_5_5/portfolio_research.md`, `.json`, `.xlsx` (gitignored; contains portfolio identities/weights/amounts). Committed audit docs contain only aggregate counts/percentages and public company research topics.

## 1. Scope and what changed

Implemented all four WP1 production corrections with generic logic and new tests; froze an authoritative real-portfolio experiment; ran checkpoints A–F; acquired free primary evidence; executed bounded public-evidence research actions; produced a private investor report; and independently verified numbers, evidence citations, privacy and warm-cache behavior.

**Production files changed:** `src/invest/dependencies/model.py`, `src/invest/dependencies/estimation.py`, `src/invest/analysis/disclosed_sensitivities.py`, `src/invest/analysis/event_financial_integration.py`, `src/invest/analysis/dependencies.py`; new `src/invest/analysis/fiscal_calendar.py` plus small integrations in `src/invest/analysis/guidance.py`, `financials.py`, `reporting.py`; `src/invest/analysis/news.py`, `event_sources.py`, `event_understanding.py`, `event_registry.py`, `event_intelligence.py`, `event_duration.py`. New tests: `tests/analysis/test_m7_5_5_sensitivity_period.py` (24), `test_m7_5_5_fiscal_calendar.py` (18), `test_m7_5_5_news_followup.py` (11). Experiment tooling and audit scripts live under `docs/audit/m7_5_5_*.py`.

## 2. WP1 corrections (verified numbers)

| Correction | Result | Evidence |
| --- | --- | --- |
| WP1.1 XOM sensitivity period basis | Explicit `period_basis` end-to-end; fragile magnitude heuristic deleted; $5/bbl sustained 12m = **$3,500m** annual after-tax (6m $1,750m; 3m $875m; 24/36m $3,500m each year flagged extrapolation beyond 12m); disclosed/native paths identical; no double-counting | Cached 10-K annual $700m per $1/bbl; 24 regression tests |
| WP1.2 Adobe fiscal calendar | Disclosure applies to **FY2027** (53 weeks, extra week in Q1, ~$520m), not FY2026; reported FY2027 growth at guidance midpoint **5.10%** vs comparable 52-week **3.15%** (extra week ≈1.95pp); reported guidance not rewritten; generic extractor with no Adobe-specific logic | Cached SEC Exhibit 99.1; 18 tests |
| WP1.3 Material headline follow-up | Bounded outcome ladder; no auto-promotion; 5 previously missed leads re-evaluated without label changes: **2 Adobe leads confirmed** from cached primary SEC exhibit, **3 Netflix World Cup leads remain `insufficient_evidence`** with explicit `accessible_but_not_acquired` / `missing_source_routing` / entity-relevance reasons | Frozen benchmark labels unchanged; 11 tests |
| WP1.4 Residual event quality | Materiality phrase matching (no token fragments); first version is non-material timeline; explicit customer relationship basis (factor IDs not customers); no invented duration milestones; unknown stays unknown | Generic fixes + tests |

Full audit: `docs/audit/m7_5_5_financial_quality.md` / `.json`.

## 3. Progressive experiment A–F (sanitized aggregate)

| Checkpoint | Incremental AI € (actual ledger) | Cumulative AI € | Statements usable | Guidance evidence | Publishable valuations | Allocation eligible | Quantified dependencies | New verified facts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 0.0000 | 0.0000 | 41 | 5 | 5 | 0 | 10 | 0 |
| B | 0.0000 | 0.0000 | 41 | 11 | 5 | 0 | 10 | 41 |
| C | 0.0574 | 0.0574 | 41 | 11 | 5 | 0 | 10 | 16 |
| D | 0.0350 | 0.0924 | 41 | 11 | 5 | 0 | 10 | 14 |
| E | 0.0443 | 0.1368 | 41 | 11 | 5 | 0 | 10 | 4 |
| F | 0.0000 | 0.1368 | 41 | 11 | 5 | 0 | 10 | 0 |

- **A (zero cost):** offline replay of current production on the frozen snapshot. 47 research-eligible issuers; 10 full research, 34 statements-only, 3 missing; 41 usable statements (87.2%); 34 interim/TTM usable; 5 publishable valuations (23.1% of research-eligible NAV); 0 allocation-eligible; 10 quantified dependency graphs.
- **B (€0 AI, free SEC acquisition):** 6/6 guidance targets returned disclosures; 24 guidance excerpts, 41 structured commitments, 49 cached HTTP response bodies (9.92 MB); guidance coverage 5→11 issuers (23.4% of issuers; 30.5% of research-eligible NAV). 3 missing international issuers attempted with free routes: 0 acquired (identity collision, ESEF source/format unavailable, exempt non-filer). Publishable valuations/allocation unchanged.
- **C (€0.0574):** 3 bounded actions (Adobe guidance/forecast, VICI REIT economics, UNH medical-cost evidence). Findings separated reported facts from inferences/unknowns; one first attempt truncated by reasoning-token cap was retried with larger allowance and transparently retained.
- **D (€0.0350):** 3 actions (ASML export controls/customers, Netflix content/sports obligations, Coca-Cola management/capital allocation). ASML action was re-run with the cached Federal Register export-control rule included; Netflix action confirmed no supplied evidence for a World Cup contract; all shortcomings recorded as unresolved rather than invented.
- **E (€0.0443):** 2 actions (Alphabet valuation-gap sensitivity; Broadcom concentration/red-flag/allocation blockers). Alphabet action was re-run with complete cached production valuation outputs/assumptions; it identified low-confidence terminal value/capex/growth/share-count assumptions while explicitly not asserting the market is wrong.
- **F (€0):** no additional paid actions; marginal value below cost because remaining gaps are structural (full research depth, claim-bounds packaging, source access), not single-question gaps. Warm-cache replay and verification were zero-cost.

Full evidence/action costs: `docs/audit/m7_5_5_progressive_experiment.json` and `docs/audit/m7_5_5_cost_benefit.md`.

## 4. Financial quality, guidance and valuation findings

- **Evidence depth:** 41/47 statements usable (87.2%), but reconciliation grades are D=38, E=1, none=8; only 4 flagged reconciled. Capital claims are strongest for cash/shares and weakest for minority interest (missing/unresolved 25/47) and preferred equity (21/47).
- **Guidance/forecast:** only 10 full-research documents carry independent forecasts/management evidence; guidance evidence now covers 11/47 issuers after free acquisition. Adobe reported vs comparable 52-week growth is kept separate. 4 full-research documents carry an obviously wrong generic automotive-manufacturer label; valuation methodology uses the statement-completeness archetype, but label leakage remains a reporting/data-quality defect.
- **Valuations:** 5 publishable independent valuations (10.6% of issuers; 23.1% of research-eligible NAV), 5 diagnostic/withheld; median absolute base-vs-market gap among publishable 34.0%, 2 issuers with |gap| ≥40%, 0 valuation-currency/market mismatches. Large DCF gaps are assumption-sensitive (terminal value, capex/growth/margins/share count); they are not evidence the market is wrong. All publishable expected returns are conditional/price-only with distributions unavailable; allocation eligibility is 0 because publication permission is not allocation permission.
- **Expected-return verification warning:** one publishable conditional expected return lies above its reported upside bound (both negative); bound ordering/definition needs review. Allocation eligibility remains 0, so no automated action consumes it.
- **Prior 10-vs-current-5 publishable:** earlier frozen report recorded 10; current verified snapshot/report shows 5 publishable + 5 withheld by claim-bounds/conditional-claim-bridge validation. The audit did not isolate the exact causal split; the current numbers are authoritative for this milestone.

## 5. Public research actions — content summary

| Action | Checkpoint | Topic | Actual € | Key supported conclusion (short) | Main unresolved question (short) |
| --- | --- | --- | ---: | --- | --- |
| C1_adbe_guidance_forecast_reconciliation | C | ADBE | 0.0351 | Management’s outlook and expected ARR deceleration are materially below the independent forecast; guidance is an expectation, not an actual result. [EVENT_53dc0cdf4216_0, EVENT_53dc0cdf4216_2] | What tolerance around 11.3% defines success, and does the forecast include the 53rd week? |
| C2_vici_reit_economics | C | VICI | 0.0118 | Contractual lease income and AFFO are disclosed, but the excerpts do not establish the durability or collectability of the overall rent stream. [FILING_VICI_679fcb1a_0, FILING_VICI_92b8c7d1_0] | What are the largest tenants’ and properties’ rent shares, tenant coverage, collections, lease terms and escalators? |
| C3_unh_medical_cost_trend | C | UNH | 0.0105 | Aggregate medical costs rose substantially in 2025, and management reported increased care patterns and unit costs; the evidence does not quantify their separate contributions. [FILING_UNH_36c52128_1, FILING_UNH_b56ae990_0] | What were the medical loss ratios, premium revenues and per-member cost trends by period and product? |
| D1_asml_export_customers | D | ASML | 0.0160 | The evidence establishes reported Q3 results and full-year guidance, but does not quantify export-control, China, customer or backlog exposure. [RES_SEC_ASML_6K_2026-10-14_0_19ec0386] | Which ASML products, components or technology, if any, fall within the cited controls, and which transactions require licenses? |
| D2_nflx_content_obligations | D | NFLX | 0.0098 | Reported Q3 growth and retention were favorable, but the supplied evidence cannot attribute those outcomes to specific titles or events, or quantify individual growth drivers. [RES_8K_NFLX_2026-10-20_0_7983d09a] | What are the amounts, payment dates, territories and contractual conditions of any sports or live-event rights? |
| D3_ko_management_capital | D | KO | 0.0092 | Reported quarterly growth and comparable margin expansion were supported by volume, organic revenue growth and currency tailwinds; higher marketing and operating expenses were offsets. [FILING_KO_9fb0945d_0] | What are the updated full-year guidance ranges, assumptions and changes from prior guidance? [FILING_KO_9fb0945d_1] |
| E1_goog_valuation_gap | E | GOOG | 0.0348 | The gap is sensitive to poorly disclosed terminal assumptions and to low-confidence forecasts; the evidence does not identify a single explanation for the observed price. [VALUATION_MODEL_GOOG] | What are the base terminal growth rate, terminal cash-flow normalization, and exact definition of terminal-value share? [VALUATION_MODEL_GOOG] |
| E2_avgo_red_flags_allocation | E | AVGO | 0.0096 | Customer concentration is material, but the distributor and end-customer measures describe different exposures and cannot be summed. [RES_SEC_AVGO_10K_2026-12-16_2_8a518cf0] | How concentrated are sales among individual end customers, and how comparable are the changing top-five groups? |

All actions cited only supplied evidence IDs; no portfolio data was sent. Full findings/conclusions/counterevidence are in the private report and private action records.

## 6. Macroeconomic, sector, exposure and scenario context

- **Macro status `ok_with_stale`:** US headline CPI 3.73% YoY (date 2026-11-01), core CPI 2.93%, unemployment 4.0%, industrial production 1.84% YoY, consumer sentiment 51.5. Global: 10y-2y curve 0.17pp, 10y real yield 2.86%, HY spread 3.58%, NFCI -0.438, Brent $86.64. Stale series: CPIAUCSL, CPILFESL, INDPRO, PAYEMS, PCEC96, RSAFS, UMCSENT, UNRATE; missing: none.
- **Sector view (`price_only_cached_proxy_view`, price-only proxy):** 11 US sector ETF proxies over ~1-year cached history; SPY 12m 6.4%, 1m 1.7%. Best 12m: Energy 38.7% (relative 32.3pp); worst: Consumer Discretionary -3.4% (relative -9.8pp). Operating/valuation cycle views are unavailable; no sector-rotation call is made.
- **Factor exposures (allocated % NAV, aggregate):** Consumer demand 48.5% (51 positions); Interest rates 18.8% (13 positions); AI infrastructure expenditure 10.7% (30 positions); dynamic:crypto 7.6% (4 positions); Inflation 4.6% (6 positions); Oil and energy 3.3% (6 positions); Supply-chain disruptions 2.6% (9 positions); Foreign exchange 0.5% (2 positions). These are mapped factor exposures, not economic truth for unmapped positions.
- **Shared dependencies:** quantified graphs for 10/47 issuers (21.3%; 46.3% of research-eligible NAV). Coverage is not portfolio-wide; statements-only issuers lack quantified graphs.
- **Hypothetical stress scenarios (production mapped estimates, not forecasts):** global equity -20% → 18.73% NAV loss; global recession → 23.41%; stagflation → 14.04%; cryptocurrency -60% → 0.41%. AI capex contraction, oil +50%, rates +100bp, Taiwan disruption and semiconductor -40% report 0% computed loss but 8.88–38.31% NAV unresolved exposure — treated as not computable, not zero risk. Double-counting/default correlations are limitations of the stress engine.

## 7. Costs, warm-cache results and verification

- **AI spend:** €0.136752 of €5.00 cap (2.70%); ledger baseline €3.804345 → final €3.941097; 8 completed actions, 0 failures; 66 findings (34 facts), 18 supported conclusions. The €0.050063 difference between actual ledger and latest successful-call records is failed/truncated/superseded attempt cost, retained transparently.
- **Free acquisition:** €0; 24 guidance excerpts, 41 structured commitments, 49 cached SEC HTTP response bodies, 9.92 MB. No paid source substituted for missing international sources.
- **Warm cache:** 6/8 actions replayed with exact identical outputs at €0 incremental AI (saving €0.064329); 2 early actions lacked persisted evidence snapshots and were safely skipped. Local result cache calls 6; provider prompt-cache calls 0. Production report warm replay: 20.06 s offline, 0 AI calls, identical summary and publishable count.
- **Independent verification:** 40/41 pass, 1 warning, 0 fail. Passed checks cover manifest/snapshot hashes, denominator reconciliation, matrix recomputation, valuation-gap arithmetic, WACC recomputation, stress percentages, XOM/Adobe arithmetic, acquisition counts, AI evidence-citation/privacy, warm-cache identity, artifact integrity and gitignore privacy. Warning: one conditional expected return outside reported downside/upside bounds (generic description; no private issuer identity in this document).
- **Tests:** new targeted tests 53 OK; full offline suite `scripts/run-tests.sh -j 8` 186 modules OK after WP1. Ruff checks pass on new/changed files; `src/invest/analysis/dependencies.py` has pre-existing format drift left untouched beyond the two-line propagation change.

## 8. Usefulness verdict and honest limitations

**Useful for:** diagnosing why the portfolio is not decision-ready, prioritizing evidence work, proving fixed financial-calculation bugs, recovering real primary evidence at zero cost, separating verified observations from conditional inferences, and providing a private report that is explicit about unknowns and safeguards.

**Not sufficient for:** automatic allocation or trade execution. Only 10/47 issuers have full research, 5/47 publishable valuations, 0 allocation eligibility; many statements lack reconciliation; sector/macro inputs are stale or price-only; key scenarios have large unresolved exposure; several research conclusions are single-call evidence-grounded AI outputs, not human-verified investment theses.

**Residual limitations:** statements-only depth; claim-bounds packaging; 4 misclassified business labels; international source access; minority/preferred claim gaps; one expected-return bound-ordering warning; stale macro series and incomplete sector builder; no live news-feed quality proof; stress double-counting/unknown correlations; single snapshot; no repeat live AI due cost discipline. AI did not create new publishable valuations or change production gates.

## 9. Next priorities and reproduction

See `docs/audit/m7_5_5_remaining_priorities.md`. Top three: convert statements-only coverage to full research; repair claim-bounds packaging for withheld full-research valuations; review allocation safeguards and the one expected-return bound inconsistency without weakening protection.

**Reproduce (offline, no network/AI):**

```bash
scripts/run-tests.sh -j 8
.venv/bin/python docs/audit/m7_5_5_build_report.py
.venv/bin/python docs/audit/m7_5_5_verify.py
.venv/bin/python docs/audit/m7_5_5_warm_cache.py
```

Manifest, snapshot, checkpoint summaries, private report and AI action evidence are under `.cache/rebuild/portfolio/m7_5_5/` and `.cache/reports/portfolio/7_5_5/` (gitignored). Committed audit files contain no private holdings, issuer weights, balances or account identifiers.
