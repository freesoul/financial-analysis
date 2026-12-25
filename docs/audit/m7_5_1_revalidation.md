# Milestone 7.5.1 — Offline revalidation of the eight diagnostic-only valuations

Current production claim-bound validation and eligibility logic (`analysis.reliability._compute_claim_bounds`, `analysis.eligibility.assess_eligibility`, `portfolio.expected_returns.valuation_publication`) was executed independently on frozen recorded financial, forecast, valuation and claim evidence. No full company analysis, network or AI call was made. Original frozen evidence was not modified; corrected copies live in the new scoped directory `.cache/rebuild/portfolio/m7_5_1/`.

## Eight-company revalidation results

| Ticker | Financial inputs compatible | Unresolved claims (all defensibly bounded) | Aggregate uncertainty bound / equity | Uncertainty economically material | Financially defensible | Point estimate publishable | Expected returns calculated | Allocation restricted | Exact remaining blockers |
|---|---|---|---:|---|---|---|---|---|---|---|
| ADBE | yes | lease_claim, minority_interest (validated) | 0.00% | no | yes | no | no (diagnostic-only preserved, excluded from authoritative coverage) | yes | publication: low_confidence_fx_ads_translation; allocation: adversarial_high_challenges:3, bounded_optional_claim_uncertainty, conditional_valuation, manual_review_required, redflag_coverage_insufficient, valuation_not_publishable |
| AMZN | yes | minority_interest (validated) | 0.68% | no | yes | no | no (diagnostic-only preserved, excluded from authoritative coverage) | yes | publication: low_confidence_fx_ads_translation; allocation: adversarial_high_challenges:3, bounded_optional_claim_uncertainty, conditional_valuation, manual_review_required, valuation_not_publishable |
| ASML | yes | minority_interest, preferred_stock (validated) | 0.00% | no | yes | yes | yes (price_only_return) | yes | allocation: adversarial_high_challenges:4, bounded_optional_claim_uncertainty, manual_review_required |
| AVGO | yes | short_term_investments, lease_claim, minority_interest (validated) | 2.51% | no | yes | yes | yes (price_only_return) | yes | allocation: adversarial_high_challenges:3, bounded_optional_claim_uncertainty, low_financial_data_quality, manual_review_required |
| GOOG | yes | minority_interest, preferred_stock (validated) | 2.03% | no | yes | yes | yes (price_only_return) | yes | allocation: adversarial_high_challenges:3, bounded_optional_claim_uncertainty, high_model_uncertainty, manual_review_required |
| MU | yes | minority_interest, preferred_stock (validated) | 0.00% | no | yes | yes | yes (price_only_return) | yes | allocation: adversarial_high_challenges:3, bounded_optional_claim_uncertainty, high_model_uncertainty, manual_review_required |
| NFLX | yes | lease_claim, minority_interest (validated) | 0.00% | no | yes | no | no (diagnostic-only preserved, excluded from authoritative coverage) | yes | publication: low_confidence_fx_ads_translation; allocation: adversarial_high_challenges:3, bounded_optional_claim_uncertainty, conditional_valuation, inadequate_peer_sample, manual_review_required, redflag_coverage_insufficient, valuation_not_publishable |
| NVDA | yes | lease_claim (validated) | 0.00% | no | yes | yes | yes (price_only_return) | yes | allocation: adversarial_high_challenges:3, bounded_optional_claim_uncertainty, manual_review_required |

## Summary

- Compatible frozen inputs: 8/8; every unresolved claim has a complete, finite, ordered, currency/scale-compatible and immateriality-assessed bound (no unbounded or unresolved required claims).
- Aggregate claim/asset uncertainty is economically immaterial for all 8 (maximum 2.51% of base equity; materiality threshold 15%).
- Financially defensible: 8/8. Point estimate publishable: **5/8** (ASML, NVDA, GOOG, MU, AVGO).
- Expected returns calculated from the production scenario derivation: **5/8** (company-specific DCF roll-forward, `price_only_return`). The other 3 (NFLX, AMZN, ADBE) remain diagnostic-only because the frozen ADS ratio is low-confidence (`fallback_one_no_market_cross_check`), which remains a valid conditional-publication blocker; their diagnostic expected return values are preserved but excluded from authoritative coverage and allocation.
- Allocation remains restricted for all 8: adversarial high-challenge flags, bounded-claim manual review, and per-company reliability flags (peer adequacy, model uncertainty, financial data quality, red-flag coverage) prevent automatic valuation-driven allocation; manual review is preserved.
- No assumption that all eight should become publishable was applied; the three ADS-low-confidence companies stay withheld.

## Exact per-company claim bounds (values omitted; percentages of base equity)

| Ticker | Claim items | Bound result | Validation blockers |
|---|---|---|---|
| ADBE | lease_claim: peer_explicit_zero_bound = 0.000% equity; minority_interest: peer_explicit_zero_bound = 0.000% equity | complete/immaterial | none |
| AMZN | minority_interest: peer_ratio_bound = 0.677% equity | complete/immaterial | none |
| ASML | minority_interest: peer_explicit_zero_bound = 0.000% equity; preferred_stock: peer_explicit_zero_bound = 0.000% equity | complete/immaterial | none |
| AVGO | lease_claim: peer_explicit_zero_bound = 0.000% equity; minority_interest: peer_explicit_zero_bound = 0.000% equity; short_term_investments: peer_ratio_bound asset = 2.506% equity | complete/immaterial | none |
| GOOG | minority_interest: peer_ratio_bound = 2.033% equity; preferred_stock: peer_explicit_zero_bound = 0.000% equity | complete/immaterial | none |
| MU | minority_interest: peer_explicit_zero_bound = 0.000% equity; preferred_stock: peer_explicit_zero_bound = 0.000% equity | complete/immaterial | none |
| NFLX | lease_claim: peer_explicit_zero_bound = 0.000% equity; minority_interest: peer_explicit_zero_bound = 0.000% equity | complete/immaterial | none |
| NVDA | lease_claim: peer_explicit_zero_bound = 0.000% equity | complete/immaterial | none |

## Outputs and provenance

- Corrected copies of the eight documents: `.cache/rebuild/portfolio/m7_5_1/analyses/` (original frozen files untouched).
- Rebuilt integrated report (private local): `.cache/rebuild/portfolio/m7_5_1_revalidated_report.json`.
- Updated portfolio coverage: `docs/audit/m7_5_1_portfolio_coverage.md`.
- Current production functions used: `_compute_claim_bounds`, `validate_bounded_claim_evidence`, `assess_eligibility`, `valuation_publication`, `investment_return_scenarios`, `bounded_expected_return`.
- Resulting portfolio coverage: publishable valuations 5 (ASML, NVDA, GOOG, AVGO, MU); company-specific expected returns 5 (ASML, NVDA, GOOG, AVGO, MU); diagnostic-only 3 (NFLX, AMZN, ADBE).
