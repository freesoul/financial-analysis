# Package N acceptance run - Milestone 7.2G

Generated: 2026-12-24T21:33:20.899662Z  
As of: 2026-12-20T00:00:00Z  
Cache: `.cache/invest/analyze`  
Implementation fingerprint: `43a104afa610058b73f6346c633849bd233be87f2659c770d8b4d80dfcd14b58` (git `1b1b55a1464e0e1837e466c5001ed19151ef50c5`)  
Consistency check: **passed**  
Run status: **complete**

## 1. Run matrix and costs

| # | Ticker | Depth | Status | Base value/share | Basis | Cost (EUR) | Confidence | Eligibility | Analysis status | Point-in-time |
|---|---|---|---|---|---|---|---|---|---|---|
| 0 | HON | standard | ok | 272.47 | published | 0.0130 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 1 | MET | standard | ok | - | - | 0.0000 | medium | manual_review | partial | quote_retrieved_after_requested_cutoff |
| 2 | SAP | standard | ok | 105.68 | published | 0.0000 | medium | manual_review | complete | quote_retrieved_after_requested_cutoff |
| 3 | MA | standard | ok | 522.44 | published | 0.0000 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 4 | EOG | standard | ok | - | - | 0.0000 | refused | manual_review | partial | quote_retrieved_after_requested_cutoff |

Total recorded run cost: **EUR 0.0130**.

## 2. Depth benefit (quick -> standard -> deep)

| Ticker | Quick | Standard | Deep | Standard vs quick | Deep vs standard | Lower uncertainty |
|---|---|---|---|---|---|---|
| HON | - | 272.47 | - | - | - | standard |
| MET | - | - | - | - | - | standard |
| SAP | - | 105.68 | - | - | - | standard |
| MA | - | 522.44 | - | - | - | standard |
| EOG | - | - | - | - | - | standard |

## 3. Valuation attribution

| Ticker | Depth | Baseline | Current | Delta | Delta % | Applied causes |
|---|---|---|---|---|---|---|
| HON | standard | - | 272.47 | - | - | no_baseline |
| MET | standard | - | - | - | - | no_baseline |
| SAP | standard | - | 105.68 | - | - | no_baseline |
| MA | standard | - | 522.44 | - | - | no_baseline |
| EOG | standard | - | - | - | - | no_baseline |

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
- `operating_driver_discovery`: pass: driver_count > 0; partial: drivers available but driver_count == 0; refused: no drivers extracted.
- `research_completeness`: pass: some gaps resolved and resolved/(resolved+remaining) >= 0.5 (or nothing remains); partial: some resolved below 0.5, or only no_route remain; refused: research-loop artifact missing or remaining gaps with open routes; na: no gaps registered.
- `valuation_template_applicable`: pass: a base value was produced OR an explicit refusal carries a reason; refused: silent failure (no value and no reason).
- `evidence_grounding`: pass: evidence records and news counts present; partial: only one of the two; refused: neither.
- `honest_refusal`: pass: every refusal site (valuation, research, drivers, bridge verification) carries a reason; refused: any silent refusal.
- `no_ticker_specific_logic`: verified_by_guard: static, delegated to tests/analysis/test_generic_analysis.py::test_production_pipeline_modules_have_no_ticker_specific_business_logic and tests/analysis/test_generalization.py.

Per-ticker status uses the deepest successful run for that ticker.

| Ticker (depth) | financial freshness | guidance utilization | management quality | economic dependencies | quantitative transmission | source relevance | industry specific accounting | valuation uncertainty | red flag coverage | generalization |
|---|---|---|---|---|---|---|---|---|---|---|
| HON (standard) | partial | partial | refused | pass | partial | partial | n/a | pass | partial | pass |
| MET (standard) | pass | refused | refused | pass | partial | partial | n/a | refused | partial | refused |
| SAP (standard) | pass | refused | refused | pass | pass | partial | partial | pass | partial | pass |
| MA (standard) | partial | refused | refused | pass | partial | partial | partial | pass | partial | pass |
| EOG (standard) | partial | refused | refused | pass | partial | partial | n/a | refused | partial | pass |

## 5. Known vs unseen tickers

| Ticker | Scope |
|---|---|
| HON | unseen |
| MET | unseen |
| SAP | unseen |
| MA | unseen |
| EOG | unseen |

Known set supplied: (none - all tickers treated as unseen).

## 6. Budget accounting

- Total shared-client budget: EUR 2.0000
- Per-run affordability allowance (pre-run gate): EUR 0.5000
- Spent by the shared client in this batch: EUR 0.0130
- Remaining shared-client budget: EUR 1.9870
- Prior milestone spend: EUR 1.2600
- Cumulative milestone spend estimate: EUR 1.2730
- Recorded run cost sum: EUR 0.0130
- Budget exhausted in this batch: no
- Run costs within the total budget: yes
