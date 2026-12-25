# Investment Research Report — TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD (TSM)

**As of:** 2026-12-20T00:00:00Z | **Price:** 355.06 USD | **Valuation currency:** USD | **Base intrinsic value:** 149.31 | **Upside/(downside):** -57.9% | **Confidence:** low
**Point-in-time observation:** market snapshot 2026-12-25T11:25:03.248809Z (quote_retrieved_after_requested_cutoff); requested cutoff 2026-12-20T00:00:00Z
**Research depth:** quick | **Horizon:** 6 years | **Frozen fingerprint:** `b8b960b06b0c9b6a9cd8c21ecd24e2ba8387931c4013a828c0a8f2870b9a694c`
**Analysis status:** Complete — price acquired and a fully bounded valuation was published | **Financial freshness:** current_within_anchor (anchor 2025-12-31) | **Red-flag coverage:** 10.5%

## Executive investment thesis — executive conclusion
Internal independent base value is **149.31 USD per share**, versus reference price 355.06 (-57.9% base case). Plausible value range: 126.33-168.36 (combined plausible range incl. sensitivities and claim bounds).
- In 2025, TSMC deployed 305 process technologies and manufactured 12,682 products for 534 customers. [E5] _(evidence: RES_SEC_TSM_6K_2026-12-17_0_74855097)_
- TSMC has initiated land purchases and ordered customized equipment and long-lead facility parts for a planned Texas facility using 2-nanometer technology. [E25] _(evidence: RES_SEC_TSM_6K_2026-12-17_1_6082f6fd)_
- The supplied excerpt does not disclose the Texas project's estimated capital expenditure amount; the sentence is truncated. [E25] _(evidence: RES_SEC_TSM_6K_2026-12-17_1_6082f6fd)_

### Strongest counter-thesis
No adversarial counter-thesis returned; review material challenges, red flags and scenario limitations below as the counter-case.

## Current financial position — financial statement analysis
- SEC anchor period: 2025-12-31 (`latest_annual_sec`); reporting currency TWD; valuation currency USD.
- Revenue 115,216.4; operating income 58,563.0; net income 51,349.2; operating cash flow n/a; capex n/a; total debt 31,245.9; cash & investments 83,722.2; equity n/a.
- Margins/ratios: operating margin n/a; net margin 44.6%; FCF margin n/a; capex/revenue n/a; debt/assets n/a.
- Interim/TTM reconciliation: available=True, latest quarter=2026-09-30, TTM revenue=n/a, TTM operating income=n/a, TTM supersedes annual=False; subsequent filings captured=20.
- Alternative-source claim fills: annual_20f_text=n/a (tsm-20251231.htm)
- FX translation: USD per TWD 0.030248033877797943 (market_reference TWD->USD, observation 2026-12-11); ADS/listing ratio estimate 5.0 (verified_from_annual_filing_cover_ads_disclosure).
- Claim bridge: base assumes unresolved items zero, marked conditional; bounded equity range 149.30-161.47 per share (claim upper bound 32.3 USD_m; omitted-asset bound 63,084.8).
- Unresolved/bounded claim items: short_term_investments; lease_claim; minority_interest; preferred_stock. Method: Unresolved optional/senior claims assumed zero in reported analytic point value; bounded range deducts stale/peer-derived upper bound from equity and adds bounded omitted investment assets; unbounded items trigger refusal.
  - lease_claim (claim): bound 0.0 — all 6 comparable peers that report lease_claim report an explicit zero; peer-evidence zero bound
  - minority_interest (claim): bound 32.3 — last stale observation (stale_metric:minority_interest:2024-12-31) used as conservative bound; not treated as current verified value
  - preferred_stock (claim): bound 0.0 — all 6 comparable peers that report preferred_stock report an explicit zero; peer-evidence zero bound
  - short_term_investments (asset): bound 63,084.8 — peer 75th-percentile short_term_investments ratio 43.80% of revenue x company revenue x 1.25 conservatism; peer count 3

## Business model and economic engine
- Classification: **semiconductor and chip technology business**; canonical archetype: other; business tags: banking; construction; manufacturing; semiconductor; technology.
- Classification confidence: 0.60; secondary archetypes: none; ambiguity: none.
- Descriptive business fields: description: SEC SIC 3674: Semiconductors & Related Devices; sector: Technology; industry: Semiconductor fabrication and packaging services; summary: TSMC provides semiconductor manufacturing services spanning advanced, specialty and advanced packaging technologies. In 2025, it manufactured 12,682 products for 534 customers using 305 distinct process technologies. TSM….
- TSMC provides semiconductor manufacturing services spanning advanced, specialty and advanced packaging technologies. In 2025, it manufactured 12,682 products for 534 customers using 305 distinct process technologies. _(evidence: RES_SEC_TSM_6K_2026-12-17_0_74855097)_
- TSMC plans a Texas wafer fabrication facility using 2-nanometer technology. It has initiated land purchases and ordered customized equipment and long-lead facility parts. _(evidence: RES_SEC_TSM_6K_2026-12-17_1_6082f6fd)_
- The company estimates that the planned facility will directly create more than 2,000 professional jobs. _(evidence: RES_SEC_TSM_6K_2026-12-17_1_6082f6fd)_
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
- Bridge: archetype general (canonical industrial_equipment); disposition: **no industry-specific adjustment required** on available evidence (general bridge); applies_to_forecast=False.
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
- Operating-driver limitations: segment financials are unavailable; segment-level reconciliation and multi-segment coverage cannot be assessed; some parsed drivers are qualitative (period/basis/scope not explicit) and are excluded from quantitative reconciliation; 30 non-subject evidence record(s) (peer/macro/benchmark/external) were excluded from operating-metric extraction; only subject-owned observations may become company metrics (+1 more).

## Management quality and governance
- Management quality (guidance track-record based, where recorded): **unknown**. Unknown is not healthy or positive; it means execution/governance quality could not be inferred from the available like-for-like evidence.
- Basis: unknown: no quantitative management guidance evidence is available at the cutoff; execution quality cannot be observed from absent evidence (this is not a negative assessment)
- Guidance track record behind the verdict: evaluated=0, hits=0, misses=0, hit_rate=n/a.
- TSMC reported manufacturing 12,682 products for 534 customers in 2025 using 305 distinct process technologies. _(evidence: RES_SEC_TSM_6K_2026-12-17_0_74855097)_
- TSMC has initiated land purchases and ordered equipment and facility parts for a planned Texas facility using 2-nanometer technology. _(evidence: RES_SEC_TSM_6K_2026-12-17_1_6082f6fd)_
- The Texas project’s estimated total capital expenditure is unknown from the supplied excerpt, which cuts off before the amount. _(evidence: RES_SEC_TSM_6K_2026-12-17_1_6082f6fd)_
- Current financial figures in the structured inputs cannot be linked to a supplied company-financial evidence reference, so they cannot be independently cited here.
- Management financial guidance is not supplied.
- Governance/management red-flag findings:
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **GOV_BOARD_INDEPENDENCE** [unknown/none]: Board-independence data unavailable. (confidence medium; materiality unknown)
- **GOV_COMPENSATION** [unknown/none]: Compensation vs shareholder-outcome data unavailable. (confidence medium; materiality unknown)
- **GOV_EXEC_TURNOVER** [unknown/none]: Executive-turnover coverage unavailable. (confidence medium; materiality unknown)
- **GOV_INSIDER_TXN** [unknown/none]: Insider-transaction coverage unavailable. (confidence medium; materiality unknown)
- Governance/guidance evidence IDs: none

## Management guidance history and credibility
- Guidance/outlook evidence records: 0; IDs: none; commitments recorded: 0.
- No structured quantitative guidance commitments recorded; no guidance anchor or accuracy score is asserted (and credibility is not zero).
- Credibility: withheld; evaluation counts: evaluated=0, hits=0, misses=0, hit_rate=n/a, directionally_correct=0. Credibility is withheld (not zero) until enough like-for-like realised commitments have been evaluated.
- Guidance vs internal model: agree=0, differ=0, incomparable=0, total=0, material_differences=0, unresolved_differences=0 (guidance never overrides the model).
- Guidance limitations: no explicit quantitative guidance parsed from available disclosures; no explicit quantitative management guidance parsed; no guidance assumption anchor or accuracy score is available; guidance credibility withheld: 0 evaluated commitment(s) (of 0 eligible), fewer than 3 commitments with like-for-like realised actuals were evaluated.

## Competitive positioning and Peer comparisons
- Discovery method: SEC EDGAR SIC Atom inactive/active filer listing + SEC company_tickers CIK mapping + FMP profile business/industry/size similarity; no valuation multiples used for selection (selection does not use observed valuation multiples as economic evidence).
- Candidates considered: 16
- In 2025, TSMC deployed 305 process technologies and manufactured 12,682 products for 534 customers, offering advanced, specialty and advanced-packaging services. _(evidence: RES_SEC_TSM_6K_2026-12-17_0_74855097)_
- The breadth of TSMC's technologies and customer relationships could support a competitive moat, but the evidence does not establish its durability or pricing power. _(evidence: RES_SEC_TSM_6K_2026-12-17_0_74855097)_
- TSMC has initiated land purchases and off-site work for a Texas facility intended to use 2-nanometer technology. _(evidence: RES_SEC_TSM_6K_2026-12-17_1_6082f6fd)_
- Revenue, profitability and growth by segment are unknown.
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
- Narrative risk-evidence leads (leads only; not converted exposures without a dated rule + issuer link): RES_COND_EVENT_event_a4886e88: event jurisdiction=None product_scope=None event_start=None duration_model={} status=None.
- Geopolitical limitations: Headquarters or domicile is not treated as a revenue, asset or operations geography split; only explicit geographic disclosures populate values.; Country risk premium is not computed here. Cost-of-capital country risk remains in valuation/inputs.py, whose assert_no_country_double_count guard refuses charging it in both cash… (+8 more).
### Material company news
- News verdict counts: verified=0; single_source=0; discovery_only=0; conflicting=0; irrelevant=0; stale=0; unknown=0 (headlines/discovery items are leads, not verified facts).
- Material events shown: 0 material (verified=0, single-source/discovery=0); only material, issuer-matched events are listed below — single-source/discovery items remain leads.
- No material verified/single-source news event recorded; discovery headlines, if any in the JSON, are treated as unverified leads and are not promoted to facts.
- News limitations: numeric_use_allowed=false: news is discovery/qualitative evidence only; quantitative claims require primary financial evidence (filings, releases or statistical series); news verification is limited to accessible, attributable, point-in-time sources; unverified snippets are never promoted to facts (+1 more).

## Economic dependency analysis — recursive dependency analysis
- Lifecycle counts (each stage separately):
  - discovered: 3
  - validated/accepted: 3
  - quantified: 1
  - qualitative/unquantified: 2
  - compiled (compiled active): 3 (quantitative compiled active: 1)
  - scenario activated: 2 (quantitative scenario activated: 1)
  - affecting financial statements: 1
  - affecting valuation: 1
  - material inactive: 0
  - edges by blocked reason: direction_unknown=1; qualitative_no_coefficient=1
  - planner rounds: 1
  - inactive counts as recorded: material_inactive_dependencies=0
- Stopping reasons: Stop after the four bounded requests or sooner if the relevant quantitative disclosures are already found.; Reuse the supplied 2025 financial facts and shared conditions rather tha…
- Shared-factor reuse: semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly; top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly; twd_usd_fx.spot_rate.taiwan.standard.twd_per_usd.twd.spot.quarterly (shared registry factors: 13; unique shared keys: 12; quantitative reuse: top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly); compiled active quantitative affecting valuation: 1.
- **revenue** ← top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Changes in customer demand could change revenue from TSMC's semiconductor technology services. [compiled active True; activated True; statements True; valuation True; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=-95,226.35; missing Definition and historical observations of the demand factor; Customer concentration, orders, shipment volumes, pricing and utilization history; Disclosed demand sensitivities or suitable peer benchmarks; evidence: FACT_TSM_REVENUE, RES_SEC_TSM_6K_2026-12-17_0_74855097]
- **operating_profit** ← twd_usd_fx.spot_rate.taiwan.standard.twd_per_usd.twd.spot.quarterly via F_qualitative_only (unquantified/refused; direction -1/negative): Currency movements could affect reported operating profit through foreign-currency revenues and costs. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions none; missing Revenue and operating costs by transaction currency; FX hedges and a disclosed sensitivity or matched historical series; evidence: RES_SEC_TSM_6K_2026-12-17_0_74855097, FACT_TSM_OPERATING_INCOME]
- **revenue** ← semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly via F_qualitative_only (unquantified/refused; direction 0/ambiguous): Industry wafer output could be associated with demand for TSMC's fabrication services, but the company-specific relationship is not established. [compiled active True; activated True; statements False; valuation False; superseded by None; scenario contributions none; missing Factor definition and historical global output series; TSMC utilization, wafer shipments, pricing and capacity history; evidence: RES_SEC_TSM_6K_2026-12-17_1_6082f6fd]
- Inactive / blocked dependencies, including material inactive dependencies (reasons and next evidence as recorded; activation is never faked):
  - **operating_profit** ← twd_usd_fx.spot_rate.taiwan.standard.twd_per_usd.twd.spot.quarterly: inactive reasons: none recorded; blocked reason: qualitative_no_coefficient (edge is qualitative/refused: no evidence-backed coefficient, so no numeric delta can be transmitted; qualitative no coefficient); next evidence: obtain a disclosed, derived or empirical coefficient (method A-D) or an explicitly labelled method-E assumption range; quantified=False, compiled_active=True, activated=False; missing: Revenue and operating costs by transaction currency; FX hedges and a disclosed sensitivity or matched historical series.
  - **revenue** ← semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly: inactive reasons: none recorded; blocked reason: direction_unknown (no coefficient and direction is unknown/ambiguous; neither magnitude nor sign may be inferred; direction unknown); next evidence: resolve the transmission direction from mechanism/evidence; no numerical sign may be inferred while direction is unknown; quantified=False, compiled_active=True, activated=True; missing: Factor definition and historical global output series; TSMC utilization, wafer shipments, pricing and capacity history.
- Unquantified/qualitative dependencies:
  - revenue ← semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly (GLOBAL_INFLATION_SHOCK): Industry wafer output could be associated with demand for TSMC's fabrication services, but the company-specific relationship is not established.
  - revenue ← semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly (GLOBAL_INFLATION_SHOCK): Industry wafer output could be associated with demand for TSMC's fabrication services, but the company-specific relationship is not established.
  - revenue ← semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly (GLOBAL_INFLATION_SHOCK): Industry wafer output could be associated with demand for TSMC's fabrication services, but the company-specific relationship is not established.
  - revenue ← semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly (GLOBAL_INFLATION_SHOCK): Industry wafer output could be associated with demand for TSMC's fabrication services, but the company-specific relationship is not established.
  - revenue ← semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly (GLOBAL_CONTRACTION): Industry wafer output could be associated with demand for TSMC's fabrication services, but the company-specific relationship is not established.
- Isolated single-factor dependency sensitivities (generic overlays held at zero; one factor at a time):
  - top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly: evaluated; edges foundry_demand_revenue; year-1 FCFF 48,442.26 → 47,443.96 (Δ -998.29); value/share 149.31 → 149.05 (Δ -0.26); dependency_only=True.
- Combined shared-scenario dependency valuation effects (labeled by actual transmission source):
  - GLOBAL_INFLATION_SHOCK: -0.26 per share (-0.2%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario
  - SUPPLY_DISRUPTION: -1.39 per share (-0.9%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario
  - TARIFF_ESCALATION_PARTIAL_YEAR: -0.79 per share (-0.5%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario

## Cost of capital and terminal reliability
- Beta: selected 1.6158 (company input 1.6158; raw company beta 1.5029; source Yahoo Finance monthly adjusted close vs SPY; window monthly_5y; observations 59; correlation 0.621; reliability high).
- Beta selection: reliability-weighted beta: 85% raw beta 1.5029 + 15% peer_median_5y 2.2557; company beta reliability=high, correlation=0.620845172125408, observations=59; uncertainty range: low=1.4035; base=1.6158; high=2.4467; basis=min/max across available monthly company windows and peer 5y betas; includes raw negative/noisy observations if present and is not clamped.
- WACC 12.0%; COE 12.0%; country CRP 0.2% (domicile-based country exposure (FMP profile country), not revenue-weighted; peer beta set from discovered peer profiles).
- Reliability: central_estimate_allowed_with_reliability_checks; WACC-terminal growth spread 9.0%; terminal share 61.0%; WACC +1pp value change 9.5%; g +0.5pp value change 0.3%; refusal reasons none.

## Forecast assumptions
- **capex_pct_revenue**: 5.0%, 5.0%, 5.0%, 5.0%, 5.0%, 5.0%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **cash_tax_rate**: 17.0%, 17.0%, 17.0%, 17.0%, 17.0%, 17.0%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **dep_amort_pct_revenue**: 5.0%, 5.0%, 5.0%, 5.0%, 5.0%, 5.0%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **ebit_margin**: 44.2%, 44.2%, 44.2%, 44.2%, 44.2%, 44.2%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Economic validation fallback: unexplained material departure from historical margin; anchored to historical median margin. Mechanism: Historical margin anchor after rejecting unsupported departure.
- **nwc_pct_incremental_revenue**: 2.0%, 2.0%, 2.0%, 2.0%, 2.0%, 2.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **revenue_growth**: 15.5%, 15.5%, 15.5%, 15.5%, 15.5%, 15.5%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Economic validation fallback: unexplained material departure from historical revenue growth; anchored to historical CAGR. Mechanism: Historical growth anchor after rejecting unsupported departure.
- **sbc_pct_revenue**: 0.0%, 0.0%, 0.0%, 0.0%, 0.0%, 0.0%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **share_dilution_pct**: 0.0%, 0.0%, 0.0%, 0.0%, 0.0%, 0.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- Base forecast summary: year 1 revenue 133,123.3, EBIT 58,776.5, FCFF 48,442.3; final year revenue 274,127.3, EBIT 121,032.6, FCFF 99,752.3.
- Historical anchors for deviation checks: revenue CAGR 15.5%, operating margin average 44.2%, capex/revenue median 45.9%.
- Explicit deviations from history/peer anchors (material departures require a recorded mechanism or were reset to the anchor):
  - capex_pct_revenue: reasons capex_5.0%_vs_historical_45.9%; capex_below_half_of_da_while_growing; mechanism present=False; path 5.0%, 5.0%, 5.0%, 5.0%, 5.0%, 5.0%; evidence: none.
  - dep_amort_pct_revenue: reasons da_5.0%_vs_historical_23.4%; mechanism present=False; path 5.0%, 5.0%, 5.0%, 5.0%, 5.0%, 5.0%; evidence: none.
  - ebit_margin: reasons margin_44.2%_vs_peer_median_31.0%; mechanism present=False; path 44.2%, 44.2%, 44.2%, 44.2%, 44.2%, 44.2%; evidence: none.
  - revenue_growth: reasons start_growth_15.5%_vs_peer_median_66.1%; mechanism present=False; path 15.5%, 13.0%, 10.5%, 8.0%, 5.5%, 3.0%; evidence: none.
- Economic-validation revisions applied to assumptions:
  - capex_pct_revenue: action kept_but_flagged_unsubstantiated.
  - dep_amort_pct_revenue: action kept_but_flagged_unsubstantiated.
  - ebit_margin: action replaced_with_historical_anchor; revised path 44.2%, 44.2%, 44.2%, 44.2%, 44.2%, 44.2%.
  - revenue_growth: action replaced_with_historical_anchor; revised path 15.5%, 15.5%, 15.5%, 15.5%, 15.5%, 15.5%.
- Terminal assumptions: terminal growth 3.0%, terminal ROIC 12.0%, terminal margin 44.2%; terminal value share 61.0%.

## Scenario and sensitivity analysis
- **Deterministic base forecast** [`base`] — factor direction: generic/base; company outcome: **base**; value 149.31 (-57.9% vs market; Δ 0.00 vs base); type=base; company-level bear/bull: True; channels modeled none; omitted none; year1 revenue/EBIT 133,123.3/58,776.5; final revenue/EBIT 274,127.3/121,032.6.
- **Global contraction (shared macro scenario)** [`bear`] — factor direction: adverse_global_demand_activity; company outcome: **adverse_company_outcome**; value 143.04 (-59.7% vs market; Δ -6.27 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 129,666.8/55,305.4; final revenue/EBIT 262,387.8/115,849.4.
  - Scenario audit [bear]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 143.04; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; revenue_growth_shift_y2; margin_shift_y1; margin_shift_y2.
- **Global stronger growth (shared macro scenario)** [`bull`] — factor direction: favorable_global_demand_activity; company outcome: **favorable_company_outcome**; value 153.15 (-56.9% vs market; Δ 3.85 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 135,427.6/61,148.2; final revenue/EBIT 281,286.0/124,193.3.
  - Scenario audit [bull]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 153.15; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; revenue_growth_shift_y2; margin_shift_y1; margin_shift_y2.
- **Global inflation shock (shared macro scenario)** [`GLOBAL_INFLATION_SHOCK`] — factor direction: adverse_cost_inflation; company outcome: **adverse_company_outcome**; value 149.05 (-58.0% vs market; Δ -0.26 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 133,699.3/57,693.9; final revenue/EBIT 274,122.2/121,030.3.
  - Scenario audit [GLOBAL_INFLATION_SHOCK]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 149.05; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; revenue_growth_shift_y2; margin_shift_y1; margin_shift_y2.
- **Supply disruption (shared factor scenario)** [`SUPPLY_DISRUPTION`] — factor direction: adverse_supply; company outcome: **adverse_company_outcome**; value 147.92 (-58.3% vs market; Δ -1.39 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 131,971.1/56,948.1; final revenue/EBIT 271,754.8/119,985.1.
  - Scenario audit [SUPPLY_DISRUPTION]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 147.92; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1.
- **Tariff escalation (shared factor scenario)** [`TARIFF_ESCALATION_PARTIAL_YEAR`] — factor direction: adverse_tariffs; company outcome: **adverse_company_outcome**; value 148.52 (-58.2% vs market; Δ -0.79 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 132,547.2/57,859.4; final revenue/EBIT 272,941.0/120,508.8.
  - Scenario audit [TARIFF_ESCALATION_PARTIAL_YEAR]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 148.52; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1; margin_shift_y2.
- Scenario interpretation: shared macro scenarios are factor-direction scenarios with consistent factor realizations across companies; their company-level economic outcome depends on company exposures and may invert relative to the macro label (for example, an airline can benefit from lower oil prices in a global contraction). They are not mechanically reordered and are distinct from isolated single-factor sensitivities in the dependency section.

## Independent valuation ranges and methods
- Scenario/method range: low 126.33, base 149.31, high 161.47; basis: min/max of scenario values, applicable method outputs and claim-bound equity range; not a probability-weighted confidence interval.
- Determination sensitivity range: 135.06-168.36 (18 one-at-a-time perturbations; deterministic, not a statistical confidence interval).
- Combined plausible range (scenarios + methods + claim bounds + sensitivities): 126.33-168.36. Reconciliation: WACC/terminal/growth sensitivities span 135.06-168.36, extending the scenario/method range; the published low/high excludes discount-rate sensitivity by design and is reconciled here.
- Claim-bound endpoints (included in combined range): 149.30 to 161.47.
- consolidated_fcff_dcf (applicable=True): value 149.31; warnings none; refusal none
- multi_stage_fade_fcff (applicable=True): value 126.33; warnings none; refusal none

## Market-implied expectations and reverse valuation (reverse DCF)
- Internal valuation was frozen before external retrieval (frozen_before_external as recorded: True; freeze at 2026-12-25T11:28:02.865052Z; fingerprint `b8b960b06b0c9b6a9cd8c21ecd24e2ba8387931c4013a828c0a8f2870b9a694c`); reverse DCF uses the observed market price only as a target after that freeze and never feeds back into internal assumptions.
- **implied revenue-growth shift**: no solution recorded (solved=False, no_solution=True); bounds -0.1500; 0.1500.
- **implied EBIT-margin shift**: no solution recorded (solved=False, no_solution=True); bounds -0.3500; 0.5000.
- **implied terminal growth**: no solution recorded (solved=False, no_solution=True); bounds 0.00; 0.1145.
- **implied WACC**: 6.6% (target 355.06 per share; solved=True, solutions=0.0663); internal WACC 12.0%. Comparators from the same result: historical revenue CAGR 15.5%; historical operating margin average 44.2%.
- Sensitivity tables recorded: wacc_terminal_growth; revenue_growth_ebit_margin (WACC x terminal growth and growth x margin grids in the result JSON).

## External analyst comparison — external cross-checks
- Frozen before external retrieval: True (freeze at 2026-12-25T11:28:02.865052Z); fingerprint `b8b960b06b0c9b6a9cd8c21ecd24e2ba8387931c4013a828c0a8f2870b9a694c`.
- External target consensus n/a; internal vs external n/a; external grades consensus none.
- External-data warnings: FMP plan quota/access unavailable during this run; FMP analyst targets/grades/estimates were skipped and not fabricated; FMP price-target unavailable: ProviderError: skip_fmp requested; FMP grades unavailable: ProviderError: skip_fmp requested; FMP analyst estimates unavailable: ProviderError: skip_fmp requested.
- Use: external targets/grades are cross-check context only; they were retrieved after the internal freeze and never fitted back into internal assumptions or values.

## Economic validation, financial and management red flags
- Economic validation: material departures 4; revisions 4; peer medians (revenue_cagr: none; operating_margin: none; capex_pct_revenue: none); guidance evidence 0, capacity evidence 1, pricing 6, competitive 0.
- Forecast checks: 1 checks (implied_incremental_roic); macro/sector checks: 1 checks (shared_conditions_used)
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
- TSMC has begun land purchases and off-site work for a planned Texas 2-nanometer fabrication facility, but the supplied excerpt cuts off before the estimated project capital expenditure. _(evidence: RES_SEC_TSM_6K_2026-12-17_1_6082f6fd)_
- TSMC reported 534 customers in 2025; customer count alone does not establish how concentrated revenue is. _(evidence: RES_SEC_TSM_6K_2026-12-17_0_74855097)_
- The supplied peer metrics have different reporting dates, and their valuation multiples are unavailable, limiting direct comparison. _(evidence: PEER_FACT_AMD, PEER_FACT_MU, PEER_FACT_TYGO, PEER_FACT_AVGO)_
- Supplementary legacy heuristic diagnostics (non-authoritative; superseded by 7.2E where both apply): cash_conversion=unknown; leverage=unknown; capex_intensity=unknown; stale_xbrl_facts_rejected=flagged (+1 more)

## Confidence, uncertainty and evidence coverage
- Overall confidence: **low** (46.3/100).
- financial_data_quality: low (44.0/100) — 4 unresolved claim/bridge items bounded/assumed; 20 subsequent filings captured
- model_uncertainty: medium (55.0/100) — 4 material forecast departures from history/peers; 4 forecasts revised/rejected by economic validation; inadequate peer sample
- company_business_risk: high (35.5/100) — advanced red-flag causes: reported_earnings_reliability (penalty 5, capped at 40); business risk capped at 36 because only 11% of risk categories were assessed
- Dominant uncertainty inputs: input=wacc_plus_1pp; value_change_per_share=-14.21; input=revenue_growth_plus_1pp; value_change_per_share=6.1962; input=ebit_margin_plus_1pp; value_change_per_share=3.1616; input=capex_minus_1pct_revenue; value_change_per_share=1.4908; input=terminal_growth_plus_50bp; value_change_per_share=0.4400
- Attractiveness note: Valuation upside/downside vs price is reported separately and is not the same as confidence, business risk or data quality.
- Uncertainty interval note: Valuation range combines scenarios, method outputs, claim-bound adjustments and explicit AI/economic challenges; intervals widen rather than average incompatible theses.
- Evidence coverage: 48 records; kinds filing_excerpt=3; filing_fact=1; fred_series=5; market_profile_observation=1; peer_financial_metric=6; sec_company_fact=10; sec_company_fact_history=3; shared_condition=18; unique source URLs 12; sources/providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived) (+2 more).

## Research capability and eligibility statuses
- research_available: **True**
- financially_reconciled: **True**
- valuation_available: **True**
- conditional_valuation: **True**
- eligible_for_portfolio_risk_analysis: **True**
- eligible_for_valuation_driven_allocation: **False**
- manual_review_required: **True**
- Flags: redflag_manual_review_required; conditional_claim_bridge; inadequate_peer_sample; low_financial_data_quality; economic_validation_revisions
- Basis: required_actuals_present=True; interim_available=True; interim_source=issuer 6-K exhibit financial statements; interim_gap_with_newer_filing=False; annual_reconciliation_warnings=0; adequate_peer_basket=False; model_uncertainty=medium; financial_data_quality=low

## Conditions that would invalidate the thesis
- Evidence contradicting material assumption departures (capex_pct_revenue, dep_amort_pct_revenue, ebit_margin, revenue_growth) would require assumption reset.
- Discovery of material unrecorded claims (short_term_investments; lease_claim; minority_interest; preferred_stock) above bounded assumptions would lower equity value.

## Information still worth acquiring
- Remaining research questions: 4 (decision blockers first):
  - Quantify material economic dependencies and their transmission to statements and valuation.; reason: deferred_no_route; suggested next source/route: dependency_acquisition; decision_blocker=True; stage dependencies; evidence: RES_SEC_TSM_6K_2026-12-17_0_74855097, FACT_TSM_OPERATING_INCOME, RES_SEC_TSM_6K_2026-12-17_1_6082f6fd.
  - Acquire forward quantitative management guidance and reconcile it with the forecast.; reason: source_unavailable; suggested next source/route: sec_earnings_release: SEC 8-K Item 2.02 / 6-K exhibit acquisition (acquire_guidance_evidence); decision_blocker=True; stage guidance; evidence: none.
  - Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.; reason: attempt_failed; suggested next source/route: news_verification: verify discovery leads via accessible primary evidence; decision_blocker=False; stage news; evidence: none.
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.; reason: attempt_failed; suggested next source/route: operating_driver_extraction: re-run extraction over refreshed evidence/KPI observations; decision_blocker=False; stage operating_drivers; evidence: FACT_TSM_REVENUE, RES_SEC_TSM_6K_2026-12-17_0_74855097, FACT_TSM_OPERATING_INCOME, RES_SEC_TSM_6K_2026-12-17_1_6082f6fd.
- Unresolved material decision blockers: Quantify material economic dependencies and their transmission to statements and valuation.; Acquire forward quantitative management guidance and reconcile it with the forecast..
- Material agenda: Quantify material economic dependencies and their transmission to statements and valuation. (attempted 1); Acquire and assess tariff, export-control, sanctions and regulatory exposure by jurisdiction. (attempted 0); Acquire forward quantitative management guidance and reconcile it with the forecast. (attempted 1); Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets. (attempted 1).
- Attempted acquisitions: 4 recorded; latest shown:
  - Acquire forward quantitative management guidance and reconcile it with the forecast.: route guidance_evidence_search, outcome failed, new evidence 0, refusal source_unavailable:no_guidance_evidence_acquired.
  - Quantify material economic dependencies and their transmission to statements and valuation.: route dependency_acquisition, outcome failed, new evidence 0, refusal dependency acquisition deferred: no additional AI rounds; remaining budget {'remaining_actions': 3, 'remaining_http_requests': 4, 'remaining….
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.: route operating_driver_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
  - Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.: route news_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
- Research-loop stopping reasons: source_unavailable; all_gaps_resolved; depth_objectives_met; routes_unavailable; zero_yield.
- Research budget used: actions=4, http_requests=8, document_bytes=0, cost_eur=0.0; reported overrun: http_requests=0; document_bytes=0; cost_eur=0.00.
- Research-loop policy caps: objectives=decision_blockers; peers; news; max_actions=4; max_http_requests=12; max_document_bytes=8000000; max_ai_cost_eur=0.7500; max_actions_per_gap=1.

## Evidence, provenance, interventions and limitations
- Evidence register: 48 records; kinds filing_excerpt=3; filing_fact=1; fred_series=5; market_profile_observation=1; peer_financial_metric=6; sec_company_fact=10; sec_company_fact_history=3; shared_condition=18; shared_condition_event=1; unique source URLs 12; providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived); SEC EDGAR inline XBRL; SEC companyfacts + FMP profile.
- Source URLs sample: fixtures/real/conditions; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DCOILBRENTEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=20…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DEXTAUS&limit=4000&sort_order=asc&observation_start=2023-01-01&observation_end=2026-12…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DEXUSEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DGS10&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12-2…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DTWEXBGS&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-1…; https://data.sec.gov/api/xbrl/companyfacts/CIK0001046179.json; https://data.sec.gov/submissions/CIK0001046179.json (+4 more)
- Interventions/fallbacks: market_cap_fallback: provider profile market cap unavailable; computed from listing price and SEC shares/ADS ratio; horizon_from_business_economics:6y (independent of research depth); beta_estimation:reliability-weighted beta: 85% raw beta 1.5029 + 15% peer_median_5y 2.2557; company beta reliability=high, correlation=0.620845172125408, observations=59; inline_xbrl_evidence:1 records
- Limitations:
  - Country risk premium exposure uses domicile as a single-country fallback unless stated otherwise; production revenue/asset geography mapping is not yet automated.
  - AI forecast assumptions are structurally and economically validated but remain analyst-reviewable estimates; adversarial challenges and stability dispersion widen uncertainty rather than guarantee correctness.
  - Generic pipeline currently supports operating companies with positive historical operating income; bank/REIT/insurer/negative-margin turnarounds are explicitly refused pending specialized assumption acquisition.
  - External analyst targets are consensus context only and are not used to change internal assumptions.
- Cache: cold_empty (pre-existing 0, created files 252); HTTP totals requests=170; external_calls=127; retries=2; cache_hits=45; fresh_cache_hits=45; stale_cache_hits=0; AI usage calls=10; input_tokens=49163; output_tokens=9839; estimated_cost_usd=0.0984; estimated_cost_eur=0.0919.

