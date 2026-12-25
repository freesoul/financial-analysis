# Analysis run status

> **ATTENTION — this run did not complete cleanly.** Failures and degradations are listed below before any analysis.

## Per-ticker status
| Ticker | Status | Reason | Independent research sections |
|---|---|---|---|
| RTO | Partial | price acquired but valuation was refused or bounded; see refusal reasons | source, business_model, financial_position, management_and_governance, management_guidance_and_accuracy, red_flags, ai_red_flag_claims, news_and_material_developments, geopolitical_and_regulatory_exposure, sector_and_cycle, synthesis_claims, ai_roles, unknowns, geopolitical_exposure_assessment |

**RTO market data:** provider=yahoo price=23.96 USD; fallback_used=True.
- quota/plan entitlement exhausted — fmp: HTTP 429; quota/plan entitlement exhausted — HTTP 429 quota/plan-entitlement response from https://financialmodelingprep.com/stable/profile?symbol=RTO&apikey=REDACTED


# Consolidated Investment Research Comparison

| Ticker | Company | Price / ccy | Base value | Upside/(downside) | Global contraction / Base / Stronger growth (shared scenarios; company outcome varies) | WACC / COE (β) | TV % EV | Peer basket count | Quant. dep. edges | External target (internal vs target) | Claim status | Confidence | Data / Model / Business | Risk eligible | Allocation eligible | Manual review |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|---|
| RTO | RENTOKIL INITIAL PLC /FI | 23.96 USD | n/a | -68.4% | 6.89 / n/a / 7.98 | 8.0% / 9.2% (β 0.95) | 70.6% | inadequate | 2 | n/a (n/a) | refused | refused | low / medium / high | False | False | True |

**Notes:** Confidence is separate from business risk, data quality and investment attractiveness. All valuations are independent internal estimates frozen before external analyst retrieval; external targets are comparison context only and never feed back into assumptions. Conditional claim status means unresolved optional/senior claims are bounded in the range; refused means an unbounded claim prevented point-estimate publication.



## Shared-factor reuse verification

- Companies analyzed: RTO
- Companies with shared-factor registry: 1; common registry factor IDs: 12
- Shared scenario factor paths common to 1 companies: brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly; company_ferrari_shipment_volume.quarterly_shipments.global.standard.count.none.quarterly.quarterly; enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly; eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly; jet_fuel_crack_spread.price.global.standard.usd_per_bbl.usd.spot.quarterly; semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly; semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly; top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly (+4 more)
- Quantitative edge factor reuse across companies: none
- Verification note: Shared-factor registry IDs and shared scenario paths are necessary but NOT sufficient evidence of quantitative integration. Quantitative transmission is verified separately through compiled active edges, financial-statement effects, isolated-factor schedules without generic overlays, and actual valuation scenario audits. If registry IDs match but no factor appears in quantitative_valuation_transmission_reused_across_companies, the shared factor was not demonstrated to transmit numerically into valuation for multiple companies.

---

# Investment Research Report — RENTOKIL INITIAL PLC /FI (RTO)

**As of:** 2026-12-20T23:59:59Z | **Price:** 23.96 USD | **Valuation currency:** USD | **Base intrinsic value:** n/a | **Upside/(downside):** -68.4% | **Confidence:** refused
**Point-in-time observation:** market snapshot 2026-12-25T12:35:02.163937Z (quote_retrieved_after_requested_cutoff); requested cutoff 2026-12-20T23:59:59Z
**Research depth:** quick | **Horizon:** 5 years | **Frozen fingerprint:** `752ac634a7970d36b68cfb524ec1281323a5fca535e043b7e1a2de199856dc48`
**Analysis status:** Partial — price acquired but valuation was refused or bounded; see refusal reasons | **Financial freshness:** current_within_anchor (anchor 2025-12-31) | **Red-flag coverage:** 17.1%

## Executive investment thesis — executive conclusion
**Point estimate refused:** unbounded_claim:short_term_investments; conditional analytic value 7.56 is withheld from publication pending bounded data.
- The main business activities are Pest Control and Hygiene & Wellbeing following the disposal of France Workwear. Customers are generally invoiced in advance or as performance obligations are satisfied for revenue recognized over time. _(evidence: RES_SEC_RTO_20F_2026-03-25_2_802dcd27, RES_SEC_RTO_20F_2026-03-25_2_64e6ac1b)_
- At year-end 2025, the carrying value of bank and other borrowings and debt-related derivatives was $5,408 million; undiscounted payments due within one year were $1,461 million. _(evidence: RES_SEC_RTO_20F_2026-03-25_2_1fce8511)_
- Euros and US dollars accounted for 50% and 35%, respectively, of group operating profit; approximately 69% of net debt was denominated in US dollars. _(evidence: RES_SEC_RTO_20F_2026-03-25_0_a7942b61)_
- The presentation currency changed prospectively from January 2025, limiting comparability of the disclosed foreign-exchange sensitivity analysis. _(evidence: RES_SEC_RTO_20F_2026-03-25_2_96fdc2e8)_

### Strongest counter-thesis
The forecast assumes margin recovery without quantified productivity or pricing evidence, while incomplete growth, depreciation, working-capital and claims data prevent a reliable cash-flow assessment.
- **high risk — ebit_margin:** The margin rises from approximately 8.5% in 2025 to 10% in year five, despite operating income declining from 727 in 2023 to 584 in 2025.
- **high risk — revenue_growth_and_working_capital:** The supplied excerpt does not include the revenue-growth or working-capital forecasts, and no segment-level revenue-driver pair is reconciled.
- **medium risk — capex_pct_revenue:** The 4% assumption is close to 2025's 269, or 3.9% of revenue, but one year does not establish sustainable investment needs.
- **high risk — dep_amort_pct_revenue:** The 4.5% assumption implies approximately 311 at 2025 revenue, but complete historical depreciation and amortization is missing.

## Current financial position — financial statement analysis
- SEC anchor period: 2025-12-31 (`latest_annual_sec`); reporting currency USD; valuation currency USD.
- Revenue 6,908.0; operating income 584.0; net income 470.0; operating cash flow 972.0; capex 269.0; total debt 5,408.0; cash & investments 2,319.0; equity 5,496.0.
- Margins/ratios: operating margin n/a; net margin 6.8%; FCF margin 10.2%; capex/revenue 3.9%; debt/assets n/a.
- Interim/TTM reconciliation: available=False, latest quarter=None, TTM revenue=n/a, TTM operating income=n/a, TTM supersedes annual=None; subsequent filings captured=20.
- FX translation: None 1.0 (same_currency, observation None); ADS/listing ratio estimate 5.0 (verified_from_annual_filing_cover_ads_disclosure).
- Claim bridge: base assumes unresolved items zero, marked conditional; bounded equity range 7.56-7.56 per share (claim upper bound 0.0 USD_m; omitted-asset bound 0.0).
- Unresolved/bounded claim items: short_term_investments; preferred_stock. Method: Unresolved optional/senior claims assumed zero in reported analytic point value; bounded range deducts peer-derived upper bounds or explicit zero bounds only (stale observations are never treated as conservative bounds) and adds bounded omitted investment assets; unbounded items trigger refusal.
  - preferred_stock (claim): bound 0.0 — all 4 comparable peers that report preferred_stock report an explicit zero; peer-evidence zero bound
  - short_term_investments (asset): bound n/a — no stale observation and no peer explicitly reports this item; unresolved (missing != zero)

## Business model and economic engine
- Classification: **transportation and logistics business**; canonical archetype: other; business tags: ai; chemicals; transportation.
- Classification confidence: 0.60; secondary archetypes: none; ambiguity: none.
- Descriptive business fields: description: SEC SIC 8741: Services-Management Services; sector: Industrials; industry: Pest control and hygiene services; summary: The group reports revenue and operating profit principally from Pest Control and Hygiene & Wellbeing following the disposal of France Workwear. Operating segments are geographic regions. In most categories where revenue….
- The group reports revenue and operating profit principally from Pest Control and Hygiene & Wellbeing following the disposal of France Workwear. _(evidence: RES_SEC_RTO_20F_2026-03-25_2_64e6ac1b)_
- Operating segments are geographic regions. In most categories where revenue is recognised over time, customers are invoiced in advance or as obligations are satisfied. _(evidence: RES_SEC_RTO_20F_2026-03-25_2_802dcd27)_
- The company seeks growth through new-client acquisition, upselling, cross-selling and retention, but cautions that these efforts may not succeed. _(evidence: RES_SEC_RTO_20F_2026-03-25_0_54520474)_
- The filing identifies skilled labour availability, acquisition integration and operating-cost inflation as risks. _(evidence: RES_SEC_RTO_20F_2026-03-25_0_f634a857)_
- Revenue stream breakdown unavailable in the result; no segment revenue split is inferred from the classification label.

## Segment economics
- Segmentation approach: **consolidated** (reason: insufficient_segment_evidence); multi-business hints exist but sourced segment revenue/EBITDA are insufficient, so valuation stays consolidated — a disclosed limitation, not proof of a single business.
- Segment parts: none recorded in the segmentation decision (no SOTP parts).
- Segment-to-consolidated reconciliation: unavailable in the segmentation decision.
- Segmentation limitation: fewer than two segments have a sourced revenue/EBITDA driver; using a consolidated methodology and disclosing the limitation
- Segment financials unavailable; no segment revenue/EBITDA split is asserted.

## Geographic exposure
- No structured geographic revenue/asset split disclosed in the result: headquarters/domicile is not treated as a geography split, and an unknown jurisdiction share is not zero.
- Revenue geography is explicitly unknown in the structured assessment; revenue-weighted exposure is refused, not zero.

## Accounting quality
- Bridge: archetype general (canonical other); disposition: **no industry-specific adjustment required** on available evidence (general bridge); applies_to_forecast=False.
- FCFF verification: status not_applicable; year-1 FCFF delta n/am, total FCFF delta n/am; note: bridge does not adjust forecast cash flows.
- Limitation: none recorded beyond the disposition above; 'no adjustment required' is distinguished from 'unavailable' by the limitation field (present = unavailable/refused, absent with a general/zero-investment bridge = no adjustment required).
- Accounting-related red-flag findings:
- **ACC_ACCRUALS** [unknown/none]: Required inputs missing: total_assets. (confidence medium; materiality unknown)
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 2.07 (min 0.85). (confidence medium; materiality immaterial)
- **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)

## Operating KPIs and historical evolution
- Extraction: available=True; driver_count=1; discovered kinds: capex; revenue; counts: financial_observations=1; operating_kpis=1; drivers=1; economic_drivers=1; reconciled_identities=0; quantified_dependencies=0.
- Drivers (ordered by KPI, then period, so historical evolution is visible; validated ≠ partial/refused):
- **capex** (capex): 269.00 millions USD; period 2025-12-31 (annual); basis period; segment company/unstated; status **partial**; evidence: FACT_RTO_CAPEX. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **revenue** (revenue): 6,908.00 millions USD; period 2025-12-31 (annual); basis period; segment company/unstated; status **partial**; evidence: FACT_RTO_REVENUE. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- Two-factor volumexprice pairs: none recorded (no reconciled pair is asserted).
- Driver coverage: multi_segment=True, complete=False, coverage_fraction=n/a, scope=segment; segments: segment=Pest Control; has_validated_pair=False; segment=Hygiene & Wellbeing; has_validated_pair=False.
- Operating-driver limitations: no two-factor pair reconciles to reported segment revenue within the 5% tolerance; multi-segment revenue coverage is incomplete (n/a); a company-level quantitative driver path is refused; some parsed drivers are partial (period/basis/scale not explicit or one-sided); they are captured as operating signals but excluded from two-factor reconciliation (+1 more).

## Management quality and governance
- Management quality (guidance track-record based, where recorded): **unknown**. Unknown is not healthy or positive; it means execution/governance quality could not be inferred from the available like-for-like evidence.
- Basis: unknown: no quantitative management guidance evidence is available at the cutoff; execution quality cannot be observed from absent evidence (this is not a negative assessment)
- Guidance track record behind the verdict: evaluated=0, hits=0, misses=0, hit_rate=n/a.
- The carrying value of bank and other borrowings and debt-related derivatives rose from $4,619 million in 2024 to $5,408 million in 2025. Undiscounted borrowing cash flows due within one year were $1,461 million at year-end 2025. _(evidence: RES_SEC_RTO_20F_2026-03-25_2_1fce8511)_
- In most categories where revenue is recognized over time, customers are invoiced in advance or as performance obligations are satisfied. _(evidence: RES_SEC_RTO_20F_2026-03-25_2_802dcd27)_
- The group changed its presentation currency prospectively from January 2025, limiting comparability of the disclosed foreign-exchange sensitivity analysis with prior periods. _(evidence: RES_SEC_RTO_20F_2026-03-25_1_e09a2508, RES_SEC_RTO_20F_2026-03-25_2_96fdc2e8)_
- Management guidance is not provided in the supplied material.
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
- Candidates considered: 5
- The group reports operating segments by region; its principal business activities are Pest Control and Hygiene & Wellbeing following the disposal of France Workwear. _(evidence: RES_SEC_RTO_20F_2026-03-25_2_802dcd27, RES_SEC_RTO_20F_2026-03-25_2_64e6ac1b)_
- In most categories where revenue is recognized over time, customers are invoiced in advance or as performance obligations are satisfied. _(evidence: RES_SEC_RTO_20F_2026-03-25_2_802dcd27)_
- The company identifies customer retention, service quality and competition, including from lower-cost competitors, as business risks. _(evidence: RES_SEC_RTO_20F_2026-03-25_0_54520474)_
- The supplied evidence does not establish a durable competitive moat or quantify customer retention. _(evidence: RES_SEC_RTO_20F_2026-03-25_0_54520474)_
- **business_similarity:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **size_matched:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **direct_operating_competitors:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **economic_analogues:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **valuation_comparables:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **cost_of_capital_comparables:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- Economic-similarity verdict counts: pass=0; fail=0; insufficient_evidence=5 (pass required for peer-multiple use; fail excluded from both multiple and beta use).
  - EVH (Evolent Health, Inc.): period 2025-12-31, US_GAAP, revenue 1,876.2 USD_m, op margin -21.9%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 0d, warnings accounting_basis_diff:IFRS_vs_US_GAAP; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.7170); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - FC (FRANKLIN COVEY CO): period 2026-08-31, US_GAAP, revenue 261.5 USD_m, op margin 2.7%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 243d, warnings accounting_basis_diff:IFRS_vs_US_GAAP; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.2936); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - IT (GARTNER INC): period 2025-12-31, US_GAAP, revenue 6,497.2 USD_m, op margin 15.8%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 0d, warnings accounting_basis_diff:IFRS_vs_US_GAAP; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.9867); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - KNIH (Kioni Holdings Ltd): period 2025-12-31, US_GAAP, revenue 0.0 USD_m, op margin n/a, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 0d, warnings accounting_basis_diff:IFRS_vs_US_GAAP; missing_peer_revenue_or_ebitda; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.00); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - SKYI (Sky Century Investment, Inc.): period 2026-08-31, US_GAAP, revenue 0.1 USD_m, op margin -254.8%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 243d, warnings accounting_basis_diff:IFRS_vs_US_GAAP; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.00); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
- Sector and economic cycle context is detailed in the next section.

## Sector and economic cycle
- sector: Industrials; macro: CPI YoY 0.04% (2026-11-01), core CPI YoY 0.03% (2026-11-01), unemployment 4.00% (2026-11-01); conditions source: production_live (ok_with_stale)
- No additional cyclical-position field recorded beyond the summary above.

## Macro dependencies, geopolitical and regulatory exposure, and material news
- Macro dependencies are quantified in the recursive dependency analysis below (shared factors, scenario contributions and isolated sensitivities); the summary here covers jurisdiction/rule exposure and news quality so those inputs are not duplicated.
### Geopolitical and regulatory exposure
- No sourced geopolitical/regulatory exposure recorded (a keyword mention alone is a lead, not an exposure; unknown jurisdiction share is refused, not zero).
- Geopolitical refusals: No explicit asset geography split was found; asset-weighted geopolitical exposure is refused, not zero.; Revenue geography is unknown; no revenue-weighted quantitative exposure is asserted, and unknown is not zero.; No explicit revenue geography split with a reporting period and stated denominator was found; revenue-weighted geopolitical exposure is refused, not zero..
- Monitoring triggers:
  - Asset geography not disclosed (company assets; source issuer filings and evidence corpus): next check — Next annual/interim filing geographic asset note or official company disclosure.
  - Revenue geography not disclosed (company revenue; source issuer filings and evidence corpus): next check — Next annual/interim filing geographic revenue note or official company disclosure.
- Narrative risk-evidence leads (leads only; not converted exposures without a dated rule + issuer link): RES_SEC_RTO_20F_2026-03-25_2_1e527679: In addition, we continue to monitor the adverse impacts of the ongoing conflict in the Middle East, the situation in Ven…; RES_SEC_RTO_20F_2026-03-25_1_094ee8ed: With respect to cyber security-related legal claims and regulatory scrutiny, we also may incur additional costs related…; RES_COND_EVENT_event_a4886e88: event jurisdiction=None product_scope=None event_start=None duration_model={} status=None.
- Geopolitical limitations: Headquarters or domicile is not treated as a revenue, asset or operations geography split; only explicit geographic disclosures populate values.; Country risk premium is not computed here. Cost-of-capital country risk remains in valuation/inputs.py, whose assert_no_country_double_count guard refuses charging it in both cash… (+8 more).
### Material company news
- News verdict counts: verified=0; single_source=0; discovery_only=0; conflicting=0; irrelevant=0; stale=0; unknown=0 (headlines/discovery items are leads, not verified facts).
- Material events shown: 0 material (verified=0, single-source/discovery=0); only material, issuer-matched events are listed below — single-source/discovery items remain leads.
- No material verified/single-source news event recorded; discovery headlines, if any in the JSON, are treated as unverified leads and are not promoted to facts.
- News limitations: numeric_use_allowed=false: news is discovery/qualitative evidence only; quantitative claims require primary financial evidence (filings, releases or statistical series); news verification is limited to accessible, attributable, point-in-time sources; unverified snippets are never promoted to facts (+1 more).

## Economic dependency analysis — recursive dependency analysis
- Lifecycle counts (each stage separately):
  - discovered: 4
  - validated/accepted: 4
  - quantified: 2
  - qualitative/unquantified: 2
  - compiled (compiled active): 4 (quantitative compiled active: 2)
  - scenario activated: 2 (quantitative scenario activated: 1)
  - affecting financial statements: 1
  - affecting valuation: 2
  - material inactive: 0
  - edges by blocked reason: direction_unknown=1; no_scenario_path_for_cause=1; qualitative_no_coefficient=1
  - planner rounds: 1
  - inactive counts as recorded: material_inactive_dependencies=0
- Stopping reasons: Stop after the bounded requests or earlier if the relevant disclosures are found; stay within the supplied request, item and HTTP budgets.; Use filing disclosures to reconcile fina…
- Shared-factor reuse: brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly; demand_for_rentokil_pest_control_and_hygiene_services.demand.global.standard.percent.none.change.quarterly; eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly; us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily (shared registry factors: 14; unique shared keys: 12; quantitative reuse: demand_for_rentokil_pest_control_and_hygiene_services.demand.global.standard.percent.none.change.quarterly; eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly); compiled active quantitative affecting valuation: 2.
- **operating_profit** ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): A stronger euro increases the USD translation of euro-denominated operating profit, all else equal. [compiled active True; activated True; statements True; valuation True; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=-11.68, GLOBAL_CONTRACTION=-8.76, GLOBAL_STRONGER_GROWTH=5.84, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing Euro operating profit in local currency, its translation rate and accounting definition, and any operating hedges.; evidence: FACT_RTO_OPERATING_INCOME, RES_SEC_RTO_20F_2026-03-25_0_a7942b61]
- **revenue** ← demand_for_rentokil_pest_control_and_hygiene_services.demand.global.standard.percent.none.change.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Higher customer demand can increase service sales, although supply constraints and competition can prevent conversion into revenue. [compiled active True; activated False; statements False; valuation True; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing A consistent demand series, conversion rates, pricing and service capacity by market.; evidence: FACT_RTO_REVENUE, RES_SEC_RTO_20F_2026-03-25_1_84422e65, RES_SEC_RTO_20F_2026-03-25_2_64e6ac1b]
- **operating_expense** ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly via F_qualitative_only (unquantified/refused; direction 1/positive): A fuel-cost route is possible, but the supplied excerpts do not establish fleet fuel consumption or a Brent-to-cost relationship. [compiled active True; activated True; statements False; valuation False; superseded by None; scenario contributions none; missing Fleet fuel consumption, fuel purchasing prices, hedges and customer cost recovery.; evidence: RES_SEC_RTO_20F_2026-03-25_2_64e6ac1b]
- **net_income** ← us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily via F_qualitative_only (unquantified/refused; direction 0/ambiguous): Higher applicable borrowing benchmarks can increase unhedged debt-service costs, but linkage to the US 10-year Treasury yield is not established. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions none; missing Debt amounts by benchmark, maturity and repricing date; hedging terms; refinancing assumptions; and tax effects.; evidence: RES_SEC_RTO_20F_2026-03-25_1_6f49d305, RES_SEC_RTO_20F_2026-03-25_0_a7942b61]
- Inactive / blocked dependencies, including material inactive dependencies (reasons and next evidence as recorded; activation is never faked):
  - **revenue** ← demand_for_rentokil_pest_control_and_hygiene_services.demand.global.standard.percent.none.change.quarterly: inactive reasons: none recorded; blocked reason: no_scenario_path_for_cause (no shared-scenario factor path exists for this cause (or its originating cause); combined scenarios therefore never shock it; no scenario path for cause); next evidence: add an explicit shared-scenario factor path (with evidence) for this cause, or keep it as an isolated reference-move sensitivity only; quantified=True, compiled_active=True, activated=False; missing: A consistent demand series, conversion rates, pricing and service capacity by market..
  - **operating_expense** ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly: inactive reasons: none recorded; blocked reason: qualitative_no_coefficient (edge is qualitative/refused: no evidence-backed coefficient, so no numeric delta can be transmitted; qualitative no coefficient); next evidence: obtain a disclosed, derived or empirical coefficient (method A-D) or an explicitly labelled method-E assumption range; quantified=False, compiled_active=True, activated=True; missing: Fleet fuel consumption, fuel purchasing prices, hedges and customer cost recovery..
  - **net_income** ← us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily: inactive reasons: none recorded; blocked reason: direction_unknown (no coefficient and direction is unknown/ambiguous; neither magnitude nor sign may be inferred; direction unknown); next evidence: resolve the transmission direction from mechanism/evidence; no numerical sign may be inferred while direction is unknown; quantified=False, compiled_active=True, activated=False; missing: Debt amounts by benchmark, maturity and repricing date; hedging terms; refinancing assumptions; and tax effects..
- Unquantified/qualitative dependencies:
  - operating_expense ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): A fuel-cost route is possible, but the supplied excerpts do not establish fleet fuel consumption or a Brent-to-cost relationship.
  - operating_expense ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): A fuel-cost route is possible, but the supplied excerpts do not establish fleet fuel consumption or a Brent-to-cost relationship.
  - operating_expense ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): A fuel-cost route is possible, but the supplied excerpts do not establish fleet fuel consumption or a Brent-to-cost relationship.
  - operating_expense ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): A fuel-cost route is possible, but the supplied excerpts do not establish fleet fuel consumption or a Brent-to-cost relationship.
  - operating_expense ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly (GLOBAL_CONTRACTION): A fuel-cost route is possible, but the supplied excerpts do not establish fleet fuel consumption or a Brent-to-cost relationship.
- Isolated single-factor dependency sensitivities (generic overlays held at zero; one factor at a time):
  - demand_for_rentokil_pest_control_and_hygiene_services.demand.global.standard.percent.none.change.quarterly: evaluated; edges service_demand_revenue; year-1 FCFF 479.61 → 480.91 (Δ 1.30); value/share 7.56 → 7.57 (Δ 0.01); dependency_only=True.
  - eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly: evaluated; edges eur_translation_op; year-1 FCFF 479.61 → 471.05 (Δ -8.56); value/share 7.56 → 7.54 (Δ -0.02); dependency_only=True.
- Combined shared-scenario dependency valuation effects (labeled by actual transmission source):
  - GLOBAL_INFLATION_SHOCK: -0.02 per share (-0.2%), channels revenue_growth; ebit_margin; operating_profit; revenue; dependency_only=False; generic_overlay_applied=True; source generic_m51_dependency_schedule
  - SUPPLY_DISRUPTION: -0.23 per share (-3.1%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario
  - TARIFF_ESCALATION_PARTIAL_YEAR: -0.16 per share (-2.1%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario

## Cost of capital and terminal reliability
- Beta: selected 0.9517 (company input 0.9517; raw company beta 0.9638; source Yahoo Finance monthly adjusted close vs SPY; window monthly_5y; observations 59; correlation 0.429; reliability high).
- Beta selection: reliability-weighted beta: 85% raw beta 0.9638 + 15% peer_median_5y 0.8834; company beta reliability=high, correlation=0.42922117083316363, observations=59; uncertainty range: low=0.7200; base=0.9517; high=3.8996; basis=min/max across available monthly company windows and peer 5y betas; includes raw negative/noisy observations if present and is not clamped.
- WACC 8.0%; COE 9.2%; country CRP 0.2% (domicile-based country exposure (FMP profile country), not revenue-weighted; peer beta set from discovered peer profiles).
- Reliability: central_estimate_allowed_with_reliability_checks; WACC-terminal growth spread 5.0%; terminal share 70.6%; WACC +1pp value change 29.7%; g +0.5pp value change 0.7%; refusal reasons none.

## Forecast assumptions
- **capex_pct_revenue**: 4.0%, 4.0%, 4.0%, 4.0%, 4.0%; provenance: AI independent forecast (independent_forecast); confidence: medium; uncertainty basis: Confirm the capex definition to avoid adding intangible capex twice. Fleet replacement, technology spending and acquisit…; evidence: none. Source/rationale: The forecast includes both tangible and intangible investment. In 2025, the historical detail reports 208 of tangible capex and 61 of intangible capex; the supp… Mechanism: Investment in equipment, vehicles and software supports service capacity and productivity while remaining close to the recent spending intensity.
- **cash_tax_rate**: 26.7%, 26.7%, 26.7%, 26.7%, 26.7%; provenance: AI independent forecast (independent_forecast); confidence: medium; uncertainty basis: Cash tax timing, losses, acquisition-related deductions and changes in geographic profit mix could materially alter the…; evidence: none. Source/rationale: The supplied latest actual cash tax rate is approximately 0.267; the forecast holds it stable. Mechanism: Cash tax payments follow taxable profits, adjusted for jurisdictional mix, deductions and payment timing.
- **dep_amort_pct_revenue**: 4.5%, 4.5%, 4.5%, 4.5%, 4.5%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Total historical depreciation and amortization and the acquired-intangible amortization schedule are missing. Replace th…; evidence: none. Source/rationale: This is a provisional total depreciation and amortization assumption. The 2025 historical source identifies the supplied 160 figure as right-of-use asset deprec… Mechanism: Depreciation reflects service assets and leases, while amortization depends on capitalized software and acquired intangible assets.
- **ebit_margin**: 8.7%, 9.1%, 9.4%, 9.7%, 10.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: No evidence quantifies integration savings, cost inflation or the causes of recent margin deterioration. EBIT and deprec…; evidence: none. Source/rationale: Operating income declined from 727 in 2023 to 584 in 2025 despite higher revenue. The forecast assumes a gradual, partial recovery rather than an immediate retu… Mechanism: Improved route density and labor productivity could spread service costs over a larger revenue base; competitive pricing and wage inflation may offset those ben…
- **nwc_pct_incremental_revenue**: 5.0%, 5.0%, 5.0%, 5.0%, 5.0%; provenance: scenario assumption (scenario_assumption); confidence: low; uncertainty basis: Receivables, contract liabilities and a complete operating working-capital bridge are missing; the incremental requireme…; evidence: none. Source/rationale: A small positive working-capital investment is assumed per unit of incremental revenue. Inventory rose from 264 in 2023 to 308 in 2025, while payables declined… Mechanism: Growth can require more receivables and supplies, partly funded by operating payables and customer prepayments.
- **revenue_growth**: 3.5%, 3.8%, 4.0%, 4.0%, 4.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Organic growth, pricing, market share and capacity data are missing. Currency translation could change reported growth;…; evidence: none. Source/rationale: Revenue increased from 6385 in 2023 to 6617 in 2024 and 6908 in 2025. The forecast assumes moderate growth in 2026–2030, without relying on acquisitions. Mechanism: Modest service-volume and price increases support growth, subject to technician capacity, retention and competition.
- **sbc_pct_revenue**: 0.4%, 0.4%, 0.4%, 0.4%, 0.4%; provenance: AI independent forecast (independent_forecast); confidence: medium; uncertainty basis: Future award volumes, vesting outcomes and compensation policies are not supplied.; evidence: none. Source/rationale: Share-based compensation was 34 in 2023, 25 in 2024 and 28 in 2025. The forecast assumes a broadly stable expense relative to revenue. Mechanism: Equity awards provide employee compensation, with expense affected by grant practices, vesting and accounting valuation.
- **share_dilution_pct**: 0.1%, 0.1%, 0.1%, 0.1%, 0.1%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Grant terms, repurchase plans and acquisition financing are unknown. Outstanding and weighted-average diluted shares are…; evidence: none. Source/rationale: Diluted shares increased from 2527 in 2023 to 2535 in 2025. The forecast assumes modest ongoing dilution and no material acquisitions financed with shares. Mechanism: Employee award settlement can increase diluted shares, potentially offset by any repurchases.
- Base forecast summary: year 1 revenue 7,149.8, EBIT 622.0, FCFF 479.6; final year revenue 8,348.1, EBIT 834.8, FCFF 637.6.
- Historical anchors for deviation checks: revenue CAGR 4.0%, operating margin average 9.7%, capex/revenue median 3.2%.
- Explicit deviations from history/peer anchors (material departures require a recorded mechanism or were reset to the anchor):
  - ebit_margin: reasons margin_10.0%_vs_peer_median_-9.6%; mechanism present=True; path 8.7%, 9.1%, 9.4%, 9.7%, 10.0%; evidence: none.
- Terminal assumptions: terminal growth 3.0%, terminal ROIC 8.0%, terminal margin 9.9%; terminal value share 70.6%.

## Scenario and sensitivity analysis
- **Deterministic base forecast** [`base`] — factor direction: generic/base; company outcome: **base**; value 7.56 (-68.4% vs market; Δ 0.00 vs base); type=base; company-level bear/bull: True; channels modeled none; omitted none; year1 revenue/EBIT 7,149.8/622.0; final revenue/EBIT 8,348.1/834.8.
- **Global contraction (shared macro scenario)** [`bear`] — factor direction: adverse_global_demand_activity; company outcome: **adverse_company_outcome**; value 6.89 (-71.3% vs market; Δ -0.68 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; operating_profit; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 6,942.5/595.2; final revenue/EBIT 7,950.0/795.0.
  - Scenario audit [bear]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 6.89; double-count eliminated -0.23/share; overlay channels retained revenue_growth_shift_y1; revenue_growth_shift_y2.
- **Global stronger growth (shared macro scenario)** [`bull`] — factor direction: favorable_global_demand_activity; company outcome: **favorable_company_outcome**; value 7.98 (-66.7% vs market; Δ 0.41 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; operating_profit; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 7,287.9/639.9; final revenue/EBIT 8,591.4/859.1.
  - Scenario audit [bull]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 7.98; double-count eliminated 0.14/share; overlay channels retained revenue_growth_shift_y1; revenue_growth_shift_y2.
- **Global inflation shock (shared macro scenario)** [`GLOBAL_INFLATION_SHOCK`] — factor direction: adverse_cost_inflation; company outcome: **adverse_company_outcome**; value 7.54 (-68.5% vs market; Δ -0.02 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; operating_profit; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 7,184.3/613.4; final revenue/EBIT 8,348.1/834.8.
  - Scenario audit [GLOBAL_INFLATION_SHOCK]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 7.54; double-count eliminated -0.14/share; overlay channels retained revenue_growth_shift_y1; revenue_growth_shift_y2.
- **Supply disruption (shared factor scenario)** [`SUPPLY_DISRUPTION`] — factor direction: adverse_supply; company outcome: **adverse_company_outcome**; value 7.33 (-69.4% vs market; Δ -0.23 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 7,080.7/545.2; final revenue/EBIT 8,267.5/826.7.
  - Scenario audit [SUPPLY_DISRUPTION]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 7.33; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1.
- **Tariff escalation (shared factor scenario)** [`TARIFF_ESCALATION_PARTIAL_YEAR`] — factor direction: adverse_tariffs; company outcome: **adverse_company_outcome**; value 7.40 (-69.1% vs market; Δ -0.16 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 7,115.2/583.4; final revenue/EBIT 8,307.8/830.8.
  - Scenario audit [TARIFF_ESCALATION_PARTIAL_YEAR]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 7.40; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1; margin_shift_y2.
- Scenario interpretation: shared macro scenarios are factor-direction scenarios with consistent factor realizations across companies; their company-level economic outcome depends on company exposures and may invert relative to the macro label (for example, an airline can benefit from lower oil prices in a global contraction). They are not mechanically reordered and are distinct from isolated single-factor sensitivities in the dependency section.

## Independent valuation ranges and methods
- Scenario/method range: low 6.89, base 7.56, high 14.05; basis: min/max of scenario values, applicable method outputs and claim-bound equity range; not a probability-weighted confidence interval.
- Determination sensitivity range: 5.21-11.38 (18 one-at-a-time perturbations; deterministic, not a statistical confidence interval).
- Combined plausible range (scenarios + methods + claim bounds + sensitivities): 5.21-14.05. Reconciliation: WACC/terminal/growth sensitivities span 5.21-11.38, extending the scenario/method range; the published low/high excludes discount-rate sensitivity by design and is reconciled here.
- Claim-bound endpoints (included in combined range): 7.56 to 7.56.
- consolidated_fcff_dcf (applicable=True): value 7.56; warnings none; refusal none
- multi_stage_fade_fcff (applicable=True): value 14.05; warnings none; refusal none

## Market-implied expectations and reverse valuation (reverse DCF)
- Internal valuation was frozen before external retrieval (frozen_before_external as recorded: True; freeze at 2026-12-25T12:38:59.178387Z; fingerprint `752ac634a7970d36b68cfb524ec1281323a5fca535e043b7e1a2de199856dc48`); reverse DCF uses the observed market price only as a target after that freeze and never feeds back into internal assumptions.
- **implied revenue-growth shift**: no solution recorded (solved=False, no_solution=True); bounds -0.1500; 0.1500.
- **implied EBIT-margin shift**: 10.9% shift (target 23.96 per share; solved=True, solutions=0.1093); implied path 19.6%, 20.0%, 20.3%, 20.6%, 20.9%; base path 8.7%, 9.1%, 9.4%, 9.7%, 10.0%. Comparators from the same result: historical revenue CAGR 4.0%; historical operating margin average 9.7%.
- **implied terminal growth**: no solution recorded (solved=False, no_solution=True); bounds 0.00; 0.0750.
- **implied WACC**: 5.2% (target 23.96 per share; solved=True, solutions=0.0524); internal WACC 8.0%. Comparators from the same result: historical revenue CAGR 4.0%; historical operating margin average 9.7%.
- Sensitivity tables recorded: wacc_terminal_growth; revenue_growth_ebit_margin (WACC x terminal growth and growth x margin grids in the result JSON).

## External analyst comparison — external cross-checks
- Frozen before external retrieval: True (freeze at 2026-12-25T12:38:59.178387Z); fingerprint `752ac634a7970d36b68cfb524ec1281323a5fca535e043b7e1a2de199856dc48`.
- External target consensus n/a; internal vs external n/a; external grades consensus none.
- External-data warnings: FMP plan quota/access unavailable during this run; FMP analyst targets/grades/estimates were skipped and not fabricated; FMP price-target unavailable: ProviderError: skip_fmp requested; FMP grades unavailable: ProviderError: skip_fmp requested; FMP analyst estimates unavailable: ProviderError: skip_fmp requested; Finnhub key not configured; recommendations not fetched.
- Use: external targets/grades are cross-check context only; they were retrieved after the internal freeze and never fitted back into internal assumptions or values.

## Economic validation, financial and management red flags
- Economic validation: material departures 1; revisions 0; peer medians (revenue_cagr: none; operating_margin: none; capex_pct_revenue: none); guidance evidence 0, capacity evidence 5, pricing 8, competitive 2.
- Forecast checks: 1 checks (reinvestment_growth_consistency); macro/sector checks: 1 checks (shared_conditions_used)
- 7.2E red-flag coverage: overall **partially_assessed** (assessed 17.1%; 35 applicable rules; counts fully_assessed=5; partially_assessed=1; insufficient_evidence=11; unassessed=18; not_applicable=23).
- Authoritative 7.2E findings by cause (financial-data-quality, business-durability, management/governance, model-uncertainty), with severity/confidence/materiality:
  - **reported_earnings_reliability**: findings 16, actionable 0, max severity none/low; representative ACC_MARGINS: Worst year-over-year margin decline = -1.3% (max allowed decline 3.0%).
  - **business_durability**: findings 5, actionable 0, max severity low/unknown; representative BUS_INDUSTRY_TEMPLATE: No industry template applied for industrials industry; diagnostic proposal emitted.
  - **capital_discipline**: findings 6, actionable 1, max severity medium/medium; representative CAP_DILUTION: Net share count change -35.9% (dilution +35.9%).
  - **management_and_governance**: findings 8, actionable 0, max severity none/unknown; representative GOV_BOARD_INDEPENDENCE: Board-independence data unavailable.
- Most severe individual findings:
  **CAP_DILUTION** [warning/medium]: Net share count change -35.9% (dilution +35.9%). (confidence medium; materiality medium)
  **BUS_INDUSTRY_TEMPLATE** [informational/low]: No industry template applied for industrials industry; diagnostic proposal emitted. (confidence low; materiality unknown)
  **ACC_ACCRUALS** [unknown/none]: Required inputs missing: total_assets. (confidence medium; materiality unknown)
  **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
  **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 2.07 (min 0.85). (confidence medium; materiality immaterial)
  **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)
- At year-end 2025, the carrying value of bank and other borrowings and debt-related derivatives was $5,408m, up from $4,619m in 2024. Undiscounted borrowing cash flows included $1,461m due within one year; this is a historical maturity snapshot, not the current balance. _(evidence: RES_SEC_RTO_20F_2026-03-25_2_1fce8511)_
- The company warns that higher benchmark rates or refinancing rates could increase debt-service costs. _(evidence: RES_SEC_RTO_20F_2026-03-25_1_6f49d305)_
- The filing identifies acquisition integration, skilled-labor availability and inflation in wages, fuel and other costs as risks. _(evidence: RES_SEC_RTO_20F_2026-03-25_0_f634a857)_
- The company warns that inadequate customer service or failure to retain profitable customers against competitors could adversely affect results. _(evidence: RES_SEC_RTO_20F_2026-03-25_0_54520474)_
- Supplementary legacy heuristic diagnostics (non-authoritative; superseded by 7.2E where both apply): cash_conversion=clear; leverage=unknown; capex_intensity=clear; evidence_keyword:regulatory=flagged (+3 more)

## Confidence, uncertainty and evidence coverage
- Overall confidence: **refused** (39.8/100).
- financial_data_quality: low (25.0/100) — interim quarterly numeric statements unavailable; 2 unresolved claim/bridge items bounded/assumed; point estimate refused due to unbounded claim; 20 subsequent filings captured
- model_uncertainty: medium (51.4/100) — 1 material forecast departures from history/peers; 3 high-severity adversarial challenges; adversarial verdict: insufficient_evidence; inadequate peer sample
- company_business_risk: high (42.1/100) — advanced red-flag causes: capital_discipline (penalty 5, capped at 40); business risk capped at 42 because only 17% of risk categories were assessed
- Dominant uncertainty inputs: input=wacc_plus_1pp; value_change_per_share=-2.2446; input=ebit_margin_plus_1pp; value_change_per_share=1.5007; input=revenue_growth_plus_1pp; value_change_per_share=0.6094; input=capex_minus_1pct_revenue; value_change_per_share=0.6053; input=terminal_growth_plus_50bp; value_change_per_share=0.0501
- Attractiveness note: Valuation upside/downside vs price is reported separately and is not the same as confidence, business risk or data quality.
- Uncertainty interval note: Valuation range combines scenarios, method outputs, claim-bound adjustments and explicit AI/economic challenges; intervals widen rather than average incompatible theses.
- Evidence coverage: 69 records; kinds filing_excerpt=18; filing_fact=2; fred_series=4; market_profile_observation=1; peer_financial_metric=5; sec_company_fact=17; sec_company_fact_history=3; shared_condition=18; unique source URLs 9; sources/providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived) (+2 more).

## Research capability and eligibility statuses
- research_available: **True**
- financially_reconciled: **False**
- valuation_available: **True**
- conditional_valuation: **True**
- eligible_for_portfolio_risk_analysis: **False**
- eligible_for_valuation_driven_allocation: **False**
- manual_review_required: **True**
- Flags: redflag_manual_review_required; point_estimate_refused_unbounded_claims; conditional_claim_bridge; newer_interim_filing_missing_from_anchor; adversarial_high_challenges:3; inadequate_peer_sample; low_financial_data_quality
- Basis: required_actuals_present=True; interim_available=False; interim_gap_with_newer_filing=True; annual_reconciliation_warnings=0; adequate_peer_basket=False; model_uncertainty=medium; financial_data_quality=low; company_business_risk=high

## Conditions that would invalidate the thesis
- Sustained evidence that pricing and productivity cannot offset wage and fuel inflation, preventing the assumed margin recovery.
- A reconciled revenue and working-capital forecast that cannot support the assumed operating cash generation.
- Verified investment, depreciation or lease cash requirements materially above those embedded in the model.
- Assumption uncertainty requiring reset if evidence contradicts (ebit_margin): widen range
- Assumption uncertainty requiring reset if evidence contradicts (cash_tax_rate): lower confidence
- Assumption uncertainty requiring reset if evidence contradicts (dep_amort_pct_revenue): obtain evidence
- Evidence contradicting material assumption departures (ebit_margin) would require assumption reset.
- Discovery of material unrecorded claims (short_term_investments; preferred_stock) above bounded assumptions would lower equity value.

## Information still worth acquiring
- Remaining research questions: 5 (decision blockers first):
  - Quantify material economic dependencies and their transmission to statements and valuation.; reason: deferred_no_route; suggested next source/route: dependency_acquisition; decision_blocker=True; stage dependencies; evidence: RES_SEC_RTO_20F_2026-03-25_2_64e6ac1b, RES_SEC_RTO_20F_2026-03-25_1_6f49d305, RES_SEC_RTO_20F_2026-03-25_0_a7942b61.
  - Acquire forward quantitative management guidance and reconcile it with the forecast.; reason: source_unavailable; suggested next source/route: sec_earnings_release: SEC 8-K Item 2.02 / 6-K exhibit acquisition (acquire_guidance_evidence); decision_blocker=True; stage guidance; evidence: none.
  - Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP.; reason: known_disclosure_limitation; suggested next source/route: segment_extraction: re-run segment/geography extraction over refreshed SEC evidence; decision_blocker=True; stage segments; evidence: none.
  - Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.; reason: action_cap; suggested next source/route: news_verification: verify discovery leads via accessible primary evidence; decision_blocker=False; stage news; evidence: none.
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.; reason: attempt_failed; suggested next source/route: operating_driver_extraction: re-run extraction over refreshed evidence/KPI observations; decision_blocker=False; stage operating_drivers; evidence: FACT_RTO_OPERATING_INCOME, RES_SEC_RTO_20F_2026-03-25_0_a7942b61, FACT_RTO_REVENUE, RES_SEC_RTO_20F_2026-03-25_1_84422e65 (+2 more).
- Unresolved material decision blockers: Quantify material economic dependencies and their transmission to statements and valuation.; Acquire forward quantitative management guidance and reconcile it with the forecast.; Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP..
- Material agenda: Quantify material economic dependencies and their transmission to statements and valuation. (attempted 1); Acquire and assess tariff, export-control, sanctions and regulatory exposure by jurisdiction. (attempted 0); Acquire forward quantitative management guidance and reconcile it with the forecast. (attempted 1); Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets. (attempted 0).
- Attempted acquisitions: 4 recorded; latest shown:
  - Acquire forward quantitative management guidance and reconcile it with the forecast.: route guidance_evidence_search, outcome failed, new evidence 0, refusal source_unavailable:no_guidance_evidence_acquired.
  - Quantify material economic dependencies and their transmission to statements and valuation.: route dependency_acquisition, outcome failed, new evidence 0, refusal dependency acquisition deferred: no additional AI rounds; remaining budget {'remaining_actions': 3, 'remaining_http_requests': 4, 'remaining….
  - Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP.: route segment_evidence_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.: route operating_driver_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
- Research-loop stopping reasons: source_unavailable; known_disclosure_limitation; action_cap.
- Research budget used: actions=4, http_requests=8, document_bytes=0, cost_eur=0.0; reported overrun: http_requests=0; document_bytes=0; cost_eur=0.00.
- Research-loop policy caps: objectives=decision_blockers; peers; news; max_actions=4; max_http_requests=12; max_document_bytes=32000000; max_ai_cost_eur=0.7500; max_actions_per_gap=1.

## Evidence, provenance, interventions and limitations
- Evidence register: 69 records; kinds filing_excerpt=18; filing_fact=2; fred_series=4; market_profile_observation=1; peer_financial_metric=5; sec_company_fact=17; sec_company_fact_history=3; shared_condition=18; shared_condition_event=1; unique source URLs 9; providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived); SEC EDGAR inline XBRL; SEC companyfacts + FMP profile.
- Source URLs sample: fixtures/real/conditions; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DCOILBRENTEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=20…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DEXUSEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DGS10&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12-2…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DTWEXBGS&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-1…; https://data.sec.gov/api/xbrl/companyfacts/CIK0000930157.json; https://data.sec.gov/submissions/CIK0000930157.json; https://query1.finance.yahoo.com/v8/finance/chart/RTO?period1=1795996799&period2=1797811199&interval=1d&events=div%2Csplit (+1 more)
- Interventions/fallbacks: market_cap_fallback: provider profile market cap unavailable; computed from listing price and SEC shares/ADS ratio; horizon_from_business_economics:5y (independent of research depth); beta_estimation:reliability-weighted beta: 85% raw beta 0.9638 + 15% peer_median_5y 0.8834; company beta reliability=high, correlation=0.42922117083316363, observations=59; inline_xbrl_evidence:2 records; segmentation_deconsolidated:multi_business_without_sourced_segment_revenue; adversarial_high_severity_challenges:3
- Limitations:
  - interim_quarterly_numeric_unavailable_qualitative_filings_used
  - unbounded_claim:short_term_investments
  - Country risk premium exposure uses domicile as a single-country fallback unless stated otherwise; production revenue/asset geography mapping is not yet automated.
  - AI forecast assumptions are structurally and economically validated but remain analyst-reviewable estimates; adversarial challenges and stability dispersion widen uncertainty rather than guarantee correctness.
  - Generic pipeline currently supports operating companies with positive historical operating income; bank/REIT/insurer/negative-margin turnarounds are explicitly refused pending specialized assumption acquisition.
  - External analyst targets are consensus context only and are not used to change internal assumptions.
- Cache: cold_empty (pre-existing 0, created files 286); HTTP totals requests=184; external_calls=144; retries=2; cache_hits=42; fresh_cache_hits=42; stale_cache_hits=0; AI usage calls=12; input_tokens=69244; output_tokens=15653; estimated_cost_usd=0.1475; estimated_cost_eur=0.1378.


## Run errors
None
