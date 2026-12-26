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
