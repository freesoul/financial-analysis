# Milestone 7.5.1 — Updated portfolio coverage after offline revalidation

Recomputed by the production integrated portfolio pipeline offline from the frozen portfolio snapshot and the revalidated copies of the eight recorded company analyses (all other 16 cached documents unchanged). Zero external calls; zero AI spend; issuer holdings/amounts omitted (aggregate percentages only).

## Coverage denominators

| Denominator | NAV % | Source |
|---|---:|---|
| total_accounting_nav | 100.00% | base |
| accessible_nav | 100.00% | total_accounting_nav_minus_restricted_and_unresolved_capital |
| investable_nav | 94.31% | base_holdings_non_cash_securities_minus_restricted |
| deployable_cash | 5.69% | base_cash_weight_times_nav (computed available cash) |
| research_eligible_nav | 62.08% | eligible_nav_argument |
| operating_company_equity_nav | 62.08% | base_holdings_research_eligible_operating_companies |
| asset_class_analysis_eligible_nav | 32.23% | base_holdings_non_operating_company_instruments_excluding_restricted |
| security_optimization_universe | 62.08% | base_investable_asset_ids (operating-company securities only) |
| valuation_driven_allocation_universe | 0.00% | assessments_publishable_and_allocation_eligible |
| restricted_and_unresolved_capital | 0.00% | computed_positions_restricted_locked_nontradable |

Denominator reconciliation: **pass**; checks: 4.

## Key coverage outcomes

- Company-specific expected returns: **5 issuers / 10.79% NAV** (revalidated publishable companies: ASML, NVDA, GOOG, AVGO, MU).
- Publishable valuations: **5 issuers** (ASML, NVDA, GOOG, AVGO, MU).
- Diagnostic-only expected returns preserved: **3 issuers** (NFLX, AMZN, ADBE).
- Valuation-driven allocation universe: **0 issuers / 0.00% NAV** (allocation remains restricted and manual review required).

## Coverage funnel stages

| Stage | available | partial | unavailable | not_applicable | unknown |
|---|---:|---:|---:|---:|---:|
| accounting_identification | 66 | 1 | 0 | 0 | 0 |
| economic_classification | 40 | 26 | 0 | 0 | 1 |
| issuer_identity_resolution | 67 | 0 | 0 | 0 | 0 |
| market_price_availability | 50 | 0 | 17 | 0 | 0 |
| historical_market_data_coverage | 0 | 0 | 0 | 0 | 67 |
| financial_statement_availability | 24 | 0 | 31 | 12 | 0 |
| research_availability | 0 | 24 | 31 | 12 | 0 |
| guidance_availability | 2 | 0 | 53 | 12 | 0 |
| management_evidence | 8 | 0 | 47 | 12 | 0 |
| red_flag_evidence_coverage | 0 | 24 | 31 | 12 | 0 |
| peer_availability | 8 | 0 | 16 | 12 | 31 |
| dependency_coverage | 8 | 0 | 47 | 12 | 0 |
| quantified_dependencies | 8 | 0 | 47 | 12 | 0 |
| publishable_valuation | 5 | 0 | 50 | 12 | 0 |
| expected_return_availability | 5 | 0 | 19 | 12 | 0 |
| allocation_eligibility | 0 | 0 | 55 | 12 | 0 |
| purchase_eligibility | 0 | 0 | 55 | 12 | 0 |
| remaining_limitations | 0 | 55 | 0 | 12 | 0 |

## Remaining research/evidence blockers ranked by affected NAV

| Rank | Primary root cause | Issuers | NAV % (total) | NAV % (research-eligible) |
|---:|---|---:|---:|---:|
| 1 | missing_company_research | 31 | 34.16% | 55.02% |
| 2 | insufficient_management_evidence | 16 | 13.55% | 21.83% |
| 3 | unsupported_specialized_methodology | 3 | 7.10% | 11.44% |
| 4 | unresolved_claims | 3 | 2.89% | 4.66% |
| 5 | unavailable_external_provider | 1 | 2.84% | 4.57% |
| 6 | material_red_flags | 1 | 1.53% | 2.47% |

### Remaining restrictions on the revalidated publishable companies (by affected NAV)

| Restriction | Affected NAV % |
|---|---:|
| no_company_analysis | 66.39% |
| bounded_optional_claim_uncertainty | 14.37% |
| adversarial_high_challenges:3 | 9.39% |
| adversarial_high_challenges:4 | 4.98% |
| high_model_uncertainty | 2.13% |
| redflag_coverage_insufficient | 2.12% |
| inadequate_peer_sample | 1.74% |
| low_financial_data_quality | 1.53% |

Notes: root-cause categories are the production primary classification for unresolved operating companies. The revalidated 5 publishable companies remain in research-availability/management roots where a full research document is still partial, but now have publishable valuations and company-specific expected returns. Allocation restrictions are shown separately because publication and investment eligibility are distinct.

Private revalidated report: `.cache/rebuild/portfolio/m7_5_1_revalidated_report.json`.
