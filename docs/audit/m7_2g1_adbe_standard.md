# Analysis run status

## Per-ticker status
| Ticker | Status | Reason | Independent research sections |
|---|---|---|---|
| ADBE | Complete | price acquired and a fully bounded valuation was published | source, business_model, financial_position, management_and_governance, management_guidance_and_accuracy, red_flags, news_and_material_developments, geopolitical_and_regulatory_exposure, sector_and_cycle, ai_roles, geopolitical_exposure_assessment |

> Status: **Complete.** Every ticker acquired a market price and published a bounded valuation.


# Consolidated Investment Research Comparison

| Ticker | Company | Price / ccy | Base value | Upside/(downside) | Global contraction / Base / Stronger growth (shared scenarios; company outcome varies) | WACC / COE (β) | TV % EV | Peer basket count | Quant. dep. edges | External target (internal vs target) | Claim status | Confidence | Data / Model / Business | Risk eligible | Allocation eligible | Manual review |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|---|
| ADBE | ADOBE INC. | 209.30 USD | 309.51 | 47.9% | 294.83 / 309.51 / 318.52 | 9.5% / 9.9% (β 1.10) | 67.5% | business_similarity:5, size_matched:5, growth_similarity:5, capital_intensity_similarity:5 | 0 | 240.39 (28.8%) | conditional | medium | medium / medium / medium | True | False | True |

**Notes:** Confidence is separate from business risk, data quality and investment attractiveness. All valuations are independent internal estimates frozen before external analyst retrieval; external targets are comparison context only and never feed back into assumptions. Conditional claim status means unresolved optional/senior claims are bounded in the range; refused means an unbounded claim prevented point-estimate publication.



## Shared-factor reuse verification

- Companies analyzed: ADBE
- Companies with shared-factor registry: 1; common registry factor IDs: 12
- Shared scenario factor paths common to 1 companies: ['brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly', 'enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly', 'eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly', 'jet_fuel_crack_spread.price.global.standard.usd_per_bbl.usd.spot.quarterly', 'semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly', 'semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly', 'top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly', 'us_import_tariff_on_eu_luxury_goods.tariff_rate.united_states.eu_luxury_goods.percent.none.ad_valorem.quarterly', 'us_ten_year_real_yield.level.united_states.standard.percent.none.real.daily']
- Quantitative edge factor reuse across companies: {}
- Verification note: Shared-factor registry IDs and shared scenario paths are necessary but NOT sufficient evidence of quantitative integration. Quantitative transmission is verified separately through compiled active edges, financial-statement effects, isolated-factor schedules without generic overlays, and actual valuation scenario audits. If registry IDs match but no factor appears in quantitative_valuation_transmission_reused_across_companies, the shared factor was not demonstrated to transmit numerically into valuation for multiple companies.

---

# Investment Research Report — ADOBE INC. (ADBE)

**As of:** 2026-12-20T00:00:00Z | **Price:** 209.30 USD | **Valuation currency:** USD | **Base intrinsic value:** 309.51 | **Upside/(downside):** 47.9% | **Confidence:** medium
**Point-in-time observation:** market snapshot 2026-12-24T20:50:51.461591Z (quote_retrieved_after_requested_cutoff); requested cutoff 2026-12-20T00:00:00Z
**Research depth:** standard | **Horizon:** 6 years | **Frozen fingerprint:** `4acd5b4aed88e9104b34d837ac318115ffb8529989b319ef24478681430e12d1`
**Analysis status:** Complete — price acquired and a fully bounded valuation was published | **Financial freshness:** newer_earnings_release_not_fully_incorporated (anchor 2026-08-28) | **Red-flag coverage:** 30.8%

## Executive investment thesis
Internal independent base value is **309.51 USD per share**, versus reference price 209.30 (47.9% base case). Plausible value range: 261.25-384.96 (combined plausible range incl. sensitivities and claim bounds).
ADOBE INC. is classified as unclassified business model (insufficient evidence); latest revenue is 25,970.0 USD_m with operating margin n/a.

### Strongest counter-thesis
No adversarial counter-thesis returned; review material challenges, red flags and scenario limitations below as the counter-case.

## Current financial position
- SEC anchor period: 2025-11-28 (`ttm_income_from_sec_10q_bridge`); reporting currency USD; valuation currency USD.
- Revenue 25,970.0; operating income 9,271.0; net income 7,284.0; operating cash flow 10,806.0; capex 179.0; total debt 6,210.0; cash & investments 6,595.0; equity 11,623.0.
- Margins/ratios: operating margin n/a; net margin 28.0%; FCF margin n/a; capex/revenue 0.7%; debt/assets 21.1%.
- Interim/TTM reconciliation: available=True, latest quarter=2026-08-28, TTM revenue=25,970.0, TTM operating income=9,271.0, TTM supersedes annual=True; subsequent filings captured=13.
- Annual SEC/FMP reconciliation: revenue SEC 23,769.0 vs FMP 26,642.0 [warning]; operating_income SEC 8,706.0 vs FMP 9,428.0 [warning]; net_income SEC 7,130.0 vs FMP 7,293.0 [pass]; capex SEC 179.0 vs FMP 230.0 [warning]; depreciation_amortization SEC 818.0 vs FMP 810.0 [pass]
- Alternative-source claim fills: minority_interest=0.0 (FMP balance sheet); finance_lease_liabilities=451.0 (FMP balance sheet); nonoperating_assets=0.0 (FMP balance sheet)
- FX translation: None 1.0 (same_currency, observation None); ADS/listing ratio estimate 1.0 (estimated_from_sec_shares_vs_market_cap_and_price).
- Claim bridge: base assumes unresolved items zero, marked conditional; bounded equity range 309.51-309.51 per share (claim upper bound 0.0 USD_m; omitted-asset bound 0.0).
- Unresolved/bounded claim items: lease_claim. Method: Unresolved optional/senior claims assumed zero in reported analytic point value; bounded range deducts stale/peer-derived upper bound from equity and adds bounded omitted investment assets; unbounded items trigger refusal.
  - lease_claim (claim): bound 0.0 — all 7 comparable peers that report lease_claim report an explicit zero; peer-evidence zero bound

## Economic and competitive positioning
- Classification: **unclassified business model (insufficient evidence)**; business tags: n/a.
- Geopolitical/regulatory evidence: RES_SEC_ADBE_10K_2026-01-15_1_f05c4e91: As a multinational corporation, we are subject to a number of risks, including from global adverse economic and geopolitical conditions, that are uncertain and ; RES_SEC_ADBE_10K_2026-01-15_0_8d02c1a2: These regulations and the evolving AI regulatory environment may, among other impacts, result in inconsistencies among AI regulations and frameworks across juri; RES_SEC_ADBE_10K_2026-01-15_3_10c0c3cc: For further information about specific litigation and proceedings, see the section titled “Legal Proceedings” contained in Part II, Item 8, Note 16 of our Notes; RES_SEC_ADBE_10K_2026-01-15_2_b63ce638: Additionally, our enterprise sales pattern has historically been, and is expected to remain, uneven, where a higher percentage of a quarter’s total sales occur 
- Macro/sector context: sector: Technology; macro: CPI YoY 0.04% (2026-11-01), core CPI YoY 0.03% (2026-11-01), unemployment 4.00% (2026-11-01); conditions source: production_live (ok_with_stale)

## Management assessment
Management/governance evidence excerpts acquired: 1; AI management assessment unavailable or failed grounding validation.
- Governance/guidance evidence IDs: RES_SEC_ADBE_10K_2026-01-15_2_72c1f081

## Management guidance and historical accuracy
- Guidance/outlook evidence records: 0; IDs: none.
- Historical revenue CAGR: 10.5%; operating margin history average: 34.0%; capex/revenue history median: 0.8%.
- Limitation: no explicit quantitative guidance parsed from available disclosures; no explicit quantitative management guidance parsed; no guidance assumption anchor or accuracy score is available; guidance credibility withheld: fewer than 3 commitments with like-for-like realised actuals were evaluated

## Peer comparisons
- Discovery: SEC EDGAR SIC Atom inactive/active filer listing + SEC company_tickers CIK mapping + FMP profile business/industry/size similarity; no valuation multiples used for selection
- **business_similarity:** included ['APPF', 'ALRM', 'AMPL', 'ALKT', 'API'] (count 5, adequate=True); median EV/EBITDA 41.4x, EV/EBIT 32.0x, P/E 37.8x, revenue CAGR 19.7%, operating margin 0.0%, capex/revenue 1.6%.
- **size_matched:** included ['APPF', 'ACIW', 'APPN', 'ALRM', 'AMPL'] (count 5, adequate=True); median EV/EBITDA 41.4x, EV/EBIT 32.0x, P/E 38.2x, revenue CAGR 18.5%, operating margin 13.2%, capex/revenue 0.7%.
- **growth_similarity:** included ['ACIW', 'ALRM', 'APPN', 'AMPL', 'API'] (count 5, adequate=True); median EV/EBITDA 123.9x, EV/EBIT 16.5x, P/E 30.9x, revenue CAGR 10.4%, operating margin 0.1%, capex/revenue 1.2%.
- **capital_intensity_similarity:** included ['APPF', 'ACIW', 'APPN', 'API', 'ALRM'] (count 5, adequate=True); median EV/EBITDA 27.4x, EV/EBIT 32.0x, P/E 37.8x, revenue CAGR 10.4%, operating margin 13.2%, capex/revenue 0.7%.
  - ACIW (ACI Worldwide, Inc.): period 2025-12-31, US_GAAP, revenue 1,759.8 USD_m, op margin 18.7%, EV/EBITDA 11.8x, period drift 33d, warnings []
  - ALKT (Alkami Technology, Inc.): period 2025-12-31, US_GAAP, revenue 443.6 USD_m, op margin -12.1%, EV/EBITDA n/ax, period drift 33d, warnings []
  - ALRM (Alarm.com Holdings, Inc.): period 2025-12-31, US_GAAP, revenue 1,011.2 USD_m, op margin 13.2%, EV/EBITDA 13.4x, period drift 33d, warnings []
  - AMPL (Amplitude, Inc.): period 2025-12-31, US_GAAP, revenue 343.2 USD_m, op margin 0.0%, EV/EBITDA 234.5x, period drift 33d, warnings []
  - API (Agora, Inc.): period 2025-12-31, US_GAAP, revenue 141.1 USD_m, op margin -6.7%, EV/EBITDA n/ax, period drift 33d, warnings []
  - APPF (AppFolio Inc.): period 2025-12-31, US_GAAP, revenue 950.8 USD_m, op margin 16.1%, EV/EBITDA 41.4x, period drift 33d, warnings []
  - APPN (Appian Corporation): period 2025-12-31, US_GAAP, revenue 726.9 USD_m, op margin 0.1%, EV/EBITDA 397.9x, period drift 33d, warnings []
- Peer valuation method: 333.30 per share (range [293.93617503988384, 1028.2509738188528]).

## Economic dependency analysis
- Lifecycle: discovered 0, validated/accepted 0, quantified 0, qualitative/unquantified 0; compiled active 0 (quantitative 0); affecting financial statements 0; actually affecting valuation 0; planner rounds 1.
- Stopping reasons: [[]]
- Shared-factor reuse: [] (shared registry factors: 14; unique shared keys: 12); compiled active quantitative affecting valuation: 0.
- Shared-scenario valuation changes (labeled by actual transmission source):
  - GLOBAL_INFLATION_SHOCK: -0.67 per share (-0.2%), channels ['revenue_growth', 'ebit_margin']; dependency_only=False; generic_overlay_applied=True; source no_quantitative_dependency_schedule_for_scenario
  - SUPPLY_DISRUPTION: -3.26 per share (-1.1%), channels ['revenue_growth', 'ebit_margin']; dependency_only=False; generic_overlay_applied=True; source no_quantitative_dependency_schedule_for_scenario
  - TARIFF_ESCALATION_PARTIAL_YEAR: -1.87 per share (-0.6%), channels ['revenue_growth', 'ebit_margin']; dependency_only=False; generic_overlay_applied=True; source no_quantitative_dependency_schedule_for_scenario

## Cost of capital and terminal reliability
- Beta: selected 1.0993 (company input 1.4179; raw company beta 1.5219; source Yahoo Finance monthly adjusted close vs SPY; window monthly_5y; observations 59; correlation 0.597; reliability high).
- Beta selection: reliability-weighted beta: 85% raw beta 1.5219 + 15% peer_median_5y 0.8287; company beta reliability=high, correlation=0.5968470635346682, observations=59; uncertainty range {'low': 0.4250090350415181, 'base': 1.099252340115986, 'high': 1.521903524681439, 'basis': 'min/max across available monthly company windows and peer 5y betas; includes raw negative/noisy observations if present and is not clamped', 'company_own_base': 1.4179171206573216, 'includes_final_selected_beta': True}.
- WACC 9.5%; COE 9.9%; country CRP 0.2% (domicile-based country exposure (FMP profile country), not revenue-weighted; peer beta set from discovered peer profiles).
- Reliability: central_estimate_allowed_with_reliability_checks; WACC-terminal growth spread 6.5%; terminal share 67.5%; WACC +1pp value change 13.0%; g +0.5pp value change 4.3%; refusal reasons [].

## Scenario-specific forecasts and financial statements
- **Deterministic base forecast** [`base`] — factor direction: generic/base; company outcome: **base**; value 309.51 (47.9% vs market; Δ 0.00 vs base); type=base; company-level bear/bull: True; channels modeled []; omitted []; year1 revenue/EBIT n/a/n/a; final revenue/EBIT n/a/n/a.
- **Global contraction (shared macro scenario)** [`bear`] — factor direction: adverse_global_demand_activity; company outcome: **adverse_company_outcome**; value 294.83 (40.9% vs market; Δ -14.68 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled ['revenue_growth', 'ebit_margin']; omitted ['demand/volume response beyond explicitly mapped factor', 'competitive response', 'management mitigation', 'balance-sheet/financing feedback']; year1 revenue/EBIT n/a/n/a; final revenue/EBIT n/a/n/a.
- **Global stronger growth (shared macro scenario)** [`bull`] — factor direction: favorable_global_demand_activity; company outcome: **favorable_company_outcome**; value 318.52 (52.2% vs market; Δ 9.01 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled ['revenue_growth', 'ebit_margin']; omitted ['demand/volume response beyond explicitly mapped factor', 'competitive response', 'management mitigation', 'balance-sheet/financing feedback']; year1 revenue/EBIT n/a/n/a; final revenue/EBIT n/a/n/a.
- **Global inflation shock (shared macro scenario)** [`GLOBAL_INFLATION_SHOCK`] — factor direction: adverse_cost_inflation; company outcome: **adverse_company_outcome**; value 308.84 (47.6% vs market; Δ -0.67 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled ['revenue_growth', 'ebit_margin']; omitted ['demand/volume response beyond explicitly mapped factor', 'competitive response', 'management mitigation', 'balance-sheet/financing feedback']; year1 revenue/EBIT n/a/n/a; final revenue/EBIT n/a/n/a.
- **Supply disruption (shared factor scenario)** [`SUPPLY_DISRUPTION`] — factor direction: adverse_supply; company outcome: **adverse_company_outcome**; value 306.25 (46.3% vs market; Δ -3.26 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled ['revenue_growth', 'ebit_margin']; omitted ['demand/volume response beyond explicitly mapped factor', 'competitive response', 'management mitigation', 'balance-sheet/financing feedback']; year1 revenue/EBIT n/a/n/a; final revenue/EBIT n/a/n/a.
- **Tariff escalation (shared factor scenario)** [`TARIFF_ESCALATION_PARTIAL_YEAR`] — factor direction: adverse_tariffs; company outcome: **adverse_company_outcome**; value 307.64 (47.0% vs market; Δ -1.87 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled ['revenue_growth', 'ebit_margin']; omitted ['demand/volume response beyond explicitly mapped factor', 'competitive response', 'management mitigation', 'balance-sheet/financing feedback']; year1 revenue/EBIT n/a/n/a; final revenue/EBIT n/a/n/a.
- Scenario interpretation: shared macro scenarios are factor-direction scenarios with consistent factor realizations across companies; their company-level economic outcome depends on company exposures and may invert relative to the macro label (for example, an airline can benefit from lower oil prices in a global contraction). They are not mechanically reordered and are distinct from isolated single-factor sensitivities in the dependency section.
- Base assumptions: capex_pct_revenue=0.0069,0.0069,0.0069,0.0069,0.0069,0.0069; ebit_margin=0.3399,0.3399,0.3399,0.3399,0.3399,0.3399; nwc_pct_incremental_revenue=0.0200,0.0200,0.0200,0.0200,0.0200,0.0200; revenue_growth=0.1053,0.0902,0.0752,0.0601,0.0451,0.0300
- Terminal assumptions: terminal growth 3.0%, terminal ROIC 25.0%, terminal margin 36.6%; terminal value share 67.5%.

## Independent valuation ranges and methods
- Scenario/method range: low 294.83, base 309.51, high 338.77; basis: min/max of scenario values, applicable method outputs and claim-bound equity range; not a probability-weighted confidence interval.
- Determination sensitivity range: 261.25-384.96 (18 one-at-a-time perturbations; deterministic, not a statistical confidence interval).
- Combined plausible range (scenarios + methods + claim bounds + sensitivities): 261.25-384.96. Reconciliation: WACC/terminal/growth sensitivities span 261.25-384.96, extending the scenario/method range; the published low/high excludes discount-rate sensitivity by design and is reconciled here.
- Claim-bound endpoints (included in combined range): 309.51 to 309.51.
- consolidated_fcff_dcf (applicable=True): value 309.51; warnings []; refusal None
- multi_stage_fade_fcff (applicable=True): value 338.77; warnings []; refusal None
- peer_valuation (applicable=True): value 333.30; warnings ['excluded_peer:ALKT:peer EV/EBITDA metric not acquired', 'excluded_peer:AMPL:invalid or outlier EV/EBITDA multiple 234.48', 'excluded_peer:API:peer EV/EBITDA metric not acquired', 'excluded_peer:APPN:invalid or outlier EV/EBITDA multiple 397.86']; refusal None

## Market-implied expectations and reverse valuation
- Reverse DCF: {'growth_shift': {'model': 'reverse_dcf_fcff', 'unknown': 'growth_shift', 'target_value_per_share': 209.3, 'bounds': [-0.15, 0.15], 'solutions': [-0.08033795855008065], 'solution_count': 1, 'solved': True, 'multiple_solutions': False, 'no_solution': False, 'implied_parameter': -0.08033795855008065, 'implied_path': [0.02493988381216071, 0.009884315339712443, -0.005171253132735837, -0.020226821605184103, -0.03528239007763238, -0.05033795855008065]}, 'margin_shift': {'model': 'reverse_dcf_fcff', 'unknown': 'margin_shift', 'target_value_per_share': 209.3, 'bounds': [-0.35, 0.5], 'solutions': [-0.11901784844812932], 'solution_count': 1, 'solved': True, 'multiple_solutions': False, 'no_solution': False, 'implied_parameter': -0.11901784844812932, 'implied_path': [0.22085084471026753, 0.22085084471026753, 0.22085084471026753, 0.22085084471026753, 0.22085084471026753, 0.22085084471026753]}, 'terminal_growth': {'model': 'reverse_dcf_fcff', 'unknown': 'terminal_growth', 'target_value_per_share': 209.3, 'bounds': [0.0, 0.09017111768763762], 'solutions': [], 'solution_count': 0, 'solved': False, 'multiple_solutions': False, 'no_solution': True}, 'wacc': {'model': 'reverse_dcf_fcff', 'unknown': 'wacc', 'target_value_per_share': 209.3, 'bounds': [0.034999999999999996, 0.2], 'solutions': [0.12724598106229676], 'solution_count': 1, 'solved': True, 'multiple_solutions': False, 'no_solution': False, 'implied_parameter': 0.12724598106229676}}
- Market-implied: None
- Sensitivities: ['wacc_terminal_growth', 'revenue_growth_ebit_margin']

## External analyst comparison
- Frozen before external retrieval: True (freeze at 2026-12-24T21:46:03.434255Z); fingerprint `4acd5b4aed88e9104b34d837ac318115ffb8529989b319ef24478681430e12d1`.
- External target consensus 240.39; internal vs external 28.8%; external grades consensus None.

## Economic validation, financial and management red flags
- Economic validation: material departures 2; revisions 2; peer medians {'revenue_cagr': 0.18451733616390764, 'operating_margin': 0.0008377617317594234, 'capex_pct_revenue': 0.012058954890576151, 'ev_ebitda': 41.37592626788481}; guidance evidence 1, capacity evidence 7, pricing 7, competitive 4.
- Forecast checks: []; macro/sector checks: [{'name': 'shared_conditions_used', 'condition_count': 18, 'condition_ids': ['BAMLH0A0HYM2', 'CPIAUCSL', 'CPILFESL', 'DCOILWTICO', 'DEXCHUS', 'DEXJPUS', 'DEXUSEU', 'DFII10', 'INDPRO', 'MORTGAGE30US', 'NFCI', 'PAYEMS']}]
- 7.2E red-flag coverage: overall **partially_assessed** (assessed 30.8%; 39 applicable rules; counts {'fully_assessed': 11, 'partially_assessed': 1, 'insufficient_evidence': 12, 'unassessed': 15, 'not_applicable': 19}).
- Authoritative 7.2E findings by cause (financial-data-quality, business-durability, management/governance, model-uncertainty):
  - **reported_earnings_reliability**: findings 16, actionable 0, max severity none/low; representative ACC_RECEIVABLES: Receivables grew +13.1% vs revenue +10.5% (gap +2.6%).
  - **business_durability**: findings 9, actionable 0, max severity low/unknown; representative BUS_INDUSTRY_TEMPLATE: No industry template applied for software industry; diagnostic proposal emitted.
  - **capital_discipline**: findings 6, actionable 0, max severity none/immaterial; representative CAP_DEBT_BUYBACK: Buybacks not primarily debt-funded.
  - **management_and_governance**: findings 8, actionable 0, max severity none/unknown; representative GOV_BOARD_INDEPENDENCE: Board-independence data unavailable.
- Supplementary legacy heuristic diagnostics (non-authoritative; superseded by 7.2E where both apply): cash_conversion=clear; leverage=clear; capex_intensity=clear; evidence_keyword:litigation=flagged (+4 more)

## Confidence, uncertainty and evidence quality
- Overall confidence: **medium** (61.0/100).
- financial_data_quality: medium (55.0/100) — ['annual/SEC-FMP reconciliation warnings', 'valuation uses TTM income with annual cash-flow ratios', '1 unresolved claim/bridge items bounded/assumed', 'ADS ratio estimate low confidence', '13 subsequent filings captured']
- model_uncertainty: medium (69.5/100) — ['2 material forecast departures from history/peers', '2 forecasts revised/rejected by economic validation', 'no quantitatively integrated dependency edges']
- company_business_risk: medium (55.8/100) — ['business risk capped at 56 because only 31% of risk categories were assessed']
- Dominant uncertainty inputs: [{'input': 'wacc_plus_1pp', 'value_change_per_share': -40.351331879074394, 'sensitivity': None}, {'input': 'revenue_growth_plus_1pp', 'value_change_per_share': 15.1432337835912, 'sensitivity': None}, {'input': 'terminal_growth_plus_50bp', 'value_change_per_share': 13.254869450889998, 'sensitivity': None}, {'input': 'ebit_margin_plus_1pp', 'value_change_per_share': 8.419987164579425, 'sensitivity': None}, {'input': 'capex_minus_1pct_revenue', 'value_change_per_share': 2.3990376708342183, 'sensitivity': None}]
- Attractiveness note: Valuation upside/downside vs price is reported separately and is not the same as confidence, business risk or data quality.
- Uncertainty interval note: Valuation range combines scenarios, method outputs, claim-bound adjustments and explicit AI/economic challenges; intervals widen rather than average incompatible theses.

## Research capability and eligibility statuses
- research_available: **True**
- financially_reconciled: **True**
- valuation_available: **True**
- conditional_valuation: **True**
- eligible_for_portfolio_risk_analysis: **True**
- eligible_for_valuation_driven_allocation: **False**
- manual_review_required: **True**
- Flags: ['redflag_coverage_insufficient', 'conditional_claim_bridge', 'reconciliation_warnings', 'economic_validation_revisions']
- Basis: {'required_actuals_present': True, 'unresolved_required_claims': [], 'interim_available': True, 'interim_source': 'SEC companyfacts 10-Q bridge', 'interim_gap_with_newer_filing': False, 'annual_reconciliation_warnings': 3, 'adequate_peer_basket': True, 'model_uncertainty': 'medium', 'financial_data_quality': 'medium', 'company_business_risk': 'medium', 'external_analyst_consensus_required': False, 'external_analyst_consensus_note': 'Missing analyst consensus does not invalidate an independent valuation; it only removes an external cross-check.', 'material_ai_instability': False, 'primary_outside_stability_range': False, 'short_window_beta': False, 'cost_of_capital_valuation_reliability_refused': False, 'cost_of_capital_reliability': {'checks': {'wacc': 0.09517111768763763, 'terminal_growth': 0.03, 'wacc_minus_terminal_growth': 0.06517111768763763, 'narrow_wacc_terminal_spread': False, 'terminal_value_share': 0.6751160302630845, 'excessive_terminal_value_dependence': False, 'wacc_plus_1pp_value': 269.06044910917797, 'terminal_growth_reference_value': 322.61736796263017, 'terminal_growth_reference_step': 0.0050000000000000044, 'wacc_plus_1pp_relative_change': 0.13031983117869106, 'terminal_growth_0_5pp_relative_change': 0.04279141718289736, 'excessive_terminal_sensitivity': False, 'beta_reliability_status': 'high', 'beta_uncertainty_range': {'low': 0.4250090350415181, 'base': 1.099252340115986, 'high': 1.521903524681439, 'basis': 'min/max across available monthly company windows and peer 5y betas; includes raw negative/noisy observations if present and is not clamped', 'company_own_base': 1.4179171206573216, 'includes_final_selected_beta': True}, 'country_risk_premium_weighted': 0.002333679169992019, 'country_exposure_basis': 'domicile-based country exposure (FMP profile country), not revenue-weighted; peer beta set from discovered peer profiles'}, 'central_estimate_refused': False, 'refusal_reasons': [], 'status': 'central_estimate_allowed_with_reliability_checks', 'notice': 'WACC/terminal spread and sensitivity within configured reliability thresholds.'}, 'high_adversarial_challenges': 0, 'economic_validation_revisions': 2, 'provenance': {'actuals': {'revenue': 25970.0, 'operating_income': 9271.0, 'pretax_income': 8734.0, 'net_income': 7284.0, 'cash_taxes_paid': 2043.0, 'income_tax_expense': 1604.0, 'depreciation_amortization': 766.0, 'capex': 179.0, 'operating_cash_flow': 10806.0, 'cash_and_equivalents': 5431.0, 'short_term_investments': 1164.0, 'total_debt': 6210.0, 'stockholders_equity': 11623.0, 'preferred_stock': 0.0, 'total_assets': 29496.0, 'interest_expense': 263.0, 'sbc': 2071.0, 'receivables': 2344.0, 'payables': 417.0, 'diluted_shares': 427.0, 'shares_outstanding': 410.5, 'buybacks': 11281.0, 'operating_lease_liabilities': 438.0, 'capex_tangible': 179.0, 'capex_intangible': None, 'reporting_standard': 'US_GAAP', 'cash_and_investments': 6595.0, 'cash_tax_rate': 0.21517077901088244, 'share_basis': 'diluted_weighted_average', 'debt_includes_finance_leases': False, 'lease_policy': 'US_GAAP_operating_expense_finance_lease_debt', 'claim_statuses': {'cash_and_equivalents': 'verified', 'short_term_investments': 'verified', 'total_debt': 'verified', 'operating_lease_liabilities': 'verified', 'finance_lease_liabilities': 'verified_fmp_alternative', 'lease_liabilities': 'missing_unresolved', 'minority_interest': 'verified_fmp_alternative_zero', 'preferred_stock': 'verified_zero', 'nonoperating_assets': 'verified_fmp_alternative_zero', 'other_claims': 'unavailable_assumed_zero'}, 'minority_interest': 0.0, 'finance_lease_liabilities': 451.0, 'nonoperating_assets': 0.0}, 'claims': {'excess_cash': 6595.0, 'cash_and_equivalents': 5431.0, 'short_term_investments': 1164.0, 'nonoperating_assets': 0.0, 'total_debt': 6210.0, 'leases': 0.0, 'finance_lease_liabilities': 451.0, 'operating_lease_liabilities': 438.0, 'minority_interest': 0.0, 'preferred_stock': 0.0, 'other_claims': 0.0, 'diluted_shares': 427.0, 'debt_includes_finance_leases': False, 'lease_policy': 'US_GAAP_operating_expense_finance_lease_debt', 'claim_statuses': {'cash_and_equivalents': 'verified', 'short_term_investments': 'verified', 'total_debt': 'verified', 'lease_claim': 'missing_unresolved', 'operating_lease_liabilities': 'verified', 'minority_interest': 'verified_fmp_alternative_zero', 'preferred_stock': 'verified_zero', 'nonoperating_assets': 'verified_fmp_alternative_zero', 'other_claims': 'unavailable_assumed_zero'}, 'bridge_conditional': True, 'unresolved_claims': ['lease_claim'], 'valuation_status': 'conditional_on_unresolved_claims', 'warnings': ['claim_status:lease_claim:missing_unresolved', 'claim_status:other_claims:unavailable_assumed_zero']}, 'short_window_beta': False, 'fx_ads_low_confidence': True, 'newer_interim_filed': True}}

## Conditions that would invalidate the thesis
- Evidence contradicting material assumption departures (capex_pct_revenue, ebit_margin) would require assumption reset.
- Discovery of material unrecorded claims (lease_claim) above bounded assumptions would lower equity value.
- Evidence contradicting the historical/peer-anchored forecast, funding/capacity constraints, or regulatory/competitive shocks would invalidate the base case.

## Evidence, provenance, interventions and limitations
- Evidence register: 97 records; kinds {'earnings_release_excerpt': 3, 'filing_excerpt': 27, 'fred_series': 4, 'market_profile_observation': 1, 'news_headline': 14, 'peer_financial_metric': 7, 'sec_company_fact': 20, 'sec_company_fact_history': 2, 'shared_condition': 18, 'shared_condition_event': 1}; unique source URLs 37; providers ['FMP', 'FRED', 'Milestone 3 shared conditions', 'Public RSS (Google News)', 'SEC EDGAR', 'SEC EDGAR companyfacts', 'SEC EDGAR companyfacts (derived)', 'SEC companyfacts + FMP profile'].
- Source URLs sample: fixtures/real/conditions, https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DCOILBRENTEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12-20&realtime_start=2026-12-20&realtime_end=2026-12-20, https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DEXUSEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12-20&realtime_start=2026-12-20&realtime_end=2026-12-20, https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DGS10&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12-20&realtime_start=2026-12-20&realtime_end=2026-12-20, https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DTWEXBGS&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12-20&realtime_start=2026-12-20&realtime_end=2026-12-20, https://data.sec.gov/api/xbrl/companyfacts/CIK0000796343.json, https://data.sec.gov/submissions/CIK0000796343.json, https://financialmodelingprep.com/stable/analyst-estimates?symbol=ADBE&period=annual&limit=5&apikey=REDACTED, https://financialmodelingprep.com/stable/grades-consensus?symbol=ADBE&apikey=REDACTED, https://financialmodelingprep.com/stable/price-target-consensus?symbol=ADBE&apikey=REDACTED, https://financialmodelingprep.com/stable/profile?symbol=ACIW&apikey=REDACTED, https://financialmodelingprep.com/stable/profile?symbol=ADBE&apikey=REDACTED, https://financialmodelingprep.com/stable/profile?symbol=ALKT&apikey=REDACTED, https://financialmodelingprep.com/stable/profile?symbol=ALRM&apikey=REDACTED, https://financialmodelingprep.com/stable/profile?symbol=AMPL&apikey=REDACTED
- Interventions/fallbacks: ['horizon_from_business_economics:6y (independent of research depth)', 'beta_estimation:reliability-weighted beta: 85% raw beta 1.5219 + 15% peer_median_5y 0.8287; company beta reliability=high, correlation=0.5968470635346682, observations=59', 'accounting_bridge_limitation:software']
- Limitations: ['annual_reconciliation_warnings:3', "valuation_anchor_uses_ttm_income; cash-flow metrics carry explicit periods in metric_periods; annual-not-bridged:['capex']", 'newer_earnings_release_postdates_numeric_anchor:2026-12-09', 'earnings_release_not_incorporated_disclose_only:no reliable income-statement bridge in release documents', 'Country risk premium exposure uses domicile as a single-country fallback unless stated otherwise; production revenue/asset geography mapping is not yet automated.', 'AI forecast assumptions are structurally and economically validated but remain analyst-reviewable estimates; adversarial challenges and stability dispersion widen uncertainty rather than guarantee correctness.', 'Generic pipeline currently supports operating companies with positive historical operating income; bank/REIT/insurer/negative-margin turnarounds are explicitly refused pending specialized assumption acquisition.', 'External analyst targets are consensus context only and are not used to change internal assumptions.']
- Cache: warm_or_prepopulated (pre-existing 605, created files 605); HTTP totals {'requests': 4930, 'external_calls': 501, 'retries': 7, 'cache_hits': 4436, 'fresh_cache_hits': 4421, 'stale_cache_hits': 0, 'negative_cache_hits': 15, 'deduplicated_requests': 0, 'stale_served': 0, 'errors': 13, 'errors_by_type': {'QuotaExhaustedError': 11, 'MissingDataError': 1, 'TransientProviderError': 1}, 'latency_ms_total': 310928.14038903813, 'quota_rejections': 0, 'circuit_rejections': 0, 'estimated_cost_eur': 0.0}; AI usage {'calls': 13, 'input_tokens': 0, 'output_tokens': 0, 'estimated_cost_usd': 0.0, 'estimated_cost_eur': 0.0}.


## Run errors
None
