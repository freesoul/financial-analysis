# Milestone 7.5.3 WP13–WP16 — Business-driven forecasts, constraints and valuation attribution

Mode: **RECOMPUTE** on frozen reports/evidence; **0 AI / €0**.
Machine-readable: `m7_5_3_forecast_attribution.json`, `m7_5_3_operating_economics.json`,
`m7_5_3_component_testing.json`.

## Forecast hierarchy and horizon behavior

Production `propose_driver_forecast` + `apply_driver_forecast` now:
- prefer verified volume/price pairs or validated forward guidance; refuse rather than fabricate when
  no reconciled pair/trend exists;
- select the guidance period aligned with forecast year 1, ignore stale prior-year growth paths
  instead of letting them block a valid current-year level path, and refuse ambiguous distinct paths
  (multiple identical entries are deduplicated);
- apply revenue growth and operating margin surgically once per assumption row (apply-once guard
  prevents double counting), preserve prior values/provenance, and never convert single-period
  guidance into a constant multi-year growth rate (verified by metamorphic tests and forecast
  `basis_rows`);
- validate horizon, scale (reconcile mm/bn/k mismatch), economic plausibility, currency and periods.

Operating-driver-only trend paths were **refused for all measured companies** (`insufficient_driver
trend evidence` / `no_reconciled_two_factor_pair`): the extracted KPI definitions usually have only
one comparable historical period. The applied paths below therefore combine validated operating
evidence with structured guidance; this is disclosed as `basis_kind=structured_guidance`, not claimed
as pure driver-only transmission.

## Actual transmission and attribution (4 real businesses)

`stage_valuation_attribution` holds profile, cost of capital, horizon and scenario definitions fixed;
restores the historical baseline by removing the previously applied `driver_forecast` block; and
values historical baseline, operating-driver-only, guidance-only and combined variants through the
production `value_company` engine.

| Business | Historical baseline value/share | Combined operating+guidance value/share | Change | Variant applied | Forecast growth year 1–2 |
|---|---:|---:|---:|---|---|
| NFLX (streaming) | 38.61 | 19.53 | **-49.4%** | structured_guidance + operating evidence | 12.0% / 7.5% |
| ADBE (software) | 327.42 | 270.57 | **-17.4%** | structured_guidance + operating evidence | 5.10% / 4.05% |
| ASML (semi equipment) | 402.17 | 570.95 | **+42.0%** | structured_guidance + operating evidence | 36.2% / 19.6% |
| TSM (foundry) | 117.59 | 136.93 | **+16.4%** | structured_guidance (newly acquired 4Q26/FY26 outlook) | guidance-derived path |

**Correction (Milestone 7.5.3.1 WP1.1):** the authoritative JSON showed that **operating-driver-only
valuations equalled the historical baseline** for all four cases (38.61, 327.42, 402.17, 117.59),
while **guidance-only valuations equalled the combined valuation** (19.53, 270.57, 570.95, 136.93).
The earlier sentence in this document claiming they equalled the combined variant was incorrect and
has been corrected. Therefore these four 7.5.3 changes were **guidance-driven, not independent
operating-driver-driven**; the independent driver-only incremental contribution was zero. The
underlying guidance-input mathematical and economic causes are investigated and decomposed in
`m7_5_3_1_valuation_decomposition.md/json` (WP6), and corrected guidance-blind independent forecasts
are reported in `m7_5_3_1_operating_forecasts.md/json`. No ticker-specific production logic was added.

## Guidance vs independent forecast (WP15)

`compare_guidance_to_forecast` is executed in the `operating_forecast` stage on combined assumptions;
agreement/difference/incomparability reasons, period alignment and implied requirements are recorded
in JSON (`guidance_forecast_comparison`). Quarterly guidance is not matched to annual forecasts;
realized periods are not re-forecast; consensus/market price is never used to force agreement.

## Dependency transmission (WP16)

Added `stage_dependency_transmission`: it uses existing graph edges/qualitative dependencies and
scenario schedules (`scenario_schedules_reporting_currency`) and calls production
`build_fcff_forecast(..., dependency_schedule=...)` with and without schedules. ADBE example:
GLOBAL_INFLATION_SHOCK, GLOBAL_CONTRACTION and GLOBAL_STRONGER_GROWTH change year-1 EBIT by
-47.32 / -94.64 / +70.98 (USD m) and FCFF by -46.75 / -93.49 / +70.12 respectively through the
existing dependency adjustment hook; ambiguous/unsupported edges remain qualitative (1 accepted, 2
ambiguous/unsupported, 12 qualitative dependencies preserved). Schedules are applied once; operating
forecasts, guidance and dependency overlays remain separate attribution variants, preventing double
counting. No new dependency engine was introduced.

## Legacy forecast-integration benchmark delta

Prior heuristic benchmark: **13 / 33 = 39.4%**. Re-evaluation using explicit production-artifact
criteria gives **24 / 33 = 72.7%** (model 7/8, drivers 8/8, investment 3/9, valuation 6/8) — a
material improvement, with specialised items (content liabilities, aircraft commitments, regulatory
capital, China exposure) still honestly failed. Criteria and every item are recorded in
`m7_5_3_acceptance.json`.
