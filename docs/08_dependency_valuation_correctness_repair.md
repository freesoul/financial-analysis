# Integration Correctness Repair: Dependencies, Signs, Shared-Factor Transmission and Cost of Capital

> **M7.1 preliminary corrections notice:** scenario factor-direction/company-outcome labeling, point-in-time FX/price and cross-listing integrity, and direct disclosed filing sensitivities (XOM Brent upstream after-tax sensitivity) are documented in `docs/09_portfolio_risk_and_stress_testing.md`. The XOM values in this document predate that correction; latest values are in `docs/audit/wp_a_dependency_results_v2.json` and `docs/audit/m7_1_preliminary_corrections.json`.

**Date:** 2026-12-22. Follow-up to review of commits `4836221` and `7cc745e`; Milestone 7.1 was not started.

## 1. Dependency deduplication and lifecycle

**Defect:** graph compilation kept qualitative edges over accepted quantitative refinements when duplicate keys had equal source/evidence rank (XOM `brent_to_operating_profit_deterministic_method_e`, DAL `premium_demand_revenue_deterministic_method_e`, TSM foundry-demand and FX edges); scenario value changes in the pre-repair artifact were generic overlays rather than dependency transmission.

**Repair:** quantitative refinements replace qualitative routes (`quantitative_refinement`), union/reconcile evidence and provenance, and preserve alternatives/overlap/isolated classifications. Lifecycle counts now distinguish discovered, validated, quantified, compiled active, affecting financial statements, and actually affecting valuation (only when scenario audit confirms the dependency schedule with generic overlays held at zero). Shared-factor reuse verifies quantitative transmission, not registry-ID matching.

## 2. Economic direction and sign correctness

Canonical direction (`src/invest/dependencies/direction.py`) uses `-1/0/+1` plus `positive/negative/unknown/ambiguous`, normalizes numeric/string equivalence, and never defaults missing direction to favorable. Factor shock, affected-variable direction, accounting sign and operating-profit/FCFF impact are separated; deterministic method-E expense → profit sign inversion is fixed. Monotonicity tests cover fuel cost → airline profit, producer price/demand → revenue, opex → EBIT, borrowing cost → interest, capex → immediate FCFF, hedging and zero shocks; TSM TWD/USD remains explicitly ambiguous/unquantified.

## 3. End-to-end shared-factor verification

Command: `PYTHONPATH=src python3 -m invest analyze XOM,DAL,TSM --research-depth standard --budget 1.0 --cache-dir /tmp/kilo/wp_a_dependency2 --format json --output docs/audit/wp_a_dependency_results_v2.json --report docs/audit/wp_a_dependency_report_v2.md` (pre-repair JSON archived as `docs/audit/wp_a_dependency_results_v2_pre_repair.json`; 39 calls/36 cached, ≈€0.038 incremental, zero errors).

Isolated factor paths with generic overlays held at zero:

- **XOM base $113.53** (beta 0.5697 raw 0.3376; WACC 7.44%; terminal share 67.1%; 1 quantitative edge actually affecting valuation). Brent +25% → operating profit +$872.28m annualized → year-1 FCFF +$628.04m → value +$0.2056/share.
- **DAL base $75.17** (beta 0.9888; WACC 8.65%; 2 quantified/compiled, 1 actually exercised). Brent +25% → operating profit −$1,385.65m → year-1 FCFF −$1,039.24m → value −$2.1357/share.
- **TSM base $110.68** (beta 2.1521; WACC 14.18%). Foundry demand down-cycle → revenue −TWD 19,045.27m → year-1 FCFF −TWD 94.82m → value −$0.0418/share after TWD/ADS translation. TWD/USD FX remains qualitative. Generic overlay scenario effects are labeled non-dependency and not counted as transmission.

## 4. Cost of capital reliability and XOM attribution

XOM's negative provider beta −0.3745 (WACC 3.66%, terminal share 91%, narrow WACC-growth spread) was replaced with multi-window monthly/daily regressions plus a five-peer bottom-up blend (raw 5y 0.337; own weighted 0.428; final 0.570). Beta candidates, peer provenance, reliability status, non-clamped uncertainty ranges, country-risk proxy consistency warnings and explicit WACC-terminal refusal gates are published. Attribution (`docs/audit/xom_cost_of_capital_attribution.json`, script `.py`): previously audited $122.59 → pre-repair $483.12 was +$359.22 cost of capital (99.6%), −$3.50 terminal, +$4.81 forecast/method; previously audited → repaired $113.53 was −$11.95 cost of capital, −$3.50 terminal, +$6.39 forecast/method.

## 5. Verification

Full suite at the time passed 299 tests; Ruff clean; Pylint 10.00/10. Live-AI repair spend ≈€0.18 within the €2 cap; no subscriptions purchased. Portfolio snapshot/as-of accounting fixes are covered in `docs/07_portfolio_inventory.md`.
