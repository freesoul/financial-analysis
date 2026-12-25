# Package N acceptance run - Milestone 7.2G

Generated: 2026-12-25T05:50:20.587838Z  
As of: 2026-12-20T00:00:00Z  
Cache: `.cache/invest/analyze`  
Implementation fingerprint: `d17f8130414d73367bb85704be37cf21c063d4723ab9b699b22cf10290640556` (git `0bb9dad2818c9009ca64ebd7e1ade7e2e36840d6`)  
Consistency check: **passed**  
Run status: **partial**

## 1. Run matrix and costs

| # | Ticker | Depth | Status | Base value/share | Basis | Cost (EUR) | Confidence | Eligibility | Analysis status | Point-in-time |
|---|---|---|---|---|---|---|---|---|---|---|
| 0 | NFLX | quick | ok | 38.55 | published | 0.0000 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 1 | NFLX | standard | ok | 38.55 | published | 0.0000 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 2 | NFLX | deep | ok | 38.55 | published | 0.0103 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 3 | ADBE | quick | ok | 319.08 | published | 0.0461 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 4 | ADBE | standard | ok | 321.69 | published | 0.0000 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 5 | ADBE | deep | ok | 321.96 | published | 0.0098 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 6 | GE | quick | ok | 169.59 | published | 0.1243 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 7 | GE | standard | ok | 175.75 | published | 0.1415 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 8 | GE | deep | ok | 179.67 | published | 0.1542 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 9 | DE | quick | error | - | - | 0.0608 | - | - | - | - |
| 10 | DE | standard | error | - | - | 0.0762 | - | - | - | - |
| 11 | DE | deep | error | - | - | 0.0928 | - | - | - | - |
| 12 | FCX | quick | ok | - | - | 0.1573 | refused | manual_review | partial | quote_retrieved_after_requested_cutoff |
| 13 | FCX | standard | ok | - | - | 0.1230 | refused | manual_review | partial | quote_retrieved_after_requested_cutoff |
| 14 | FCX | deep | ok | - | - | 0.1732 | refused | manual_review | partial | quote_retrieved_after_requested_cutoff |
| 15 | NKE | quick | ok | 25.05 | published | 0.1140 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 16 | NKE | standard | ok | 24.60 | published | 0.1499 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 17 | NKE | deep | ok | 25.14 | published | 0.1670 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 18 | AIG | quick | budget_exhausted | - | - | 0.0000 | - | - | - | - |

Total recorded run cost: **EUR 1.6002**.
Not attempted after budget stop: AIG:standard, AIG:deep, NVS:quick, NVS:standard, NVS:deep.

Run errors:
- DE quick: ValidationError: total_debt is missing/unresolved; refusing an EV-to-equity bridge rather than defaulting to zero
- DE standard: ValidationError: total_debt is missing/unresolved; refusing an EV-to-equity bridge rather than defaulting to zero
- DE deep: ValidationError: total_debt is missing/unresolved; refusing an EV-to-equity bridge rather than defaulting to zero

## 2. Depth benefit (quick -> standard -> deep)

| Ticker | Quick | Standard | Deep | Standard vs quick | Deep vs standard | Lower uncertainty |
|---|---|---|---|---|---|---|
| NFLX | 38.55 | 38.55 | 38.55 | research_loop:+2 resolved gaps; research_loop:-1 unresolved blockers; guidance became available; operating drivers became available; operating_drivers:+2 | guidance comparisons:+2; quantified_dependency_edges:+3 | quick |
| ADBE | 319.08 | 321.69 | 321.96 | research_loop:+1 resolved gaps | quantified_dependency_edges:+2 | quick |
| GE | 169.59 | 175.75 | 179.67 | research_loop:+2 resolved gaps; research_loop:-1 unresolved blockers; guidance became available | - | deep |
| FCX | - | - | - | research_loop:+1 resolved gaps | quantified_dependency_edges:+1 | quick |
| NKE | 25.05 | 24.60 | 25.14 | research_loop:+1 resolved gaps; operating drivers became available; operating_drivers:+2; quantified_dependency_edges:+2 | classification:operating company->Global branded athletic products designer and marketer | deep |

## 3. Valuation attribution

| Ticker | Depth | Baseline | Current | Delta | Delta % | Applied causes |
|---|---|---|---|---|---|---|
| NFLX | deep | - | 38.55 | - | - | no_baseline |
| ADBE | deep | - | 321.96 | - | - | no_baseline |
| GE | deep | - | 179.67 | - | - | no_baseline |
| DE | - | - | - | - | - | no successful run for this ticker |
| FCX | deep | - | - | - | - | no_baseline |
| NKE | deep | - | 25.14 | - | - | no_baseline |
| AIG | - | - | - | - | - | no successful run for this ticker |

## 4. Acceptance checks

Rules (deterministic, derived only from the compact record):

- `financial_freshness`: pass: current_within_anchor or newer_earnings_release_incorporated_preliminary; partial: another recorded status or anchor_may_understate; refused: no freshness status.
- `guidance_utilization`: pass: guidance available and >=1 comparable (agree/differ) comparison; partial: available but no comparable comparison; refused: guidance unavailable.
- `management_quality`: pass: high; partial: medium; refused: low or unknown (insufficient evidence).
- `economic_dependencies`: pass: >=1 quantitative dependency edge; partial: only qualitative edges; refused: none recorded.
- `quantitative_transmission`: pass: >=1 dependency confirmed affecting valuation; partial: quantified edges but none confirmed in valuation; refused: no quantified edge.
- `source_relevance`: pass: >=1 verified news event and no conflicting evidence; partial: single-source/conflicting/discovery-only evidence; refused: no relevant evidence.
- `industry_specific_accounting`: n/a: general archetype (no bridge needed); pass: bridge applies to forecast and counterfactual verification passed; refused: verification_failed; partial: specialized bridge not applied or not verified.
- `valuation_uncertainty`: refused: no base value; pass: justified point estimate and confidence score >= 50; partial: conditional/unjustified estimate or justified estimate with score < 50.
- `red_flag_coverage`: n/a: not_applicable; pass: fully_assessed or assessed fraction >= 0.75; partial: partially_assessed or >= 0.50; refused: unassessed/insufficient evidence.
- `generalization`: pass: core sub-checks (issuer identity, classification, valuation template applicable-or-honest-refusal, evidence grounding, honest refusal) pass, no supporting sub-check is partial/refused, and the run produced a value or an explicit reasoned refusal; partial: core holds but a supporting sub-check is partial/refused; refused: run failed/malformed or a core sub-check refused. A numeric value alone is never a pass.

Generalization sub-check rules (per ticker, from the same compact record):

- `issuer_identity_correct`: pass: ticker/CIK/name present and consistent; partial: identity present but incomplete; refused: identity ticker contradicts the record; na: identity fields absent from the compact record.
- `classification_appropriate`: pass: archetype present, not the evidence-free default fallback, canonical archetype recorded; partial: default operating-company fallback without evidence or canonical archetype missing; refused: no archetype.
- `financial_statements_consistent`: pass: some statement data present and freshness status recorded without contradiction; partial: statements present but freshness status missing; refused: no statement data or a preliminary/anchor contradiction.
- `accounting_treatment_appropriate`: pass: general archetype or coherent applies/verification state; partial: canonical mismatch or a non-coherent applies/verification state; refused: no bridge assessment or verification_failed.
- `operating_driver_discovery`: pass: operating-KPI driver_count > 0 (financial observations alone do not count); partial: drivers reported available but driver_count == 0; refused: no operating drivers extracted.
- `research_completeness`: pass: some gaps resolved and resolved/(resolved+remaining) >= 0.5 (or nothing remains); partial: some resolved below 0.5, or only no_route remain; refused: research-loop artifact missing or remaining gaps with open routes; na: no gaps registered.
- `valuation_template_applicable`: pass: a base value was produced OR an explicit refusal carries a reason; refused: silent failure (no value and no reason).
- `evidence_grounding`: pass: evidence records and news counts present; partial: only one of the two; refused: neither.
- `honest_refusal`: pass: every refusal site (valuation, research, drivers, bridge verification) carries a reason; refused: any silent refusal.
- `no_ticker_specific_logic`: verified_by_guard: static, delegated to tests/analysis/test_generic_analysis.py::test_production_pipeline_modules_have_no_ticker_specific_business_logic and tests/analysis/test_generalization.py.

Per-ticker status uses the deepest successful run for that ticker.

| Ticker (depth) | financial freshness | guidance utilization | management quality | economic dependencies | quantitative transmission | source relevance | industry specific accounting | valuation uncertainty | red flag coverage | generalization |
|---|---|---|---|---|---|---|---|---|---|---|
| NFLX (deep) | pass | pass | refused | pass | partial | partial | partial | pass | partial | pass |
| ADBE (deep) | partial | refused | refused | pass | pass | partial | partial | pass | partial | partial |
| GE (deep) | partial | partial | refused | pass | pass | partial | partial | pass | partial | pass |
| DE (no run) | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused |
| FCX (deep) | pass | refused | refused | pass | partial | partial | n/a | refused | partial | partial |
| NKE (deep) | partial | refused | refused | pass | partial | partial | partial | pass | partial | pass |
| AIG (no run) | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused |
| NVS (no run) | refused | refused | refused | refused | refused | refused | refused | refused | refused | refused |

## 5. Known vs unseen tickers

| Ticker | Scope |
|---|---|
| NFLX | known |
| ADBE | known |
| GE | unseen |
| DE | unseen |
| FCX | unseen |
| NKE | unseen |
| AIG | unseen |
| NVS | unseen |

Known set supplied: NFLX, ADBE.

## 6. Budget accounting

- Total shared-client budget: EUR 1.8500
- Per-run affordability allowance (pre-run gate): EUR 0.3500
- Spent by the shared client in this batch: EUR 1.6002
- Remaining shared-client budget: EUR 0.2498
- Prior milestone spend: EUR 3.0500
- Cumulative milestone spend estimate: EUR 4.6502
- Recorded run cost sum: EUR 1.6002
- Budget exhausted in this batch: yes
- Run costs within the total budget: yes
