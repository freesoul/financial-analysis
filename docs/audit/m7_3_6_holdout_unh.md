# Investment Research Report — UNITEDHEALTH GROUP INC (UNH)

**As of:** 2026-12-20T00:00:00Z | **Price:** 347.28 USD | **Valuation currency:** USD | **Base intrinsic value:** n/a | **Upside/(downside):** n/a | **Confidence:** medium
**Point-in-time observation:** market snapshot 2026-12-25T11:25:02.568257Z (quote_retrieved_after_requested_cutoff); requested cutoff 2026-12-20T00:00:00Z
**Research depth:** quick | **Horizon:** 6 years | **Frozen fingerprint:** `540d2862638d8f04ac018dcca33c7ca329ef5ce3cf3789c5017da8affebf2dc0`
**Analysis status:** Partial — specialized_archetype_inputs_missing:bank archetype requires common equity and an explicit ROE path; refusing generic DCF fallback | **Financial freshness:** current_within_anchor (anchor 2026-09-30) | **Red-flag coverage:** 34.3%

## Executive investment thesis — executive conclusion
**Point estimate refused:** specialized_archetype_inputs_missing:bank archetype requires common equity and an explicit ROE path; refusing generic DCF fallback; conditional analytic value n/a is withheld from publication pending bounded data.
- UnitedHealthcare combines employer and individual, Medicare and retirement, and community and state businesses; they share provider networks and technology infrastructure. _(evidence: RES_SEC_UNH_10K_2026-03-02_2_82b9077d)_
- Management identifies people served by UnitedHealthcare and Optum Health, and Optum Rx adjusted scripts, as key drivers of revenue, earnings and cash flows. _(evidence: RES_SEC_UNH_10Q_2026-11-03_0_56fefc6b)_
- UnitedHealthcare revenue was $258.6 billion in the first nine months of 2026, approximately flat year over year. _(evidence: RES_SEC_UNH_10Q_2026-11-03_2_c97ea4f7)_
- Third-quarter 2026 revenue fell as fewer people were served across several insurance offerings and Optum Health value-based arrangements, partly offset by UnitedHealthcare pricing trends. _(evidence: RES_SEC_UNH_10Q_2026-11-03_1_eea4e1bf)_

### Strongest counter-thesis
No adversarial counter-thesis returned; review material challenges, red flags and scenario limitations below as the counter-case.

## Current financial position — financial statement analysis
- SEC anchor period: 2025-12-31 (`ttm_income_from_sec_10q_bridge`); reporting currency USD; valuation currency USD.
- Revenue 449,662.0; operating income 23,924.0; net income 15,918.0; operating cash flow 26,195.0; capex 3,622.0; total debt 72,320.0; cash & investments 28,121.0; equity 100,090.0.
- Margins/ratios: operating margin n/a; net margin 3.5%; FCF margin n/a; capex/revenue 0.8%; debt/assets 23.4%.
- Interim/TTM reconciliation: available=True, latest quarter=2026-09-30, TTM revenue=449,662.0, TTM operating income=23,924.0, TTM supersedes annual=True; subsequent filings captured=17.
- FX translation: None 1.0 (same_currency, observation None); ADS/listing ratio estimate 1.0 (fallback_one_no_market_cross_check).
- Claim bridge: base assumes unresolved items zero, marked conditional; bounded equity range -0.25-0.00 per share (claim upper bound 227.0 USD_m; omitted-asset bound 0.0).
- Unresolved/bounded claim items: lease_claim. Method: Unresolved optional/senior claims assumed zero in reported analytic point value; bounded range deducts stale/peer-derived upper bound from equity and adds bounded omitted investment assets; unbounded items trigger refusal.
  - lease_claim (claim): bound 227.0 — peer 75th-percentile lease_claim ratio 0.04% of revenue x company revenue x 1.25 conservatism; peer count 6

## Business model and economic engine
- Classification: **unclassified business model (insufficient evidence)**; canonical archetype: bank; business tags: none.
- Classification confidence: 0.60; secondary archetypes: none; ambiguity: status=material_conflict; competing_archetypes=bank; operating company.
- Descriptive business fields: description: SEC SIC 6324: Hospital & Medical Service Plans; sector: Health care; industry: Health insurance and health services; summary: UnitedHealthcare combines employer and individual, Medicare and retirement, and community and state businesses; they share provider networks and technology infrastructure. Management identifies people served by UnitedHea….
- UnitedHealthcare combines employer and individual, Medicare and retirement, and community and state businesses; they share provider networks and technology infrastructure. _(evidence: RES_SEC_UNH_10K_2026-03-02_2_82b9077d)_
- Management identifies people served by UnitedHealthcare and Optum Health, and Optum Rx adjusted scripts, as key drivers of revenue, earnings and cash flows. _(evidence: RES_SEC_UNH_10Q_2026-11-03_0_56fefc6b)_
- UnitedHealthcare revenue was $258.6 billion in the first nine months of 2026, approximately flat year over year. _(evidence: RES_SEC_UNH_10Q_2026-11-03_2_c97ea4f7)_
- Third-quarter 2026 revenue fell as fewer people were served across several insurance offerings and Optum Health value-based arrangements, partly offset by UnitedHealthcare pricing trends. _(evidence: RES_SEC_UNH_10Q_2026-11-03_1_eea4e1bf)_
- Revenue streams / segments named in sourced evidence: Unitedhealthcare; Optumhealth; Optuminsight; Optumrx; Unitedhealthcare (77.3% share); Optumhealth (8.3% share); Optuminsight (1.4% share); Optumrx (13.0% share).

## Segment economics
- Segmentation approach: **consolidated** (reason: insufficient_segment_evidence); multi-business hints exist but sourced segment revenue/EBITDA are insufficient, so valuation stays consolidated — a disclosed limitation, not proof of a single business.
- Segment parts: none recorded in the segmentation decision (no SOTP parts).
- Segment-to-consolidated reconciliation: unavailable in the segmentation decision.
- Segmentation limitation: fewer than two segments have a sourced revenue/EBITDA driver; using a consolidated methodology and disclosing the limitation
- Segment financials — Unitedhealthcare: revenue 342,730.0; evidence: none.
- Segment financials — Optumhealth: revenue 36,869.0; evidence: none.
- Segment financials — Optuminsight: revenue 6,369.0; evidence: none.
- Segment financials — Optumrx: revenue 57,679.0; evidence: none.

## Geographic exposure
- No structured geographic revenue/asset split disclosed in the result: headquarters/domicile is not treated as a geography split, and an unknown jurisdiction share is not zero.
- Revenue geography is explicitly unknown in the structured assessment; revenue-weighted exposure is refused, not zero.

## Accounting quality
- Bridge: archetype general (canonical bank); disposition: **no industry-specific adjustment required** on available evidence (general bridge); applies_to_forecast=False.
- FCFF verification: status not_applicable; year-1 FCFF delta n/am, total FCFF delta n/am; note: bridge does not adjust forecast cash flows.
- Limitation: none recorded beyond the disposition above; 'no adjustment required' is distinguished from 'unavailable' by the limitation field (present = unavailable/refused, absent with a general/zero-investment bridge = no adjustment required).
- Accounting-related red-flag findings:
- **ACC_ACCRUALS** [clear/none]: Cash-flow accrual ratio (NI-CFO)/TA = -0.025 (max 0.100). (confidence medium; materiality immaterial)
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 1.63 (min 0.85). (confidence medium; materiality immaterial)
- **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)

## Operating KPIs and historical evolution
- Extraction: available=True; driver_count=3; discovered kinds: capex; revenue; rpo; counts: financial_observations=1; operating_kpis=3; drivers=3; economic_drivers=2; reconciled_identities=0; quantified_dependencies=0.
- Drivers (ordered by KPI, then period, so historical evolution is visible; validated ≠ partial/refused):
- **capex** (capex): 3,622.00 millions USD; period 2025-12-31 (annual); basis period; segment company/unstated; status **partial**; evidence: FACT_UNH_CAPEX. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **revenue** (revenue): 449,662.00 millions USD; period 2025-12-31 (annual); basis period; segment company/unstated; status **partial**; evidence: FACT_UNH_REVENUE. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **rpo** (remaining performance obligations): 11,700.00 millions USD; period 2025-12-31; basis period; segment company/unstated; status **partial**; evidence: XBRL_UNH_RPO_US_GAAP_REVENUEREMAININGPERFORMANCEOBLIGATION_NONE_2025_0346D9DC. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **rpo** (remaining performance obligations): 10,200.00 millions USD; period 2026-09-30; basis period; segment company/unstated; status **partial**; evidence: XBRL_UNH_RPO_US_GAAP_REVENUEREMAININGPERFORMANCEOBLIGATION_NONE_2026_DDAF4D6A. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- Two-factor volumexprice pairs: none recorded (no reconciled pair is asserted).
- Driver coverage: multi_segment=True, complete=False, coverage_fraction=0.0%, scope=segment; segments: segment=Unitedhealthcare; revenue=342,730.00; has_validated_pair=False; segment=Optumhealth; revenue=36,869.00; has_validated_pair=False; segment=Optuminsight; revenue=6,369.00; has_validated_pair=False; segment=Optumrx; revenue=57,679.00; has_validated_pair=False.
- Operating-driver limitations: no two-factor pair reconciles to reported segment revenue within the 5% tolerance; multi-segment revenue coverage is incomplete (0.0%); a company-level quantitative driver path is refused; some parsed drivers are partial (period/basis/scale not explicit or one-sided); they are captured as operating signals but excluded from two-factor reconciliation (+1 more).

## Management quality and governance
- Management quality (guidance track-record based, where recorded): **unknown**. Unknown is not healthy or positive; it means execution/governance quality could not be inferred from the available like-for-like evidence.
- Basis: unknown: no quantitative management guidance evidence is available at the cutoff; execution quality cannot be observed from absent evidence (this is not a negative assessment)
- Guidance track record behind the verdict: evaluated=0, hits=0, misses=0, hit_rate=n/a.
- Operating cash flow was $25,087 million for the nine months ended September 2026, versus $18,589 million a year earlier. Accounts receivable contributed $2,560 million versus $65 million; medical costs payable reduced cash flow by $49 million versus a $6,178 million contribution. _(evidence: RES_SEC_UNH_10Q_2026-11-03_0_325742e3)_
- Third-quarter 2026 UnitedHealthcare revenue declined 1% year over year. Consolidated revenue declined as fewer people were served in several offerings, partly offset by pricing trends. _(evidence: RES_SEC_UNH_10Q_2026-11-03_1_eea4e1bf, RES_SEC_UNH_10Q_2026-11-03_2_c97ea4f7)_
- In 2025, revenue growth was accompanied by higher medical costs, including elevated medical cost trends and Medicare Part D impacts. _(evidence: RES_SEC_UNH_10K_2026-03-02_2_ad7a09f6)_
- Management guidance is unknown from the supplied evidence.
- Governance/management red-flag findings:
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **GOV_BOARD_INDEPENDENCE** [unknown/none]: Board-independence data unavailable. (confidence medium; materiality unknown)
- **GOV_COMPENSATION** [unknown/none]: Compensation vs shareholder-outcome data unavailable. (confidence medium; materiality unknown)
- **GOV_EXEC_TURNOVER** [unknown/none]: Executive-turnover coverage unavailable. (confidence medium; materiality unknown)
- **GOV_INSIDER_TXN** [unknown/none]: Insider-transaction coverage unavailable. (confidence medium; materiality unknown)
- Governance/guidance evidence IDs: RES_SEC_UNH_10K_2026-03-02_1_9a50be28

## Management guidance history and credibility
- Guidance/outlook evidence records: 0; IDs: none; commitments recorded: 0.
- No structured quantitative guidance commitments recorded; no guidance anchor or accuracy score is asserted (and credibility is not zero).
- Credibility: withheld; evaluation counts: evaluated=0, hits=0, misses=0, hit_rate=n/a, directionally_correct=0. Credibility is withheld (not zero) until enough like-for-like realised commitments have been evaluated.
- Guidance vs internal model: agree=0, differ=0, incomparable=0, total=0, material_differences=0, unresolved_differences=0 (guidance never overrides the model).
- Guidance limitations: no explicit quantitative guidance parsed from available disclosures; no explicit quantitative management guidance parsed; no guidance assumption anchor or accuracy score is available; guidance credibility withheld: 0 evaluated commitment(s) (of 0 eligible), fewer than 3 commitments with like-for-like realised actuals were evaluated.

## Competitive positioning and Peer comparisons
- Discovery method: SEC EDGAR SIC Atom inactive/active filer listing + SEC company_tickers CIK mapping + FMP profile business/industry/size similarity; no valuation multiples used for selection (selection does not use observed valuation multiples as economic evidence).
- Candidates considered: 9
- UnitedHealthcare combines Employer & Individual, Medicare & Retirement, and Community & State businesses that share a contracted provider network and other infrastructure. _(evidence: RES_SEC_UNH_10K_2026-03-02_2_82b9077d)_
- Optum is an information- and technology-enabled health services business. In 2026, Optum Financial moved from Optum Health to Optum Insight; prior-period segment information was recast. _(evidence: RES_SEC_UNH_10K_2026-03-02_0_8748201e, RES_SEC_UNH_10Q_2026-11-03_1_00b64f0e)_
- Management identifies people served by UnitedHealthcare and Optum Health, and Optum Rx adjusted scripts, as principal business drivers. _(evidence: RES_SEC_UNH_10Q_2026-11-03_0_56fefc6b)_
- UnitedHealthcare revenue was $258,612 million for the first nine months of 2026 versus $257,790 million a year earlier; third-quarter revenue fell 1%. _(evidence: RES_SEC_UNH_10Q_2026-11-03_2_c97ea4f7)_
- **business_similarity:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **size_matched:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **direct_operating_competitors:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **economic_analogues:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **valuation_comparables:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **cost_of_capital_comparables:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- Economic-similarity verdict counts: pass=0; fail=0; insufficient_evidence=6 (pass required for peer-multiple use; fail excluded from both multiple and beta use).
  - CI (Cigna Group): period 2025-12-31, US_GAAP, revenue 274,900.0 USD_m, op margin 3.3%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 0d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.8931); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - CNC (CENTENE CORP): period 2025-12-31, US_GAAP, revenue 174,581.0 USD_m, op margin -4.4%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 0d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.8183); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - ELV (Elevance Health, Inc.): period 2025-12-31, US_GAAP, revenue 199,125.0 USD_m, op margin 3.6%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 0d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.8231); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - HUM (HUMANA INC): period 2025-12-31, US_GAAP, revenue 129,664.0 USD_m, op margin 2.1%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 0d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.7300); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - MOH (MOLINA HEALTHCARE, INC.): period 2025-12-31, US_GAAP, revenue 45,426.0 USD_m, op margin 1.7%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 0d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.5022); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - OSCR (Oscar Health, Inc.): period 2025-12-31, US_GAAP, revenue 28.6 USD_m, op margin -1386.2%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 0d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.2077); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
- Sector and economic cycle context is detailed in the next section.

## Sector and economic cycle
- sector: Health care; macro: CPI YoY 0.04% (2026-11-01), core CPI YoY 0.03% (2026-11-01), unemployment 4.00% (2026-11-01); conditions source: production_live (ok_with_stale)
- No additional cyclical-position field recorded beyond the summary above.

## Macro dependencies, geopolitical and regulatory exposure, and material news
- Macro dependencies are quantified in the recursive dependency analysis below (shared factors, scenario contributions and isolated sensitivities); the summary here covers jurisdiction/rule exposure and news quality so those inputs are not duplicated.
### Geopolitical and regulatory exposure
- No sourced geopolitical/regulatory exposure recorded (a keyword mention alone is a lead, not an exposure; unknown jurisdiction share is refused, not zero).
- Geopolitical refusals: No explicit asset geography split was found; asset-weighted geopolitical exposure is refused, not zero.; Revenue geography is unknown; no revenue-weighted quantitative exposure is asserted, and unknown is not zero.; No explicit revenue geography split with a reporting period and stated denominator was found; revenue-weighted geopolitical exposure is refused, not zero..
- Monitoring triggers:
  - Asset geography not disclosed (company assets; source issuer filings and evidence corpus): next check — Next annual/interim filing geographic asset note or official company disclosure.
  - Revenue geography not disclosed (company revenue; source issuer filings and evidence corpus): next check — Next annual/interim filing geographic revenue note or official company disclosure.
- Narrative risk-evidence leads (leads only; not converted exposures without a dated rule + issuer link): RES_SEC_UNH_10K_2026-03-02_1_9a50be28: Some of our Optum businesses are also subject to regulations distinct from those faced by our insurance and HMO subsidia…; RES_SEC_UNH_10K_2026-03-02_0_e692ef3b: S. regulatory regimes, which vary by jurisdiction, encompass, among other matters, local and cross-border taxation, lice…; RES_SEC_UNH_10K_2026-03-02_0_9a7352cb: Disclosure Regarding Foreign Jurisdictions That Prevent Inspections 74 Part III Item 10. Directors, Executive Officers a….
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
  - scenario activated: 1 (quantitative scenario activated: 0)
  - affecting financial statements: 0
  - affecting valuation: 0
  - material inactive: 0
  - edges by blocked reason: direction_unknown=1; no_scenario_path_for_cause=2; qualitative_no_coefficient=1
  - planner rounds: 2
  - inactive counts as recorded: material_inactive_dependencies=0
- Stopping reasons: Stop after the bounded requests or earlier if material dependencies are sufficiently supported by existing and retrieved evidence.; Do not infer company-specific elasticities from…; none
- Shared-factor reuse: demand_for_risk_based_health_coverage.demand.united_states.standard.count.none.level.quarterly; pharmacy_prescription_demand.demand.global.standard.count.none.level.quarterly; us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily; usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (shared registry factors: 15; unique shared keys: 12; quantitative reuse: demand_for_risk_based_health_coverage.demand.united_states.standard.count.none.level.quarterly; pharmacy_prescription_demand.demand.global.standard.count.none.level.quarterly); compiled active quantitative affecting valuation: 0.
- **revenue** ← demand_for_risk_based_health_coverage.demand.united_states.standard.count.none.level.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Higher coverage demand can increase UnitedHealthcare enrollment and revenue, including associated pharmacy activity. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing Coverage-demand definition and baseline; Enrollment capture and churn; Incremental premium and service revenue by product; evidence: FACT_UNH_REVENUE, RES_SEC_UNH_10K_2026-03-02_2_82b9077d, RES_SEC_UNH_10Q_2026-11-03_1_eea4e1bf]
- **revenue** ← pharmacy_prescription_demand.demand.global.standard.count.none.level.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Holding coverage enrollment fixed, incremental prescription demand can increase Optum Rx script volume and revenue. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing Global factor definition and baseline; Adjusted-script conversion and company capture; Incremental revenue per script and prescription mix; evidence: FACT_UNH_REVENUE, RES_SEC_UNH_10Q_2026-11-03_2_94729654]
- **net_income** ← us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily via F_qualitative_only (unquantified/refused; direction 0/ambiguous): Rates affect debt-security valuations, but the supplied evidence does not establish the direction of the net-income effect of a Treasury-yield change. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions none; missing Investment and borrowing repricing profiles; Accounting treatment and rate sensitivity of investment income and interest expense; evidence: RES_SEC_UNH_10K_2026-03-02_2_30e6c8e1, FACT_UNH_NET_INCOME]
- **revenue** ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly via F_qualitative_only (unquantified/refused; direction -1/negative): Foreign-currency revenue could translate into different dollar revenue as exchange rates change, but the supplied excerpts do not establish a material foreign-currency revenue exposure. [compiled active True; activated True; statements False; valuation False; superseded by None; scenario contributions none; missing Revenue by functional currency; Translation and hedging policies; Mapping from currency exposures to the broad dollar index; evidence: RES_SEC_UNH_10K_2026-03-02_0_e692ef3b, FACT_UNH_REVENUE]
- Inactive / blocked dependencies, including material inactive dependencies (reasons and next evidence as recorded; activation is never faked):
  - **revenue** ← demand_for_risk_based_health_coverage.demand.united_states.standard.count.none.level.quarterly: inactive reasons: none recorded; blocked reason: no_scenario_path_for_cause (no shared-scenario factor path exists for this cause (or its originating cause); combined scenarios therefore never shock it; no scenario path for cause); next evidence: add an explicit shared-scenario factor path (with evidence) for this cause, or keep it as an isolated reference-move sensitivity only; quantified=True, compiled_active=True, activated=False; missing: Coverage-demand definition and baseline; Enrollment capture and churn; Incremental premium and service revenue by product.
  - **revenue** ← pharmacy_prescription_demand.demand.global.standard.count.none.level.quarterly: inactive reasons: none recorded; blocked reason: no_scenario_path_for_cause (no shared-scenario factor path exists for this cause (or its originating cause); combined scenarios therefore never shock it; no scenario path for cause); next evidence: add an explicit shared-scenario factor path (with evidence) for this cause, or keep it as an isolated reference-move sensitivity only; quantified=True, compiled_active=True, activated=False; missing: Global factor definition and baseline; Adjusted-script conversion and company capture; Incremental revenue per script and prescription mix.
  - **net_income** ← us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily: inactive reasons: none recorded; blocked reason: direction_unknown (no coefficient and direction is unknown/ambiguous; neither magnitude nor sign may be inferred; direction unknown); next evidence: resolve the transmission direction from mechanism/evidence; no numerical sign may be inferred while direction is unknown; quantified=False, compiled_active=True, activated=False; missing: Investment and borrowing repricing profiles; Accounting treatment and rate sensitivity of investment income and interest expense.
  - **revenue** ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly: inactive reasons: none recorded; blocked reason: qualitative_no_coefficient (edge is qualitative/refused: no evidence-backed coefficient, so no numeric delta can be transmitted; qualitative no coefficient); next evidence: obtain a disclosed, derived or empirical coefficient (method A-D) or an explicitly labelled method-E assumption range; quantified=False, compiled_active=True, activated=True; missing: Revenue by functional currency; Translation and hedging policies; Mapping from currency exposures to the broad dollar index.
- Unquantified/qualitative dependencies:
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_INFLATION_SHOCK): Foreign-currency revenue could translate into different dollar revenue as exchange rates change, but the supplied excerpts do not establish a material foreign-currency revenue expo…
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_INFLATION_SHOCK): Foreign-currency revenue could translate into different dollar revenue as exchange rates change, but the supplied excerpts do not establish a material foreign-currency revenue expo…
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_INFLATION_SHOCK): Foreign-currency revenue could translate into different dollar revenue as exchange rates change, but the supplied excerpts do not establish a material foreign-currency revenue expo…
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_INFLATION_SHOCK): Foreign-currency revenue could translate into different dollar revenue as exchange rates change, but the supplied excerpts do not establish a material foreign-currency revenue expo…
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_CONTRACTION): Foreign-currency revenue could translate into different dollar revenue as exchange rates change, but the supplied excerpts do not establish a material foreign-currency revenue expo…
- Isolated single-factor dependency sensitivities: none recorded.
- Combined shared-scenario dependency valuation effects: none recorded separately from the scenario section below.

## Cost of capital and terminal reliability
- Beta: selected 0.5131 (company input 0.5131; raw company beta 0.4307; source Yahoo Finance monthly adjusted close vs SPY; window monthly_5y; observations 59; correlation 0.190; reliability low).
- Beta selection: reliability-weighted shrinkage: 35% raw beta 0.4307 + 65% peer_median_5y 0.5575; company beta reliability=low, correlation=0.19044420776882115, observations=59; uncertainty range: low=0.1862; base=0.5131; high=2.2870; basis=min/max across available monthly company windows and peer 5y betas; includes raw negative/noisy observations if present and is not clamped.
- WACC 7.0%; COE 7.4%; country CRP 0.2% (domicile-based country exposure (FMP profile country), not revenue-weighted; peer beta set from discovered peer profiles).
- Reliability: central_estimate_allowed_with_reliability_checks; WACC-terminal growth spread 4.0%; terminal share 0.0%; WACC +1pp value change n/a; g +0.5pp value change n/a; refusal reasons none.

## Forecast assumptions
- **capex_pct_revenue**: 0.8%, 0.8%, 0.8%, 0.8%, 0.8%, 0.8%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **cash_tax_rate**: 15.5%, 15.5%, 15.5%, 15.5%, 15.5%, 15.5%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **dep_amort_pct_revenue**: 0.9%, 0.9%, 0.9%, 0.9%, 0.9%, 0.9%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **ebit_margin**: 4.2%, 4.2%, 4.2%, 4.2%, 4.2%, 4.2%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **nwc_pct_incremental_revenue**: 2.0%, 2.0%, 2.0%, 2.0%, 2.0%, 2.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **revenue_growth**: 11.8%, 10.1%, 8.3%, 6.5%, 4.8%, 3.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **sbc_pct_revenue**: 0.2%, 0.2%, 0.2%, 0.2%, 0.2%, 0.2%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **share_dilution_pct**: 0.0%, 0.0%, 0.0%, 0.0%, 0.0%, 0.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- Historical anchors for deviation checks: revenue CAGR 11.8%, operating margin average 6.2%, capex/revenue median 0.8%.
- Material departures from historical anchors: none recorded in economic validation.
- Terminal assumptions: terminal growth 3.0%, terminal ROIC 13.6%, terminal margin 4.2%; terminal value share n/a.

## Scenario and sensitivity analysis
- Scenario forecasts unavailable in the result; scenario and sensitivity analysis therefore rests on the isolated/combined dependency sensitivities above and the valuation sensitivities below.
- Scenario interpretation: shared macro scenarios are factor-direction scenarios with consistent factor realizations across companies; their company-level economic outcome depends on company exposures and may invert relative to the macro label (for example, an airline can benefit from lower oil prices in a global contraction). They are not mechanically reordered and are distinct from isolated single-factor sensitivities in the dependency section.

## Independent valuation ranges and methods
- Scenario/method range: low n/a, base n/a, high n/a; basis: min/max of scenario values, applicable method outputs and claim-bound equity range; not a probability-weighted confidence interval.
- Claim-bound endpoints (included in combined range): -0.25 to 0.00.
- Valuation methods: none recorded; the base value above (where published) is the only internal estimate in this result.

## Market-implied expectations and reverse valuation (reverse DCF)
- Internal valuation was frozen before external retrieval (frozen_before_external as recorded: True; freeze at 2026-12-25T11:28:23.014166Z; fingerprint `540d2862638d8f04ac018dcca33c7ca329ef5ce3cf3789c5017da8affebf2dc0`); reverse DCF uses the observed market price only as a target after that freeze and never feeds back into internal assumptions.
- Reverse DCF / market-implied expectations unavailable in the result; no implied growth, margin or WACC is asserted.

## External analyst comparison — external cross-checks
- Frozen before external retrieval: True (freeze at 2026-12-25T11:28:23.014166Z); fingerprint `540d2862638d8f04ac018dcca33c7ca329ef5ce3cf3789c5017da8affebf2dc0`.
- External target consensus n/a; internal vs external n/a; external grades consensus none.
- External-data warnings: FMP plan quota/access unavailable during this run; FMP analyst targets/grades/estimates were skipped and not fabricated; FMP price-target unavailable: ProviderError: skip_fmp requested; FMP grades unavailable: ProviderError: skip_fmp requested; FMP analyst estimates unavailable: ProviderError: skip_fmp requested.
- Use: external targets/grades are cross-check context only; they were retrieved after the internal freeze and never fitted back into internal assumptions or values.

## Economic validation, financial and management red flags
- Economic validation: material departures 0; revisions 0; peer medians (revenue_cagr: none; operating_margin: none; capex_pct_revenue: none); guidance evidence 1, capacity evidence 61, pricing 9, competitive 1.
- Forecast checks: 1 checks (implied_incremental_roic); macro/sector checks: 1 checks (shared_conditions_used)
- 7.2E red-flag coverage: overall **partially_assessed** (assessed 34.3%; 35 applicable rules; counts fully_assessed=11; partially_assessed=1; insufficient_evidence=5; unassessed=18; not_applicable=23).
- Authoritative 7.2E findings by cause (financial-data-quality, business-durability, management/governance, model-uncertainty), with severity/confidence/materiality:
  - **reported_earnings_reliability**: findings 13, actionable 1, max severity medium/low; representative ACC_MARGINS: Worst year-over-year margin decline = -3.8% (max allowed decline 3.0%).
  - **business_durability**: findings 8, actionable 0, max severity low/unknown; representative BUS_INDUSTRY_TEMPLATE: No industry template applied for bank industry; diagnostic proposal emitted.
  - **capital_discipline**: findings 6, actionable 0, max severity none/immaterial; representative CAP_DEBT_BUYBACK: Buybacks not primarily debt-funded.
  - **management_and_governance**: findings 8, actionable 0, max severity none/unknown; representative GOV_BOARD_INDEPENDENCE: Board-independence data unavailable.
- Most severe individual findings:
  **ACC_MARGINS** [warning/medium]: Worst year-over-year margin decline = -3.8% (max allowed decline 3.0%). (confidence medium; materiality low)
  **BUS_INDUSTRY_TEMPLATE** [informational/low]: No industry template applied for bank industry; diagnostic proposal emitted. (confidence low; materiality unknown)
  **ACC_ACCRUALS** [clear/none]: Cash-flow accrual ratio (NI-CFO)/TA = -0.025 (max 0.100). (confidence medium; materiality immaterial)
  **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
  **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 1.63 (min 0.85). (confidence medium; materiality immaterial)
  **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)
- Third-quarter 2026 revenue declined amid fewer people served in several insurance and Optum Health offerings; UnitedHealthcare revenue fell 1% year over year. [E10, E13] _(evidence: RES_SEC_UNH_10Q_2026-11-03_1_eea4e1bf, RES_SEC_UNH_10Q_2026-11-03_2_c97ea4f7)_
- 2025 medical costs increased partly because of Medicare Part D changes, elevated medical cost trends and changes in the population served. [E17] _(evidence: RES_SEC_UNH_10K_2026-03-02_2_ad7a09f6)_
- Nine-month 2026 operating cash flow was $25,087 million versus $18,589 million a year earlier; the accounts-receivable contribution was $2,560 million versus $65 million. [E12] _(evidence: RES_SEC_UNH_10Q_2026-11-03_0_325742e3)_
- Government funding or eligibility changes could adversely affect results and cash flow. [E20] _(evidence: RES_SEC_UNH_10K_2026-03-02_1_be955bfe)_
- Supplementary legacy heuristic diagnostics (non-authoritative; superseded by 7.2E where both apply): cash_conversion=clear; leverage=clear; capex_intensity=clear; restructuring=flagged (+4 more)

## Confidence, uncertainty and evidence coverage
- Overall confidence: **medium** (70.1/100).
- financial_data_quality: medium (55.0/100) — valuation uses TTM income with annual cash-flow ratios; 1 unresolved claim/bridge items bounded/assumed; ADS ratio estimate low confidence; 17 subsequent filings captured
- model_uncertainty: low (90.0/100) — inadequate peer sample
- company_business_risk: medium (59.3/100) — advanced red-flag causes: reported_earnings_reliability (penalty 5, capped at 40); business risk capped at 59 because only 34% of risk categories were assessed
- Dominant uncertainty inputs: none
- Attractiveness note: Valuation upside/downside vs price is reported separately and is not the same as confidence, business risk or data quality.
- Uncertainty interval note: Valuation range combines scenarios, method outputs, claim-bound adjustments and explicit AI/economic challenges; intervals widen rather than average incompatible theses.
- Evidence coverage: 152 records; kinds filing_excerpt=21; filing_fact=80; fred_series=4; market_profile_observation=1; peer_financial_metric=6; sec_company_fact=19; sec_company_fact_history=2; shared_condition=18; unique source URLs 11; sources/providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived) (+2 more).

## Research capability and eligibility statuses
- research_available: **True**
- financially_reconciled: **True**
- valuation_available: **False**
- conditional_valuation: **True**
- eligible_for_portfolio_risk_analysis: **False**
- eligible_for_valuation_driven_allocation: **False**
- manual_review_required: **True**
- Flags: redflag_manual_review_required; conditional_claim_bridge; inadequate_peer_sample
- Basis: required_actuals_present=True; interim_available=True; interim_source=SEC companyfacts 10-Q bridge; interim_gap_with_newer_filing=False; annual_reconciliation_warnings=0; adequate_peer_basket=False; model_uncertainty=low; financial_data_quality=medium

## Conditions that would invalidate the thesis
- Discovery of material unrecorded claims (lease_claim) above bounded assumptions would lower equity value.

## Information still worth acquiring
- Remaining research questions: 6 (decision blockers first):
  - Resolve competing business archetypes (bank/operating company) and re-run valuation-method selection.; reason: attempt_failed; suggested next source/route: classification_evidence_search; decision_blocker=True; stage classification; evidence: none.
  - Quantify material economic dependencies and their transmission to statements and valuation.; reason: deferred_no_route; suggested next source/route: dependency_acquisition; decision_blocker=True; stage dependencies; evidence: RES_SEC_UNH_10K_2026-03-02_2_30e6c8e1, FACT_UNH_NET_INCOME, RES_SEC_UNH_10K_2026-03-02_0_e692ef3b, FACT_UNH_REVENUE.
  - Acquire forward quantitative management guidance and reconcile it with the forecast.; reason: source_unavailable; suggested next source/route: sec_earnings_release: SEC 8-K Item 2.02 / 6-K exhibit acquisition (acquire_guidance_evidence); decision_blocker=True; stage guidance; evidence: none.
  - Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP.; reason: known_disclosure_limitation; suggested next source/route: segment_extraction: re-run segment/geography extraction over refreshed SEC evidence; decision_blocker=True; stage segments; evidence: none.
  - Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.; reason: action_cap; suggested next source/route: news_verification: verify discovery leads via accessible primary evidence; decision_blocker=False; stage news; evidence: none.
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.; reason: action_cap; suggested next source/route: operating_driver_extraction: re-run extraction over refreshed evidence/KPI observations; decision_blocker=False; stage operating_drivers; evidence: FACT_UNH_REVENUE, RES_SEC_UNH_10K_2026-03-02_2_82b9077d, RES_SEC_UNH_10Q_2026-11-03_1_eea4e1bf, RES_SEC_UNH_10Q_2026-11-03_2_94729654 (+3 more).
- Unresolved material decision blockers: Resolve competing business archetypes (bank/operating company) and re-run valuation-method selection.; Quantify material economic dependencies and their transmission to statements and valuation.; Acquire forward quantitative management guidance and reconcile it with the forecast.; Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP..
- Material agenda: Resolve competing business archetypes (bank/operating company) and re-run valuation-method selection. (attempted 1); Quantify material economic dependencies and their transmission to statements and valuation. (attempted 1); Acquire and assess tariff, export-control, sanctions and regulatory exposure by jurisdiction. (attempted 0); Acquire forward quantitative management guidance and reconcile it with the forecast. (attempted 1).
- Attempted acquisitions: 4 recorded; latest shown:
  - Resolve competing business archetypes (bank/operating company) and re-run valuation-method selection.: route classification_evidence_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
  - Acquire forward quantitative management guidance and reconcile it with the forecast.: route guidance_evidence_search, outcome failed, new evidence 0, refusal source_unavailable:no_guidance_evidence_acquired.
  - Quantify material economic dependencies and their transmission to statements and valuation.: route dependency_acquisition, outcome failed, new evidence 0, refusal dependency acquisition deferred: no additional AI rounds; remaining budget {'remaining_actions': 2, 'remaining_http_requests': 4, 'remaining….
  - Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP.: route segment_evidence_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
- Research-loop stopping reasons: source_unavailable; known_disclosure_limitation; action_cap.
- Research budget used: actions=4, http_requests=8, document_bytes=0, cost_eur=0.0; reported overrun: http_requests=0; document_bytes=0; cost_eur=0.00.
- Research-loop policy caps: objectives=decision_blockers; peers; news; max_actions=4; max_http_requests=12; max_document_bytes=8000000; max_ai_cost_eur=0.7500; max_actions_per_gap=1.

## Evidence, provenance, interventions and limitations
- Evidence register: 152 records; kinds filing_excerpt=21; filing_fact=80; fred_series=4; market_profile_observation=1; peer_financial_metric=6; sec_company_fact=19; sec_company_fact_history=2; shared_condition=18; shared_condition_event=1; unique source URLs 11; providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived); SEC EDGAR inline XBRL; SEC companyfacts + FMP profile.
- Source URLs sample: fixtures/real/conditions; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DCOILBRENTEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=20…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DEXUSEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DGS10&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12-2…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DTWEXBGS&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-1…; https://data.sec.gov/api/xbrl/companyfacts/CIK0000731766.json; https://data.sec.gov/submissions/CIK0000731766.json; https://finnhub.io/api/v1/stock/recommendation?symbol=UNH&token=REDACTED (+3 more)
- Interventions/fallbacks: market_cap_fallback: provider profile market cap unavailable; computed from listing price and SEC shares/ADS ratio; horizon_from_business_economics:6y (independent of research depth); inline_xbrl_segments:4 segments; beta_estimation:reliability-weighted shrinkage: 35% raw beta 0.4307 + 65% peer_median_5y 0.5575; company beta reliability=low, correlation=0.19044420776882115, observations=59; inline_xbrl_evidence:80 records; classification_ambiguity:bank/operating company; segmentation_deconsolidated:multi_business_without_sourced_segment_revenue; specialized_routing:bank (+1 more)
- Limitations:
  - valuation_anchor_uses_ttm_income; cash-flow metrics carry explicit periods in metric_periods; annual-not-bridged:['capex']
  - Country risk premium exposure uses domicile as a single-country fallback unless stated otherwise; production revenue/asset geography mapping is not yet automated.
  - AI forecast assumptions are structurally and economically validated but remain analyst-reviewable estimates; adversarial challenges and stability dispersion widen uncertainty rather than guarantee correctness.
  - Generic pipeline currently supports operating companies with positive historical operating income; bank/REIT/insurer/negative-margin turnarounds are explicitly refused pending specialized assumption acquisition.
  - External analyst targets are consensus context only and are not used to change internal assumptions.
- Cache: cold_empty (pre-existing 0, created files 180); HTTP totals requests=125; external_calls=91; retries=2; cache_hits=36; fresh_cache_hits=36; stale_cache_hits=0; AI usage calls=10; input_tokens=66500; output_tokens=14124; estimated_cost_usd=0.1371; estimated_cost_eur=0.1281.

