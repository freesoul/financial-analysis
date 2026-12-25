# Investment Research Report — DEERE & CO (DE)

**As of:** 2026-12-20T00:00:00Z | **Price:** 622.73 USD | **Valuation currency:** USD | **Base intrinsic value:** n/a | **Upside/(downside):** n/a | **Confidence:** refused
**Point-in-time observation:** market snapshot 2026-12-25T11:25:03.012423Z (quote_retrieved_after_requested_cutoff); requested cutoff 2026-12-20T00:00:00Z
**Research depth:** quick | **Horizon:** 5 years | **Frozen fingerprint:** `a212c65b9db07a3fdff0554b3df62b2032817046b73505da92acbb2622104708`
**Analysis status:** Partial — total_debt is missing/unresolved; refusing an EV-to-equity bridge rather than defaulting to zero | **Financial freshness:** newer_earnings_release_not_fully_incorporated (anchor 2026-11-01) | **Red-flag coverage:** 20.0%

## Executive investment thesis — executive conclusion
**Point estimate refused:** unbounded_claim:short_term_investments; total_debt is missing/unresolved; refusing an EV-to-equity bridge rather than defaulting to zero; conditional analytic value n/a is withheld from publication pending bounded data.
- Deere reports Production & Precision Agriculture and Small Agriculture & Turf segments; their fourth-quarter 2026 sales were $4.018 billion and $2.703 billion, respectively. _(evidence: RES_8K_DE_2026-11-25_0_442be959, RES_8K_DE_2026-11-25_1_2a53eb91)_
- Financial Services finances receivables and leases. Its revenue, including intercompany revenue, was $4.501 billion in the first nine months of 2026. _(evidence: RES_SEC_DE_10Q_2026-08-27_2_6d13fa3c)_
- Worldwide net sales and revenues increased 4% to $47.704 billion for full-year 2026, but decreased 2% in the fourth quarter. _(evidence: EARN_0001104659-26-131741)_
- Fourth-quarter operating margins diverged: Production & Precision Agriculture fell to 10.1% from 12.7%, while Small Agriculture & Turf rose to 8.6% from 1.0%. _(evidence: RES_8K_DE_2026-11-25_0_442be959, RES_8K_DE_2026-11-25_1_2a53eb91)_

### Strongest counter-thesis
No adversarial counter-thesis returned; review material challenges, red flags and scenario limitations below as the counter-case.

## Current financial position — financial statement analysis
- SEC anchor period: 2026-11-01 (`latest_annual_sec`); reporting currency USD; valuation currency USD.
- Revenue 47,704.0; operating income 9,246.0; net income 4,860.0; operating cash flow 5,978.0; capex 1,144.0; total debt n/a; cash & investments 7,211.0; equity 28,248.0.
- Margins/ratios: operating margin n/a; net margin 10.2%; FCF margin 10.1%; capex/revenue 2.4%; debt/assets n/a.
- Interim/TTM reconciliation: available=False, latest quarter=None, TTM revenue=n/a, TTM operating income=n/a, TTM supersedes annual=None; subsequent filings captured=4.
- Alternative-source claim fills: operating_income=9,246.0 (derived: pretax_income + interest_expense (operating income tag missing in companyfacts))
- FX translation: None 1.0 (same_currency, observation None); ADS/listing ratio estimate 1.0 (fallback_one_no_market_cross_check).
- Claim bridge: base assumes unresolved items zero, marked conditional; bounded equity range -121.45-0.00 per share (claim upper bound 32,888.0 USD_m; omitted-asset bound 0.0).
- Unresolved/bounded claim items: preferred_stock; short_term_investments; total_debt. Method: Unresolved optional/senior claims assumed zero in reported analytic point value; bounded range deducts stale/peer-derived upper bound from equity and adds bounded omitted investment assets; unbounded items trigger refusal.
  - preferred_stock (claim): bound 0.0 — all 4 comparable peers that report preferred_stock report an explicit zero; peer-evidence zero bound
  - total_debt (claim): bound 32,888.0 — last stale observation (stale_metric:total_debt:2021-10-31) used as conservative bound; not treated as current verified value
  - short_term_investments (asset): bound n/a — no stale observation and no peer explicitly reports this item; unresolved (missing != zero)

## Business model and economic engine
- Classification: **industrial manufacturer**; canonical archetype: industrial_equipment; business tags: manufacturing.
- Classification confidence: 0.60; secondary archetypes: none; ambiguity: none.
- Descriptive business fields: description: SEC SIC 3523: Farm Machinery & Equipment; sector: Industrials; industry: Farm machinery and equipment; summary: Deere reports Production & Precision Agriculture and Small Agriculture & Turf segments; their fourth-quarter 2026 sales were $4.018 billion and $2.703 billion, respectively. Financial Services finances receivables and le….
- Deere reports Production & Precision Agriculture and Small Agriculture & Turf segments; their fourth-quarter 2026 sales were $4.018 billion and $2.703 billion, respectively. _(evidence: RES_8K_DE_2026-11-25_0_442be959, RES_8K_DE_2026-11-25_1_2a53eb91)_
- Financial Services finances receivables and leases. Its revenue, including intercompany revenue, was $4.501 billion in the first nine months of 2026. _(evidence: RES_SEC_DE_10Q_2026-08-27_2_6d13fa3c)_
- Worldwide net sales and revenues increased 4% to $47.704 billion for full-year 2026, but decreased 2% in the fourth quarter. _(evidence: EARN_0001104659-26-131741)_
- Fourth-quarter operating margins diverged: Production & Precision Agriculture fell to 10.1% from 12.7%, while Small Agriculture & Turf rose to 8.6% from 1.0%. _(evidence: RES_8K_DE_2026-11-25_0_442be959, RES_8K_DE_2026-11-25_1_2a53eb91)_
- Revenue streams / segments named in sourced evidence: Production And Precision Agriculture Segment; Small Agriculture And Turf Segment; Construction And Forestry Segment; Financial Services Segment; Production And Precision Agriculture Segment (33.4% share); Small Agriculture And Turf Segment (24.8% share); Construction And Forestry Segment (29.3% share); Financial Services Segment (12.5% share).

## Segment economics
- Segmentation approach: **consolidated** (reason: insufficient_segment_evidence); multi-business hints exist but sourced segment revenue/EBITDA are insufficient, so valuation stays consolidated — a disclosed limitation, not proof of a single business.
- Segment parts: none recorded in the segmentation decision (no SOTP parts).
- Segment-to-consolidated reconciliation: unavailable in the segmentation decision.
- Segmentation limitation: fewer than two segments have a sourced revenue/EBITDA driver; using a consolidated methodology and disclosing the limitation
- Segment financials — Production And Precision Agriculture Segment: revenue 16,101.0; evidence: none.
- Segment financials — Small Agriculture And Turf Segment: revenue 11,964.0; evidence: none.
- Segment financials — Construction And Forestry Segment: revenue 14,115.0; evidence: none.
- Segment financials — Financial Services Segment: revenue 6,028.0; evidence: none.

## Geographic exposure
- Europe (revenue): 14.8% of consolidated revenue; period FY2026; status reported_share; evidence: none.
- Latin America (revenue): 10.7% of consolidated revenue; period FY2026; status reported_share; evidence: none.
- United States (revenue): 53.7% of consolidated revenue; period FY2026; status reported_share; evidence: none.
- Geography coverage: revenue geography known=True, assets geography known=False, disclosed share covered=79.2%, undisclosed remainder=20.8% (remainder is undisclosed, not allocated and not zero exposure).

## Accounting quality
- Bridge: archetype general (canonical industrial_equipment); disposition: **no industry-specific adjustment required** on available evidence (general bridge); applies_to_forecast=False.
- FCFF verification: status not_applicable; year-1 FCFF delta n/am, total FCFF delta n/am; note: bridge does not adjust forecast cash flows.
- Limitation: none recorded beyond the disposition above; 'no adjustment required' is distinguished from 'unavailable' by the limitation field (present = unavailable/refused, absent with a general/zero-investment bridge = no adjustment required).
- Accounting-related red-flag findings:
- **ACC_ACCRUALS** [clear/none]: Cash-flow accrual ratio (NI-CFO)/TA = -0.011 (max 0.100). (confidence medium; materiality immaterial)
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 1.23 (min 0.85). (confidence medium; materiality immaterial)
- **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)

## Operating KPIs and historical evolution
- Extraction: available=True; driver_count=3; discovered kinds: capex; revenue; revenue_growth; rpo; counts: financial_observations=1; operating_kpis=3; drivers=3; economic_drivers=3; reconciled_identities=0; quantified_dependencies=0.
- Drivers (ordered by KPI, then period, so historical evolution is visible; validated ≠ partial/refused):
- **capex** (capex): 1,144.00 millions USD; period 2026-11-01 (annual); basis period; segment company/unstated; status **partial**; evidence: FACT_DE_CAPEX. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **revenue** (revenue): 47,704.00 millions USD; period 2026-11-01 (annual); basis period; segment company/unstated; status **partial**; evidence: FACT_DE_REVENUE. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **revenue_growth** (revenue growth): 5.0% fraction; period 2026-12-20 (quarterly); basis period; segment company/unstated; status **partial**; evidence: RES_SEC_DE_10Q_2026-08-27_1_9f31cd71. Limitation: driver period is not explicitly stated; period_end defaults to as_of 2026-12-20 and the value is not fully validated; driver scope is consolidated/unknown for a multi-segment issue…
- **revenue_growth** (revenue growth): -2.0% fraction; period 2026-12-31 (quarterly); basis period; segment company/unstated; status **qualitative**; evidence: EARN_0001104659-26-131741. Limitation: period_end 2026-12-31 is after as_of 2026-12-20; forward-dated values are not historical operating drivers; driver scope is consolidated/unknown for a multi-segment issuer; segment…
- **rpo** (remaining performance obligations): 1,920.00 millions USD; period 2026-11-01; basis period; segment company/unstated; status **partial**; evidence: XBRL_DE_RPO_US_GAAP_REVENUEREMAININGPERFORMANCEOBLIGATION_NONE_2026_235AE891. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- Two-factor volumexprice pairs: none recorded (no reconciled pair is asserted).
- Driver coverage: multi_segment=True, complete=False, coverage_fraction=0.0%, scope=segment; segments: segment=Production And Precision Agriculture Segment; revenue=16,101.00; has_validated_pair=False; segment=Small Agriculture And Turf Segment; revenue=11,964.00; has_validated_pair=False; segment=Construction And Forestry Segment; revenue=14,115.00; has_validated_pair=False; segment=Financial Services Segment; revenue=6,028.00; has_validated_pair=False.
- Operating-driver limitations: no two-factor pair reconciles to reported segment revenue within the 5% tolerance; multi-segment revenue coverage is incomplete (0.0%); a company-level quantitative driver path is refused; some parsed drivers are qualitative (period/basis/scope not explicit) and are excluded from quantitative reconciliation (+2 more).

## Management quality and governance
- Management quality (guidance track-record based, where recorded): **unknown**. Unknown is not healthy or positive; it means execution/governance quality could not be inferred from the available like-for-like evidence.
- Basis: unknown: fewer than 3 commitments have a like-for-like realised actual; management execution quality is not inferred from too little evidence
- Guidance track record behind the verdict: evaluated=0, hits=0, misses=0, hit_rate=n/a.
- Full-year 2026 net sales and revenues rose 4% to $47.704 billion, while fourth-quarter sales and revenues fell 2% to $12.115 billion. _(evidence: EARN_0001104659-26-131741)_
- Fourth-quarter Production & Precision Agriculture net sales fell 15% and operating margin declined to 10.1% from 12.7%; lower shipment volumes reduced sales. _(evidence: RES_8K_DE_2026-11-25_0_442be959)_
- Fourth-quarter Small Agriculture & Turf sales rose 10% and operating margin increased to 8.6% from 1.0%, with higher shipments and favorable pricing supporting sales. _(evidence: RES_8K_DE_2026-11-25_1_2a53eb91)_
- Financial Services revenue fell 3% in both the third quarter and first nine months, primarily because of a lower average portfolio. _(evidence: RES_SEC_DE_10Q_2026-08-27_2_6d13fa3c)_
- The structured revenue growth metric of 0% conflicts with the release's reported 4% full-year increase. _(evidence: EARN_0001104659-26-131741)_
- Governance/management red-flag findings:
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **GOV_BOARD_INDEPENDENCE** [unknown/none]: Board-independence data unavailable. (confidence medium; materiality unknown)
- **GOV_COMPENSATION** [unknown/none]: Compensation vs shareholder-outcome data unavailable. (confidence medium; materiality unknown)
- **GOV_EXEC_TURNOVER** [unknown/none]: Executive-turnover coverage unavailable. (confidence medium; materiality unknown)
- **GOV_INSIDER_TXN** [unknown/none]: Insider-transaction coverage unavailable. (confidence medium; materiality unknown)
- Governance/guidance evidence IDs: EARN_0001104659-26-131741

## Management guidance history and credibility
- Guidance/outlook evidence records: 1; IDs: EARN_0001104659-26-131741; commitments recorded: 1.
- revenue Q42026: 12,115.00-12,115.00 (midpoint 12,115.00) m USD; basis reported; status pending; source evidence: EARN_0001104659-26-131741.
- Credibility: withheld; evaluation counts: evaluated=0, hits=0, misses=0, hit_rate=n/a, directionally_correct=0. Credibility is withheld (not zero) until enough like-for-like realised commitments have been evaluated.
- Guidance vs internal model: agree=0, differ=0, incomparable=1, total=1, material_differences=0, unresolved_differences=0 (guidance never overrides the model).
  - incomparable — revenue Q42026: model n/a vs guidance 12,115.00-12,115.00; reason: quarterly guidance period cannot be compared with annual model assumptions.
- Guidance limitations: guidance credibility withheld: 0 evaluated commitment(s) (of 1 eligible), fewer than 3 commitments with like-for-like realised actuals were evaluated; 1 commitment(s) were not evaluated against a realised actual (pending period, missing like-for-like actual, or incompatible definition) and are excluded from the hit rate.

## Competitive positioning and Peer comparisons
- Discovery method: SEC EDGAR SIC Atom inactive/active filer listing + SEC company_tickers CIK mapping + FMP profile business/industry/size similarity; no valuation multiples used for selection (selection does not use observed valuation multiples as economic evidence).
- Candidates considered: 5
- Full-year 2026 net sales and revenues increased 4%, while fourth-quarter revenue decreased 2%. _(evidence: EARN_0001104659-26-131741)_
- Fourth-quarter Production & Precision Agriculture sales fell 15% and operating margin declined from 12.7% to 10.1%; lower shipment volumes reduced sales. _(evidence: RES_8K_DE_2026-11-25_0_442be959)_
- Fourth-quarter Small Agriculture & Turf sales rose 10% and operating margin increased from 1.0% to 8.6%, supported by higher shipments and favorable pricing. _(evidence: RES_8K_DE_2026-11-25_1_2a53eb91)_
- Financial Services revenue fell 3% in the first nine months of 2026, primarily due to a lower average portfolio; segment net income rose 9%. _(evidence: RES_SEC_DE_10Q_2026-08-27_2_6d13fa3c)_
- **business_similarity:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **size_matched:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **direct_operating_competitors:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **economic_analogues:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **valuation_comparables:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **cost_of_capital_comparables:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- Economic-similarity verdict counts: pass=0; fail=0; insufficient_evidence=4 (pass required for peer-multiple use; fail excluded from both multiple and beta use).
  - AGCO (AGCO CORP /DE): period 2025-12-31, US_GAAP, revenue 10,082.0 USD_m, op margin 5.9%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 305d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.6625); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - ALG (ALAMO GROUP INC): period 2025-12-31, US_GAAP, revenue 1,603.7 USD_m, op margin 9.5%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 305d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.2633); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - ARTW (ARTS WAY MANUFACTURING CO INC): period 2025-11-30, US_GAAP, revenue 23.0 USD_m, op margin 1.3%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 336d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.00); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - LNN (LINDSAY CORP): period 2026-08-31, US_GAAP, revenue 619.8 USD_m, op margin 10.8%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 62d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.0758); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
- Peer-discovery refusals: no_annual_filing_before_as_of; no_annual_filing_before_as_of.
- Sector and economic cycle context is detailed in the next section.

## Sector and economic cycle
- sector: Industrials; macro: CPI YoY 0.04% (2026-11-01), core CPI YoY 0.03% (2026-11-01), unemployment 4.00% (2026-11-01); conditions source: production_live (ok_with_stale)
- No additional cyclical-position field recorded beyond the summary above.

## Macro dependencies, geopolitical and regulatory exposure, and material news
- Macro dependencies are quantified in the recursive dependency analysis below (shared factors, scenario contributions and isolated sensitivities); the summary here covers jurisdiction/rule exposure and news quality so those inputs are not duplicated.
### Geopolitical and regulatory exposure
- No sourced geopolitical/regulatory exposure recorded (a keyword mention alone is a lead, not an exposure; unknown jurisdiction share is refused, not zero).
- Geopolitical refusals: No explicit asset geography split was found; asset-weighted geopolitical exposure is refused, not zero.; Conflicting amount disclosures or units for the same geography and period: [1e-05, 1e-05, 2.6e-05, 2.6e-05, 0.138268, 0.138268, 0.315189, 0.315189, 1.104659, 1.….
- Monitoring triggers:
  - Asset geography not disclosed (company assets; source issuer filings and evidence corpus): next check — Next annual/interim filing geographic asset note or official company disclosure.
  - Undisclosed revenue geography remainder (20.8% of revenue (FY2026); source issuer geographic revenue disclosure): next check — Next filing with a complete geography table; reconcile the remainder before using jurisdiction weights.
- Narrative risk-evidence leads (leads only; not converted exposures without a dated rule + issuer link): RES_8K_DE_2026-11-25_0_442be959: The tariff impact for each segment is primarily included in the “Production Costs” category below. ​ ​ ​ ​ ​ ​ ​ ​ ​ ​ P…; RES_COND_EVENT_event_a4886e88: event jurisdiction=None product_scope=None event_start=None duration_model={} status=None.
- Geopolitical limitations: Headquarters or domicile is not treated as a revenue, asset or operations geography split; only explicit geographic disclosures populate values.; Country risk premium is not computed here. Cost-of-capital country risk remains in valuation/inputs.py, whose assert_no_country_double_count guard refuses charging it in both cash… (+9 more).
### Material company news
- News verdict counts: verified=2; single_source=0; discovery_only=2; conflicting=1; irrelevant=0; stale=0; unknown=0 (headlines/discovery items are leads, not verified facts).
- Material events shown: 4 material (verified=2, single-source/discovery=2); only material, issuer-matched events are listed below — single-source/discovery items remain leads.
- **Net sales were $10.999 billion for the quarter and $30.779 billion for nine months, compared with $10.357 billion and $28.338 billion last year, respectively..** (2026-08-20; freshness current): verdict verified_event, relevance material, independent sources 1, corroboration single_source; evidence: EARN_0001104659-26-098904.
- **Net Sales Operating Margin 12.5-14.5%.** (2026-11-25; freshness current): verdict conflicting, relevance material, independent sources 1, corroboration conflicting; evidence: EARN_0001104659-26-131741, EARN_0001104659-26-131741_2.
- **Operating profit decreased primarily due to lower shipment volumes / sales mix, partially offset by lower production costs and the effects of foreign currency e…** (2026-11-25; freshness current): verdict discovery_only, relevance material, independent sources 0, corroboration none; evidence: RES_8K_DE_2026-11-25_1_2a53eb91.
- **The tariff impact for each segment is primarily included in the “Production Costs” category below.** (2026-11-25; freshness current): verdict discovery_only, relevance material, independent sources 0, corroboration none; evidence: RES_8K_DE_2026-11-25_0_442be959.
- News limitations: numeric_use_allowed=false: news is discovery/qualitative evidence only; quantitative claims require primary financial evidence (filings, releases or statistical series); news verification is limited to accessible, attributable, point-in-time sources; unverified snippets are never promoted to facts (+1 more).

## Economic dependency analysis — recursive dependency analysis
- Lifecycle counts (each stage separately):
  - discovered: 5
  - validated/accepted: 5
  - quantified: 3
  - qualitative/unquantified: 2
  - compiled (compiled active): 5 (quantitative compiled active: 3)
  - scenario activated: 1 (quantitative scenario activated: 0)
  - affecting financial statements: 0
  - affecting valuation: 0
  - material inactive: 0
  - edges by blocked reason: no_scenario_path_for_cause=3; qualitative_no_coefficient=2
  - planner rounds: 1
  - inactive counts as recorded: material_inactive_dependencies=0
- Stopping reasons: Stop after the four bounded requests, or sooner if sufficient disclosed evidence is obtained.; Reuse the existing consolidated facts and quarterly price and cost evidence rather th…
- Shared-factor reuse: eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly; production_and_precision_agriculture_equipment_market_demand.demand.global.standard.percent.none.change.quarterly; production_material_prices.price.global.standard.percent.none.change.quarterly; small_agriculture_and_turf_equipment_market_prices.price.global.standard.percent.none.change.quarterly; us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily (shared registry factors: 16; unique shared keys: 12; quantitative reuse: production_and_precision_agriculture_equipment_market_demand.demand.global.standard.percent.none.change.quarterly; production_material_prices.price.global.standard.percent.none.change.quarterly; small_agriculture_and_turf_equipment_market_prices.price.global.standard.percent.none.change.quarterly); compiled active quantitative affecting valuation: 0.
- **revenue** ← production_and_precision_agriculture_equipment_market_demand.demand.global.standard.percent.none.change.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Market demand could affect segment shipments and revenue; Deere attributes the segment's fourth-quarter sales decline to lower shipments. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing Market demand and Deere shipment histories, geographic mix, inventory changes and lead times.; evidence: RES_8K_DE_2026-11-25_0_442be959]
- **operating_expense** ← production_material_prices.price.global.standard.percent.none.change.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Higher material prices could increase production costs; Deere reported higher material costs contributing to increased production costs. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing Annual material purchases by input, contract repricing terms, hedges and inventory lags.; evidence: FACT_DE_OPERATING_EXPENSE, RES_SEC_DE_10Q_2026-08-27_1_9f31cd71]
- **revenue** ← small_agriculture_and_turf_equipment_market_prices.price.global.standard.percent.none.change.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Higher market prices could support Deere's realized equipment prices; Deere reported favorable price realization in Small Agriculture & Turf. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing Comparable market price index, realized prices, product mix, discounts and contract timing.; evidence: RES_8K_DE_2026-11-25_1_2a53eb91]
- **operating_profit** ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly via F_qualitative_only (unquantified/refused; direction -1/negative): Foreign currency exchange affected segment operating profit, but the excerpt does not identify the euro contribution or its direction. [compiled active True; activated True; statements False; valuation False; superseded by None; scenario contributions none; missing Euro-denominated sales and costs, currency exposures, hedges and a currency-specific sensitivity.; evidence: RES_8K_DE_2026-11-25_1_2a53eb91]
- **net_income** ← us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily via F_qualitative_only (unquantified/refused; direction 1/positive): Financial Services reports interest expense and financed receivables, but its net exposure to the 10-year Treasury yield is not disclosed. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions none; missing Asset and liability repricing schedules, funding benchmarks, hedges, maturities and customer-rate pass-through.; evidence: RES_SEC_DE_10Q_2026-08-27_2_6d13fa3c]
- Inactive / blocked dependencies, including material inactive dependencies (reasons and next evidence as recorded; activation is never faked):
  - **revenue** ← production_and_precision_agriculture_equipment_market_demand.demand.global.standard.percent.none.change.quarterly: inactive reasons: none recorded; blocked reason: no_scenario_path_for_cause (no shared-scenario factor path exists for this cause (or its originating cause); combined scenarios therefore never shock it; no scenario path for cause); next evidence: add an explicit shared-scenario factor path (with evidence) for this cause, or keep it as an isolated reference-move sensitivity only; quantified=True, compiled_active=True, activated=False; missing: Market demand and Deere shipment histories, geographic mix, inventory changes and lead times..
  - **operating_expense** ← production_material_prices.price.global.standard.percent.none.change.quarterly: inactive reasons: none recorded; blocked reason: no_scenario_path_for_cause (no shared-scenario factor path exists for this cause (or its originating cause); combined scenarios therefore never shock it; no scenario path for cause); next evidence: add an explicit shared-scenario factor path (with evidence) for this cause, or keep it as an isolated reference-move sensitivity only; quantified=True, compiled_active=True, activated=False; missing: Annual material purchases by input, contract repricing terms, hedges and inventory lags..
  - **revenue** ← small_agriculture_and_turf_equipment_market_prices.price.global.standard.percent.none.change.quarterly: inactive reasons: none recorded; blocked reason: no_scenario_path_for_cause (no shared-scenario factor path exists for this cause (or its originating cause); combined scenarios therefore never shock it; no scenario path for cause); next evidence: add an explicit shared-scenario factor path (with evidence) for this cause, or keep it as an isolated reference-move sensitivity only; quantified=True, compiled_active=True, activated=False; missing: Comparable market price index, realized prices, product mix, discounts and contract timing..
  - **operating_profit** ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly: inactive reasons: none recorded; blocked reason: qualitative_no_coefficient (edge is qualitative/refused: no evidence-backed coefficient, so no numeric delta can be transmitted; qualitative no coefficient); next evidence: obtain a disclosed, derived or empirical coefficient (method A-D) or an explicitly labelled method-E assumption range; quantified=False, compiled_active=True, activated=True; missing: Euro-denominated sales and costs, currency exposures, hedges and a currency-specific sensitivity..
  - **net_income** ← us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily: inactive reasons: none recorded; blocked reason: qualitative_no_coefficient (edge is qualitative/refused: no evidence-backed coefficient, so no numeric delta can be transmitted; qualitative no coefficient); next evidence: obtain a disclosed, derived or empirical coefficient (method A-D) or an explicitly labelled method-E assumption range; quantified=False, compiled_active=True, activated=False; missing: Asset and liability repricing schedules, funding benchmarks, hedges, maturities and customer-rate pass-through..
- Unquantified/qualitative dependencies:
  - operating_profit ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): Foreign currency exchange affected segment operating profit, but the excerpt does not identify the euro contribution or its direction.
  - operating_profit ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): Foreign currency exchange affected segment operating profit, but the excerpt does not identify the euro contribution or its direction.
  - operating_profit ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): Foreign currency exchange affected segment operating profit, but the excerpt does not identify the euro contribution or its direction.
  - operating_profit ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): Foreign currency exchange affected segment operating profit, but the excerpt does not identify the euro contribution or its direction.
  - operating_profit ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly (GLOBAL_CONTRACTION): Foreign currency exchange affected segment operating profit, but the excerpt does not identify the euro contribution or its direction.
- Isolated single-factor dependency sensitivities: none recorded.
- Combined shared-scenario dependency valuation effects: none recorded separately from the scenario section below.

## Cost of capital and terminal reliability
- Beta: selected n/a (company input n/a; raw company beta n/a; source None; window None; observations None; correlation n/a; reliability None).
- Beta selection: none; uncertainty range: none.
- WACC n/a; COE n/a; country CRP n/a (None).
- Reliability: refused; WACC-terminal growth spread n/a; terminal share n/a; WACC +1pp value change n/a; g +0.5pp value change n/a; refusal reasons total_debt is missing/unresolved; refusing an EV-to-equity bridge rather than defaulting to zero.

## Forecast assumptions
- **capex_pct_revenue**: 2.4%, 2.4%, 2.4%, 2.4%, 2.4%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **cash_tax_rate**: 33.4%, 33.4%, 33.4%, 33.4%, 33.4%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **dep_amort_pct_revenue**: 4.9%, 4.9%, 4.9%, 4.9%, 4.9%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **ebit_margin**: 19.4%, 19.4%, 19.4%, 19.4%, 19.4%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **nwc_pct_incremental_revenue**: 2.0%, 2.0%, 2.0%, 2.0%, 2.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **revenue_growth**: 4.4%, 4.1%, 3.7%, 3.4%, 3.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **sbc_pct_revenue**: 0.3%, 0.3%, 0.3%, 0.3%, 0.3%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **share_dilution_pct**: 0.0%, 0.0%, 0.0%, 0.0%, 0.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- Historical anchors for deviation checks: revenue CAGR 4.4%, operating margin average n/a, capex/revenue median 2.7%.
- Material departures from historical anchors: none recorded in economic validation.
- Terminal assumptions: terminal growth 3.0%, terminal ROIC 25.0%, terminal margin 19.4%; terminal value share n/a.

## Scenario and sensitivity analysis
- Scenario forecasts unavailable in the result; scenario and sensitivity analysis therefore rests on the isolated/combined dependency sensitivities above and the valuation sensitivities below.
- Scenario interpretation: shared macro scenarios are factor-direction scenarios with consistent factor realizations across companies; their company-level economic outcome depends on company exposures and may invert relative to the macro label (for example, an airline can benefit from lower oil prices in a global contraction). They are not mechanically reordered and are distinct from isolated single-factor sensitivities in the dependency section.

## Independent valuation ranges and methods
- Scenario/method range: low n/a, base n/a, high n/a; basis: min/max of scenario values, applicable method outputs and claim-bound equity range; not a probability-weighted confidence interval.
- Claim-bound endpoints (included in combined range): -121.45 to 0.00.
- Valuation methods: none recorded; the base value above (where published) is the only internal estimate in this result.

## Market-implied expectations and reverse valuation (reverse DCF)
- Internal valuation was frozen before external retrieval (frozen_before_external as recorded: True; freeze at 2026-12-25T11:28:08.883145Z; fingerprint `a212c65b9db07a3fdff0554b3df62b2032817046b73505da92acbb2622104708`); reverse DCF uses the observed market price only as a target after that freeze and never feeds back into internal assumptions.
- Reverse DCF / market-implied expectations unavailable in the result; no implied growth, margin or WACC is asserted.

## External analyst comparison — external cross-checks
- Frozen before external retrieval: True (freeze at 2026-12-25T11:28:08.883145Z); fingerprint `a212c65b9db07a3fdff0554b3df62b2032817046b73505da92acbb2622104708`.
- External target consensus n/a; internal vs external n/a; external grades consensus none.
- External-data warnings: FMP plan quota/access unavailable during this run; FMP analyst targets/grades/estimates were skipped and not fabricated; FMP price-target unavailable: ProviderError: skip_fmp requested; FMP grades unavailable: ProviderError: skip_fmp requested; FMP analyst estimates unavailable: ProviderError: skip_fmp requested.
- Use: external targets/grades are cross-check context only; they were retrieved after the internal freeze and never fitted back into internal assumptions or values.

## Economic validation, financial and management red flags
- Economic validation: material departures 0; revisions 0; peer medians (revenue_cagr: none; operating_margin: none; capex_pct_revenue: none); guidance evidence 1, capacity evidence 18, pricing 10, competitive 0.
- Forecast checks: none recorded; macro/sector checks: 1 checks (shared_conditions_used)
- 7.2E red-flag coverage: overall **partially_assessed** (assessed 20.0%; 35 applicable rules; counts fully_assessed=7; partially_assessed=0; insufficient_evidence=10; unassessed=18; not_applicable=23).
- Authoritative 7.2E findings by cause (financial-data-quality, business-durability, management/governance, model-uncertainty), with severity/confidence/materiality:
  - **reported_earnings_reliability**: findings 16, actionable 0, max severity none/immaterial; representative ACC_ACCRUALS: Cash-flow accrual ratio (NI-CFO)/TA = -0.011 (max 0.100).
  - **business_durability**: findings 5, actionable 0, max severity low/unknown; representative BUS_INDUSTRY_TEMPLATE: No industry template applied for industrials industry; diagnostic proposal emitted.
  - **capital_discipline**: findings 6, actionable 0, max severity none/immaterial; representative CAP_DILUTION: Net share count change +0.3% (dilution -0.3%).
  - **management_and_governance**: findings 8, actionable 0, max severity none/unknown; representative GOV_BOARD_INDEPENDENCE: Board-independence data unavailable.
- Most severe individual findings:
  **BUS_INDUSTRY_TEMPLATE** [informational/low]: No industry template applied for industrials industry; diagnostic proposal emitted. (confidence low; materiality unknown)
  **ACC_ACCRUALS** [clear/none]: Cash-flow accrual ratio (NI-CFO)/TA = -0.011 (max 0.100). (confidence medium; materiality immaterial)
  **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
  **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 1.23 (min 0.85). (confidence medium; materiality immaterial)
  **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)
  **ACC_FCF_CONVERSION** [clear/none]: Free-cash-flow conversion (FCF/NI) = 0.99. (confidence medium; materiality immaterial)
- Fourth-quarter worldwide net sales and revenues fell 2% despite full-year growth of 4%, indicating weaker growth at year-end. _(evidence: EARN_0001104659-26-131741)_
- Production & Precision Agriculture fourth-quarter sales fell 15% and operating profit fell 33%; margin contracted from 12.7% to 10.1%, with lower shipment volumes cited. _(evidence: RES_8K_DE_2026-11-25_0_442be959)_
- Small Agriculture & Turf fourth-quarter sales rose 10%, while operating margin improved from 1.0% to 8.6%; performance therefore differed materially across these two businesses. _(evidence: RES_8K_DE_2026-11-25_0_442be959, RES_8K_DE_2026-11-25_1_2a53eb91)_
- In the first nine months, Financial Services net income rose 9% while its average receivables and leases financed fell 2%; interest expense fell 11%. _(evidence: RES_SEC_DE_10Q_2026-08-27_2_6d13fa3c)_
- Supplementary legacy heuristic diagnostics (non-authoritative; superseded by 7.2E where both apply): cash_conversion=clear; leverage=unknown; capex_intensity=clear; evidence_keyword:tariff=flagged (+3 more)

## Confidence, uncertainty and evidence coverage
- Overall confidence: **refused** (47.2/100).
- financial_data_quality: low (0.0/100) — interim quarterly numeric statements unavailable; 3 unresolved claim/bridge items bounded/assumed; point estimate refused due to unbounded claim; ADS ratio estimate low confidence (+1 more)
- model_uncertainty: low (90.0/100) — inadequate peer sample
- company_business_risk: high (45.0/100) — business risk capped at 45 because only 20% of risk categories were assessed
- Dominant uncertainty inputs: none
- Attractiveness note: Valuation upside/downside vs price is reported separately and is not the same as confidence, business risk or data quality.
- Uncertainty interval note: Valuation range combines scenarios, method outputs, claim-bound adjustments and explicit AI/economic challenges; intervals widen rather than average incompatible theses.
- Evidence coverage: 136 records; kinds earnings_release_excerpt=6; filing_excerpt=3; filing_fact=80; fred_series=4; market_profile_observation=1; peer_financial_metric=4; sec_company_fact=17; sec_company_fact_history=2; unique source URLs 15; sources/providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived) (+2 more).

## Research capability and eligibility statuses
- research_available: **True**
- financially_reconciled: **False**
- valuation_available: **False**
- conditional_valuation: **True**
- eligible_for_portfolio_risk_analysis: **False**
- eligible_for_valuation_driven_allocation: **False**
- manual_review_required: **True**
- Flags: redflag_coverage_insufficient; point_estimate_refused_unbounded_claims; cost_of_capital_valuation_reliability_refusal; conditional_claim_bridge; inadequate_peer_sample; low_financial_data_quality
- Basis: required_actuals_present=False; unresolved_required_claims=total_debt; interim_available=False; interim_gap_with_newer_filing=False; annual_reconciliation_warnings=0; adequate_peer_basket=False; model_uncertainty=low; financial_data_quality=low

## Conditions that would invalidate the thesis
- Discovery of material unrecorded claims (preferred_stock; short_term_investments; total_debt) above bounded assumptions would lower equity value.

## Information still worth acquiring
- Remaining research questions: 4 (decision blockers first):
  - Quantify material economic dependencies and their transmission to statements and valuation.; reason: deferred_no_route; suggested next source/route: dependency_acquisition; decision_blocker=True; stage dependencies; evidence: RES_8K_DE_2026-11-25_1_2a53eb91, RES_SEC_DE_10Q_2026-08-27_2_6d13fa3c.
  - Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP.; reason: known_disclosure_limitation; suggested next source/route: segment_extraction: re-run segment/geography extraction over refreshed SEC evidence; decision_blocker=True; stage segments; evidence: none.
  - Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.; reason: action_cap; suggested next source/route: news_verification: verify discovery leads via accessible primary evidence; decision_blocker=False; stage news; evidence: none.
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.; reason: attempt_failed; suggested next source/route: operating_driver_extraction: re-run extraction over refreshed evidence/KPI observations; decision_blocker=False; stage operating_drivers; evidence: RES_8K_DE_2026-11-25_0_442be959, FACT_DE_OPERATING_EXPENSE, RES_SEC_DE_10Q_2026-08-27_1_9f31cd71, RES_8K_DE_2026-11-25_1_2a53eb91 (+1 more).
- Unresolved material decision blockers: Quantify material economic dependencies and their transmission to statements and valuation.; Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP..
- Material agenda: Quantify material economic dependencies and their transmission to statements and valuation. (attempted 1); Acquire and assess tariff, export-control, sanctions and regulatory exposure by jurisdiction. (attempted 0); Acquire forward quantitative management guidance and reconcile it with the forecast. (attempted 1); Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets. (attempted 0).
- Attempted acquisitions: 4 recorded; latest shown:
  - Acquire forward quantitative management guidance and reconcile it with the forecast.: route guidance_evidence_search, outcome resolved, new evidence 4.
  - Quantify material economic dependencies and their transmission to statements and valuation.: route dependency_acquisition, outcome failed, new evidence 0, refusal dependency acquisition deferred: no additional AI rounds; remaining budget {'remaining_actions': 3, 'remaining_http_requests': 4, 'remaining….
  - Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP.: route segment_evidence_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.: route operating_driver_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
- Research-loop stopping reasons: known_disclosure_limitation; action_cap.
- Research budget used: actions=4, http_requests=8, document_bytes=1097, cost_eur=0.0; reported overrun: http_requests=0; document_bytes=0; cost_eur=0.00.
- Research-loop policy caps: objectives=decision_blockers; peers; news; max_actions=4; max_http_requests=12; max_document_bytes=8000000; max_ai_cost_eur=0.7500; max_actions_per_gap=1.

## Evidence, provenance, interventions and limitations
- Evidence register: 136 records; kinds earnings_release_excerpt=6; filing_excerpt=3; filing_fact=80; fred_series=4; market_profile_observation=1; peer_financial_metric=4; sec_company_fact=17; sec_company_fact_history=2; shared_condition=18; shared_condition_event=1; unique source URLs 15; providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived); SEC EDGAR inline XBRL; SEC companyfacts + FMP profile.
- Source URLs sample: fixtures/real/conditions; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DCOILBRENTEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=20…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DEXUSEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DGS10&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12-2…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DTWEXBGS&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-1…; https://data.sec.gov/api/xbrl/companyfacts/CIK0000315189.json; https://data.sec.gov/submissions/CIK0000315189.json; https://finnhub.io/api/v1/stock/recommendation?symbol=DE&token=REDACTED (+7 more)
- Interventions/fallbacks: market_cap_fallback: provider profile market cap unavailable; computed from listing price and SEC shares/ADS ratio; horizon_from_business_economics:5y (independent of research depth); inline_xbrl_geography:6 geographies; inline_xbrl_segments:4 segments; beta_estimation:reliability-weighted beta: 85% raw beta 0.9708 + 15% peer_median_5y 1.0991; company beta reliability=high, correlation=0.5150106172958996, observations=59; inline_xbrl_evidence:80 records; valuation_inputs_refused:total_debt is missing/unresolved; refusing an EV-to-equity bridge rather than defaulting to zero; segmentation_deconsolidated:multi_business_without_sourced_segment_revenue (+2 more)
- Limitations:
  - interim_quarterly_numeric_unavailable_qualitative_filings_used
  - newer_earnings_release_postdates_numeric_anchor:2026-11-25
  - earnings_release_not_incorporated_disclose_only:no reliable income-statement bridge in release documents
  - unbounded_claim:short_term_investments
  - Country risk premium exposure uses domicile as a single-country fallback unless stated otherwise; production revenue/asset geography mapping is not yet automated.
  - AI forecast assumptions are structurally and economically validated but remain analyst-reviewable estimates; adversarial challenges and stability dispersion widen uncertainty rather than guarantee correctness.
  - Generic pipeline currently supports operating companies with positive historical operating income; bank/REIT/insurer/negative-margin turnarounds are explicitly refused pending specialized assumption acquisition.
  - External analyst targets are consensus context only and are not used to change internal assumptions.
- Cache: cold_empty (pre-existing 0, created files 184); HTTP totals requests=131; external_calls=93; retries=2; cache_hits=40; fresh_cache_hits=40; stale_cache_hits=0; AI usage calls=10; input_tokens=58056; output_tokens=13029; estimated_cost_usd=0.1232; estimated_cost_eur=0.1151.

