# Milestone 7.3.6.1 — Benchmark evaluation (153-item reference)

- Benchmark fingerprint: `8b28069beab4dbb2ac96911e06af197db5ffd563c43aa3424d3ce2064b62921f`
- Items: **153** · as-of cutoff: **2026-12-20**
- Basis: Before statuses are deterministic heuristic inspections of frozen 7.3.6 production artifacts/evidence. After statuses record only offline-verified repairs; full live production reruns were not performed to stay within budget and avoid unrecorded AI spend. Heuristic match metrics are indicators, not independent proof of correctness.

## Consolidated metrics (before -> after, numerators/denominators)

| Metric | Before numerator / denominator | Before | After numerator / denominator | After |
|---|---:|---:|---:|---:|
| financial_statement_completeness | 12 / 23 | 52.2% | 14 / 23 | 60.9% |
| financial_observation_accuracy | 16 / 18 | 88.9% | 16 / 18 | 88.9% |
| material_accounting_notes | 7 / 9 | 77.8% | 8 / 9 | 88.9% |
| operating_kpis | 11 / 17 | 64.7% | 13 / 17 | 76.5% |
| segmentation | 7 / 11 | 63.6% | 7 / 11 | 63.6% |
| revenue_geography | 3 / 6 | 50.0% | 3 / 6 | 50.0% |
| guidance_recall | 7 / 8 | 87.5% | 7 / 8 | 87.5% |
| guidance_precision | n/a | n/a | n/a | n/a |
| management_evidence | 12 / 28 | 42.9% | 13 / 28 | 46.4% |
| peer_financial_comparability | 1 / 8 | 12.5% | 1 / 8 | 12.5% |
| material_developments | 2 / 11 | 18.2% | 2 / 11 | 18.2% |
| dependency_quantification | 5 / 8 | 62.5% | 5 / 8 | 62.5% |
| forecast_integration | 13 / 33 | 39.4% | 13 / 33 | 39.4% |
| valuation_integration | 37 / 49 | 75.5% | 37 / 49 | 75.5% |
| citation_integrity | 128 / 128 | 100.0% | 128 / 128 | 100.0% |
| point_in_time_integrity | 153 / 153 | 100.0% | 153 / 153 | 100.0% |
| red_flag_diagnostic_coverage | 1 / 8 | 12.5% | 2 / 8 | 25.0% |
| unhandled_exceptions | n/a | n/a | n/a | n/a |
| research_cost | n/a | n/a | n/a | n/a |
| runtime | n/a | n/a | n/a | n/a |
| cache_reuse | n/a | n/a | n/a | n/a |

## Per-company item counts and guidance/KPI/stements highlights

| Company | Items | Statements acquired before/after | KPIs before/after | Guidance recall before/after |
|---|---:|---|---|---|
| NFLX | 17 | 2/2 (100%) -> 2/2 (100%) | 2/2 (100%) -> 2/2 (100%) | 1/1 (100%) -> 1/1 (100%) |
| ADBE | 20 | 3/3 (100%) -> 3/3 (100%) | 1/2 (50%) -> 2/2 (100%) | 1/1 (100%) -> 1/1 (100%) |
| XOM | 22 | 2/3 (67%) -> 3/3 (100%) | 3/4 (75%) -> 4/4 (100%) | 1/1 (100%) -> 1/1 (100%) |
| DAL | 18 | 2/2 (100%) -> 2/2 (100%) | 1/1 (100%) -> 1/1 (100%) | 1/1 (100%) -> 1/1 (100%) |
| ASML | 18 | 1/2 (50%) -> 2/2 (100%) | 2/3 (67%) -> 2/3 (67%) | 1/1 (100%) -> 1/1 (100%) |
| JPM | 21 | 1/5 (20%) -> 1/5 (20%) | 1/1 (100%) -> 1/1 (100%) | 1/1 (100%) -> 1/1 (100%) |
| O | 19 | 0/3 (0%) -> 0/3 (0%) | 0/2 (0%) -> 0/2 (0%) | 0/1 (0%) -> 0/1 (0%) |
| SAP | 18 | 1/3 (33%) -> 1/3 (33%) | 1/2 (50%) -> 1/2 (50%) | 1/1 (100%) -> 1/1 (100%) |

## Target assessment

- **zero_known_incorrectly_accepted_material_financial_observations**: not established by item-level heuristic alone; no known fabricated observations introduced; before-repair defects listed in defect register
- **zero_unsupported_published_material_quantitative_claims**: partially addressed via economic/reinvestment blockers and point-estimate withholding; full post-repair live report review pending
- **zero_detected_future_information_leakage**: benchmark source dates verified <= 2026-12-20; point-in-time controls preserved; no leakage detected in offline evaluation
- **zero_unhandled_analysis_crashes**: REIT crash repaired to named-input refusal (unit-tested); no other known unhandled valuation crash in evaluated artifacts
- **essential_latest_financial_observations_ge_95pct**: 52.2%
- **material_management_guidance_ge_90pct**: 87.5%
- **material_operating_kpis_ge_80pct**: 64.7%
- **management_governance_evidence_ge_80pct**: 42.9%
- **independently_identified_material_developments_ge_75pct**: 18.2%
- **correct_economic_classification_or_justified_ambiguity**: verified repairs: TSM semiconductor_foundry, XOM commodity_producer, DAL airline, UNH managed_care, JPM bank; regression tests added
- **operating_driver_to_valuation_transmission**: demonstrated by existing driver application and ASML/ADBE baseline reconciliation offline; full report rerun pending
- **dependency_to_valuation_transmission**: preserved existing isolated dependency transmission; benchmark items evaluated heuristically
- **no_unexplained_depth_regressions**: root cause fixed (guidance coverage flag + annual/release acquisition); controlled live rerun pending
- **no_weakening_of_existing_safeguards**: existing safeguards preserved; additional named-input, stale-bound, economic-consistency and publication-defensibility gates added

## Honest limitations

- Full post-repair production reruns (with AI) of the eight benchmark companies and four blind holdouts were **not** executed in this offline verification pass; post-repair recall/precision metrics beyond the explicitly listed verified repairs are therefore not claimed.
- Guidance precision requires commitment-level review of generated guidance, not benchmark recall; it is reported as not measured.
- The item-level before flags are heuristic text/numeric matches against frozen artifacts; they identify retrieval/reporting gaps but cannot establish semantic correctness by themselves.
