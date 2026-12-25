# Analysis run status

## Per-ticker status
| Ticker | Status | Reason | Independent research sections |
|---|---|---|---|
| FICO | Conditional valuation | the accepted forecast could not be reconstructed/re-validated; valuation published only conditionally (repair or refusal required) | source, business_model, financial_position, management_and_governance, management_guidance_and_accuracy, red_flags, ai_red_flag_claims, news_and_material_developments, geopolitical_and_regulatory_exposure, sector_and_cycle, synthesis_claims, ai_roles, unknowns, geopolitical_exposure_assessment |

**FICO market data:** provider=yahoo price=633.16 USD; fallback_used=True.
- quota/plan entitlement exhausted — fmp: HTTP 429; quota/plan entitlement exhausted — HTTP 429 quota/plan-entitlement response from https://financialmodelingprep.com/stable/profile?symbol=FICO&apikey=REDACTED


# Consolidated Investment Research Comparison

| Ticker | Company | Price / ccy | Base value | Upside/(downside) | Global contraction / Base / Stronger growth (shared scenarios; company outcome varies) | WACC / COE (β) | TV % EV | Peer basket count | Quant. dep. edges | External target (internal vs target) | Claim status | Confidence | Data / Model / Business | Risk eligible | Allocation eligible | Manual review |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|---|
| FICO | FAIR ISAAC CORP | 633.16 USD | n/a | 19.2% | 752.00 / n/a / 755.92 | 9.4% / 10.8% (β 1.31) | 70.7% | inadequate | 2 | n/a (n/a) | refused | low | low / high / high | False | False | True |

**Notes:** Confidence is separate from business risk, data quality and investment attractiveness. All valuations are independent internal estimates frozen before external analyst retrieval; external targets are comparison context only and never feed back into assumptions. Conditional claim status means unresolved optional/senior claims are bounded in the range; refused means an unbounded claim prevented point-estimate publication.



## Shared-factor reuse verification

- Companies analyzed: FICO
- Companies with shared-factor registry: 1; common registry factor IDs: 12
- Shared scenario factor paths common to 1 companies: brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly; company_ferrari_shipment_volume.quarterly_shipments.global.standard.count.none.quarterly.quarterly; enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly; eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly; jet_fuel_crack_spread.price.global.standard.usd_per_bbl.usd.spot.quarterly; semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly; semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly; top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly (+4 more)
- Quantitative edge factor reuse across companies: none
- Verification note: Shared-factor registry IDs and shared scenario paths are necessary but NOT sufficient evidence of quantitative integration. Quantitative transmission is verified separately through compiled active edges, financial-statement effects, isolated-factor schedules without generic overlays, and actual valuation scenario audits. If registry IDs match but no factor appears in quantitative_valuation_transmission_reused_across_companies, the shared factor was not demonstrated to transmit numerically into valuation for multiple companies.

---

# Investment Research Report — FAIR ISAAC CORP (FICO)

**As of:** 2026-12-20T23:59:59Z | **Price:** 633.16 USD | **Valuation currency:** USD | **Base intrinsic value:** n/a | **Upside/(downside):** 19.2% | **Confidence:** low
**Point-in-time observation:** market snapshot 2026-12-25T12:30:04.107595Z (quote_retrieved_after_requested_cutoff); requested cutoff 2026-12-20T23:59:59Z
**Research depth:** quick | **Horizon:** 6 years | **Frozen fingerprint:** `42ad6098d03b83b08d4fa377f89c515f809a9780c241501b77f09cc948fa4840`
**Analysis status:** Conditional valuation — the accepted forecast could not be reconstructed/re-validated; valuation published only conditionally (repair or refusal required) | **Financial freshness:** newer_earnings_release_not_fully_incorporated (anchor 2026-09-30) | **Red-flag coverage:** 22.9%

## Executive investment thesis — executive conclusion
**Point estimate refused:** economic_validation_failure:unsubstantiated_nwc_pct_incremental_revenue_departure; conditional analytic value 754.45 is withheld from publication pending bounded data.
- Fiscal 2026 revenue rose 27.3% to $2,534.9 million; operating income rose 36.9% to $1,265.7 million, a 49.9% margin. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_c1516b8e, RES_SEC_FICO_10K_2026-11-06_2_cb57c1f9)_
- Scores accounted for 88.9% of the annual revenue increase and 85.6% of segment operating income before unallocated expenses. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_c1516b8e, RES_SEC_FICO_10K_2026-11-06_0_9b4b6549)_
- The three major consumer reporting agencies collectively represented 60% of fiscal 2026 revenue, up from 51% in 2025. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_1abbb4dc)_
- Fiscal 2026 net income of $835.0 million was below the $850 million guidance issued during the year. Net interest expense rose to $223.3 million from $133.6 million. _(evidence: EARN_0000814547-26-000031, RES_SEC_FICO_10K_2026-11-06_2_cb57c1f9)_

### Strongest counter-thesis
No forecast assumptions were supplied to test. The main risk to a strong forecast is that Scores-driven growth and roughly 50% operating margins are extrapolated without evidence on pricing, volumes, regulation, or required investment.
- **high risk — revenue_growth:** Scores accounted for 65% of fiscal 2026 revenue, but the evidence does not establish its pricing mechanism or future volumes. Financial-institution demand may be cyclical, and agency approval is relevant to score models.
- **high risk — ebit_margin:** Fiscal 2026 operating margin was approximately 49.9%, with $185.5 million of stock-based compensation. The evidence does not establish sustainable incremental margins or future staffing costs.
- **medium risk — capex_and_depreciation:** Reported capex of $37.7 million includes $35.6 million of software-development payments, while reported depreciation and amortization was $16.7 million; software amortization data are ambiguous.
- **medium risk — working_capital:** Year-end receivables were $602.9 million and deferred revenue $223.7 million. RPO was $701.5 million, but its timing and conversion are not supplied.

## Current financial position — financial statement analysis
- SEC anchor period: 2026-09-30 (`latest_annual_sec`); reporting currency USD; valuation currency USD.
- Revenue 2,534.9; operating income 1,265.7; net income 835.0; operating cash flow 1,072.1; capex 37.7; total debt 5,259.1; cash & investments 217.6; equity -3,873.2.
- Margins/ratios: operating margin n/a; net margin 32.9%; FCF margin 40.8%; capex/revenue 1.5%; debt/assets 253.4%.
- Interim/TTM reconciliation: available=False, latest quarter=None, TTM revenue=n/a, TTM operating income=n/a, TTM supersedes annual=None; subsequent filings captured=3.
- FX translation: None 1.0 (same_currency, observation None); ADS/listing ratio estimate 1.0 (fallback_one_no_market_cross_check).
- Claim bridge: base assumes unresolved items zero, marked conditional; bounded equity range 750.80-825.13 per share (claim upper bound 83.8 USD_m; omitted-asset bound 1,624.9).
- Unresolved/bounded claim items: short_term_investments; minority_interest. Method: Unresolved optional/senior claims assumed zero in reported analytic point value; bounded range deducts peer-derived upper bounds or explicit zero bounds only (stale observations are never treated as conservative bounds) and adds bounded omitted investment assets; unbounded items trigger refusal.
  - minority_interest (claim): bound 83.8 — peer 75th-percentile minority_interest ratio 2.64% of revenue x company revenue x 1.25 conservatism; peer count 6
  - short_term_investments (asset): bound 1,624.9 — peer 75th-percentile short_term_investments ratio 51.28% of revenue x company revenue x 1.25 conservatism; peer count 2

## Business model and economic engine
- Classification: **subscription enterprise cloud software platform**; canonical archetype: software_saas; business tags: financial_services; software; subscription.
- Classification confidence: 0.60; secondary archetypes: none; ambiguity: none.
- Descriptive business fields: description: SEC SIC 7389: Services-Business Services, NEC; sector: Technology; industry: Credit scoring and enterprise software; summary: FICO operates Scores and Software segments. In fiscal 2026, Scores generated $1,652.2 million of revenue and Software generated $882.7 million. Scores accounted for approximately 65% of fiscal 2026 revenue and generated….
- FICO operates Scores and Software segments. In fiscal 2026, Scores generated $1,652.2 million of revenue and Software generated $882.7 million. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_c1516b8e)_
- Scores accounted for approximately 65% of fiscal 2026 revenue and generated $1,489.9 million of segment operating income. Software generated $249.6 million; corporate expenses and other charges are excluded from these segment figures. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_c1516b8e)_
- Scores contributed approximately 89% of the year-over-year increase in total fiscal 2026 revenue. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_c1516b8e)_
- Experian, TransUnion and Equifax collectively accounted for 60% of total fiscal 2026 revenue, up from 51% in fiscal 2025; each contributed more than 10% in both years. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_1abbb4dc)_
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
- Bridge: archetype software (canonical software_saas); disposition: not applied on available evidence; applies_to_forecast=False.
- Bridge detail: tangible capex 2.1; capitalized intangible capex 35.5; intangible intensity 1.4%; reinvestment gap vs D&A 21.0; reported D&A 16.7.
- FCFF verification: status not_applicable; year-1 FCFF delta n/am, total FCFF delta n/am; note: bridge does not adjust forecast cash flows.
- Limitation: none recorded beyond the disposition above; 'no adjustment required' is distinguished from 'unavailable' by the limitation field (present = unavailable/refused, absent with a general/zero-investment bridge = no adjustment required).
- Accounting-related red-flag findings:
- **ACC_ACCRUALS** [clear/none]: Cash-flow accrual ratio (NI-CFO)/TA = -0.114 (max 0.100). (confidence medium; materiality immaterial)
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 1.28 (min 0.85). (confidence medium; materiality immaterial)
- **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)

## Operating KPIs and historical evolution
- Extraction: available=True; driver_count=2; discovered kinds: capex; revenue; revenue_growth; rpo; counts: financial_observations=1; operating_kpis=2; drivers=2; economic_drivers=2; reconciled_identities=0; quantified_dependencies=0.
- Drivers (ordered by KPI, then period, so historical evolution is visible; validated ≠ partial/refused):
- **capex** (capex): 37.69 millions USD; period 2026-09-30 (annual); basis period; segment company/unstated; status **partial**; evidence: FACT_FICO_CAPEX. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **revenue** (revenue): 2,534.87 millions USD; period 2026-09-30 (annual); basis period; segment company/unstated; status **partial**; evidence: FACT_FICO_REVENUE. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **revenue_growth** (revenue growth): n/a fraction; period 2026-12-31; basis period; segment Software; status **refused**; evidence: EARN_0000814547-26-000020, EARN_0000814547-26-000031. Limitation: contradictory values/currencies for revenue_growth in Software for period 2026-12-31: values [0.49, 0.72] currencies [unstated]; no value is selected
- **revenue_growth** (revenue growth): 5.0% fraction; period 2026-12-31 (annual); basis period; segment Software; status **qualitative**; evidence: EARN_0000814547-26-000020, EARN_0000814547-26-000031. Limitation: period_end 2026-12-31 is after as_of 2026-12-20; forward-dated values are not historical operating drivers
- **revenue_growth** (revenue growth): 10.0% fraction; period 2026-12-31 (annual); basis year_over_year; segment Software; status **qualitative**; evidence: EARN_0000814547-26-000020, EARN_0000814547-26-000031. Limitation: period_end 2026-12-31 is after as_of 2026-12-20; forward-dated values are not historical operating drivers
- **rpo** (remaining performance obligations): 701.50 millions USD; period 2026-09-30; basis period; segment company/unstated; status **partial**; evidence: XBRL_FICO_RPO_US_GAAP_REVENUEREMAININGPERFORMANCEOBLIGATION_NONE_2026_20DA5D78. Limitation: definition/basis: rpo is reported on a GAAP basis; compare only with GAAP/reported-basis values of the same definition; driver scope is consolidated/unknown for a multi-segment iss…
- Two-factor volumexprice pairs: none recorded (no reconciled pair is asserted).
- Driver coverage: multi_segment=True, complete=False, coverage_fraction=n/a, scope=segment; segments: segment=Scores; has_validated_pair=False; segment=Software; has_validated_pair=False.
- Driver refusals (refused/partial values are never rewritten as zero):
  - extraction: contradictory_values (evidence: EARN_0000814547-26-000020, EARN_0000814547-26-000031).
- Operating-driver limitations: no two-factor pair reconciles to reported segment revenue within the 5% tolerance; multi-segment revenue coverage is incomplete (n/a); a company-level quantitative driver path is refused; some parsed drivers are qualitative (period/basis/scope not explicit) and are excluded from quantitative reconciliation (+2 more).

## Management quality and governance
- Management quality (guidance track-record based, where recorded): **unknown**. Unknown is not healthy or positive; it means execution/governance quality could not be inferred from the available like-for-like evidence.
- Basis: unknown: fewer than 3 commitments have a like-for-like realised actual; management execution quality is not inferred from too little evidence
- Guidance track record behind the verdict: evaluated=1, hits=0, misses=1, hit_rate=0.0%.
- Fiscal 2026 revenue rose 27% to $2,534.9 million, while operating income rose 37% to $1,265.7 million. Selling, general and administrative expense increased 33%. _(evidence: RES_SEC_FICO_10K_2026-11-06_0_1eea31aa)_
- Scores accounted for $483.6 million, or approximately 89%, of the $544.0 million increase in fiscal 2026 revenue. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_c1516b8e, RES_SEC_FICO_10K_2026-11-06_0_1eea31aa)_
- Fiscal 2026 segment operating margins were approximately 90% for Scores and 28% for Software, before unallocated corporate costs. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_c1516b8e, RES_SEC_FICO_10K_2026-11-06_1_b5d76fb8)_
- The three major consumer reporting agencies collectively generated 60% of fiscal 2026 revenue, up from 51% in 2025; each contributed more than 10% in both years. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_1abbb4dc)_
- At June 30, 2026, Software ARR was up 10% year over year, with platform ARR up 62% and non-platform ARR down 17%. _(evidence: EARN_0000814547-26-000031)_
- Governance/management red-flag findings:
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **GOV_BOARD_INDEPENDENCE** [unknown/none]: Board-independence data unavailable. (confidence medium; materiality unknown)
- **GOV_COMPENSATION** [unknown/none]: Compensation vs shareholder-outcome data unavailable. (confidence medium; materiality unknown)
- **GOV_EXEC_TURNOVER** [unknown/none]: Executive-turnover coverage unavailable. (confidence medium; materiality unknown)
- **GOV_INSIDER_TXN** [unknown/none]: Insider-transaction coverage unavailable. (confidence medium; materiality unknown)
- Governance/guidance evidence IDs: RES_SEC_FICO_10K_2026-11-06_0_3d5c1ece, EARN_0000814547-26-000020, EARN_0000814547-26-000031

## Management guidance history and credibility
- Guidance/outlook evidence records: 1; IDs: EARN_0000814547-26-000020; commitments recorded: 4.
- eps FY2026: 33.47-33.47 (midpoint 33.47) usd USD; basis reported; status pending; source evidence: EARN_0000814547-26-000020.
- eps FY2026: 38.17-38.17 (midpoint 38.17) usd USD; basis reported; status pending; source evidence: EARN_0000814547-26-000020.
- net_income FY2026: 795.00-795.00 (midpoint 795.00) m USD; basis reported; status missed; actual 834.97 (FY2026); source evidence: EARN_0000814547-26-000020.
- net_income FY2026: 907.00-907.00 (midpoint 907.00) m USD; basis reported; status pending; source evidence: EARN_0000814547-26-000020.
- Credibility: withheld; evaluation counts: evaluated=1, hits=0, misses=1, hit_rate=0.0%, directionally_correct=1. Credibility is withheld (not zero) until enough like-for-like realised commitments have been evaluated.
- Guidance vs internal model: agree=0, differ=0, incomparable=0, total=0, material_differences=0, unresolved_differences=0 (guidance never overrides the model).
- Guidance limitations: no forward-period quantitative guidance remains after the as-of cutoff; guidance cannot anchor the forecast; guidance credibility withheld: 1 evaluated commitment(s) (of 2 eligible), fewer than 3 commitments with like-for-like realised actuals were evaluated; 3 commitment(s) were not evaluated against a realised actual (pending period, missing like-for-like actual, or incompatible definition) and are excluded from the hit rate (+1 more).

## Competitive positioning and Peer comparisons
- Discovery method: SEC EDGAR SIC Atom inactive/active filer listing + SEC company_tickers CIK mapping + FMP profile business/industry/size similarity; no valuation multiples used for selection (selection does not use observed valuation multiples as economic evidence).
- Candidates considered: 16
- Fiscal 2026 revenue grew 27% to $2.535 billion. Scores generated $1.652 billion, or approximately 65% of total revenue; Software generated $883 million. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_c1516b8e, RES_SEC_FICO_10K_2026-11-06_0_1eea31aa)_
- Scores contributed approximately 89% of the annual revenue increase. Its segment operating income was $1.490 billion, versus $250 million for Software, before unallocated corporate expenses and other charges. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_c1516b8e, RES_SEC_FICO_10K_2026-11-06_0_9b4b6549, RES_SEC_FICO_10K_2026-11-06_0_1eea31aa)_
- For the June 2026 quarter, B2B revenue rose 49%, primarily because of a higher mortgage origination scores unit price. Software ARR rose 10%, with platform ARR up 62% and non-platform ARR down 17%. _(evidence: EARN_0000814547-26-000031)_
- Experian, TransUnion and Equifax collectively represented 60% of fiscal 2026 revenue, up from 51% in 2025. Each represented more than 10% in 2026. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_1abbb4dc)_
- **business_similarity:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **size_matched:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **direct_operating_competitors:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **economic_analogues:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **valuation_comparables:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **cost_of_capital_comparables:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- Economic-similarity verdict counts: pass=0; fail=0; insufficient_evidence=6 (pass required for peer-multiple use; fail excluded from both multiple and beta use).
  - CNXC (Concentrix Corp): period 2025-11-30, US_GAAP, revenue 9,825.8 USD_m, op margin -9.3%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 304d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.7058); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - DASH (DoorDash, Inc.): period 2025-12-31, US_GAAP, revenue 13,717.0 USD_m, op margin 5.3%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 273d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.6333); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - EBAY (EBAY INC): period 2025-12-31, US_GAAP, revenue 11,100.0 USD_m, op margin 20.5%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 273d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.6793); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - FIS (Fidelity National Information Services, Inc.): period 2025-12-31, US_GAAP, revenue 10,677.0 USD_m, op margin 16.3%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 273d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.6878); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - GPN (GLOBAL PAYMENTS INC): period 2025-12-31, US_GAAP, revenue 7,705.9 USD_m, op margin 22.8%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 273d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.7586); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - TRPCF (Trip.com Group Ltd): period 2025-12-31, US_GAAP, revenue 8,925.0 USD_m, op margin 25.3%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 273d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.7267); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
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
- Narrative risk-evidence leads (leads only; not converted exposures without a dated rule + issuer link): RES_SEC_FICO_10K_2026-11-06_2_7ff00e76: Other than to the extent mandated by applicable law in certain foreign jurisdictions, none of our employees are covered…; RES_SEC_FICO_10K_2026-11-06_0_4a348ac9: S. and other key international economies periodically experience economic downturns and periods of heightened uncertaint…; RES_SEC_FICO_10K_2026-11-06_0_f648e364: Disclosure Regarding Foreign Jurisdictions that Prevent Inspections 91 PART III Item 10. Directors, Executive Officers a….
- Geopolitical limitations: Headquarters or domicile is not treated as a revenue, asset or operations geography split; only explicit geographic disclosures populate values.; Country risk premium is not computed here. Cost-of-capital country risk remains in valuation/inputs.py, whose assert_no_country_double_count guard refuses charging it in both cash… (+8 more).
### Material company news
- News verdict counts: verified=2; single_source=0; discovery_only=0; conflicting=0; irrelevant=0; stale=0; unknown=0 (headlines/discovery items are leads, not verified facts).
- Material events shown: 2 material (verified=2, single-source/discovery=0); only material, issuer-matched events are listed below — single-source/discovery items remain leads.
- **“We continue to deliver strong revenue and earnings growth,” said Will Lansing, chief executive officer..** (2026-04-28; freshness current): verdict verified_event, relevance material, independent sources 1, corroboration single_source; evidence: EARN_0000814547-26-000020.
- **B2B revenue increased 49%, primarily attributable to a higher mortgage origination scores unit price..** (2026-07-29; freshness current): verdict verified_event, relevance material, independent sources 1, corroboration single_source; evidence: EARN_0000814547-26-000031.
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
  - material inactive: 1
  - edges by blocked reason: direction_unknown=1; no_scenario_path_for_cause=1; qualitative_no_coefficient=1
  - planner rounds: 1
  - inactive counts as recorded: material_inactive_dependencies=1; material_inactive_blocked_edges=scores_demand_revenue (cause_id=credit_score_product_demand.demand.global.standard.percent.none.change.quarterly; financial_line=revenue; blocked_reason=no_scen…
- Stopping reasons: Stop after the bounded requests or sooner if the relevant annual disclosures and existing conditions have been obtained.; Do not infer company-specific elasticities from macro seri…
- Shared-factor reuse: credit_score_product_demand.demand.global.standard.percent.none.change.quarterly; enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly; us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily; usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (shared registry factors: 14; unique shared keys: 12; quantitative reuse: credit_score_product_demand.demand.global.standard.percent.none.change.quarterly; enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly); compiled active quantitative affecting valuation: 2.
- **revenue** ← enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Changes in software demand can affect FICO's on-premises and SaaS sales. [compiled active True; activated True; statements True; valuation True; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=-1.97, GLOBAL_CONTRACTION=-3.94, GLOBAL_STRONGER_GROWTH=2.95, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing Historical enterprise demand and FICO software revenue series, contract timing, pricing and retention.; evidence: RES_SEC_FICO_10K_2026-11-06_1_de8b347d, RES_SEC_FICO_10Q_2026-07-29_0_9c5b6935]
- **revenue** ← credit_score_product_demand.demand.global.standard.percent.none.change.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Changes in demand for scoring products can affect revenue in FICO's Scores segment. [compiled active True; activated False; statements False; valuation True; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing Scoring transaction volumes, realized prices, contract terms and historical demand series.; evidence: RES_SEC_FICO_10K_2026-11-06_1_de8b347d, RES_SEC_FICO_10Q_2026-07-29_1_ad6a90d6]
- **revenue** ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly via F_qualitative_only (unquantified/refused; direction -1/negative): Foreign exchange movements could affect reported international revenue, but the broad-index relationship is unquantified. [compiled active True; activated True; statements False; valuation False; superseded by None; scenario contributions none; missing Revenue by billing currency, translation exposures and relevant hedges.; Historical currency-specific revenue and exchange-rate series.; evidence: RES_SEC_FICO_10K_2026-11-06_1_936f874a, RES_SEC_FICO_10K_2026-11-06_2_c0eefc32]
- **net_income** ← us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily via F_qualitative_only (unquantified/refused; direction 0/ambiguous): Interest rate changes may affect investment income or borrowing costs, but their relationship to the 10-year Treasury yield is not established. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions none; missing Debt and investment repricing schedules, reference rates, hedges and tax effects.; A supported relationship between those reference rates and the 10-year yield.; evidence: RES_SEC_FICO_10K_2026-11-06_1_936f874a, RES_SEC_FICO_10K_2026-11-06_2_a4ddc66a]
- Inactive / blocked dependencies, including material inactive dependencies (reasons and next evidence as recorded; activation is never faked):
  - **revenue** ← credit_score_product_demand.demand.global.standard.percent.none.change.quarterly: inactive reasons: none recorded; blocked reason: no_scenario_path_for_cause (no shared-scenario factor path exists for this cause (or its originating cause); combined scenarios therefore never shock it; no scenario path for cause); next evidence: add an explicit shared-scenario factor path (with evidence) for this cause, or keep it as an isolated reference-move sensitivity only; materiality: material inactive; quantified=True, compiled_active=True, activated=False; missing: Scoring transaction volumes, realized prices, contract terms and historical demand series..
  - **revenue** ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly: inactive reasons: none recorded; blocked reason: qualitative_no_coefficient (edge is qualitative/refused: no evidence-backed coefficient, so no numeric delta can be transmitted; qualitative no coefficient); next evidence: obtain a disclosed, derived or empirical coefficient (method A-D) or an explicitly labelled method-E assumption range; quantified=False, compiled_active=True, activated=True; missing: Revenue by billing currency, translation exposures and relevant hedges.; Historical currency-specific revenue and exchange-rate series..
  - **net_income** ← us_ten_year_treasury_yield.level.united_states.standard.percent.none.nominal.daily: inactive reasons: none recorded; blocked reason: direction_unknown (no coefficient and direction is unknown/ambiguous; neither magnitude nor sign may be inferred; direction unknown); next evidence: resolve the transmission direction from mechanism/evidence; no numerical sign may be inferred while direction is unknown; quantified=False, compiled_active=True, activated=False; missing: Debt and investment repricing schedules, reference rates, hedges and tax effects.; A supported relationship between those reference rates and the 10-year yield..
- Unquantified/qualitative dependencies:
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_INFLATION_SHOCK): Foreign exchange movements could affect reported international revenue, but the broad-index relationship is unquantified.
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_INFLATION_SHOCK): Foreign exchange movements could affect reported international revenue, but the broad-index relationship is unquantified.
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_INFLATION_SHOCK): Foreign exchange movements could affect reported international revenue, but the broad-index relationship is unquantified.
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_INFLATION_SHOCK): Foreign exchange movements could affect reported international revenue, but the broad-index relationship is unquantified.
  - revenue ← usd_broad_trade_weighted_index.level.global.broad.index.none.level.quarterly (GLOBAL_CONTRACTION): Foreign exchange movements could affect reported international revenue, but the broad-index relationship is unquantified.
- Isolated single-factor dependency sensitivities (generic overlays held at zero; one factor at a time):
  - credit_score_product_demand.demand.global.standard.percent.none.change.quarterly: evaluated; edges scores_demand_revenue; year-1 FCFF 1,136.18 → 1,137.02 (Δ 0.84); value/share 754.45 → 754.50 (Δ 0.05); dependency_only=True.
  - enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly: evaluated; edges software_demand_revenue; year-1 FCFF 1,136.18 → 1,135.46 (Δ -0.72); value/share 754.45 → 754.40 (Δ -0.04); dependency_only=True.
- Combined shared-scenario dependency valuation effects (labeled by actual transmission source):
  - GLOBAL_INFLATION_SHOCK: -1.45 per share (-0.2%), channels revenue_growth; ebit_margin; revenue; dependency_only=False; generic_overlay_applied=True; source generic_m51_dependency_schedule
  - SUPPLY_DISRUPTION: -9.23 per share (-1.2%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario
  - TARIFF_ESCALATION_PARTIAL_YEAR: -5.09 per share (-0.7%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario

## Cost of capital and terminal reliability
- Beta: selected 1.3149 (company input 1.3149; raw company beta 1.3784; source Yahoo Finance monthly adjusted close vs SPY; window monthly_5y; observations 59; correlation 0.430; reliability high).
- Beta selection: reliability-weighted beta: 85% raw beta 1.3784 + 15% peer_median_5y 0.9553; company beta reliability=high, correlation=0.4296632143457834, observations=59; uncertainty range: low=-0.2076; base=1.3149; high=2.0075; basis=min/max across available monthly company windows and peer 5y betas; includes raw negative/noisy observations if present and is not clamped.
- WACC 9.4%; COE 10.8%; country CRP 0.2% (domicile-based country exposure (FMP profile country), not revenue-weighted; peer beta set from discovered peer profiles).
- Reliability: central_estimate_allowed_with_reliability_checks; WACC-terminal growth spread 6.4%; terminal share 70.7%; WACC +1pp value change 17.7%; g +0.5pp value change 6.0%; refusal reasons none.

## Forecast assumptions
- **capex_pct_revenue**: 1.6%, 1.6%, 1.7%, 1.7%, 1.8%, 1.8%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Capitalization policy, development requirements and infrastructure needs could change. Do not add capitalized software a…; evidence: none. Source/rationale: FY2026 property and equipment spending plus capitalized software development totaled 37.69, approximately 1.5% of revenue. The forecast includes both categories… Mechanism: Continued software development and modest infrastructure investment support growth without requiring large physical capacity.
- **cash_tax_rate**: 21.0%, 22.0%, 22.0%, 22.0%, 22.0%, 22.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Cash-tax timing, tax attributes and the applicable long-run cash-tax base are not provided.; evidence: none. Source/rationale: FY2026 cash taxes paid were approximately 20.6% of pretax income. The forecast modestly normalizes that ratio. Mechanism: Cash taxes depend on taxable income, jurisdictional mix, deductions and the timing of payments.
- **dep_amort_pct_revenue**: 0.7%, 0.8%, 0.8%, 0.9%, 0.9%, 0.9%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: The supplied data report software-development payments but zero intangible amortization; asset lives and the reconciliat…; evidence: none. Source/rationale: Reported depreciation and amortization was approximately 0.7% of FY2026 revenue. The forecast allows a gradual increase as investment accumulates. Mechanism: Amortization and depreciation can rise as capitalized software and other assets enter service.
- **ebit_margin**: 50.0%, 50.5%, 51.0%, 51.0%, 50.5%, 50.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Segment profitability, pricing durability and future investment requirements were not supplied.; evidence: none. Source/rationale: FY2026 operating margin was approximately 49.9%, up from 46.5% in FY2025. The forecast assumes limited further expansion. Mechanism: Revenue growth can spread software and other fixed costs, partly offset by investment in product development and competitive pricing pressure.
- **nwc_pct_incremental_revenue**: 2.0%, 2.0%, 2.0%, 2.0%, 2.0%, 2.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: fallback assumption; evidence: none. Source/rationale: Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.
- **revenue_growth**: 17.0%, 14.0%, 12.0%, 10.0%, 9.0%, 8.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: No segment-level pricing, volume, market-share or capacity data were supplied. The scores-demand dependency lacks a shar…; evidence: none. Source/rationale: Revenue grew approximately 27.3% in FY2026. This forecast assumes growth moderates rather than extrapolating that increase. No forecast-specific evidence IDs we… Mechanism: Pricing and demand support growth, but a larger revenue base, competitive pressure and credit-cycle variability constrain its persistence.
- **sbc_pct_revenue**: 7.2%, 7.0%, 6.8%, 6.6%, 6.5%, 6.5%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Grant practices, award valuation and hiring plans were not supplied. SBC is already reflected in operating expenses and…; evidence: none. Source/rationale: Stock-based compensation was approximately 7.3% of FY2026 revenue, versus 7.9% in FY2025. The forecast assumes gradual moderation. Mechanism: Revenue growth can outpace equity compensation expense, though employee retention and hiring remain important.
- **share_dilution_pct**: -0.5%, -0.5%, 0.0%, 0.0%, 0.0%, 0.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: The forecast represents net annual diluted-share change, not gross issuance. Future repurchase authorization, financing,…; evidence: none. Source/rationale: Diluted weighted-average shares declined in FY2026 alongside substantial repurchases. The forecast assumes only limited initial net reduction, not a repeat of t… Mechanism: Repurchases can offset equity issuance, but elevated debt may constrain future buyback capacity.
- Base forecast summary: year 1 revenue 2,965.8, EBIT 1,482.9, FCFF 1,136.2; final year revenue 4,903.5, EBIT 2,451.8, FCFF 1,863.4.
- Historical anchors for deviation checks: revenue CAGR 27.3%, operating margin average 48.2%, capex/revenue median 0.3%.
- Explicit deviations from history/peer anchors (material departures require a recorded mechanism or were reset to the anchor):
  - ebit_margin: reasons margin_51.0%_vs_peer_median_18.4%; mechanism present=True; path 50.0%, 50.5%, 51.0%, 51.0%, 50.5%, 50.0%; evidence: none.
  - nwc_pct_incremental_revenue: reasons nwc_2.0%_vs_historical_23.7%; mechanism present=False; path 2.0%, 2.0%, 2.0%, 2.0%, 2.0%, 2.0%; evidence: none.
  - revenue_growth: reasons start_growth_17.0%_vs_historical_cagr_27.3%; mechanism present=True; path 17.0%, 14.0%, 12.0%, 10.0%, 9.0%, 8.0%; evidence: none.
- Economic-validation revisions applied to assumptions:
  - nwc_pct_incremental_revenue: action kept_but_flagged_unsubstantiated.
- Terminal assumptions: terminal growth 3.0%, terminal ROIC 25.0%, terminal margin 49.9%; terminal value share 70.7%.

## Scenario and sensitivity analysis
- **Deterministic base forecast** [`base`] — factor direction: generic/base; company outcome: **base**; value 754.45 (19.2% vs market; Δ 0.00 vs base); type=base; company-level bear/bull: True; channels modeled none; omitted none; year1 revenue/EBIT 2,965.8/1,482.9; final revenue/EBIT 4,903.5/2,451.8.
- **Global contraction (shared macro scenario)** [`bear`] — factor direction: adverse_global_demand_activity; company outcome: **adverse_company_outcome**; value 752.00 (18.8% vs market; Δ -2.44 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 2,961.9/1,436.5; final revenue/EBIT 4,903.5/2,451.8.
  - Scenario audit [bear]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 752.00; double-count eliminated -40.68/share; overlay channels retained margin_shift_y1; margin_shift_y2.
- **Global stronger growth (shared macro scenario)** [`bull`] — factor direction: favorable_global_demand_activity; company outcome: **favorable_company_outcome**; value 755.92 (19.4% vs market; Δ 1.48 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 2,968.8/1,514.1; final revenue/EBIT 4,903.5/2,451.8.
  - Scenario audit [bull]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 755.92; double-count eliminated 24.91/share; overlay channels retained margin_shift_y1; margin_shift_y2.
- **Global inflation shock (shared macro scenario)** [`GLOBAL_INFLATION_SHOCK`] — factor direction: adverse_cost_inflation; company outcome: **adverse_company_outcome**; value 752.99 (18.9% vs market; Δ -1.45 vs base); type=generic_macro_overlay+dependency_schedule; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; revenue; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 2,963.8/1,452.3; final revenue/EBIT 4,903.5/2,451.8.
  - Scenario audit [GLOBAL_INFLATION_SHOCK]: dependency schedule source generic_m51_dependency_schedule; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 752.99; double-count eliminated 0.07/share; overlay channels retained margin_shift_y1; margin_shift_y2.
- **Supply disruption (shared factor scenario)** [`SUPPLY_DISRUPTION`] — factor direction: adverse_supply; company outcome: **adverse_company_outcome**; value 745.22 (17.7% vs market; Δ -9.23 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 2,940.5/1,440.8; final revenue/EBIT 4,861.6/2,430.8.
  - Scenario audit [SUPPLY_DISRUPTION]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 745.22; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1.
- **Tariff escalation (shared factor scenario)** [`TARIFF_ESCALATION_PARTIAL_YEAR`] — factor direction: adverse_tariffs; company outcome: **adverse_company_outcome**; value 749.35 (18.4% vs market; Δ -5.09 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 2,953.1/1,461.8; final revenue/EBIT 4,882.6/2,441.3.
  - Scenario audit [TARIFF_ESCALATION_PARTIAL_YEAR]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 749.35; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1; margin_shift_y2.
- Scenario interpretation: shared macro scenarios are factor-direction scenarios with consistent factor realizations across companies; their company-level economic outcome depends on company exposures and may invert relative to the macro label (for example, an airline can benefit from lower oil prices in a global contraction). They are not mechanically reordered and are distinct from isolated single-factor sensitivities in the dependency section.

## Independent valuation ranges and methods
- Scenario/method range: low 657.65, base 754.45, high 825.13; basis: min/max of scenario values, applicable method outputs and claim-bound equity range; not a probability-weighted confidence interval.
- Determination sensitivity range: 593.92-1,008.11 (18 one-at-a-time perturbations; deterministic, not a statistical confidence interval).
- Combined plausible range (scenarios + methods + claim bounds + sensitivities): 593.92-1,008.11. Reconciliation: WACC/terminal/growth sensitivities span 593.92-1008.11, extending the scenario/method range; the published low/high excludes discount-rate sensitivity by design and is reconciled here.
- Claim-bound endpoints (included in combined range): 750.80 to 825.13.
- consolidated_fcff_dcf (applicable=True): value 754.45; warnings none; refusal none
- multi_stage_fade_fcff (applicable=True): value 657.65; warnings none; refusal none

## Market-implied expectations and reverse valuation (reverse DCF)
- Internal valuation was frozen before external retrieval (frozen_before_external as recorded: True; freeze at 2026-12-25T12:34:52.179291Z; fingerprint `42ad6098d03b83b08d4fa377f89c515f809a9780c241501b77f09cc948fa4840`); reverse DCF uses the observed market price only as a target after that freeze and never feeds back into internal assumptions.
- **implied revenue-growth shift**: -2.8% shift (target 633.16 per share; solved=True, solutions=-0.0281); implied path 14.2%, 11.2%, 9.2%, 7.2%, 6.2%, 5.2%; base path 17.0%, 14.0%, 12.0%, 10.0%, 9.0%, 8.0%. Comparators from the same result: historical revenue CAGR 27.3%; historical operating margin average 48.2%.
- **implied EBIT-margin shift**: -6.2% shift (target 633.16 per share; solved=True, solutions=-0.0619); implied path 43.8%, 44.3%, 44.8%, 44.8%, 44.3%, 43.8%; base path 50.0%, 50.5%, 51.0%, 51.0%, 50.5%, 50.0%. Comparators from the same result: historical revenue CAGR 27.3%; historical operating margin average 48.2%.
- **implied terminal growth**: 1.1% (target 633.16 per share; solved=True, solutions=0.0113); internal terminal growth 3.0%. Comparators from the same result: historical revenue CAGR 27.3%; historical operating margin average 48.2%.
- **implied WACC**: 10.3% (target 633.16 per share; solved=True, solutions=0.1028); internal WACC 9.4%. Comparators from the same result: historical revenue CAGR 27.3%; historical operating margin average 48.2%.
- Sensitivity tables recorded: wacc_terminal_growth; revenue_growth_ebit_margin (WACC x terminal growth and growth x margin grids in the result JSON).

## External analyst comparison — external cross-checks
- Frozen before external retrieval: True (freeze at 2026-12-25T12:34:52.179291Z); fingerprint `42ad6098d03b83b08d4fa377f89c515f809a9780c241501b77f09cc948fa4840`.
- External target consensus n/a; internal vs external n/a; external grades consensus none.
- External-data warnings: FMP plan quota/access unavailable during this run; FMP analyst targets/grades/estimates were skipped and not fabricated; FMP price-target unavailable: ProviderError: skip_fmp requested; FMP grades unavailable: ProviderError: skip_fmp requested; FMP analyst estimates unavailable: ProviderError: skip_fmp requested; Finnhub key not configured; recommendations not fetched.
- Use: external targets/grades are cross-check context only; they were retrieved after the internal freeze and never fitted back into internal assumptions or values.

## Economic validation, financial and management red flags
- Economic validation: material departures 3; revisions 1; peer medians (revenue_cagr: none; operating_margin: none; capex_pct_revenue: none); guidance evidence 3, capacity evidence 9, pricing 9, competitive 3.
- Forecast checks: 2 checks (implied_incremental_roic; reinvestment_growth_consistency); macro/sector checks: 1 checks (shared_conditions_used)
- 7.2E red-flag coverage: overall **partially_assessed** (assessed 22.9%; 35 applicable rules; counts fully_assessed=7; partially_assessed=1; insufficient_evidence=12; unassessed=15; not_applicable=23).
- Authoritative 7.2E findings by cause (financial-data-quality, business-durability, management/governance, model-uncertainty), with severity/confidence/materiality:
  - **reported_earnings_reliability**: findings 16, actionable 0, max severity none/immaterial; representative ACC_ACCRUALS: Cash-flow accrual ratio (NI-CFO)/TA = -0.114 (max 0.100).
  - **business_durability**: findings 5, actionable 0, max severity low/unknown; representative BUS_INDUSTRY_TEMPLATE: No industry template applied for other industry; diagnostic proposal emitted.
  - **capital_discipline**: findings 6, actionable 0, max severity none/immaterial; representative CAP_DILUTION: Net share count change +6.4% (dilution -6.4%).
  - **management_and_governance**: findings 8, actionable 0, max severity none/unknown; representative GOV_BOARD_INDEPENDENCE: Board-independence data unavailable.
- Most severe individual findings:
  **BUS_INDUSTRY_TEMPLATE** [informational/low]: No industry template applied for other industry; diagnostic proposal emitted. (confidence low; materiality unknown)
  **ACC_ACCRUALS** [clear/none]: Cash-flow accrual ratio (NI-CFO)/TA = -0.114 (max 0.100). (confidence medium; materiality immaterial)
  **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
  **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 1.28 (min 0.85). (confidence medium; materiality immaterial)
  **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)
  **ACC_FCF_CONVERSION** [clear/none]: Free-cash-flow conversion (FCF/NI) = 1.28. (confidence medium; materiality immaterial)
- Customer concentration increased: the three major consumer reporting agencies collectively generated 60% of fiscal 2026 revenue, up from 51% in 2025; each contributed more than 10%. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_1abbb4dc)_
- Scores generated approximately 86% of combined segment operating income in fiscal 2026, before unallocated corporate costs, share-based compensation and restructuring charges. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_c1516b8e)_
- Scores accounted for approximately 89% of fiscal 2026 revenue growth. Software revenue rose approximately 7%, while its segment operating income rose approximately 1%. _(evidence: RES_SEC_FICO_10K_2026-11-06_2_c1516b8e, RES_SEC_FICO_10K_2026-11-06_0_9b4b6549)_
- In the June 2026 quarter, B2B revenue increased 49%, primarily because of a higher mortgage origination scores unit price. At June 30, platform ARR was up 62%, while non-platform ARR was down 17%. _(evidence: EARN_0000814547-26-000031)_
- Supplementary legacy heuristic diagnostics (non-authoritative; superseded by 7.2E where both apply): cash_conversion=clear; leverage=flagged; capex_intensity=clear; restructuring=flagged (+4 more)

## Confidence, uncertainty and evidence coverage
- Overall confidence: **low** (40.5/100).
- financial_data_quality: low (40.0/100) — interim quarterly numeric statements unavailable; 2 unresolved claim/bridge items bounded/assumed; ADS ratio estimate low confidence; 3 subsequent filings captured
- model_uncertainty: high (36.3/100) — 3 material forecast departures from history/peers; 1 forecasts revised/rejected by economic validation; 3 high-severity adversarial challenges; adversarial verdict: insufficient_evidence (+1 more)
- company_business_risk: high (47.9/100) — business risk capped at 48 because only 23% of risk categories were assessed
- Dominant uncertainty inputs: input=wacc_plus_1pp; value_change_per_share=-133.79; input=revenue_growth_plus_1pp; value_change_per_share=46.77; input=terminal_growth_plus_50bp; value_change_per_share=45.03; input=ebit_margin_plus_1pp; value_change_per_share=19.60; input=capex_minus_1pct_revenue; value_change_per_share=7.4391
- Attractiveness note: Valuation upside/downside vs price is reported separately and is not the same as confidence, business risk or data quality.
- Uncertainty interval note: Valuation range combines scenarios, method outputs, claim-bound adjustments and explicit AI/economic challenges; intervals widen rather than average incompatible theses.
- Evidence coverage: 121 records; kinds earnings_release_excerpt=2; filing_excerpt=22; filing_fact=46; fred_series=4; market_profile_observation=1; peer_financial_metric=6; sec_company_fact=19; sec_company_fact_history=2; unique source URLs 13; sources/providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived) (+2 more).

## Research capability and eligibility statuses
- research_available: **True**
- financially_reconciled: **True**
- valuation_available: **True**
- conditional_valuation: **True**
- eligible_for_portfolio_risk_analysis: **False**
- eligible_for_valuation_driven_allocation: **False**
- manual_review_required: **True**
- Flags: redflag_coverage_insufficient; conditional_claim_bridge; adversarial_high_challenges:3; inadequate_peer_sample; low_financial_data_quality; high_model_uncertainty; economic_validation_revisions; economic_validation:unsubstantiated_nwc_pct_incremental_revenue_departure
- Basis: required_actuals_present=True; interim_available=False; interim_gap_with_newer_filing=False; annual_reconciliation_warnings=0; adequate_peer_basket=False; model_uncertainty=high; financial_data_quality=low; company_business_risk=high

## Conditions that would invalidate the thesis
- Once specified, the base growth thesis would be invalidated by sustained segment price or volume deterioration inconsistent with its assumptions.
- The margin and cash-flow thesis would be invalidated by sustained higher operating costs, reinvestment or collection requirements than forecast.
- The equity-value thesis would require revision if refinancing terms or verified claims materially exceed modeled amounts.
- Assumption uncertainty requiring reset if evidence contradicts (segment_revenue_growth): obtain evidence
- Assumption uncertainty requiring reset if evidence contradicts (operating_margin_and_free_cash_flow): widen range
- Assumption uncertainty requiring reset if evidence contradicts (equity_claims): lower confidence
- Evidence contradicting material assumption departures (ebit_margin, nwc_pct_incremental_revenue, revenue_growth) would require assumption reset.
- Discovery of material unrecorded claims (short_term_investments; minority_interest) above bounded assumptions would lower equity value.

## Information still worth acquiring
- Remaining research questions: 4 (decision blockers first):
  - Quantify material economic dependencies and their transmission to statements and valuation.; reason: deferred_no_route; suggested next source/route: dependency_acquisition; decision_blocker=True; stage dependencies; evidence: RES_SEC_FICO_10K_2026-11-06_1_936f874a, RES_SEC_FICO_10K_2026-11-06_2_c0eefc32, RES_SEC_FICO_10K_2026-11-06_2_a4ddc66a.
  - Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP.; reason: known_disclosure_limitation; suggested next source/route: segment_extraction: re-run segment/geography extraction over refreshed SEC evidence; decision_blocker=True; stage segments; evidence: none.
  - Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.; reason: action_cap; suggested next source/route: news_verification: verify discovery leads via accessible primary evidence; decision_blocker=False; stage news; evidence: none.
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.; reason: attempt_failed; suggested next source/route: operating_driver_extraction: re-run extraction over refreshed evidence/KPI observations; decision_blocker=False; stage operating_drivers; evidence: RES_SEC_FICO_10K_2026-11-06_1_de8b347d, RES_SEC_FICO_10Q_2026-07-29_0_9c5b6935, RES_SEC_FICO_10Q_2026-07-29_1_ad6a90d6, RES_SEC_FICO_10K_2026-11-06_1_936f874a (+2 more).
- Unresolved material decision blockers: Quantify material economic dependencies and their transmission to statements and valuation.; Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP..
- Material agenda: Quantify material economic dependencies and their transmission to statements and valuation. (attempted 1); Acquire and assess tariff, export-control, sanctions and regulatory exposure by jurisdiction. (attempted 0); Acquire forward quantitative management guidance and reconcile it with the forecast. (attempted 1); Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets. (attempted 0).
- Attempted acquisitions: 4 recorded; latest shown:
  - Acquire forward quantitative management guidance and reconcile it with the forecast.: route guidance_evidence_search, outcome resolved, new evidence 2.
  - Quantify material economic dependencies and their transmission to statements and valuation.: route dependency_acquisition, outcome failed, new evidence 0, refusal dependency acquisition deferred: no additional AI rounds; remaining budget {'remaining_actions': 3, 'remaining_http_requests': 4, 'remaining….
  - Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP.: route segment_evidence_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.: route operating_driver_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
- Research-loop stopping reasons: known_disclosure_limitation; action_cap.
- Research budget used: actions=4, http_requests=8, document_bytes=2118, cost_eur=0.0; reported overrun: http_requests=0; document_bytes=0; cost_eur=0.00.
- Research-loop policy caps: objectives=decision_blockers; peers; news; max_actions=4; max_http_requests=12; max_document_bytes=32000000; max_ai_cost_eur=0.7500; max_actions_per_gap=1.

## Evidence, provenance, interventions and limitations
- Evidence register: 121 records; kinds earnings_release_excerpt=2; filing_excerpt=22; filing_fact=46; fred_series=4; market_profile_observation=1; peer_financial_metric=6; sec_company_fact=19; sec_company_fact_history=2; shared_condition=18; shared_condition_event=1; unique source URLs 13; providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived); SEC EDGAR inline XBRL; SEC companyfacts + FMP profile.
- Source URLs sample: fixtures/real/conditions; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DCOILBRENTEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=20…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DEXUSEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DGS10&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12-2…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DTWEXBGS&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-1…; https://data.sec.gov/api/xbrl/companyfacts/CIK0000814547.json; https://data.sec.gov/submissions/CIK0000814547.json; https://query1.finance.yahoo.com/v8/finance/chart/FICO?period1=1795996799&period2=1797811199&interval=1d&events=div%2Csplit (+5 more)
- Interventions/fallbacks: market_cap_fallback: provider profile market cap unavailable; computed from listing price and SEC shares/ADS ratio; horizon_from_business_economics:6y (independent of research depth); inline_xbrl_geography_unreconciled:not_used_for_exposure_shares; beta_estimation:reliability-weighted beta: 85% raw beta 1.3784 + 15% peer_median_5y 0.9553; company beta reliability=high, correlation=0.4296632143457834, observations=59; inline_xbrl_evidence:46 records; segmentation_deconsolidated:multi_business_without_sourced_segment_revenue; adversarial_high_severity_challenges:3
- Limitations:
  - interim_quarterly_numeric_unavailable_qualitative_filings_used
  - newer_earnings_release_postdates_numeric_anchor:2026-11-04
  - earnings_release_not_incorporated_disclose_only:periodicity_ambiguous
  - Country risk premium exposure uses domicile as a single-country fallback unless stated otherwise; production revenue/asset geography mapping is not yet automated.
  - AI forecast assumptions are structurally and economically validated but remain analyst-reviewable estimates; adversarial challenges and stability dispersion widen uncertainty rather than guarantee correctness.
  - Generic pipeline currently supports operating companies with positive historical operating income; bank/REIT/insurer/negative-margin turnarounds are explicitly refused pending specialized assumption acquisition.
  - External analyst targets are consensus context only and are not used to change internal assumptions.
- Cache: cold_empty (pre-existing 0, created files 266); HTTP totals requests=171; external_calls=134; retries=2; cache_hits=39; fresh_cache_hits=39; stale_cache_hits=0; AI usage calls=13; input_tokens=86176; output_tokens=18290; estimated_cost_usd=0.1776; estimated_cost_eur=0.1659.


## Run errors
None
