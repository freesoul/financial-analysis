# Milestone 7.5.2 — Acceptance

Date: 2026-12-25. Branch: `feat/financial-data-acquisition` (from main including `21011d4`). All live acquisition used free public sources; live AI calls: **0**, AI spend **€0.00** of the €0.50 allowance. Private issuer matrix: gitignored `.cache/audit/m7_5_2_issuer_inventory.json`. Sanitized aggregates: `docs/audit/m7_5_2_portfolio_coverage.json`.

## 1. Acceptance objectives

| Objective | Target | Result | Status |
|---|---|---|---|
| Research-eligible NAV with usable financial statements | ≥80% | **88.57%** strict usable packages (41/48 issuers); 94.54% NAV with statement availability including one partial legacy package | Met |
| Research-eligible issuers with usable financial statements | ≥70% | **41/48 = 85.4%** strict usable; 44/48 = 91.7% with annual statements | Met |
| Material improvement in annual/interim coverage | Material | Baseline 24/55 rows with statements; after: 44/48 annual, 34/44 latest interim, 42/44 five-year annual history, 33/44 TTM | Met |
| No known material incorrect observations in independently inspected cases | Required | 5/5 primary-document cases + WPC TTM case match; disagreements `[]`; TTM concept-mixing defect fixed | Met |
| No unsupported currency/share-ratio assumptions | Required | ADBE/NFLX/AMZN domestic ordinary shares not penalised; ASML/RACE cross-listed ordinary shares FX-only; TSM/NVO verified disclosed ratios; NVO low fallback rejected until cover verified; LDO ambiguous blocked | Met |
| No unexplained loss of valid financial evidence | Required | Shared caches preserved; 23 of 31 missing rows recovered from existing caches; stale AEM 2012 cache replaced with 2025 40-F | Met |
| No future-information leakage | Required | Point-in-time filters by period/availability; inline extraction rejects post-cutoff periods; saved analysis `as_of` aligned with cutoff; tests | Met |
| No fabricated values / no weakened safeguards | Required | Missing stays missing; derived values labelled with basis; material identity differences flagged without plugs; translation/claim-bound gates remain | Met |
| Independently executable acquisition/extraction components | Required | `acquire-financials`, `run-stage --mode {inspect,validate,recompute}`, focused tests; 0 external/AI calls offline; isolation test patches unrelated stages | Met |

Remaining misses are quantified in `m7_5_2_financial_coverage.md`: 4 operating issuers (5.46% NAV) — public source/format/access issues, not paid-provider entitlements.

## 2. Answers to the milestone questions

1. **Why did the original 31 companies lack financial information?** 17 had compatible statements cached under a canonical ticker/CIK but their broker-local WKN/alias was not linked to the canonical issuer (missing identity/cross-listing reuse); 6 were duplicate broker/listing rows of issuers already covered elsewhere (Alphabet, Amazon, Broadcom, MercadoLibre, NVIDIA, Netflix); 3 had a public route never attempted (BNP and Rolls-Royce non-SEC ESEF/issuer IR; W.P. Carey SEC compact-name/filing route); 1 was a misclassified non-operating fund (`C3M`); 1 was a stale cache (AEM 2012 20-F, refreshed with 2025 40-F); 4 had genuinely unavailable/unstructured/ambiguous public sources (Rheinmetall PDF-only, Hermès F-6-only/no machine-readable ESEF, Leonardo fuzzy SEC collision rejected/no verified structured source, NOVATEK inaccessible Russian source).

2. **How many were resolved from existing caches?** 23 of the 31 rows: 17 distinct newly-covered operating issuers plus 6 duplicate listings of already-covered issuers. One of those 23 (AEM) was stale and was replaced by a fresh 40-F.

3. **How many were resolved through new public acquisition?** 3 new issuers (BNP Paribas, Rolls-Royce, W. P. Carey) plus 1 stale-cache refresh (AEM 2025 40-F): 4 successful issuer-level acquisitions, 0 full company analyses, 0 AI calls, free public sources only.

4. **Which financial observations were recovered?** Core income/balance/cash-flow statements for all successful acquisitions: BNP revenue 51,223m, operating income 16,296m, net income 12,858m, OCF 46,571m, cash 204,833m, debt 208,401m (securities 173,933m + subordinated 34,468m), assets 2,792,981m, liabilities 2,660,808m, equity 132,173m, customer deposits 1,075,564m, customer loans 897,358m, derived shares 1,188.05m; Rolls-Royce revenue 21,207m, operating income 4,468m, net income 5,836m, OCF 4,565m, capex 621m, cash 6,244m, debt 4,272m, assets 38,115m, liabilities 35,362m, equity 2,753m, derived shares 8,448.08m; W.P. Carey annual revenue 1,716.485m, operating income 796.079m, net income 466.359m, OCF 1,282.319m, cash 155.329m, assets 17,990.232m, liabilities 9,856.09m, equity 8,118.257m, minority 15.885m, debt 8,722.69m, decisive TTM revenue 1,828.421m / net income 650.96m / OCF 1,243.205m; AEM refreshed FY2025 40-F complete/reconciled. Existing cache recovery additionally recovered statements for 17 distinct issuers (many 5-year annual histories and interim/TTM packages) once canonical identity matched.

5. **Which companies remain genuinely unsupported?** Four (5.46% of research-eligible NAV): Rheinmetall (public PDF-only annual report, ESEF directory unreachable — unsupported format/source access), Hermès/RMS (SEC F-6 only, no financial statement facts; non-SEC report not machine-readable via available route), Leonardo/LDO (SEC fuzzy collision rejected; no verified structured non-SEC source), NOVATEK (non-SEC Russian source inaccessible/absent; 0% NAV).

6. **What percentage of research-eligible NAV now has sufficiently complete financial statements?** **88.57%** using strict package completeness (41/48 issuers = 85.4%); **94.54%** when including statement availability and the single partial legacy package (93.49% available + 1.05% partial). 44/48 issuers have annual statements; 34/44 matched packages have latest interim statements; 33/44 have TTM; 42/44 have five-year annual history.

7. **How many existing valuation blockers were resolved?** All **3** FX/ADS translation refusals (NFLX, AMZN, ADBE) were resolved; the previous **5** publishable valuations remain publishable; all **8/8** previously cached full analyses are publishable under the corrected component calculation; the integrated portfolio now shows **10 publishable valuations** (previous 5 + 3 corrected FX/ADS + 2 additional cached full analyses recovered via identity reuse/revalidation; 46.26% NAV), expected-return availability 10. Allocation eligibility remains 0 because separate gates (peer/management/specialist evidence, unresolved claims) are unchanged. Remaining valuation blockers: 38/48 issuers (mostly statements-only issuers without forecasts/valuations, three strict partial packages, four missing-research issuers).

8. **Can financial extraction now be developed and tested independently?** Yes. `scripts/dev.py acquire-financials`, `scripts/dev.py run-stage --stage {financials,debt,cash-flow,valuation_eligibility,expected_return} --mode {inspect,validate,recompute} --offline`, and focused unittest modules run from recorded inputs with 0 external calls and 0 AI calls; the isolation test patches research/valuation/optimization to fail if invoked. All mandatory demonstrations are recorded with commands, inputs, production functions, outputs, times and costs in `m7_5_2_component_testing.md`.

9. **What additional data access would materially improve coverage?** Not a paid subscription: the remaining gaps are public-source accessibility/structure. Accessible ESEF XBRL or issuer IR XHTML for Rheinmetall/Hermès/Leonardo and a public route for NOVATEK would add the remaining 4 issuers; additionally, a PDF-to-structured extraction capability (or official XBRL packages where only PDF is linked) would address Rheinmetall. Existing free SEC/issuer-hosted sources cover all acquired names.

10. **What should the next research improvement milestone prioritize?** (a) Upgrade legacy statements-only packages with incomplete current observations (missing revenue in two legacy packages, missing balance/cash fields in one) and add structured non-SEC extraction for PDF-only issuers; (b) acquisition of interim/half-year reports and TTM for non-SEC annual-only issuers; (c) propagate verified statement completeness into peer/forward-input coverage so publishable valuations can move toward allocation readiness; do not begin 7.5.3/8 or new optimization methodologies in this milestone.

## 3. Deliverables and verification

- Specification: `docs/02_development_plan/milestone_7.5.2.md`.
- Audit reports: `m7_5_2_acquisition_root_causes.md`, `m7_5_2_financial_coverage.md`, `m7_5_2_financial_accuracy.md`, `m7_5_2_component_testing.md`, this acceptance; machine-readable `m7_5_2_portfolio_coverage.json`, `m7_5_2_financial_accuracy_results.json`, `m7_5_2_component_testing_results.json`.
- Targeted/full regression results, ruff/pylint and baseline-failure accounting are reported in the final milestone summary; existing baseline artifacts and caches were preserved.
