# Milestone 7.5 WP4 — Real portfolio research bottleneck analysis

Offline analysis of the authoritative stored portfolio snapshot and recorded company-analysis cache. No live acquisition or AI calls. Only aggregate counts and NAV/share percentages are reproduced here; the issuer-level matrix remains in the private local artifact `.cache/rebuild/portfolio/m7_5_research_bottleneck.json`.

## Portfolio research scope

- Total assessed issuers/instruments: 67.
- Company-research-eligible operating companies: 55 (62.08% of NAV).
- Non-operating instruments with company research explicitly not applicable: 12 (32.23% of NAV).
- Company-research bottleneck unresolved operating companies: 55 (62.08% of NAV; 100.00% of research-eligible NAV).

## Root-cause cohorts and coverage contribution

| Primary root cause | Issuers | NAV % (total) | NAV % (research-eligible) | Share of unresolved gap | Coverage contribution if resolved (NAV %) |
|---|---:|---:|---:|---:|---:|
| missing_company_research | 31 | 34.16% | 55.02% | 55.02% | 34.16% |
| insufficient_management_evidence | 16 | 13.55% | 21.83% | 21.83% | 13.55% |
| unresolved_claims | 7 | 11.53% | 18.58% | 18.58% | 11.53% |
| unavailable_external_provider | 1 | 2.84% | 4.57% | 4.57% | 2.84% |

## Research and evidence stages (all issuers)

| Stage | available | partial | unavailable | not_applicable |
|---|---:|---:|---:|---:|
| accounting_identification | 66 | 1 | 0 | 0 |
| economic_classification | 40 | 26 | 0 | 0 |
| issuer_identity_resolution | 67 | 0 | 0 | 0 |
| market_price_availability | 50 | 0 | 17 | 0 |
| financial_statement_availability | 8 | 0 | 47 | 12 |
| research_availability | 0 | 24 | 31 | 12 |
| guidance_availability | 2 | 0 | 53 | 12 |
| management_evidence | 8 | 0 | 47 | 12 |
| red_flag_evidence_coverage | 0 | 24 | 31 | 12 |
| peer_availability | 0 | 0 | 0 | 12 |
| dependency_coverage | 8 | 0 | 47 | 12 |
| publishable_valuation | 0 | 0 | 55 | 12 |
| expected_return_availability | 0 | 0 | 24 | 12 |
| allocation_eligibility | 0 | 0 | 55 | 12 |

## Cache and acquisition evidence

- Research plan cache status for company-research-eligible issuers: 24 have a compatible current cached analysis; 31 have no current cached research.
- All issuers have identity resolution available; the primary bottleneck is missing current company research and incomplete financial/management evidence, not identity ambiguity.
- Statements-only cached documents supply financial facts but do not supply a full research/valuation document; they count as partial research availability only.
- Prospective coverage gain: resolving the `missing_company_research` cohort would add 34.16% of total NAV (55.02% of research-eligible NAV) to company research availability; the management-evidence/claims cohort adds a smaller but material remaining share.

## Prioritized issue categories

1. **Research acquisition backlog (largest economic weight).** Operating companies with resolved identity and classification but no current compatible cached company analysis; requires the bounded research-acquisition workflow (Phase C), not an eligibility change.
2. **Management evidence / claims gaps.** Issuers with a current cached analysis whose management evidence, guidance or claim bridge is incomplete; requires targeted acquisition of primary-document evidence.
3. **Statements-only cache partials.** Cached financial-statement documents without full research/valuation; should be treated as financial-input evidence while the full research document is scheduled.
4. **Classification/price coverage.** Market-price availability is missing for a minority of instruments; this is a prerequisite limitation for valuation, tracked separately from research.

## Non-goals / integrity constraints

- No full research run was repeated to produce this analysis; only existing recorded evidence was used.
- Non-operating funds/ETFs/ETCs, gold, crypto and cash are excluded from company-research gaps (WP2).
