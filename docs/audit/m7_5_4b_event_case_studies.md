# Event case studies (7.5.4B)

Live bounded public acquisition plus cached replay for Adobe, ASML, Delta Air Lines and Netflix. No paid AI calls were made; raw evidence, source quality, verification limits and event mechanisms are recorded in the JSON artifact `m7_5_4b_event_case_studies.json` and per-company case-study artifacts.

## Acquisition and evidence quality

| Ticker | Provider statuses | Unique items | Primary excerpts attempted | Excerpt successes |
| --- | --- | --- | --- | --- |
| ASML | {'google_news_rss': 'operational', 'federal_register': 'operational', 'sec_edgar': 'operational', 'finnhub': 'operational'} | 216 | 3 | 3 |
| DAL | {'google_news_rss': 'operational', 'federal_register': 'operational', 'sec_edgar': 'operational', 'finnhub': 'operational', 'fred': 'operational'} | 180 | 5 | 5 |
| ADBE | {'google_news_rss': 'operational', 'sec_edgar': 'operational', 'finnhub': 'operational', 'federal_register': 'insufficient_coverage'} | 260 | 1 | 1 |
| NFLX | {'google_news_rss': 'operational', 'sec_edgar': 'operational', 'finnhub': 'operational', 'federal_register': 'insufficient_coverage'} | 261 | 1 | 1 |

## Selected material events

### ASML
- Company context: industry=Semiconductors; segments=[]; products=[]; geography=[].
- Profile limitation: frozen evidence lacks structured product/segment/geography fields; product-level applicability stays unresolved.
- [announced] regulatory_change: ASML HOLDING NV 6-K filed 2026-10-14 — primary document excerpt — relevance=material, verification=verified_primary, independent sources=1, duration median=18.0 months (unweighted_scenario_paths).
  - Raw excerpt (sec_edgar): 6-K 1 form6-kquarterlyfilings.htm 6-K Document SECURITIES AND EXCHANGE COMMISSION Washington, D.C. 20549 ______________________ FORM 6-K REPORT OF FOREIGN PRIVATE ISSUER PURSUANT TO RULE 13a-16 OR 15d-16 OF THE SECURITIES EXCHANGE ACT OF 19
  - Geopolitical applicability: unresolved_applicability — .
- [enacted] export_control: Implementation of Certain Controls on Critical Quantum and Semiconductor Technologies — relevance=material, verification=verified_primary, independent sources=1, duration median=18.0 months (unweighted_scenario_paths).
  - Raw excerpt (federal_register): Federal Register, Volume 91 Issue 239 (Tuesday, December 15, 2026) [Federal Register Volume 91, Number 239 (Tuesday, December 15, 2026)] [Rules and Regulations] [Pages 82664-82675] From the Federal Register Online via the Government Publish
  - Geopolitical applicability: unresolved_applicability — .
- [announced] tariff: Procedures To Apply for Company-Specific Onshoring Agreements To Obtain Tariff Adjustments for Polysilicon and Polysilicon Derivatives Under Proclamation 11052 — relevance=material, verification=verified_primary, independent sources=1, duration median=18.0 months (unweighted_scenario_paths).
  - Raw excerpt (federal_register): This notice announces the procedures for companies that manufacture Polysilicon and Polysilicon Derivatives to apply for company-specific agreements with the Department of Commerce (Commerce) to onshore manufacturing of such products in the
  - Geopolitical applicability: unresolved_applicability — .
- [announced] unclassified: ASML vs SK Hynix: which holds up better amid sector volatility — relevance=material, verification=unknown, independent sources=0, duration median=18.0 months (unweighted_scenario_paths).
  - Geopolitical applicability: unresolved_applicability — .
- Beneficiary candidate: ALTERNATIVE_EQUIPMENT_SUPPLIER status=unverified_capture_capability.

### DAL
- Company context: industry=Scheduled air transportation; segments=[]; products=[]; geography=[].
- Profile limitation: frozen evidence lacks structured product/segment/geography fields; product-level applicability stays unresolved.
- [announced] earnings_revision: DELTA AIR LINES, INC. 8-K filed 2026-10-09 — primary document excerpt — relevance=material, verification=verified_primary, independent sources=1, duration median=6.0 months (unweighted_scenario_paths).
  - Raw excerpt (sec_edgar): dal-20261009 0000027904 false 0000027904 2026-10-09 2026-10-09 UNITED STATES SECURITIES AND EXCHANGE COMMISSION Washington, D.C. 20549 FORM 8-K CURRENT REPORT Pursuant to Section 13 or 15(d) of the Securities Exchange Act of 1934 Date of Re
  - Geopolitical applicability: unresolved_applicability — .
- [announced] corporate_agreement: DELTA AIR LINES, INC. 8-K filed 2026-11-06 — primary document excerpt — relevance=material, verification=verified_primary, independent sources=1, duration median=18.0 months (unweighted_scenario_paths).
  - Raw excerpt (sec_edgar): 8-K false 0000027904 0000027904 2026-11-06 2026-11-06 &#160; &#160; UNITED STATES SECURITIES AND EXCHANGE COMMISSION Washington, D.C. 20549 &#160; &#160; FORM 8-K &#160; &#160; CURRENT REPORT Pursuant to Section 13 OR 15(d) of the Securitie
  - Geopolitical applicability: unresolved_applicability — .
- [announced] supply_disruption: Reexport Retransfer Exemption and General Licenses — relevance=material, verification=verified_primary, independent sources=1, duration median=18.0 months (unweighted_scenario_paths).
  - Raw excerpt (federal_register): This rule implements changes to the International Traffic in Arms Regulations (ITAR) in support of the President's Executive Order 14268 of April 9, 2025, "Reforming Foreign Defense Sales to Improve Speed and Accountability", and Executive 
  - Geopolitical applicability: unresolved_applicability — .
- [effective] commodity_supply_or_demand_change: Brent crude oil (DCOILBRENTEU) observed value 93.05 on 2026-12-22 (vintage 2026-12-26) — relevance=material, verification=verified_primary, independent sources=1, duration median=18.0 months (unweighted_scenario_paths).
  - Raw excerpt (fred): Statistical observation for DCOILBRENTEU: value 93.05 on 2026-12-22; vintage 2026-12-26 to 2026-12-26.
  - Geopolitical applicability: unresolved_applicability — .
- Beneficiary candidate: ILLUSTRATIVE_LOW_COST_PRODUCER status=unverified_capture_capability.

### ADBE
- Company context: industry=Services-Prepackaged Software; segments=[]; products=[]; geography=[].
- Profile limitation: frozen evidence lacks structured product/segment/geography fields; product-level applicability stays unresolved.
- [announced] earnings_revision: ADOBE INC. 8-K filed 2026-12-09 — primary document excerpt — relevance=material, verification=verified_primary, independent sources=1, duration median=6.0 months (unweighted_scenario_paths).
  - Raw excerpt (sec_edgar): adbe-20261209 0000796343 false 0000796343 2026-12-09 2026-12-09 UNITED STATES SECURITIES AND EXCHANGE COMMISSION Washington, D.C. 20549 _________________________ FORM 8-K CURRENT REPORT Pursuant to Section 13 or 15(d) of the Securities Exch
  - Geopolitical applicability: unresolved_applicability — .
- [announced] unclassified: Rep. Gilbert Ray Cisneros Trims Adobe Holdings Again, Selling Up To $50,000 — relevance=material, verification=unknown, independent sources=0, duration median=18.0 months (unweighted_scenario_paths).
  - Geopolitical applicability: unresolved_applicability — .
- [announced] fiscal_policy: Adobe Inc. Q4 2026 Earnings Call: Live Updates of $ADBE Earnings, Stock Forecast — relevance=material, verification=unknown, independent sources=0, duration median=18.0 months (unweighted_scenario_paths).
  - Geopolitical applicability: unresolved_applicability — .
- [announced] unclassified: Adobe’s (ADBE) Q4 Print Makes it Hard to Justify a Bullish Stance — relevance=material, verification=unknown, independent sources=0, duration median=18.0 months (unweighted_scenario_paths).
  - Geopolitical applicability: unresolved_applicability — .

### NFLX
- Company context: industry=Services-Video Tape Rental; segments=[]; products=[]; geography=[].
- Profile limitation: frozen evidence lacks structured product/segment/geography fields; product-level applicability stays unresolved.
- [announced] earnings_revision: NETFLIX INC 8-K filed 2026-10-20 — primary document excerpt — relevance=material, verification=verified_primary, independent sources=1, duration median=6.0 months (unweighted_scenario_paths).
  - Raw excerpt (sec_edgar): nflx-20261020 NETFLIX INC 0001065280 false 0001065280 2026-10-20 2026-10-20 UNITED STATES SECURITIES AND EXCHANGE COMMISSION Washington, D.C. 20549 __________________________________ FORM 8-K __________________________________ CURRENT REPOR
  - Geopolitical applicability: unresolved_applicability — .
- [rumored] unclassified: Netflix set for biggest live sports push with World Cup rights deal — relevance=material, verification=unknown, independent sources=0, duration median=9.0 months (unweighted_scenario_paths).
  - Geopolitical applicability: unresolved_applicability — .
- [announced] unclassified: NETFLIX INC 10-Q filed 2026-10-21 — relevance=material, verification=unknown, independent sources=0, duration median=18.0 months (unweighted_scenario_paths).
  - Geopolitical applicability: unresolved_applicability — .
- [announced] unclassified: Netflix Wins Rights to FIFA Men's World Cup, Outbidding Fox — relevance=material, verification=unknown, independent sources=0, duration median=18.0 months (unweighted_scenario_paths).
  - Geopolitical applicability: unresolved_applicability — .

## Sector and geopolitical observations

- ASML: the live Federal Register rule text (`2026-25447`) confirms a BIS worldwide licensing requirement on certain critical quantum and semiconductor commodities/software/technologies (published final rule). Product-level applicability to ASML remains explicitly unresolved because the frozen profile lacks structured product/geography fields; geography alone is never treated as a legal conclusion.
- Netherlands/EU angle: EU/ECB feeds and official Netherlands-specific primary routes are tracked in the source catalog; entitlement/coverage limitations are recorded rather than assumed complete.
- DAL: FRED/ALFRED Brent crude observation and Federal Reserve FOMC statement provide observed macro inputs; airline fuel exposure is adverse while a low-cost producer could benefit only with evidence of marginal cost and capacity. The illustrative portfolio briefing keeps these opposing exposures separate and unconfirmed.
- ADBE/NFLX: live acquisition is dominated by discovery-only provider/Google News metadata and SEC filing metadata; material titles are surfaced as leads/questions, not quantitative impacts. No material quantitative claim is asserted from discovery-only evidence.

## AI usage decision

No paid AI call was executed. The acceptance questions for this milestone are addressed by deterministic extraction, verification, duration, transmission, beneficiary and thesis plumbing over live-acquired public evidence. Recorded evidence is sufficient; generating new AI event narratives would add cost without resolving an uncertainty offline evidence cannot answer.
