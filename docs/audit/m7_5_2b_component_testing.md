# Milestone 7.5.2B — Isolated component execution and mandatory tests (WP13/WP14)

Date: 2026-12-28. Script: `docs/audit/m7_5_2b_component_testing.py`; machine-readable results: `docs/audit/m7_5_2b_component_testing_results.json`. All offline component runs made **0 external calls, 0 AI calls, €0.00**; each isolated stage ran in ~0.22–0.31 s (well below 5 s).

## 1. Isolated production stage demonstrations

| Command (isolated, frozen evidence) | Production function | Expected | Actual (recorded) | Time / calls |
|---|---|---|---|---:|
| `INVEST_OFFLINE=1 uv run python scripts/dev.py run-stage --stage financial-reconciliation --ticker MSFT --evidence .cache/reports/research/msft.json --offline --mode recompute` | `invest.analysis.financial_reconciliation.reconcile_financial_statements` | Grade A, liabilities directly verified, independent ready | `balance_sheet_grade=A`, `liability_reconciliation.status=directly_verified`, `independent_reconciliation_ready=true`; validation pass | 0.31 s wall / 0.25 s stage; 0 external / 0 AI / €0 |
| `INVEST_OFFLINE=1 uv run python scripts/dev.py run-stage --stage capital-claims --ticker NVDA --evidence .cache/reports/research/nvda.json --offline --mode recompute` | `assess_capital_claims` | Financial debt verified (not liabilities); minority/preferred resolved; short-term investments verified; bridge ready | debt `directly_verified`; minority `explicitly_zero`/economically applicable evidence; preferred `explicitly_zero`; short-term investments `directly_verified` (marketable securities 51,951m); `unresolved_priority_claims=[]`; equity bridge ready | 0.29 s wall / 0.22 s stage; 0 / 0 / €0 |
| `INVEST_OFFLINE=1 uv run python scripts/dev.py run-stage --stage equity-bridge --ticker ADBE --evidence .cache/reports/research/ADBE_72g.json --offline --mode recompute` | `assess_capital_claims` equity bridge | Bridge ready, claims resolved, no double counting | `ready=true`; debt 6,210m; cash/investments 6,595m; missing claims `[]`; double-count controls recorded; validation warning only for non-applicable restricted/lease controls | 0.28 s wall / 0.22 s stage; 0 / 0 / €0 |
| `INVEST_OFFLINE=1 uv run python scripts/dev.py run-stage --stage reit-financials --ticker O --evidence .cache/invest/analyze/o/analysis.json --offline --mode recompute` | `invest.analysis.specialized_financials.extract_reit_ffo_affo` | Annual FFO/AFFO extracted and reconciled | FFO 3,860.3m; AFFO 3,885.9m; FFO/share 4.25; AFFO/share 4.28; reconciliation `reconciled` (computed 3,860.323m, residual 0.023m); validation pass | 0.27 s wall / 0.22 s stage; 0 / 0 / €0 |

Each demonstration is independently runnable from frozen evidence and does not invoke research, forecasts, valuation or portfolio optimization.

## 2. Mandatory 24 hand-solvable regression/metamorphic tests (WP14)

Command: `scripts/run-tests.sh uv run python -m unittest tests.analysis.test_m7_5_2b_reconciliation_claims` → **24 tests OK (0.01 s)**. Coverage map:

1. Directly disclosed total liabilities reconcile → grade A.
2. Independently reconstructed liability subtotals reconcile → grade B (`independently_derived`, not identity).
3. Identity-derived liabilities cannot verify their own identity → grade D, circular check, not independent.
4. Missing liability observation does not become zero → missing/unresolved, value `None`.
5. Authorized but unissued preferred shares create no deduction → explicit zero evidence, no bridge deduction.
6. Outstanding preferred shares reduce common equity appropriately → deducted once.
7. Minority interest deducted once where applicable → NCI subtracted once from consolidated total equity.
8. Parent-attributable and consolidated scope remain distinct → parent+NCI=total check; equity basis recorded.
9. Financial debt subtotal not added to its own components → bridge has total debt once; component check reconciles.
10. Absent financial debt cannot be replaced by total liabilities → debt missing, liabilities tagged presentation-only.
11. Combined cash and investments not counted twice → combined added once, components not added again.
12. Restricted cash not treated as unrestricted excess cash → restricted cash separate/excluded.
13. Lease liabilities not deducted twice → included-in-debt and US GAAP operating-lease treatments both avoid double deduction.
14. Stale observations cannot silently override current disclosures → stale claim remains unresolved, blocks FCFF.
15. Multiple immaterial claims can become material in aggregate → individual <15% but aggregate >15% flagged.
16. Increased unresolved liabilities cannot increase conservative common equity value → floor decreases with verified senior claim, becomes `None` with unresolved claim.
17. Consistent currency translation preserves economic valuation → FX treatment verified; same bridge/ratios across currencies.
18. Incorrect financial scale is rejected → text extractor requires millions scale; 1000× error is material difference.
19. Unbounded material claims prevent authoritative publication → bridge not ready, conditional valuation withheld.
20. Justified immaterial claim preserves explicit disclosure → `already_included_elsewhere` retained with evidence basis, not counted as missing.
21. Missing eligibility status never grants portfolio authorization → missing legacy publication field → not publishable; empty doc no valuation.
22. Bank readiness does not depend on industrial capex → bank cash-flow/specialized ready without capex/D&A.
23. REIT method readiness requires appropriate evidence → without FFO not ready; with reported FFO/AFFO ready; FFO/AFFO extraction/reconciliation verified.
24. Identical production and isolated execution produce equivalent financial conclusions → `run_stage financials` matches direct production component status/grade/readiness, zero external/AI.

## 3. Additional evidence execution

- Independent accuracy verification: `INVEST_OFFLINE=1 uv run python docs/audit/m7_5_2b_financial_accuracy.py` → 6/6 cases match; 9.0 s for six companies' recovery/verification; 0 external/AI calls.
- Existing component regressions: `tests.statements.test_m7_5_2_inline_statements`, `tests.analysis.test_m7_5_2_translation`, `tests.dev.test_stages` pass after updating the legacy expected basis name to the new reconciliation hierarchy (`identity_only_derivation`).
- Full offline suite run once at acceptance (see final milestone summary).
