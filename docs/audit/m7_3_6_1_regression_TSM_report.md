# Analysis run status

## Per-ticker status
| Ticker | Status | Reason | Independent research sections |
|---|---|---|---|
| TSM | Conditional valuation | the accepted forecast could not be reconstructed/re-validated; valuation published only conditionally (repair or refusal required) | source, business_model, financial_position, management_and_governance, management_guidance_and_accuracy, red_flags, ai_red_flag_claims, news_and_material_developments, geopolitical_and_regulatory_exposure, sector_and_cycle, synthesis_claims, ai_roles, unknowns, geopolitical_exposure_assessment |

**TSM market data:** provider=yahoo price=355.06 USD; fallback_used=True.
- quota/plan entitlement exhausted — fmp: HTTP 429; quota/plan entitlement exhausted — HTTP 429 quota/plan-entitlement response from https://financialmodelingprep.com/stable/profile?symbol=TSM&apikey=REDACTED


# Consolidated Investment Research Comparison

| Ticker | Company | Price / ccy | Base value | Upside/(downside) | Global contraction / Base / Stronger growth (shared scenarios; company outcome varies) | WACC / COE (β) | TV % EV | Peer basket count | Quant. dep. edges | External target (internal vs target) | Claim status | Confidence | Data / Model / Business | Risk eligible | Allocation eligible | Manual review |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|---|
| TSM | TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD | 355.06 USD | n/a | -66.9% | 116.79 / n/a / 118.09 | 12.5% / 12.6% (β 1.62) | 63.2% | inadequate | 3 | n/a (n/a) | refused | low | low / high / high | False | False | True |

**Notes:** Confidence is separate from business risk, data quality and investment attractiveness. All valuations are independent internal estimates frozen before external analyst retrieval; external targets are comparison context only and never feed back into assumptions. Conditional claim status means unresolved optional/senior claims are bounded in the range; refused means an unbounded claim prevented point-estimate publication.



## Shared-factor reuse verification

- Companies analyzed: TSM
- Companies with shared-factor registry: 1; common registry factor IDs: 12
- Shared scenario factor paths common to 1 companies: brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly; company_ferrari_shipment_volume.quarterly_shipments.global.standard.count.none.quarterly.quarterly; enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly; eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly; jet_fuel_crack_spread.price.global.standard.usd_per_bbl.usd.spot.quarterly; semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly; semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly; top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly (+4 more)
- Quantitative edge factor reuse across companies: none
- Verification note: Shared-factor registry IDs and shared scenario paths are necessary but NOT sufficient evidence of quantitative integration. Quantitative transmission is verified separately through compiled active edges, financial-statement effects, isolated-factor schedules without generic overlays, and actual valuation scenario audits. If registry IDs match but no factor appears in quantitative_valuation_transmission_reused_across_companies, the shared factor was not demonstrated to transmit numerically into valuation for multiple companies.

---

# Investment Research Report — TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD (TSM)

**As of:** 2026-12-20T23:59:59Z | **Price:** 355.06 USD | **Valuation currency:** USD | **Base intrinsic value:** n/a | **Upside/(downside):** -66.9% | **Confidence:** low
**Point-in-time observation:** market snapshot 2026-12-25T12:52:19.858379Z (quote_retrieved_after_requested_cutoff); requested cutoff 2026-12-20T23:59:59Z
**Research depth:** quick | **Horizon:** 6 years | **Frozen fingerprint:** `9274bfa6644ab06641cc6fe103846bc5744696ea9c28842b5409a2fdeb3e8211`
**Analysis status:** Conditional valuation — the accepted forecast could not be reconstructed/re-validated; valuation published only conditionally (repair or refusal required) | **Financial freshness:** current_within_anchor (anchor 2025-12-31) | **Red-flag coverage:** 10.5%

## Executive investment thesis — executive conclusion
**Point estimate refused:** economic_validation_failure:unsubstantiated_capex_pct_revenue_departure; conditional analytic value 117.59 is withheld from publication pending bounded data.
- TSMC manufactured 12,682 products for 534 customers using 305 process technologies in 2025. _(evidence: RES_SEC_TSM_6K_2026-12-17_0_74855097)_
- High-performance computing represented 58% of 2025 revenue, up from 51% in 2024; smartphone represented 29%, down from 35%. HPC revenue grew 48% year over year. _(evidence: RES_SEC_TSM_20F_2026-04-16_1_795161d1)_
- TSMC identifies demand, capacity supply, pricing, technology development and foreign exchange as significant revenue factors. _(evidence: RES_SEC_TSM_20F_2026-04-16_2_a130f188)_
- Hedges reduce but do not eliminate currency effects. TSMC estimated that a hypothetical 10% adverse exchange-rate movement at year-end 2025 would have reduced net income by NT$1,987 million, after hedges and offsets. _(evidence: RES_SEC_TSM_20F_2026-04-16_0_3b99669d)_

### Strongest counter-thesis
No forecast assumptions or operating-driver bridge are supplied. Growth and cash generation therefore cannot be tested against capacity, cyclicality or capital requirements, while the financial inputs contain unresolved unit and claims issues.
- **high risk — revenue_growth:** No forecast growth path, capacity, utilization, pricing or shipment data are supplied.
- **high risk — ebit_margin:** The evidence does not establish sustainable margins or quantify manufacturing costs.
- **high risk — capex_and_working_capital:** Capital requirements and working-capital assumptions are not quantified.
- **high risk — financial_units_and_equity_claims:** The profile labels the overall unit USD_m but labels actuals TWD_m; investments, lease categories and several other claims are unresolved.

## Current financial position — financial statement analysis
- SEC anchor period: 2025-12-31 (`latest_annual_sec`); reporting currency TWD; valuation currency USD.
- Revenue 115,216.4; operating income 58,563.0; net income 51,349.2; operating cash flow n/a; capex n/a; total debt 31,245.9; cash & investments 83,722.2; equity n/a.
- Margins/ratios: operating margin n/a; net margin 44.6%; FCF margin n/a; capex/revenue n/a; debt/assets n/a.
- Interim/TTM reconciliation: available=True, latest quarter=2026-09-30, TTM revenue=n/a, TTM operating income=n/a, TTM supersedes annual=False; subsequent filings captured=20.
- Alternative-source claim fills: total_debt=n/a (tsm-20251231.htm); annual_20f_text=n/a (tsm-20251231.htm)
- FX translation: USD per TWD 0.030248033877797943 (market_reference TWD->USD, observation 2026-12-11); ADS/listing ratio estimate 5.0 (verified_from_annual_filing_cover_ads_disclosure).
- Claim bridge: base assumes unresolved items zero, marked conditional; bounded equity range 117.59-129.75 per share (claim upper bound 0.0 USD_m; omitted-asset bound 63,084.8).
- Unresolved/bounded claim items: short_term_investments; lease_claim; minority_interest; preferred_stock. Method: Unresolved optional/senior claims assumed zero in reported analytic point value; bounded range deducts peer-derived upper bounds or explicit zero bounds only (stale observations are never treated as conservative bounds) and adds bounded omitted investment assets; unbounded items trigger refusal.
  - lease_claim (claim): bound 0.0 — all 6 comparable peers that report lease_claim report an explicit zero; peer-evidence zero bound
  - minority_interest (claim): bound 0.0 — all 6 comparable peers that report minority_interest report an explicit zero; peer-evidence zero bound
  - preferred_stock (claim): bound 0.0 — all 6 comparable peers that report preferred_stock report an explicit zero; peer-evidence zero bound
  - short_term_investments (asset): bound 63,084.8 — peer 75th-percentile short_term_investments ratio 43.80% of revenue x company revenue x 1.25 conservatism; peer count 3

## Business model and economic engine
- Classification: **automotive manufacturer**; canonical archetype: semiconductor_foundry; business tags: ai; automotive; electronics; manufacturing; semiconductor; technology.
- Classification confidence: 0.60; secondary archetypes: none; ambiguity: none.
- Descriptive business fields: description: SEC SIC 3674: Semiconductors & Related Devices; sector: Technology; industry: Semiconductor foundry and related services; summary: TSMC manufactures semiconductor products for customers and provides advanced, specialty and advanced packaging technology services. In 2025, it manufactured 12,682 products for 534 customers using 305 process technologie….
- TSMC manufactures semiconductor products for customers and provides advanced, specialty and advanced packaging technology services. In 2025, it manufactured 12,682 products for 534 customers using 305 process technologies. _(evidence: RES_SEC_TSM_6K_2026-12-17_0_74855097)_
- High-performance computing accounted for 58% of 2025 revenue and smartphones for 29%, up from 51% and down from 35%, respectively, in 2024. _(evidence: RES_SEC_TSM_20F_2026-04-16_1_795161d1)_
- Revenue also comes from packaging and testing, mask making, design and royalties. Customer pricing is set for specific periods and may be adjusted. _(evidence: RES_SEC_TSM_20F_2026-04-16_2_a130f188)_
- TSMC is headquartered in Hsinchu, Taiwan. _(evidence: RES_SEC_TSM_6K_2026-12-17_0_74855097)_
- Revenue stream breakdown unavailable in the result; no segment revenue split is inferred from the classification label.

## Segment economics
- Segmentation approach: **consolidated** (reason: single_business); single-business / consolidated handling; no segment split is required.
- Segment parts: none recorded in the segmentation decision (no SOTP parts).
- Segment-to-consolidated reconciliation: unavailable in the segmentation decision.
- Segment financials unavailable; no segment revenue/EBITDA split is asserted.

## Geographic exposure
- No structured geographic revenue/asset split disclosed in the result: headquarters/domicile is not treated as a geography split, and an unknown jurisdiction share is not zero.
- Revenue geography is explicitly unknown in the structured assessment; revenue-weighted exposure is refused, not zero.

## Accounting quality
- Bridge: archetype general (canonical semiconductor_foundry); disposition: **no industry-specific adjustment required** on available evidence (general bridge); applies_to_forecast=False.
- FCFF verification: status not_applicable; year-1 FCFF delta n/am, total FCFF delta n/am; note: bridge does not adjust forecast cash flows.
- Limitation: none recorded beyond the disposition above; 'no adjustment required' is distinguished from 'unavailable' by the limitation field (present = unavailable/refused, absent with a general/zero-investment bridge = no adjustment required).
- Accounting-related red-flag findings:
- **ACC_ACCRUALS** [unknown/none]: Required inputs missing: operating_cash_flow, total_assets. (confidence medium; materiality unknown)
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **ACC_CASH_CONVERSION** [unknown/none]: Required inputs missing: operating_cash_flow. (confidence medium; materiality unknown)
- **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)

## Operating KPIs and historical evolution
- Extraction: available=False; driver_count=0; discovered kinds: customers; counts: financial_observations=0; operating_kpis=0; drivers=0; economic_drivers=0; reconciled_identities=0; quantified_dependencies=0.
- Drivers (ordered by KPI, then period, so historical evolution is visible; validated ≠ partial/refused):
- **customers** (customers): 534.00 customers; period 2025-12-31; basis unstated; segment company/unstated; status **qualitative**; evidence: RES_SEC_TSM_6K_2026-12-17_0_74855097. Limitation: count basis (average vs ending) is not stated; the count cannot be validated for a two-factor path
- Two-factor volumexprice pairs: none recorded (no reconciled pair is asserted).
- Driver coverage: multi_segment=False, complete=False, coverage_fraction=n/a, scope=unavailable; segments: none.
- Driver refusals (refused/partial values are never rewritten as zero):
  - extraction: no_numeric_operating_driver.
- Operating-driver limitations: segment financials are unavailable; segment-level reconciliation and multi-segment coverage cannot be assessed; some parsed drivers are qualitative (period/basis/scope not explicit) and are excluded from quantitative reconciliation; 29 non-subject evidence record(s) (peer/macro/benchmark/external) were excluded from operating-metric extraction; only subject-owned observations may become company metrics (+1 more).

## Management quality and governance
- Management quality (guidance track-record based, where recorded): **unknown**. Unknown is not healthy or positive; it means execution/governance quality could not be inferred from the available like-for-like evidence.
- Basis: unknown: no quantitative management guidance evidence is available at the cutoff; execution quality cannot be observed from absent evidence (this is not a negative assessment)
- Guidance track record behind the verdict: evaluated=0, hits=0, misses=0, hit_rate=n/a.
- 2025 revenue was NT$3,809,054 million, up from NT$2,894,308 million in 2024. _(evidence: RES_SEC_TSM_20F_2026-04-16_1_795161d1)_
- HPC accounted for 58% of 2025 revenue, up from 51% in 2024; HPC revenue grew 48% year over year. Smartphones accounted for 29% of 2025 revenue. _(evidence: RES_SEC_TSM_20F_2026-04-16_1_795161d1)_
- TSMC identifies semiconductor demand and supply, pricing, capacity, technology development and foreign exchange as significant revenue factors. _(evidence: RES_SEC_TSM_20F_2026-04-16_2_a130f188)_
- A hypothetical 10% adverse currency movement at year-end 2025 would have reduced net income by NT$1,987 million after hedges and offsetting positions, under the company's monetary-asset and liability sensitivity analysis. _(evidence: RES_SEC_TSM_20F_2026-04-16_0_3b99669d)_
- Management revenue, margin and capital-expenditure guidance is not supplied.
- Governance/management red-flag findings:
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **GOV_BOARD_INDEPENDENCE** [unknown/none]: Board-independence data unavailable. (confidence medium; materiality unknown)
- **GOV_COMPENSATION** [unknown/none]: Compensation vs shareholder-outcome data unavailable. (confidence medium; materiality unknown)
- **GOV_EXEC_TURNOVER** [unknown/none]: Executive-turnover coverage unavailable. (confidence medium; materiality unknown)
- **GOV_INSIDER_TXN** [unknown/none]: Insider-transaction coverage unavailable. (confidence medium; materiality unknown)
- Governance/guidance evidence IDs: RES_SEC_TSM_20F_2026-04-16_0_c17ed8fb

## Management guidance history and credibility
- Guidance/outlook evidence records: 0; IDs: none; commitments recorded: 0.
- No structured quantitative guidance commitments recorded; no guidance anchor or accuracy score is asserted (and credibility is not zero).
- Credibility: withheld; evaluation counts: evaluated=0, hits=0, misses=0, hit_rate=n/a, directionally_correct=0. Credibility is withheld (not zero) until enough like-for-like realised commitments have been evaluated.
- Guidance vs internal model: agree=0, differ=0, incomparable=0, total=0, material_differences=0, unresolved_differences=0 (guidance never overrides the model).
- Guidance limitations: no explicit quantitative guidance parsed from available disclosures; no explicit quantitative management guidance parsed; no guidance assumption anchor or accuracy score is available; guidance credibility withheld: 0 evaluated commitment(s) (of 0 eligible), fewer than 3 commitments with like-for-like realised actuals were evaluated.

## Competitive positioning and Peer comparisons
- Discovery method: SEC EDGAR SIC Atom inactive/active filer listing + SEC company_tickers CIK mapping + FMP profile business/industry/size similarity; no valuation multiples used for selection (selection does not use observed valuation multiples as economic evidence).
- Candidates considered: 16
- HPC represented 58% of 2025 revenue, up from 51% in 2024; smartphones represented 29%, down from 35%. _(evidence: RES_SEC_TSM_20F_2026-04-16_1_795161d1)_
- TSMC reported 305 process technologies, 12,682 products and 534 customers in 2025. _(evidence: RES_SEC_TSM_6K_2026-12-17_0_74855097)_
- TSMC identifies technology leadership, competition, overcapacity and reliance on certain major customers as risks. _(evidence: RES_SEC_TSM_20F_2026-04-16_0_c17ed8fb)_
- **business_similarity:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **size_matched:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **direct_operating_competitors:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **economic_analogues:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **valuation_comparables:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **cost_of_capital_comparables:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- Economic-similarity verdict counts: pass=0; fail=0; insufficient_evidence=6 (pass required for peer-multiple use; fail excluded from both multiple and beta use).
  - AMD (ADVANCED MICRO DEVICES INC): period 2025-12-27, US_GAAP, revenue 34,639.0 USD_m, op margin 10.7%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 4d, warnings accounting_basis_diff:IFRS_vs_US_GAAP; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.7390); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - AVGO (Broadcom Inc.): period 2026-11-01, US_GAAP, revenue 106,531.0 USD_m, op margin 51.4%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 305d, warnings accounting_basis_diff:IFRS_vs_US_GAAP; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.8719); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - INTC (INTEL CORP): period 2025-12-27, US_GAAP, revenue 52,853.0 USD_m, op margin -4.2%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 4d, warnings accounting_basis_diff:IFRS_vs_US_GAAP; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.8308); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - MU (MICRON TECHNOLOGY INC): period 2026-09-03, US_GAAP, revenue 133,188.0 USD_m, op margin 74.6%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 246d, warnings accounting_basis_diff:IFRS_vs_US_GAAP; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.7556); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - NVDA (NVIDIA CORP): period 2026-01-25, US_GAAP, revenue 215,938.0 USD_m, op margin 60.4%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 25d, warnings accounting_basis_diff:IFRS_vs_US_GAAP; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.8636); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - TYGO (TIGO ENERGY, INC.): period 2025-12-31, US_GAAP, revenue 103,536.0 USD_m, op margin -0.0%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 0d, warnings accounting_basis_diff:IFRS_vs_US_GAAP; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.9768); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
- Sector and economic cycle context is detailed in the next section.

## Sector and economic cycle
- sector: Technology; macro: CPI YoY 0.04% (2026-11-01), core CPI YoY 0.03% (2026-11-01), unemployment 4.00% (2026-11-01); conditions source: production_live (ok_with_stale)
- No additional cyclical-position field recorded beyond the summary above.

## Macro dependencies, geopolitical and regulatory exposure, and material news
- Macro dependencies are quantified in the recursive dependency analysis below (shared factors, scenario contributions and isolated sensitivities); the summary here covers jurisdiction/rule exposure and news quality so those inputs are not duplicated.
### Geopolitical and regulatory exposure
- No sourced geopolitical/regulatory exposure recorded (a keyword mention alone is a lead, not an exposure; unknown jurisdiction share is refused, not zero).
- Geopolitical refusals: No explicit asset geography split was found; asset-weighted geopolitical exposure is refused, not zero.; Revenue geography is unknown; no revenue-weighted quantitative exposure is asserted, and unknown is not zero.; No explicit revenue geography split with a reporting period and stated denominator was found; revenue-weighted geopolitical exposure is refused, not zero..
- Monitoring triggers:
  - Asset geography not disclosed (company assets; source issuer filings and evidence corpus): next check — Next annual/interim filing geographic asset note or official company disclosure.
  - Revenue geography not disclosed (company revenue; source issuer filings and evidence corpus): next check — Next annual/interim filing geographic revenue note or official company disclosure.
- Narrative risk-evidence leads (leads only; not converted exposures without a dated rule + issuer link): RES_SEC_TSM_20F_2026-04-16_0_c17ed8fb: Important factors that could cause those differences include, but are not limited to: • general local and global economi…; RES_SEC_TSM_20F_2026-04-16_1_ed2d8368: from which we derive a substantial portion of our revenue or in another major jurisdiction could severely affect our bus…; RES_SEC_TSM_20F_2026-04-16_0_ed2d8368: from which we derive a substantial portion of our revenue or in another major jurisdiction could severely affect our bus….
- Geopolitical limitations: Headquarters or domicile is not treated as a revenue, asset or operations geography split; only explicit geographic disclosures populate values.; Country risk premium is not computed here. Cost-of-capital country risk remains in valuation/inputs.py, whose assert_no_country_double_count guard refuses charging it in both cash… (+8 more).
### Material company news
- News verdict counts: verified=0; single_source=0; discovery_only=0; conflicting=0; irrelevant=0; stale=0; unknown=0 (headlines/discovery items are leads, not verified facts).
- Material events shown: 0 material (verified=0, single-source/discovery=0); only material, issuer-matched events are listed below — single-source/discovery items remain leads.
- No material verified/single-source news event recorded; discovery headlines, if any in the JSON, are treated as unverified leads and are not promoted to facts.
- News limitations: numeric_use_allowed=false: news is discovery/qualitative evidence only; quantitative claims require primary financial evidence (filings, releases or statistical series); news verification is limited to accessible, attributable, point-in-time sources; unverified snippets are never promoted to facts (+1 more).

## Economic dependency analysis — recursive dependency analysis
- Lifecycle counts (each stage separately):
  - discovered: 5
  - validated/accepted: 5
  - quantified: 3
  - qualitative/unquantified: 2
  - compiled (compiled active): 5 (quantitative compiled active: 3)
  - scenario activated: 3 (quantitative scenario activated: 2)
  - affecting financial statements: 2
  - affecting valuation: 3
  - material inactive: 0
  - edges by blocked reason: no_scenario_path_for_cause=1; qualitative_no_coefficient=2
  - planner rounds: 1
  - inactive counts as recorded: material_inactive_dependencies=0
- Stopping reasons: Stop after the bounded requests or when the requested company-specific disclosures have been located.; Reuse existing 2025 financial baselines and shared conditions; do not reacqui…
- Shared-factor reuse: high_performance_computing_end_market_demand.demand.global.standard.percent.none.change.quarterly; semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly; semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly; top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly; twd_usd_fx.spot_rate.taiwan.standard.twd_per_usd.twd.spot.quarterly (shared registry factors: 14; unique shared keys: 12; quantitative reuse: high_performance_computing_end_market_demand.demand.global.standard.percent.none.change.quarterly; semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly; top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly); compiled active quantitative affecting valuation: 3.
- **revenue** ← top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Lower customer demand can reduce demand for TSMC products and services and its revenue. [compiled active True; activated True; statements True; valuation True; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=-95,226.35; missing Top-customer revenue share; Historical customer demand and TSMC shipment and pricing series; Order conversion and timing; evidence: FACT_TSM_REVENUE, RES_SEC_TSM_20F_2026-04-16_0_c17ed8fb, RES_SEC_TSM_20F_2026-04-16_2_4b4a67e9]
- **revenue** ← semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Higher industry wafer output could accompany higher TSMC production and revenue, conditional on TSMC participation and stable pricing and mix. [compiled active True; activated True; statements True; valuation True; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=-95,226.35, GLOBAL_CONTRACTION=-152,362.16, GLOBAL_STRONGER_GROWTH=95,226.35, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=-190,452.70; missing TSMC wafer shipments and utilization; Industry output series; Pricing and technology mix; Company-to-industry output relationship; evidence: FACT_TSM_REVENUE, RES_SEC_TSM_20F_2026-04-16_2_a130f188]
- **revenue** ← high_performance_computing_end_market_demand.demand.global.standard.percent.none.change.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Lower HPC end-market demand can reduce demand for TSMC foundry services and HPC-platform revenue. [compiled active True; activated False; statements False; valuation True; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing Quarterly HPC end-market demand and TSMC HPC order series; Order lags; Pricing and product mix; evidence: RES_SEC_TSM_20F_2026-04-16_1_795161d1, RES_SEC_TSM_20F_2026-04-16_2_4b4a67e9]
- **net_income** ← twd_usd_fx.spot_rate.taiwan.standard.twd_per_usd.twd.spot.quarterly via F_qualitative_only (unquantified/refused; direction -1/negative): Foreign-currency movements affect monetary assets and liabilities, partly offset by hedges. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions none; missing USD-specific net monetary position and hedge sensitivity; Usable USD/TWD baseline; Separation of monetary-position and operating translation effects; evidence: RES_SEC_TSM_20F_2026-04-16_0_3b99669d]
- **capex** ← semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly via F_qualitative_only (unquantified/refused; direction 1/positive): Industry capacity conditions may influence TSMC investment, but the direction is not established by the supplied excerpts. [compiled active True; activated True; statements False; valuation False; superseded by None; scenario contributions none; missing TSMC capex history and plans; Industry capex time series; Capacity targets and investment lead times; evidence: RES_SEC_TSM_20F_2026-04-16_2_a130f188]
- Inactive / blocked dependencies, including material inactive dependencies (reasons and next evidence as recorded; activation is never faked):
  - **revenue** ← high_performance_computing_end_market_demand.demand.global.standard.percent.none.change.quarterly: inactive reasons: none recorded; blocked reason: no_scenario_path_for_cause (no shared-scenario factor path exists for this cause (or its originating cause); combined scenarios therefore never shock it; no scenario path for cause); next evidence: add an explicit shared-scenario factor path (with evidence) for this cause, or keep it as an isolated reference-move sensitivity only; quantified=True, compiled_active=True, activated=False; missing: Quarterly HPC end-market demand and TSMC HPC order series; Order lags; Pricing and product mix.
  - **net_income** ← twd_usd_fx.spot_rate.taiwan.standard.twd_per_usd.twd.spot.quarterly: inactive reasons: none recorded; blocked reason: qualitative_no_coefficient (edge is qualitative/refused: no evidence-backed coefficient, so no numeric delta can be transmitted; qualitative no coefficient); next evidence: obtain a disclosed, derived or empirical coefficient (method A-D) or an explicitly labelled method-E assumption range; quantified=False, compiled_active=True, activated=False; missing: USD-specific net monetary position and hedge sensitivity; Usable USD/TWD baseline; Separation of monetary-position and operating translation effects.
  - **capex** ← semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly: inactive reasons: none recorded; blocked reason: qualitative_no_coefficient (edge is qualitative/refused: no evidence-backed coefficient, so no numeric delta can be transmitted; qualitative no coefficient); next evidence: obtain a disclosed, derived or empirical coefficient (method A-D) or an explicitly labelled method-E assumption range; quantified=False, compiled_active=True, activated=True; missing: TSMC capex history and plans; Industry capex time series; Capacity targets and investment lead times.
- Unquantified/qualitative dependencies:
  - capex ← semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly (GLOBAL_INFLATION_SHOCK): Industry capacity conditions may influence TSMC investment, but the direction is not established by the supplied excerpts.
  - capex ← semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly (GLOBAL_INFLATION_SHOCK): Industry capacity conditions may influence TSMC investment, but the direction is not established by the supplied excerpts.
  - capex ← semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly (GLOBAL_INFLATION_SHOCK): Industry capacity conditions may influence TSMC investment, but the direction is not established by the supplied excerpts.
  - capex ← semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly (GLOBAL_INFLATION_SHOCK): Industry capacity conditions may influence TSMC investment, but the direction is not established by the supplied excerpts.
  - capex ← semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly (GLOBAL_CONTRACTION): Industry capacity conditions may influence TSMC investment, but the direction is not established by the supplied excerpts.
- Isolated single-factor dependency sensitivities (generic overlays held at zero; one factor at a time):
  - high_performance_computing_end_market_demand.demand.global.standard.percent.none.change.quarterly: evaluated; edges hpc_demand_revenue; year-1 FCFF 37,019.72 → 37,065.06 (Δ 45.34); value/share 117.59 → 117.61 (Δ 0.02); dependency_only=True.
  - semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly: evaluated; edges industry_wafer_output_revenue; year-1 FCFF 37,019.72 → 36,625.97 (Δ -393.75); value/share 117.59 → 117.39 (Δ -0.20); dependency_only=True.
  - top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly: evaluated; edges top_customer_demand_revenue; year-1 FCFF 37,019.72 → 36,625.97 (Δ -393.75); value/share 117.59 → 117.39 (Δ -0.20); dependency_only=True.
- Combined shared-scenario dependency valuation effects (labeled by actual transmission source):
  - GLOBAL_INFLATION_SHOCK: -0.49 per share (-0.4%), channels revenue_growth; ebit_margin; revenue; dependency_only=False; generic_overlay_applied=True; source generic_m51_dependency_schedule
  - SUPPLY_DISRUPTION: -1.08 per share (-0.9%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario
  - TARIFF_ESCALATION_PARTIAL_YEAR: -0.64 per share (-0.5%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario

## Cost of capital and terminal reliability
- Beta: selected 1.6158 (company input 1.6158; raw company beta 1.5029; source Yahoo Finance monthly adjusted close vs SPY; window monthly_5y; observations 59; correlation 0.621; reliability high).
- Beta selection: reliability-weighted beta: 85% raw beta 1.5029 + 15% peer_median_5y 2.2557; company beta reliability=high, correlation=0.6208451464185875, observations=59; uncertainty range: low=1.4035; base=1.6158; high=2.4467; basis=min/max across available monthly company windows and peer 5y betas; includes raw negative/noisy observations if present and is not clamped.
- WACC 12.5%; COE 12.6%; country CRP 0.8% (domicile-based country exposure extracted from issuer filing text, not revenue-weighted; peer beta set from discovered peer profiles).
- Reliability: central_estimate_allowed_with_reliability_checks; WACC-terminal growth spread 9.5%; terminal share 63.2%; WACC +1pp value change 9.2%; g +0.5pp value change 0.1%; refusal reasons none.

## Forecast assumptions
- **capex_pct_revenue**: 34.0%, 33.0%, 32.0%, 31.0%, 30.0%, 30.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: No current spending guidance, project schedule or capacity budget is supplied. Delays or higher equipment costs could al…; evidence: none. Source/rationale: Independent forecast including tangible and intangible purchases, anchored to roughly 33.3% of revenue in 2024. The latest capex actual is missing. Mechanism: Sustained fabrication and technology investment supports capacity and the revenue forecast; intensity moderates as growth slows.
- **cash_tax_rate**: 17.0%, 17.0%, 17.0%, 17.0%, 17.0%, 17.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: The definition and period of the supplied rate require confirmation; apply consistently with the model's tax base. Inter…; evidence: none. Source/rationale: Independent forecast anchored to the supplied latest cash tax rate of approximately 17%. Historical cash taxes relative to pretax income were volatile. Mechanism: Tax payments depend on taxable earnings, jurisdictional mix, incentives and payment timing.
- **dep_amort_pct_revenue**: 23.0%, 23.0%, 23.0%, 22.0%, 22.0%, 22.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Asset lives, commissioning schedules and amortization details are unavailable; new fab investments could raise the ratio…; evidence: none. Source/rationale: Independent forecast anchored to depreciation of approximately 22.6% of revenue in 2024. The latest actual for depreciation and amortization is missing. Mechanism: Depreciation from capacity investment persists after spending, while growing revenue can absorb the fixed asset charge.
- **ebit_margin**: 49.0%, 48.0%, 47.0%, 46.0%, 45.0%, 45.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Utilization, yields, product mix and the timing and cost of new capacity are not supplied.; evidence: none. Source/rationale: Independent forecast below the approximately 50.8% margin implied by the latest actual, approaching the approximately 45.7% recorded in 2024. Mechanism: High utilization and advanced manufacturing mix support margins, but depreciation from new fabs, geographic expansion costs and competitive pricing can compress…
- **nwc_pct_incremental_revenue**: 16.0%, 16.0%, 16.0%, 16.0%, 16.0%, 16.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Payables and other working-capital components are missing, so historical net working capital and its incremental relatio…; evidence: none. Source/rationale: Independent forecast informed by 2024 receivables and inventory, together approximately 19.3% of revenue, and their increase during the 2024 revenue recovery. Mechanism: Higher sales require receivables and inventory funding, partly offset by operating liabilities.
- **revenue_growth**: 18.0%, 16.0%, 14.0%, 12.0%, 10.0%, 8.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: The latest actual's period and currency basis need confirmation. Demand, customer orders, capacity timing and pricing co…; evidence: none. Source/rationale: Independent forecast from the undated latest revenue actual of 115216.4. Historical revenue fell in 2023 and recovered in 2024; growth is assumed to moderate as… Mechanism: Advanced-node demand and new capacity support growth, while manufacturing constraints, customer concentration and foundry competition limit its persistence.
- **sbc_pct_revenue**: 0.1%, 0.1%, 0.1%, 0.1%, 0.1%, 0.1%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: The cash-flow adjustment may not equal total compensation expense, and future award practices are unknown.; evidence: none. Source/rationale: Independent forecast near the approximately 0.00043 ratio implied by the supplied 2024 share-based-payment cash-flow adjustment and revenue. Mechanism: A small share-based compensation charge scales broadly with the business.
- **share_dilution_pct**: 0.0%, 0.0%, 0.0%, 0.0%, 0.0%, 0.0%; provenance: AI independent forecast (independent_forecast); confidence: medium; uncertainty basis: Future issuance, buybacks and the relationship between outstanding and diluted weighted-average shares are unknown.; evidence: none. Source/rationale: Independent forecast of minimal annual dilution, consistent with the broadly stable historical share count. Mechanism: Small equity awards may increase the share count, subject to issuance and repurchases.
- Base forecast summary: year 1 revenue 135,955.3, EBIT 66,618.1, FCFF 37,019.7; final year revenue 239,217.9, EBIT 107,648.0, FCFF 67,375.3.
- Historical anchors for deviation checks: revenue CAGR 15.5%, operating margin average 44.2%, capex/revenue median 45.9%.
- Explicit deviations from history/peer anchors (material departures require a recorded mechanism or were reset to the anchor):
  - capex_pct_revenue: reasons capex_31.7%_vs_historical_45.9%; mechanism present=False; path 34.0%, 33.0%, 32.0%, 31.0%, 30.0%, 30.0%; evidence: none.
  - ebit_margin: reasons margin_49.0%_vs_peer_median_31.0%; mechanism present=True; path 49.0%, 48.0%, 47.0%, 46.0%, 45.0%, 45.0%; evidence: none.
  - revenue_growth: reasons start_growth_18.0%_vs_peer_median_66.1%; mechanism present=True; path 18.0%, 16.0%, 14.0%, 12.0%, 10.0%, 8.0%; evidence: none.
- Economic-validation revisions applied to assumptions:
  - capex_pct_revenue: action kept_but_flagged_unsubstantiated.
- Terminal assumptions: terminal growth 3.0%, terminal ROIC 12.0%, terminal margin 44.2%; terminal value share 63.2%.

## Scenario and sensitivity analysis
- **Deterministic base forecast** [`base`] — factor direction: generic/base; company outcome: **base**; value 117.59 (-66.9% vs market; Δ 0.00 vs base); type=base; company-level bear/bull: True; channels modeled none; omitted none; year1 revenue/EBIT 135,955.3/66,618.1; final revenue/EBIT 239,217.9/107,648.0.
- **Global contraction (shared macro scenario)** [`bear`] — factor direction: adverse_global_demand_activity; company outcome: **adverse_company_outcome**; value 116.79 (-67.1% vs market; Δ -0.80 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 131,346.7/62,389.7; final revenue/EBIT 239,217.9/107,648.0.
  - Scenario audit [bear]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 116.79; double-count eliminated -4.28/share; overlay channels retained margin_shift_y1; margin_shift_y2.
- **Global stronger growth (shared macro scenario)** [`bull`] — factor direction: favorable_global_demand_activity; company outcome: **favorable_company_outcome**; value 118.09 (-66.7% vs market; Δ 0.50 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 138,835.8/69,417.9; final revenue/EBIT 239,217.9/107,648.0.
  - Scenario audit [bull]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 118.09; double-count eliminated 2.63/share; overlay channels retained margin_shift_y1; margin_shift_y2.
- **Global inflation shock (shared macro scenario)** [`GLOBAL_INFLATION_SHOCK`] — factor direction: adverse_cost_inflation; company outcome: **adverse_company_outcome**; value 117.10 (-67.0% vs market; Δ -0.49 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 133,074.9/63,876.0; final revenue/EBIT 239,217.9/107,648.0.
  - Scenario audit [GLOBAL_INFLATION_SHOCK]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 117.10; double-count eliminated 0.02/share; overlay channels retained margin_shift_y1; margin_shift_y2.
- **Supply disruption (shared factor scenario)** [`SUPPLY_DISRUPTION`] — factor direction: adverse_supply; company outcome: **adverse_company_outcome**; value 116.51 (-67.2% vs market; Δ -1.08 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 134,803.2/64,705.5; final revenue/EBIT 237,190.6/106,735.8.
  - Scenario audit [SUPPLY_DISRUPTION]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 116.51; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1.
- **Tariff escalation (shared factor scenario)** [`TARIFF_ESCALATION_PARTIAL_YEAR`] — factor direction: adverse_tariffs; company outcome: **adverse_company_outcome**; value 116.95 (-67.1% vs market; Δ -0.64 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 135,379.3/65,658.9; final revenue/EBIT 238,204.2/107,191.9.
  - Scenario audit [TARIFF_ESCALATION_PARTIAL_YEAR]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 116.95; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1; margin_shift_y2.
- Scenario interpretation: shared macro scenarios are factor-direction scenarios with consistent factor realizations across companies; their company-level economic outcome depends on company exposures and may invert relative to the macro label (for example, an airline can benefit from lower oil prices in a global contraction). They are not mechanically reordered and are distinct from isolated single-factor sensitivities in the dependency section.

## Independent valuation ranges and methods
- Scenario/method range: low 98.95, base 117.59, high 129.75; basis: min/max of scenario values, applicable method outputs and claim-bound equity range; not a probability-weighted confidence interval.
- Determination sensitivity range: 106.57-131.79 (18 one-at-a-time perturbations; deterministic, not a statistical confidence interval).
- Combined plausible range (scenarios + methods + claim bounds + sensitivities): 98.95-131.79. Reconciliation: WACC/terminal/growth sensitivities span 106.57-131.79, extending the scenario/method range; the published low/high excludes discount-rate sensitivity by design and is reconciled here.
- Claim-bound endpoints (included in combined range): 117.59 to 129.75.
- consolidated_fcff_dcf (applicable=True): value 117.59; warnings none; refusal none
- multi_stage_fade_fcff (applicable=True): value 98.95; warnings none; refusal none

## Market-implied expectations and reverse valuation (reverse DCF)
- Internal valuation was frozen before external retrieval (frozen_before_external as recorded: True; freeze at 2026-12-25T13:29:43.078223Z; fingerprint `9274bfa6644ab06641cc6fe103846bc5744696ea9c28842b5409a2fdeb3e8211`); reverse DCF uses the observed market price only as a target after that freeze and never feeds back into internal assumptions.
- **implied revenue-growth shift**: no solution recorded (solved=False, no_solution=True); bounds -0.1500; 0.1500.
- **implied EBIT-margin shift**: no solution recorded (solved=False, no_solution=True); bounds -0.3500; 0.5000.
- **implied terminal growth**: no solution recorded (solved=False, no_solution=True); bounds 0.00; 0.1198.
- **implied WACC**: 6.1% (target 355.06 per share; solved=True, solutions=0.0609); internal WACC 12.5%. Comparators from the same result: historical revenue CAGR 15.5%; historical operating margin average 44.2%.
- Sensitivity tables recorded: wacc_terminal_growth; revenue_growth_ebit_margin (WACC x terminal growth and growth x margin grids in the result JSON).

## External analyst comparison — external cross-checks
- Frozen before external retrieval: True (freeze at 2026-12-25T13:29:43.078223Z); fingerprint `9274bfa6644ab06641cc6fe103846bc5744696ea9c28842b5409a2fdeb3e8211`.
- External target consensus n/a; internal vs external n/a; external grades consensus none.
- External-data warnings: FMP plan quota/access unavailable during this run; FMP analyst targets/grades/estimates were skipped and not fabricated; FMP price-target unavailable: ProviderError: skip_fmp requested; FMP grades unavailable: ProviderError: skip_fmp requested; FMP analyst estimates unavailable: ProviderError: skip_fmp requested; Finnhub key not configured; recommendations not fetched.
- Use: external targets/grades are cross-check context only; they were retrieved after the internal freeze and never fitted back into internal assumptions or values.

## Economic validation, financial and management red flags
- Economic validation: material departures 3; revisions 1; peer medians (revenue_cagr: none; operating_margin: none; capex_pct_revenue: none); guidance evidence 1, capacity evidence 10, pricing 11, competitive 1.
- Forecast checks: 2 checks (implied_incremental_roic; reinvestment_growth_consistency); macro/sector checks: 1 checks (shared_conditions_used)
- 7.2E red-flag coverage: overall **partially_assessed** (assessed 10.5%; 38 applicable rules; counts fully_assessed=1; partially_assessed=3; insufficient_evidence=16; unassessed=18; not_applicable=20).
- Authoritative 7.2E findings by cause (financial-data-quality, business-durability, management/governance, model-uncertainty), with severity/confidence/materiality:
  - **reported_earnings_reliability**: findings 16, actionable 1, max severity medium/high; representative ACC_FCF_CONVERSION: Free-cash-flow conversion (FCF/NI) = 0.02.
  - **business_durability**: findings 8, actionable 0, max severity low/unknown; representative BUS_INDUSTRY_TEMPLATE: No industry template applied for semiconductors industry; diagnostic proposal emitted.
  - **capital_discipline**: findings 6, actionable 0, max severity none/immaterial; representative CAP_DILUTION: Net share count change -0.0% (dilution +0.0%).
  - **management_and_governance**: findings 8, actionable 0, max severity none/unknown; representative GOV_BOARD_INDEPENDENCE: Board-independence data unavailable.
- Most severe individual findings:
  **ACC_FCF_CONVERSION** [warning/medium]: Free-cash-flow conversion (FCF/NI) = 0.02. (confidence medium; materiality high)
  **BUS_INDUSTRY_TEMPLATE** [informational/low]: No industry template applied for semiconductors industry; diagnostic proposal emitted. (confidence low; materiality unknown)
  **ACC_ACCRUALS** [unknown/none]: Required inputs missing: operating_cash_flow, total_assets. (confidence medium; materiality unknown)
  **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
  **ACC_CASH_CONVERSION** [unknown/none]: Required inputs missing: operating_cash_flow. (confidence medium; materiality unknown)
  **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)
- High-performance computing accounted for 58% of 2025 revenue, up from 51% in 2024; its revenue grew 48% year over year. _(evidence: RES_SEC_TSM_20F_2026-04-16_1_795161d1)_
- TSMC identifies reliance on major customers, industry overcapacity, geopolitical tensions and expansion challenges as risks. _(evidence: RES_SEC_TSM_20F_2026-04-16_0_c17ed8fb)_
- Trade barriers and export controls could limit access to supplies or markets and increase manufacturing costs. _(evidence: RES_SEC_TSM_20F_2026-04-16_1_ed2d8368)_
- Currency hedges do not eliminate exchange-rate exposure. TSMC estimated that a hypothetical adverse 10% currency movement at year-end 2025 would reduce net income by NT$1,987 million, after hedges and offsets. _(evidence: RES_SEC_TSM_20F_2026-04-16_0_3b99669d)_
- Supplementary legacy heuristic diagnostics (non-authoritative; superseded by 7.2E where both apply): cash_conversion=unknown; leverage=unknown; capex_intensity=unknown; evidence_keyword:export_control=flagged (+3 more)

## Confidence, uncertainty and evidence coverage
- Overall confidence: **low** (41.1/100).
- financial_data_quality: low (44.0/100) — 4 unresolved claim/bridge items bounded/assumed; 20 subsequent filings captured
- model_uncertainty: high (42.0/100) — 3 material forecast departures from history/peers; 1 forecasts revised/rejected by economic validation; 4 high-severity adversarial challenges; adversarial verdict: insufficient_evidence (+1 more)
- company_business_risk: high (35.5/100) — advanced red-flag causes: reported_earnings_reliability (penalty 5, capped at 40); business risk capped at 36 because only 11% of risk categories were assessed
- Dominant uncertainty inputs: input=wacc_plus_1pp; value_change_per_share=-10.86; input=revenue_growth_plus_1pp; value_change_per_share=4.7348; input=ebit_margin_plus_1pp; value_change_per_share=2.7215; input=capex_minus_1pct_revenue; value_change_per_share=1.4243; input=terminal_growth_plus_50bp; value_change_per_share=0.1254
- Attractiveness note: Valuation upside/downside vs price is reported separately and is not the same as confidence, business risk or data quality.
- Uncertainty interval note: Valuation range combines scenarios, method outputs, claim-bound adjustments and explicit AI/economic challenges; intervals widen rather than average incompatible theses.
- Evidence coverage: 62 records; kinds filing_excerpt=17; filing_fact=2; fred_series=4; market_profile_observation=1; peer_financial_metric=6; sec_company_fact=10; sec_company_fact_history=3; shared_condition=18; unique source URLs 10; sources/providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived) (+2 more).

## Research capability and eligibility statuses
- research_available: **True**
- financially_reconciled: **True**
- valuation_available: **True**
- conditional_valuation: **True**
- eligible_for_portfolio_risk_analysis: **False**
- eligible_for_valuation_driven_allocation: **False**
- manual_review_required: **True**
- Flags: redflag_manual_review_required; conditional_claim_bridge; adversarial_high_challenges:4; inadequate_peer_sample; low_financial_data_quality; high_model_uncertainty; economic_validation_revisions; economic_validation:unsubstantiated_capex_pct_revenue_departure
- Basis: required_actuals_present=True; interim_available=True; interim_source=issuer 6-K exhibit financial statements; interim_gap_with_newer_filing=False; annual_reconciliation_warnings=0; adequate_peer_basket=False; model_uncertainty=high; financial_data_quality=low

## Conditions that would invalidate the thesis
- Actual capacity, utilization or customer demand falls short of the levels required by the eventual revenue forecast.
- Required investment or working capital materially exceeds the eventual cash-flow forecast.
- Reconciled units or claims materially change the starting financial position.
- Assumption uncertainty requiring reset if evidence contradicts (revenue_growth_and_ebit_margin): lower confidence / obtain evidence
- Assumption uncertainty requiring reset if evidence contradicts (free_cash_flow_and_equity_claims): obtain evidence
- Evidence contradicting material assumption departures (capex_pct_revenue, ebit_margin, revenue_growth) would require assumption reset.
- Discovery of material unrecorded claims (short_term_investments; lease_claim; minority_interest; preferred_stock) above bounded assumptions would lower equity value.

## Information still worth acquiring
- Remaining research questions: 4 (decision blockers first):
  - Quantify material economic dependencies and their transmission to statements and valuation.; reason: deferred_no_route; suggested next source/route: dependency_acquisition; decision_blocker=True; stage dependencies; evidence: RES_SEC_TSM_20F_2026-04-16_0_3b99669d, RES_SEC_TSM_20F_2026-04-16_2_a130f188.
  - Acquire forward quantitative management guidance and reconcile it with the forecast.; reason: source_unavailable; suggested next source/route: sec_earnings_release: SEC 8-K Item 2.02 / 6-K exhibit acquisition (acquire_guidance_evidence); decision_blocker=True; stage guidance; evidence: none.
  - Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.; reason: attempt_failed; suggested next source/route: news_verification: verify discovery leads via accessible primary evidence; decision_blocker=False; stage news; evidence: none.
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.; reason: attempt_failed; suggested next source/route: operating_driver_extraction: re-run extraction over refreshed evidence/KPI observations; decision_blocker=False; stage operating_drivers; evidence: FACT_TSM_REVENUE, RES_SEC_TSM_20F_2026-04-16_0_c17ed8fb, RES_SEC_TSM_20F_2026-04-16_2_4b4a67e9, RES_SEC_TSM_20F_2026-04-16_2_a130f188 (+2 more).
- Unresolved material decision blockers: Quantify material economic dependencies and their transmission to statements and valuation.; Acquire forward quantitative management guidance and reconcile it with the forecast..
- Material agenda: Quantify material economic dependencies and their transmission to statements and valuation. (attempted 1); Acquire and assess tariff, export-control, sanctions and regulatory exposure by jurisdiction. (attempted 0); Acquire forward quantitative management guidance and reconcile it with the forecast. (attempted 1); Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets. (attempted 1).
- Attempted acquisitions: 4 recorded; latest shown:
  - Acquire forward quantitative management guidance and reconcile it with the forecast.: route guidance_evidence_search, outcome failed, new evidence 0, refusal source_unavailable:no_guidance_evidence_acquired.
  - Quantify material economic dependencies and their transmission to statements and valuation.: route dependency_acquisition, outcome failed, new evidence 0, refusal dependency acquisition deferred: no additional AI rounds; remaining budget {'remaining_actions': 3, 'remaining_http_requests': 4, 'remaining….
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.: route operating_driver_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
  - Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.: route news_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
- Research-loop stopping reasons: source_unavailable; all_gaps_resolved; depth_objectives_met; routes_unavailable; zero_yield.
- Research budget used: actions=4, http_requests=8, document_bytes=0, cost_eur=0.0; reported overrun: http_requests=0; document_bytes=0; cost_eur=0.00.
- Research-loop policy caps: objectives=decision_blockers; peers; news; max_actions=4; max_http_requests=12; max_document_bytes=32000000; max_ai_cost_eur=0.7500; max_actions_per_gap=1.

## Evidence, provenance, interventions and limitations
- Evidence register: 62 records; kinds filing_excerpt=17; filing_fact=2; fred_series=4; market_profile_observation=1; peer_financial_metric=6; sec_company_fact=10; sec_company_fact_history=3; shared_condition=18; shared_condition_event=1; unique source URLs 10; providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived); SEC EDGAR inline XBRL; SEC companyfacts + FMP profile.
- Source URLs sample: fixtures/real/conditions; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DCOILBRENTEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=20…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DEXUSEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DGS10&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12-2…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DTWEXBGS&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-1…; https://data.sec.gov/api/xbrl/companyfacts/CIK0001046179.json; https://data.sec.gov/submissions/CIK0001046179.json; https://query1.finance.yahoo.com/v8/finance/chart/TSM?period1=1795996799&period2=1797811199&interval=1d&events=div%2Csplit (+2 more)
- Interventions/fallbacks: market_cap_fallback: provider profile market cap unavailable; computed from listing price and SEC shares/ADS ratio; horizon_from_business_economics:6y (independent of research depth); beta_estimation:reliability-weighted beta: 85% raw beta 1.5029 + 15% peer_median_5y 2.2557; company beta reliability=high, correlation=0.6208451464185875, observations=59; inline_xbrl_evidence:2 records; issuer_domicile:Taiwan; adversarial_high_severity_challenges:4
- Limitations:
  - Country risk premium exposure uses domicile as a single-country fallback unless stated otherwise; production revenue/asset geography mapping is not yet automated.
  - AI forecast assumptions are structurally and economically validated but remain analyst-reviewable estimates; adversarial challenges and stability dispersion widen uncertainty rather than guarantee correctness.
  - Generic pipeline currently supports operating companies with positive historical operating income; bank/REIT/insurer/negative-margin turnarounds are explicitly refused pending specialized assumption acquisition.
  - External analyst targets are consensus context only and are not used to change internal assumptions.
- Cache: warm_or_prepopulated (pre-existing 318, created files 318); HTTP totals requests=504; external_calls=193; retries=6; cache_hits=317; fresh_cache_hits=317; stale_cache_hits=0; AI usage calls=12; input_tokens=69015; output_tokens=16153; estimated_cost_usd=0.1252; estimated_cost_eur=0.1170.


## Run errors
None
