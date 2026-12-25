# Analysis run status

## Per-ticker status
| Ticker | Status | Reason | Independent research sections |
|---|---|---|---|
| ADBE | Conditional / diagnostic valuation | valuation was mathematically computed but is not publishable as an authoritative point estimate: conditional_valuation_not_publishable_as_point_estimate | source, business_model, financial_position, management_and_governance, management_guidance_and_accuracy, red_flags, ai_red_flag_claims, news_and_material_developments, geopolitical_and_regulatory_exposure, sector_and_cycle, synthesis_claims, ai_roles, unknowns, geopolitical_exposure_assessment |


# Consolidated Investment Research Comparison

| Ticker | Company | Price / ccy | Base value | Upside/(downside) | Global contraction / Base / Stronger growth (shared scenarios; company outcome varies) | WACC / COE (β) | TV % EV | Peer basket count | Quant. dep. edges | External target (internal vs target) | Claim status | Confidence | Data / Model / Business | Risk eligible | Allocation eligible | Manual review |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|---|
| ADBE | ADOBE INC. | 209.30 USD | n/a | 49.4% | 311.32 / n/a / 313.64 | 9.5% / 9.9% (β 1.10) | 66.6% | business_similarity:5, size_matched:5, direct_operating_competitors:7, economic_analogues:7, valuation_comparables:7, cost_of_capital_comparables:7, growth_similarity:5, capital_intensity_similarity:5 | 1 | 240.39 (30.1%) | refused | medium | medium / medium / medium | True | False | True |

**Notes:** Confidence is separate from business risk, data quality and investment attractiveness. All valuations are independent internal estimates frozen before external analyst retrieval; external targets are comparison context only and never feed back into assumptions. Conditional claim status means unresolved optional/senior claims are bounded in the range; refused means an unbounded claim prevented point-estimate publication.



## Shared-factor reuse verification

- Companies analyzed: ADBE
- Companies with shared-factor registry: 1; common registry factor IDs: 12
- Shared scenario factor paths common to 1 companies: brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly; company_ferrari_shipment_volume.quarterly_shipments.global.standard.count.none.quarterly.quarterly; enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly; eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly; jet_fuel_crack_spread.price.global.standard.usd_per_bbl.usd.spot.quarterly; semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly; semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly; top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly (+4 more)
- Quantitative edge factor reuse across companies: none
- Verification note: Shared-factor registry IDs and shared scenario paths are necessary but NOT sufficient evidence of quantitative integration. Quantitative transmission is verified separately through compiled active edges, financial-statement effects, isolated-factor schedules without generic overlays, and actual valuation scenario audits. If registry IDs match but no factor appears in quantitative_valuation_transmission_reused_across_companies, the shared factor was not demonstrated to transmit numerically into valuation for multiple companies.

---

# Investment Research Report — ADOBE INC. (ADBE)

**As of:** 2026-12-20T23:59:59Z | **Price:** 209.30 USD | **Valuation currency:** USD | **Base intrinsic value:** n/a | **Upside/(downside):** 49.4% | **Confidence:** medium
**Point-in-time observation:** market snapshot 2026-12-24T20:50:51.461591Z (quote_retrieved_after_requested_cutoff); requested cutoff 2026-12-20T23:59:59Z
**Research depth:** quick | **Horizon:** 6 years | **Frozen fingerprint:** `c6b1858231514ef173c8ecf6ea2ed00a4bd2bd3fcd958b6e935ae9f8320df5f1`
**Analysis status:** Conditional / diagnostic valuation — valuation was mathematically computed but is not publishable as an authoritative point estimate: conditional_valuation_not_publishable_as_point_estimate | **Financial freshness:** newer_earnings_release_incorporated_preliminary (anchor 2026-11-27) | **Red-flag coverage:** 30.8%

## Executive investment thesis — executive conclusion
**Point estimate refused:** conditional_valuation_not_publishable_as_point_estimate; conditional analytic value 312.74 is withheld from publication pending bounded data.
- Revenue rose approximately 12.5% year over year in the first nine months of FY2026, while operating income rose approximately 8.8%. _(evidence: RES_SEC_ADBE_10Q_2026-09-22_0_cba2c555)_
- Management forecasts FY2027 revenue of $27.9 billion to $28.1 billion and ending ARR growth of approximately 3%. _(evidence: EARN_0000796343-26-000177)_
- Subtracting management's estimated $520 million contribution from the extra fiscal week gives an illustrative FY2027 revenue range of $27.38 billion to $27.58 billion, not a company forecast. _(evidence: EARN_0000796343-26-000177)_
- Management expects FY2027 Creativity subscription revenue to be relatively flat, Productivity to grow in the high single digits, and CXO to grow in the low double digits. _(evidence: EARN_0000796343-26-000177)_
- FY2027 guidance assumes approximately 365 million diluted shares for the year, versus approximately 380 million for the first quarter. _(evidence: EARN_0000796343-26-000177)_

### Strongest counter-thesis
No proposed forecast is supplied. Sustaining growth and cash conversion cannot be established from subscription revenue and backlog alone, particularly without retention, delivery-cost and period-aligned cash-flow evidence.
- **high risk — revenue_growth:** Nine-month revenue grew from $17,575m to $19,776m, or 12.5%, but the evidence does not establish whether that pace is sustainable.
- **high risk — forecast_starting_point:** The supplied $26,642m revenue and $9,428m operating-income figures differ from the audited annual anchor of $23,769m and $8,706m; their period alignment is not explicit.
- **medium risk — ebit_margin:** Subscription delivery costs rose from $1,505m to $1,759m in the supplied nine-month comparison, faster than subscription revenue.
- **medium risk — working_capital:** The $7,030m deferred-revenue balance and $22,520m RPO do not by themselves establish future cash inflows or revenue timing.

## Current financial position — financial statement analysis
- SEC anchor period: 2025-11-28 (`unaudited_preliminary_annual_results_from_earnings_release`); reporting currency USD; valuation currency USD.
- Revenue 26,642.0; operating income 9,428.0; net income 7,284.0; operating cash flow 10,806.0; capex 179.0; total debt 6,210.0; cash & investments 6,595.0; equity 11,623.0.
- Margins/ratios: operating margin n/a; net margin 27.3%; FCF margin n/a; capex/revenue 0.7%; debt/assets 21.1%.
- Interim/TTM reconciliation: available=True, latest quarter=2026-11-27, TTM revenue=26,642.0, TTM operating income=9,428.0, TTM supersedes annual=True; subsequent filings captured=13.
- Annual SEC/FMP reconciliation: revenue SEC 23,769.0 vs FMP 26,642.0 [warning]; operating_income SEC 8,706.0 vs FMP 9,428.0 [warning]; net_income SEC 7,130.0 vs FMP 7,293.0 [pass]; capex SEC 179.0 vs FMP 230.0 [warning]; depreciation_amortization SEC 818.0 vs FMP 810.0 [pass]
- Alternative-source claim fills: minority_interest=0.0 (FMP balance sheet); finance_lease_liabilities=451.0 (FMP balance sheet); nonoperating_assets=0.0 (FMP balance sheet)
- FX translation: None 1.0 (same_currency, observation None); ADS/listing ratio estimate 1.0 (estimated_from_sec_shares_vs_market_cap_and_price).
- Claim bridge: base assumes unresolved items zero, marked conditional; bounded equity range 312.74-312.74 per share (claim upper bound 0.0 USD_m; omitted-asset bound 0.0).
- Unresolved/bounded claim items: lease_claim. Method: Unresolved optional/senior claims assumed zero in reported analytic point value; bounded range deducts peer-derived upper bounds or explicit zero bounds only (stale observations are never treated as conservative bounds) and adds bounded omitted investment assets; unbounded items trigger refusal.
  - lease_claim (claim): bound 0.0 — all 7 comparable peers that report lease_claim report an explicit zero; peer-evidence zero bound

## Business model and economic engine
- Classification: **subscription-based recurring revenue business**; canonical archetype: software_saas; business tags: subscription.
- Classification confidence: 0.70; secondary archetypes: none; ambiguity: none.
- Descriptive business fields: description: Adobe Inc. stands as a prominent global software provider, delivering a diverse range of solutions. Its operations are structured into three primary business divisions: Digital Media, Digital Experience, and Publishing a…; sector: Technology; industry: Application software; summary: Adobe sells creative and document-productivity products and services to individuals, businesses and enterprises. It also provides consulting, customer-success, support and learning services. Subscriptions generated $19.1….
- Adobe sells creative and document-productivity products and services to individuals, businesses and enterprises. It also provides consulting, customer-success, support and learning services. _(evidence: RES_SEC_ADBE_10K_2026-01-15_2_11401e5c, RES_SEC_ADBE_10K_2026-01-15_0_715f687a)_
- Subscriptions generated $19.196 billion, or approximately 97.1%, of revenue in the first nine months of FY2026. _(evidence: RES_SEC_ADBE_10Q_2026-09-22_0_cba2c555)_
- In that nine-month period, services and other revenue was $334 million against $367 million of associated cost of revenue. _(evidence: RES_SEC_ADBE_10Q_2026-09-22_0_cba2c555)_
- Adobe reported $27.50 billion of total annualized recurring revenue exiting Q3 FY2026. It expects approximately 3% ending ARR growth in FY2027. _(evidence: EARN_0000796343-26-000147, EARN_0000796343-26-000177)_
- Revenue streams / segments named in sourced evidence: Digital Media; Digital Experience; Publishing And Advertising; Digital Media (74.3% share); Digital Experience (24.7% share); Publishing And Advertising (1.1% share).

## Segment economics
- Segmentation approach: **sum_of_the_parts** (reason: multi_segment_reconciled); multi-business company handled on a sum-of-the-parts approach.
  - Digital Media: revenue=17,649.0; basis enterprise_value; method segment_placeholder_requires_multiple; source segments_from_evidence; evidence: none.
  - Digital Experience: revenue=5,864.0; basis enterprise_value; method segment_placeholder_requires_multiple; source segments_from_evidence; evidence: none.
  - Publishing And Advertising: revenue=256.0; basis enterprise_value; method segment_placeholder_requires_multiple; source segments_from_evidence; evidence: none.
- Reconciliation to consolidated: consolidated revenue 23,769.0, segment revenue sum 23,769.0, unallocated revenue 0.0; issues: none.
- Segmentation limitation: segment part values are placeholders pending segment-specific multiples; corporate costs/minorities/taxes are deducted once in the parent bridge
- Segment financials — Digital Media: revenue 17,649.0; evidence: none.
- Segment financials — Digital Experience: revenue 5,864.0; evidence: none.
- Segment financials — Publishing And Advertising: revenue 256.0; evidence: none.

## Geographic exposure
- Asia Pacific (revenue): 14.1% of consolidated revenue; period FY2025; status reported_share; evidence: none.
- EMEA (revenue): 26.5% of consolidated revenue; period FY2025; status reported_share; evidence: none.
- Rest of Americas (revenue): 6.7% of consolidated revenue; period FY2025; status reported_share; evidence: none.
- United States (revenue): 52.7% of consolidated revenue; period FY2025; status reported_share; evidence: none.
- Geography coverage: revenue geography known=True, assets geography known=False, disclosed share covered=100.0%, undisclosed remainder=0.0% (remainder is undisclosed, not allocated and not zero exposure).

## Accounting quality
- Bridge: archetype software (canonical software_saas); disposition: not applied on available evidence; applies_to_forecast=False.
- Bridge detail: tangible capex 179.0; capitalized intangible capex 0.0; reinvestment gap vs D&A -587.0; reported D&A 766.0.
- FCFF verification: status not_applicable; year-1 FCFF delta n/am, total FCFF delta n/am; note: bridge does not adjust forecast cash flows.
- Limitation: none recorded beyond the disposition above; 'no adjustment required' is distinguished from 'unavailable' by the limitation field (present = unavailable/refused, absent with a general/zero-investment bridge = no adjustment required).
- Accounting-related red-flag findings:
- **ACC_ACCRUALS** [clear/none]: Cash-flow accrual ratio (NI-CFO)/TA = -0.098 (max 0.100). (confidence medium; materiality immaterial)
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 1.41 (min 0.85). (confidence medium; materiality immaterial)
- **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)

## Operating KPIs and historical evolution
- Extraction: available=True; driver_count=3; discovered kinds: capex; revenue; rpo; subscription_revenue; counts: financial_observations=1; operating_kpis=3; drivers=3; economic_drivers=2; reconciled_identities=0; quantified_dependencies=0.
- Drivers (ordered by KPI, then period, so historical evolution is visible; validated ≠ partial/refused):
- **capex** (capex): 179.00 millions USD; period 2025-11-28 (annual); basis period; segment company/unstated; status **partial**; evidence: FACT_ADBE_CAPEX. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **revenue** (revenue): 26,642.00 millions USD; period 2025-11-28 (annual); basis period; segment company/unstated; status **partial**; evidence: FACT_ADBE_REVENUE. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **revenue** (revenue): 6,620.00 millions USD; period 2026-12-31 (quarterly); basis period; segment company/unstated; status **qualitative**; evidence: EARN_0000796343-26-000109. Limitation: period_end 2026-12-31 is after as_of 2026-12-20; forward-dated values are not historical operating drivers; driver scope is consolidated/unknown for a multi-segment issuer; segment…
- **rpo** (remaining performance obligations): 22,520.00 millions USD; period 2025-11-28; basis period; segment company/unstated; status **partial**; evidence: XBRL_ADBE_RPO_US_GAAP_REVENUEREMAININGPERFORMANCEOBLIGATION_NONE_2025_C7356CAE. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **rpo** (remaining performance obligations): 22,160.00 millions USD; period 2026-08-28; basis period; segment company/unstated; status **partial**; evidence: XBRL_ADBE_RPO_US_GAAP_REVENUEREMAININGPERFORMANCEOBLIGATION_NONE_2026_5FBBF2DD. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **subscription_revenue** (subscription revenue): n/a currency USD; period 2026-12-31 (annual); basis period; segment company/unstated; status **refused**; evidence: EARN_0000796343-26-000109, EARN_0000796343-26-000147. Limitation: contradictory values/currencies for subscription_revenue in consolidated for period 2026-12-31: values [1.821e+10, 1.8242e+10, 1870000000, 1930000000, 4610000000, 4665000000, 74400…
- **subscription_revenue** (subscription revenue): 6,390.00 millions USD; period 2027-12-31; basis period; segment company/unstated; status **qualitative**; evidence: RES_8K_ADBE_2026-12-09_0_253b1fbf. Limitation: period_end 2027-12-31 is after as_of 2026-12-20; forward-dated values are not historical operating drivers; driver scope is consolidated/unknown for a multi-segment issuer; segment…
- Two-factor volumexprice pairs: none recorded (no reconciled pair is asserted).
- Driver coverage: multi_segment=True, complete=False, coverage_fraction=0.0%, scope=segment; segments: segment=Digital Media; revenue=17,649.00; has_validated_pair=False; segment=Digital Experience; revenue=5,864.00; has_validated_pair=False; segment=Publishing And Advertising; revenue=256.00; has_validated_pair=False.
- Driver refusals (refused/partial values are never rewritten as zero):
  - extraction: contradictory_values (evidence: EARN_0000796343-26-000109, EARN_0000796343-26-000147).
- Operating-driver limitations: no two-factor pair reconciles to reported segment revenue within the 5% tolerance; multi-segment revenue coverage is incomplete (0.0%); a company-level quantitative driver path is refused; some parsed drivers are qualitative (period/basis/scope not explicit) and are excluded from quantitative reconciliation (+2 more).

## Management quality and governance
- Management quality (guidance track-record based, where recorded): **unknown**. Unknown is not healthy or positive; it means execution/governance quality could not be inferred from the available like-for-like evidence.
- Basis: unknown: fewer than 3 commitments have a like-for-like realised actual; management execution quality is not inferred from too little evidence
- Guidance track record behind the verdict: evaluated=0, hits=0, misses=0, hit_rate=n/a.
- For the first nine months of FY2026, revenue rose 12.5% to $19.776 billion, while operating income rose 8.8% to $7.010 billion; operating margin declined from 36.7% to 35.4%. _(evidence: RES_SEC_ADBE_10Q_2026-09-22_0_cba2c555)_
- Nine-month operating cash flow rose to $7.646 billion from $6.871 billion. After property and equipment purchases, it was $7.466 billion, versus $6.726 billion a year earlier. _(evidence: RES_SEC_ADBE_10Q_2026-09-22_1_cd73af3e)_
- Stock-based compensation was $1.582 billion in the first nine months of FY2026, up from $1.453 billion. _(evidence: RES_SEC_ADBE_10Q_2026-09-22_1_cd73af3e)_
- Management targets FY2027 revenue of $27.90 billion–$28.10 billion and approximately $11 billion of operating cash flow. The revenue forecast includes approximately $520 million from an extra fiscal week. _(evidence: EARN_0000796343-26-000177, RES_8K_ADBE_2026-12-09_0_253b1fbf)_
- For FY2027, management expects ending ARR growth of approximately 3%, relatively flat Creativity subscription revenue, high-single-digit Productivity growth and low-double-digit CXO growth. _(evidence: EARN_0000796343-26-000177)_
- Governance/management red-flag findings:
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **IND_SOFTWARE_SBC** [clear/none]: Stock-based compensation 8.2% of revenue (prior 8.5%, change -0.4%; max 10%). (confidence medium; materiality immaterial)
- **GOV_BOARD_INDEPENDENCE** [unknown/none]: Board-independence data unavailable. (confidence medium; materiality unknown)
- **GOV_COMPENSATION** [unknown/none]: Compensation vs shareholder-outcome data unavailable. (confidence medium; materiality unknown)
- **GOV_EXEC_TURNOVER** [unknown/none]: Executive-turnover coverage unavailable. (confidence medium; materiality unknown)
- Governance/guidance evidence IDs: RES_SEC_ADBE_10K_2026-01-15_0_d5831a6d, EARN_0000796343-26-000109, EARN_0000796343-26-000147, EARN_0000796343-26-000177, RES_8K_ADBE_2026-12-09_0_253b1fbf

## Management guidance history and credibility
- Guidance/outlook evidence records: 3; IDs: EARN_0000796343-26-000109, EARN_0000796343-26-000147, EARN_0000796343-26-000177; commitments recorded: 45.
- arr_growth FY2026: 0.1020-0.1020 (midpoint 0.1020) pct USD; basis yoy; status pending; source evidence: EARN_0000796343-26-000109.
- diluted_share_count FY2026: 399.00-399.00 (midpoint 399.00) m; basis reported; status pending; source evidence: EARN_0000796343-26-000109.
- eps FY2026: 17.90-18.00 (midpoint 17.95) usd USD; basis reported; status pending; source evidence: EARN_0000796343-26-000109.
- eps FY2026: 24.35-24.45 (midpoint 24.40) usd USD; basis reported; status pending; source evidence: EARN_0000796343-26-000109.
- operating_margin FY2026: 0.4500-0.4500 (midpoint 0.4500) pct USD; basis reported; status pending; source evidence: EARN_0000796343-26-000109.
- revenue FY2026: 26,500.00-26,600.00 (midpoint 26,550.00) m USD; basis reported; status pending; source evidence: EARN_0000796343-26-000109.
- subscription_revenue FY2026: 7,440.00-7,480.00 (midpoint 7,460.00) m USD; basis reported; status pending; source evidence: EARN_0000796343-26-000109.
- subscription_revenue FY2026: 18,210.00-18,270.00 (midpoint 18,240.00) m USD; basis reported; status pending; source evidence: EARN_0000796343-26-000109.
  - (+37 more commitments in the result JSON.)
- Credibility: withheld; evaluation counts: evaluated=0, hits=0, misses=0, hit_rate=n/a, directionally_correct=0. Credibility is withheld (not zero) until enough like-for-like realised commitments have been evaluated.
- Guidance vs internal model: agree=1, differ=0, incomparable=21, total=22, material_differences=0, unresolved_differences=0 (guidance never overrides the model).
  - incomparable — diluted_share_count Q42026: model n/a vs guidance 389.00-389.00; reason: quarterly guidance period cannot be compared with annual model assumptions.
  - incomparable — eps Q42026: model n/a vs guidance 4.6500-4.7000; reason: quarterly guidance period cannot be compared with annual model assumptions.
  - incomparable — eps Q42026: model n/a vs guidance 6.3000-6.3500; reason: quarterly guidance period cannot be compared with annual model assumptions.
  - incomparable — revenue Q42026: model n/a vs guidance 6,800.00-6,850.00; reason: quarterly guidance period cannot be compared with annual model assumptions.
  - incomparable — subscription_revenue Q42026: model n/a vs guidance 1,930.00-1,950.00; reason: quarterly guidance period cannot be compared with annual model assumptions.
  - incomparable — subscription_revenue Q42026: model n/a vs guidance 4,665.00-4,695.00; reason: quarterly guidance period cannot be compared with annual model assumptions.
- Guidance limitations: guidance credibility withheld: 0 evaluated commitment(s) (of 29 eligible), fewer than 3 commitments with like-for-like realised actuals were evaluated; 45 commitment(s) were not evaluated against a realised actual (pending period, missing like-for-like actual, or incompatible definition) and are excluded from the hit rate; 15 non-GAAP/custom-accounting-basis commitment(s) are retained as observations but excluded from the hit rate, reported-basis anchors and model comparison.

## Competitive positioning and Peer comparisons
- Discovery method: SEC EDGAR SIC Atom inactive/active filer listing + SEC company_tickers CIK mapping + FMP profile business/industry/size similarity; no valuation multiples used for selection (selection does not use observed valuation multiples as economic evidence).
- Candidates considered: 16
- Adobe reported one segment in its Q3 FY2026 filing. Starting in FY2027, it plans to report subscription revenue across Creativity, Productivity and CXO; the evidence does not establish these as reportable segments. _(evidence: RES_SEC_ADBE_10Q_2026-09-22_2_fe629f6f, EARN_0000796343-26-000177)_
- Subscription revenue was $19.20 billion, or approximately 97% of total revenue, in the first nine months of FY2026. _(evidence: RES_SEC_ADBE_10Q_2026-09-22_0_cba2c555)_
- Adobe's Digital Media products serve creative professionals, businesses and consumers across content creation and document workflows. _(evidence: RES_SEC_ADBE_10K_2026-01-15_2_11401e5c)_
- AI-first ARR exceeded $500 million in Q2 FY2026. Total ARR rose from $27.10 billion at Q2-end to $27.50 billion at Q3-end; the Q2 total included approximately $480 million from Semrush. _(evidence: EARN_0000796343-26-000109, EARN_0000796343-26-000147)_
- **business_similarity:** included APPF; ALRM; AMPL; ALKT; API (count 5, adequate=True); median EV/EBITDA 41.4x, EV/EBIT 32.0x, P/E 37.8x, revenue CAGR 19.7%, operating margin 0.0%, capex/revenue 1.6%.
- **size_matched:** included APPF; ACIW; APPN; ALRM; AMPL (count 5, adequate=True); median EV/EBITDA 41.4x, EV/EBIT 32.0x, P/E 38.2x, revenue CAGR 18.5%, operating margin 13.2%, capex/revenue 0.7%.
- **direct_operating_competitors:** included ACIW; ALKT; ALRM; AMPL; API (+2 more) (count 7, adequate=True); median EV/EBITDA 41.4x, EV/EBIT 32.0x, P/E 37.8x, revenue CAGR 18.5%, operating margin 0.1%, capex/revenue 1.2%.
- **economic_analogues:** included ACIW; ALKT; ALRM; AMPL; API (+2 more) (count 7, adequate=True); median EV/EBITDA 41.4x, EV/EBIT 32.0x, P/E 37.8x, revenue CAGR 18.5%, operating margin 0.1%, capex/revenue 1.2%.
- **valuation_comparables:** included ACIW; ALKT; ALRM; AMPL; API (+2 more) (count 7, adequate=True); median EV/EBITDA 41.4x, EV/EBIT 32.0x, P/E 37.8x, revenue CAGR 18.5%, operating margin 0.1%, capex/revenue 1.2%.
- **cost_of_capital_comparables:** included ACIW; ALKT; ALRM; AMPL; API (+2 more) (count 7, adequate=True); median EV/EBITDA 41.4x, EV/EBIT 32.0x, P/E 37.8x, revenue CAGR 18.5%, operating margin 0.1%, capex/revenue 1.2%.
- **growth_similarity:** included ACIW; ALRM; APPN; AMPL; API (count 5, adequate=True); median EV/EBITDA 123.9x, EV/EBIT 16.5x, P/E 30.9x, revenue CAGR 10.4%, operating margin 0.1%, capex/revenue 1.2%.
- **capital_intensity_similarity:** included APPF; ACIW; APPN; API; ALRM (count 5, adequate=True); median EV/EBITDA 27.4x, EV/EBIT 32.0x, P/E 37.8x, revenue CAGR 10.4%, operating margin 13.2%, capex/revenue 0.7%.
- Economic-similarity verdict counts: pass=7; fail=0; insufficient_evidence=0 (pass required for peer-multiple use; fail excluded from both multiple and beta use).
  - ACIW (ACI Worldwide, Inc.): period 2025-12-31, US_GAAP, revenue 1,759.8 USD_m, op margin 18.7%, EV/EBITDA 11.8x, EV/EBIT 15.3x, P/E 19.5x, period drift 33d, warnings none; similarity **pass** (independent_description_evidence; industry_match=0.0%; sector_match=100.0%; description_token_overlap=0.1493; sic_exact=100.0%; size_similarity=0.3671); peer-multiple eligible=True, beta eligible=True.
  - ALKT (Alkami Technology, Inc.): period 2025-12-31, US_GAAP, revenue 443.6 USD_m, op margin -12.1%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 33d, warnings none; similarity **pass** (independent_description_evidence; industry_match=100.0%; sector_match=100.0%; description_token_overlap=0.1158; sic_exact=100.0%; size_similarity=0.1041); peer-multiple eligible=True, beta eligible=True.
  - ALRM (Alarm.com Holdings, Inc.): period 2025-12-31, US_GAAP, revenue 1,011.2 USD_m, op margin 13.2%, EV/EBITDA 13.4x, EV/EBIT 16.5x, P/E 24.0x, period drift 33d, warnings none; similarity **pass** (independent_description_evidence; industry_match=100.0%; sector_match=100.0%; description_token_overlap=0.1465; sic_exact=100.0%; size_similarity=0.2945); peer-multiple eligible=True, beta eligible=True.
  - AMPL (Amplitude, Inc.): period 2025-12-31, US_GAAP, revenue 343.2 USD_m, op margin 0.0%, EV/EBITDA 234.5x, EV/EBIT n/ax, P/E n/ax, period drift 33d, warnings none; similarity **pass** (independent_description_evidence; industry_match=100.0%; sector_match=100.0%; description_token_overlap=0.1224; sic_exact=100.0%; size_similarity=0.2386); peer-multiple eligible=True, beta eligible=True.
  - API (Agora, Inc.): period 2025-12-31, US_GAAP, revenue 141.1 USD_m, op margin -6.7%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E 37.8x, period drift 33d, warnings none; similarity **pass** (independent_description_evidence; industry_match=100.0%; sector_match=100.0%; description_token_overlap=0.0917; sic_exact=100.0%; size_similarity=0.00); peer-multiple eligible=True, beta eligible=True.
  - APPF (AppFolio Inc.): period 2025-12-31, US_GAAP, revenue 950.8 USD_m, op margin 16.1%, EV/EBITDA 41.4x, EV/EBIT 47.5x, P/E 52.3x, period drift 33d, warnings none; similarity **pass** (independent_description_evidence; industry_match=100.0%; sector_match=100.0%; description_token_overlap=0.1100; sic_exact=100.0%; size_similarity=0.4783); peer-multiple eligible=True, beta eligible=True.
  - APPN (Appian Corporation): period 2025-12-31, US_GAAP, revenue 726.9 USD_m, op margin 0.1%, EV/EBITDA 397.9x, EV/EBIT 6,738.7x, P/E 3,284.9x, period drift 33d, warnings none; similarity **pass** (independent_description_evidence; industry_match=0.0%; sector_match=100.0%; description_token_overlap=0.0969; sic_exact=100.0%; size_similarity=0.3483); peer-multiple eligible=True, beta eligible=True.
- Peer-discovery refusals: financial_acquisition_failed:MissingDataError:HTTP 404 missing data from https://data.sec.gov/api/xbrl/companyfacts/CIK0001971975.json; no_annual_filing_before_as_of.
- Peer valuation method: 334.48 per share (range 294.98-1,031.91).
- Sector and economic cycle context is detailed in the next section.

## Sector and economic cycle
- sector: Technology; macro: CPI YoY 0.04% (2026-11-01), core CPI YoY 0.03% (2026-11-01), unemployment 4.00% (2026-11-01); conditions source: production_live (ok_with_stale)
- No additional cyclical-position field recorded beyond the summary above.

## Macro dependencies, geopolitical and regulatory exposure, and material news
- Macro dependencies are quantified in the recursive dependency analysis below (shared factors, scenario contributions and isolated sensitivities); the summary here covers jurisdiction/rule exposure and news quality so those inputs are not duplicated.
### Geopolitical and regulatory exposure
- No sourced geopolitical/regulatory exposure recorded (a keyword mention alone is a lead, not an exposure; unknown jurisdiction share is refused, not zero).
- Geopolitical refusals: No explicit asset geography split was found; asset-weighted geopolitical exposure is refused, not zero..
- Monitoring triggers:
  - Asset geography not disclosed (company assets; source issuer filings and evidence corpus): next check — Next annual/interim filing geographic asset note or official company disclosure.
- Narrative risk-evidence leads (leads only; not converted exposures without a dated rule + issuer link): RES_SEC_ADBE_10K_2026-01-15_0_8b915ebb: If we fail to plan infrastructure capacity appropriately and expand it proportionally with the needs of our customer and…; RES_SEC_ADBE_10K_2026-01-15_1_cdcbe70e: Such a strain on our infrastructure capacity may subject us 20 Table of Contents to regulatory and customer notification…; RES_SEC_ADBE_10K_2026-01-15_0_da74e0dc: Disclosure Regarding Foreign Jurisdictions That Prevent Inspections 87 PART III Item 10. Directors, Executive Officers a….
- Geopolitical limitations: Headquarters or domicile is not treated as a revenue, asset or operations geography split; only explicit geographic disclosures populate values.; Country risk premium is not computed here. Cost-of-capital country risk remains in valuation/inputs.py, whose assert_no_country_double_count guard refuses charging it in both cash… (+8 more).
### Material company news
- News verdict counts: verified=3; single_source=0; discovery_only=1; conflicting=0; irrelevant=0; stale=0; unknown=0 (headlines/discovery items are leads, not verified facts).
- Material events shown: 4 material (verified=3, single-source/discovery=1); only material, issuer-matched events are listed below — single-source/discovery items remain leads.
- **Adobe Raises FY26 Total Revenue and Non-GAAP EPS Targets.** (2026-06-11; freshness current): verdict verified_event, relevance material, independent sources 1, corroboration single_source; evidence: EARN_0000796343-26-000109.
- **“Adobe delivered double-digit revenue and EPS growth in Q3 and we're raising full year revenue and EPS targets,” said Steve Day, senior vice president and inter…** (2026-09-10; freshness current): verdict verified_event, relevance material, independent sources 1, corroboration single_source; evidence: EARN_0000796343-26-000147.
- **“In FY27, we will invest behind our highest-priority AI and growth initiatives while maintaining financial discipline and targeting approximately $11 billion in…** (2026-12-09; freshness current): verdict verified_event, relevance material, independent sources 1, corroboration single_source; evidence: EARN_0000796343-26-000177.
- **• CXO subscription revenue was $6.39 billion, which represents 18% year-over-year growth, or 17% in constant currency.** (2026-12-09; freshness current): verdict discovery_only, relevance material, independent sources 0, corroboration none; evidence: RES_8K_ADBE_2026-12-09_0_253b1fbf.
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
  - edges by blocked reason: direction_unknown=2
  - planner rounds: 1
  - inactive counts as recorded: material_inactive_dependencies=0
- Stopping reasons: Stop after the bounded requests if material dependencies have been quantified or identified as undisclosed.; Do not infer company-specific elasticities from macroeconomic series, q…
- Shared-factor reuse: enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly; us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily; usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (shared registry factors: 13; unique shared keys: 12; quantitative reuse: enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly); compiled active quantitative affecting valuation: 1.
- **revenue** ← enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Changes in enterprise software demand may affect sales of Adobe products and services, although revenue recognition and non-enterprise customers complicate the relationship. [compiled active True; activated True; statements True; valuation True; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=-135.20, GLOBAL_CONTRACTION=-270.40, GLOBAL_STRONGER_GROWTH=202.80, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing Enterprise revenue and bookings by product and geography; Historical enterprise demand and Adobe revenue or bookings series; Contract duration and revenue-recognition lag; evidence: RES_SEC_ADBE_10K_2026-01-15_1_5e44b691, RES_SEC_ADBE_10Q_2026-09-22_0_cba2c555]
- **revenue** ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly via F_qualitative_only (unquantified/refused; direction 0/ambiguous): Foreign exchange may affect Adobe, but the supplied derivative sensitivity excerpt does not establish a broad-dollar-to-revenue exposure. [compiled active True; activated True; statements False; valuation False; superseded by None; scenario contributions none; missing Revenue by billing currency and geography; Constant-currency revenue reconciliation; Relevant hedge design and timing; evidence: RES_SEC_ADBE_10K_2026-01-15_1_b2d0ff54]
- **net_income** ← us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily via F_qualitative_only (unquantified/refused; direction 0/ambiguous): Interest-rate changes could affect financing or investment income, but their net relationship to the ten-year yield is not established. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions none; missing Debt maturity, fixed-versus-floating mix, and refinancing schedule; Investment maturities and repricing terms; Rate hedges and tax effects; evidence: FACT_ADBE_TOTAL_DEBT, FACT_ADBE_CASH_AND_EQUIVALENTS, RES_SEC_ADBE_10Q_2026-09-22_0_cba2c555]
- Inactive / blocked dependencies, including material inactive dependencies (reasons and next evidence as recorded; activation is never faked):
  - **revenue** ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly: inactive reasons: none recorded; blocked reason: direction_unknown (no coefficient and direction is unknown/ambiguous; neither magnitude nor sign may be inferred; direction unknown); next evidence: resolve the transmission direction from mechanism/evidence; no numerical sign may be inferred while direction is unknown; quantified=False, compiled_active=True, activated=True; missing: Revenue by billing currency and geography; Constant-currency revenue reconciliation; Relevant hedge design and timing.
  - **net_income** ← us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily: inactive reasons: none recorded; blocked reason: direction_unknown (no coefficient and direction is unknown/ambiguous; neither magnitude nor sign may be inferred; direction unknown); next evidence: resolve the transmission direction from mechanism/evidence; no numerical sign may be inferred while direction is unknown; quantified=False, compiled_active=True, activated=False; missing: Debt maturity, fixed-versus-floating mix, and refinancing schedule; Investment maturities and repricing terms; Rate hedges and tax effects.
- Unquantified/qualitative dependencies:
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_INFLATION_SHOCK): Foreign exchange may affect Adobe, but the supplied derivative sensitivity excerpt does not establish a broad-dollar-to-revenue exposure.
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_INFLATION_SHOCK): Foreign exchange may affect Adobe, but the supplied derivative sensitivity excerpt does not establish a broad-dollar-to-revenue exposure.
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_INFLATION_SHOCK): Foreign exchange may affect Adobe, but the supplied derivative sensitivity excerpt does not establish a broad-dollar-to-revenue exposure.
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_INFLATION_SHOCK): Foreign exchange may affect Adobe, but the supplied derivative sensitivity excerpt does not establish a broad-dollar-to-revenue exposure.
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_CONTRACTION): Foreign exchange may affect Adobe, but the supplied derivative sensitivity excerpt does not establish a broad-dollar-to-revenue exposure.
- Isolated single-factor dependency sensitivities (generic overlays held at zero; one factor at a time):
  - enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly: evaluated; edges enterprise_demand_revenue; year-1 FCFF 8,348.90 → 8,302.15 (Δ -46.75); value/share 312.74 → 312.61 (Δ -0.13); dependency_only=True.
- Combined shared-scenario dependency valuation effects (labeled by actual transmission source):
  - GLOBAL_INFLATION_SHOCK: -0.83 per share (-0.3%), channels revenue_growth; ebit_margin; revenue; dependency_only=False; generic_overlay_applied=True; source generic_m51_dependency_schedule
  - SUPPLY_DISRUPTION: -3.46 per share (-1.1%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario
  - TARIFF_ESCALATION_PARTIAL_YEAR: -1.96 per share (-0.6%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario

## Cost of capital and terminal reliability
- Beta: selected 1.1019 (company input 1.4133; raw company beta 1.5168; source Yahoo Finance monthly adjusted close vs SPY; window monthly_5y; observations 59; correlation 0.596; reliability high).
- Beta selection: reliability-weighted beta: 85% raw beta 1.5168 + 15% peer_median_5y 0.8266; company beta reliability=high, correlation=0.5960635375999649, observations=59; uncertainty range: low=0.4158; base=1.1019; high=1.5168; basis=min/max across available monthly company windows and peer 5y betas; includes raw negative/noisy observations if present and is not clamped.
- WACC 9.5%; COE 9.9%; country CRP 0.2% (domicile-based country exposure (FMP profile country), not revenue-weighted; peer beta set from discovered peer profiles).
- Reliability: central_estimate_allowed_with_reliability_checks; WACC-terminal growth spread 6.5%; terminal share 66.6%; WACC +1pp value change 12.9%; g +0.5pp value change 4.2%; refusal reasons none.

## Forecast assumptions
- **capex_pct_revenue**: 0.9%, 1.0%, 1.1%, 1.1%, 1.0%, 1.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Capitalized intangible spending is unavailable; infrastructure sourcing and the split between capital and operating expe…; evidence: RES_SEC_ADBE_10K_2026-01-15_1_5e44b691. Source/rationale: Property and equipment capex was 179 million in 2025 and in the supplied actuals. The forecast allows a modest increase relative to revenue for capacity needs. Mechanism: Product and infrastructure capacity may require investment, although cloud services and other operating expenditures can substitute for owned assets.
- **cash_tax_rate**: 21.5%, 21.5%, 22.0%, 22.0%, 22.0%, 22.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: The supplied cash tax rate has no stated period or calculation details. Discrete payments, stock-compensation deductions…; evidence: RES_SEC_ADBE_10K_2026-01-15_1_5e44b691. Source/rationale: The forecast starts near the supplied actual cash tax rate of 0.215170779 and assumes a modest normalization. Mechanism: Cash taxes depend on taxable income, jurisdictional mix, tax rules and the timing of deductions and payments.
- **dep_amort_pct_revenue**: 3.0%, 2.9%, 2.8%, 2.7%, 2.6%, 2.5%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Asset lives, future acquisitions, capitalized software and infrastructure investment are not specified.; evidence: RES_SEC_ADBE_10K_2026-01-15_1_5e44b691. Source/rationale: Depreciation and amortization was 818 million in 2025; the supplied actual is 766 million. The forecast assumes a gradual decline relative to revenue. Mechanism: Revenue growth can outpace amortization of existing assets, although new infrastructure investment or acquisitions could reverse that trend.
- **ebit_margin**: 35.0%, 35.5%, 36.0%, 36.5%, 37.0%, 37.0%; provenance: AI independent forecast (independent_forecast); confidence: medium; uncertainty basis: AI serving costs, pricing pressure and development spending could prevent expansion. The 2026 operating result is prelim…; evidence: RES_SEC_ADBE_10K_2026-01-15_1_5e44b691. Source/rationale: Preliminary 2026 operating income was 9,428 million on revenue of 26,642 million, following 8,706 million on 23,769 million in 2025. The forecast assumes modest… Mechanism: Revenue growth spreads product-development and other fixed costs, partly offset by AI inference, infrastructure and competitive investment.
- **nwc_pct_incremental_revenue**: -5.0%, -5.0%, -4.0%, -4.0%, -3.0%, -3.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: A single balance-sheet snapshot cannot establish incremental working-capital behavior; payment terms, billing mix and om…; evidence: RES_SEC_ADBE_10K_2026-01-15_1_5e44b691. Source/rationale: The forecast assumes a small working-capital benefit from growth, tapering over time. The 2025 snapshot includes 7,030 million of deferred revenue and 2,344 mil… Mechanism: Advance customer billings can fund growth, partly offset by receivables and other working-capital requirements.
- **revenue_growth**: 5.1%, 9.0%, 8.0%, 7.0%, 6.0%, 5.0%; provenance: derived calculation (driver/accounting/dependency link where noted) (derived_calculation); confidence: medium; uncertainty basis: structured-guidance operating driver forecast; uncertainty sources: structured guidance metric=revenue period=FY2026 commitment=revenue:FY2026; structured guidance metric=revenue period=FY…; operating-driver basis none ; sources structured guidance metric=revenue period=FY2026 commitment=revenue:FY2026; structured guidance metric=revenue period=FY…; evidence: EARN_0000796343-26-000109, EARN_0000796343-26-000177. Source/rationale: Revenue growth sourced from comparable structured management guidance (revenue growth, revenue level, segment or KPI growth); historical driver trends are not e… Mechanism: structured-guidance operating driver path: revenue_growth_t taken from validated structured guidance
- **sbc_pct_revenue**: 8.0%, 7.8%, 7.6%, 7.4%, 7.2%, 7.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Grant practices, employee headcount, award valuation and vesting are unknown. SBC expense is not the same as net share d…; evidence: RES_SEC_ADBE_10K_2026-01-15_1_5e44b691. Source/rationale: Stock-based compensation was 1,942 million in 2025. The forecast assumes it grows more slowly than revenue. Mechanism: Scale can reduce compensation expense relative to sales, but technology talent competition and retention needs constrain the decline.
- **share_dilution_pct**: -1.0%, -1.0%, -0.8%, -0.8%, -0.5%, -0.5%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: The future repurchase budget, execution prices, issuance and relevant share-count convention are unknown. Model buyback…; evidence: RES_SEC_ADBE_10K_2026-01-15_1_5e44b691. Source/rationale: These are assumed net annual share-count changes, including repurchases and issuance. Adobe reported 11,281 million of buybacks in 2025, but future repurchases… Mechanism: Repurchases are assumed to more than offset equity issuance, with the net reduction moderating as capital allocation and financing constraints limit buybacks.
- Base forecast summary: year 1 revenue 28,000.0, EBIT 9,800.0, FCFF 8,348.9; final year revenue 39,254.3, EBIT 14,524.1, FCFF 11,973.7.
- Historical anchors for deviation checks: revenue CAGR 11.3%, operating margin average 35.4%, capex/revenue median 0.8%.
- Explicit deviations from history/peer anchors (material departures require a recorded mechanism or were reset to the anchor):
  - capex_pct_revenue: reasons capex_below_half_of_da_while_growing; mechanism present=True; path 0.9%, 1.0%, 1.1%, 1.1%, 1.0%, 1.0%; evidence: RES_SEC_ADBE_10K_2026-01-15_1_5e44b691.
  - ebit_margin: reasons margin_37.0%_vs_peer_median_0.1%; mechanism present=True; path 35.0%, 35.5%, 36.0%, 36.5%, 37.0%, 37.0%; evidence: RES_SEC_ADBE_10K_2026-01-15_1_5e44b691.
  - nwc_pct_incremental_revenue: reasons nwc_-4.0%_vs_historical_8.0%; mechanism present=True; path -5.0%, -5.0%, -4.0%, -4.0%, -3.0%, -3.0%; evidence: RES_SEC_ADBE_10K_2026-01-15_1_5e44b691.
  - revenue_growth: reasons start_growth_5.1%_vs_peer_median_18.5%; mechanism present=True; path 5.1%, 9.0%, 8.0%, 7.0%, 6.0%, 5.0%; evidence: EARN_0000796343-26-000109, EARN_0000796343-26-000177.
- Terminal assumptions: terminal growth 3.0%, terminal ROIC 25.0%, terminal margin 36.0%; terminal value share 66.6%.

## Scenario and sensitivity analysis
- **Deterministic base forecast** [`base`] — factor direction: generic/base; company outcome: **base**; value 312.74 (49.4% vs market; Δ 0.00 vs base); type=base; company-level bear/bull: True; channels modeled none; omitted none; year1 revenue/EBIT 28,000.0/9,800.0; final revenue/EBIT 39,254.3/14,524.1.
- **Global contraction (shared macro scenario)** [`bear`] — factor direction: adverse_global_demand_activity; company outcome: **adverse_company_outcome**; value 311.32 (48.7% vs market; Δ -1.42 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 27,729.6/9,289.4; final revenue/EBIT 39,254.3/14,524.1.
  - Scenario audit [bear]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 311.32; double-count eliminated -14.23/share; overlay channels retained margin_shift_y1; margin_shift_y2.
- **Global stronger growth (shared macro scenario)** [`bull`] — factor direction: favorable_global_demand_activity; company outcome: **favorable_company_outcome**; value 313.64 (49.9% vs market; Δ 0.90 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 28,202.8/10,153.0; final revenue/EBIT 39,254.3/14,524.1.
  - Scenario audit [bull]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 313.64; double-count eliminated 8.78/share; overlay channels retained margin_shift_y1; margin_shift_y2.
- **Global inflation shock (shared macro scenario)** [`GLOBAL_INFLATION_SHOCK`] — factor direction: adverse_cost_inflation; company outcome: **adverse_company_outcome**; value 311.91 (49.0% vs market; Δ -0.83 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 27,864.8/9,474.0; final revenue/EBIT 39,254.3/14,524.1.
  - Scenario audit [GLOBAL_INFLATION_SHOCK]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 311.91; double-count eliminated 0.13/share; overlay channels retained margin_shift_y1; margin_shift_y2.
- **Supply disruption (shared factor scenario)** [`SUPPLY_DISRUPTION`] — factor direction: adverse_supply; company outcome: **adverse_company_outcome**; value 309.28 (47.8% vs market; Δ -3.46 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 27,733.6/9,429.4; final revenue/EBIT 38,880.8/14,385.9.
  - Scenario audit [SUPPLY_DISRUPTION]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 309.28; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1.
- **Tariff escalation (shared factor scenario)** [`TARIFF_ESCALATION_PARTIAL_YEAR`] — factor direction: adverse_tariffs; company outcome: **adverse_company_outcome**; value 310.78 (48.5% vs market; Δ -1.96 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 27,866.8/9,614.0; final revenue/EBIT 39,067.5/14,455.0.
  - Scenario audit [TARIFF_ESCALATION_PARTIAL_YEAR]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 310.78; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1; margin_shift_y2.
- Scenario interpretation: shared macro scenarios are factor-direction scenarios with consistent factor realizations across companies; their company-level economic outcome depends on company exposures and may invert relative to the macro label (for example, an airline can benefit from lower oil prices in a global contraction). They are not mechanically reordered and are distinct from isolated single-factor sensitivities in the dependency section.

## Independent valuation ranges and methods
- Scenario/method range: low 305.41, base 312.74, high 334.48; basis: min/max of scenario values, applicable method outputs and claim-bound equity range; not a probability-weighted confidence interval.
- Determination sensitivity range: 264.54-388.01 (18 one-at-a-time perturbations; deterministic, not a statistical confidence interval).
- Combined plausible range (scenarios + methods + claim bounds + sensitivities): 264.54-388.01. Reconciliation: WACC/terminal/growth sensitivities span 264.54-388.01, extending the scenario/method range; the published low/high excludes discount-rate sensitivity by design and is reconciled here.
- Claim-bound endpoints (included in combined range): 312.74 to 312.74.
- consolidated_fcff_dcf (applicable=True): value 312.74; warnings none; refusal none
- multi_stage_fade_fcff (applicable=True): value 305.41; warnings none; refusal none
- peer_valuation (applicable=True): value 334.48; warnings excluded_peer:ALKT:peer EV/EBITDA metric not acquired; excluded_peer:AMPL:invalid or outlier EV/EBITDA multiple 234.48; excluded_peer:API:peer EV/EBITDA metric not acquired; excluded_peer:APPN:invalid or outlier EV/EBITDA multiple 397.86; refusal none

## Market-implied expectations and reverse valuation (reverse DCF)
- Internal valuation was frozen before external retrieval (frozen_before_external as recorded: True; freeze at 2026-12-25T13:27:02.865551Z; fingerprint `c6b1858231514ef173c8ecf6ea2ed00a4bd2bd3fcd958b6e935ae9f8320df5f1`); reverse DCF uses the observed market price only as a target after that freeze and never feeds back into internal assumptions.
- **implied revenue-growth shift**: -8.1% shift (target 209.30 per share; solved=True, solutions=-0.0812); implied path -3.0%, 0.9%, -0.1%, -1.1%, -2.1%, -3.1%; base path 5.1%, 9.0%, 8.0%, 7.0%, 6.0%, 5.0%. Comparators from the same result: historical revenue CAGR 11.3%; historical operating margin average 35.4%.
- **implied EBIT-margin shift**: -12.2% shift (target 209.30 per share; solved=True, solutions=-0.1223); implied path 22.8%, 23.3%, 23.8%, 24.3%, 24.8%, 24.8%; base path 35.0%, 35.5%, 36.0%, 36.5%, 37.0%, 37.0%. Comparators from the same result: historical revenue CAGR 11.3%; historical operating margin average 35.4%.
- **implied terminal growth**: no solution recorded (solved=False, no_solution=True); bounds 0.00; 0.0903.
- **implied WACC**: 12.9% (target 209.30 per share; solved=True, solutions=0.1289); internal WACC 9.5%. Comparators from the same result: historical revenue CAGR 11.3%; historical operating margin average 35.4%.
- Sensitivity tables recorded: wacc_terminal_growth; revenue_growth_ebit_margin (WACC x terminal growth and growth x margin grids in the result JSON).

## External analyst comparison — external cross-checks
- Frozen before external retrieval: True (freeze at 2026-12-25T13:27:02.865551Z); fingerprint `c6b1858231514ef173c8ecf6ea2ed00a4bd2bd3fcd958b6e935ae9f8320df5f1`.
- External target consensus 240.39; internal vs external 30.1%; external grades consensus none.
- External-data warnings: Finnhub key not configured; recommendations not fetched.
- Use: external targets/grades are cross-check context only; they were retrieved after the internal freeze and never fitted back into internal assumptions or values.

## Economic validation, financial and management red flags
- Economic validation: material departures 4; revisions 0; peer medians (revenue_cagr: none; operating_margin: none; capex_pct_revenue: none); guidance evidence 5, capacity evidence 19, pricing 6, competitive 2.
- Forecast checks: 1 checks (reinvestment_growth_consistency); macro/sector checks: 1 checks (shared_conditions_used)
- 7.2E red-flag coverage: overall **partially_assessed** (assessed 30.8%; 39 applicable rules; counts fully_assessed=11; partially_assessed=1; insufficient_evidence=12; unassessed=15; not_applicable=19).
- Authoritative 7.2E findings by cause (financial-data-quality, business-durability, management/governance, model-uncertainty), with severity/confidence/materiality:
  - **reported_earnings_reliability**: findings 16, actionable 0, max severity none/low; representative ACC_MARGINS: Worst year-over-year margin decline = -1.2% (max allowed decline 3.0%).
  - **business_durability**: findings 9, actionable 0, max severity low/unknown; representative BUS_INDUSTRY_TEMPLATE: No industry template applied for software industry; diagnostic proposal emitted.
  - **capital_discipline**: findings 6, actionable 0, max severity none/immaterial; representative CAP_DEBT_BUYBACK: Buybacks not primarily debt-funded.
  - **management_and_governance**: findings 8, actionable 0, max severity none/unknown; representative GOV_BOARD_INDEPENDENCE: Board-independence data unavailable.
- Most severe individual findings:
  **BUS_INDUSTRY_TEMPLATE** [informational/low]: No industry template applied for software industry; diagnostic proposal emitted. (confidence low; materiality unknown)
  **ACC_ACCRUALS** [clear/none]: Cash-flow accrual ratio (NI-CFO)/TA = -0.098 (max 0.100). (confidence medium; materiality immaterial)
  **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
  **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 1.41 (min 0.85). (confidence medium; materiality immaterial)
  **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)
  **ACC_FCF_CONVERSION** [clear/none]: Free-cash-flow conversion (FCF/NI) = 1.38. (confidence medium; materiality immaterial)
- FY2027 guidance calls for approximately 3% ending ARR growth and relatively flat Creativity subscription revenue. An earlier FY2026 target called for 10.2% ending ARR growth; actual FY2026 ARR growth is not established by the supplied excerpts. _(evidence: EARN_0000796343-26-000147, EARN_0000796343-26-000177)_
- FY2027 revenue guidance of $27.90 billion to $28.10 billion includes approximately $520 million attributed to an extra fiscal week, complicating year-over-year comparisons. _(evidence: EARN_0000796343-26-000177, RES_8K_ADBE_2026-12-09_0_253b1fbf)_
- In Q3 FY2026, revenue rose approximately 12.9% year over year, while net income rose approximately 3.1%; the income tax provision increased from $415 million to $530 million. _(evidence: RES_SEC_ADBE_10Q_2026-09-22_0_cba2c555)_
- FY2027 EPS guidance assumes 365 million diluted shares, versus 400 million assumed in the earlier FY2026 target. These are guidance assumptions, not reported actual share counts. _(evidence: EARN_0000796343-26-000147, EARN_0000796343-26-000177)_
- Supplementary legacy heuristic diagnostics (non-authoritative; superseded by 7.2E where both apply): cash_conversion=clear; leverage=clear; capex_intensity=clear; evidence_keyword:regulatory=flagged (+4 more)

## Confidence, uncertainty and evidence coverage
- Overall confidence: **medium** (55.8/100).
- financial_data_quality: medium (55.0/100) — annual/SEC-FMP reconciliation warnings; valuation uses TTM income with annual cash-flow ratios; 1 unresolved claim/bridge items bounded/assumed; ADS ratio estimate low confidence (+1 more)
- model_uncertainty: medium (56.4/100) — 4 material forecast departures from history/peers; 2 high-severity adversarial challenges; adversarial verdict: insufficient_evidence
- company_business_risk: medium (55.8/100) — business risk capped at 56 because only 31% of risk categories were assessed
- Dominant uncertainty inputs: input=wacc_plus_1pp; value_change_per_share=-40.35; input=revenue_growth_plus_1pp; value_change_per_share=15.49; input=terminal_growth_plus_50bp; value_change_per_share=13.18; input=ebit_margin_plus_1pp; value_change_per_share=8.4596; input=capex_minus_1pct_revenue; value_change_per_share=3.3840
- Attractiveness note: Valuation upside/downside vs price is reported separately and is not the same as confidence, business risk or data quality.
- Uncertainty interval note: Valuation range combines scenarios, method outputs, claim-bound adjustments and explicit AI/economic challenges; intervals widen rather than average incompatible theses.
- Evidence coverage: 147 records; kinds earnings_release_excerpt=4; filing_excerpt=23; filing_fact=67; fred_series=4; market_profile_observation=1; peer_financial_metric=7; sec_company_fact=20; sec_company_fact_history=2; unique source URLs 24; sources/providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived) (+2 more).

## Research capability and eligibility statuses
- research_available: **True**
- financially_reconciled: **True**
- valuation_available: **True**
- conditional_valuation: **True**
- eligible_for_portfolio_risk_analysis: **True**
- eligible_for_valuation_driven_allocation: **False**
- manual_review_required: **True**
- Flags: redflag_coverage_insufficient; conditional_claim_bridge; adversarial_high_challenges:2; reconciliation_warnings
- Basis: required_actuals_present=True; interim_available=True; interim_source=8-K/6-K earnings release (preliminary); interim_gap_with_newer_filing=False; annual_reconciliation_warnings=3; adequate_peer_basket=True; model_uncertainty=medium; financial_data_quality=medium

## Conditions that would invalidate the thesis
- For any base thesis relying on sustained growth, retention, customer additions or pricing deteriorate enough to make its revenue path unattainable.
- For any base thesis relying on margin expansion, delivery and operating costs persistently outgrow revenue.
- A reconciliation shows the forecast starts from the wrong reporting period or materially omits cash commitments or dilution.
- Assumption uncertainty requiring reset if evidence contradicts (revenue_growth_and_ebit_margin): obtain evidence
- Assumption uncertainty requiring reset if evidence contradicts (cash_conversion): lower confidence
- Evidence contradicting material assumption departures (capex_pct_revenue, ebit_margin, nwc_pct_incremental_revenue, revenue_growth) would require assumption reset.
- Discovery of material unrecorded claims (lease_claim) above bounded assumptions would lower equity value.

## Information still worth acquiring
- Remaining research questions: 2 (decision blockers first):
  - Quantify material economic dependencies and their transmission to statements and valuation.; reason: deferred_no_route; suggested next source/route: dependency_acquisition; decision_blocker=True; stage dependencies; evidence: RES_SEC_ADBE_10K_2026-01-15_1_b2d0ff54, FACT_ADBE_TOTAL_DEBT, FACT_ADBE_CASH_AND_EQUIVALENTS, RES_SEC_ADBE_10Q_2026-09-22_0_cba2c555.
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.; reason: attempt_failed; suggested next source/route: operating_driver_extraction: re-run extraction over refreshed evidence/KPI observations; decision_blocker=False; stage operating_drivers; evidence: RES_SEC_ADBE_10K_2026-01-15_1_5e44b691, RES_SEC_ADBE_10Q_2026-09-22_0_cba2c555, RES_SEC_ADBE_10K_2026-01-15_1_b2d0ff54, FACT_ADBE_TOTAL_DEBT (+1 more).
- Unresolved material decision blockers: Quantify material economic dependencies and their transmission to statements and valuation..
- Material agenda: Quantify material economic dependencies and their transmission to statements and valuation. (attempted 1); Acquire and assess tariff, export-control, sanctions and regulatory exposure by jurisdiction. (attempted 0); Acquire forward quantitative management guidance and reconcile it with the forecast. (attempted 1); Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets. (attempted 1).
- Attempted acquisitions: 4 recorded; latest shown:
  - Acquire forward quantitative management guidance and reconcile it with the forecast.: route guidance_evidence_search, outcome resolved, new evidence 3.
  - Quantify material economic dependencies and their transmission to statements and valuation.: route dependency_acquisition, outcome failed, new evidence 0, refusal dependency acquisition deferred: no additional AI rounds; remaining budget {'remaining_actions': 3, 'remaining_http_requests': 4, 'remaining….
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.: route operating_driver_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
  - Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.: route news_search, outcome resolved, new evidence 0.
- Research-loop stopping reasons: known_disclosure_limitation; all_gaps_resolved; depth_objectives_met; routes_unavailable.
- Research budget used: actions=4, http_requests=8, document_bytes=7470, cost_eur=0.0; reported overrun: http_requests=0; document_bytes=0; cost_eur=0.00.
- Research-loop policy caps: objectives=decision_blockers; peers; news; max_actions=4; max_http_requests=12; max_document_bytes=32000000; max_ai_cost_eur=0.7500; max_actions_per_gap=1.

## Evidence, provenance, interventions and limitations
- Evidence register: 147 records; kinds earnings_release_excerpt=4; filing_excerpt=23; filing_fact=67; fred_series=4; market_profile_observation=1; peer_financial_metric=7; sec_company_fact=20; sec_company_fact_history=2; shared_condition=18; shared_condition_event=1; unique source URLs 24; providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived); SEC EDGAR inline XBRL; SEC companyfacts + FMP profile.
- Source URLs sample: fixtures/real/conditions; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DCOILBRENTEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=20…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DEXUSEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DGS10&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12-2…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DTWEXBGS&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-1…; https://data.sec.gov/api/xbrl/companyfacts/CIK0000796343.json; https://data.sec.gov/submissions/CIK0000796343.json; https://financialmodelingprep.com/stable/analyst-estimates?symbol=ADBE&period=annual&limit=5&apikey=REDACTED (+16 more)
- Interventions/fallbacks: horizon_from_business_economics:6y (independent of research depth); inline_xbrl_geography:4 geographies; inline_xbrl_segments:3 segments; beta_estimation:reliability-weighted beta: 85% raw beta 1.5168 + 15% peer_median_5y 0.8266; company beta reliability=high, correlation=0.5960635375999649, observations=59; inline_xbrl_evidence:67 records; adversarial_high_severity_challenges:2
- Limitations:
  - annual_reconciliation_warnings:3
  - valuation_anchor_uses_ttm_income; cash-flow metrics carry explicit periods in metric_periods; annual-not-bridged:['capex']
  - preliminary_earnings_release_baseline_applied:2026-12-09
  - Country risk premium exposure uses domicile as a single-country fallback unless stated otherwise; production revenue/asset geography mapping is not yet automated.
  - AI forecast assumptions are structurally and economically validated but remain analyst-reviewable estimates; adversarial challenges and stability dispersion widen uncertainty rather than guarantee correctness.
  - Generic pipeline currently supports operating companies with positive historical operating income; bank/REIT/insurer/negative-margin turnarounds are explicitly refused pending specialized assumption acquisition.
  - External analyst targets are consensus context only and are not used to change internal assumptions.
- Cache: warm_or_prepopulated (pre-existing 673, created files 673); HTTP totals requests=2991; external_calls=349; retries=8; cache_hits=2650; fresh_cache_hits=2629; stale_cache_hits=0; AI usage calls=12; input_tokens=75324; output_tokens=17347; estimated_cost_usd=0.0963; estimated_cost_eur=0.0899.


## Run errors
None
