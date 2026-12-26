# Milestone 7.5.3.1 WP6 — Decomposition of the four existing large valuation changes

Mode: **RECOMPUTE** on frozen inputs; 0 AI / €0. Machine-readable: `m7_5_3_1_valuation_decomposition.json`.
Generated from the JSON by `m7_5_3_1_generate_markdown.py`; the acceptance runner verifies consistency.

Exact sequential shift-share bridge in declared order (first-year revenue/margin, subsequent growth, margin convergence, working capital, capex/depreciation, tax, terminal profitability, terminal ROI, claims/currency/shares), plus order-independent one-at-a-time effects and interaction residual. Unrelated inputs held fixed; production `value_company` used; sequential sum reconciles to total within 1e-4 (asserted).

| Company | A baseline | D legacy guidance | Old change | Explicit PV Δ | Terminal PV Δ | Bridge Δ | Recon error | Top sequential dimensions |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| NFLX | 38.61 | 19.53 | -49.43% | -74,297.4 | -8,599.2 | 0.0 | 0.00000000 | 4_subsequent_margin_convergence=-13.53, 3_subsequent_revenue_growth=-3.21, 2_first_year_operating_margin=-3.06, 1_first_year_revenue_level_growth=+0.72 |
| ADBE | 327.42 | 270.57 | -17.36% | -6,246.4 | -18,030.1 | 0.0 | 0.00000000 | 3_subsequent_revenue_growth=-42.17, 1_first_year_revenue_level_growth=-14.68, 2_first_year_operating_margin=+0.00, 4_subsequent_margin_convergence=+0.00 |
| ASML | 402.17 | 570.95 | +41.97% | 26,990.0 | 38,649.2 | 0.0 | 0.00000000 | 1_first_year_revenue_level_growth=+92.29, 3_subsequent_revenue_growth=+76.49, 2_first_year_operating_margin=+0.00, 4_subsequent_margin_convergence=+0.00 |
| TSM | 117.59 | 136.93 | +16.45% | 45,821.9 | 54,495.6 | 0.0 | 0.00000000 | 1_first_year_revenue_level_growth=+22.98, 3_subsequent_revenue_growth=-3.64, 2_first_year_operating_margin=+0.00, 4_subsequent_margin_convergence=+0.00 |

## Verified economic/mathematical causes

### NFLX
- NFLX old margin assumption -0.3% came from a basis-point impact annotation (change_type=bps_impact) rather than a level margin target; broadcasting it across the horizon destroyed value.
- NFLX old revenue growth 12% used FX-neutral guidance while the valuation is in reported USD and the company also had a 13% reported/yoy growth target; currency-neutral growth was not separated from reported growth.
- NFLX: TTM/current actuals anchor period 2026-09-30 is in the same fiscal year as the FY2026 guidance; annual guidance is already partially represented in the TTM baseline, so applying full-year guidance growth to the TTM base double counts the realized portion.
- Exact delta -19.08/share; OAT sum -21.91; interaction 2.83; PV explicit -74,297.4 vs PV terminal -8,599.2 (reporting m).

### ADBE
- ADBE old growth 5.1% is FY2027 revenue guidance $27.9–28.1bn divided by reported FY2026 revenue $26.642bn; base year precedes guided period and period basis aligns. The old -17.4% change is therefore a legitimate lower-growth guidance effect, not a period/unit defect.
- Exact delta -56.85/share; OAT sum -71.53; interaction 14.68; PV explicit -6,246.4 vs PV terminal -18,030.1 (reporting m).

### ASML
- ASML: TTM/current actuals anchor period 2026-09-27 is in the same fiscal year as the FY2026 guidance; annual guidance is already partially represented in the TTM baseline, so applying full-year guidance growth to the TTM base double counts the realized portion.
- ASML old growth 36.2% came from FY2026 revenue guidance €44.0–45.0bn divided by FY2025 revenue €32.67bn, while the valuation actuals base was TTM €39.47bn (period 2026-09-27, already including nine months of FY2026); applied growth was therefore inconsistent with the valuation base.
- Exact delta 168.78/share; OAT sum 261.07; interaction -92.29; PV explicit 26,990.0 vs PV terminal 38,649.2 (reporting m).

### TSM
- TSM: the reported base is FY2025 annual actuals (period 2025-12-31) and the 44% target is FY2026 guidance relative to FY2025; the growth calculation from the base is internally consistent, but at the 2026-12-20 cutoff FY2026 is already almost fully realized and no 2026 actual/TTM bridge is in the frozen package, so the old valuation forecasts an already-realized period as if it were entirely future.
- TSM old growth 44% came from FY2026 revenue-growth guidance in the 6-K earnings release; the old engine reconciled base revenue to the reported FY2025 actual (115,216 USD-equivalent versus an older 88,268 history value, ratio 1.305). The old +16.4% valuation effect is therefore not a scale double-count but a stale-baseline/realized-period issue: it applies full-year FY2026 growth at a cutoff after most of FY2026 is complete.
- Exact delta 19.34/share; OAT sum 42.33; interaction -22.98; PV explicit 45,821.9 vs PV terminal 54,495.6 (reporting m).

## Extrapolation comparison (A–E)

| Company | A baseline | B independent | B Δ% | C explicit-period guidance then independent | C Δ% | D legacy guidance | D Δ% | E reconciled final | E Δ% | Independent basis |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| NFLX | 38.61 | 39.17 | +1.46% | 38.61 | +0.00% | 19.53 | -49.43% | 39.17 | +1.46% | memberships_x_derived_arpu |
| ADBE | 327.42 | 329.10 | +0.51% | 310.75 | -5.09% | 270.57 | -17.36% | 329.10 | +0.51% | component_revenue_trend |
| ASML | 402.17 | 499.44 | +24.19% | 402.17 | +0.00% | 570.95 | +41.97% | 499.44 | +24.19% | units_x_realized_price |
| TSM | 117.59 | 117.59 | +0.00% | 117.59 | +0.00% | 136.93 | +16.45% | 117.59 | +0.00% | refused |

C applies guidance only for its explicitly covered period and then returns to the independent path (persistent level effect only); D reproduces the old full-horizon guidance extrapolation; E is the adopted final forecast (independent default). TSM has no guidance-blind identity and E remains the historical baseline rather than applying stale FY2026 guidance.
