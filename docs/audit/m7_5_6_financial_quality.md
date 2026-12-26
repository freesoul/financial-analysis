# Milestone 7.5.6 — Financial quality, report reading and independent verification

This document records the financial-quality evaluation of the actual generated company research
reports (WP15) and the independent numerical reconstruction of selected results (WP16). It
contains public issuer information and aggregate sanitized metrics only; private portfolio data
remains in the gitignored reports. Claim recovery/revaluation, expected-return/distribution
mechanics and adversarial-validation repairs are documented in
`m7_5_6_claims_and_returns.md` and `m7_5_6_adversarial_validation.md`.

## WP15 — Reading the generated company reports

Eleven statements-only issuers were converted to full research documents and their actual
generated reports (in `.cache/reports/portfolio/7_5_6/company_reports/`) were read end-to-end
against the underlying research JSON for report-vs-data consistency. Each company's report was
assessed against the 17 financial-quality questions below: what the company does; how it makes
money; segments and geographies; primary-document disclosures; financial statements; operating
KPIs and trends; management guidance and commitments; delivered results; whether guidance
improves forecast quality; leadership/ownership; management and governance quality; risks,
red flags and related-party issues; customer/supplier/competitor/dependency evidence; forecast
assumptions and rationale; independent valuation versus market price; expected return and
reliability; what would change the view, and the resulting investment thesis and counter-thesis.
MC (Moelis) failed before producing a report because cached statements lacked revenue and
operating income; no report was invented for it.

### Batch A — Coca-Cola (KO), McDonald's (MCD), MercadoLibre (MELI)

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


### Batch B — NOV Inc (NOV), TSMC (TSM), Agnico Eagle Mines (AEM)

# Milestone 7.5.6 WP15 — Report reading, Part B (NOV, TSM, AEM)

**Scope/method.** Read in full the generated reports
`.cache/reports/portfolio/7_5_6/company_reports/{NOV,TSM,AEM}.md` (as-of
2026-12-26T19:20:00Z). Research JSON was consulted only for targeted
report-vs-data spot-checks (FX/share bridges, actuals, red-flag inputs).
No code or cached JSON was modified. Per instruction, answers 1–17 are
kept terse (≈90–140-word target per company, figures/citations included);
fuller defect analysis is consolidated in the cross-company synthesis.
All three valuations are **withheld/diagnostic-only and ineligible for
valuation-driven allocation** — diagnostic values below are not
investment conclusions. Section tags (§) refer to report headings.

## NOV Inc. (NOV) — price $17.81

1. Oil/gas equipment manufacturer; `commodity_producer` (0.60) (§Business).
2. Equipment, parts, repairs, services, rentals, subscriptions (§Business).
3. 2025 Equipment $4,873m; Products/Services $3,871m; US34.3%/Norway10.4%/Brazil10.2%; consolidated, no SOTP.
4. 10-K 2026-02-12/10-Q 2026-10-28 cited; segment profit $493m/$277m vs $494m consolidated.
5. TTM revenue $8,689m, operating income $474m, CFO $605m, debt $1,718m; margin “n/a” (§Stmt).
6. Backlog $4,080m; book-to-bill 74% Q2-2026; drivers mostly partial/refused/contradictory.
7. ≥50% excess-FCF return; 39 commitments; credibility withheld (0/1).
8. 2025 revenue $8,744m, operating profit $494m vs $876m; incl. $70m impairments.
9. No—margin guidance asserted without horizon/evidence; comparisons incomparable.
10. One unexpected CEO/CFO departure; ownership missing.
11. Quality unknown (<3 like-for-like); board/auditor/insider unknown.
12. Margin −4.2% warning, closures, tariff distortion; related-party missing.
13. Brent→revenue unvalidated (no customer history); peers pass, valuation refused.
14. Growth −1.3%→−0.7%; margin 6.6%→7.5%; tax 35%→28% vs 60.63%/28.3% conflict.
15. Diagnostic $8.56 vs $17.81 withheld; implied margin 12.5–13.4%/WACC 5.8%.
16. No publishable return; “high” confidence vs ROIC refusal, 39.5% coverage.
17. Thesis backlog/returns; counter margin-on-falling-revenue. Needs tax/share/margin bridge.

## Taiwan Semiconductor Manufacturing (TSM) — price $348.11

1. Semiconductor foundry; mislabelled `consumer_staples` (0.60) (§Business).
2. Foundry, packaging/testing, mask-making, design, royalties; HPC58%/smartphones29% (2025).
3. Consolidated single-business; platform mix only; geography unknown/refused.
4. 20-F 2026-04-16, Q3-2026 earnings cited; no segment split asserted.
5. USDm revenue $114,938m, operating $58,422m, net $51,225m; CFO/capex/equity “n/a”; TWDm facts ~33× (§Stmt).
6. Q3-2026 revenue $46.72bn (+41.2%), margin 58.7%; KPI drivers near-absent/contradictory-refused.
7. Q4 revenue $52.3–54.3bn, margin 56.5–58.5%, FY growth ~44%; 0/6 evaluated.
8. HPC +48% (2025), ~78% of revenue increase; Q3 margin +8.1pp YoY/−1.6pp QoQ.
9. Partly: model 43.5% vs guidance 44% “differ”; credibility withheld.
10. Leadership/ownership/governance coverage unavailable; ownership missing.
11. Quality unknown (0 evaluated); board/compensation/turnover/insider unknown.
12. Diversion-cooperation (no violation established) yet severe litigation flag; related-party missing.
13. Demand→revenue quantified; FX/utilisation refused; peers all ineligible.
14. Growth 43.5%→7.9%; margin 48.3%→45.8%; capex 34%→29% vs 45.9% median, unsubstantiated.
15. Diagnostic $157.50 vs $348.11 withheld (unbounded claims); reverse only WACC 7.3%.
16. No publishable return; confidence refused 42.2, coverage 18.4%.
17. Thesis HPC-growth/58.7% margin; counter currency/capex credibility. Needs TWD→USD/ADS reconciliation, claim bounds.

## Agnico Eagle Mines (AEM) — price $171.45

1. Gold miner (SIC1040); `commodity_producer` (0.60) (§Business).
2. Gold volume × realised price; stream breakdown unavailable.
3. Consolidated, insufficient evidence; segments only 2013 (stale); geography unknown/refused.
4. 2026 earnings used narratively; governance/dependency IDs predominantly 2013 20-F.
5. Revenue $11,908m, operating $6,704m (derived), net $4,462m, CFO $6,817m; margin “n/a” (§Stmt).
6. Q3 production 814,012oz, AISC $1,648/oz; 9M volume down/price up; drivers=capex only.
7. 2026 production 3.3–3.5moz/AISC $1,400–1,550, capex $2.6–2.8bn, >50% FCF return; +20–30% target.
8. Price-led EBITDA growth despite lower sales, higher labour/diesel/royalty costs.
9. No—production/tax incomparable; capex compares $3,379m model to $290–330m exploration-only guidance.
10. Leadership/ownership unavailable/missing; governance evidence 2013-vintage.
11. Quality unknown (0 evaluated); board/compensation/turnover/insider/auditor unknown.
12. Barnat/grade/cost pressure; receivables/dilution flags artefacts; related-party missing.
13. Gold→revenue sensitivity ≈$0.00/share, no scenario path; Brent larger; peers ineligible.
14. Growth 35.1%→6.8%; margin held 56.3%×7yrs vs 49.3% history; no price/volume bridge.
15. Diagnostic $267.86 vs $171.45 withheld; implied margin 36.4%/WACC 12.5%.
16. No publishable return; confidence refused, data quality 4/100, interim unavailable.
17. Thesis price-led cash/low debt; counter peak-margin compounding. Needs funded mine plan, claim bounds.

## Cross-company synthesis

### Inconsistencies and stale/contradictory figures

- **TSM scale/FX/ADS (most material).** §Stmt mixes a USD-converted baseline
  (revenue 114,938.3, i.e. USDm) under a “reporting currency TWD” label with
  no unit column; the underlying facts are NT$m (revenue 3,809,054,
  JSON spot-check), FX is USD/TWD 0.030175 (33.14 TWD per USD), and
  ADS ratio 5.0 is verified (25,932.5m ordinary shares → 5,186.5m ADS
  denominator). The report’s own counter-thesis warns a ~33-fold
  double-conversion risk if the TWDm profile label is applied again.
  Downstream, `ACC_FCF_CONVERSION`=0.02 divides USD-scale FCF
  (26,537.7) by TWDm net income (1,697,604) — a unit-mix artefact that
  also plausibly drives `CAP_DIVIDEND`=149%. §Stmt simultaneously shows
  CFO/capex/equity “n/a”, so neither flag is auditable from the report.
- **NOV period/scope mixing.** TTM bridge (revenue 8,689, operating
  income 474, CFO 605, NI 143) supersedes annual actuals (8,744 / 494 /
  1,251 / 145) while capex stays annual-not-bridged; cash conversion 8.63
  equals annual CFO÷NI, not TTM. Cash-tax rate is 60.63% in `actuals`
  but $106m÷$375m = 28.3% in annual reconciliation; forecast starts at
  35% unreconciled. Diluted denominator 375.0m (round, unreconciled)
  vs 360.4m shares outstanding / 360,803,354 issued; depreciation is
  $355m (annual), ~$368m (forecast rationale) — neither tied out.
  Tariff-refund benefit is “~$14m” (Energy Equipment, §Competitive) and
  “~$40m” (Q2 adjusted EBITDA, §RedFlags) with no scope reconciliation.
  Guidance records contain absurd scales (EPS “230–250 m USD”, revenue
  “175–190 m USD” vs actual $8,870m), indicating misparsed units.
- **AEM stale evidence + commodity refusal-in-effect.** Governance,
  segment and dependency evidence leans on the 2013 20-F (itself flagged
  “not evidence of current segment structure”); interim numeric
  statements are unavailable yet Q3-2026 narrative is load-bearing.
  The gold-price→revenue edge — the core mining driver — is
  `no_scenario_path_for_cause`, and its isolated sensitivity is
  ΔFCFF +0.93m / Δ$0.00 per share (vs Brent→expense −81.11m), i.e.
  quantified in name only. Capex guidance-vs-model “differ” compares
  total model capex $3,379m to exploration-only guidance $290–330m.
  §Stmt presents ADS ratio 1.0 (`fallback_one_no_market_cross_check`)
  while interventions warn `security_identity_unresolved_do_not_assume_ratio_one`.
  Operating income is derived (pretax+interest) and equals pretax income
  exactly ($6,703.9m), making the 33–35% cash-tax anchor circular.
- **All three:** §Stmt operating margin is “n/a” despite being computable
  from displayed figures (NOV 474/8,689; TSM 58,422/114,938; AEM
  6,704/11,908 — the last is the very 56.3% held flat in the forecast).

### Missing/unsupported sections and misclassification

- **Segments/geography:** no SOTP for any company. NOV has the only
  structured geography (assets undisclosed); TSM/AEM geography is
  refused/unknown. AEM’s 2013 Canada/Mexico/Finland lead is not converted.
- **Peers:** NOV — six similarity “pass” but peer valuation refused
  (<3 credible; EV metrics not acquired). TSM/AEM — zero eligible peers,
  six `insufficient_evidence` each on label-only signals (0% description
  overlap), including same-SIC miners/foundries; beta use still permitted.
- **Governance/ownership:** auditor, board independence, insider
  transactions and ownership are unknown/missing for all three;
  management quality is “unknown” for all three (NOV 1 evaluated
  commitment, TSM/AEM zero). NOV alone flags one CEO/CFO departure.
- **Classification:** TSM canonical archetype is `consumer_staples`
  (bridge: general/`other`) — wrong for a foundry. NOV is
  `commodity_producer` with tags including chemicals/electronics/software/
  transportation, and its “information still worth acquiring” invokes
  content/software/intangibles accounting — template leakage. AEM’s
  mining label is correct but gets the same generic bridge (“no
  industry-specific adjustment”) with no depletion/reserve treatment.
- **Red-flag artefacts:** TSM `GOV_LITIGATION` severe/unconfirmed rests on
  a cooperation excerpt the report says does not establish a violation;
  AEM `CAP_DILUTION` −104.1% is arithmetically impossible as a share-count
  decline and `ACC_RECEIVABLES` +146% is computed on an $18.7m base
  against $11.9bn revenue. External analyst consensus is absent for all
  three (FMP circuit-open/quota), correctly not fabricated.
- **Drivers/dependencies:** no volume×price pair reconciles to segment
  revenue for any company; the “quantify dependencies” research question
  remains an unresolved decision blocker (deferred, no route) for all
  three, with backward would-be sensitivities (NOV Brent, TSM customer
  demand −95,226 chip-cycle, AEM Brent) substituting for validated paths.

### Overall financial-quality assessment

Narrative business description is generally anchored in primary filings
(NOV 10-K/10-Q segment and backlog disclosure; TSM 20-F platform mix and
Q3-2026 guidance; AEM 2026 production/AISC guidance) and the reports are
commendably explicit about withholding every point estimate. However,
the numeric layer is not reliable in its current form: TSM unit-scale
mixing corrupts FCF/dividend flags and puts the baseline at 33× risk;
NOV mixes TTM/annual periods, scopes and share/tax denominators;
AEM combines 2013-vintage evidence, a near-zero gold sensitivity and
impossible dilution/receivables flags. Accruals/cash conversion look
clean only where computable (NOV, AEM) and are simply unknown for TSM.
Coverage is partial (39.5% / 18.4% / 31.4%). None of the three reports
supports a publishable intrinsic value, expected return, or
valuation-driven allocation; each requires the §Invalidation fixes
(currency/period reconciliation, driver and claim-bound evidence,
segment/geography extraction) before re-valuation.


### Batch C — Ferrari (RACE), VICI Properties (VICI), Realty Income (O)

# Milestone 7.5.6 WP15 — Report reading, Part C (RACE, VICI, O)

Scope: generated reports only — `.cache/reports/portfolio/7_5_6/company_reports/{RACE,VICI,O}.md`,
read in sections. As-of 2026-12-26T19:20:00Z for all three. Horizons differ: RACE 6y,
VICI 5y, O 6y. No research JSON was needed beyond the reports; no figures are
invented. Per-company answers are deliberately terse; detail is in the synthesis.

## RACE — Ferrari N.V. (price $413.40)

1. **Business:** Maranello luxury sports cars; racing/sponsorship too.
2. **Revenue model:** Mix/personalisation-enriched cars; sponsorship/commercial; split unquantified.
3. **Segments/geographies:** Consolidated, no SOTP; US 27.7%, China/HK/Taiwan 6.9% (2025).
4. **Primary disclosures:** 20-F 2026-02-19, earnings releases; statements unreconciled.
5. **Financials:** Revenue €7.146bn; converted 7,641.0, net income 1,707.6, equity 4,177.6.
6. **KPIs/trends:** Q3 2026 EBIT €563m at 29.7%; units/RPO extraction refused contradictory.
7. **Guidance/commitments:** 2026 upgrade unspecified; €250m buyback (2027), €3.5bn programme to 2030.
8. **Delivered results:** 2025 revenue +7.0%; Q3 EBIT +12% despite lower volumes.
9. **Guidance effect:** None — 0/10 evaluated, comparisons incomparable.
10. **Leadership/ownership:** None disclosed.
11. **Governance/management:** Unknown quality; board/auditor/insider unknown.
12. **Risks/red flags/related-party:** Undescribed regulator-confirmed litigation (serious); FX, tariffs, China −20%; related-party none.
13. **Customers/suppliers/competitors/dependencies:** None named; volume-auto peers (GM/Ford/Honda); China-demand dependency unquantified.
14. **Forecast assumptions/rationale:** Growth 7.9%→4.1%, EBIT ~28%, capex 13.5%→11%; low confidence.
15. **Independent valuation vs market:** Diagnostic 118.97 vs $413.40; authoritative withheld.
16. **Expected return/reliability:** None publishable; confidence refused, quality 12/100.
17. **View changers:** Mix/personalisation thesis vs unbounded-claims/capex/guidance counter-thesis.

## VICI — VICI Properties (price $24.09)

1. **Business:** Experiential triple-net REIT; 54 gaming + 39 other properties, US/Canada.
2. **Revenue model:** Sales-type leases; lease-financing receivables, loans/securities; split unquantified.
3. **Segments/geographies:** Consolidated; Las Vegas Strip ~49% revenue; structured geography refused.
4. **Primary disclosures:** 2025 10-K (2026-02-25), supplements; Oct 2026 release unincorporated.
5. **Financials:** Revenue 4,006.1, net income 2,775.5, debt 16,773.2, equity 27,797.6; capex/margin n/a.
6. **KPIs/trends:** Occupancy 100%, 40-year lease term; AFFO drivers refused contradictory.
7. **Guidance/commitments:** Historical FY2025 AFFO $2.36–2.37/share; none current reconciled.
8. **Delivered results:** 9M2025 revenue $2.993bn (+4.2%), EPS $2.05; Q3 AFFO $0.60.
9. **Guidance effect:** None — 0/23 evaluated; FY2026 precedes forecast year 1.
10. **Leadership/ownership:** CEO Pitoniak only in 2024 quote; ownership undisclosed.
11. **Governance/management:** Unknown quality; board 86% independent; insider unknown.
12. **Risks/red flags/related-party:** Caesars 39%+MGM 35% rent; leverage 5.0x; related-party none.
13. **Customers/suppliers/competitors/dependencies:** 13 tenants; loans/securities $2.47bn; generic SIC REIT peers.
14. **Forecast assumptions/rationale:** Growth 5.2%→2.9%, EBIT 91.5%, capex placeholder 0.5%, dilution +1.2%.
15. **Independent valuation vs market:** None — AFFO-multiple/NOI-cap-rate missing; $24.09 uncompared.
16. **Expected return/reliability:** None publishable; valuation unavailable, ROIC check failed.
17. **View changers:** Long-lease/occupancy thesis vs concentration/unreconciled-financing counter-thesis.

## O — Realty Income (price $59.93)

1. **Business:** Net-lease REIT, significantly retail; service/non-discretionary tenants.
2. **Revenue model:** Rent incl. sales-based, CPI-linked, termination fees, reimbursements.
3. **Segments/geographies:** Consolidated; structured geography refused; property split unquantified.
4. **Primary disclosures:** 2025 10-K (2026-02-25), 2026 10-Qs; lease-expiry/WALE absent.
5. **Financials:** Revenue 5,749.4, net income 1,058.6, equity 39,438.7; debt only 516.8 — suspect.
6. **KPIs/trends:** Occupancy guided >98.5%, same-store rent +1.1–1.3%; AFFO drivers refused contradictory.
7. **Guidance/commitments:** 2026 AFFO $4.45–4.46/share, $10bn investment; both raised Q3.
8. **Delivered results:** 9M2026 operating cash flow $2.946bn (+5.5%); investment $5.580bn.
9. **Guidance effect:** Weak — 2/2 evaluated yet withheld; GAAP EPS guidance cut.
10. **Leadership/ownership:** CEO/chair/ownership undisclosed; EVP name only in news.
11. **Governance/management:** Unknown quality; board/insider unknown; auditor/turnover clear.
12. **Risks/red flags/related-party:** $2.63bn cash gap; dilution warning; credit provisions doubled; related-party none.
13. **Customers/suppliers/competitors/dependencies:** Tenants unnamed; six peers insufficient-evidence, none included.
14. **Forecast assumptions/rationale:** Growth 9.2%→3.4%, EBIT 20.1%, investment 85%→75% revenue, dilution 3.5%→2.5%.
15. **Independent valuation vs market:** None — AFFO/NOI missing, unbounded claims; $59.93 uncompared.
16. **Expected return/reliability:** None publishable; confidence refused, quality 7/100.
17. **View changers:** Raised-guidance thesis vs debt/financing/yield-evidence counter-thesis.

## Cross-company synthesis

### Report-vs-data inconsistencies, stale and contradictory figures

- **RACE — revenue/currency/unit contradictions.** Narrative 2025 revenue is €7.146bn, the
  financial-position block reports 7,641.0 (≈ €7.146bn × USD/EUR 1.0693), yet the
  forecast rationale calls 7,641.0 “EUR 7,641 million”. Capex appears as 943.19m EUR
  (validated KPI), 1,008.5 (financial position) and “EUR 1,009 million” excluding
  €490m intangibles (forecast rationale / thesis-invalidators), with a historical
  capex/revenue anchor of 6.8% against a forecast starting at 13.5%. A validated
  “units: 112” sits beside refused contradictory unit values
  [10,000; 13,752; 2,000; 4,500; 7,255]; RPO is refused with four conflicting USD
  values. Operating margin is “n/a” although operating income 2,255.9 is reported.
  Financial statements are explicitly “not reconciled”, interim/TTM is unavailable
  despite cited Q3 2026 earnings, and freshness is only “current_within_anchor”
  at 2025-12-31 with 20 later filings captured.
- **VICI — fresh-looking but stale anchor.** The anchor is 2025-12-31 while TTM
  revenue (4,155.6 to 2026-09-30) “supersedes annual”, and an Oct-2026 earnings
  release is flagged “newer_earnings_release_not_fully_incorporated / disclose_only:
  no reliable income-statement bridge”. AFFO KPIs are refused for 2024–2026 with
  mutually contradictory totals (e.g. 2025: [2455; 2470; 2500; 2510]), and a
  validated price driver of 0.0000m USD is meaningless. Guidance parsing produces
  occupancy in “pct” of 0.09/0.088, gross leverage of 511.00, and FFO of 24.30 —
  none usable. The price snapshot (2026-12-26T20:24:30Z) postdates the requested
  cutoff (19:20Z), as does O’s.
- **O — debt figure contradicts the report itself.** Total debt is 516.8 against
  equity of 39,438.7 (debt/assets 0.7%), yet the red-flag section warns: “The
  supplied total-debt figure matches short-term borrowings; it may therefore omit
  other debt… leverage metrics require reconciliation.” Operating margin is again
  “n/a” despite a derived operating income of 1,155.1 (20.1% of revenue, which the
  forecast then adopts). AFFO drivers are refused with mixed-scale values
  [1,063,491; 2,177,133; 2,889,195; 2,896,328]; a partial “restaurants: 2,024”
  driver and a 0.1492m-USD revenue observation are captured without scale/basis.
  TTM income is combined with annual cash-flow ratios (“annual-not-bridged:
  depreciation_amortization, operating_cash_flow, sbc”).

### Misclassification (incl. REIT archetypes/labels)

- **RACE is labelled “industrial manufacturer” with canonical archetype
  `consumer_staples`**, sector “Consumer cyclical”, industry “Luxury performance
  automobiles”, confidence only 0.70 — against its own description as a luxury
  sports-car maker. The accounting bridge is “general (canonical other): no
  industry-specific adjustment”, and BUS_INDUSTRY_TEMPLATE states no template was
  applied “for industrials industry”. The peer set follows from the label: GM,
  Ford 6.5% notes (a bond security, F-PD), Honda (revenue 0.0 in the peer table),
  NIO, Niu Technologies, Federal Signal and Oshkosh all “pass” similarity —
  including peers with 0% industry/sector match — giving a median operating margin
  of −0.2% against Ferrari’s ~29%. Peer-multiple valuation is then refused
  (“fewer_than_3_credible_peers: 2”) despite seven “pass” verdicts.
- **VICI** is correctly `reit` (confidence 0.70, specialised routing “Experiential
  triple-net lease REIT”), but its accounting bridge is again general/canonical
  `other`, no industry template was applied, and its peer basket (SIC-only) includes
  preferred-stock lines and zero-revenue peers with computed margins of 365.6% and
  517.8% and a median “capex/revenue” of 179.5%.
- **O** is `reit` at only 0.60 confidence with business tag `asset_management`
  (misleading for a net-lease owner) and an accounting bridge of
  “general (canonical consumer_staples)”. Its peer discovery collapses entirely:
  zero peers included, six label-only candidates (including preferred lines
  DLR-PL, PSA-PS, SPG-PJ) marked insufficient-evidence, adequacy False throughout.

### Specialised-methodology refusals (VICI, O)

Both REITs correctly refuse a generic FCFF value — “REIT valuation is missing/
unresolved named assumptions: affo_multiple, noi_cap_rate” — and neither publishes
scenarios, a reverse DCF, or any AFFO/NOI-based figure; NOI is never mentioned.
But the refusal is only partial: each report still computes a full generic
forecast (revenue growth, EBIT margin, WACC 7.5%/7.8%, terminal growth 3.0%) and
narrates a counter-thesis on that basis. The generic inputs are mutually
incomprehensible as “capex”: VICI uses a 0.5%-of-revenue maintenance placeholder
with acquisitions/development unsupplied (hence the failed
`implied_incremental_roic_extreme` / reinvestment-consistency check), while O uses
an 85%→75% acquisition-inclusive proxy — and depreciation is 0.1% of revenue for
VICI versus ~44% for O, reflecting sales-type-lease vs owned-property accounting
that the generic model never explains. O additionally refuses on unbounded
`short_term_investments`/`preferred_stock` claims (the peer sensitivity for
preferred stock, 90.17% of revenue × 1.25, is not issuer evidence); VICI refuses
on the ROIC check. RACE shows the non-REIT analogue: a computed diagnostic DCF
(118.97) is rightly withheld for unbounded claims, yet reverse-DCF “solutions”
implying 9.5% terminal growth or 5.4% WACC (vs internal 3.0%/10.8%) are printed
against the $413.40 price.

### Missing or unsupported sections (all three)

Segment economics is “consolidated (single_business)” with no SOTP parts and
“segment financials unavailable” for Ferrari (cars vs sponsorship/racing),
VICI (gaming vs other experiential) and O (retail vs other) alike; structured
geography is refused as “explicitly unknown” even where the narrative gives
RACE’s US/China split and VICI’s ~49% Las Vegas Strip share. “Revenue stream
breakdown unavailable” appears verbatim in all three. Leadership/ownership is
effectively absent: no owners, controllers or related-party disclosures anywhere
(RACE and O name no CEO at all; VICI’s CEO appears only in a 2024 quote),
insider-transaction coverage is unknown for all three, and no customer/supplier
evidence exists beyond VICI’s tenant concentration (Caesars/MGM) and RACE’s
unnamed competition. External analyst comparison is unavailable for all three
(FMP circuit-open for RACE/VICI; FMP quota/skip for O). Guidance credibility is
withheld for all three (0, 0 and 2 evaluated commitments; management quality
“unknown” throughout), every guidance-vs-model comparison is “incomparable”
(currency mismatch for RACE; FY2026 predates forecast year 1 for both REITs),
and dependence sections quantify edges whose scenario contributions are all
0.00 with “no_scenario_path_for_cause”, affecting statements in 0 cases. RACE’s
most severe finding, GOV_LITIGATION (regulator-confirmed), is never described.

### Overall financial-quality assessment

Underlying cash conversion looks clean where measured — accrual ratios
−0.078/+0.006/−0.040 and CFO/net-income 1.47/0.90/3.77, all “clear” — but that is
the only consistently supported quality signal. Coverage is thin (red-flag
assessed 28.6%/36.1%/25.0%), financial-data quality is low for RACE (12/100) and
O (7/100) and medium for VICI (52/100), all three require manual review, and
none is eligible for portfolio-risk or valuation-driven allocation. The reports
are honest about withholding values, but the supporting machinery — SIC-label
peers, contradictory KPI extraction, placeholder capex/NWC, unreconciled claims
and stale anchors — means the qualitative narratives (Ferrari mix strength,
VICI lease duration, O guidance raises) currently rest on primary-document
excerpts, not on a reconciled financial model.


### Batch D — UnitedHealth Group (UNH), Dollar General (DG), and MC failure

# Milestone 7.5.6 WP15 — Report reading, batch D (UNH, DG, MC failure)

**Scope/method.** Read in sections (offsets/limits, not wholesale): `.cache/reports/portfolio/7_5_6/company_reports/UNH.md` (351 lines),
`DG.md` (359 lines), `MC.md` (31 lines). `.cache/reports/research/DG.json` was queried only for targeted
report-vs-data checks (shrink/inventory wording). No code or cached JSON was modified; no report was invented for MC.

## UNH — UnitedHealth Group Inc (price $346.31; headline confidence "high", 78.2/100)

1. **Business.** US comprehensive healthcare enterprise: UnitedHealthcare plus Optum Health/Insight/Rx (§Business model, ll.30–36; evidence `RES_SEC_UNH_10K_2026-03-02_*`). Classification is "healthcare services or provider business", canonical archetype `managed_care`, confidence 0.60 — yet routing later calls it an "integrated health insurer" (l.343).
2. **Revenue model.** External premiums/service revenue less medical costs, with inter-segment billings eliminated: 2025 segment revenue $344.9bn (UnitedHealthcare) + $270.6bn (Optum) before $168.0bn eliminations; "cannot be added" (l.34). Medical costs require actuarial IBNR estimates; ~90% of claims known/settled within 90 days (l.36). Enrollment and revenue-per-member are explicitly missing (§Dependencies, l.213).
3. **Segments/geographies.** External segment revenue: UnitedHealthcare $342,730m, Optum Rx $57,679m, Optum Health $36,869m, Optum Insight $6,369m; sum $443,647m vs consolidated $447,567m, unallocated $3,920m, "issues: none" (ll.41–45). Structured geography is explicitly unknown/refused, not zero (ll.53–54).
4. **Primary-document disclosures.** SEC 10-K excerpt plan dated 2026-03-02, 10-Q 2026-11-03 and 8-K 2026-12-15 are cited throughout (e.g. ll.10–13, 36). Risk excerpts name medical-cost estimation/pricing, Medicare funding/audits/DOJ actions, regulation and cybersecurity. The report itself says one excerpt set "does not provide numerical management guidance" (l.101), contradicting the later guidance-history extraction.
5. **Financial statements.** TTM: revenue $449,662m, operating income $23,924m, net income $15,884m, OCF $26,195m, capex $3,622m, debt $72,320m, cash/investments $28,121m, equity $100,090m (l.21). Annual SEC-vs-FMP reconciliation passes for revenue/operating income/net income/capex/D&A (l.24). Defect: operating and FCF margins shown "n/a" (l.22) despite inputs needed to compute them.
6. **Operating KPIs/trends.** 2025 revenue +12% to $447,567m but operating earnings −41% to $18,964m; calculated margin 8.1%→4.2% (ll.10, 98). Extraction found 9 drivers but 0% segment coverage, no volume×price pair, repeated *refused* contradictory operating-margin values, and forward-dated 2026-12-31 items flagged qualitative (ll.67–92).
7. **Guidance/commitments.** 29 commitments, 11 evidence records; credibility withheld (evaluated 2, hits 1, misses 1). FY2026 items include EPS $18.00–18.45 and $19.50–20.00 (two vintages), operating margin 5.5%, revenue ≥$439,000m — all "incomparable" because FY2026 precedes forecast year 1 (ll.111–129). Extraction also contains implausible rows (FY2025 EPS "$289", net income "$445,500–448,000m", ll.117–119).
8. **Delivered results.** UnitedHealthcare operating income −40% to $9,425m; Optum Health +$7,770m → −$278m loss; Optum Rx +23% to $7,193m; Optum Insight −15% to $2,624m (ll.99–100, 135–136). Management attributed pressure to elevated medical trends, Medicare funding cuts and Optum Health value-based-care loss contracts/reserve (ll.12, 137).
9. **Guidance effect on forecast quality.** Weakens it: guidance "never overrides the model" and 8/8 comparisons are incomparable (l.122), yet revenue growth and EBIT margin are sourced from "validated forward guidance" with "operating-driver basis none", low confidence (ll.245–247). The reader cannot reconcile which guidance vintage supports the path.
10. **Leadership/ownership.** Insufficient evidence: no CEO/CFO names, board composition, ownership percentages or insider data are given (ll.104–107: board, compensation, insider all "unknown"). Only governance fact asserted is "no unexpected CEO/CFO departure in the covered window" (`GOV_EXEC_TURNOVER` clear, l.106).
11. **Governance/management assessment.** Management quality **unknown**: fewer than 3 like-for-like realised commitments (ll.95–97). Auditor history unavailable. Warning `GUIDE_DEFINITION_CHANGE`: 6 commitments changed metric definition mid-stream (medium/medium, l.286). No positive governance inference is supported.
12. **Risks/red flags/related-party.** `ACC_MARGINS` warning: worst YoY margin decline −3.8pp vs 3.0pp allowed (l.285); red-flag coverage only 43.8%, partially assessed. Disclosed risks span claims estimation, government programmes, Medicare audits/DOJ, regulation, cyber (l.294). Related-party: only inter-segment affiliated transactions/eliminations are evidenced (l.293); no formal related-party assessment is presented.
13. **Customer/supplier/competitor/dependency evidence.** Peers CI/HUM/ELV/CNC/MOH/OSCR all "pass", but OSCR (revenue $28.6m, operating margin −1386.2%) passing is not credible (l.152). Four quantified dependencies (enrollees served, Rx transactions, medical unit costs, expense→profit) all affect **neither statements nor valuation** (0 contributions, ll.205–222); enrolment, mix, repricing and Rx transaction data are missing.
14. **Forecast assumptions/rationale.** Revenue growth 5.1%→3.5%; EBIT margin 6.30% year 1 → 8.33% year 6 (5-yr average 6.15%, latest 5.32% TTM per counter-thesis, l.17); capex 0.9% of revenue, cash tax 22–24%, NWC 2.0% of incremental revenue, SBC 0.2%, dilution 0.0% placeholder (§Forecast, ll.242–252). Most assumptions: low confidence, evidence "none".
15. **Independent valuation vs market.** **Withheld**: `template_refused:insurer_valuation:missing_inputs:normalized_roe,growth`; diagnostic n/a, upside/downside withheld, no methods, reverse DCF unavailable (ll.6–9, 259–267). External consensus $479.40 (l.271) is context only and cannot be compared with a published internal value.
16. **Expected return/reliability.** No publishable expected return: not eligible for valuation-driven allocation, manual review required (ll.310–315). Reliability is mixed: beta 0.5131 is "low" reliability (correlation 0.19, shrunk 65% to peers), WACC 7.0%/COE 7.4%, terminal share n/a (ll.236–239) — against headline "high" confidence and model uncertainty 100/100 "low" (ll.298–301).
17. **What changes the view; thesis/counter-thesis.** Thesis in report: revenue growth continues but 2025 earnings collapse must reverse. Counter-thesis (§Executive, l.16): forecast assumes "substantial, sustained margin recovery" with no operating bridge or supporting guidance. View changes if medical-cost trend/pricing, Medicare funding, Optum Health loss contracts and normalised ROE/growth inputs are evidenced (§Conditions, ll.318–324); sustained cost pressure, or non-comparable guidance, invalidates it.

## DG — Dollar General Corp (price $140.65; headline confidence "refused", 52.2/100)

1. **Business.** US discount-retail chain across southern, southwestern, Midwestern and eastern regions, seeking profitable growth via traffic and average transaction size (§Business model, ll.33–34). Classification: "retail and consumer distribution business", canonical `consumer_staples`, confidence 0.60 (l.31), with incongruous tags including "fashion".
2. **Revenue model.** In-store sales led by consumables: $27.40bn of $33.21bn 39-week sales ≈82.5% (l.116); consumables drive traffic but carry lower gross margins than non-consumables (ll.11, 34). "Does not offer traditional online shopping to a significant degree" (l.118). No segment revenue split is inferred (l.38).
3. **Segments/geographies.** Consolidated/single-business handling; no SOTP parts; segment-to-consolidated reconciliation unavailable (ll.41–44). Structured revenue/asset geography is explicitly unknown/refused (ll.47–48), despite descriptive US regions in the profile text.
4. **Primary-document disclosures.** 10-K excerpts 2026-03-20 and 10-Q 2026-12-03 are cited (e.g. ll.10–14). The December 2026 release "refers to fiscal 2026 guidance, but the supplied excerpt does not provide its targets" (l.87). FTC/state lawsuit is disclosed as allegation, not liability (l.14).
5. **Financial statements.** TTM figures: revenue $44,121.1m, operating income $2,490.5m, net income $1,748.7m, OCF $3,023.5m, capex $1,241.2m, debt $4,565.9m, cash/investments $1,138.5m, equity $8,512.0m (l.21), latest quarter 2026-10-30 superseding annual (l.23). Defects: anchor labelled 2026-01-30 (l.20), operating/FCF margins "n/a" (l.22), and no SEC-vs-FMP annual reconciliation block (cf. UNH l.24); capex "annual-not-bridged" (l.348).
6. **Operating KPIs/trends.** 39 weeks to 2026-10-30: sales +4.4% to $33.21bn, net income +21.8% to $1.32bn; Q3 sales $11.13bn, net $328m (ll.10, 36, 83). KPI extraction is unreliable: two *validated* capex values ($4,300m vs $1,241.16m) and revenue values ($3.6m vs $44,121.08m) for 2026-01-30, and refused contradictory store counts (20,959 vs 8,143; ll.63–76). No volume×price pair.
7. **Guidance/commitments.** 18 commitments, 6 evidence records; credibility withheld (evaluated 2, 1 hit/1 miss, ll.97–111). Extracted rows are scale-suspect (FY2024 EPS $0.81 and operating income $232m vs FY2025 EPS $5.10–5.80, ll.99–103). One clear miss: FY2025 operating-margin guidance 6–7% vs actual 4.22% (l.104).
8. **Delivered results.** Beyond sales/profit growth (item 6): net interest expense fell to $132.3m from $178.3m, tax rose to $429.5m from $333.1m (l.84); non-consumables gave positive Q3 same-store sales (ll.35, 117). **Omitted from MD:** shrink — targeted JSON check finds 39-week shrink $456.1m (down from $464.0m) but Q3 shrink $153.7m (up from $141.3m), "remains a significant expense" (DG.json evidence statements; see Synthesis).
9. **Guidance effect on forecast quality.** Poor: both guidance-vs-model comparisons are incomparable — Q4 operating margin and FY2026 revenue growth preceding forecast year 1 (ll.109–110) — yet forecast revenue growth and EBIT margin are "sourced from validated forward guidance" with driver basis none, low confidence (ll.229–231). "Validated" overstates evidenced support.
10. **Leadership/ownership.** Insufficient evidence: no ownership, board-independence, compensation or insider-transaction data (all "unknown", ll.89–93). Todd Vasos is named as CEO only in a 2025-06-03 news quote (l.160). Against that, `GOV_EXEC_TURNOVER` flags 2 unexpected CEO/CFO departures, repeated (serious/high, l.92) — names/dates are not given in the governance section.
11. **Governance/management assessment.** Management quality **unknown** (<3 like-for-like actuals, ll.79–81); auditor history unavailable. Executive turnover is the sole actionable management/governance finding (ll.285, 288). No basis exists in the report for a positive or negative overall governance verdict beyond that flag.
12. **Risks/red flags/related-party.** FTC + 30 states allege consumer-protection/weights-and-measures violations; derivative suits allege misrepresentations on store labour and inventory pricing — allegations only (ll.14, 294–295). Contractual operating leases $13.67bn ($2.01bn <1yr, l.12) drive the unbounded `lease_claim`. Competition may force price cuts/margin pressure (l.37). No related-party evidence is presented. Red-flag coverage 28.6%, partially assessed (l.281).
13. **Customer/supplier/competitor/dependency evidence.** Peers BJ/COST/DLTR/FIVE/OLLI/PSMT/TGT all "pass", but COST/PSMT periods drift 212–213 days and FIVE has 0% industry/sector match yet passes (ll.130–135). Only quantified dependency (US discount-retail demand) affects valuation (count 1) with all scenario contributions 0.00; Brent-cost and EU-luxury-tariff edges are qualitative/blocked, missing fuel/sourcing data (ll.199–205). Supplier terms are missing; the NWC rationale is truncated mid-sentence in MD (l.230; JSON completes it: inventory $6,711.242m→$6,331.861m, payables $3,833.133m→$4,051.592m).
14. **Forecast assumptions/rationale.** Revenue growth 5.1%→2.8%; EBIT margin 4.5%→4.7%; capex 2.8%→2.7%, cash tax 24%, D&A 2.5%, NWC 6.0% of incremental revenue, SBC 0.2%, dilution 0.1% (§Forecast, ll.226–237), mostly low confidence/evidence none. Terminal: growth 3.0%, ROIC 15.9%, margin 5.2%, terminal value 80.1% of EV.
15. **Independent valuation vs market.** Authoritative value **withheld** (unbounded short-term investments, lease claim, preferred stock; ll.6–9, 25–28). Diagnostic-only DCF $121.84 vs price $140.65, fade method $137.31, scenario/method range $112.46–137.31, combined range $89.40–173.59 (ll.257–262) — explicitly not publishable as upside/downside. Reverse DCF: market implies +3.2pp growth shift (path 8.2%→5.9%), +0.7pp margin shift, terminal growth 4.0%, WACC 7.3% vs internal 7.9% (ll.266–269). External consensus n/a (FMP circuit open, l.275).
16. **Expected return/reliability.** No publishable expected return; not allocation-eligible, manual review required (ll.301–319). Reliability low: confidence refused, financial-data quality 14/100 "low", beta "unreliable" (raw 0.1303, correlation 0.054, shrunk 85% to peer median; ll.220–223), WACC 7.9%/COE 8.2%, WACC +1pp changes diagnostic value 19.4% (l.223).
17. **What changes the view; thesis/counter-thesis.** Report counter-thesis: sales may fall short while maintaining the store base costs more than forecast; magnitudes unestablished (l.17). Invalidators (§Conditions, ll.321–327): growth persistently below 5.1%→2.8%, capex materially above 2.7–2.8% of revenue, margins below 4.5–4.7%, or material discovery on the unbounded claims. Shrink, inventory/payables and consumables-mix evidence (Synthesis) would directly test the margin path.

## MC — Moelis (no report; do not invent)

`MC.md` is a failed-run shell only: "ValidationError: MC: generic analyze requires positive historical revenue and operating income; loss-making turnaround path is refused without explicit financing/turnaround evidence" (ll.5–6, 29). The comparison table is empty and 0 companies are listed. Per the batch brief, cached statements lacked revenue/operating income needed by the generic path; the MD alone does not prove Moelis was loss-making. No business, forecast or valuation reading is possible.

## Cross-company synthesis

**Report-vs-data inconsistencies and stale/contradictory figures.**
- *UNH insurer labelling.* Three labels coexist unexplained: classification "healthcare services or provider business"/canonical `managed_care` with a general accounting bridge ("no industry-specific adjustment", ll.30, 57); specialised routing "Integrated health insurer and health services group" (l.343); and refusal `insurer_valuation:missing_inputs:normalized_roe,growth` (l.6). `BUS_INDUSTRY_TEMPLATE` admits "No industry template applied for insurance industry; diagnostic proposal emitted" (l.287), and limitations state insurer paths are refused pending specialised inputs (l.348). Normalised ROE/growth are never supplied or defined for the reader.
- *UNH segment arithmetic vs narrative.* §Segment economics reconciles external revenues to consolidated with "issues: none" (l.45), but the $344.9bn+$270.6bn gross segment revenues and $168bn eliminations (l.34) are not bridged to those external figures; SOTP parts are admitted placeholders "pending segment-specific multiples" (l.46).
- *UNH guidance extraction.* Implausible/absurd commitment rows (EPS $289; net income $445,500–448,000m, ll.117–119), still-"pending" FY2024 rows in a Dec-2026 report, and the l.101 statement that excerpts provide no numerical guidance sit beside a detailed FY2026 guidance list. Forecast sourcing from "validated" guidance (ll.245–247) is therefore not auditable from the MD.
- *UNH confidence paradox.* Headline confidence "high" 78.2 with model uncertainty 100/100 "low — none" (ll.298–301) coexists with valuation unavailable, 43.8% red-flag coverage, 0% driver coverage and an unsupported margin-recovery forecast. "High" evidently measures evidence volume, not conclusion reliability.
- *DG shrink omission.* The MD never surfaces shrink in executive thesis, KPIs or red flags, although targeted DG.json evidence states 39-week shrink $456.1m vs $464.0m prior year and Q3 shrink $153.7m vs $141.3m (rising in the latest quarter), "a significant expense". Only a derivative-suit allegation about "inventory pricing" (l.295) hints at the topic. A margin-relevant, disclosed cost line is thus invisible to an MD-only reader.
- *DG inventory/margin.* MD asserts inventory management significantly influences operating cash flow (l.13) and flags consumables' lower gross margin (ll.11, 297), yet `ACC_CASH_CYCLE` (DSO/DIO/DPO) is "unknown" (l.58), the NWC rationale truncates at "Inventory fell from 6,711.242 to…" (l.230; JSON: to $6,331.861m whilst payables rose $3,833.133m→$4,051.592m), and the forecast still expands EBIT margin to 4.5–4.7% without a shrink/mix/wage bridge — despite FY2025 operating-margin guidance of 6–7% having missed at 4.22% actual (l.104).
- *DG staleness/reconciliation.* Freshness is `newer_earnings_release_not_fully_incorporated` (anchor 2026-10-30, l.6); limitations admit the 2026-12-03 release is "disclose only: no reliable income-statement bridge" (ll.349–350). The anchor period is labelled 2026-01-30 while TTM runs to 2026-10-30 (ll.20–23), capex is annual-not-bridged, and there is no SEC/FMP reconciliation block. Peer periods for COST/PSMT drift 212–213 days with "warnings none" (ll.130, 134). Shared macro conditions are `ok_with_stale` in both reports (identical CPI 0.03%, 2026-11-01).
- *DG KPI contradictions.* Simultaneously "validated" capex $4,300m and $1,241.16m, revenue $3.6m and $44,121.08m, for the same period (ll.63–67), plus refused store counts — none of which is flagged in the executive or red-flag sections.
- *Both.* Operating/FCF margins "n/a" despite computable inputs; geography refused while descriptive US regions are stated; guidance credibility withheld (2 evaluated, 50%) in both, yet forecasts cite "validated forward guidance"; dependencies affect statements 0 times in both (UNH valuation 0; DG valuation 1 but zero scenario contributions, and its isolated sensitivity pairs FCFF Δ −12.71 with value Δ +0.07/share, l.213). Governance sections are boilerplate-identical unknowns (auditor/board/compensation/insider) with no ownership or related-party analysis.

**Missing/unsupported sections.** UNH: scenario forecasts unavailable (l.256), valuation methods none (l.263), reverse DCF unavailable (l.267), segment multiples placeholders. DG: external targets/grades/estimates unavailable (FMP circuit open, l.275), segment financials unavailable, unbounded claim bounds for short-term investments/preferred stock/leases (ll.26–28, 351–353). Both: quantified dependency transmission, operating-driver volume×price pairs, and geographic splits are decision-blockers still open (§Information still worth acquiring).

**MC failure.** As above: generic-path refusal for missing positive revenue/operating income (or unevidenced turnaround), empty output shell. It evidences a pipeline boundary, not a Moelis investment conclusion.

**Overall financial-quality assessment.** UNH: statement-level reconciliation is the strongest feature (SEC/FMP pass, accruals clear −0.025, cash conversion 1.63, ll.24, 61–63; data quality "medium" 60/100), but earnings quality deteriorated sharply in 2025 (margin 8.1%→4.2%, Optum Health loss), and the forecast/valuation layer is unsupported and withheld. DG: cash-flow optics look clean (accruals −0.069, conversion 2.40, ll.55–57) but data quality is "low" 14/100, value is refused on unbounded claims (notably $13.67bn leases), freshness/KPI extraction are defective, and shrink/inventory/margin drivers are undisclosed in the MD. Neither report is allocation-eligible; both require manual review. An MD-only reader gets reconcilable headlines for UNH and a diagnostic DCF for DG, but in both cases cannot audit the forecast bridge, governance/ownership, or publishable valuation from the generated report alone.


### WP15 overall conclusion

The generated reports are materially informative, evidence-cited and explicit about gaps, and
satisfy the core financial-quality reading standard for supervised research on KO, MCD and the
other converted issuers, with the following honest caveats: some guidance/operating-driver
extractions contain scale or period inconsistencies (notably UNH and DG), some specialised
models refuse rather than fabricate inputs (REIT AFFO/NOI for VICI/O; insurer normalized ROE/
growth for UNH; commodity inputs for AEM), MC failed on missing revenue/operating income,
several report-vs-data reconciliation figures remain diagnostic/unpublished, and both VICI and O
are real-estate specialised businesses while RACE's industrial-manufacturer label is imprecise.
No report is allocation-eligible; publication eligibility is separate (KO and MCD publishable
among the new conversions; the other nine remain withheld with structured blockers).

## WP16 — Independent numerical verification

The independent verifier is `docs/audit/m7_5_6_independent_verification.py` with machine-readable
results in `m7_5_6_independent_verification_results.json`. It uses its own arithmetic and SEC
companyfacts parsing, does not call production valuation/forecasting/expected-return/
distribution functions, and verifies nine companies including new conversions and non-US/ADR/
specialised cases (KO, MCD, TSM, MELI, RACE, AEM, ASML, MSFT, VICI). Summary: **76 pass, 14
warnings, 0 failures** across 90 checks; forecast-pyramid/terminal/EV/claim-bridge arithmetic
reproduces recorded values to floating-point precision; warnings concern TSM annual companyfacts
coverage/ADS-FX and distributions, MELI/AEM ADS fallback or distribution evidence, ASML annual
TTM bridge/debt reconciliation, and profile-refused specialised/REIT inputs. Perturbation tests
confirm expected direction/magnitude for WACC, terminal growth, revenue growth, margins, share
count, FX and distribution yield, and show uncited-evidence mutation leaves extracted inputs
unchanged while cited-assumption mutation changes them.

# Milestone 7.5.6 WP16 — Independent numerical verification

Offline, no network/AI, no production code changes. Verification arithmetic is an independent stdlib-only implementation in `m7_5_6_independent_verification.py`; production valuation/forecasting/expected-return/distribution functions are **not called**. Production code was read only for documented conventions.

Selected companies (9): KO, MCD, TSM, MELI, RACE, AEM, ASML, MSFT, VICI. Missing preferred tickers at run time: none.

| Company | pass | warn | fail | Effective / diagnostic value per share (recorded) |
|---|---|---|---|---|
| KO | 10 | 0 | 0 | published 60.49; diagnostic/conditional 60.49; withheld=False; refused=False |
| MCD | 10 | 0 | 0 | published 284.8; diagnostic/conditional 284.8; withheld=False; refused=False |
| TSM | 6 | 4 | 0 | published n/a; diagnostic/conditional 157.5; withheld=True; refused=False |
| MELI | 8 | 2 | 0 | published n/a; diagnostic/conditional 1027; withheld=True; refused=False |
| RACE | 10 | 0 | 0 | published n/a; diagnostic/conditional 119; withheld=True; refused=False |
| AEM | 9 | 1 | 0 | published n/a; diagnostic/conditional 267.9; withheld=True; refused=False |
| ASML | 8 | 2 | 0 | published 411.6; diagnostic/conditional 411.6; withheld=False; refused=False |
| MSFT | 10 | 0 | 0 | published 373.4; diagnostic/conditional 373.4; withheld=False; refused=False |
| VICI | 5 | 5 | 0 | published n/a; diagnostic/conditional n/a; withheld=True; refused=True |
| **Total** | **76** | **14** | **0** | |

Tolerances: forecast/DCF arithmetic pass ≤1e-6 relative (warn ≤1e-4); annual extraction vs document history pass ≤0.5%; forecast-base bridge pass ≤1% vs SEC annual or SEC TTM reconstruction (YTD bridge: annual + current YTD − prior YTD; warn ≤5%). Discrepancies beyond these are reported, not hidden by loosening.

Re-run: `python3 docs/audit/m7_5_6_independent_verification.py --tickers KO,MCD,TSM,MELI,RACE,AEM,ASML,MSFT,VICI` (same is the no-argument default when those docs are present). Effective results are read from the cached docs (the production revalidation/publication layer as recorded); all arithmetic below is independent and calls no production valuation/forecasting/expected-return/distribution function.

## Per-company checks

### KO (as_of 2026-12-26T19:20:00Z, reporting USD → valuation USD)
Source: `.cache/reports/research/KO.json` sha256 `8f72f438ce71730c…`; companyfacts body: `.cache/invest/analyze/ko/060c3feb8671f523934996bff34a1ad9ab8b4c4f65986334c90dc87fbedbbe1b.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 51,054.0m vs SEC annual 47,941.0m (6.49%), vs SEC TTM[ytd_bridge_annual_plus_ytd_minus_prior_ytd] 51,054.0m (0%) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 5y rows |
| Terminal + EV | pass | own EV 274,337.2 vs doc 274,337.2; max rel diff 1.7111595329321928e-16 |
| Claims bridge → equity/share | pass | own equity 260,902.2 vs doc 260,902.2 (effective vps 60.49, diagnostic vps 60.49) vps own 60.49; leases deducted 0 (finance leases embedded in total_debt; leases field not deducted again); unresolved=[]; withheld=False |
| Currency/ADS/FX | pass | USD→USD, FX rate 1, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.02164; latest annual ordinary 8779m 2025-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR -0.01219 / 0.01005 / 0.03048; band 0.3 (medium); effective-available=True; diagnostic-available=True; publication own `publishable` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- document missing_metrics (38): ['amortization_intangible', 'capex_intangible', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'deferred_revenue', 'deferred_revenue_current', 'deferred_revenue_noncurrent', 'depreciation_rou', 'finance_lease_current', 'finance_lease_liabilities', 'finance_lease_noncurrent', 'interest_expense_long_term', 'interest_expense_short_term', 'lease_current', 'lease_liabilities', 'lease_noncurrent']
- segment/geography revenue present in doc (local-currency translation, e.g. MELI ARS/BRL sub-groups, is already reflected in consolidated USD companyfacts; verifier cannot independently re-translate local segment amounts from companyfacts)

### MCD (as_of 2026-12-26T19:20:00Z, reporting USD → valuation USD)
Source: `.cache/reports/research/MCD.json` sha256 `acc5f058a9051e02…`; companyfacts body: `.cache/invest/analyze/mcd/4b3d3e41726dcc9bd2bd3c8f4929481e8a1624ec3301d3e4742b7afe5c16d5a1.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 27,782.0m vs SEC annual 26,885.0m (3.34%), vs SEC TTM[ytd_bridge_annual_plus_ytd_minus_prior_ytd] 27,782.0m (0%) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 5y rows |
| Terminal + EV | pass | own EV 246,404.6 vs doc 246,404.6; max rel diff 0.0 |
| Claims bridge → equity/share | pass | own equity 204,055.6 vs doc 204,055.6 (effective vps 284.8, diagnostic vps 284.8) vps own 284.8; leases deducted 2352 (finance leases deducted via leases field (debt excludes them)); unresolved=[]; withheld=False |
| Currency/ADS/FX | pass | USD→USD, FX rate 1, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.02487; latest annual ordinary 5115m 2025-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR 0.03479 / 0.06546 / 0.09296; band 0.3 (medium); effective-available=True; diagnostic-available=True; publication own `publishable` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim operating_lease_liabilities: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- document missing_metrics (38): ['amortization_intangible', 'capex_intangible', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'debt_and_capital_leases', 'deferred_revenue', 'deferred_revenue_current', 'depreciation_rou', 'equity_including_nci', 'interest_expense_long_term', 'interest_expense_short_term', 'lease_current', 'lease_liabilities', 'lease_noncurrent', 'minority_interest', 'noncontrolling_interest_income']

### TSM (as_of 2026-12-26T19:20:00Z, reporting TWD → valuation USD)
Source: `.cache/reports/research/TSM.json` sha256 `ea8576f989a62640…`; companyfacts body: `.cache/invest/analyze/tsm/37ad46cf64416dc9342588cba3f048cf7c7da4c3933479b2110b14d778413b40.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | warn | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | warn | actuals 3,809,054.0m vs SEC annual n/a (n/a), vs SEC TTM[unavailable] n/a (n/a) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 6y rows |
| Terminal + EV | pass | own EV 765,498.6 vs doc 765,498.6; max rel diff 0.0 |
| Claims bridge → equity/share | pass | own equity 816,894.9 vs doc 816,894.9 (effective vps n/a, diagnostic vps 157.5) vps own 157.5; leases deducted 953.4 (finance leases deducted via leases field (debt excludes them)); unresolved=['short_term_investments', 'minority_interest', 'preferred_stock']; withheld=True |
| Currency/ADS/FX | warn | TWD→USD, FX rate 0.03018, ADS ratio 5 |
| Distributions (own state) | warn | state `payer_insufficient_forecast_evidence` (latest_annual_ordinary_dividend_stale_over_550d_and_no_recent_interim_continuity); own yield n/a; latest annual ordinary 363,055.2m 2024-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR -0.05592 / -0.02341 / 0.005278; band 0.5 (low); effective-available=False; diagnostic-available=True; publication own `withheld` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- reporting-currency metadata mismatch: company_inputs.reporting_currency=USD vs profile.reporting_currency=TWD; verifier uses profile currency for companyfacts unit selection (amounts in ci.actuals are in TWD)
- matched companyfacts body contains NO annual record at report_date 2025-12-31 for 14 metric(s) (revenue latest available annual: 2024-12-31 Revenue); latest-available annual is cross-checked against doc history at its own period end in JSON (supplementary), but the 2025-anchor actuals necessarily rest on non-companyfacts extraction (e.g. inline XBRL/document) and cannot be verified from this body
- forecast-base revenue bridge: doc actuals 3,809,054.0m differs from SEC annual n/a and from SEC TTM n/a (method None; TTM unavailable where stated, e.g. ASML annual-only 20-F companyfacts with no interim XBRL durations).
- authoritative valuation fields withheld in doc (publication.authoritative_valuation_fields_withheld); own bridge verified against diagnostic/conditional bridge (diagnostic vps 157.5, effective published vps n/a), not as a published point estimate; refusal reasons: ['unbounded_claim:short_term_investments', 'unbounded_claim:minority_interest', 'unbounded_claim:preferred_stock', 'economic_validation_failure:unsubstantiated_capex_pct_revenue_departure', 'unbounded_senior_claims_point_estimate_refused', 'economic_validation:unsubstantiated_capex_pct_revenue_departure', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible', 'forecast_not_economically_supported']
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim operating_lease_liabilities: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim short_term_investments: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- payer with insufficient distribution forecast evidence; expected return is price-only (conditional)
- expected-return publication own status=withheld (affirmative=[]); diagnostic triple computed, authoritative path would not publish from this cached doc alone
- document missing_metrics (69): ['amortization_intangible', 'buybacks', 'capex', 'capex_intangible', 'cash_and_equivalents', 'cash_taxes_paid', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'debt_and_capital_leases', 'deferred_revenue', 'deferred_revenue_current', 'deferred_revenue_noncurrent', 'depreciation_amortization', 'depreciation_ppe', 'depreciation_rou', 'dividends_paid']
- point estimate refused in doc: ['unbounded_claim:short_term_investments', 'unbounded_claim:minority_interest', 'unbounded_claim:preferred_stock', 'economic_validation_failure:unsubstantiated_capex_pct_revenue_departure', 'unbounded_senior_claims_point_estimate_refused', 'economic_validation:unsubstantiated_capex_pct_revenue_departure', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible', 'forecast_not_economically_supported']

### MELI (as_of 2026-12-26T19:20:00Z, reporting USD → valuation USD)
Source: `.cache/reports/research/MELI.json` sha256 `0fdd64a0d3b5d1fd…`; companyfacts body: `.cache/invest/analyze/meli/8c3b8b650cb72e991e556ef52b8e505e4a39fa5c2b833d3273cbc83cc7a113a5.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 26,762.0m vs SEC annual 20,335.0m (31.6%), vs SEC TTM[ytd_bridge_annual_plus_ytd_minus_prior_ytd] 26,762.0m (0%) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 7y rows |
| Terminal + EV | pass | own EV 55,113.8 vs doc 55,113.8; max rel diff 0.0 |
| Claims bridge → equity/share | pass | own equity 52,089.8 vs doc 52,089.8 (effective vps n/a, diagnostic vps 1027) vps own 1027; leases deducted 130 (finance leases deducted via leases field (debt excludes them)); unresolved=['minority_interest']; withheld=True |
| Currency/ADS/FX | warn | USD→USD, FX rate 1, ADS ratio 1 |
| Distributions (own state) | warn | state `payer_insufficient_forecast_evidence` (latest_annual_ordinary_dividend_stale_over_550d_and_no_recent_interim_continuity); own yield n/a; latest annual ordinary 6.624m 2018-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR -0.008 / 0.02253 / 0.04979; band 0.35 (medium); effective-available=False; diagnostic-available=True; publication own `withheld` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- authoritative valuation fields withheld in doc (publication.authoritative_valuation_fields_withheld); own bridge verified against diagnostic/conditional bridge (diagnostic vps 1027, effective published vps n/a), not as a published point estimate; refusal reasons: ['unbounded_claim:minority_interest', 'unbounded_senior_claims_point_estimate_refused', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible']
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- ADS ratio recorded as fallback (status=fallback_one_no_market_cross_check, ratio=1.0); per-share denominator not independently cross-checked
- payer with insufficient distribution forecast evidence; expected return is price-only (conditional)
- expected-return publication own status=withheld (affirmative=[]); diagnostic triple computed, authoritative path would not publish from this cached doc alone
- document missing_metrics (30): ['capex_intangible', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'deferred_revenue_noncurrent', 'depreciation_ppe', 'dividends_paid', 'equity_including_nci', 'interest_expense', 'interest_expense_long_term', 'interest_expense_short_term', 'lease_current', 'lease_liabilities', 'lease_noncurrent', 'minority_interest', 'noncontrolling_interest_income', 'payables']
- point estimate refused in doc: ['unbounded_claim:minority_interest', 'unbounded_senior_claims_point_estimate_refused', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible']
- segment/geography revenue present in doc (local-currency translation, e.g. MELI ARS/BRL sub-groups, is already reflected in consolidated USD companyfacts; verifier cannot independently re-translate local segment amounts from companyfacts)
- claim minority_interest: recorded status incomplete_document_extraction -- numeric in diagnostic bridge is not a verified zero/bound

### RACE (as_of 2026-12-26T19:20:00Z, reporting EUR → valuation USD)
Source: `.cache/reports/research/RACE.json` sha256 `e4859aac22c9bcc5…`; companyfacts body: `.cache/invest/analyze/race/5d457b83246741ef7255f7cca2396267b99f19c1427756cbca3439be3c70db9b.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 7146m vs SEC annual 7146m (0%), vs SEC TTM[unavailable] n/a (n/a) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 6y rows |
| Terminal + EV | pass | own EV 22,342.0 vs doc 22,342.0; max rel diff 0.0 |
| Claims bridge → equity/share | pass | own equity 20,819.0 vs doc 20,819.0 (effective vps n/a, diagnostic vps 119) vps own 119; leases deducted 0 (finance leases deducted via leases field (debt excludes them)); unresolved=['short_term_investments', 'lease_claim', 'preferred_stock']; withheld=True |
| Currency/ADS/FX | pass | EUR→USD, FX rate 1.069, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.007692; latest annual ordinary 529.7m 2025-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR -0.05604 / -0.04131 / -0.02743; band 0.35 (medium); effective-available=False; diagnostic-available=True; publication own `withheld` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- authoritative valuation fields withheld in doc (publication.authoritative_valuation_fields_withheld); own bridge verified against diagnostic/conditional bridge (diagnostic vps 119, effective published vps n/a), not as a published point estimate; refusal reasons: ['unbounded_claim:short_term_investments', 'unbounded_claim:lease_claim', 'unbounded_claim:preferred_stock', 'unbounded_senior_claims_point_estimate_refused', 'financial_statements_not_reconciled', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible']
- claim lease_claim: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim operating_lease_liabilities: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim short_term_investments: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- expected-return publication own status=withheld (affirmative=[]); diagnostic triple computed, authoritative path would not publish from this cached doc alone
- document missing_metrics (48): ['amortization_intangible', 'buybacks', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'debt_and_capital_leases', 'deferred_revenue', 'deferred_revenue_current', 'deferred_revenue_noncurrent', 'depreciation_ppe', 'dividends_paid', 'finance_lease_current', 'finance_lease_liabilities', 'finance_lease_noncurrent', 'interest_expense_long_term', 'interest_expense_short_term', 'lease_current']
- point estimate refused in doc: ['unbounded_claim:short_term_investments', 'unbounded_claim:lease_claim', 'unbounded_claim:preferred_stock', 'unbounded_senior_claims_point_estimate_refused', 'financial_statements_not_reconciled', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible']
- claim preferred_stock: recorded status no_disclosure_detected -- numeric in diagnostic bridge is not a verified zero/bound

### AEM (as_of 2026-12-26T19:20:00Z, reporting USD → valuation USD)
Source: `.cache/reports/research/AEM.json` sha256 `95758057510eefe1…`; companyfacts body: `.cache/invest/analyze/aem/c2297cbe59f570ff1a7a1fcc504bd01dc86e887c15d18b6ae5e18a60a43514fe.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 11,907.9m vs SEC annual 11,907.9m (0%), vs SEC TTM[unavailable] n/a (n/a) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 7y rows |
| Terminal + EV | pass | own EV 132,304.0 vs doc 132,304.0; max rel diff 1.8277200519877361e-16 |
| Claims bridge → equity/share | pass | own equity 134,848.6 vs doc 134,848.6 (effective vps n/a, diagnostic vps 267.9) vps own 267.9; leases deducted 125.2 (finance leases deducted via leases field (debt excludes them)); unresolved=['short_term_investments', 'minority_interest', 'preferred_stock']; withheld=True |
| Currency/ADS/FX | warn | USD→USD, FX rate 1, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.008459; latest annual ordinary 728.1m 2025-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR 0.02183 / 0.09636 / 0.1548; band 0.5 (low); effective-available=False; diagnostic-available=True; publication own `withheld` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- authoritative valuation fields withheld in doc (publication.authoritative_valuation_fields_withheld); own bridge verified against diagnostic/conditional bridge (diagnostic vps 267.9, effective published vps n/a), not as a published point estimate; refusal reasons: ['unbounded_claim:short_term_investments', 'unbounded_claim:minority_interest', 'unbounded_claim:preferred_stock', 'economic_validation_failure:implied_incremental_roic_extreme', 'unbounded_senior_claims_point_estimate_refused', 'economic_validation:implied_incremental_roic_extreme', 'financial_statements_not_reconciled', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible', 'forecast_not_economically_supported']
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim operating_lease_liabilities: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim short_term_investments: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- ADS ratio recorded as fallback (status=fallback_one_no_market_cross_check, ratio=1.0); per-share denominator not independently cross-checked
- expected-return publication own status=withheld (affirmative=[]); diagnostic triple computed, authoritative path would not publish from this cached doc alone
- document missing_metrics (47): ['amortization_intangible', 'buybacks', 'capex_intangible', 'cash_taxes_paid', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'debt_and_capital_leases', 'deferred_revenue', 'deferred_revenue_current', 'deferred_revenue_noncurrent', 'depreciation_ppe', 'finance_lease_current', 'finance_lease_liabilities', 'finance_lease_noncurrent', 'interest_expense', 'interest_expense_long_term']
- point estimate refused in doc: ['unbounded_claim:short_term_investments', 'unbounded_claim:minority_interest', 'unbounded_claim:preferred_stock', 'economic_validation_failure:implied_incremental_roic_extreme', 'unbounded_senior_claims_point_estimate_refused', 'economic_validation:implied_incremental_roic_extreme', 'financial_statements_not_reconciled', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible', 'forecast_not_economically_supported']
- claim minority_interest: recorded status incomplete_document_extraction -- numeric in diagnostic bridge is not a verified zero/bound
- claim preferred_stock: recorded status incomplete_document_extraction -- numeric in diagnostic bridge is not a verified zero/bound

### ASML (as_of 2026-12-23T00:00:00Z, reporting EUR → valuation USD)
Source: `.cache/reports/research/asml.json` sha256 `602c2949a861d2d9…`; companyfacts body: `.cache/invest/analyze/asml/645b25901dc8e038f2408cda8ffac20c984b5439773e1b734cccac51632e47cb.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | warn | actuals 39,473.5m vs SEC annual 32,667.3m (20.8%), vs SEC TTM[unavailable] n/a (n/a) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 5y rows |
| Terminal + EV | pass | own EV 148,705.0 vs doc 148,705.0; max rel diff 0.0 |
| Claims bridge → equity/share | warn | own equity 160,053.4 vs doc 160,053.4 (effective vps 411.6, diagnostic vps 411.6) vps own 411.6; leases deducted 0 (finance leases embedded in total_debt; leases field not deducted again); unresolved=['minority_interest', 'preferred_stock']; withheld=False |
| Currency/ADS/FX | pass | EUR→USD, FX rate 1.069, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.005217; latest annual ordinary 2550m 2025-12-31 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR -0.07077 / -0.05531 / -0.0408; band 0.35 (medium); effective-available=True; diagnostic-available=True; publication own `conditional_not_publishable` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- forecast-base revenue bridge: doc actuals 39,473.5m differs from SEC annual 20.8% and from SEC TTM n/a (method None; TTM unavailable where stated, e.g. ASML annual-only 20-F companyfacts with no interim XBRL durations).
- recorded total_debt differs from own SEC annual debt-component sum by 38.3% (basis: LongTermDebtNoncurrent+LongTermDebtCurrent(missing=0 flagged)); components recorded in JSON. Bridge arithmetic itself uses recorded claims.
- claim operating_lease_liabilities: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim minority_interest: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim preferred_stock: recorded status missing_unresolved -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- expected-return publication own status=conditional_not_publishable (affirmative=[]); diagnostic triple computed, authoritative path would not publish from this cached doc alone
- document missing_metrics (15): ['depreciation_rou', 'dividends_paid', 'finance_lease_current', 'finance_lease_noncurrent', 'interest_expense_long_term', 'interest_expense_short_term', 'lease_current', 'lease_liabilities', 'lease_noncurrent', 'minority_interest', 'operating_lease_current', 'operating_lease_liabilities', 'operating_lease_noncurrent', 'preferred_stock', 'short_term_borrowings']

### MSFT (as_of 2026-12-23T00:00:00Z, reporting USD → valuation USD)
Source: `.cache/reports/research/msft.json` sha256 `d2180099429874e6…`; companyfacts body: `.cache/invest/analyze/msft/c316df90b67a5581abbfcad2965162c92c61968a6317a2deb10ad9b66d38dde5.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 346,445.0m vs SEC annual 331,839.0m (4.4%), vs SEC TTM[ytd_bridge_annual_plus_ytd_minus_prior_ytd] 346,445.0m (0%) |
| Forecast pyramid | pass | max rel diff 0.0 at exact; 5y rows |
| Terminal + EV | pass | own EV 2,776,592.2 vs doc 2,776,592.2; max rel diff 0.0 |
| Claims bridge → equity/share | pass | own equity 2,782,895.2 vs doc 2,782,895.2 (effective vps 373.4, diagnostic vps 373.4) vps own 373.4; leases deducted 66,594.0 (finance leases deducted via leases field (debt excludes them)); unresolved=[]; withheld=False |
| Currency/ADS/FX | pass | USD→USD, FX rate 1, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.007763; latest annual ordinary 26,445.0m 2026-06-30 |
| Expected return (5y, partial 0.5) | pass | bear/central/bull CAGR 0.007691 / 0.03627 / 0.06201; band 0.3 (medium); effective-available=True; diagnostic-available=True; publication own `missing_publication_evidence` |
| Perturbations | pass | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- expected-return publication own status=missing_publication_evidence (affirmative=[]); diagnostic triple computed, authoritative path would not publish from this cached doc alone
- document missing_metrics (13): ['capex_intangible', 'debt_and_capital_leases', 'finance_lease_current', 'finance_lease_noncurrent', 'interest_expense_long_term', 'interest_expense_short_term', 'lease_current', 'lease_liabilities', 'lease_noncurrent', 'minority_interest', 'operating_lease_current', 'preferred_stock', 'short_term_borrowings']

### VICI (as_of 2026-12-26T19:20:00Z, reporting USD → valuation USD)
Source: `.cache/reports/research/VICI.json` sha256 `5c85b0bc222306d0…`; companyfacts body: `.cache/invest/analyze/vici/4660c18330ce3d63376dbaf96617d0bf8005a51c96a7f3bfcc6c64523adb17c3.body` (matched=True).

| Check | Status | Key numbers (own vs recorded) |
|---|---|---|
| Annual extraction vs history/recon | pass | see JSON `actuals_detail` per-metric diffs |
| Forecast-base bridge (revenue) | pass | actuals 4006m vs SEC annual 4006m (0%), vs SEC TTM[ytd_bridge_annual_plus_ytd_minus_prior_ytd] 4156m (3.6%) |
| Forecast pyramid | warn | max rel diff None at exact; 0y rows |
| Terminal + EV | warn | own EV n/a vs doc n/a; max rel diff None |
| Claims bridge → equity/share | warn | own equity n/a vs doc n/a (effective vps n/a, diagnostic vps n/a) vps own n/a; leases deducted n/a (); unresolved=None; withheld=None |
| Currency/ADS/FX | pass | USD→USD, FX rate 1, ADS ratio 1 |
| Distributions (own state) | pass | state `payer_with_forecast_evidence` (multi_year_ordinary_dividend_history_conditional_hold_current_dps); own yield 0.0724; latest annual ordinary 1853m 2025-12-31 |
| Expected return (5y, partial 0.5) | warn | bear/central/bull CAGR n/a / n/a / n/a; band 0.35 (medium); effective-available=False; diagnostic-available=False; publication own `withheld` |
| Perturbations | warn | bad-direction: [] |
| Irrelevance fingerprint | pass | unchanged=True, relevant-change detected=True |

Limitations / discrepancies for this company:
- missing recorded assumption paths: ['revenue_growth', 'ebit_margin', 'cash_tax_rate', 'dep_amort_pct_revenue', 'capex_pct_revenue', 'nwc_pct_incremental_revenue', 'sbc_pct_revenue', 'share_dilution_pct']
- terminal/DCF recomputation unavailable: None
- claims bridge unavailable: valuation refused (['economic_validation_failure:implied_incremental_roic_extreme', 'vici: REIT valuation is missing/unresolved named assumptions: affo_multiple, noi_cap_rate (require positive affo_multiple <= 60 and noi_cap_rate in (0, 0.5))']); no per-share value fabricated
- claim nonoperating_assets: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- claim other_claims: recorded status unavailable_assumed_zero -- numeric 0.0 in bridge is an assumption, not a verified zero
- expected return unavailable: valuation refused (['economic_validation_failure:implied_incremental_roic_extreme', 'vici: REIT valuation is missing/unresolved named assumptions: affo_multiple, noi_cap_rate (require positive affo_multiple <= 60 and noi_cap_rate in (0, 0.5))']); no triple fabricated
- document missing_metrics (43): ['amortization_intangible', 'buybacks', 'capex', 'capex_intangible', 'content_amortization', 'content_assets_noncurrent', 'content_liabilities_current', 'content_liabilities_noncurrent', 'content_liability_change', 'content_production', 'debt_and_capital_leases', 'deferred_revenue', 'deferred_revenue_current', 'deferred_revenue_noncurrent', 'depreciation_rou', 'finance_lease_current', 'finance_lease_noncurrent', 'interest_expense_long_term', 'interest_expense_short_term', 'inventory']
- point estimate refused in doc: ['economic_validation_failure:implied_incremental_roic_extreme', 'vici: REIT valuation is missing/unresolved named assumptions: affo_multiple, noi_cap_rate (require positive affo_multiple <= 60 and noi_cap_rate in (0, 0.5))']
- valuation template refused (recorded): status=refused template=None refusal=vici: REIT valuation is missing/unresolved named assumptions: affo_multiple, noi_cap_rate (require positive affo_multiple <= 60 and noi_cap_rate in (0, 0.5)); available actuals/distributions verified, no per-share value computed

## Perturbation table (signed % change in own value/share; central 5y CAGR pp change in brackets)

| Perturbation | KO | MCD | TSM | MELI | RACE | AEM | ASML | MSFT | VICI |
|---|---|---|---|---|---|---|---|---|---|
| wacc_minus_50bp | +16.18% [1.076] | +17.13% [1.396] | +5.50% [0.2849] | +7.70% [0.4343] | +7.49% [0.2642] | +9.10% [1.073] | +5.32% [0.2477] | +10.71% [0.7909] | — |
| wacc_plus_50bp | -12.40% [-0.851] | -13.44% [-1.122] | -4.95% [-0.2564] | -6.81% [-0.3788] | -6.58% [-0.231] | -7.73% [-0.9411] | -4.77% [-0.2252] | -8.93% [-0.6656] | — |
| terminal_growth_minus_25bp | -4.43% [-0.4638] | -4.98% [-0.6146] | -0.06% [-0.009523] | -1.02% [-0.1372] | -1.59% [-0.1807] | -1.89% [-0.3571] | -1.07% [-0.16] | -2.90% [-0.374] | — |
| terminal_growth_plus_25bp | +5.05% [0.5094] | +5.61% [0.6686] | +0.06% [0.00879] | +1.08% [0.1432] | +1.69% [0.1876] | +2.05% [0.3795] | +1.13% [0.1654] | +3.17% [0.3986] | — |
| revenue_growth_minus_100bp | -4.67% [-0.3976] | -5.21% [-0.535] | -3.89% [-0.4034] | -5.38% [-0.5982] | -4.92% [-0.3839] | -5.08% [-0.8312] | -3.42% [-0.3076] | -4.15% [-0.4366] | — |
| revenue_growth_plus_100bp | +4.85% [0.404] | +5.40% [0.5433] | +4.04% [0.4067] | +5.64% [0.6069] | +5.14% [0.3844] | +5.33% [0.8437] | +3.54% [0.3082] | +4.29% [0.4428] | — |
| ebit_margin_minus_100bp_explicit_and_terminal | -3.81% [-0.2391] | -2.77% [-0.2209] | -2.33% [-0.1153] | -8.01% [-0.4348] | -3.99% [-0.1219] | -1.81% [-0.2262] | -2.79% [-0.1271] | -2.35% [-0.1687] | — |
| ebit_margin_plus_100bp_explicit_and_terminal | +3.81% [0.2384] | +2.77% [0.2204] | +2.33% [0.1156] | +8.01% [0.448] | +3.99% [0.1238] | +1.81% [0.2245] | +2.79% [0.1261] | +2.35% [0.1687] | — |
| shares_plus_5pct | -4.76% [-0.34] | -4.76% [-0.4637] | -4.76% [-0.2915] | -4.76% [-0.3943] | -4.76% [-0.1951] | -4.76% [-0.6268] | -4.76% [-0.2045] | -4.76% [-0.4329] | — |
| shares_minus_5pct | +5.26% [0.3706] | +5.26% [0.5032] | +5.26% [0.3182] | +5.26% [0.4288] | +5.26% [0.2139] | +5.26% [0.6765] | +5.26% [0.224] | +5.26% [0.4702] | — |
| fx_plus_minus_10pct | n/a | n/a | — | n/a | — | n/a | — | n/a | — |
| dividend_yield_minus_50bp_hypothetical_on_own_yield | +0.00% [-0.485] | +0.00% [-0.3908] | — | — | +0.00% [-0.5993] | +0.00% [-0.3483] | +0.00% [-0.6363] | +0.00% [-0.4373] | — |
| dividend_yield_plus_50bp_hypothetical_on_own_yield | +0.00% [0.4759] | +0.00% [0.3852] | — | — | +0.00% [0.5847] | +0.00% [0.3439] | +0.00% [0.6196] | +0.00% [0.43] | — |
| fx_usd_per_reporting_plus_10pct | — | — | +10.00% [1.094] | — | +10.00% [0.8917] | — | +10.00% [0.9986] | — | — |
| fx_usd_per_reporting_minus_10pct | — | — | -10.00% [-1.18] | — | -10.00% [-0.9735] | — | -10.00% [-1.095] | — | — |
| dividend_yield_plus_minus_50bp | — | — | n/a | n/a | — | — | — | — | — |
| all_perturbations | — | — | — | — | — | — | — | — | n/a |

Directions expected: WACC↑→value↓; terminal/revenue growth↑→value↑; margin↑→value↑; shares↑→value/share↓; FX (USD per reporting)↑→USD value↑ (USD price held fixed); yield↑→return↑ (value unchanged).

## Refused and diagnostic-only valuations (no fabricated per-share value)

- **TSM**: refused=False, authoritative_withheld=True, status='conditional_on_unresolved_claims', published=n/a, diagnostic/conditional=157.5; refusal reasons: ['unbounded_claim:short_term_investments', 'unbounded_claim:minority_interest', 'unbounded_claim:preferred_stock', 'economic_validation_failure:unsubstantiated_capex_pct_revenue_departure', 'unbounded_senior_claims_point_estimate_refused', 'economic_validation:unsubstantiated_capex_pct_revenue_departure', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible', 'forecast_not_economically_supported']
- **MELI**: refused=False, authoritative_withheld=True, status='conditional_on_unresolved_claims', published=n/a, diagnostic/conditional=1027; refusal reasons: ['unbounded_claim:minority_interest', 'unbounded_senior_claims_point_estimate_refused', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible']
- **RACE**: refused=False, authoritative_withheld=True, status='conditional_on_unresolved_claims', published=n/a, diagnostic/conditional=119; refusal reasons: ['unbounded_claim:short_term_investments', 'unbounded_claim:lease_claim', 'unbounded_claim:preferred_stock', 'unbounded_senior_claims_point_estimate_refused', 'financial_statements_not_reconciled', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible']
- **AEM**: refused=False, authoritative_withheld=True, status='conditional_on_unresolved_claims', published=n/a, diagnostic/conditional=267.9; refusal reasons: ['unbounded_claim:short_term_investments', 'unbounded_claim:minority_interest', 'unbounded_claim:preferred_stock', 'economic_validation_failure:implied_incremental_roic_extreme', 'unbounded_senior_claims_point_estimate_refused', 'economic_validation:implied_incremental_roic_extreme', 'financial_statements_not_reconciled', 'conditional_valuation_not_publishable_as_point_estimate', 'valuation_not_financially_defensible', 'forecast_not_economically_supported']
- **VICI**: refused=True, authoritative_withheld=True, status='refused', published=n/a, diagnostic/conditional=n/a; refusal reasons: ['economic_validation_failure:implied_incremental_roic_extreme', 'vici: REIT valuation is missing/unresolved named assumptions: affo_multiple, noi_cap_rate (require positive affo_multiple <= 60 and noi_cap_rate in (0, 0.5))']

## Hand-verified expected-return examples

- **KO (overvalued (price > value))**: price/value gap -0.3569 (fraction), ratio_now P/(V×mult)=1.555, EV-rollforward factor(5y)=1.146, share multiplier=0.995, future intrinsic=69.44, ratio_future (partial 0.5)=1.278, end price=88.71, price total=-0.05693, distribution total (own yield×5, simple)=0.1082, central total=0.05125 → CAGR 0.01005. Bear/bull use multipliers 0.7/1.3 at the same convergence.
- **AEM (undervalued (price < value))**: price/value gap 0.5623 (fraction), ratio_now P/(V×mult)=0.6401, EV-rollforward factor(5y)=1.226, share multiplier=0.9851, future intrinsic=322.3, ratio_future (partial 0.5)=0.82, end price=264.3, price total=0.5417, distribution total (own yield×5, simple)=0.0423, central total=0.584 → CAGR 0.09636. Bear/bull use multipliers 0.5/1.5 at the same convergence.

## Summary of discrepancies and caveats

- **TSM / annual_extraction_vs_history [warn]**: revenue: warn (ann n/a vs hist n/a, diff n/a); operating_income: warn (ann n/a vs hist n/a, diff n/a); net_income: warn (ann n/a vs hist n/a, diff n/a); pretax_income: warn (ann n/a vs hist n/a, diff n/a); income_tax_expense: warn (ann n/a vs hist n/a, diff n/a); cash_taxes_paid: warn (ann n/a vs hist n/a, diff n/a); depreciation_amortization: warn (ann n/a vs hist n/a, diff n/a); capex_tangible: warn (ann n/a vs hist n/a, diff n/a); operating_cash_flow: warn (ann n/a vs hist n/a, diff n/a); cas
- **TSM / actuals_bridge_to_sec_revenue [warn]**: doc_actuals_revenue_m=3809054.0
- **TSM / currency_ads_fx [warn]**: rel_ads_shares=None; reporting_mismatch=True; ads_status=verified_from_annual_filing_cover_ads_disclosure
- **TSM / shareholder_distributions [warn]**: state=payer_insufficient_forecast_evidence yield=None
- **MELI / currency_ads_fx [warn]**: rel_ads_shares=0.0; reporting_mismatch=False; ads_status=fallback_one_no_market_cross_check
- **MELI / shareholder_distributions [warn]**: state=payer_insufficient_forecast_evidence yield=None
- **AEM / currency_ads_fx [warn]**: rel_ads_shares=0.002870557955987496; reporting_mismatch=False; ads_status=fallback_one_no_market_cross_check
- **ASML / actuals_bridge_to_sec_revenue [warn]**: doc_actuals_revenue_m=39473.5; diff_pct_actuals_vs_annual=20.83490218046793
- **ASML / capital_claims_bridge [warn]**: max_rel_diff=0.0; debt_diff_pct_vs_sec_sum=38.304220091552985
- **VICI / forecast_pyramid [warn]**: 
- **VICI / terminal_and_enterprise_value [warn]**: 
- **VICI / capital_claims_bridge [warn]**: debt_diff_pct_vs_sec_sum=None
- **VICI / expected_return [warn]**: publication=withheld; effective_available=False; diagnostic_available=False
- **VICI / perturbations [warn]**: 

Caveats: (1) Forecast-base actuals are trailing-twelve-months snapshots ending at the latest interim period, a different period from the SEC annual at the filing report date. Our own SEC TTM reconstruction (YTD bridge: annual + current YTD - prior YTD) reproduces the recorded TTM actuals for the US filers in the selected set (per-metric diffs in JSON); annual-only 20-F/40-F filers (ASML/TSM/RACE/AEM) have no distinct TTM in companyfacts, so the bridge passes only via the SEC annual where the doc anchor is annual, and is flagged warn where it is not -- not hidden. IFRS filers are extracted from ifrs-full with the reporting-currency unit preferred (TSM TWD over its USD convenience units; RACE EUR). (2) Recorded claims include FMP-alternative amounts (e.g. nonoperating assets) that are not in SEC companyfacts; bridge arithmetic is verified given recorded claims, and missing_unresolved/unavailable_assumed_zero/incomplete claims are flagged, never treated as verified zeros. (3) Cached research docs contain no integrated expected-return row; expected returns above are independent recomputations. Where authoritative fields are withheld (TSM/MELI/RACE/AEM) only the diagnostic triple exists and `effective_expected_return_available=false` in JSON; fully refused VICI has no triple at all. (4) FX/ADR cross-checks are identities among recorded amounts (claims cash/SEC annual cash, profile/ci revenue ratio, reciprocal rate, claims-shares x ADS-ratio vs SEC ordinary shares): they verify internal translation consistency, not the market FX rate itself. TSM ci metadata reporting_currency=USD vs TWD amounts is flagged as a discrepancy, not normalised away (its 2022-2024 history is USD-converted from companyfacts USD units while 2025 ci.actuals are TWDm; the matched companyfacts body contains no 2025 annual records at all -- 2024 supplementary cross-check per unit is in JSON). MELI consolidated USD statements already translate ARS/BRL subsidiaries; local-currency segment re-translation cannot be independently reproduced from consolidated companyfacts. (5) REIT VICI valuation is refused (missing affo_multiple/noi_cap_rate) and recorded as such; O/UNH/DG/NOV final-cohort docs exist but are outside this 9-company selection (re-run with --tickers to extend).

