# Integration correctness repair: dependency lifecycle, economic signs, shared-factor transmission and cost of capital

> **M7.1 preliminary corrections notice (2026-12-22):** scenario factor-direction/company-outcome labeling, point-in-time FX/price and cross-listing integrity, and direct disclosed filing sensitivities (XOM Brent Upstream after-tax sensitivity) are documented in `docs/09_portfolio_risk_and_stress_testing.md`. The XOM listed valuation in this repair document predates the disclosed-sensitivity and scenario-label corrections; the latest values are in `docs/audit/wp_a_dependency_results_v2.json` and `docs/audit/m7_1_preliminary_corrections.json`.

Date: 2026-12-22. This repair follows an independent review of commits `4836221` and `7cc745e` and the recorded `docs/audit/wp_a_dependency_results_v2.json` artifact. Milestone 7.1 was not started.

## 1. Dependency deduplication and lifecycle

**Confirmed defect:** graph compilation keyed duplicate relationships by cause/effect/mechanism/financial line and kept the qualitative edge over a quantitative refinement because both had equal source/evidence rank and the qualitative edge ID sorted first. Recorded examples included XOM `brent_to_operating_profit_deterministic_method_e`, DAL `premium_demand_revenue_deterministic_method_e`, and TSM `foundry_customer_demand_deterministic_method_e` / `twd_usd_fx_deterministic_method_e`; the qualitative routes survived while the quantitative refinements disappeared from the compiled calculation. XOM/DAL/TSM scenario value changes in the pre-repair artifact were generic overlays rather than dependency-schedule transmission.

**Repair and semantics:**

- `src/invest/dependencies/graph.py` now distinguishes:
  - `duplicate_relationship` (same relationship/estimate),
  - `quantitative_refinement` (qualitative route refined by a quantitative estimate),
  - `alternative_estimate` (competing quantitative estimates reconciled to the more specific/evidence-supported estimate),
  - `overlapping_economic_effect` (explicit overlap-group all-in/component/hedge reconciliation).
- The retained quantitative refinement receives the union of supporting evidence IDs and a `calculation_audit.reconciliation` record naming superseded edge IDs and relationships. Dropped-edge provenance (method, sensitivity, evidence, audit) remains in `duplicates_removed`; overlap drops remain in `overlap_resolutions`. Raw evidence/import provenance is not deleted.
- The deterministic method-E edge remains explicitly `assumption`/`E_explicit_assumption_range` with its assumption inputs and `validated_assumption` status. It is used only in named dependency-scenario schedules; it is not promoted into the base/central forecast (the base forecast remains the independent forecast path).
- Reporting now distinguishes lifecycle stages per edge and per company:
  `discovered → validated → quantified → compiled active → actually affecting financial statements → actually affecting valuation`.
  `affects_valuation` is only true after the actual valuation scenario audit confirms the dependency schedule was applied with generic overlays disabled. Generic overlays are labeled `dependency_only=false`.
- Shared-factor verification no longer treats matching registry IDs as proof of quantitative transmission. `quantitative_valuation_transmission_reused_across_companies` is computed from compiled active quantitative edges that actually affected financial statements and valuation through dependency schedules.

## 2. Economic direction and sign correctness

**Confirmed defects:**

- Deterministic method-E conversion around the old lines 259–265 tested `str(direction).lower() == "positive"`; canonical numeric `-1` therefore fell into the `else` branch and was flipped to `"positive"` when converting an operating-expense exposure to operating profit. This inverted the Brent → DAL fuel-expense → operating-profit effect.
- Direction handling mixed numeric `-1/+1` and strings `positive/negative`, accepted missing/unrecognized values too permissively, and did not distinguish affected-variable direction, accounting sign, and resulting operating-profit/FCFF direction.
- AI payloads sometimes returned negative directions for demand/price/cost exposures, and missing/uncertain mechanisms could have been defaulted favorably.

**Repair (canonical model in `src/invest/dependencies/direction.py`):**

- One canonical representation: `direction ∈ {-1, 0, +1}` with explicit `direction_status ∈ {positive, negative, unknown, ambiguous}`. Numeric `-1` and `"negative"` are identical; missing is `unknown` (0); unrecognized is `ambiguous` (0). No favorable default is inferred.
- Four dimensions are exposed on every edge/contribution:
  - underlying factor shock direction (applied at scenario simulation),
  - affected-variable direction (canonical edge direction for a positive factor change),
  - accounting sign (+1 revenue/profit/income; -1 expenses, capex, interest expense, NWC uses),
  - operating-profit/FCFF impact direction (`affected × accounting sign`).
- Generic economic monotonicity rules reconcile known errors with recorded provenance: higher input cost increases operating expense; higher fuel cost reduces operating profit unless explicitly offset; higher realized selling price increases producer operating profit at unchanged volume; higher demand increases revenue where capacity/pricing permit; higher borrowing cost increases interest expense; capex is an outflow. Full hedging/offset mechanisms and explicit “net direction not established” mechanisms remain unknown/ambiguous rather than favorable. Unknown/ambiguous quantitative proposals are rejected; qualitative edges retain direction 0 and transmission skips numerical impact with an explicit note.
- Transmission honors `hedge_coverage`: full hedging removes the covered direct exposure; partial hedging scales the residual. Unknown directions never produce numerical deltas.

**Monotonicity/regression tests (`tests/test_reliability_repairs.py`):** higher fuel costs reduce airline profit (positive/negative/zero shocks); higher producer selling price increases revenue; higher demand increases revenue; higher operating expenses reduce EBIT; higher borrowing costs increase interest expense; higher capex reduces immediate FCFF; full hedging removes exposure; unknown direction produces no favorable delta; numeric/string equivalence; deterministic expense→profit sign; deduplication refinement/alternative preservation; evidence/provenance retention; WACC-terminal refusal checks; beta reliability flags.

## 3. End-to-end shared-factor verification (real pipeline rerun)

Command: `PYTHONPATH=src python3 -m invest analyze XOM,DAL,TSM --research-depth standard --budget 1.0 --cache-dir /tmp/kilo/wp_a_dependency2 --format json --output docs/audit/wp_a_dependency_results_v2.json --report docs/audit/wp_a_dependency_report_v2.md`. Pre-repair artifact/report are preserved as `docs/audit/wp_a_dependency_results_v2_pre_repair.json` and `..._report_v2_pre_repair.md`. Result: zero errors; Final artifact AI usage 39 calls, 36 cached, €0.038023 incremental; cumulative repair live-AI testing including earlier single-company reruns/regenerations ≈€0.18, well under the €2 additional cap.

### Lifecycle counts (validated vs compiled vs actually affecting)

| Company | Discovered | Validated | Quantified | Compiled active quantitative | Affecting financial statements | Actually affecting valuation |
|---|---:|---:|---:|---:|---:|---:|
| XOM | 2 | 3 (1 superseded qualitative refinement) | 1 | 1 | 1 | 1 |
| DAL | 2 | 4 (1 superseded qualitative refinement) | 2 | 2 | 1 | 1 |
| TSM | 2 | 3 (1 superseded qualitative refinement) | 1 (FX ambiguous, stays qualitative) | 1 | 1 | 1 |

- XOM: Brent → operating profit quantitative refinement kept; jet crack spread remains qualitative; Brent is compiled and transmits. TSM FX is `ambiguous` (mechanism explicitly does not establish net direction) and does not produce a favorable/quantitative effect; foundry customer demand transmits. DAL premium-demand quantitative refinement is compiled active but no shared scenario path exercises it, so only Brent actually affects statements/valuation in this run; this is reported rather than counted as transmitted.
- Dedup records now show `quantitative_refinement: dropped qualitative → kept deterministic_method_e` with evidence merged (XOM/DAL/TSM).

### Isolated single-factor numerical paths (generic overlays held at zero)

Each path is recorded in `isolated_factor_valuations` with the factor shock, contributing edge contributions, financial-statement schedule, year-1 FCFF change and intrinsic value change:

- **XOM — Brent +25%** (`+20.8325 USD/bbl`): Brent edge → operating profit **+$872.28m** annualized (sum of four-quarter schedule; year-1 FCFF **+$628.04m**, from $27,921.28m to $28,549.32m) → value/share **$113.53 → $113.74 (+$0.2056, +0.18%)**.
- **DAL — Brent +25%**: Brent edge → operating profit **−$1,385.65m** annualized (year-1 FCFF **−$1,039.24m**, from $1,898.21m to $858.97m) → value/share **$75.17 → $73.03 (−$2.1357, −2.84%)**. The same shared Brent factor changes XOM and DAL with opposite signs and independently; no generic overlay is applied.
- **TSM — foundry customer demand down-cycle shock** (`CHIP_CYCLE_DOWN` path): demand edge → revenue **−TWD 19,045.27m** (year-1 FCFF **−TWD 94.82m**, from TWD 39,998.52m to TWD 39,903.69m) → value/share **$110.68 → $110.64 (−$0.0418, −0.04%) after TWD reporting/ADS currency translation**. (TSM TWD→USD FX remains qualitative/ambiguous and is not counted as quantitative transmission.)

Scenario value effects that are generic overlays remain labeled `generic_overlay_applied=true`, `dependency_only=false`; they are not counted as dependency transmission. The isolated simulations hold all unrelated factors and generic overlays at zero.

## 4. Cost of capital reliability and XOM attribution

**Confirmed defects:** XOM selected provider beta **−0.374473** (negative, economically implausible for sustainable integrated energy business risk), producing WACC **3.66%**, terminal-value share **91%**, and a narrow WACC-minus-growth spread (~0.66%); the prior report mislabeled provenance as FMP even when EODHD supplied a short-window beta; country-risk/country exposure basis was a domicile proxy; sensitivity output lacked an explicit WACC/terminal reliability gate.

**Repair:**

- `src/invest/analysis/acquisition.py` estimates robust beta from multiple windows: Yahoo monthly adjusted-close regressions vs SPY over 5y and 3y windows, EODHD daily 63/126/251-day windows when available (provider-limited to ~1y), provider estimate candidate, and peer 5y monthly betas from discovered peers. It records every candidate (observations, correlation, R², standard error, window), peer median, reliability classification, raw beta, selected own beta, reliability-weighted shrinkage basis, and an explicit non-clamped uncertainty range.
- XOM: raw 5y monthly beta **0.338** (59 obs, corr 0.200, medium reliability), 3y **−0.290** and provider **−0.374** retained as visible low/unreliable candidates; reliability-weighted own beta **0.428**; bottom-up peer blend (5 peers) gives final selected beta **0.570**. WACC **7.43%**, COE **7.62%**, terminal-value share **67.1%**. Uncertainty range preserved around candidates/peers and includes final selected beta (base 0.570; low −0.304, high 0.848 before final blend inclusion; final range expanded to include selected beta). No arbitrary clamp was applied; negative/noisy estimates are flagged and reliability-weighted rather than silently accepted.
- DAL: raw 5y beta 1.459 (high, corr 0.55); final selected beta 0.989 (bottom-up peers 6); WACC 8.65%, terminal share 79.3%. TSM: raw 5y beta 1.511 (high, corr 0.62); final selected beta 2.152 (bottom-up peers 6); WACC 14.18%, terminal share 49.7%.
- `src/invest/analysis/reliability.py` adds explicit checks: `narrow_wacc_minus_terminal_growth_spread`, `excessive_terminal_value_dependence`, `excessive_terminal_sensitivity` (WACC +1pp and terminal growth ±50bp relative changes from the nearest sensitivity grid cells), beta reliability status and country-risk consistency. When justified, `central_estimate_refused=true` sets valuation status `conditional_scenarios_only_wacc_terminal_unreliable`, refuses point-estimate publication/risk eligibility and publishes conditional scenarios only. Warnings remain visible when a central estimate is allowed with disclosures.
- Country-risk premium consistency: weighted CRP and exposure basis are published; domicile-proxy country exposure and non-unit weight sums generate explicit warnings (`country_risk_premium_uses_domicile_exposure_proxy_not_revenue_or_asset_mix`).
- Previous-vs-repaired attribution is recorded in `docs/audit/xom_cost_of_capital_attribution.json` and reproducible with `docs/audit/xom_cost_of_capital_attribution.py`:
  - **Previous audited $122.59 → pre-repair generic $483.12 (+$360.53):** cost-of-capital/beta/WACC effect **+$359.22 (99.6%)**, terminal-assumption effect **−$3.50**, forecast/method residual **+$4.81**.
  - **Previous audited $122.59 → repaired generic $113.53 (−$9.06):** cost-of-capital effect **−$11.95**, terminal-assumption effect **−$3.50**, forecast/method residual **+$6.39**. Repaired XOM is much closer to the previous audited valuation; remaining gap is explained by the modestly higher repaired WACC, audited terminal ROI/margin assumptions, and generic forecast/method residual.
  - Selected old/new provenance: old selected beta −0.3745 provider estimate; repaired raw 0.3376 (Yahoo monthly 5y) → own weighted 0.4284 → final selected 0.5697 (bottom-up peer blend); old WACC 3.66% → 7.44%; old terminal share 91% → 67.1%.

## 5. Old vs corrected real results

| Metric | XOM old → corrected | DAL old → corrected | TSM old → corrected |
|---|---:|---:|---:|
| Base value/share | $483.12 → **$113.53** | $60.54 → **$75.17** | $96.22 → **$110.68** |
| Selected beta | −0.3745 → **0.5697** | 1.4284 → **0.9888** | 2.2949 → **2.1521** |
| WACC | 3.66% → **7.44%** | 10.14% → **8.65%** | 14.78% → **14.18%** |
| Terminal value share | 91.0% → **67.1%** | 71.8% → **79.3%** | 50.5% → **49.7%** |
| Validated / quantified edges | 3 / 1 → **3 / 1** | 4 / 2 → **4 / 2** | 4 / 2 → **3 / 1** |
| Compiled active quantitative | dropped (not recorded) → **1** | not tracked → **2** | dropped quant FX → **1 demand** |
| Actually affecting valuation | generic overlay only → **1** | generic overlay only → **1** | generic overlay only → **1** |

All three have `central_estimate_allowed_with_reliability_checks` after repair; the old narrow-spread XOM condition is gone. They remain risk-analysis eligible only as per eligibility gates (conditional claims, adversarial challenges, low financial data quality, manual review); allocation eligibility remains false.

## 6. Verification

- Full suite: **299 tests passed**.
- `ruff check .`: clean.
- `pylint src tests`: **10.00/10**, exit 0.
- Repair AI spend: single-company reruns plus final artifact ≈**€0.18**, within the **€2** additional live-AI cap. No subscriptions purchased.
- No Milestone 7.1 work started.
