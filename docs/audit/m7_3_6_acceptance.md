# Milestone 7.3.6 — Acceptance report

**Branch:** `feat/autonomous-financial-research`
**Frozen implementation commit (evaluated by holdout/depth):** `63ee39c7c7ad9d6f866e91e384558354d4d2901f` (diff vs main SHA-256 `bb70c8b7deaeb7af9f405340a1b5fb223dbe90e9e5a96f2264327561c1bd0b90`)
**As-of cutoff used in experiments:** `2026-12-20T00:00:00Z`
**Working tree:** implementation + tests + audit artifacts only; no production code changed after the holdout freeze.

## Outcome statement

The milestone's production implementation is in place across the vertical slice: sourced inline-XBRL evidence, accounting determinations, broader operating KPIs and guidance-anchored driver forecasts, dependency transmission with lifecycle reasons and isolated sensitivities, SEC guidance acquisition and bounded research adapters, economic peer/news/geopolitical research, classification guards and the expanded fundamental report. Full automated validation is green (141 modules) and offline replay reproduces live results identically at sub-4-second runtime.

**Acceptance is qualified/partial, not unqualified:** the blind holdout and independent benchmark evaluation exposed material breadth/consistency failures that are recorded below and were intentionally not patched after the frozen holdout began. The implementation is trustworthy within its explicit refusals and sourced evidence paths, but it is suitable for research triage only, not standalone valuation or point-in-time benchmarking. It does not yet deliver uniform analytical quality across archetypes, foreign private issuers, deeper research histories or REIT valuation.

## Deliverables

| Deliverable | Location |
|---|---|
| Persisted milestone specification | `docs/02_development_plan/milestone_7.3.6.md` |
| Independent benchmark reference record (frozen, 8 companies, 153 items) | `docs/audit/m7_3_6_research_benchmark.json` / `.md` (fingerprint `8b28069…921f`) |
| Phase A gap analysis | `docs/audit/m7_3_6_phase_a_gap_analysis.md` |
| Benchmark evaluation of production outputs | `docs/audit/m7_3_6_benchmark_evaluation.json` / `.md` |
| Depth evaluation quick/standard/deep | `docs/audit/m7_3_6_depth_evaluation.json` / `.md` |
| Holdout selection + frozen rule | `docs/audit/m7_3_6_holdout_selection.md` |
| Holdout results (original failures retained) | `docs/audit/m7_3_6_holdout_results.json` / `.md` |
| Rendered holdout reports | `docs/audit/m7_3_6_holdout_unh.md`, `_de.md`, `_tsm.md` (VICI failed pre-report) |
| Cost/runtime/cache audit | `docs/audit/m7_3_6_cost_runtime_cache_audit.json` / `.md` |
| Independent code review + resolution log | `docs/audit/m7_3_6_code_review_resolution.md` |
| Independent financial review of outputs | `docs/audit/m7_3_6_independent_review.md` |
| Implementation commits | 8 coherent work-package commits on branch ending at freeze commit |

## Implemented work packages

1. **Inline XBRL & accounting acquisition** — generic inline-XBRL parser (units, scale, sign, periods, duration-aware annual anchor, dimensional business/geography segments, conflict rejection, availability gating), integration into company inputs for 10-K/20-F plus cached filings, content observation acquisition (NFLX additions/amortization/liabilities/assets/shared value), software/intangibles/RPO/R&D observations and evidence-grounded content/software bridge determinations; capex decomposition invariant and table-parser issue supersession.
2. **Operating drivers & forecasts** — generic KPI kind/alias expansion across streaming, software, airlines, energy, semiconductors, banks and REITs; structured/earnings guidance and validated individual drivers now anchor revenue/margin paths; partial-horizon guidance extrapolated only under an explicit documented policy; internal gaps, quarterly-only paths and unweighted single-segment guidance refused.
3. **Dependencies** — canonical basis compatibility aliases (index level/spot), FRED baseline acquisition at all depths, explicit per-edge lifecycle with blocked reasons, double-count exclusion for derived identity propagation, isolated sensitivities for every quantified dependency, shared-factor transmission verified (NFLX/ADBE/ASML/TSM/SAP/XOM).
4. **Guidance & research loop** — bounded SEC 8-K Item 2.02 / 6-K earnings-release acquisition with point-in-time bounds, point-in-time XBRL actual reconciliation (including fiscal-quarter mapping), actual-vs-target narrative separation, range/unit/FX/non-GAAP/customer-group handling, same-publication replacement preserving revisions, credibility threshold, and callable bounded adapters for guidance, KPI/segment re-extraction, geopolitics, news and corroboration; remaining-question reasons and next sources retained.
5. **Peers, news, geopolitics** — economic peer baskets (business similarity, size matched, operating competitors, analogues, valuation/cost-of-capital eligibility, growth/capital intensity), rationale/refusals, period/FX/ADS flags, peer double-count fix; issuer-owned primary evidence relevance, dated verification, materiality-ranked events with discovery-only invariants; geography share extraction with period-aligned reconciliation, North America/Other/ISO updates and scoped counterevidence.
6. **Classification & reporting** — segment-classification requires strong mechanism signals (prevents ADBE "Digital Media" misclassifying as streaming); report now renders 25 sections covering the required topics with explicit absences, accounting determinations, KPI evolution, lifecycle blocking reasons, assumptions, reverse DCF, scenarios, cross-checks and remaining research agenda.
7. **Orchestrator integration** — segment/geography period alignment and unreconciled gating, inline evidence merge before dependencies, guidance adapter fallback/budget clamp, news primary evidence wiring, dependency summary lifecycle passthrough, operating-driver forecast provenance in result JSON.

## Validation results

| Validation | Result |
|---|---|
| L1 targeted tests | e.g. 74 operating-driver tests 0.23 s; all new/affected modules pass |
| L2 isolated report regeneration | 0.03 s |
| L3 offline replay | NFLX 2.72 s, ADBE 3.27 s, zero paid calls; base value/archetype/segments/dependencies/news identical to live |
| L4 full regression | 141 modules, 24 workers, 7.4 s — all OK |
| Lint | `ruff check` clean on changed modules |
| Live L5 experiments | 7.3.6 spend €2.3028 of €10 experiment budget; 194 paid calls, rest cached; caches preserved (no deletions) |

Measured production highlights (same cutoff):
- **NFLX quick/deep**: 4 geography regions summing 100% (FY2025), content additions 17,096.6m/amortization 16,422.2m/liabilities/assets acquired with explicit refusal reasons for cash-paid inference/D&A overlap, guidance 10 quick → 22 deep with evaluated credibility at standard/deep, 3 → 10 verified news events, USD dependency transmits to statements and valuation (1 quick → 3 deep).
- **ADBE quick**: Digital Media 17,649m / Digital Experience 5,864m / Publishing & Advertising 256m; geography 100% (FY2025); software determination no incremental adjustment; 44 guidance commitments incl. FY2026 26.50–26.60B / FY2027 27.90–28.10B and customer-group subscription splits; driver forecast applies 11.7% then explicitly extrapolated 5.46%; 3 verified news events; dependency transmits.
- **NFLX/ADBE quick framed fundamental values** changed from baseline only through sourced assumptions (e.g. ADBE base value ~$310/share; NFLX ~$50/share); both remain independent frozen-before-external outputs.

## Original failures recorded (not repaired after freeze)

### Blind holdout (UNH, DE, TSM, VICI; fresh isolated caches)
- **UNH (partial)**: canonical archetype `bank` instead of managed-care insurer; 4 sourced business segments (UnitedHealthcare 342,730m; OptumHealth 36,869m; Optum Insight 6,369m; Optum Rx 57,679m) but SOTP refused because spacing/camel-case segment names failed to match AI hints; no geography/guidance/news; driver forecast refused.
- **DE (partial)**: 4 sourced segments (Production & Precision Agriculture 16,101m; Small Ag & Turf 11,964m; Construction & Forestry 14,115m; Financial Services 6,028m) but SOTP refused for the same name-normalization reason; geography US 53.7%/Europe 14.8%/Latin America 10.7% sums to 79.2% without an explicit remainder; guidance only 1 quarterly commitment (driver refused on quarterly period); no dependency valuation transmission.
- **TSM (complete report but weak coverage)**: canonical archetype `other` instead of semiconductor foundry; no segment/geography/guidance extraction (20-F/6-K coverage gap); drivers 0 (customers KPI refused); verified news 0; one dependency transmits to statements/valuation; ADS ratio 5.0 verified.
- **VICI (failed)**: crashed with `KeyError: 'affo_multiple'` during REIT valuation; no report produced.

### Benchmark group A (8 companies, quick production)
- **O** failed with the same `KeyError: 'affo_multiple'` (second independent confirmation of REIT valuation defect).
- **XOM / DAL / ASML / JPM / SAP**: complete/partial reports with matrix above; key failures include XOM `industrial_equipment` rather than commodity producer and no business segments/geography/guidance; DAL canonical `commodity_producer` rather than airline and no ASM/RPM/yield/fuel/guidance KPIs; ASML only 12.5% geography coverage (ISO codes not canonicalized), no business segments, single guidance point broadcast as 34.7% growth for all 7 years; JPM canonical `other` with no bank metrics/segments/geography; SAP recognised software but no segments/geography/guidance/cloud backlog metrics from 20-F/6-K.
- **NFLX / ADBE** gaps: NFLX content FCFF bridge refused (no independent cash-paid tag; D&A overlap unproven), noisy non-target guidance commitments (e.g. −1.2% margin, 12.9B FX-neutral); ADBE depth regression (standard/deep guidance 1 commitment vs quick 44 and news verified 0 vs 3), SOTP only at deep.

### Independent financial review findings (frozen outputs; full log in `m7_3_6_independent_review.md`)
- **The independent reviewer's verdict is: do not claim financial-quality completion.** Outputs are useful as research leads, not decision-grade valuations or proof of benchmark coverage.
- **TSM (Blocker):** $149.31 is reproducible but not economically bounded — capex and D&A assumed at 5% of sales for six years vs 20-F capex NT$1.272T on NT$3.809T sales (33.4%) and 2026 capex outlook US$52–56B while revenue grows 15.5%. Raw result assigns 100% U.S. domicile country risk to the Taiwanese issuer, labels USD-translated statements as TWD; missing Q4 revenue guidance $52.3–54.3B existed in the cached October 6-K.
- **Deere (High):** $12.115B reported Q4 actual was mislabeled as pending guidance; genuine FY27 net-income guidance $4.50–5.25B was missed; stale $32.888B debt bound conflicts with $61.217B consolidated borrowings; the 20.8% geography remainder is disclosed in the 10-K six-region table ($47.704B) but was omitted by extraction.
- **Guidance anchoring (High):** ASML €44–45B parsed as €44–44B, 34.7% applied to TTM base for seven years; ADBE 11.7% applied to $25.970B TTM base yielded $29.009B year-one vs $26.55B guidance midpoint (FY26 actual $26.642B already available at cutoff).
- **Benchmark alignment overstatement (High, corrected in artifacts):** JPM actually has ~$97.2B NII ex-Markets and ~$108.6B adjusted expense guidance in the benchmark; NFLX 32.6% margin is a Q2 forecast vs October FY26 outlook 31.5%; NFLX deep credibility 0.1 is unreliable due an 8.0M paid-net-additions excerpt scored against a missed FY24 revenue target; the $2.8B WBD termination fee is not among top verified events and normalization is not established.
- **Point-in-time:** holdout quotes retrieved 2026-12-25 were observed 2026-12-18 (verified), so the price itself is not look-ahead; retrieval after cutoff remains disclosed. Full point-in-time integrity, all citations and end-to-end valuation correctness remain unverified.
- **Evidence status:** holdout produced one complete report (TSM), two partial (UNH, DE) and one failure (VICI), not three independently verified financial analyses. Item-level denominators for specified coverage/accuracy targets are absent.
- No fabrication of underlying issuer statements was found; missing/unknown items are generally refused honestly. Summary wording errors (DE dependency count, "every company") and overly positive JPM/NFLX matches were corrected.

### Depth evaluation anomalies
- ADBE standard/deep are non-monotonic versus quick because an upfront 8-K exhibit marked guidance "available" before broader history acquisition and its evidence kind was not treated as accessible news primary. ASML single-point guidance broadcast scenario documented.

## Code review resolution
Independent code review produced 17 findings (1 blocker, 6 high, 9 medium, 1 low). All blocker/high findings and all medium findings except documented residual limitations were fixed and tested before the freeze commit; see `m7_3_6_code_review_resolution.md`. Residual documented limitations: comma-decimal XBRL transforms, SEC frames snapshot for peer ranking, segment `#` key compatibility outside driver forecast, 6-K/interim foreign inline coverage, and post-freeze holdout/depth defects.

## Acceptance decision

- **Functional implementation:** delivered across the vertical slice, tests green, offline deterministic replay verified, costs within budget, work packages committed separately.
- **Qualitative acceptance:** **partial** — production outputs are honest about missing/refused data but fail several blind/benchmark cases (recorded above). Full acceptance requires a future milestone to address holdout failures (segment-name normalization, archetype mapping for insurers/airlines/energy/semis/banks, REIT `affo_multiple`, ISO geography codes, foreign private issuer 20-F/6-K coverage, guidance depth consistency and guidance noise filtering).
- **Frozen holdout rule:** upheld; no implementation changes were made after the holdout began, and VICI/UNH/DE/TSM failures remain in the final report.
