# Analysis run status

## Per-ticker status
| Ticker | Status | Reason | Independent research sections |
|---|---|---|---|
| ASML | Conditional valuation | the accepted forecast could not be reconstructed/re-validated; valuation published only conditionally (repair or refusal required) | source, business_model, financial_position, management_and_governance, management_guidance_and_accuracy, red_flags, ai_red_flag_claims, news_and_material_developments, geopolitical_and_regulatory_exposure, sector_and_cycle, synthesis_claims, ai_roles, unknowns, geopolitical_exposure_assessment |


# Consolidated Investment Research Comparison

| Ticker | Company | Price / ccy | Base value | Upside/(downside) | Global contraction / Base / Stronger growth (shared scenarios; company outcome varies) | WACC / COE (β) | TV % EV | Peer basket count | Quant. dep. edges | External target (internal vs target) | Claim status | Confidence | Data / Model / Business | Risk eligible | Allocation eligible | Manual review |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|---|
| ASML | ASML HOLDING NV | 1,344.08 USD | n/a | -68.9% | 415.04 / n/a / 419.24 | 12.1% / 12.1% (β 1.69) | 52.9% | business_similarity:6, size_matched:6, direct_operating_competitors:6, economic_analogues:6, valuation_comparables:6, cost_of_capital_comparables:6, growth_similarity:5, capital_intensity_similarity:5 | 1 | n/a (n/a) | refused | medium | medium / medium / medium | False | False | True |

**Notes:** Confidence is separate from business risk, data quality and investment attractiveness. All valuations are independent internal estimates frozen before external analyst retrieval; external targets are comparison context only and never feed back into assumptions. Conditional claim status means unresolved optional/senior claims are bounded in the range; refused means an unbounded claim prevented point-estimate publication.



## Shared-factor reuse verification

- Companies analyzed: ASML
- Companies with shared-factor registry: 1; common registry factor IDs: 12
- Shared scenario factor paths common to 1 companies: brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly; company_ferrari_shipment_volume.quarterly_shipments.global.standard.count.none.quarterly.quarterly; enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly; eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly; jet_fuel_crack_spread.price.global.standard.usd_per_bbl.usd.spot.quarterly; semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly; semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly; top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly (+4 more)
- Quantitative edge factor reuse across companies: none
- Verification note: Shared-factor registry IDs and shared scenario paths are necessary but NOT sufficient evidence of quantitative integration. Quantitative transmission is verified separately through compiled active edges, financial-statement effects, isolated-factor schedules without generic overlays, and actual valuation scenario audits. If registry IDs match but no factor appears in quantitative_valuation_transmission_reused_across_companies, the shared factor was not demonstrated to transmit numerically into valuation for multiple companies.

---

# Investment Research Report — ASML HOLDING NV (ASML)

**As of:** 2026-12-20T23:59:59Z | **Price:** 1,344.08 USD | **Valuation currency:** USD | **Base intrinsic value:** n/a | **Upside/(downside):** -68.9% | **Confidence:** medium
**Point-in-time observation:** market snapshot 2026-12-23T16:28:17.972459Z (quote_retrieved_after_requested_cutoff); requested cutoff 2026-12-20T23:59:59Z
**Research depth:** quick | **Horizon:** 7 years | **Frozen fingerprint:** `2a790672d762ae58becf44456893bee234a29095706b104fcd1446e60f24aaf3`
**Analysis status:** Conditional valuation — the accepted forecast could not be reconstructed/re-validated; valuation published only conditionally (repair or refusal required) | **Financial freshness:** current_within_anchor (anchor 2026-09-27) | **Red-flag coverage:** 36.8%

## Executive investment thesis — executive conclusion
**Point estimate refused:** economic_validation_failure:unsubstantiated_nwc_pct_incremental_revenue_departure; conditional analytic value 417.65 is withheld from publication pending bounded data.
- ASML reported €11.7 billion in total net sales and €5.0 billion in net income for Q3 2026. _(evidence: RES_SEC_ASML_6K_2026-10-14_0_19ec0386)_
- ASML expected full-year 2026 net sales of €44 billion to €45 billion and gross margin around 56%. _(evidence: RES_SEC_ASML_6K_2026-10-14_0_19ec0386)_
- ASML attributed its 2025 gross-margin increase partly to favorable NXE product mix and higher service and field option sales and margins; EXE systems partially offset those gains. _(evidence: RES_SEC_ASML_20F_2026-02-25_0_5da4551e)_
- DUV system sales fell from 374 units in 2024 to 279 in 2025. _(evidence: RES_SEC_ASML_20F_2026-02-25_1_a735e2aa)_
- ASML depends on suppliers increasing capacity and investing to help meet future demand. _(evidence: RES_SEC_ASML_20F_2026-02-25_1_4db7b2bf)_

### Strongest counter-thesis
No forecast or base thesis is supplied, and the revenue starting point does not reconcile to the filing-linked annual data. Growth and cash-flow assumptions therefore cannot be validated.
- **high risk — revenue_baseline:** Profile revenue is $42.59bn, versus approximately $35.25bn after translating the filing-linked 2025 revenue of €32.67bn at the supplied rate.
- **high risk — net_income_and_tax:** Profile net income of $14.54bn exceeds pretax income of $12.31bn despite $2.17bn of tax expense.
- **medium risk — working_capital:** The profile reports $12.33bn of inventory and $20.90bn of deferred revenue; no forecast of their movements is supplied.
- **high risk — revenue_growth_and_capex:** No unit, capacity, customer-demand or investment forecast is supplied for this cyclical, export-controlled equipment business.

## Current financial position — financial statement analysis
- SEC anchor period: 2025-12-31 (`ttm_income_from_6k_exhibit`); reporting currency EUR; valuation currency USD.
- Revenue 42,591.9; operating income 16,419.9; net income 14,538.8; operating cash flow 13,658.5; capex 1,760.1; total debt 2,923.0; cash & investments 14,374.3; equity 21,161.6.
- Margins/ratios: operating margin n/a; net margin 34.1%; FCF margin 27.9%; capex/revenue 4.1%; debt/assets 5.4%.
- Interim/TTM reconciliation: available=True, latest quarter=2026-09-27, TTM revenue=39,473.5, TTM operating income=15,217.7, TTM supersedes annual=True; subsequent filings captured=8.
- FX translation: USD per EUR 1.079 (market_reference EUR->USD, observation 2026-12-11); ADS/listing ratio estimate 1.0 (estimated_from_sec_shares_vs_market_cap_and_price).
- Claim bridge: base assumes unresolved items zero, marked conditional; bounded equity range 417.65-417.65 per share (claim upper bound 0.0 USD_m; omitted-asset bound 0.0).
- Unresolved/bounded claim items: minority_interest; preferred_stock. Method: Unresolved optional/senior claims assumed zero in reported analytic point value; bounded range deducts peer-derived upper bounds or explicit zero bounds only (stale observations are never treated as conservative bounds) and adds bounded omitted investment assets; unbounded items trigger refusal.
  - minority_interest (claim): bound 0.0 — all 6 comparable peers that report minority_interest report an explicit zero; peer-evidence zero bound
  - preferred_stock (claim): bound 0.0 — all 6 comparable peers that report preferred_stock report an explicit zero; peer-evidence zero bound

## Business model and economic engine
- Classification: **semiconductor and chip technology business**; canonical archetype: industrial_equipment; business tags: semiconductor.
- Classification confidence: 0.70; secondary archetypes: none; ambiguity: none.
- Descriptive business fields: description: ASML Holding N.V. specializes in the design, manufacturing, sales, and servicing of cutting-edge semiconductor manufacturing equipment. Their product portfolio encompasses sophisticated lithography, metrology, and inspec…; sector: Technology; industry: Semiconductor equipment; summary: ASML sells lithography systems, metrology and inspection products, and services. Its EUV systems are used for critical layers on advanced microchips. In 2025, service and field-option sales increased with the installed b….
- ASML sells lithography systems, metrology and inspection products, and services. Its EUV systems are used for critical layers on advanced microchips. _(evidence: RES_SEC_ASML_20F_2026-02-25_0_ae97a50c, RES_SEC_ASML_20F_2026-02-25_0_5da4551e)_
- In 2025, service and field-option sales increased with the installed base, tool utilization and NXE upgrades. Favorable NXE mix and services supported gross margin, partly offset by EXE system dilution. _(evidence: RES_SEC_ASML_20F_2026-02-25_0_5da4551e)_
- DUV system unit sales fell from 374 in 2024 to 279 in 2025, despite higher immersion system sales. _(evidence: RES_SEC_ASML_20F_2026-02-25_1_a735e2aa, RES_SEC_ASML_20F_2026-02-25_0_5da4551e)_
- Management expected 2026 sales of €44–45 billion and gross margin around 56%; this was guidance, not a reported outcome. _(evidence: RES_SEC_ASML_6K_2026-10-14_0_19ec0386)_
- Revenue stream breakdown unavailable in the result; no segment revenue split is inferred from the classification label.

## Segment economics
- Segmentation approach: **consolidated** (reason: single_business); single-business / consolidated handling; no segment split is required.
- Segment parts: none recorded in the segmentation decision (no SOTP parts).
- Segment-to-consolidated reconciliation: unavailable in the segmentation decision.
- Segment financials unavailable; no segment revenue/EBITDA split is asserted.

## Geographic exposure
- China (revenue): 29.1% of consolidated revenue; period FY2025; status reported_share; evidence: none.
- Japan (revenue): 4.3% of consolidated revenue; period FY2025; status reported_share; evidence: none.
- Netherlands (revenue): 0.0% of consolidated revenue; period FY2025; status reported_share; evidence: none.
- Rest of Asia (revenue): 0.0% of consolidated revenue; period FY2025; status reported_share; evidence: none.
- Singapore (revenue): 1.9% of consolidated revenue; period FY2025; status reported_share; evidence: none.
- South Korea (revenue): 25.0% of consolidated revenue; period FY2025; status reported_share; evidence: none.
- Taiwan (revenue): 25.5% of consolidated revenue; period FY2025; status reported_share; evidence: none.
- United States (revenue): 12.5% of consolidated revenue; period FY2025; status reported_share; evidence: none.
- Geography coverage: revenue geography known=True, assets geography known=False, disclosed share covered=98.4%, undisclosed remainder=1.6% (remainder is undisclosed, not allocated and not zero exposure).

## Accounting quality
- Bridge: archetype general (canonical industrial_equipment); disposition: **no industry-specific adjustment required** on available evidence (general bridge); applies_to_forecast=False.
- FCFF verification: status not_applicable; year-1 FCFF delta n/am, total FCFF delta n/am; note: bridge does not adjust forecast cash flows.
- Limitation: none recorded beyond the disposition above; 'no adjustment required' is distinguished from 'unavailable' by the limitation field (present = unavailable/refused, absent with a general/zero-investment bridge = no adjustment required).
- Accounting-related red-flag findings:
- **ACC_ACCRUALS** [clear/none]: Cash-flow accrual ratio (NI-CFO)/TA = -0.060 (max 0.100). (confidence medium; materiality immaterial)
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 1.32 (min 0.85). (confidence medium; materiality immaterial)
- **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)

## Operating KPIs and historical evolution
- Extraction: available=True; driver_count=3; discovered kinds: capex; revenue; rpo; units; counts: financial_observations=1; operating_kpis=3; drivers=3; economic_drivers=3; reconciled_identities=0; quantified_dependencies=0.
- Drivers (ordered by KPI, then period, so historical evolution is visible; validated ≠ partial/refused):
- **capex** (capex): 1,631.20 millions EUR; period 2025-12-31 (annual); basis period; segment company/unstated; status **validated**; evidence: FACT_ASML_CAPEX.
- **revenue** (revenue): 39,473.50 millions EUR; period 2025-12-31 (annual); basis period; segment company/unstated; status **validated**; evidence: FACT_ASML_REVENUE.
- **rpo** (remaining performance obligations): 46,500.00 millions EUR; period 2025-12-31; basis period; segment company/unstated; status **validated**; evidence: XBRL_ASML_RPO_US_GAAP_REVENUEREMAININGPERFORMANCEOBLIGATION_NONE_2025_24D22840.
- **units** (units/shipments): 374.00 units; period 2024-12-31; basis period; segment company/unstated; status **validated**; evidence: RES_SEC_ASML_20F_2026-02-25_1_a735e2aa.
- Two-factor volumexprice pairs: none recorded (no reconciled pair is asserted).
- Driver coverage: multi_segment=False, complete=False, coverage_fraction=n/a, scope=unavailable; segments: none.
- Driver refusals (refused/partial values are never rewritten as zero):
  - reconciliation: missing_price_factor (evidence: RES_SEC_ASML_20F_2026-02-25_1_a735e2aa).
- Operating-driver limitations: segment financials are unavailable; segment-level reconciliation and multi-segment coverage cannot be assessed; 29 non-subject evidence record(s) (peer/macro/benchmark/external) were excluded from operating-metric extraction; only subject-owned observations may become company metrics.

## Management quality and governance
- Management quality (guidance track-record based, where recorded): **unknown**. Unknown is not healthy or positive; it means execution/governance quality could not be inferred from the available like-for-like evidence.
- Basis: unknown: fewer than 3 commitments have a like-for-like realised actual; management execution quality is not inferred from too little evidence
- Guidance track record behind the verdict: evaluated=0, hits=0, misses=0, hit_rate=n/a.
- ASML reported €11.7 billion in sales and €5.0 billion in net income for Q3 2026. _(evidence: RES_SEC_ASML_6K_2026-10-14_0_19ec0386)_
- Management expected 2026 sales of €44–45 billion and a gross margin around 56%. _(evidence: RES_SEC_ASML_6K_2026-10-14_0_19ec0386)_
- Management attributed the 2025 gross-margin increase partly to favorable NXE mix and higher service and field-option sales and margins; EXE sales diluted gross margin. _(evidence: RES_SEC_ASML_20F_2026-02-25_0_5da4551e)_
- Management said available liquidity and cash generated from operations were sufficient for expected requirements, including capital expenditure, R&D and debt service. _(evidence: RES_SEC_ASML_20F_2026-02-25_0_9514f16f)_
- Governance/management red-flag findings:
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **GOV_BOARD_INDEPENDENCE** [unknown/none]: Board-independence data unavailable. (confidence medium; materiality unknown)
- **GOV_COMPENSATION** [unknown/none]: Compensation vs shareholder-outcome data unavailable. (confidence medium; materiality unknown)
- **GOV_EXEC_TURNOVER** [unknown/none]: Executive-turnover coverage unavailable. (confidence medium; materiality unknown)
- **GOV_INSIDER_TXN** [unknown/none]: Insider-transaction coverage unavailable. (confidence medium; materiality unknown)
- Governance/guidance evidence IDs: RES_SEC_ASML_6K_2026-10-14_0_19ec0386

## Management guidance history and credibility
- Guidance/outlook evidence records: 1; IDs: RES_SEC_ASML_6K_2026-10-14_0_19ec0386; commitments recorded: 1.
- revenue FY2026: 44,000.00-45,000.00 (midpoint 44,500.00) m EUR; basis reported; status pending; source evidence: RES_SEC_ASML_6K_2026-10-14_0_19ec0386.
- Credibility: withheld; evaluation counts: evaluated=0, hits=0, misses=0, hit_rate=n/a, directionally_correct=0. Credibility is withheld (not zero) until enough like-for-like realised commitments have been evaluated.
- Guidance vs internal model: agree=0, differ=0, incomparable=1, total=1, material_differences=0, unresolved_differences=0 (guidance never overrides the model).
  - incomparable — revenue FY2026: model n/a vs guidance 44,000.00-45,000.00; reason: currency mismatch: guidance is in EUR while the model is in USD.
- Guidance limitations: guidance credibility withheld: 0 evaluated commitment(s) (of 1 eligible), fewer than 3 commitments with like-for-like realised actuals were evaluated; 1 commitment(s) were not evaluated against a realised actual (pending period, missing like-for-like actual, or incompatible definition) and are excluded from the hit rate.

## Competitive positioning and Peer comparisons
- Discovery method: SEC EDGAR SIC Atom inactive/active filer listing + SEC company_tickers CIK mapping + FMP profile business/industry/size similarity; no valuation multiples used for selection (selection does not use observed valuation multiples as economic evidence).
- Candidates considered: 15
- ASML supplies lithography systems and wafer metrology and inspection products; its EUV systems are used for critical layers on advanced chips. _(evidence: RES_SEC_ASML_20F_2026-02-25_0_ae97a50c)_
- The NXE platform is widely adopted in high-volume manufacturing by major customers; EXE optics were developed with Carl Zeiss SMT. _(evidence: RES_SEC_ASML_20F_2026-02-25_1_242a4bc1)_
- In 2025, favorable NXE mix and higher service and field-option sales and margins supported gross margin, partly offset by dilution from EXE systems. _(evidence: RES_SEC_ASML_20F_2026-02-25_0_5da4551e)_
- DUV system sales fell from 374 units in 2024 to 279 in 2025. _(evidence: RES_SEC_ASML_20F_2026-02-25_1_a735e2aa)_
- **business_similarity:** included ASMLF; LRCX; ACLS; VECO; TRT (+1 more) (count 6, adequate=True); median EV/EBITDA 22.3x, EV/EBIT 26.8x, P/E 50.2x, revenue CAGR 11.5%, operating margin 10.7%, capex/revenue 2.6%.
- **size_matched:** included ASMLF; LRCX; ACLS; VECO; TRT (+1 more) (count 6, adequate=True); median EV/EBITDA 22.3x, EV/EBIT 26.8x, P/E 50.2x, revenue CAGR 11.5%, operating margin 10.7%, capex/revenue 2.6%.
- **direct_operating_competitors:** included ACLS; ASMLF; ASYS; LRCX; TRT (+1 more) (count 6, adequate=True); median EV/EBITDA 22.3x, EV/EBIT 26.8x, P/E 50.2x, revenue CAGR 11.5%, operating margin 10.7%, capex/revenue 2.6%.
- **economic_analogues:** included ACLS; ASMLF; ASYS; LRCX; TRT (+1 more) (count 6, adequate=True); median EV/EBITDA 22.3x, EV/EBIT 26.8x, P/E 50.2x, revenue CAGR 11.5%, operating margin 10.7%, capex/revenue 2.6%.
- **valuation_comparables:** included ACLS; ASMLF; ASYS; LRCX; TRT (+1 more) (count 6, adequate=True); median EV/EBITDA 22.3x, EV/EBIT 26.8x, P/E 50.2x, revenue CAGR 11.5%, operating margin 10.7%, capex/revenue 2.6%.
- **cost_of_capital_comparables:** included ACLS; ASMLF; ASYS; LRCX; TRT (+1 more) (count 6, adequate=True); median EV/EBITDA 22.3x, EV/EBIT 26.8x, P/E 50.2x, revenue CAGR 11.5%, operating margin 10.7%, capex/revenue 2.6%.
- **growth_similarity:** included ASMLF; ASYS; LRCX; VECO; ACLS (count 5, adequate=True); median EV/EBITDA 25.4x, EV/EBIT 26.8x, P/E 50.2x, revenue CAGR 8.0%, operating margin 14.2%, capex/revenue 2.4%.
- **capital_intensity_similarity:** included LRCX; ASMLF; TRT; VECO; ACLS (count 5, adequate=True); median EV/EBITDA 25.4x, EV/EBIT 34.2x, P/E 40.3x, revenue CAGR 15.1%, operating margin 14.2%, capex/revenue 2.8%.
- Economic-similarity verdict counts: pass=6; fail=0; insufficient_evidence=0 (pass required for peer-multiple use; fail excluded from both multiple and beta use).
  - ACLS (Axcelis Technologies, Inc.): period 2025-12-31, US_GAAP, revenue 839.0 USD_m, op margin 14.2%, EV/EBITDA 19.2x, EV/EBIT 22.0x, P/E 24.6x, period drift 0d, warnings none; similarity **pass** (independent_description_evidence; industry_match=100.0%; sector_match=100.0%; description_token_overlap=0.1243; sic_exact=100.0%; size_similarity=0.00); peer-multiple eligible=True, beta eligible=True.
  - ASMLF (ASML Holding N.V.): period 2025-12-31, US_GAAP, revenue 35,248.0 USD_m, op margin 34.6%, EV/EBITDA 38.2x, EV/EBIT 41.7x, P/E 50.2x, period drift 0d, warnings none; similarity **pass** (independent_description_evidence; industry_match=100.0%; sector_match=100.0%; description_token_overlap=1.0000; sic_exact=100.0%; size_similarity=0.9991); peer-multiple eligible=True, beta eligible=True.
  - ASYS (Amtech Systems, Inc.): period 2026-09-30, US_GAAP, revenue 85.7 USD_m, op margin 7.1%, EV/EBITDA 17.9x, EV/EBIT 24.9x, P/E 58.1x, period drift 273d, warnings none; similarity **pass** (independent_description_evidence; industry_match=100.0%; sector_match=100.0%; description_token_overlap=0.1116; sic_exact=100.0%; size_similarity=0.00); peer-multiple eligible=True, beta eligible=True.
  - LRCX (Lam Research Corporation): period 2026-06-28, US_GAAP, revenue 23,232.7 USD_m, op margin 35.3%, EV/EBITDA 25.4x, EV/EBIT 26.8x, P/E 30.5x, period drift 179d, warnings none; similarity **pass** (independent_description_evidence; industry_match=100.0%; sector_match=100.0%; description_token_overlap=0.1741; sic_exact=100.0%; size_similarity=0.8153); peer-multiple eligible=True, beta eligible=True.
  - TRT (Trio-Tech International): period 2026-06-30, US_GAAP, revenue 62.6 USD_m, op margin -0.3%, EV/EBITDA 9.9x, EV/EBIT n/ax, P/E n/ax, period drift 181d, warnings none; similarity **pass** (independent_description_evidence; industry_match=100.0%; sector_match=100.0%; description_token_overlap=0.1206; sic_exact=100.0%; size_similarity=0.00); peer-multiple eligible=True, beta eligible=True.
  - VECO (Veeco Instruments Inc.): period 2025-12-31, US_GAAP, revenue 664.3 USD_m, op margin 5.4%, EV/EBITDA 36.5x, EV/EBIT 57.0x, P/E 62.1x, period drift 0d, warnings none; similarity **pass** (independent_description_evidence; industry_match=100.0%; sector_match=100.0%; description_token_overlap=0.1218; sic_exact=100.0%; size_similarity=0.00); peer-multiple eligible=True, beta eligible=True.
- Peer valuation method: 1,121.42 per share (range 513.30-1,904.17).
- Sector and economic cycle context is detailed in the next section.

## Sector and economic cycle
- sector: Technology; macro: 10y-2y 0.17 (2026-12-18), HY spread 3.65 (2026-12-18); conditions source: production_live (ok_with_stale)
- No additional cyclical-position field recorded beyond the summary above.

## Macro dependencies, geopolitical and regulatory exposure, and material news
- Macro dependencies are quantified in the recursive dependency analysis below (shared factors, scenario contributions and isolated sensitivities); the summary here covers jurisdiction/rule exposure and news quality so those inputs are not duplicated.
### Geopolitical and regulatory exposure
- No sourced geopolitical/regulatory exposure recorded (a keyword mention alone is a lead, not an exposure; unknown jurisdiction share is refused, not zero).
- Geopolitical refusals: No explicit asset geography split was found; asset-weighted geopolitical exposure is refused, not zero..
- Monitoring triggers:
  - Asset geography not disclosed (company assets; source issuer filings and evidence corpus): next check — Next annual/interim filing geographic asset note or official company disclosure.
  - Undisclosed revenue geography remainder (1.6% of revenue (FY2025); source issuer geographic revenue disclosure): next check — Next filing with a complete geography table; reconcile the remainder before using jurisdiction weights.
- Narrative risk-evidence leads (leads only; not converted exposures without a dated rule + issuer link): RES_SEC_ASML_20F_2026-02-25_2_96d19245: Moreover, many of these risks may be exacerbated by global developments, such as wars, geopolitical tensions, inflation,…; RES_SEC_ASML_20F_2026-02-25_0_c1f7a37e: Tariffs also increase the cost for customers of importing our products, which could harm customer demand for our product…; RES_SEC_ASML_20F_2026-02-25_0_f0fb7980: As a result, the rule currently has no impact on our business operations . • China’s Rare Earth Controls: In 2025, China….
- Geopolitical limitations: Headquarters or domicile is not treated as a revenue, asset or operations geography split; only explicit geographic disclosures populate values.; Country risk premium is not computed here. Cost-of-capital country risk remains in valuation/inputs.py, whose assert_no_country_double_count guard refuses charging it in both cash… (+9 more).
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
  - scenario activated: 3 (quantitative scenario activated: 1)
  - affecting financial statements: 1
  - affecting valuation: 1
  - material inactive: 0
  - edges by blocked reason: direction_unknown=1; qualitative_no_coefficient=1
  - planner rounds: 1
  - inactive counts as recorded: material_inactive_dependencies=0
- Stopping reasons: Stop after the bounded requests or once the relevant disclosures and denominators are obtained.; Review already available shared conditions before acquiring additional macroeconomi…
- Shared-factor reuse: eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly; semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly; semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly (shared registry factors: 13; unique shared keys: 12; quantitative reuse: semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly); compiled active quantitative affecting valuation: 1.
- **revenue** ← semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Higher customer lithography tool use has contributed to ASML service and field-option sales; industry wafer output is an imperfect proxy for that use. [compiled active True; activated True; statements True; valuation True; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=-220.00, GLOBAL_CONTRACTION=-352.00, GLOBAL_STRONGER_GROWTH=220.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=-440.00; missing Quarterly service revenue and customer tool-use data; A validated mapping from industry wafer output to ASML tool utilization and revenue; Lag and backlog effects; evidence: RES_SEC_ASML_20F_2026-02-25_0_5da4551e, RES_SEC_ASML_6K_2026-10-14_0_19ec0386]
- **revenue** ← semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly via F_qualitative_only (unquantified/refused; direction -1/negative): Customer investment could affect purchases of ASML lithography systems, but the supplied excerpts do not establish a capex-to-revenue response. [compiled active True; activated True; statements False; valuation False; superseded by None; scenario contributions none; missing Quarterly semiconductor capex and ASML system orders and revenue; Backlog conversion and cancellation data; evidence: RES_SEC_ASML_20F_2026-02-25_0_ae97a50c, RES_SEC_ASML_20F_2026-02-25_2_884d3b3f]
- **operating_profit** ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly via F_qualitative_only (unquantified/refused; direction 0/ambiguous): ASML reports foreign-exchange risk and uses forward foreign-exchange contracts, but the supplied text does not establish the net EUR/USD profit direction. [compiled active True; activated True; statements False; valuation False; superseded by None; scenario contributions none; missing USD-denominated sales and costs; Hedge notionals, rates and maturities; A disclosed EUR/USD profit sensitivity; evidence: RES_SEC_ASML_20F_2026-02-25_1_4db7b2bf, RES_SEC_ASML_20F_2026-02-25_2_7ca58f86]
- Inactive / blocked dependencies, including material inactive dependencies (reasons and next evidence as recorded; activation is never faked):
  - **revenue** ← semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly: inactive reasons: none recorded; blocked reason: qualitative_no_coefficient (edge is qualitative/refused: no evidence-backed coefficient, so no numeric delta can be transmitted; qualitative no coefficient); next evidence: obtain a disclosed, derived or empirical coefficient (method A-D) or an explicitly labelled method-E assumption range; quantified=False, compiled_active=True, activated=True; missing: Quarterly semiconductor capex and ASML system orders and revenue; Backlog conversion and cancellation data.
  - **operating_profit** ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly: inactive reasons: none recorded; blocked reason: direction_unknown (no coefficient and direction is unknown/ambiguous; neither magnitude nor sign may be inferred; direction unknown); next evidence: resolve the transmission direction from mechanism/evidence; no numerical sign may be inferred while direction is unknown; quantified=False, compiled_active=True, activated=True; missing: USD-denominated sales and costs; Hedge notionals, rates and maturities; A disclosed EUR/USD profit sensitivity.
- Unquantified/qualitative dependencies:
  - operating_profit ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): ASML reports foreign-exchange risk and uses forward foreign-exchange contracts, but the supplied text does not establish the net EUR/USD profit direction.
  - operating_profit ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): ASML reports foreign-exchange risk and uses forward foreign-exchange contracts, but the supplied text does not establish the net EUR/USD profit direction.
  - operating_profit ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): ASML reports foreign-exchange risk and uses forward foreign-exchange contracts, but the supplied text does not establish the net EUR/USD profit direction.
  - operating_profit ← eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): ASML reports foreign-exchange risk and uses forward foreign-exchange contracts, but the supplied text does not establish the net EUR/USD profit direction.
  - revenue ← semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly (GLOBAL_INFLATION_SHOCK): Customer investment could affect purchases of ASML lithography systems, but the supplied excerpts do not establish a capex-to-revenue response.
- Isolated single-factor dependency sensitivities (generic overlays held at zero; one factor at a time):
  - semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly: evaluated; edges wafer_output_to_revenue; year-1 FCFF 13,151.88 → 13,128.97 (Δ -22.91); value/share 417.65 → 417.44 (Δ -0.21); dependency_only=True.
- Combined shared-scenario dependency valuation effects (labeled by actual transmission source):
  - GLOBAL_INFLATION_SHOCK: -1.58 per share (-0.4%), channels revenue_growth; ebit_margin; revenue; dependency_only=False; generic_overlay_applied=True; source generic_m51_dependency_schedule
  - SUPPLY_DISRUPTION: -4.20 per share (-1.0%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario
  - TARIFF_ESCALATION_PARTIAL_YEAR: -2.54 per share (-0.6%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario

## Cost of capital and terminal reliability
- Beta: selected 1.6945 (company input 1.8122; raw company beta 1.8320; source Yahoo Finance monthly adjusted close vs SPY; window monthly_5y; observations 59; correlation 0.666; reliability high).
- Beta selection: reliability-weighted beta: 85% raw beta 1.8320 + 15% peer_median_5y 1.6997; company beta reliability=high, correlation=0.6663951720377866, observations=59; uncertainty range: low=1.3492; base=1.6945; high=1.9967; basis=min/max across available monthly company windows and peer 5y betas; includes raw negative/noisy observations if present and is not clamped.
- WACC 12.1%; COE 12.1%; country CRP 0.0% (domicile-based country exposure (FMP profile country), not revenue-weighted; peer beta set from discovered peer profiles).
- Reliability: central_estimate_allowed_with_reliability_checks; WACC-terminal growth spread 9.1%; terminal share 52.9%; WACC +1pp value change 9.0%; g +0.5pp value change 1.9%; refusal reasons none.

## Forecast assumptions
- **capex_pct_revenue**: 4.5%, 4.5%, 4.5%, 4.0%, 4.0%, 4.0%, 4.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: No capacity plan or committed project schedule is supplied. The forecast includes both property and intangible investmen…; evidence: none. Source/rationale: The starting assumption is informed by supplied capex of EUR 1,760.1 and intangible capex of EUR 62.2. It assumes some continued capacity investment before mode… Mechanism: Facilities and equipment investment supports production capacity; capital intensity can decline as existing projects are completed and revenue grows.
- **cash_tax_rate**: 15.0%, 16.0%, 16.0%, 17.0%, 17.0%, 17.0%, 17.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Historical cash payments vary materially; tax attributes, future jurisdictional mix and payment schedules are unavailabl…; evidence: none. Source/rationale: The forecast starts near the supplied cash tax rate of 0.142 and allows for normalization rather than treating that observation as permanent. Mechanism: Cash taxes depend on taxable income, jurisdictional mix, incentives and payment timing.
- **dep_amort_pct_revenue**: 2.7%, 2.8%, 2.9%, 3.0%, 3.0%, 3.0%, 3.0%; provenance: AI independent forecast (independent_forecast); confidence: medium; uncertainty basis: Asset lives, project completion dates and the composition of intangible amortization are not supplied.; evidence: none. Source/rationale: The starting value is near the supplied depreciation and amortization of EUR 1,106.9 relative to revenue, with a modest increase as investment enters service. Mechanism: Depreciation follows the installed asset base with a lag; sustained capacity spending adds charges even as revenue grows.
- **ebit_margin**: 37.0%, 37.0%, 37.0%, 36.5%, 36.0%, 36.0%, 36.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: The supplied actuals lack a specified period and product mix; capacity utilization, pricing and future R&D requirements…; evidence: none. Source/rationale: The starting margin is close to the relationship between supplied operating income of EUR 16,419.9 and revenue of EUR 42,591.9, then moderates toward a more con… Mechanism: Scale and system mix can support margins, while research spending, manufacturing complexity and competitive or customer pricing pressure can offset operating le…
- **nwc_pct_incremental_revenue**: 20.0%, 20.0%, 18.0%, 18.0%, 16.0%, 16.0%, 16.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Shipment timing and advances can cause large annual swings. Define operating working capital consistently, including tre…; evidence: none. Source/rationale: Positive incremental investment reflects substantial historical inventory and receivables, partly offset by payables and customer advances. The declining path a… Mechanism: Higher production and deliveries tie up inventory and receivables, while supplier credit and customer prepayments reduce funding needs.
- **revenue_growth**: 12.7%, 7.0%, 6.0%, 5.0%, 5.0%, 4.0%, 4.0%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: low; uncertainty basis: structured-guidance operating driver forecast; uncertainty sources: structured guidance metric=revenue period=FY2026 commitment=revenue:FY2026; independent baseline forecast path (not guid…; operating-driver basis none ; sources structured guidance metric=revenue period=FY2026 commitment=revenue:FY2026; independent baseline forecast path (not guid…; evidence: RES_SEC_ASML_6K_2026-10-14_0_19ec0386. Source/rationale: Revenue growth sourced from comparable structured management guidance (revenue growth, revenue level, segment or KPI growth); historical driver trends are not e… Mechanism: structured-guidance operating driver path: revenue_growth_t taken from validated structured guidance
- **sbc_pct_revenue**: 0.6%, 0.6%, 0.6%, 0.6%, 0.6%, 0.6%, 0.6%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Future grant policy, headcount and award valuation are unavailable. This expense should not be added again if already in…; evidence: none. Source/rationale: The assumption is informed by 2024 stock-based compensation of EUR 172.6 on revenue of EUR 28,262.9. Mechanism: Equity compensation supports employee retention; a broadly stable revenue ratio assumes awards grow with the business.
- **share_dilution_pct**: 0.1%, 0.1%, 0.1%, 0.1%, 0.1%, 0.1%, 0.1%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Grant settlement, repurchase decisions and the starting diluted share count are unknown. SBC expense and share dilution…; evidence: none. Source/rationale: A small positive net dilution assumption is conservative relative to the historical decline in diluted shares from 398.0 in 2022 to 393.6 in 2024. It does not a… Mechanism: Employee equity issuance can increase diluted shares; repurchases may offset issuance but depend on capital allocation and available cash.
- Base forecast summary: year 1 revenue 48,015.5, EBIT 17,765.7, FCFF 13,151.9; final year revenue 64,940.6, EBIT 23,378.6, FCFF 18,355.2.
- Historical anchors for deviation checks: revenue CAGR 15.1%, operating margin average 32.8%, capex/revenue median 6.1%.
- Explicit deviations from history/peer anchors (material departures require a recorded mechanism or were reset to the anchor):
  - ebit_margin: reasons margin_37.0%_vs_peer_median_10.7%; mechanism present=True; path 37.0%, 37.0%, 37.0%, 36.5%, 36.0%, 36.0%, 36.0%; evidence: none.
  - nwc_pct_incremental_revenue: reasons nwc_17.7%_vs_historical_39.3%; mechanism present=False; path 20.0%, 20.0%, 18.0%, 18.0%, 16.0%, 16.0%, 16.0%; evidence: none.
- Economic-validation revisions applied to assumptions:
  - nwc_pct_incremental_revenue: action kept_but_flagged_unsubstantiated.
- Terminal assumptions: terminal growth 3.0%, terminal ROIC 25.0%, terminal margin 33.1%; terminal value share 52.9%.

## Scenario and sensitivity analysis
- **Deterministic base forecast** [`base`] — factor direction: generic/base; company outcome: **base**; value 417.65 (-68.9% vs market; Δ 0.00 vs base); type=base; company-level bear/bull: True; channels modeled none; omitted none; year1 revenue/EBIT 48,015.5/17,765.7; final revenue/EBIT 64,940.6/23,378.6.
- **Global contraction (shared macro scenario)** [`bear`] — factor direction: adverse_global_demand_activity; company outcome: **adverse_company_outcome**; value 415.04 (-69.1% vs market; Δ -2.61 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 47,635.7/16,910.7; final revenue/EBIT 64,940.6/23,378.6.
  - Scenario audit [bear]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 415.04; double-count eliminated -15.89/share; overlay channels retained margin_shift_y1; margin_shift_y2.
- **Global stronger growth (shared macro scenario)** [`bull`] — factor direction: favorable_global_demand_activity; company outcome: **favorable_company_outcome**; value 419.24 (-68.8% vs market; Δ 1.59 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 48,252.9/18,336.1; final revenue/EBIT 64,940.6/23,378.6.
  - Scenario audit [bull]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 419.24; double-count eliminated 9.79/share; overlay channels retained margin_shift_y1; margin_shift_y2.
- **Global inflation shock (shared macro scenario)** [`GLOBAL_INFLATION_SHOCK`] — factor direction: adverse_cost_inflation; company outcome: **adverse_company_outcome**; value 416.07 (-69.0% vs market; Δ -1.58 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 47,778.1/17,200.1; final revenue/EBIT 64,940.6/23,378.6.
  - Scenario audit [GLOBAL_INFLATION_SHOCK]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 416.07; double-count eliminated 0.04/share; overlay channels retained margin_shift_y1; margin_shift_y2.
- **Supply disruption (shared factor scenario)** [`SUPPLY_DISRUPTION`] — factor direction: adverse_supply; company outcome: **adverse_company_outcome**; value 413.45 (-69.2% vs market; Δ -4.20 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 47,589.6/17,132.2; final revenue/EBIT 64,364.6/23,171.2.
  - Scenario audit [SUPPLY_DISRUPTION]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 413.45; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1.
- **Tariff escalation (shared factor scenario)** [`TARIFF_ESCALATION_PARTIAL_YEAR`] — factor direction: adverse_tariffs; company outcome: **adverse_company_outcome**; value 415.11 (-69.1% vs market; Δ -2.54 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 47,802.5/17,447.9; final revenue/EBIT 64,652.6/23,274.9.
  - Scenario audit [TARIFF_ESCALATION_PARTIAL_YEAR]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 415.11; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1; margin_shift_y2.
- Scenario interpretation: shared macro scenarios are factor-direction scenarios with consistent factor realizations across companies; their company-level economic outcome depends on company exposures and may invert relative to the macro label (for example, an airline can benefit from lower oil prices in a global contraction). They are not mechanically reordered and are distinct from isolated single-factor sensitivities in the dependency section.

## Independent valuation ranges and methods
- Scenario/method range: low 413.45, base 417.65, high 1,121.42; basis: min/max of scenario values, applicable method outputs and claim-bound equity range; not a probability-weighted confidence interval.
- Determination sensitivity range: 374.91-475.49 (18 one-at-a-time perturbations; deterministic, not a statistical confidence interval).
- Combined plausible range (scenarios + methods + claim bounds + sensitivities): 374.91-1,121.42. Reconciliation: WACC/terminal/growth sensitivities span 374.91-475.49, extending the scenario/method range; the published low/high excludes discount-rate sensitivity by design and is reconciled here.
- Claim-bound endpoints (included in combined range): 417.65 to 417.65.
- consolidated_fcff_dcf (applicable=True): value 417.65; warnings none; refusal none
- multi_stage_fade_fcff (applicable=True): value 440.89; warnings none; refusal none
- peer_valuation (applicable=True): value 1,121.42; warnings none; refusal none

## Market-implied expectations and reverse valuation (reverse DCF)
- Internal valuation was frozen before external retrieval (frozen_before_external as recorded: True; freeze at 2026-12-25T13:25:03.012432Z; fingerprint `2a790672d762ae58becf44456893bee234a29095706b104fcd1446e60f24aaf3`); reverse DCF uses the observed market price only as a target after that freeze and never feeds back into internal assumptions.
- **implied revenue-growth shift**: no solution recorded (solved=False, no_solution=True); bounds -0.1500; 0.1500.
- **implied EBIT-margin shift**: no solution recorded (solved=False, no_solution=True); bounds -0.3500; 0.5000.
- **implied terminal growth**: 11.0% (target 1,344.08 per share; solved=True, solutions=0.1097); internal terminal growth 3.0%. Comparators from the same result: historical revenue CAGR 15.1%; historical operating margin average 32.8%.
- **implied WACC**: 5.6% (target 1,344.08 per share; solved=True, solutions=0.0562); internal WACC 12.1%. Comparators from the same result: historical revenue CAGR 15.1%; historical operating margin average 32.8%.
- Sensitivity tables recorded: wacc_terminal_growth; revenue_growth_ebit_margin (WACC x terminal growth and growth x margin grids in the result JSON).

## External analyst comparison — external cross-checks
- Frozen before external retrieval: True (freeze at 2026-12-25T13:25:03.012432Z); fingerprint `2a790672d762ae58becf44456893bee234a29095706b104fcd1446e60f24aaf3`.
- External target consensus n/a; internal vs external n/a; external grades consensus none.
- External-data warnings: FMP price-target unavailable: CircuitOpenError: circuit open for fmp; cooldown remaining 57.2s; FMP grades unavailable: CircuitOpenError: circuit open for fmp; cooldown remaining 57.1s; FMP analyst estimates unavailable: CircuitOpenError: circuit open for fmp; cooldown remaining 57.1s; Finnhub key not configured; recommendations not fetched.
- Use: external targets/grades are cross-check context only; they were retrieved after the internal freeze and never fitted back into internal assumptions or values.

## Economic validation, financial and management red flags
- Economic validation: material departures 2; revisions 1; peer medians (revenue_cagr: none; operating_margin: none; capex_pct_revenue: none); guidance evidence 1, capacity evidence 10, pricing 6, competitive 2.
- Forecast checks: 2 checks (implied_incremental_roic; reinvestment_growth_consistency); macro/sector checks: 1 checks (shared_conditions_used)
- 7.2E red-flag coverage: overall **partially_assessed** (assessed 36.8%; 38 applicable rules; counts fully_assessed=13; partially_assessed=1; insufficient_evidence=8; unassessed=16; not_applicable=20).
- Authoritative 7.2E findings by cause (financial-data-quality, business-durability, management/governance, model-uncertainty), with severity/confidence/materiality:
  - **reported_earnings_reliability**: findings 16, actionable 0, max severity none/immaterial; representative ACC_ACCRUALS: Cash-flow accrual ratio (NI-CFO)/TA = -0.060 (max 0.100).
  - **business_durability**: findings 8, actionable 0, max severity low/unknown; representative BUS_INDUSTRY_TEMPLATE: No industry template applied for semiconductors industry; diagnostic proposal emitted.
  - **capital_discipline**: findings 6, actionable 0, max severity none/immaterial; representative CAP_DEBT_BUYBACK: Buybacks not primarily debt-funded.
  - **management_and_governance**: findings 8, actionable 0, max severity none/unknown; representative GOV_BOARD_INDEPENDENCE: Board-independence data unavailable.
- Most severe individual findings:
  **BUS_INDUSTRY_TEMPLATE** [informational/low]: No industry template applied for semiconductors industry; diagnostic proposal emitted. (confidence low; materiality unknown)
  **ACC_ACCRUALS** [clear/none]: Cash-flow accrual ratio (NI-CFO)/TA = -0.060 (max 0.100). (confidence medium; materiality immaterial)
  **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
  **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 1.32 (min 0.85). (confidence medium; materiality immaterial)
  **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)
  **ACC_FCF_CONVERSION** [clear/none]: Free-cash-flow conversion (FCF/NI) = 1.15. (confidence medium; materiality immaterial)
- DUV system sales declined from 374 units in 2024 to 279 in 2025. [E12] _(evidence: RES_SEC_ASML_20F_2026-02-25_1_a735e2aa)_
- In 2025, favorable NXE mix and service sales supported gross margin, partly offset by the dilutive effect of EXE systems. [E14] _(evidence: RES_SEC_ASML_20F_2026-02-25_0_5da4551e)_
- ASML reported challenges expanding capacity, including dependence on suppliers' capacity and investment. [E9] _(evidence: RES_SEC_ASML_20F_2026-02-25_1_4db7b2bf)_
- ASML's October 2026 outlook called for full-year sales of €44 billion to €45 billion and gross margin around 56%. [E2] _(evidence: RES_SEC_ASML_6K_2026-10-14_0_19ec0386)_
- Supplementary legacy heuristic diagnostics (non-authoritative; superseded by 7.2E where both apply): cash_conversion=unknown; leverage=clear; capex_intensity=clear; evidence_keyword:risk_factor=flagged (+4 more)

## Confidence, uncertainty and evidence coverage
- Overall confidence: **medium** (57.2/100).
- financial_data_quality: medium (54.0/100) — valuation uses TTM income with annual cash-flow ratios; 2 unresolved claim/bridge items bounded/assumed; 8 subsequent filings captured
- model_uncertainty: medium (57.0/100) — 2 material forecast departures from history/peers; 1 forecasts revised/rejected by economic validation; 3 high-severity adversarial challenges; adversarial verdict: insufficient_evidence
- company_business_risk: medium (61.8/100) — business risk capped at 62 because only 37% of risk categories were assessed
- Dominant uncertainty inputs: input=wacc_plus_1pp; value_change_per_share=-37.43; input=revenue_growth_plus_1pp; value_change_per_share=19.38; input=ebit_margin_plus_1pp; value_change_per_share=11.64; input=terminal_growth_plus_50bp; value_change_per_share=8.0145; input=capex_minus_1pct_revenue; value_change_per_share=6.5080
- Attractiveness note: Valuation upside/downside vs price is reported separately and is not the same as confidence, business risk or data quality.
- Uncertainty interval note: Valuation range combines scenarios, method outputs, claim-bound adjustments and explicit AI/economic challenges; intervals widen rather than average incompatible theses.
- Evidence coverage: 103 records; kinds filing_excerpt=20; filing_fact=30; fred_series=4; market_profile_observation=1; peer_financial_metric=6; sec_company_fact=19; sec_company_fact_history=4; shared_condition=18; unique source URLs 16; sources/providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived) (+2 more).

## Research capability and eligibility statuses
- research_available: **True**
- financially_reconciled: **True**
- valuation_available: **True**
- conditional_valuation: **True**
- eligible_for_portfolio_risk_analysis: **False**
- eligible_for_valuation_driven_allocation: **False**
- manual_review_required: **True**
- Flags: redflag_coverage_insufficient; conditional_claim_bridge; adversarial_high_challenges:3; economic_validation_revisions; economic_validation:unsubstantiated_nwc_pct_incremental_revenue_departure
- Basis: required_actuals_present=True; interim_available=True; interim_source=issuer 6-K exhibit financial statements; interim_gap_with_newer_filing=False; annual_reconciliation_warnings=0; adequate_peer_basket=True; model_uncertainty=medium; financial_data_quality=medium

## Conditions that would invalidate the thesis
- After reconciliation, the forecast requires deliveries above demonstrated capacity or customer demand.
- Cash-flow projections rely on sustained customer advances or inventory reductions unsupported by contract and operating evidence.
- The forecast cannot be reconciled to consistent revenue, earnings and tax baselines.
- Assumption uncertainty requiring reset if evidence contradicts (revenue growth and margins): obtain evidence
- Assumption uncertainty requiring reset if evidence contradicts (free cash flow): lower confidence
- Evidence contradicting material assumption departures (ebit_margin, nwc_pct_incremental_revenue) would require assumption reset.
- Discovery of material unrecorded claims (minority_interest; preferred_stock) above bounded assumptions would lower equity value.

## Information still worth acquiring
- Remaining research questions: 3 (decision blockers first):
  - Quantify material economic dependencies and their transmission to statements and valuation.; reason: deferred_no_route; suggested next source/route: dependency_acquisition; decision_blocker=True; stage dependencies; evidence: RES_SEC_ASML_20F_2026-02-25_0_ae97a50c, RES_SEC_ASML_20F_2026-02-25_2_884d3b3f, RES_SEC_ASML_20F_2026-02-25_1_4db7b2bf, RES_SEC_ASML_20F_2026-02-25_2_7ca58f86.
  - Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.; reason: attempt_failed; suggested next source/route: news_verification: verify discovery leads via accessible primary evidence; decision_blocker=False; stage news; evidence: none.
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.; reason: attempt_failed; suggested next source/route: operating_driver_extraction: re-run extraction over refreshed evidence/KPI observations; decision_blocker=False; stage operating_drivers; evidence: RES_SEC_ASML_20F_2026-02-25_0_5da4551e, RES_SEC_ASML_6K_2026-10-14_0_19ec0386, RES_SEC_ASML_20F_2026-02-25_0_ae97a50c, RES_SEC_ASML_20F_2026-02-25_2_884d3b3f (+2 more).
- Unresolved material decision blockers: Quantify material economic dependencies and their transmission to statements and valuation..
- Material agenda: Quantify material economic dependencies and their transmission to statements and valuation. (attempted 1); Acquire and assess tariff, export-control, sanctions and regulatory exposure by jurisdiction. (attempted 0); Acquire forward quantitative management guidance and reconcile it with the forecast. (attempted 0); Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets. (attempted 1).
- Attempted acquisitions: 3 recorded; latest shown:
  - Quantify material economic dependencies and their transmission to statements and valuation.: route dependency_acquisition, outcome failed, new evidence 0, refusal dependency acquisition deferred: no additional AI rounds; remaining budget {'remaining_actions': 4, 'remaining_http_requests': 12, 'remainin….
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.: route operating_driver_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
  - Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.: route news_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
- Research-loop stopping reasons: all_gaps_resolved; depth_objectives_met; routes_unavailable; zero_yield.
- Research budget used: actions=3, http_requests=0, document_bytes=0, cost_eur=0.0; reported overrun: http_requests=0; document_bytes=0; cost_eur=0.00.
- Research-loop policy caps: objectives=decision_blockers; peers; news; max_actions=4; max_http_requests=12; max_document_bytes=32000000; max_ai_cost_eur=0.7500; max_actions_per_gap=1.

## Evidence, provenance, interventions and limitations
- Evidence register: 103 records; kinds filing_excerpt=20; filing_fact=30; fred_series=4; market_profile_observation=1; peer_financial_metric=6; sec_company_fact=19; sec_company_fact_history=4; shared_condition=18; shared_condition_event=1; unique source URLs 16; providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived); SEC EDGAR inline XBRL; SEC companyfacts + FMP profile.
- Source URLs sample: fixtures/real/conditions; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DCOILBRENTEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=20…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DEXUSEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DGS10&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12-2…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DTWEXBGS&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-1…; https://data.sec.gov/api/xbrl/companyfacts/CIK0000937966.json; https://data.sec.gov/submissions/CIK0000937966.json; https://financialmodelingprep.com/stable/profile?symbol=ACLS&apikey=REDACTED (+8 more)
- Interventions/fallbacks: horizon_from_business_economics:7y (independent of research depth); inline_xbrl_geography:9 geographies; beta_estimation:reliability-weighted beta: 85% raw beta 1.8320 + 15% peer_median_5y 1.6997; company beta reliability=high, correlation=0.6663951720377866, observations=59; inline_xbrl_evidence:30 records; adversarial_high_severity_challenges:3
- Limitations:
  - valuation_anchor_uses_ttm_income; cash-flow metrics carry explicit periods in metric_periods; annual-not-bridged:['capex', 'depreciation_amortization', 'operating_cash_flow', 'sbc']
  - Country risk premium exposure uses domicile as a single-country fallback unless stated otherwise; production revenue/asset geography mapping is not yet automated.
  - AI forecast assumptions are structurally and economically validated but remain analyst-reviewable estimates; adversarial challenges and stability dispersion widen uncertainty rather than guarantee correctness.
  - Generic pipeline currently supports operating companies with positive historical operating income; bank/REIT/insurer/negative-margin turnarounds are explicitly refused pending specialized assumption acquisition.
  - External analyst targets are consensus context only and are not used to change internal assumptions.
- Cache: warm_or_prepopulated (pre-existing 468, created files 468); HTTP totals requests=550; external_calls=152; retries=18; cache_hits=392; fresh_cache_hits=328; stale_cache_hits=64; AI usage calls=14; input_tokens=41326; output_tokens=10957; estimated_cost_usd=0.00; estimated_cost_eur=0.00.


## Run errors
None
