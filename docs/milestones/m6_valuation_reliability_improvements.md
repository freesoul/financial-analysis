# Valuation Reliability Improvements

> **Correction notice (2026-12-22):** Dependency/direction, robust beta, shared-factor transmission and XOM cost-of-capital defects in the original Work Package A were repaired and superseded by `docs/milestones/m7.1_dependency_valuation_correctness_repair.md`. The final repaired artifact is `docs/audit/wp_a_dependency_results_v2.json`; pre-repair evidence is archived in `docs/audit/wp_a_dependency_results_v2_pre_repair.json`.

**Date:** 2026-12-22
**Scope:** Work Package A (targeted valuation reliability) and Work Package B (Milestone 7.0 read-only portfolio inventory). No optimization, allocation recommendations, trading or Milestone 7.1 implementation.

## A1. ASML valuation discrepancy

Independent reconstruction (`docs/audit/asml_investigation.py` / `asml_investigation_results.json`) reproduced the original DCF and attributed the gap to a stale annual anchor (effect +$55.37), noisy short-window beta 2.131 → Blume 1.758 (+$45.00), guidance-aware growth (+$7.41) and TTM operating margin (+$11.24). Evidence-grounded value rises to roughly **$425** (sensitivity ~$350–$600), still well below the $1,408.56 market price. Generalized fixes: **6-K interim/TTM** extraction for foreign filers, Blume beta shrinkage for short-window fallbacks, and guidance evidence in generic context. No assumptions were fitted to the market price.

## A2. AI stability

The first stability implementation differed from the primary pipeline (missing history/claims context and economic validation), shifting Visa's stability mean; this was fixed. Updated 5-run results: primary values aligned or flagged (`primary_outside_stability_range`) with material AI instability lowering confidence and blocking allocation eligibility. Deterministic terminal assumptions are held fixed for stability and evaluated by separate sensitivity (`docs/audit/wp_a_stability_attribution.json`). Incompatible theses are never averaged.

## A3. Generic dependency research verification

Live runs on XOM/DAL/TSM (`docs/audit/wp_a_dependency_results_v2.json`, report `docs/audit/wp_a_dependency_report_v2.md`) completed with zero errors after predecessor-filer resolution, TSM 20-F text/currency/ADS fixes and 6-K quarter-column correction:

- **XOM:** price $155.90, base $483.12 (preliminary A; later repaired to $113.53 after beta/WACC/direction repairs in docs/08), 3 accepted edges including a quantitative Brent → operating profit method-E route.
- **DAL:** price $82.21, base $60.54 (preliminary; later repaired to $75.17), 4 edges including Brent → operating expense/profit and premium demand → revenue.
- **TSM:** reporting TWD, FX 33.14 TWD/USD, verified 5:1 ADS ratio, price $358.04, base $96.22 (preliminary; later repaired to $110.68), 4 edges including foundry demand → revenue and TWD/USD → operating profit.

Method-E fallback is labelled as an explicit assumption range (company-scale proxy × 0–1% per factor unit, base 0.1%), not a disclosed coefficient. All three are eligible for supervised risk research but not valuation-driven allocation.

## A4–A6. Data access, eligibility and limits

- **International interim data:** generic 6-K exhibit parser + annual/YTD TTM bridge; ASML Q3 2026 and NVO Q3 2026 verified.
- **FMP/provider diagnostics:** HTTP 429 was plan quota exhaustion (250 calls/day), with some endpoints returning HTTP 402 entitlement errors; quota negative cache extended to 1800s and profile quota failure circuit-breaks subsequent FMP calls. SEC/EODHD/FRED fallbacks remained usable. Minimum useful paid addition considered: FMP Starter + existing EODHD Historian (~$48.99/mo); not purchased.
- **Eligibility statuses:** `research_available`, `financially_reconciled`, `valuation_available`, `conditional_valuation`, `eligible_for_portfolio_risk_analysis`, `eligible_for_valuation_driven_allocation`, `manual_review_required`. Missing analyst consensus is not required for independent valuation; it only removes an external cross-check.

## B. Milestone 7.0 portfolio foundation

Read-only, provenance-preserving multi-account/multi-currency inventory and accounting foundation with reconciliation, exposures and optional analysis enrichment (details in `docs/milestones/m7.0_portfolio_inventory.md`).

**Verdict:** generic-pipeline reliability defects are attributed/corrected; valuations remain conditional prototypes for several companies and require manual review. Portfolio inventory is ready as a read-only foundation, not an optimizer/allocation engine.
