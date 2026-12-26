# Milestone 7.5.3.1 WP9/WP10 — Independent operating forecasts and valuation integrity acceptance

Execution: offline validation/recompute from frozen artifacts and cached public documents; **0 live AI calls / €0.00** (cap €1.00 unused).
Machine-readable: `docs/audit/m7_5_3_1_acceptance.json` (generated and consistency-asserted by `m7_5_3_1_acceptance.py`).

## Corrected 7.5.3 attribution (authoritative JSON)

**Operating-driver-only valuations equalled the historical baseline; guidance-only valuations equalled the combined valuation.** The 7.5.3 four-case changes were guidance-driven; independent driver-only contribution was zero.

| Company | Historical baseline | Operating-driver only | Guidance only | Combined | Change (guidance-driven) |
|---|---:|---:|---:|---:|---:|
| NFLX | 38.61 | 38.61 | 19.53 | 19.53 | -49.43% |
| ADBE | 327.42 | 327.42 | 270.57 | 270.57 | -17.36% |
| ASML | 402.17 | 402.17 | 570.95 | 570.95 | +41.97% |
| TSM | 117.59 | 117.59 | 136.93 | 136.93 | +16.45% |

## WP6 decomposition of the four existing large changes

| Company | Old value / share | Old change | Explicit PV delta | Terminal PV delta | Equity-bridge delta | Recon error | Top sequential dimensions |
|---|---:|---:|---:|---:|---:|---:|---|
| NFLX | 19.53 | -49.43% | -74,297.4 | -8,599.2 | 0.0 | 0.00000000 | 4_subsequent_margin_convergence=-13.53, 3_subsequent_revenue_growth=-3.21, 2_first_year_operating_margin=-3.06, 1_first_year_revenue_level_growth=+0.72 |
| ADBE | 270.57 | -17.36% | -6,246.4 | -18,030.1 | 0.0 | 0.00000000 | 3_subsequent_revenue_growth=-42.17, 1_first_year_revenue_level_growth=-14.68, 2_first_year_operating_margin=+0.00, 4_subsequent_margin_convergence=+0.00 |
| ASML | 570.95 | +41.97% | 26,990.0 | 38,649.2 | 0.0 | 0.00000000 | 1_first_year_revenue_level_growth=+92.29, 3_subsequent_revenue_growth=+76.49, 2_first_year_operating_margin=+0.00, 4_subsequent_margin_convergence=+0.00 |
| TSM | 136.93 | +16.45% | 45,821.9 | 54,495.6 | 0.0 | 0.00000000 | 1_first_year_revenue_level_growth=+22.98, 3_subsequent_revenue_growth=-3.64, 2_first_year_operating_margin=+0.00, 4_subsequent_margin_convergence=+0.00 |

### Cause findings

- **NFLX**: old margin assumption was **-0.3%** taken from a `bps_impact` annotation (`~30 bps negative`), broadcast across every year, plus FX-neutral growth treated as reported; this dominated the -49.4% drop (first-year + subsequent margin effects; explicit DCF and terminal both affected).
- **ADBE**: old guidance applied FY2027 revenue target $27.9–28.1bn to base $26.642bn (5.1% growth) versus historical baseline ~10% growth; period/basis aligned; -17.4% is a legitimate lower-growth effect of guidance extrapolation (explicit and terminal PV both lower).
- **ASML**: FY2026 revenue guidance €44–45bn was applied as 36.2% growth to a TTM base already containing nine months of FY2026 (base 2026-09-27), double-counting the guided year; +42.0% caused by first-year + subsequent growth; no margin change.
- **TSM**: FY2026 revenue-growth guidance ~44% applied to FY2025 annual actuals (base 2025-12-31) is internally consistent, but at the 2026-12-20 cutoff the guided year was almost fully realized with no 2026 actual/TTM bridge in the frozen package; +16.4% came from forecasting an already-realized period as if entirely future.

## Corrected guidance-blind independent forecasts and reconciled valuations

| Company | Independent basis | Growth history | Growth year1 | Reported operating margin year1 | Confidence | A historical | B independent | C explicit guidance then independent | D legacy guidance | E reconciled final |
|---|---|---|---:|---:|---|---:|---:|---:|---:|---:|
| NFLX | n/a | 15.02%, 10.96%, 8.73% | n/a | 28.1% | high | 38.61 | 39.17 | 38.61 | 19.53 | 39.17 |
| ADBE | n/a | 11.26%, 8.88%, 7.54% | n/a | 35.1% | high | 327.42 | 329.10 | 310.75 | 270.57 | 329.10 |
| ASML | n/a | 22.23%, 14.92%, 10.91% | n/a | 33.3% | medium | 402.17 | 499.44 | 402.17 | 570.95 | 499.44 |
| TSM | refused (no supported operating identity/trend) | n/a | n/a | n/a | refused | 117.59 | 117.59 | 117.59 | 136.93 | 117.59 |

Independent basis distinction: **NFLX** memberships × derived ARPU; **ADBE/MSFT** product-line component revenue trend with explicit residual; **ASML** new-system units × realized average price; **DAL** capacity × load factor × yield with explicit 18% non-passenger residual (low confidence, annual-only history); **TSM** refused due no supported operating identity/trend.

## Full-document guidance benchmark (independent frozen labels)

| Metric | Numerator / denominator | Actual | Target |
|---|---:|---:|---:|
| Commitment-level precision (incl. duplicates) | 44 / 45 | 97.78% | ≥95% |
| Commitment-level precision (excl. duplicates) | 44 / 44 | 100.00% | — |
| Commitment-level recall | 44 / 44 | 100.00% | ≥90% |
| Fully correct interpretation recall | 43 / 44 | 97.73% | — |
| Fully correct interpretation precision | 43 / 45 | 95.56% | — |
| Numeric accuracy | — | 97.73% | — |
| Unit accuracy | — | 100.00% | — |
| Fiscal-period accuracy | — | 100.00% | — |
| Accounting-basis accuracy | — | 100.00% | — |
| FX/currency-neutral classification accuracy | — | 100.00% | — |
| Duplicate predictions | — | 1 | report |

Documents: 6 across 6 issuers; foreign issuers ASML, SAP, TSM; no-guidance document TSM. Remaining known failure: one duplicate historical table row in DAL (reported honestly; commitment-level precision including duplicate still ≥95%).

## Historical point-in-time sanity check (diagnostic only)

| Company | Cutoff | Base year | Realized next-year revenue | Flat baseline error | Historical trend error | Independent operating error | Guidance available at cutoff error |
|---|---|---:|---:|---:|---:|---:|---:|
| ADBE | 2024-12-31 | 2024 | 23769 | -9.53% | n/a | +0.57% | -1.45% |
| ASML | 2024-12-31 | 2024 | 32667 | -13.48% | -0.08% | n/a | -0.51% |
| NFLX | 2024-12-31 | 2024 | 45183 | -13.68% | -5.40% | -0.81% | n/a |

Small-sample diagnostic only; not a predictive-accuracy claim. ASML independent forecast refused at 2024-12-31 because comparable historical operating observations at that vintage were insufficient.

## Acceptance objectives

| Objective | Actual result | Met? |
|---|---|---|
| ≥3 distinct guidance-blind quantitative operating forecasts | 5: ADBE, ASML, DAL, MSFT, NFLX | YES |
| ≥2 real companies independent assumptions transmit to statements/intrinsic value | 2: ASML, NFLX (ASML +24.19%, NFLX +1.46%, ADBE +0.51%) | YES |
| ≥1 material independent-vs-guidance disagreement | ADBE independent 11.16% vs guidance-implied 5.1% (plus incompatible/stale cases) | YES |
| ≥1 appropriate refusal due incompatible/insufficient evidence | Refusals: none; incompatible basis: ADBE, ASML, DAL, NFLX | YES |
| Complete attribution of four old large changes | Sequential bridge reconciliation error 0 for all four; explicit/terminal/bridge deltas reported | YES |
| Full-document guidance benchmark | Precision 97.78% incl. duplicate / 100.00% excl.; recall 100.00%; full recall 97.73% | YES |
| Production/component analytical parity | wiring checks all pass; parity=True; 19 component commands max 3.29s, 0 external, 0 AI | YES |
| No accounting/valuation eligibility regression | publishable 7→5 (honest WP1 reduction), expected returns 7→5, allocation eligibility 0→0 | YES |

## Production integration discrepancies repaired (WP2)

- **PI-1 — historical operating KPI acquisition**: orchestrator calls shared build_operating_intelligence (full-document history) and acquire_cached_operating_evidence for operating-driver extraction (before: acquire_cached_operating_evidence and full-document multi-period history were only called by dev stages/audit scripts, not by ordinary invest analyze).
- **PI-2 — independent operating forecast**: orchestrator computes the frozen independent forecast before guidance, reconciles it with guidance and adopts via shared select_final_forecast_driver; guidance never automatically replaces independent forecast (before: guidance-blind independent forecast existed only as a component/audit path; production forecast was guidance-driven).
- **PI-3 — capital allocation intelligence**: orchestrator attaches capital_allocation to the analysis result and the existing redflags payload bridge consumes it (before: multi-year capital allocation was only available via the isolated stage / audit scripts).
- **PI-4 — management/governance evidence acquisition**: orchestrator calls acquire_governance (point-in-time, cached client) and attaches governance evidence for the existing redflags provider/context; failures are classified, never treated as clean (before: ordinary analyze did not acquire governance evidence; only portfolio service/dev stage did).
- **PI-5 — guidance-to-independent reconciliation**: orchestrator stores independent_operating_forecast, guidance_reconciliation and final_adoption_policy in the result; shared production functions used (before: guidance comparison/reconciliation was only available in isolated stages/attribution audit).
- **PI-6 — cutoff resolution**: shared invest.analysis.cutoffs.resolve_analytical_cutoff is used by stages and acquisition; missing/malformed cutoffs return classified refusals (before: dev stages had four hardcoded 2026-12-31 fallbacks; acquisition functions accepted implicit/empty cutoffs).
- **PI-7 — acceptance documentation consistency**: 7.5.3.1 acceptance and attribution artifacts are generated/asserted from JSON; old docs corrected; attribution distinguishes discovered/interpreted/eligible/used/valuation-affecting and guidance vs independent (before: 7.5.3 markdown claimed operating-driver-only valuation equalled combined valuation; JSON showed driver-only = baseline and guidance-only = combined).
- **PI-8 — component contract observability**: run-stage exposes cache mode/network requests/cache hits/misses with zero external/AI calls; new stages expose inputs/fingerprint/refusals/evidence/validation (before: run-stage contract lacked cache hit/miss/external visibility).

## Cost, runtime and readiness

- AI expenditure: **€0.00** (0 calls; cap €1.00 unused). Public primary documents cached once and replayed offline.
- Component stages: 19 commands, max 3.29s, total 17.69s, all offline with 0 external/0 AI.
- Readiness verdict for Milestone 7.5.4A: **ready_with_documented_limitations** — independent operating forecasting, guidance reconciliation, full-document guidance benchmark, production integration and exact valuation attribution are in place; remaining limitations are single-period historical KPI depth for several issuers, weak structured segment coverage, discontinued/stale KPI disclosures (e.g. NFLX memberships last observed 2024), low-confidence DAL annual-only identity, TSM independent refusal, and one duplicate DAL table-row prediction.

## Unresolved financial limitations

- Most issuers still lack ≥3 comparable annual or ≥8 comparable quarterly observations per validated KPI definition; operating-driver-only trends are therefore available for a subset (NFLX/ADBE/ASML/DAL/MSFT) and refused for others (TSM in the tested set; O statements-only).
- Segment structured acquisition remains 3/14 in the broader operating audit; segment-level independent forecasting is not yet generally available.
- DAL independent forecast uses only two annual comparable periods and an explicit 18% unexplained revenue residual; confidence is low.
- ASML independent forecast is economically plausible but materially above the current-year (already mostly realized) guidance; the valuation difference (+24.2%) is explicitly decomposed and uncertainty-banded rather than tuned to market price.
- Full-document benchmark has one duplicate table-row prediction (DAL historical adjusted operating margin); precision still meets target when duplicates are counted.
