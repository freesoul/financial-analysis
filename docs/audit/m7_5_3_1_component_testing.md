# Milestone 7.5.3.1 WP8/WP9 — Component execution and perturbation checks

All offline; 0 external calls; 0 AI; €0. Machine-readable: `m7_5_3_1_component_testing.json`.

| Command | Elapsed (s) | External | AI | Validation | Cache |
|---|---:|---:|---:|---|---|
| `run-stage --ticker ADBE --stage operating_document_acquisition --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline` | 0.599 | 0 | 0 | pass | offline_cache_only hits=17 misses=0 |
| `run-stage --ticker ADBE --stage historical_operating_kpis --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline` | 0.621 | 0 | 0 | pass | offline_cache_only hits=17 misses=0 |
| `run-stage --ticker ADBE --stage kpi_definition_continuity --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline` | 0.595 | 0 | 0 | warning | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker ADBE --stage business_model --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline` | 0.203 | 0 | 0 | pass | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker ADBE --stage independent_operating_forecast --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline` | 0.597 | 0 | 0 | pass | offline_cache_only hits=17 misses=0 |
| `run-stage --ticker ASML --stage independent_operating_forecast --evidence docs/audit/m7_3_6_1_regression_ASML.json --mode recompute --offline` | 2.890 | 0 | 0 | pass | offline_cache_only hits=42 misses=0 |
| `run-stage --ticker ADBE --stage guidance --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline` | 0.216 | 0 | 0 | warning | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker NFLX --stage management_credibility --evidence docs/audit/m7_2g1_nflx_deep.json --mode recompute --offline` | 0.218 | 0 | 0 | warning | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker NFLX --stage management_evidence --evidence docs/audit/m7_2g1_nflx_deep.json --mode recompute --offline` | 0.509 | 0 | 0 | warning | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker NFLX --stage management_redflags --evidence docs/audit/m7_2g1_nflx_deep.json --mode recompute --offline` | 0.742 | 0 | 0 | warning | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker MSFT --stage capital_allocation --evidence .cache/reports/research/msft.json --mode recompute --offline` | 0.063 | 0 | 0 | warning | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker TSM --stage guidance_document_acquisition --evidence docs/audit/m7_3_6_1_regression_TSM.json --mode recompute --offline` | 1.224 | 0 | 0 | warning | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker ASML --stage guidance_reconciliation --evidence docs/audit/m7_3_6_1_regression_ASML.json --mode recompute --offline` | 0.148 | 0 | 0 | warning | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker TSM --stage operating_forecast --evidence docs/audit/m7_3_6_1_regression_TSM.json --mode recompute --offline` | 1.674 | 0 | 0 | warning | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker ADBE --stage forecast_comparison --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline` | 0.757 | 0 | 0 | warning | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker ADBE --stage valuation_attribution --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline` | 1.019 | 0 | 0 | pass | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker ASML --stage valuation_attribution --evidence docs/audit/m7_3_6_1_regression_ASML.json --mode recompute --offline` | 3.217 | 0 | 0 | pass | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker ADBE --stage dependency_transmission --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline` | 0.083 | 0 | 0 | pass | offline_cache_only hits=0 misses=0 |
| `run-stage --ticker ADBE --stage production_integration_check --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline` | 1.774 | 0 | 0 | pass | offline_cache_only hits=0 misses=0 |

Max stage time **3.217s**; all <5s **True**; total **17.15s**; all returncodes zero **True**; zero external/AI **True**.

## Perturbations

| Perturbation | Result |
|---|---|
| Guidance change | commitments 45 → 46 with new FY2028 target [{'low': 30000.0, 'high': 31000.0}]; independent forecast unchanged=True |
| Eligible KPI perturbation | changed series=1; forecast changed=True; unrelated KPI changed=False |
| Eligible KPI → forecast → valuation | 329.10 → 377.24; changed=True |

## Stage map

- **operating_document_acquisition**: `run-stage --stage operating_document_acquisition`
- **historical_operating_kpis**: `run-stage --stage historical_operating_kpis`
- **kpi_definition_continuity**: `run-stage --stage kpi_definition_continuity`
- **segment_economics**: `run-stage --stage segments`
- **independent_operating_forecast**: `run-stage --stage independent_operating_forecast`
- **guidance_document_acquisition**: `run-stage --stage guidance_document_acquisition`
- **guidance_reconciliation**: `run-stage --stage guidance_reconciliation / forecast_comparison`
- **management_credibility**: `run-stage --stage management_credibility`
- **valuation_attribution**: `run-stage --stage valuation_attribution`
- **forecast_comparison**: `run-stage --stage forecast_comparison`
- **production_integration_check**: `run-stage --stage production_integration_check`

Every stage exposes inputs, selected evidence, outputs, refusals/missing information, validation checks, elapsed/external/AI/cost and cache fields through `run-stage`. Targeted live public acquisition: `scripts/dev.py acquire-operating-documents --live` and `acquire-guidance --live`; offline stages make zero external requests.
