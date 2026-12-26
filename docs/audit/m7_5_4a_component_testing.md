# Milestone 7.5.4A — Isolated components, CLI and testing (WP20)

## Commands

All stages use `scripts/dev.py run-stage ... --mode recompute --offline`; offline rejects any network/AI cache
miss. Examples:

```bash
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage economic_profile --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_discovery --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_identity_resolution --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_business_verification --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_similarity --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_baskets --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_financial_acquisition --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_financial_normalization --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_metrics --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_operating_comparison --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_forecast_challenge --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_relative_valuation --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_beta --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_integration --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py acquire-peers --ticker ADBE --limit 8
```

`acquire-peers` is cache/offline by default (`--live` only permits public HTTP financial acquisition; it never
launches full research or AI). It writes reusable peer packages to `.cache/invest/peer_financials` by default.
Every stage returns inputs/fingerprints, outputs, rejected candidates/reasons, missing information, cache status and
validation checks; `recompute` executes production calculations, never merely returns stored summaries.

## Test coverage

- `tests/analysis/test_m7_5_4a_peer_intelligence.py` — 27 tests covering mandatory metamorphic/robustness cases:
  luxury vs manufacturing baskets; direct competitor not valuation-eligible; segment-only comparability;
  cross-listing dedupe; peer facts not subject facts; exchange≠domicile; missing data penalised; AI hypotheses
  unverified; missing prices do not block operating comparisons; negative earnings invalidate P/E only;
  incompatible periods block affected comparisons; bank/REIT industry-specific treatment; accounting differences
  surfaced; future filings excluded; restatement selective invalidation; duplicate peer statistics; peer price
  independence of frozen DCF; peer operating evidence changes challenge; irrelevant peer exclusion; influential
  peer leave-one-out; relative valuation refusal; peer estimates not claim bounds; cross-company cache reuse;
  quota preservation; offline zero external calls; stage/direct consistency.
- `tests/analysis/test_m7_5_4a_phase_a.py` — 6 tests: actual `analyze_ticker` production orchestration vs isolated
  components for accepted, unresolved-disagreement and refused forecasts; manual-review propagation through
  eligibility for unresolved/recommendation/corroborated cases; no double count; research/risk vs allocation
  distinction.
- Existing forecast/integrity/guidance/operating-driver tests remain green.

## Validation summary (final)

- New peer production modules Pylint: **10.00/10**.
- Ruff: **All checks passed** on changed modules/tests.
- Targeted peer/Phase A/integrity tests: **55 tests OK**.
- Full offline regression suite: **174 modules OK** in 81.7s with 8 workers (run once at final boundary).
- Unfiltered Pylint on all changed production modules: **9.64/10** (repository baseline is below fail-under 10; remaining warnings are pre-existing/structure/duplicate-code, no new fatal/error-level issue in peer modules).
- Offline CLI verification: `run-stage peer_metrics` and `acquire-peers --limit 3` completed with **0 external calls, 0 AI calls, €0.00**.
- Offline execution: **0 external HTTP calls, 0 AI calls, €0.00** for component acceptance.
