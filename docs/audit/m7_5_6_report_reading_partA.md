# Milestone 7.5.6 WP15 — Report reading, batch A (KO, MCD, MELI)

Scope: `.cache/reports/portfolio/7_5_6/company_reports/{KO,MCD,MELI}.md`
(as-of 2026-12-26T19:20Z; prices retrieved after cutoff). Research JSON spot-checked
only for claims/governance/segments/guidance fields. No code/cached JSON modified.

## KO — Coca-Cola Co

1. **Business:** nonalcoholic beverages; concentrates/syrups, finished drinks.
2. **Revenue model:** concentrate/syrup sales; volume/price-mix/FX/M&A decomposition.
3. **Segments/geographies:** NA/EMEA/LatAm/APAC/Bottling; US 39.9%, rest undisclosed.
4. **Primary disclosures:** 10-K/10-Q cited; structured evidence mostly “none”.
5. **Financials:** TTM $51,054m/$15,337m/$14,629m/$16,227m (revenue/operating/net/OCF); debt $45,436m.
6. **KPIs/trends:** Q3-26 revenue $13,380m +7%; drivers partial, 0% coverage, no pair.
7. **Guidance:** FY26 concentrate volume slightly below unit-case growth.
8. **Delivered:** Q3 operating $4,465m (~33.4%); NA $5,384m (40.2%).
9. **Guidance→forecast?** No—0 agree, capex incomparable; 25/29 unevaluated.
10. **Leadership/ownership:** insufficient—undisclosed; board/pay/insider unknown.
11. **Management/governance:** medium (2/4, 50%); auditor/board/pay unknown.
12. **Risks/RPT:** conversion 0.57; dividend/FCF 324%; IRS unquantified; RPT undisclosed.
13. **Dependencies/competitors:** bottler ~10% unactivated; USD quantified; Brent/yield blocked; peers refused.
14. **Forecast:** growth 3.1%→1.7%, margin 26.7%→24.8%, capex ~4.2%, tax 18%.
15. **Valuation vs price:** $60.49 vs $94.07 (–35.7%); range $44.13–97.76; WACC 6.3%.
16. **Return/reliability:** –36%; medium confidence, terminal 84.5% limits reliability.
17. **View/thesis:** overpriced staples cash-flow; changes on drivers/conversion/IRS.

## MCD — McDonald's Corp

1. **Business:** restaurant/franchise; owns/leases sites, licenses restaurants.
2. **Revenue model:** franchised ~62% (9M-26); company-operated $7,322m.
3. **Segments/geographies:** consolidated; structured geography unknown—insufficient.
4. **Primary disclosures:** 10-K/10-Q cited; structured segment/geography refused.
5. **Financials:** TTM $27,782m/$13,043m/$8,995m/$10,951m; debt $40,771m, equity –$1,791m.
6. **KPIs/trends:** 9M-26 revenue $20,773m (+4.5%), operating +7.0%; drivers refused, no pair.
7. **Guidance:** 2026 margin mid-high-40s%, tax 21–23%, FCF conversion low-mid-80s%.
8. **Delivered:** Q3 franchised +3%, operated –3%; $245m other income unexplained.
9. **Guidance→forecast?** No—25% hits (1/4); 0 agree/1 differ/4 incomparable.
10. **Leadership/ownership:** insufficient—undisclosed; board 92% independent only.
11. **Management/governance:** low (1/4); auditor/turnover/insider unknown.
12. **Risks/RPT:** dividend/FCF 139%; negative equity; recurrence unknown; RPT undisclosed.
13. **Dependencies/competitors:** demand unactivated; USD/yield blocked; peers 0 candidates.
14. **Forecast:** growth 10.0%→5.4%, margin ~45.8%, capex 12%→10.5%—vs CAGR 3.7%.
15. **Valuation vs price:** $284.83 vs $287.03 (–0.8%); range $199.13–464.41; WACC 7.2%.
16. **Return/reliability:** ~0%; medium confidence, terminal 85.6%—low reliability.
17. **View/thesis:** unsupported acceleration priced in; changes on drivers/asset reconciliation.

## MELI — MercadoLibre Inc

1. **Business:** commerce/fintech-credit, shipping, ads, subscriptions.
2. **Revenue model:** marketplace/shipping fees plus financial income; losses provisioned at origination.
3. **Segments/geographies:** structured unknown—insufficient; Brazil 54.8%, Argentina contribution 41.6% (text).
4. **Primary disclosures:** 10-K/10-Q cited; structured-vs-filing mismatch unresolved.
5. **Financials:** structured TTM $26,762m/$2,859m/$1,890m/$13,896m—contradicted, see synthesis.
6. **KPIs/trends:** 9M-26 $29,764m (+47.8%), operating –14.8% to $1,970m, margin 6.6%.
7. **Guidance:** none supplied; 6 commitments, 0 evaluated.
8. **Delivered:** surge with compression 11.5%→6.6%; provisions $3,862m; reclassification +$99m (Q1-24).
9. **Guidance→forecast?** No—withheld, 0 comparisons; “cannot anchor”.
10. **Leadership/ownership:** insufficient—undisclosed; board 100% independent.
11. **Management/governance:** unknown (<3 evaluated); auditor clear, pay/insider unknown.
12. **Risks/RPT:** receivables +44.7% vs revenue +34.3%; provisions rising; RPT undisclosed.
13. **Dependencies/competitors:** demand unactivated; Brent/ARS blocked; peers 0 pass.
14. **Forecast:** growth 37.3%→6.9%, margin 9.8%→12.6%, capex 5.5%→4.5%, tax 28–30%.
15. **Valuation vs price:** withheld (unbounded minority); diagnostic $1,027.47 vs $1,529.80.
16. **Return/reliability:** none publishable; confidence refused, quality 24/100.
17. **View/thesis:** growth with deteriorating credit/margin; changes on reconciliation/claim bound.

## Cross-company synthesis

### Report-vs-data inconsistencies (JSON spot-checks)

- **Guidance provenance:** All three claim growth/margin forecasts are “sourced from validated forward guidance”, yet JSON has `guidance_used_independent_forecast=False`, basis `historical_revenue_trend`, 0 candidates. Report tables confirm: KO 0 agree/1 incomparable, MCD 0/1 differ/4 incomparable, MELI 0 comparisons. Provenance text is unsupported boilerplate.
- **Claim-bridge wording:** One-line bridges (“resolved/no unresolved”, single-point range, $0 upper bound) contradict statuses: KO `other_claims=unavailable_assumed_zero`; MCD `operating_lease_liabilities=missing_unresolved` + assumed-zero items; MELI conditional with unbounded `minority_interest`. MELI header correctly withholds, but its $1,027.47–$1,027.47 bridge reads as resolved if skimmed.
- **Data held but not reported:** JSON governance has CEO pay (KO $61.6m, MCD $16.0m, MELI $78.3m), KO’s Feb-2026 Braun/Quincey succession, KO pledging/litigation detail and MELI auditor EY — report governance sections call pay/insider “unknown” and name nobody. JSON segment XBRL exists (MCD US/International; MELI Commerce/Services at $28,893m consolidated) yet reports say “unavailable/not used”. Peer handling is likewise incoherent: KO “pass” includes $0–13m-revenue peers yet valuation refused; MELI peers say beta-eligible while excluded for insufficient similarity, with blended peer beta still used; MCD has 0 candidates.

### Stale/contradictory figures, misclassification, misleading wording

- **MELI revenue:** structured 2025 $20,335m/TTM $26,762m vs filing $28,893m (2025) and $29,764m for 9M-2026 alone — TTM below a 9-month total cannot be same-definition; report leaves basis unknown.
- **Scale/margin errors:** KO capex drivers 0.0001–0.0021 ($m) beside $2,112m and EMEA margin “100% validated”; MCD/KO/MELI all show operating margin “n/a” in financial position while citing margins elsewhere, with repeated refused contradictions (MCD [44.3%,45.7%], [45.3%–47.6%]). All list 2026-12-31 “price” drivers after the as-of date. Common undisclosed-until-end limitation: TTM income mixed with annual cash-flow ratios.
- **Classification:** KO tags “luxury; mining”; MELI e-commerce/fintech becomes `industrial_equipment`, then a refused `media_streaming` bridge demanding missing “content” tables; MCD’s franchised/operated duality is collapsed to consolidated. KO SOTP uses placeholder multiples with evidence “none”.
- **Guidance misparse (MCD):** FY27 capex guidance shown as $300–500m level vs model $3,666m, when text correctly states a sequential *increase* of $300–500m — creating a spurious unresolved “differ”.
- **Boilerplate counter-theses:** KO/MELI “no material challenge justified” contradicts KO’s serious cash-conversion/dividend/litigation flags and MELI’s refused valuation. Narrow scenario ranges (KO $59.79–65.16; MCD $219–295) flatter precision vs sensitivity ranges (KO $44–98; MCD $199–464).

### Missing/unsupported sections and overall quality

Leadership names, ownership/voting and related-party transactions are absent from all three report texts (JSON voting/RPT fields are empty/None); structured geography is refused for MCD/MELI despite textual splits. Operating drivers have 0%/n/a coverage and no volume×price pair in any report, dependencies are mostly qualitative/blocked with repeated duplicate edges and $0 scenario contributions — yet KO/MCD valuations publish. Red-flag coverage is partial (KO 42.9%, MCD 37.1%, MELI 42.9%); all require manual review and none is allocation-eligible.

Financial quality: **KO** reconciles SEC/FMP annually but cash conversion (0.57×), FCF cover and IRS/litigation overhangs are the weakest earnings-quality signals. **MCD** converts cash well (1.23×) but pairs negative equity and 139% dividend/FCF with low guidance credibility and a forecast acceleration its own counter-thesis calls unsupported. **MELI** “clear” 6.07× OCF/NI is not meaningful for a fintech balance sheet without customer-funds analysis; rising provisions/receivables and margin halving dominate, and refusal is the defensible output. Priority fix: derive provenance, claim-bridge and classification wording from reconciled JSON fields, and surface leadership/RPT/segment data already held.
