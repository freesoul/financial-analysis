# Package N acceptance run - Milestone 7.2G

Generated: 2026-12-24T19:45:34.206986Z  
As of: 2026-12-20T00:00:00Z  
Cache: `.cache/invest/analyze`  
Run status: **complete**

## 1. Run matrix and costs

| # | Ticker | Depth | Status | Base value/share | Basis | Cost (EUR) | Confidence | Eligibility | Analysis status | Point-in-time |
|---|---|---|---|---|---|---|---|---|---|---|
| 0 | JPM | standard | ok | - | - | 0.0000 | medium | manual_review | partial | quote_retrieved_after_requested_cutoff |
| 1 | CNQ | standard | ok | 72.23 | published | 0.0231 | low | manual_review | complete | quote_retrieved_after_requested_cutoff |
| 2 | KO | standard | ok | 59.38 | published | 0.0000 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 3 | LLY | standard | ok | 1,200.75 | published | 0.0000 | low | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |
| 4 | MCD | standard | ok | - | - | 0.0000 | medium | manual_review | conditional_valuation | quote_retrieved_after_requested_cutoff |
| 5 | MELI | standard | ok | 1,548.08 | published | 0.0000 | medium | portfolio_risk_only | complete | quote_retrieved_after_requested_cutoff |

Total recorded run cost: **EUR 0.0231**.

## 2. Depth benefit (quick -> standard -> deep)

| Ticker | Quick | Standard | Deep | Standard vs quick | Deep vs standard | Lower uncertainty |
|---|---|---|---|---|---|---|
| JPM | - | - | - | - | - | standard |
| CNQ | - | 72.23 | - | - | - | standard |
| KO | - | 59.38 | - | - | - | standard |
| LLY | - | 1,200.75 | - | - | - | standard |
| MCD | - | - | - | - | - | standard |
| MELI | - | 1,548.08 | - | - | - | standard |

## 3. Valuation attribution

| Ticker | Depth | Baseline | Current | Delta | Delta % | Candidate causes (observed) |
|---|---|---|---|---|---|---|
| JPM | standard | - | - | - | - | no_baseline |
| CNQ | standard | - | 72.23 | - | - | no_baseline |
| KO | standard | - | 59.38 | - | - | no_baseline |
| LLY | standard | - | 1,200.75 | - | - | no_baseline |
| MCD | standard | - | - | - | - | no_baseline |
| MELI | standard | - | 1,548.08 | - | - | no_baseline |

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
- `generalization`: pass: run ok and base value produced; partial: run ok but explicitly refused a value; refused: run failed or not executed.

Per-ticker status uses the deepest successful run for that ticker.

| Ticker (depth) | financial freshness | guidance utilization | management quality | economic dependencies | quantitative transmission | source relevance | industry specific accounting | valuation uncertainty | red flag coverage | generalization |
|---|---|---|---|---|---|---|---|---|---|---|
| JPM (standard) | pass | refused | refused | pass | partial | refused | n/a | refused | partial | partial |
| CNQ (standard) | pass | refused | refused | pass | pass | refused | n/a | partial | partial | pass |
| KO (standard) | pass | refused | refused | pass | partial | refused | n/a | pass | partial | pass |
| LLY (standard) | partial | refused | refused | pass | partial | refused | n/a | partial | partial | pass |
| MCD (standard) | pass | partial | refused | pass | partial | refused | n/a | refused | partial | partial |
| MELI (standard) | pass | refused | refused | pass | partial | refused | partial | pass | partial | pass |

## 5. Known vs unseen tickers

| Ticker | Scope |
|---|---|
| JPM | unseen |
| CNQ | unseen |
| KO | unseen |
| LLY | unseen |
| MCD | unseen |
| MELI | unseen |

Known set supplied: (none - all tickers treated as unseen).

## 6. Budget accounting

- Total shared-client budget: EUR 1.4000
- Per-run affordability allowance (pre-run gate): EUR 0.4000
- Spent by the shared client in this batch: EUR 0.0231
- Remaining shared-client budget: EUR 1.3769
- Prior milestone spend: EUR 0.0000
- Cumulative milestone spend estimate: EUR 0.0231
- Recorded run cost sum: EUR 0.0231
- Budget exhausted in this batch: no
- Run costs within the total budget: yes
