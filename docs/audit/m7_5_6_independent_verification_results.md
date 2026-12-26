# Milestone 7.5.6 WP16 — Independent numerical verification

Offline, no network/AI, no production code changes. Verification arithmetic is an independent stdlib-only implementation in `m7_5_6_independent_verification.py`; production valuation/forecasting/expected-return/distribution functions are **not called**. Production code was read only for documented conventions.

Selected companies (9): KO, MCD, TSM, MELI, RACE, AEM, ASML, MSFT, VICI. Missing preferred tickers at run time: none.

| Company | pass | warn | fail | Effective / diagnostic value per share (recorded) |
|---|---|---|---|---|
| KO | 10 | 0 | 0 | published 60.49; diagnostic/conditional 60.49; withheld=False; refused=False |
| MCD | 10 | 0 | 0 | published 284.8; diagnostic/conditional 284.8; withheld=False; refused=False |
| TSM | 6 | 4 | 0 | published n/a; diagnostic/conditional 157.5; withheld=True; refused=False |
| MELI | 8 | 2 | 0 | published n/a; diagnostic/conditional 1027; withheld=True; refused=False |
| RACE | 10 | 0 | 0 | published n/a; diagnostic/conditional 119; withheld=True; refused=False |
| AEM | 9 | 1 | 0 | published n/a; diagnostic/conditional 267.9; withheld=True; refused=False |
| ASML | 8 | 2 | 0 | published 411.6; diagnostic/conditional 411.6; withheld=False; refused=False |
| MSFT | 10 | 0 | 0 | published 373.4; diagnostic/conditional 373.4; withheld=False; refused=False |
| VICI | 5 | 5 | 0 | published n/a; diagnostic/conditional n/a; withheld=True; refused=True |
| **Total** | **76** | **14** | **0** | |

Tolerances: forecast/DCF arithmetic pass ≤1e-6 relative (warn ≤1e-4); annual extraction vs document history pass ≤0.5%; forecast-base bridge pass ≤1% vs SEC annual or SEC TTM reconstruction (YTD bridge: annual + current YTD − prior YTD; warn ≤5%). Discrepancies beyond these are reported, not hidden by loosening.

Re-run: `python3 docs/audit/m7_5_6_independent_verification.py --tickers KO,MCD,TSM,MELI,RACE,AEM,ASML,MSFT,VICI` (same is the no-argument default when those docs are present). Effective results are read from the cached docs (the production revalidation/publication layer as recorded); all arithmetic below is independent and calls no production valuation/forecasting/expected-return/distribution function.

## Per-company checks

### KO (as_of 2026-12-26T19:20:00Z, reporting USD → valuation USD)
Source: `.cache/reports/research/KO.json` sha256 `8f72f438ce71730c…`; companyfacts body: `.cache/invest/analyze/ko/060c3feb8671f523934996bff34a1ad9ab8b4c4f65986334c90dc87fbedbbe1b.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 51,054.0m vs SEC annual 47,941.0m (6.49%), vs SEC TTM[ytd_bridge_annual_plus_ytd_minus_prior_ytd] 51,054.0m (0%) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 5y rows |
| Terminal + EV | pass | own EV 274,337.2 vs doc 274,337.2; max rel diff 1.7111595329321928e-16 |
| Claims bridge → equity/share | pass | own equity 260,902.2 vs doc 260,902.2 (effective vps 60.49, diagnostic vps 60.49) vps own 60.49; leases deducted 0 (finance leases embedded in total_debt; leases field not deducted again); unresolved=[]; withheld=False |
| Currency/ADS/FX | pass | USD→USD, FX rate 1, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.02164; latest annual ordinary 8779m 2025-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR -0.01219 / 0.01005 / 0.03048; band 0.3 (medium); effective-available=True; diagnostic-available=True; publication own `publishable` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- document missing_metrics (38): ['amortization_intangible', 'capex_intangible', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'deferred_revenue', 'deferred_revenue_current', 'deferred_revenue_noncurrent', 'depreciation_rou', 'finance_lease_current', 'finance_lease_liabilities', 'finance_lease_noncurrent', 'interest_expense_long_term', 'interest_expense_short_term', 'lease_current', 'lease_liabilities', 'lease_noncurrent']
- segment/geography revenue present in doc (local-currency translation, e.g. MELI ARS/BRL sub-groups, is already reflected in consolidated USD companyfacts; verifier cannot independently re-translate local segment amounts from companyfacts)

### MCD (as_of 2026-12-26T19:20:00Z, reporting USD → valuation USD)
Source: `.cache/reports/research/MCD.json` sha256 `acc5f058a9051e02…`; companyfacts body: `.cache/invest/analyze/mcd/4b3d3e41726dcc9bd2bd3c8f4929481e8a1624ec3301d3e4742b7afe5c16d5a1.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 27,782.0m vs SEC annual 26,885.0m (3.34%), vs SEC TTM[ytd_bridge_annual_plus_ytd_minus_prior_ytd] 27,782.0m (0%) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 5y rows |
| Terminal + EV | pass | own EV 246,404.6 vs doc 246,404.6; max rel diff 0.0 |
| Claims bridge → equity/share | pass | own equity 204,055.6 vs doc 204,055.6 (effective vps 284.8, diagnostic vps 284.8) vps own 284.8; leases deducted 2352 (finance leases deducted via leases field (debt excludes them)); unresolved=[]; withheld=False |
| Currency/ADS/FX | pass | USD→USD, FX rate 1, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.02487; latest annual ordinary 5115m 2025-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR 0.03479 / 0.06546 / 0.09296; band 0.3 (medium); effective-available=True; diagnostic-available=True; publication own `publishable` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim operating_lease_liabilities: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- document missing_metrics (38): ['amortization_intangible', 'capex_intangible', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'debt_and_capital_leases', 'deferred_revenue', 'deferred_revenue_current', 'depreciation_rou', 'equity_including_nci', 'interest_expense_long_term', 'interest_expense_short_term', 'lease_current', 'lease_liabilities', 'lease_noncurrent', 'minority_interest', 'noncontrolling_interest_income']

### TSM (as_of 2026-12-26T19:20:00Z, reporting TWD → valuation USD)
Source: `.cache/reports/research/TSM.json` sha256 `ea8576f989a62640…`; companyfacts body: `.cache/invest/analyze/tsm/37ad46cf64416dc9342588cba3f048cf7c7da4c3933479b2110b14d778413b40.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | warn | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | warn | actuals 3,809,054.0m vs SEC annual n/a (n/a), vs SEC TTM[unavailable] n/a (n/a) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 6y rows |
| Terminal + EV | pass | own EV 765,498.6 vs doc 765,498.6; max rel diff 0.0 |
| Claims bridge → equity/share | pass | own equity 816,894.9 vs doc 816,894.9 (effective vps n/a, diagnostic vps 157.5) vps own 157.5; leases deducted 953.4 (finance leases deducted via leases field (debt excludes them)); unresolved=['short_term_investments', 'minority_interest', 'preferred_stock']; withheld=True |
| Currency/ADS/FX | warn | TWD→USD, FX rate 0.03018, ADS ratio 5 |
| Distributions (own state) | warn | state `payer_insufficient_forecast_evidence` (latest_annual_ordinary_dividend_stale_over_550d_and_no_recent_interim_continuity); own yield n/a; latest annual ordinary 363,055.2m 2024-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR -0.05592 / -0.02341 / 0.005278; band 0.5 (low); effective-available=False; diagnostic-available=True; publication own `withheld` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- reporting-currency metadata mismatch: company_inputs.reporting_currency=USD vs profile.reporting_currency=TWD; verifier uses profile currency for companyfacts unit selection (amounts in ci.actuals are in TWD)
- matched companyfacts body contains NO annual record at report_date 2025-12-31 for 14 metric(s) (revenue latest available annual: 2024-12-31 Revenue); latest-available annual is cross-checked against doc history at its own period end in JSON (supplementary), but the 2025-anchor actuals necessarily rest on non-companyfacts extraction (e.g. inline XBRL/document) and cannot be verified from this body
- forecast-base revenue bridge: doc actuals 3,809,054.0m differs from SEC annual n/a and from SEC TTM n/a (method None; TTM unavailable where stated, e.g. ASML annual-only 20-F companyfacts with no interim XBRL durations).
- authoritative valuation fields withheld in doc (publication.authoritative_valuation_fields_withheld); own bridge verified against diagnostic/conditional bridge (diagnostic vps 157.5, effective published vps n/a), not as a published point estimate; refusal reasons: ['unbounded_claim:short_term_investments', 'unbounded_claim:minority_interest', 'unbounded_claim:preferred_stock', 'economic_validation_failure:unsubstantiated_capex_pct_revenue_departure', 'unbounded_senior_claims_point_estimate_refused', 'economic_validation:unsubstantiated_capex_pct_revenue_departure', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible', 'forecast_not_economically_supported']
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim operating_lease_liabilities: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim short_term_investments: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- payer with insufficient distribution forecast evidence; expected return is price-only (conditional)
- expected-return publication own status=withheld (affirmative=[]); diagnostic triple computed, authoritative path would not publish from this cached doc alone
- document missing_metrics (69): ['amortization_intangible', 'buybacks', 'capex', 'capex_intangible', 'cash_and_equivalents', 'cash_taxes_paid', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'debt_and_capital_leases', 'deferred_revenue', 'deferred_revenue_current', 'deferred_revenue_noncurrent', 'depreciation_amortization', 'depreciation_ppe', 'depreciation_rou', 'dividends_paid']
- point estimate refused in doc: ['unbounded_claim:short_term_investments', 'unbounded_claim:minority_interest', 'unbounded_claim:preferred_stock', 'economic_validation_failure:unsubstantiated_capex_pct_revenue_departure', 'unbounded_senior_claims_point_estimate_refused', 'economic_validation:unsubstantiated_capex_pct_revenue_departure', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible', 'forecast_not_economically_supported']

### MELI (as_of 2026-12-26T19:20:00Z, reporting USD → valuation USD)
Source: `.cache/reports/research/MELI.json` sha256 `0fdd64a0d3b5d1fd…`; companyfacts body: `.cache/invest/analyze/meli/8c3b8b650cb72e991e556ef52b8e505e4a39fa5c2b833d3273cbc83cc7a113a5.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 26,762.0m vs SEC annual 20,335.0m (31.6%), vs SEC TTM[ytd_bridge_annual_plus_ytd_minus_prior_ytd] 26,762.0m (0%) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 7y rows |
| Terminal + EV | pass | own EV 55,113.8 vs doc 55,113.8; max rel diff 0.0 |
| Claims bridge → equity/share | pass | own equity 52,089.8 vs doc 52,089.8 (effective vps n/a, diagnostic vps 1027) vps own 1027; leases deducted 130 (finance leases deducted via leases field (debt excludes them)); unresolved=['minority_interest']; withheld=True |
| Currency/ADS/FX | warn | USD→USD, FX rate 1, ADS ratio 1 |
| Distributions (own state) | warn | state `payer_insufficient_forecast_evidence` (latest_annual_ordinary_dividend_stale_over_550d_and_no_recent_interim_continuity); own yield n/a; latest annual ordinary 6.624m 2018-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR -0.008 / 0.02253 / 0.04979; band 0.35 (medium); effective-available=False; diagnostic-available=True; publication own `withheld` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- authoritative valuation fields withheld in doc (publication.authoritative_valuation_fields_withheld); own bridge verified against diagnostic/conditional bridge (diagnostic vps 1027, effective published vps n/a), not as a published point estimate; refusal reasons: ['unbounded_claim:minority_interest', 'unbounded_senior_claims_point_estimate_refused', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible']
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- ADS ratio recorded as fallback (status=fallback_one_no_market_cross_check, ratio=1.0); per-share denominator not independently cross-checked
- payer with insufficient distribution forecast evidence; expected return is price-only (conditional)
- expected-return publication own status=withheld (affirmative=[]); diagnostic triple computed, authoritative path would not publish from this cached doc alone
- document missing_metrics (30): ['capex_intangible', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'deferred_revenue_noncurrent', 'depreciation_ppe', 'dividends_paid', 'equity_including_nci', 'interest_expense', 'interest_expense_long_term', 'interest_expense_short_term', 'lease_current', 'lease_liabilities', 'lease_noncurrent', 'minority_interest', 'noncontrolling_interest_income', 'payables']
- point estimate refused in doc: ['unbounded_claim:minority_interest', 'unbounded_senior_claims_point_estimate_refused', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible']
- segment/geography revenue present in doc (local-currency translation, e.g. MELI ARS/BRL sub-groups, is already reflected in consolidated USD companyfacts; verifier cannot independently re-translate local segment amounts from companyfacts)
- claim minority_interest: recorded status incomplete_document_extraction -- numeric in diagnostic bridge is not a verified zero/bound

### RACE (as_of 2026-12-26T19:20:00Z, reporting EUR → valuation USD)
Source: `.cache/reports/research/RACE.json` sha256 `e4859aac22c9bcc5…`; companyfacts body: `.cache/invest/analyze/race/5d457b83246741ef7255f7cca2396267b99f19c1427756cbca3439be3c70db9b.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 7146m vs SEC annual 7146m (0%), vs SEC TTM[unavailable] n/a (n/a) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 6y rows |
| Terminal + EV | pass | own EV 22,342.0 vs doc 22,342.0; max rel diff 0.0 |
| Claims bridge → equity/share | pass | own equity 20,819.0 vs doc 20,819.0 (effective vps n/a, diagnostic vps 119) vps own 119; leases deducted 0 (finance leases deducted via leases field (debt excludes them)); unresolved=['short_term_investments', 'lease_claim', 'preferred_stock']; withheld=True |
| Currency/ADS/FX | pass | EUR→USD, FX rate 1.069, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.007692; latest annual ordinary 529.7m 2025-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR -0.05604 / -0.04131 / -0.02743; band 0.35 (medium); effective-available=False; diagnostic-available=True; publication own `withheld` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- authoritative valuation fields withheld in doc (publication.authoritative_valuation_fields_withheld); own bridge verified against diagnostic/conditional bridge (diagnostic vps 119, effective published vps n/a), not as a published point estimate; refusal reasons: ['unbounded_claim:short_term_investments', 'unbounded_claim:lease_claim', 'unbounded_claim:preferred_stock', 'unbounded_senior_claims_point_estimate_refused', 'financial_statements_not_reconciled', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible']
- claim lease_claim: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim operating_lease_liabilities: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim short_term_investments: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- expected-return publication own status=withheld (affirmative=[]); diagnostic triple computed, authoritative path would not publish from this cached doc alone
- document missing_metrics (48): ['amortization_intangible', 'buybacks', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'debt_and_capital_leases', 'deferred_revenue', 'deferred_revenue_current', 'deferred_revenue_noncurrent', 'depreciation_ppe', 'dividends_paid', 'finance_lease_current', 'finance_lease_liabilities', 'finance_lease_noncurrent', 'interest_expense_long_term', 'interest_expense_short_term', 'lease_current']
- point estimate refused in doc: ['unbounded_claim:short_term_investments', 'unbounded_claim:lease_claim', 'unbounded_claim:preferred_stock', 'unbounded_senior_claims_point_estimate_refused', 'financial_statements_not_reconciled', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible']
- claim preferred_stock: recorded status no_disclosure_detected -- numeric in diagnostic bridge is not a verified zero/bound

### AEM (as_of 2026-12-26T19:20:00Z, reporting USD → valuation USD)
Source: `.cache/reports/research/AEM.json` sha256 `95758057510eefe1…`; companyfacts body: `.cache/invest/analyze/aem/c2297cbe59f570ff1a7a1fcc504bd01dc86e887c15d18b6ae5e18a60a43514fe.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 11,907.9m vs SEC annual 11,907.9m (0%), vs SEC TTM[unavailable] n/a (n/a) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 7y rows |
| Terminal + EV | pass | own EV 132,304.0 vs doc 132,304.0; max rel diff 1.8277200519877361e-16 |
| Claims bridge → equity/share | pass | own equity 134,848.6 vs doc 134,848.6 (effective vps n/a, diagnostic vps 267.9) vps own 267.9; leases deducted 125.2 (finance leases deducted via leases field (debt excludes them)); unresolved=['short_term_investments', 'minority_interest', 'preferred_stock']; withheld=True |
| Currency/ADS/FX | warn | USD→USD, FX rate 1, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.008459; latest annual ordinary 728.1m 2025-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR 0.02183 / 0.09636 / 0.1548; band 0.5 (low); effective-available=False; diagnostic-available=True; publication own `withheld` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- authoritative valuation fields withheld in doc (publication.authoritative_valuation_fields_withheld); own bridge verified against diagnostic/conditional bridge (diagnostic vps 267.9, effective published vps n/a), not as a published point estimate; refusal reasons: ['unbounded_claim:short_term_investments', 'unbounded_claim:minority_interest', 'unbounded_claim:preferred_stock', 'economic_validation_failure:implied_incremental_roic_extreme', 'unbounded_senior_claims_point_estimate_refused', 'economic_validation:implied_incremental_roic_extreme', 'financial_statements_not_reconciled', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible', 'forecast_not_economically_supported']
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim operating_lease_liabilities: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim short_term_investments: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- ADS ratio recorded as fallback (status=fallback_one_no_market_cross_check, ratio=1.0); per-share denominator not independently cross-checked
- expected-return publication own status=withheld (affirmative=[]); diagnostic triple computed, authoritative path would not publish from this cached doc alone
- document missing_metrics (47): ['amortization_intangible', 'buybacks', 'capex_intangible', 'cash_taxes_paid', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'debt_and_capital_leases', 'deferred_revenue', 'deferred_revenue_current', 'deferred_revenue_noncurrent', 'depreciation_ppe', 'finance_lease_current', 'finance_lease_liabilities', 'finance_lease_noncurrent', 'interest_expense', 'interest_expense_long_term']
- point estimate refused in doc: ['unbounded_claim:short_term_investments', 'unbounded_claim:minority_interest', 'unbounded_claim:preferred_stock', 'economic_validation_failure:implied_incremental_roic_extreme', 'unbounded_senior_claims_point_estimate_refused', 'economic_validation:implied_incremental_roic_extreme', 'financial_statements_not_reconciled', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible', 'forecast_not_economically_supported']
- claim minority_interest: recorded status incomplete_document_extraction -- numeric in diagnostic bridge is not a verified zero/bound
- claim preferred_stock: recorded status incomplete_document_extraction -- numeric in diagnostic bridge is not a verified zero/bound

### ASML (as_of 2026-12-23T00:00:00Z, reporting EUR → valuation USD)
Source: `.cache/reports/research/asml.json` sha256 `602c2949a861d2d9…`; companyfacts body: `.cache/invest/analyze/asml/645b25901dc8e038f2408cda8ffac20c984b5439773e1b734cccac51632e47cb.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | warn | actuals 39,473.5m vs SEC annual 32,667.3m (20.8%), vs SEC TTM[unavailable] n/a (n/a) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 5y rows |
| Terminal + EV | pass | own EV 148,705.0 vs doc 148,705.0; max rel diff 0.0 |
| Claims bridge → equity/share | warn | own equity 160,053.4 vs doc 160,053.4 (effective vps 411.6, diagnostic vps 411.6) vps own 411.6; leases deducted 0 (finance leases embedded in total_debt; leases field not deducted again); unresolved=['minority_interest', 'preferred_stock']; withheld=False |
| Currency/ADS/FX | pass | EUR→USD, FX rate 1.069, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.005217; latest annual ordinary 2550m 2025-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR -0.07077 / -0.05531 / -0.0408; band 0.35 (medium); effective-available=True; diagnostic-available=True; publication own `conditional_not_publishable` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- forecast-base revenue bridge: doc actuals 39,473.5m differs from SEC annual 20.8% and from SEC TTM n/a (method None; TTM unavailable where stated, e.g. ASML annual-only 20-F companyfacts with no interim XBRL durations).
- recorded total_debt differs from own SEC annual debt-component sum by 38.3% (basis: LongTermDebtNoncurrent+LongTermDebtCurrent(missing=0 flagged)); components recorded in JSON. Bridge arithmetic itself uses recorded claims.
- claim operating_lease_liabilities: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim minority_interest: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim preferred_stock: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- expected-return publication own status=conditional_not_publishable (affirmative=[]); diagnostic triple computed, authoritative path would not publish from this cached doc alone
- document missing_metrics (15): ['depreciation_rou', 'dividends_paid', 'finance_lease_current', 'finance_lease_noncurrent', 'interest_expense_long_term', 'interest_expense_short_term', 'lease_current', 'lease_liabilities', 'lease_noncurrent', 'minority_interest', 'operating_lease_current', 'operating_lease_liabilities', 'operating_lease_noncurrent', 'preferred_stock', 'short_term_borrowings']

### MSFT (as_of 2026-12-23T00:00:00Z, reporting USD → valuation USD)
Source: `.cache/reports/research/msft.json` sha256 `d2180099429874e6…`; companyfacts body: `.cache/invest/analyze/msft/c316df90b67a5581abbfcad2965162c92c61968a6317a2deb10ad9b66d38dde5.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 346,445.0m vs SEC annual 331,839.0m (4.4%), vs SEC TTM[ytd_bridge_annual_plus_ytd_minus_prior_ytd] 346,445.0m (0%) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 5y rows |
| Terminal + EV | pass | own EV 2,776,592.2 vs doc 2,776,592.2; max rel diff 0.0 |
| Claims bridge → equity/share | pass | own equity 2,782,895.2 vs doc 2,782,895.2 (effective vps 373.4, diagnostic vps 373.4) vps own 373.4; leases deducted 66,594.0 (finance leases deducted via leases field (debt excludes them)); unresolved=[]; withheld=False |
| Currency/ADS/FX | pass | USD→USD, FX rate 1, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.007763; latest annual ordinary 26,445.0m 2026-06-30 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR 0.007691 / 0.03627 / 0.06201; band 0.3 (medium); effective-available=True; diagnostic-available=True; publication own `missing_publication_evidence` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- expected-return publication own status=missing_publication_evidence (affirmative=[]); diagnostic triple computed, authoritative path would not publish from this cached doc alone
- document missing_metrics (13): ['capex_intangible', 'debt_and_capital_leases', 'finance_lease_current', 'finance_lease_noncurrent', 'interest_expense_long_term', 'interest_expense_short_term', 'lease_current', 'lease_liabilities', 'lease_noncurrent', 'minority_interest', 'operating_lease_current', 'preferred_stock', 'short_term_borrowings']

### VICI (as_of 2026-12-26T19:20:00Z, reporting USD → valuation USD)
Source: `.cache/reports/research/VICI.json` sha256 `5c85b0bc222306d0…`; companyfacts body: `.cache/invest/analyze/vici/4660c18330ce3d63376dbaf96617d0bf8005a51c96a7f3bfcc6c64523adb17c3.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 4006m vs SEC annual 4006m (0%), vs SEC TTM[ytd_bridge_annual_plus_ytd_minus_prior_ytd] 4156m (3.6%) |
| Forecast pyramid | warn | max rel diff None at exact; 0y rows |
| Terminal + EV | warn | own EV n/a vs doc n/a; max rel diff None |
| Claims bridge → equity/share | warn | own equity n/a vs doc n/a (effective vps n/a, diagnostic vps n/a) vps own n/a; leases deducted n/a (); unresolved=None; withheld=None |
| Currency/ADS/FX | pass | USD→USD, FX rate 1, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.0724; latest annual ordinary 1853m 2025-12-31 |
| Expected return (5y, partial 0.5) | warn | bear/central/bull CAGR n/a / n/a / n/a; band 0.35 (medium); effective-available=False; diagnostic-available=False; publication own `withheld` |
| Perturbations | warn | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- missing recorded assumption paths: ['revenue_growth', 'ebit_margin', 'cash_tax_rate', 'dep_amort_pct_revenue', 'capex_pct_revenue', 'nwc_pct_incremental_revenue', 'sbc_pct_revenue', 'share_dilution_pct']
- terminal/DCF recomputation unavailable: None
- claims bridge unavailable: valuation refused (['economic_validation_failure:implied_incremental_roic_extreme', 'vici: REIT valuation is missing/unresolved named assumptions: affo_multiple, noi_cap_rate (require positive affo_multiple <= 60 and noi_cap_rate in (0, 0.5))']); no per-share value fabricated
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- expected return unavailable: valuation refused (['economic_validation_failure:implied_incremental_roic_extreme', 'vici: REIT valuation is missing/unresolved named assumptions: affo_multiple, noi_cap_rate (require positive affo_multiple <= 60 and noi_cap_rate in (0, 0.5))']); no triple fabricated
- document missing_metrics (43): ['amortization_intangible', 'buybacks', 'capex', 'capex_intangible', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'debt_and_capital_leases', 'deferred_revenue', 'deferred_revenue_current', 'deferred_revenue_noncurrent', 'depreciation_rou', 'finance_lease_current', 'finance_lease_noncurrent', 'interest_expense_long_term', 'interest_expense_short_term', 'inventory']
- point estimate refused in doc: ['economic_validation_failure:implied_incremental_roic_extreme', 'vici: REIT valuation is missing/unresolved named assumptions: affo_multiple, noi_cap_rate (require positive affo_multiple <= 60 and noi_cap_rate in (0, 0.5))']
- valuation template refused (recorded): status=refused template=None refusal=vici: REIT valuation is missing/unresolved named assumptions: affo_multiple, noi_cap_rate (require positive affo_multiple <= 60 and noi_cap_rate in (0, 0.5)); available actuals/distributions verified, no per-share value computed

## Perturbation table (signed % change in own value/share; central 5y CAGR pp change in brackets)

| Perturbation | KO | MCD | TSM | MELI | RACE | AEM | ASML | MSFT | VICI |
|---|---|---|---|---|---|---|---|---|---|
| wacc_minus_50bp | +16.18% [1.076] | +17.13% [1.396] | +5.50% [0.2849] | +7.70% [0.4343] | +7.49% [0.2642] | +9.10% [1.073] | +5.32% [0.2477] | +10.71% [0.7909] | — |
| wacc_plus_50bp | -12.40% [-0.851] | -13.44% [-1.122] | -4.95% [-0.2564] | -6.81% [-0.3788] | -6.58% [-0.231] | -7.73% [-0.9411] | -4.77% [-0.2252] | -8.93% [-0.6656] | — |
| terminal_growth_minus_25bp | -4.43% [-0.4638] | -4.98% [-0.6146] | -0.06% [-0.009523] | -1.02% [-0.1372] | -1.59% [-0.1807] | -1.89% [-0.3571] | -1.07% [-0.16] | -2.90% [-0.374] | — |
| terminal_growth_plus_25bp | +5.05% [0.5094] | +5.61% [0.6686] | +0.06% [0.00879] | +1.08% [0.1432] | +1.69% [0.1876] | +2.05% [0.3795] | +1.13% [0.1654] | +3.17% [0.3986] | — |
| revenue_growth_minus_100bp | -4.67% [-0.3976] | -5.21% [-0.535] | -3.89% [-0.4034] | -5.38% [-0.5982] | -4.92% [-0.3839] | -5.08% [-0.8312] | -3.42% [-0.3076] | -4.15% [-0.4366] | — |
| revenue_growth_plus_100bp | +4.85% [0.404] | +5.40% [0.5433] | +4.04% [0.4067] | +5.64% [0.6069] | +5.14% [0.3844] | +5.33% [0.8437] | +3.54% [0.3082] | +4.29% [0.4428] | — |
| ebit_margin_minus_100bp_explicit_and_terminal | -3.81% [-0.2391] | -2.77% [-0.2209] | -2.33% [-0.1153] | -8.01% [-0.4348] | -3.99% [-0.1219] | -1.81% [-0.2262] | -2.79% [-0.1271] | -2.35% [-0.1687] | — |
| ebit_margin_plus_100bp_explicit_and_terminal | +3.81% [0.2384] | +2.77% [0.2204] | +2.33% [0.1156] | +8.01% [0.448] | +3.99% [0.1238] | +1.81% [0.2245] | +2.79% [0.1261] | +2.35% [0.1687] | — |
| shares_plus_5pct | -4.76% [-0.34] | -4.76% [-0.4637] | -4.76% [-0.2915] | -4.76% [-0.3943] | -4.76% [-0.1951] | -4.76% [-0.6268] | -4.76% [-0.2045] | -4.76% [-0.4329] | — |
| shares_minus_5pct | +5.26% [0.3706] | +5.26% [0.5032] | +5.26% [0.3182] | +5.26% [0.4288] | +5.26% [0.2139] | +5.26% [0.6765] | +5.26% [0.224] | +5.26% [0.4702] | — |
| fx_plus_minus_10pct | n/a | n/a | — | n/a | — | n/a | — | n/a | — |
| dividend_yield_minus_50bp_hypothetical_on_own_yield | +0.00% [-0.485] | +0.00% [-0.3908] | — | — | +0.00% [-0.5993] | +0.00% [-0.3483] | +0.00% [-0.6363] | +0.00% [-0.4373] | — |
| dividend_yield_plus_50bp_hypothetical_on_own_yield | +0.00% [0.4759] | +0.00% [0.3852] | — | — | +0.00% [0.5847] | +0.00% [0.3439] | +0.00% [0.6196] | +0.00% [0.43] | — |
| fx_usd_per_reporting_plus_10pct | — | — | +10.00% [1.094] | — | +10.00% [0.8917] | — | +10.00% [0.9986] | — | — |
| fx_usd_per_reporting_minus_10pct | — | — | -10.00% [-1.18] | — | -10.00% [-0.9735] | — | -10.00% [-1.095] | — | — |
| dividend_yield_plus_minus_50bp | — | — | n/a | n/a | — | — | — | — | — |
| all_perturbations | — | — | — | — | — | — | — | — | n/a |

Directions expected: WACC↑→value↓; terminal/revenue growth↑→value↑; margin↑→value↑; shares↑→value/share↓; FX (USD per reporting)↑→USD value↑ (USD price held fixed); yield↑→return↑ (value unchanged).

## Refused and diagnostic-only valuations (no fabricated per-share value)

- **TSM**: refused=False, authoritative_withheld=True, status='conditional_on_unresolved_claims', published=n/a, diagnostic/conditional=157.5; refusal reasons: ['unbounded_claim:short_term_investments', 'unbounded_claim:minority_interest', 'unbounded_claim:preferred_stock', 'economic_validation_failure:unsubstantiated_capex_pct_revenue_departure', 'unbounded_senior_claims_point_estimate_refused', 'economic_validation:unsubstantiated_capex_pct_revenue_departure', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible', 'forecast_not_economically_supported']
- **MELI**: refused=False, authoritative_withheld=True, status='conditional_on_unresolved_claims', published=n/a, diagnostic/conditional=1027; refusal reasons: ['unbounded_claim:minority_interest', 'unbounded_senior_claims_point_estimate_refused', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible']
- **RACE**: refused=False, authoritative_withheld=True, status='conditional_on_unresolved_claims', published=n/a, diagnostic/conditional=119; refusal reasons: ['unbounded_claim:short_term_investments', 'unbounded_claim:lease_claim', 'unbounded_claim:preferred_stock', 'unbounded_senior_claims_point_estimate_refused', 'financial_statements_not_reconciled', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible']
- **AEM**: refused=False, authoritative_withheld=True, status='conditional_on_unresolved_claims', published=n/a, diagnostic/conditional=267.9; refusal reasons: ['unbounded_claim:short_term_investments', 'unbounded_claim:minority_interest', 'unbounded_claim:preferred_stock', 'economic_validation_failure:implied_incremental_roic_extreme', 'unbounded_senior_claims_point_estimate_refused', 'economic_validation:implied_incremental_roic_extreme', 'financial_statements_not_reconciled', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible', 'forecast_not_economically_supported']
- **VICI**: refused=True, authoritative_withheld=True, status='refused', published=n/a, diagnostic/conditional=n/a; refusal reasons: ['economic_validation_failure:implied_incremental_roic_extreme', 'vici: REIT valuation is missing/unresolved named assumptions: affo_multiple, noi_cap_rate (require positive affo_multiple <= 60 and noi_cap_rate in (0, 0.5))']

## Hand-verified expected-return examples

- **KO (overvalued (price > value))**: price/value gap -0.3569 (fraction), ratio_now P/(V×mult)=1.555, EV-rollforward factor(5y)=1.146, share multiplier=0.995, future intrinsic=69.44, ratio_future (partial 0.5)=1.278, end price=88.71, price total=-0.05693, distribution total (own yield×5, simple)=0.1082, central total=0.05125 → CAGR 0.01005. Bear/bull use multipliers 0.7/1.3 at the same convergence.
- **AEM (undervalued (price < value))**: price/value gap 0.5623 (fraction), ratio_now P/(V×mult)=0.6401, EV-rollforward factor(5y)=1.226, share multiplier=0.9851, future intrinsic=322.3, ratio_future (partial 0.5)=0.82, end price=264.3, price total=0.5417, distribution total (own yield×5, simple)=0.0423, central total=0.584 → CAGR 0.09636. Bear/bull use multipliers 0.5/1.5 at the same convergence.

## Summary of discrepancies and caveats

- **TSM / annual_extraction_vs_history [warn]**: revenue: warn (ann n/a vs hist n/a, diff n/a); operating_income: warn (ann n/a vs hist n/a, diff n/a); net_income: warn (ann n/a vs hist n/a, diff n/a); pretax_income: warn (ann n/a vs hist n/a, diff n/a); income_tax_expense: warn (ann n/a vs hist n/a, diff n/a); cash_taxes_paid: warn (ann n/a vs hist n/a, diff n/a); depreciation_amortization: warn (ann n/a vs hist n/a, diff n/a); capex_tangible: warn (ann n/a vs hist n/a, diff n/a); operating_cash_flow: warn (ann n/a vs hist n/a, diff n/a); cas
- **TSM / actuals_bridge_to_sec_revenue [warn]**: doc_actuals_revenue_m=3809054.0
- **TSM / currency_ads_fx [warn]**: rel_ads_shares=None; reporting_mismatch=True; ads_status=verified_from_annual_filing_cover_ads_disclosure
- **TSM / shareholder_distributions [warn]**: state=payer_insufficient_forecast_evidence yield=None
- **MELI / currency_ads_fx [warn]**: rel_ads_shares=0.0; reporting_mismatch=False; ads_status=fallback_one_no_market_cross_check
- **MELI / shareholder_distributions [warn]**: state=payer_insufficient_forecast_evidence yield=None
- **AEM / currency_ads_fx [warn]**: rel_ads_shares=0.002870557955987496; reporting_mismatch=False; ads_status=fallback_one_no_market_cross_check
- **ASML / actuals_bridge_to_sec_revenue [warn]**: doc_actuals_revenue_m=39473.5; diff_pct_actuals_vs_annual=20.83490218046793
- **ASML / capital_claims_bridge [warn]**: max_rel_diff=0.0; debt_diff_pct_vs_sec_sum=38.304220091552985
- **VICI / forecast_pyramid [warn]**: 
- **VICI / terminal_and_enterprise_value [warn]**: 
- **VICI / capital_claims_bridge [warn]**: debt_diff_pct_vs_sec_sum=None
- **VICI / expected_return [warn]**: publication=withheld; effective_available=False; diagnostic_available=False
- **VICI / perturbations [warn]**: 

Caveats: (1) Forecast-base actuals are trailing-twelve-months snapshots ending at the latest interim period, a different period from the SEC annual at the filing report date. Our own SEC TTM reconstruction (YTD bridge: annual + current YTD - prior YTD) reproduces the recorded TTM actuals for the US filers in the selected set (per-metric diffs in JSON); annual-only 20-F/40-F filers (ASML/TSM/RACE/AEM) have no distinct TTM in companyfacts, so the bridge passes only via the SEC annual where the doc anchor is annual, and is flagged warn where it is not -- not hidden. IFRS filers are extracted from ifrs-full with the reporting-currency unit preferred (TSM TWD over its USD convenience units; RACE EUR). (2) Recorded claims include FMP-alternative amounts (e.g. nonoperating assets) that are not in SEC companyfacts; bridge arithmetic is verified given recorded claims, and missing_unresolved/unavailable_assumed_zero/incomplete claims are flagged, never treated as verified zeros. (3) Cached research docs contain no integrated expected-return row; expected returns above are independent recomputations. Where authoritative fields are withheld (TSM/MELI/RACE/AEM) only the diagnostic triple exists and `effective_expected_return_available=false` in JSON; fully refused VICI has no triple at all. (4) FX/ADR cross-checks are identities among recorded amounts (claims cash/SEC annual cash, profile/ci revenue ratio, reciprocal rate, claims-shares x ADS-ratio vs SEC ordinary shares): they verify internal translation consistency, not the market FX rate itself. TSM ci metadata reporting_currency=USD vs TWD amounts is flagged as a discrepancy, not normalised away (its 2022-2024 history is USD-converted from companyfacts USD units while 2025 ci.actuals are TWDm; the matched companyfacts body contains no 2025 annual records at all -- 2024 supplementary cross-check per unit is in JSON). MELI consolidated USD statements already translate ARS/BRL subsidiaries; local-currency segment re-translation cannot be independently reproduced from consolidated companyfacts. (5) REIT VICI valuation is refused (missing affo_multiple/noi_cap_rate) and recorded as such; O/UNH/DG/NOV final-cohort docs exist but are outside this 9-company selection (re-run with --tickers to extend).

