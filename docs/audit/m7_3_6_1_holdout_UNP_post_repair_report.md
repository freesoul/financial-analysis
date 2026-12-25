# Analysis run status

## Per-ticker status
| Ticker | Status | Reason | Independent research sections |
|---|---|---|---|
| UNP | Complete | price acquired and a fully bounded valuation was published | source, business_model, financial_position, management_and_governance, management_guidance_and_accuracy, red_flags, ai_red_flag_claims, news_and_material_developments, geopolitical_and_regulatory_exposure, sector_and_cycle, synthesis_claims, ai_roles, unknowns, geopolitical_exposure_assessment |

**UNP market data:** provider=yahoo price=281.92 USD; fallback_used=True.
- quota/plan entitlement exhausted — fmp: HTTP 429; quota/plan entitlement exhausted — HTTP 429 quota/plan-entitlement response from https://financialmodelingprep.com/stable/profile?symbol=UNP&apikey=REDACTED

> Status: **Complete.** Every ticker acquired a market price and published a bounded valuation.


# Consolidated Investment Research Comparison

| Ticker | Company | Price / ccy | Base value | Upside/(downside) | Global contraction / Base / Stronger growth (shared scenarios; company outcome varies) | WACC / COE (β) | TV % EV | Peer basket count | Quant. dep. edges | External target (internal vs target) | Claim status | Confidence | Data / Model / Business | Risk eligible | Allocation eligible | Manual review |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|---|
| UNP | UNION PACIFIC CORP | 281.92 USD | 157.12 | -44.3% | 146.61 / 157.12 / 163.58 | 8.3% / 9.0% (β 0.90) | 76.5% | inadequate | 4 | n/a (n/a) | conditional | medium | medium / medium / medium | True | False | True |

**Notes:** Confidence is separate from business risk, data quality and investment attractiveness. All valuations are independent internal estimates frozen before external analyst retrieval; external targets are comparison context only and never feed back into assumptions. Conditional claim status means unresolved optional/senior claims are bounded in the range; refused means an unbounded claim prevented point-estimate publication.



## Shared-factor reuse verification

- Companies analyzed: UNP
- Companies with shared-factor registry: 1; common registry factor IDs: 12
- Shared scenario factor paths common to 1 companies: brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly; company_ferrari_shipment_volume.quarterly_shipments.global.standard.count.none.quarterly.quarterly; enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly; eur_usd_fx.spot_rate.global.standard.usd_per_eur.usd.spot.quarterly; jet_fuel_crack_spread.price.global.standard.usd_per_bbl.usd.spot.quarterly; semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly; semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly; top_foundry_customer_demand.demand_change.global.standard.percent.none.change.quarterly (+4 more)
- Quantitative edge factor reuse across companies: none
- Verification note: Shared-factor registry IDs and shared scenario paths are necessary but NOT sufficient evidence of quantitative integration. Quantitative transmission is verified separately through compiled active edges, financial-statement effects, isolated-factor schedules without generic overlays, and actual valuation scenario audits. If registry IDs match but no factor appears in quantitative_valuation_transmission_reused_across_companies, the shared factor was not demonstrated to transmit numerically into valuation for multiple companies.

---

# Investment Research Report — UNION PACIFIC CORP (UNP)

**As of:** 2026-12-20T23:59:59Z | **Price:** 281.92 USD | **Valuation currency:** USD | **Base intrinsic value:** 157.12 | **Upside/(downside):** -44.3% | **Confidence:** medium
**Point-in-time observation:** market snapshot 2026-12-25T12:39:05.596953Z (quote_retrieved_after_requested_cutoff); requested cutoff 2026-12-20T23:59:59Z
**Research depth:** quick | **Horizon:** 5 years | **Frozen fingerprint:** `894e9f681e60deafccf190238305d0ab95bf5fadfa565c89f7a57e0df59cf025`
**Analysis status:** Complete — price acquired and a fully bounded valuation was published | **Financial freshness:** newer_earnings_release_not_fully_incorporated (anchor 2026-09-30) | **Red-flag coverage:** 28.6%

## Executive investment thesis — executive conclusion
Internal independent base value is **157.12 USD per share**, versus reference price 281.92 (-44.3% base case). Plausible value range: 121.26-217.18 (combined plausible range incl. sensitivities and claim bounds).
- 2026 nine-month revenue rose 10% to $20,278 million, and operating income rose to $8,164 million from $7,445 million a year earlier. _(evidence: RES_SEC_UNP_10Q_2026-10-22_1_8fd9f937, RES_SEC_UNP_10Q_2026-10-22_1_65b9c56a)_
- Estimated nine-month operating margin was 40.3% in 2026 versus 40.4% in 2025, despite higher revenue. _(evidence: RES_SEC_UNP_10Q_2026-10-22_1_65b9c56a)_
- Third-quarter freight revenue rose 15%, supported by higher fuel surcharges, 6% volume growth and core pricing gains, partly offset by unfavorable mix. _(evidence: RES_SEC_UNP_10Q_2026-10-22_0_9bbe625f)_
- 2025 revenue grew 1%; management attributed growth to core pricing and volume, partly offset by mix, lower fuel surcharge revenue and reduced other revenue. _(evidence: RES_SEC_UNP_10K_2026-02-06_0_a9351ea7, RES_SEC_UNP_10K_2026-02-06_0_45e04648)_
- Mexico-related shipments generated $2.9 billion of freight revenue in 2025, approximately 12.5% of total freight revenue. _(evidence: RES_SEC_UNP_10K_2026-02-06_0_a9351ea7, RES_SEC_UNP_10K_2026-02-06_2_2b25e4c8)_

### Strongest counter-thesis
Without a forecast or stated thesis, its assumptions cannot be tested. A potential counter-case is that volume growth comes with weaker mix, persistent capital spending and limited cash available after shareholder distributions.
- **high risk — revenue_growth:** No forecast carload, pricing or commodity-mix assumptions are supplied.
- **high risk — ebit_margin:** No margin trajectory or cost bridge is supplied.
- **high risk — capex:** Reported actual capex of $3,791 million exceeds depreciation and amortization of $2,538 million; no forecast capital plan is supplied.
- **medium risk — cash_flow_and_funding:** Reported operating cash flow less capex was $6,736 million, versus $5,915 million in dividends and buybacks; $1,520 million of current long-term debt is also reported.

## Current financial position — financial statement analysis
- SEC anchor period: 2025-12-31 (`ttm_income_from_sec_10q_bridge`); reporting currency USD; valuation currency USD.
- Revenue 26,363.0; operating income 10,565.0; net income 7,618.0; operating cash flow 10,527.0; capex 3,791.0; total debt 31,814.0; cash & investments 1,266.0; equity 18,467.0.
- Margins/ratios: operating margin n/a; net margin 28.9%; FCF margin n/a; capex/revenue 14.4%; debt/assets 45.6%.
- Interim/TTM reconciliation: available=True, latest quarter=2026-09-30, TTM revenue=26,363.0, TTM operating income=10,565.0, TTM supersedes annual=True; subsequent filings captured=10.
- FX translation: None 1.0 (same_currency, observation None); ADS/listing ratio estimate 1.0 (fallback_one_no_market_cross_check).
- Claim bridge: base assumes unresolved items zero, marked conditional; bounded equity range 157.10-157.14 per share (claim upper bound 11.7 USD_m; omitted-asset bound 11.7).
- Unresolved/bounded claim items: short_term_investments; minority_interest; preferred_stock. Method: Unresolved optional/senior claims assumed zero in reported analytic point value; bounded range deducts peer-derived upper bounds or explicit zero bounds only (stale observations are never treated as conservative bounds) and adds bounded omitted investment assets; unbounded items trigger refusal.
  - minority_interest (claim): bound 11.7 — peer 75th-percentile minority_interest ratio 0.04% of revenue x company revenue x 1.25 conservatism; peer count 3
  - preferred_stock (claim): bound 0.0 — all 3 comparable peers that report preferred_stock report an explicit zero; peer-evidence zero bound
  - short_term_investments (asset): bound 11.7 — peer 75th-percentile short_term_investments ratio 0.04% of revenue x company revenue x 1.25 conservatism; peer count 1

## Business model and economic engine
- Classification: **automotive manufacturer**; canonical archetype: railroad; business tags: agriculture; automotive; chemicals; food_beverage; manufacturing; mining; oil_gas; renewable_energy (+1 more).
- Classification confidence: 0.60; secondary archetypes: none; ambiguity: none.
- Descriptive business fields: description: SEC SIC 4011: Railroads, Line-Haul Operating; sector: Industrials; industry: Line-haul freight railroads; summary: Union Pacific generates freight revenue by transporting products across bulk, industrial and premium commodity groups. Revenue depends on carloads and average revenue per car, which is affected by pricing, traffic mix an….
- Union Pacific generates freight revenue by transporting products across bulk, industrial and premium commodity groups. Revenue depends on carloads and average revenue per car, which is affected by pricing, traffic mix and fuel surcharges. _(evidence: RES_SEC_UNP_10K_2026-02-06_0_a9351ea7, RES_SEC_UNP_10Q_2026-10-22_1_8fd9f937, RES_SEC_UNP_10K_2026-02-06_1_e72a0d07)_
- In 2025, total revenue was $24.51 billion, including $23.22 billion in freight revenue; bulk, industrial and premium freight contributed $7.59 billion, $8.60 billion and $7.03 billion, respectively. _(evidence: RES_SEC_UNP_10K_2026-02-06_0_a9351ea7, RES_SEC_UNP_10K_2026-02-06_1_e72a0d07)_
- Shipments to and from Mexico generated $2.9 billion of freight revenue in 2025, approximately 12.5% of freight revenue. _(evidence: RES_SEC_UNP_10K_2026-02-06_0_a9351ea7, RES_SEC_UNP_10K_2026-02-06_2_2b25e4c8)_
- Revenue rose 10% year over year in the first nine months of 2026; operating income rose to $8.16 billion from $7.45 billion. _(evidence: RES_SEC_UNP_10Q_2026-10-22_1_65b9c56a)_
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
- Bridge: archetype general (canonical railroad); disposition: **no industry-specific adjustment required** on available evidence (general bridge); applies_to_forecast=False.
- FCFF verification: status not_applicable; year-1 FCFF delta n/am, total FCFF delta n/am; note: bridge does not adjust forecast cash flows.
- Limitation: none recorded beyond the disposition above; 'no adjustment required' is distinguished from 'unavailable' by the limitation field (present = unavailable/refused, absent with a general/zero-investment bridge = no adjustment required).
- Accounting-related red-flag findings:
- **ACC_ACCRUALS** [clear/none]: Cash-flow accrual ratio (NI-CFO)/TA = -0.031 (max 0.100). (confidence medium; materiality immaterial)
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 1.30 (min 0.85). (confidence medium; materiality immaterial)
- **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)

## Operating KPIs and historical evolution
- Extraction: available=True; driver_count=5; discovered kinds: capex; revenue; revenue_growth; rpo; volume_growth; counts: financial_observations=2; operating_kpis=5; drivers=5; economic_drivers=4; reconciled_identities=0; quantified_dependencies=0.
- Drivers (ordered by KPI, then period, so historical evolution is visible; validated ≠ partial/refused):
- **capex** (capex): 3,791.00 millions USD; period 2025-12-31 (annual); basis period; segment company/unstated; status **partial**; evidence: FACT_UNP_CAPEX. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **revenue** (revenue): 26,363.00 millions USD; period 2025-12-31 (annual); basis period; segment company/unstated; status **partial**; evidence: FACT_UNP_REVENUE. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **revenue** (revenue): 6,200.00 millions USD; period 2026-12-20; basis period; segment company/unstated; status **partial**; evidence: EARN_0000100885-26-000154. Limitation: driver period is not explicitly stated; period_end defaults to as_of 2026-12-20 and the value is not fully validated; driver scope is consolidated/unknown for a multi-segment issue…
- **revenue_growth** (revenue growth): 1.0% fraction; period 2025-12-31; basis period; segment company/unstated; status **partial**; evidence: RES_SEC_UNP_10K_2026-02-06_0_45e04648. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **revenue_growth** (revenue growth): 15.0% fraction; period 2025-12-31 (quarterly); basis period; segment company/unstated; status **partial**; evidence: RES_SEC_UNP_10Q_2026-10-22_0_9bbe625f. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **revenue_growth** (revenue growth): 21.0% fraction; period 2026-12-31 (quarterly); basis period; segment Premium; status **qualitative**; evidence: RES_SEC_UNP_10Q_2026-10-22_2_9841f1d6. Limitation: period_end 2026-12-31 is after as_of 2026-12-20; forward-dated values are not historical operating drivers
- **rpo** (remaining performance obligations): 157.00 millions USD; period 2025-12-31; basis period; segment company/unstated; status **partial**; evidence: XBRL_UNP_RPO_US_GAAP_REVENUEREMAININGPERFORMANCEOBLIGATION_NONE_2025_4E6605C5. Limitation: definition/basis: rpo is reported on a GAAP basis; compare only with GAAP/reported-basis values of the same definition; driver scope is consolidated/unknown for a multi-segment iss…
- **volume_growth** (volume growth): 6.0% fraction; period 2025-12-31 (quarterly); basis period; segment company/unstated; status **partial**; evidence: RES_SEC_UNP_10Q_2026-10-22_0_9bbe625f. Limitation: driver scope is consolidated/unknown for a multi-segment issuer; segment reconciliation is not possible
- **volume_growth** (volume growth): 11.0% fraction; period 2026-12-31 (quarterly); basis period; segment Premium; status **qualitative**; evidence: RES_SEC_UNP_10Q_2026-10-22_2_9841f1d6. Limitation: period_end 2026-12-31 is after as_of 2026-12-20; forward-dated values are not historical operating drivers
- Two-factor volumexprice pairs: none recorded (no reconciled pair is asserted).
- Driver coverage: multi_segment=True, complete=False, coverage_fraction=n/a, scope=segment; segments: segment=Bulk; has_validated_pair=False; segment=Industrial; has_validated_pair=False; segment=Premium; has_validated_pair=False.
- Operating-driver limitations: no two-factor pair reconciles to reported segment revenue within the 5% tolerance; multi-segment revenue coverage is incomplete (n/a); a company-level quantitative driver path is refused; some parsed drivers are qualitative (period/basis/scope not explicit) and are excluded from quantitative reconciliation (+2 more).

## Management quality and governance
- Management quality (guidance track-record based, where recorded): **unknown**. Unknown is not healthy or positive; it means execution/governance quality could not be inferred from the available like-for-like evidence.
- Basis: unknown: no quantitative management guidance evidence is available at the cutoff; execution quality cannot be observed from absent evidence (this is not a negative assessment)
- Guidance track record behind the verdict: evaluated=0, hits=0, misses=0, hit_rate=n/a.
- Third-quarter 2026 revenue rose 15% year over year to $7,197 million; operating income rose to $2,943 million from $2,549 million. _(evidence: RES_SEC_UNP_10Q_2026-10-22_1_8fd9f937, RES_SEC_UNP_10Q_2026-10-22_0_1d2c8c20)_
- Nine-month 2026 revenue rose 10% to $20,278 million, while operating income rose to $8,164 million from $7,445 million. Operating margin declined slightly to approximately 40.3% from 40.4%. _(evidence: RES_SEC_UNP_10Q_2026-10-22_1_8fd9f937, RES_SEC_UNP_10Q_2026-10-22_1_65b9c56a)_
- Management attributed third-quarter freight revenue growth to higher fuel surcharges, 6% volume growth and core pricing gains, partly offset by unfavorable mix. _(evidence: RES_SEC_UNP_10Q_2026-10-22_0_9bbe625f)_
- Third-quarter fuel expense increased to $1,040 million from $616 million. Management says fuel surcharge programs typically trail fuel price changes by approximately two months. _(evidence: RES_SEC_UNP_10Q_2026-10-22_0_1d2c8c20, RES_SEC_UNP_10K_2026-02-06_2_bad36e86)_
- Full-year 2025 revenue grew 1%; management attributed the increase to core pricing and volume, partly offset by mix, lower fuel surcharge revenue and reduced other revenue. _(evidence: RES_SEC_UNP_10K_2026-02-06_0_a9351ea7, RES_SEC_UNP_10K_2026-02-06_0_45e04648)_
- Governance/management red-flag findings:
- **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
- **GOV_BOARD_INDEPENDENCE** [unknown/none]: Board-independence data unavailable. (confidence medium; materiality unknown)
- **GOV_COMPENSATION** [unknown/none]: Compensation vs shareholder-outcome data unavailable. (confidence medium; materiality unknown)
- **GOV_EXEC_TURNOVER** [unknown/none]: Executive-turnover coverage unavailable. (confidence medium; materiality unknown)
- **GOV_INSIDER_TXN** [unknown/none]: Insider-transaction coverage unavailable. (confidence medium; materiality unknown)
- Governance/guidance evidence IDs: RES_SEC_UNP_10K_2026-02-06_0_77f8c49c

## Management guidance history and credibility
- Guidance/outlook evidence records: 0; IDs: none; commitments recorded: 0.
- No structured quantitative guidance commitments recorded; no guidance anchor or accuracy score is asserted (and credibility is not zero).
- Credibility: withheld; evaluation counts: evaluated=0, hits=0, misses=0, hit_rate=n/a, directionally_correct=0. Credibility is withheld (not zero) until enough like-for-like realised commitments have been evaluated.
- Guidance vs internal model: agree=0, differ=0, incomparable=0, total=0, material_differences=0, unresolved_differences=0 (guidance never overrides the model).
- Guidance limitations: no explicit quantitative guidance parsed from available disclosures; no explicit quantitative management guidance parsed; no guidance assumption anchor or accuracy score is available; guidance credibility withheld: 0 evaluated commitment(s) (of 0 eligible), fewer than 3 commitments with like-for-like realised actuals were evaluated.

## Competitive positioning and Peer comparisons
- Discovery method: SEC EDGAR SIC Atom inactive/active filer listing + SEC company_tickers CIK mapping + FMP profile business/industry/size similarity; no valuation multiples used for selection (selection does not use observed valuation multiples as economic evidence).
- Candidates considered: 3
- Union Pacific groups freight into Bulk, Industrial and Premium. In 2025, these generated $7.586 billion, $8.604 billion and $7.030 billion of freight revenue, respectively. _(evidence: RES_SEC_UNP_10K_2026-02-06_1_e72a0d07)_
- Freight revenue depends on carloads and average revenue per car, which is affected by pricing, traffic mix and fuel surcharges. _(evidence: RES_SEC_UNP_10Q_2026-10-22_1_8fd9f937)_
- Third-quarter 2026 freight revenue rose 15%, supported by higher fuel surcharges, 6% volume growth and core pricing gains, partly offset by unfavorable mix. _(evidence: RES_SEC_UNP_10Q_2026-10-22_0_9bbe625f)_
- The rail network may support a competitive moat, but its ownership and maintenance requirements also create a cost disadvantage relative to transport modes using publicly maintained rights-of-way. _(evidence: RES_SEC_UNP_10K_2026-02-06_1_5139872e)_
- **business_similarity:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **size_matched:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **direct_operating_competitors:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **economic_analogues:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **valuation_comparables:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- **cost_of_capital_comparables:** included none (count 0, adequate=False); median EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, revenue CAGR n/a, operating margin n/a, capex/revenue n/a.
- Economic-similarity verdict counts: pass=0; fail=0; insufficient_evidence=3 (pass required for peer-multiple use; fail excluded from both multiple and beta use).
  - CSX (CSX CORP): period 2025-12-31, US_GAAP, revenue 14,092.0 USD_m, op margin 32.1%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 0d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.8640); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - FIP (FTAI Infrastructure Inc.): period 2025-12-31, US_GAAP, revenue 502.5 USD_m, op margin 0.0%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 0d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.1401); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
  - NSC (NORFOLK SOUTHERN CORP): period 2025-12-31, US_GAAP, revenue 12,180.0 USD_m, op margin 35.8%, EV/EBITDA n/ax, EV/EBIT n/ax, P/E n/ax, period drift 0d, warnings none; similarity **insufficient_evidence** (label_only_signals_without_description_evidence; industry_match=0.0%; sector_match=0.0%; description_token_overlap=0.00; sic_exact=100.0%; size_similarity=0.8323); peer-multiple eligible=False, beta eligible=True; excluded/refused: economic_similarity_insufficient.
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
- Narrative risk-evidence leads (leads only; not converted exposures without a dated rule + issuer link): RES_SEC_UNP_10K_2026-02-06_1_5139872e: Additionally, we must build or acquire and maintain our rail system, while trucks, barges, and maritime operators are ab…; RES_SEC_UNP_10K_2026-02-06_1_4c08c36d: S. and foreign, including imposition of tariffs on imports, could cause demand for shipping from international markets t…; RES_SEC_UNP_10K_2026-02-06_2_bed3c191: Additionally, future market conditions or legislative or regulatory activities could adversely affect our ability to app….
- Geopolitical limitations: Headquarters or domicile is not treated as a revenue, asset or operations geography split; only explicit geographic disclosures populate values.; Country risk premium is not computed here. Cost-of-capital country risk remains in valuation/inputs.py, whose assert_no_country_double_count guard refuses charging it in both cash… (+8 more).
### Material company news
- News verdict counts: verified=1; single_source=0; discovery_only=0; conflicting=0; irrelevant=0; stale=0; unknown=0 (headlines/discovery items are leads, not verified facts).
- Material events shown: 1 material (verified=1, single-source/discovery=0); only material, issuer-matched events are listed below — single-source/discovery items remain leads.
- **"Our safety, service, and operating momentum continued in the first quarter as we further challenged 'what's possible' from our great railroad," said Jim Vena,…** (2026-04-23; freshness current): verdict verified_event, relevance material, independent sources 1, corroboration single_source; evidence: EARN_0000100885-26-000154.
- News limitations: numeric_use_allowed=false: news is discovery/qualitative evidence only; quantitative claims require primary financial evidence (filings, releases or statistical series); news verification is limited to accessible, attributable, point-in-time sources; unverified snippets are never promoted to facts (+1 more).

## Economic dependency analysis — recursive dependency analysis
- Lifecycle counts (each stage separately):
  - discovered: 5
  - validated/accepted: 5
  - quantified: 4
  - qualitative/unquantified: 1
  - compiled (compiled active): 5 (quantitative compiled active: 4)
  - scenario activated: 1 (quantitative scenario activated: 0)
  - affecting financial statements: 0
  - affecting valuation: 2
  - material inactive: 0
  - edges by blocked reason: no_scenario_path_for_cause=3; qualitative_no_coefficient=1; zero_shock_delta=1
  - planner rounds: 1
  - inactive counts as recorded: material_inactive_dependencies=0
- Stopping reasons: Stop after the four bounded requests or earlier if the required filing evidence is already available.; Use existing shared macro and regulatory conditions where available; do not a…
- Shared-factor reuse: brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly; rail_freight_demand.demand.united_states.standard.percent.none.change.quarterly; rail_fuel_all_in_unit_cost.price.united_states.standard.percent.none.change.quarterly (shared registry factors: 15; unique shared keys: 12; quantitative reuse: rail_freight_demand.demand.united_states.standard.percent.none.change.quarterly; rail_fuel_all_in_unit_cost.price.united_states.standard.percent.none.change.quarterly); compiled active quantitative affecting valuation: 2.
- **operating_expense** ← rail_fuel_all_in_unit_cost.price.united_states.standard.percent.none.change.quarterly via B_derived_from_disclosed_operating_data (quantified; direction 1/positive): At fixed fuel consumption, a higher all-in unit cost increases fuel expense. [compiled active True; activated False; statements False; valuation True; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing Fuel consumption volumes and surcharge coverage.; evidence: RES_SEC_UNP_10K_2026-02-06_2_bad36e86, RES_SEC_UNP_10Q_2026-10-22_0_1d2c8c20]
- **operating_profit** ← unp.operating_expense via B_derived_from_disclosed_operating_data (quantified; direction -1/negative): Holding operating revenue fixed, an increase in operating expense reduces operating profit. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing none; evidence: RES_SEC_UNP_10Q_2026-10-22_0_1d2c8c20]
- **revenue** ← rail_freight_demand.demand.united_states.standard.percent.none.change.quarterly via E_explicit_assumption_range (quantified; direction 1/positive): Lower demand for rail services can reduce freight revenue. [compiled active True; activated False; statements False; valuation True; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing Quarterly commodity volumes, realized rates, demand measures and capacity constraints.; evidence: RES_SEC_UNP_10K_2026-02-06_0_47f81a4a, RES_SEC_UNP_10Q_2026-10-22_0_1d2c8c20]
- **operating_profit** ← unp.revenue via B_derived_from_disclosed_operating_data (quantified; direction -1/negative): Holding operating expense fixed, an increase in operating revenue increases operating profit. [compiled active True; activated False; statements False; valuation False; superseded by None; scenario contributions baseline=0.00, GLOBAL_INFLATION_SHOCK=0.00, GLOBAL_CONTRACTION=0.00, GLOBAL_STRONGER_GROWTH=0.00, SUPPLY_DISRUPTION=0.00, TARIFF_ESCALATION_PARTIAL_YEAR=0.00, CHIP_CYCLE_DOWN=0.00; missing Incremental expenses associated with changes in freight volume.; evidence: RES_SEC_UNP_10Q_2026-10-22_0_1d2c8c20]
- **operating_expense** ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly via F_qualitative_only (unquantified/refused; direction 1/positive): Brent could influence rail fuel costs, but the supplied evidence does not establish the transmission magnitude. [compiled active True; activated True; statements False; valuation False; superseded by None; scenario contributions none; missing Fuel gallons consumed; Rail fuel price series or disclosed procurement sensitivity; Procurement terms and timing; evidence: RES_SEC_UNP_10Q_2026-10-22_0_1d2c8c20, RES_SEC_UNP_10K_2026-02-06_2_bad36e86]
- Inactive / blocked dependencies, including material inactive dependencies (reasons and next evidence as recorded; activation is never faked):
  - **operating_expense** ← rail_fuel_all_in_unit_cost.price.united_states.standard.percent.none.change.quarterly: inactive reasons: none recorded; blocked reason: no_scenario_path_for_cause (no shared-scenario factor path exists for this cause (or its originating cause); combined scenarios therefore never shock it; no scenario path for cause); next evidence: add an explicit shared-scenario factor path (with evidence) for this cause, or keep it as an isolated reference-move sensitivity only; quantified=True, compiled_active=True, activated=False; missing: Fuel consumption volumes and surcharge coverage..
  - **operating_profit** ← unp.operating_expense: inactive reasons: none recorded; blocked reason: zero_shock_delta (the cause appears in shared scenario paths but every path delta is zero (or relative_pct against a zero/missing baseline); zero shock delta); next evidence: supply a non-zero scenario path for this cause in at least one shared scenario, or widen the edge lag/duration window if the shock timing was missed; quantified=True, compiled_active=True, activated=False; missing: none.
  - **revenue** ← rail_freight_demand.demand.united_states.standard.percent.none.change.quarterly: inactive reasons: none recorded; blocked reason: no_scenario_path_for_cause (no shared-scenario factor path exists for this cause (or its originating cause); combined scenarios therefore never shock it; no scenario path for cause); next evidence: add an explicit shared-scenario factor path (with evidence) for this cause, or keep it as an isolated reference-move sensitivity only; quantified=True, compiled_active=True, activated=False; missing: Quarterly commodity volumes, realized rates, demand measures and capacity constraints..
  - **operating_profit** ← unp.revenue: inactive reasons: none recorded; blocked reason: no_scenario_path_for_cause (no shared-scenario factor path exists for this cause (or its originating cause); combined scenarios therefore never shock it; no scenario path for cause); next evidence: add an explicit shared-scenario factor path (with evidence) for this cause, or keep it as an isolated reference-move sensitivity only; quantified=True, compiled_active=True, activated=False; missing: Incremental expenses associated with changes in freight volume..
  - **operating_expense** ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly: inactive reasons: none recorded; blocked reason: qualitative_no_coefficient (edge is qualitative/refused: no evidence-backed coefficient, so no numeric delta can be transmitted; qualitative no coefficient); next evidence: obtain a disclosed, derived or empirical coefficient (method A-D) or an explicitly labelled method-E assumption range; quantified=False, compiled_active=True, activated=True; missing: Fuel gallons consumed; Rail fuel price series or disclosed procurement sensitivity; Procurement terms and timing.
- Unquantified/qualitative dependencies:
  - operating_expense ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): Brent could influence rail fuel costs, but the supplied evidence does not establish the transmission magnitude.
  - operating_expense ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): Brent could influence rail fuel costs, but the supplied evidence does not establish the transmission magnitude.
  - operating_expense ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): Brent could influence rail fuel costs, but the supplied evidence does not establish the transmission magnitude.
  - operating_expense ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly (GLOBAL_INFLATION_SHOCK): Brent could influence rail fuel costs, but the supplied evidence does not establish the transmission magnitude.
  - operating_expense ← brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly (GLOBAL_CONTRACTION): Brent could influence rail fuel costs, but the supplied evidence does not establish the transmission magnitude.
- Isolated single-factor dependency sensitivities (generic overlays held at zero; one factor at a time):
  - brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly: no_nonzero_dependency_schedule_line; edges none; year-1 FCFF n/a → n/a (Δ n/a); value/share n/a → n/a (Δ n/a); dependency_only=None.
  - rail_freight_demand.demand.united_states.standard.percent.none.change.quarterly: evaluated; edges rail_demand_to_revenue, revenue_to_profit; year-1 FCFF 6,869.67 → 6,898.99 (Δ 29.32); value/share 157.12 → 157.20 (Δ 0.08); dependency_only=True.
  - rail_fuel_all_in_unit_cost.price.united_states.standard.percent.none.change.quarterly: evaluated; edges expense_to_profit, fuel_unit_cost_to_expense; year-1 FCFF 6,869.67 → 6,837.72 (Δ -31.95); value/share 157.12 → 157.05 (Δ -0.07); dependency_only=True.
- Combined shared-scenario dependency valuation effects (labeled by actual transmission source):
  - GLOBAL_INFLATION_SHOCK: -0.42 per share (-0.3%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario
  - SUPPLY_DISRUPTION: -2.34 per share (-1.5%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario
  - TARIFF_ESCALATION_PARTIAL_YEAR: -1.32 per share (-0.8%), channels revenue_growth; ebit_margin; dependency_only=False; generic_overlay_applied=True; source zero_quantitative_dependency_shock_for_shared_scenario

## Cost of capital and terminal reliability
- Beta: selected 0.8952 (company input 0.8952; raw company beta 0.8499; source Yahoo Finance monthly adjusted close vs SPY; window monthly_5y; observations 59; correlation 0.579; reliability high).
- Beta selection: reliability-weighted beta: 85% raw beta 0.8499 + 15% peer_median_5y 1.1520; company beta reliability=high, correlation=0.578861972686828, observations=59; uncertainty range: low=0.6901; base=0.8952; high=1.6579; basis=min/max across available monthly company windows and peer 5y betas; includes raw negative/noisy observations if present and is not clamped.
- WACC 8.3%; COE 9.0%; country CRP 0.2% (domicile-based country exposure (FMP profile country), not revenue-weighted; peer beta set from discovered peer profiles).
- Reliability: central_estimate_allowed_with_reliability_checks; WACC-terminal growth spread 5.3%; terminal share 76.5%; WACC +1pp value change 20.6%; g +0.5pp value change 5.8%; refusal reasons none.

## Forecast assumptions
- **capex_pct_revenue**: 15.0%, 15.0%, 15.0%, 14.8%, 14.8%; provenance: AI independent forecast (independent_forecast); confidence: medium; uncertainty basis: Maintenance versus expansion spending, capacity utilization and future project commitments are not supplied. Capex intan…; evidence: none. Source/rationale: The forecast maintains substantial rail investment after historical capex rose from 3,452 in 2024 to 3,791 in 2025; it is not management guidance. Mechanism: Network maintenance and equipment replacement consume capital, with limited capacity investment supporting the modest growth forecast.
- **cash_tax_rate**: 23.2%, 23.2%, 23.2%, 23.2%, 23.2%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Cash taxes are timing-sensitive; 2025 cash taxes paid are not supplied, and future tax law and depreciation deductions a…; evidence: none. Source/rationale: The forecast holds near the supplied cash tax rate rather than treating the historical income tax expense as cash taxes. Mechanism: Cash taxes follow taxable income, adjusted for depreciation timing and other tax provisions.
- **dep_amort_pct_revenue**: 9.8%, 9.9%, 10.0%, 10.0%, 10.0%; provenance: AI independent forecast (independent_forecast); confidence: medium; uncertainty basis: Asset lives, project timing, retirements and treatment of lease amortization are not specified.; evidence: none. Source/rationale: The path remains near recent depreciation intensity, with a modest increase as capital investment enters service. Supplied actual depreciation of 2,538 differs… Mechanism: Sustained track and equipment investment adds depreciable assets, partly offset by revenue growth.
- **ebit_margin**: 40.0%, 40.1%, 40.2%, 40.3%, 40.3%; provenance: AI independent forecast (independent_forecast); confidence: medium; uncertainty basis: The supplied actuals operating income of 10,565 differs from 2025 history of 9,846. Fuel costs, service disruptions, lab…; evidence: none. Source/rationale: The path stays close to the operating profitability indicated by historical revenue and operating income, without assuming a large efficiency breakthrough. Mechanism: Pricing and modest volume growth support fixed-cost absorption, offset by labor, maintenance and fuel costs.
- **nwc_pct_incremental_revenue**: 4.0%, 4.0%, 4.0%, 4.0%, 4.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Inventories, other operating current assets and liabilities, and their timing are missing; receivables and payables alon…; evidence: none. Source/rationale: A modest working-capital investment assumption reflects the limited change in supplied receivables and payables between 2024 and 2025. Mechanism: Growing freight billings require additional receivables, partly financed by operating payables.
- **revenue_growth**: 2.5%, 3.0%, 3.5%, 3.5%, 3.0%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Freight volumes, pricing, fuel surcharges and the opening revenue baseline are uncertain. No quantitative dependency has…; evidence: none. Source/rationale: Conservative growth reflects the historical revenue increase from 24,250 in 2024 to 24,510 in 2025. The supplied actuals revenue of 26,363 conflicts with 2025 h… Mechanism: Modest freight demand growth and pricing support revenue, while truck and rail competition and capacity constraints limit gains.
- **sbc_pct_revenue**: 0.6%, 0.6%, 0.6%, 0.6%, 0.6%; provenance: AI independent forecast (independent_forecast); confidence: medium; uncertainty basis: Future grant values, vesting outcomes and compensation policy are unknown.; evidence: none. Source/rationale: The assumption remains close to recent share-based compensation expense of 118 in 2024 and 142 in 2025 relative to revenue. Mechanism: Equity compensation grows broadly with the business, subject to award design and employee retention needs.
- **share_dilution_pct**: -1.0%, -1.0%, -0.8%, -0.6%, -0.5%; provenance: AI independent forecast (independent_forecast); confidence: low; uncertainty basis: Repurchase authorization, execution, financing and share issuance are unknown. Use a separate gross dilution convention…; evidence: none. Source/rationale: These are signed net annual share-count changes, not gross issuance: negative values represent repurchases exceeding dilution. Diluted shares declined from 608.… Mechanism: Continued but moderating repurchases offset equity issuance; investment needs, dividends and debt constrain capital available for buybacks.
- Base forecast summary: year 1 revenue 27,022.1, EBIT 10,808.8, FCFF 6,869.7; final year revenue 30,709.6, EBIT 12,376.0, FCFF 7,994.9.
- Historical anchors for deviation checks: revenue CAGR 1.1%, operating margin average 40.1%, capex/revenue median 14.9%.
- Material departures from historical anchors: none recorded in economic validation.
- Terminal assumptions: terminal growth 2.5%, terminal ROIC 16.6%, terminal margin 40.2%; terminal value share 76.5%.

## Scenario and sensitivity analysis
- **Deterministic base forecast** [`base`] — factor direction: generic/base; company outcome: **base**; value 157.12 (-44.3% vs market; Δ 0.00 vs base); type=base; company-level bear/bull: True; channels modeled none; omitted none; year1 revenue/EBIT 27,022.1/10,808.8; final revenue/EBIT 30,709.6/12,376.0.
- **Global contraction (shared macro scenario)** [`bear`] — factor direction: adverse_global_demand_activity; company outcome: **adverse_company_outcome**; value 146.61 (-48.0% vs market; Δ -10.51 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 26,231.2/10,099.0; final revenue/EBIT 29,231.9/11,780.5.
  - Scenario audit [bear]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 146.61; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; revenue_growth_shift_y2; margin_shift_y1; margin_shift_y2.
- **Global stronger growth (shared macro scenario)** [`bull`] — factor direction: favorable_global_demand_activity; company outcome: **favorable_company_outcome**; value 163.58 (-42.0% vs market; Δ 6.46 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 27,549.3/11,295.2; final revenue/EBIT 31,612.8/12,739.9.
  - Scenario audit [bull]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 163.58; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; revenue_growth_shift_y2; margin_shift_y1; margin_shift_y2.
- **Global inflation shock (shared macro scenario)** [`GLOBAL_INFLATION_SHOCK`] — factor direction: adverse_cost_inflation; company outcome: **adverse_company_outcome**; value 156.70 (-44.4% vs market; Δ -0.42 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 27,153.9/10,590.0; final revenue/EBIT 30,709.6/12,376.0.
  - Scenario audit [GLOBAL_INFLATION_SHOCK]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 156.70; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; revenue_growth_shift_y2; margin_shift_y1; margin_shift_y2.
- **Supply disruption (shared factor scenario)** [`SUPPLY_DISRUPTION`] — factor direction: adverse_supply; company outcome: **adverse_company_outcome**; value 154.79 (-45.1% vs market; Δ -2.34 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 26,758.4/10,435.8; final revenue/EBIT 30,410.0/12,255.2.
  - Scenario audit [SUPPLY_DISRUPTION]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 154.79; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1.
- **Tariff escalation (shared factor scenario)** [`TARIFF_ESCALATION_PARTIAL_YEAR`] — factor direction: adverse_tariffs; company outcome: **adverse_company_outcome**; value 155.80 (-44.7% vs market; Δ -1.32 vs base); type=generic_macro_overlay; company-level bear/bull: False; channels modeled revenue_growth; ebit_margin; omitted demand/volume response beyond explicitly mapped factor; competitive response; management mitigation; balance-sheet/financing feedback; year1 revenue/EBIT 26,890.3/10,621.7; final revenue/EBIT 30,559.8/12,315.6.
  - Scenario audit [TARIFF_ESCALATION_PARTIAL_YEAR]: dependency schedule source zero_quantitative_dependency_shock_for_shared_scenario; generic overlay applied=True; reconciliation method mechanism_level_line_reconciliation; reconciled value 155.80; double-count eliminated 0.00/share; overlay channels retained revenue_growth_shift_y1; margin_shift_y1; margin_shift_y2.
- Scenario interpretation: shared macro scenarios are factor-direction scenarios with consistent factor realizations across companies; their company-level economic outcome depends on company exposures and may invert relative to the macro label (for example, an airline can benefit from lower oil prices in a global contraction). They are not mechanically reordered and are distinct from isolated single-factor sensitivities in the dependency section.

## Independent valuation ranges and methods
- Scenario/method range: low 146.61, base 157.12, high 163.58; basis: min/max of scenario values, applicable method outputs and claim-bound equity range; not a probability-weighted confidence interval.
- Determination sensitivity range: 121.26-217.18 (18 one-at-a-time perturbations; deterministic, not a statistical confidence interval).
- Combined plausible range (scenarios + methods + claim bounds + sensitivities): 121.26-217.18. Reconciliation: WACC/terminal/growth sensitivities span 121.26-217.18, extending the scenario/method range; the published low/high excludes discount-rate sensitivity by design and is reconciled here.
- Claim-bound endpoints (included in combined range): 157.10 to 157.14.
- consolidated_fcff_dcf (applicable=True): value 157.12; warnings none; refusal none
- multi_stage_fade_fcff (applicable=True): value 150.78; warnings none; refusal none

## Market-implied expectations and reverse valuation (reverse DCF)
- Internal valuation was frozen before external retrieval (frozen_before_external as recorded: True; freeze at 2026-12-25T12:43:48.296045Z; fingerprint `894e9f681e60deafccf190238305d0ab95bf5fadfa565c89f7a57e0df59cf025`); reverse DCF uses the observed market price only as a target after that freeze and never feeds back into internal assumptions.
- **implied revenue-growth shift**: 11.2% shift (target 281.92 per share; solved=True, solutions=0.1123); implied path 13.7%, 14.2%, 14.7%, 14.7%, 14.2%; base path 2.5%, 3.0%, 3.5%, 3.5%, 3.0%. Comparators from the same result: historical revenue CAGR 1.1%; historical operating margin average 40.1%.
- **implied EBIT-margin shift**: 23.0% shift (target 281.92 per share; solved=True, solutions=0.2298); implied path 63.0%, 63.1%, 63.2%, 63.3%, 63.3%; base path 40.0%, 40.1%, 40.2%, 40.3%, 40.3%. Comparators from the same result: historical revenue CAGR 1.1%; historical operating margin average 40.1%.
- **implied terminal growth**: 5.7% (target 281.92 per share; solved=True, solutions=0.0573); internal terminal growth 2.5%. Comparators from the same result: historical revenue CAGR 1.1%; historical operating margin average 40.1%.
- **implied WACC**: 6.2% (target 281.92 per share; solved=True, solutions=0.0615); internal WACC 8.3%. Comparators from the same result: historical revenue CAGR 1.1%; historical operating margin average 40.1%.
- Sensitivity tables recorded: wacc_terminal_growth; revenue_growth_ebit_margin (WACC x terminal growth and growth x margin grids in the result JSON).

## External analyst comparison — external cross-checks
- Frozen before external retrieval: True (freeze at 2026-12-25T12:43:48.296045Z); fingerprint `894e9f681e60deafccf190238305d0ab95bf5fadfa565c89f7a57e0df59cf025`.
- External target consensus n/a; internal vs external n/a; external grades consensus none.
- External-data warnings: FMP plan quota/access unavailable during this run; FMP analyst targets/grades/estimates were skipped and not fabricated; FMP price-target unavailable: ProviderError: skip_fmp requested; FMP grades unavailable: ProviderError: skip_fmp requested; FMP analyst estimates unavailable: ProviderError: skip_fmp requested; Finnhub key not configured; recommendations not fetched.
- Use: external targets/grades are cross-check context only; they were retrieved after the internal freeze and never fitted back into internal assumptions or values.

## Economic validation, financial and management red flags
- Economic validation: material departures 0; revisions 0; peer medians (revenue_cagr: none; operating_margin: none; capex_pct_revenue: none); guidance evidence 1, capacity evidence 11, pricing 15, competitive 6.
- Forecast checks: 2 checks (implied_incremental_roic; reinvestment_growth_consistency); macro/sector checks: 1 checks (shared_conditions_used)
- 7.2E red-flag coverage: overall **partially_assessed** (assessed 28.6%; 35 applicable rules; counts fully_assessed=9; partially_assessed=1; insufficient_evidence=10; unassessed=15; not_applicable=23).
- Authoritative 7.2E findings by cause (financial-data-quality, business-durability, management/governance, model-uncertainty), with severity/confidence/materiality:
  - **reported_earnings_reliability**: findings 16, actionable 0, max severity none/immaterial; representative ACC_ACCRUALS: Cash-flow accrual ratio (NI-CFO)/TA = -0.031 (max 0.100).
  - **business_durability**: findings 5, actionable 0, max severity low/unknown; representative BUS_INDUSTRY_TEMPLATE: No industry template applied for industrials industry; diagnostic proposal emitted.
  - **capital_discipline**: findings 6, actionable 0, max severity none/immaterial; representative CAP_DEBT_BUYBACK: Buybacks not primarily debt-funded.
  - **management_and_governance**: findings 8, actionable 0, max severity none/unknown; representative GOV_BOARD_INDEPENDENCE: Board-independence data unavailable.
- Most severe individual findings:
  **BUS_INDUSTRY_TEMPLATE** [informational/low]: No industry template applied for industrials industry; diagnostic proposal emitted. (confidence low; materiality unknown)
  **ACC_ACCRUALS** [clear/none]: Cash-flow accrual ratio (NI-CFO)/TA = -0.031 (max 0.100). (confidence medium; materiality immaterial)
  **ACC_AUDITOR_CHANGE** [unknown/none]: Auditor history unavailable. (confidence medium; materiality unknown)
  **ACC_CASH_CONVERSION** [clear/none]: Operating cash flow / net income = 1.30 (min 0.85). (confidence medium; materiality immaterial)
  **ACC_CASH_CYCLE** [unknown/none]: DSO/DIO/DPO unavailable. (confidence medium; materiality unknown)
  **ACC_FCF_CONVERSION** [clear/none]: Free-cash-flow conversion (FCF/NI) = 0.77. (confidence medium; materiality immaterial)
- Third-quarter 2026 freight revenue rose 15%, but the increase included higher fuel surcharges as well as 6% volume growth and core pricing gains; unfavorable mix was a partial offset. _(evidence: RES_SEC_UNP_10Q_2026-10-22_0_9bbe625f)_
- Third-quarter fuel expense rose from $616 million to $1,040 million year over year. Fuel surcharges typically lag price changes by about two months, and recovery is not assured. _(evidence: RES_SEC_UNP_10Q_2026-10-22_0_1d2c8c20, RES_SEC_UNP_10K_2026-02-06_1_8c594a48, RES_SEC_UNP_10K_2026-02-06_2_bed3c191)_
- In 2025, Mexico-related freight revenue was $2.9 billion; automotive shipments declined amid tariff uncertainty and softer consumer demand. _(evidence: RES_SEC_UNP_10K_2026-02-06_2_2b25e4c8)_
- Union Pacific identifies dependence on two domestic locomotive suppliers as a potential source of higher costs and reduced equipment availability. _(evidence: RES_SEC_UNP_10K_2026-02-06_1_4c08c36d)_
- Supplementary legacy heuristic diagnostics (non-authoritative; superseded by 7.2E where both apply): cash_conversion=clear; leverage=flagged; capex_intensity=clear; evidence_keyword:risk_factor=flagged (+4 more)

## Confidence, uncertainty and evidence coverage
- Overall confidence: **medium** (52.2/100).
- financial_data_quality: medium (53.0/100) — valuation uses TTM income with annual cash-flow ratios; 3 unresolved claim/bridge items bounded/assumed; ADS ratio estimate low confidence; 10 subsequent filings captured
- model_uncertainty: medium (50.5/100) — terminal value 76% of EV; 4 high-severity adversarial challenges; adversarial verdict: insufficient_evidence; inadequate peer sample
- company_business_risk: medium (53.6/100) — business risk capped at 54 because only 29% of risk categories were assessed
- Dominant uncertainty inputs: input=wacc_plus_1pp; value_change_per_share=-30.75; input=terminal_growth_plus_50bp; value_change_per_share=9.5860; input=revenue_growth_plus_1pp; value_change_per_share=9.2127; input=ebit_margin_plus_1pp; value_change_per_share=5.4298; input=capex_minus_1pct_revenue; value_change_per_share=1.9060
- Attractiveness note: Valuation upside/downside vs price is reported separately and is not the same as confidence, business risk or data quality.
- Uncertainty interval note: Valuation range combines scenarios, method outputs, claim-bound adjustments and explicit AI/economic challenges; intervals widen rather than average incompatible theses.
- Evidence coverage: 110 records; kinds earnings_release_excerpt=1; filing_excerpt=26; filing_fact=37; fred_series=4; market_profile_observation=1; peer_financial_metric=3; sec_company_fact=17; sec_company_fact_history=2; unique source URLs 12; sources/providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived) (+2 more).

## Research capability and eligibility statuses
- research_available: **True**
- financially_reconciled: **True**
- valuation_available: **True**
- conditional_valuation: **True**
- eligible_for_portfolio_risk_analysis: **True**
- eligible_for_valuation_driven_allocation: **False**
- manual_review_required: **True**
- Flags: redflag_coverage_insufficient; conditional_claim_bridge; adversarial_high_challenges:4; inadequate_peer_sample
- Basis: required_actuals_present=True; interim_available=True; interim_source=SEC companyfacts 10-Q bridge; interim_gap_with_newer_filing=False; annual_reconciliation_warnings=0; adequate_peer_basket=False; model_uncertainty=medium; financial_data_quality=medium

## Conditions that would invalidate the thesis
- A supplied growth forecast proves dependent on carload, pricing or market-share gains unsupported by capacity and demand evidence.
- Sustained margin improvement requires cost reductions that do not materialize under the forecast volume and mix.
- Required capital spending or working-capital investment materially exceeds the forecast, reducing cash generation.
- Assumption uncertainty requiring reset if evidence contradicts (revenue_growth_and_ebit_margin): obtain evidence
- Assumption uncertainty requiring reset if evidence contradicts (free_cash_flow): widen range
- Assumption uncertainty requiring reset if evidence contradicts (valuation_claims): obtain evidence
- Discovery of material unrecorded claims (short_term_investments; minority_interest; preferred_stock) above bounded assumptions would lower equity value.

## Information still worth acquiring
- Remaining research questions: 5 (decision blockers first):
  - Quantify material economic dependencies and their transmission to statements and valuation.; reason: deferred_no_route; suggested next source/route: dependency_acquisition; decision_blocker=True; stage dependencies; evidence: RES_SEC_UNP_10Q_2026-10-22_0_1d2c8c20, RES_SEC_UNP_10K_2026-02-06_2_bad36e86.
  - Acquire forward quantitative management guidance and reconcile it with the forecast.; reason: known_disclosure_limitation; suggested next source/route: sec_earnings_release: SEC 8-K Item 2.02 / 6-K exhibit acquisition (acquire_guidance_evidence); decision_blocker=True; stage guidance; evidence: EARN_0000100885-26-000154.
  - Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP.; reason: known_disclosure_limitation; suggested next source/route: segment_extraction: re-run segment/geography extraction over refreshed SEC evidence; decision_blocker=True; stage segments; evidence: none.
  - Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.; reason: action_cap; suggested next source/route: news_verification: verify discovery leads via accessible primary evidence; decision_blocker=False; stage news; evidence: none.
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.; reason: attempt_failed; suggested next source/route: operating_driver_extraction: re-run extraction over refreshed evidence/KPI observations; decision_blocker=False; stage operating_drivers; evidence: RES_SEC_UNP_10K_2026-02-06_2_bad36e86, RES_SEC_UNP_10Q_2026-10-22_0_1d2c8c20, RES_SEC_UNP_10K_2026-02-06_0_47f81a4a.
- Unresolved material decision blockers: Quantify material economic dependencies and their transmission to statements and valuation.; Acquire forward quantitative management guidance and reconcile it with the forecast.; Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP..
- Material agenda: Quantify material economic dependencies and their transmission to statements and valuation. (attempted 1); Acquire and assess tariff, export-control, sanctions and regulatory exposure by jurisdiction. (attempted 0); Acquire forward quantitative management guidance and reconcile it with the forecast. (attempted 1); Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets. (attempted 0).
- Attempted acquisitions: 4 recorded; latest shown:
  - Acquire forward quantitative management guidance and reconcile it with the forecast.: route guidance_evidence_search, outcome evidence_acquired, new evidence 1.
  - Quantify material economic dependencies and their transmission to statements and valuation.: route dependency_acquisition, outcome failed, new evidence 0, refusal dependency acquisition deferred: no additional AI rounds; remaining budget {'remaining_actions': 3, 'remaining_http_requests': 4, 'remaining….
  - Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP.: route segment_evidence_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
  - Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.: route operating_driver_search, outcome failed, new evidence 0, refusal zero_usable_evidence_yield.
- Research-loop stopping reasons: known_disclosure_limitation; action_cap.
- Research budget used: actions=4, http_requests=8, document_bytes=475, cost_eur=0.0; reported overrun: http_requests=0; document_bytes=0; cost_eur=0.00.
- Research-loop policy caps: objectives=decision_blockers; peers; news; max_actions=4; max_http_requests=12; max_document_bytes=32000000; max_ai_cost_eur=0.7500; max_actions_per_gap=1.

## Evidence, provenance, interventions and limitations
- Evidence register: 110 records; kinds earnings_release_excerpt=1; filing_excerpt=26; filing_fact=37; fred_series=4; market_profile_observation=1; peer_financial_metric=3; sec_company_fact=17; sec_company_fact_history=2; shared_condition=18; shared_condition_event=1; unique source URLs 12; providers FMP; FRED; Milestone 3 shared conditions; SEC EDGAR; SEC EDGAR companyfacts; SEC EDGAR companyfacts (derived); SEC EDGAR inline XBRL; SEC companyfacts + FMP profile.
- Source URLs sample: fixtures/real/conditions; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DCOILBRENTEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=20…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DEXUSEU&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DGS10&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-12-2…; https://api.stlouisfed.org/fred/series/observations?api_key=REDACTED&file_type=json&series_id=DTWEXBGS&limit=4000&sort_order=asc&observation_start=2020-01-01&observation_end=2026-1…; https://data.sec.gov/api/xbrl/companyfacts/CIK0000100885.json; https://data.sec.gov/submissions/CIK0000100885.json; https://query1.finance.yahoo.com/v8/finance/chart/UNP?period1=1795996799&period2=1797811199&interval=1d&events=div%2Csplit (+4 more)
- Interventions/fallbacks: market_cap_fallback: provider profile market cap unavailable; computed from listing price and SEC shares/ADS ratio; horizon_from_business_economics:5y (independent of research depth); inline_xbrl_geography_unreconciled:not_used_for_exposure_shares; beta_estimation:reliability-weighted beta: 85% raw beta 0.8499 + 15% peer_median_5y 1.1520; company beta reliability=high, correlation=0.578861972686828, observations=59; inline_xbrl_evidence:37 records; segmentation_deconsolidated:multi_business_without_sourced_segment_revenue; adversarial_high_severity_challenges:4
- Limitations:
  - valuation_anchor_uses_ttm_income; cash-flow metrics carry explicit periods in metric_periods; annual-not-bridged:['capex']
  - newer_earnings_release_postdates_numeric_anchor:2026-10-22
  - earnings_release_not_incorporated_disclose_only:periodicity_ambiguous
  - Country risk premium exposure uses domicile as a single-country fallback unless stated otherwise; production revenue/asset geography mapping is not yet automated.
  - AI forecast assumptions are structurally and economically validated but remain analyst-reviewable estimates; adversarial challenges and stability dispersion widen uncertainty rather than guarantee correctness.
  - Generic pipeline currently supports operating companies with positive historical operating income; bank/REIT/insurer/negative-margin turnarounds are explicitly refused pending specialized assumption acquisition.
  - External analyst targets are consensus context only and are not used to change internal assumptions.
- Cache: warm_or_prepopulated (pre-existing 170, created files 170); HTTP totals requests=238; external_calls=86; retries=2; cache_hits=154; fresh_cache_hits=153; stale_cache_hits=0; AI usage calls=13; input_tokens=35688; output_tokens=10786; estimated_cost_usd=0.0147; estimated_cost_eur=0.0137.


## Run errors
None
