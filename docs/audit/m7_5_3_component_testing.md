# Milestone 7.5.3 WP17/WP19 — Independent component execution and metamorphic validation

Mode: all offline; **0 external requests, 0 AI calls, €0**. Machine-readable:
`m7_5_3_component_testing.json` (`m7_5_3_component_testing.py`).

Distinct modes: INSPECT (frozen summary), VALIDATE (checks/recompute), RECOMPUTE (production
calculation), ACQUIRE (cached or explicitly live public acquisition; `scripts/dev.py acquire-guidance`).
`run-stage --mode acquire` is accepted; `acquire-guidance` supports `--offline` cache replay and
explicit `--live` public document acquisition.

## Executed component commands (all <5s, 11/11 successful)

| Stage | Example | Validation |
|---|---|---|
| operating_kpis | ADBE regression | pass/warn; cached filing augmentation 160 windows from 3 docs |
| guidance | ADBE | 45 commitments; available |
| guidance_reconciliation | ASML | comparison produced |
| guidance_document_acquisition | XOM quick | targeted 2027 release parsed |
| business_model | NFLX | canonical archetype classified |
| management_evidence | NFLX | 2 evidence refs, 3 covered categories |
| management_redflags | NFLX | 35 findings, governance/capital supplied |
| capital_allocation | MSFT portfolio report | 5 periods, ROIC/incremental ROIC/buyback metrics |
| operating_forecast | TSM | guidance path applied; driver/guidance variants recorded |
| valuation_attribution | TSM | baseline 117.59 → combined 136.93 (+16.4%) |
| dependency_transmission | ADBE | EBIT/FCFF numerically changed by schedules |

Max stage wall time: **2.63 s**; total for 11 commands: **7.36 s**. Each JSON record includes frozen
input summary, production function executed, output excerpt, validation statuses, elapsed seconds,
external requests (0), AI calls (0), estimated cost (€0).

## Genuine upstream perturbation demonstrations

| Perturbation | Before → after | Changed downstream? |
|---|---|---|
| Add FY2028 revenue guidance excerpt | ADBE commitments 45 → 46; new FY2028 $30–31B | Yes |
| Add shipping units at average price KPI excerpt | ADBE driver kinds expanded | Yes |
| Change FY2027 revenue target 27.90–28.10 → 21.0–22.0 | TSM? ADBE combined value changes; growth and value/share differ | Yes |
| Peer-only claim bound → issuer explicit-zero corroboration | refused → not refused; sensitivity remains non-publishable | Yes |
| Commitment actual 105 → 95 (inside → miss) | hit True → False; hit rate 1.0 → 0.0 | Yes |

## Metamorphic tests (`tests/analysis/test_m7_5_3_metamorphic.py`)

All pass: higher subscribers/price raise forecast revenue; single-period guidance does not become
multi-year constant growth; stale realized period guidance is not reused; apply-once prevents double
counting; higher capex lowers immediate FCFF; missing capital buckets remain `None` (not zero);
deterministic identical outputs; annual vs quarterly and GAAP vs non-GAAP incompatibility refused;
temporary shock does not imply execution failure without external evidence.

Additional `tests/analysis/test_m7_5_3_guidance_regressions.py` covers Deere actual vs outlook,
ASML shared-unit range, Adobe original vs updated baseline, TSM quarterly/investment language, REIT
FFO/AFFO/prior-guidance handling, annual/quarterly mismatch, non-GAAP/GAAP basis, FX-neutral vs
reported and duplicate statement non-multiplication. `test_capital_allocation.py` and
`test_operating_acquisition.py` cover masking compensation, missing fields, acquisition facts,
point-in-time cutoff and source metadata.
