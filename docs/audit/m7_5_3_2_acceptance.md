# Milestone 7.5.3.2 acceptance — independent forecast mathematical integrity

**Verdict:** accepted for the defined offline scope. Live AI calls **0**, live AI spend **€0.00**,
external requests from component tests/acceptance **0**. No cache deletion, no full-company live
analysis, no broker/trading/subscription changes and no publication/allocation gate weakening.
Frozen evidence and caches from Milestone 7.5.3.1 were preserved and reused.

Machine-readable record: `docs/audit/m7_5_3_2_acceptance.json`.
Mathematical/integrity account: `docs/audit/m7_5_3_2_forecast_integrity.md`.

## 1. Work-package completion

| WP | Requirement | Result |
|---|---|---|
| WP1 | Circularity removal and provenance classification | Derived ARPU (`revenue / memberships`) rejected; observed ARPU must align/reconcile uniquely; circular identity recorded as `historical_identity_reconstruction` and excluded. Units × price uses explicit service/non-service split; derived price labelled `derived_operating_factor`; no fabricated zero residual. |
| WP2 | Economic scope and identities | Subscription vs consolidated proxy distinguished; membership average is documented; component sums reconcile with explicit residual and overlap rejection; airline ASM × bounded load × yield preserves explicit non-passenger residual; margin uses reported statement rows only. |
| WP3 | Freshness before ranking | Seven factor statuses implemented, plus joint-comparable-period status and effective forecast freshness; essential factors require current/delayed at both levels; definition-change conflict matching fixed; future period/publication filtered. |
| WP4 | Guidance-vs-independent selection | Period/basis/FX/accounting filtering; no averaging; no automatic guidance adoption; missing management evidence does not imply independent superiority; Adobe 11.3% vs 5.1% investigated and retained as `unresolved_disagreement`. |
| WP5 | Real production-orchestration parity | Shared production bundle/selector enforced; attribution stage final selection now calls shared `select_final_forecast_driver`; runtime synthetic stage-vs-orchestrator-style parity test added. |
| WP6 | Mandatory mathematical/metamorphic tests | 22 tests added in `tests/analysis/test_m7_5_3_2_forecast_integrity.py`; all pass offline. |
| WP7 | Targeted before/after acceptance | Six tickers evaluated below: NFLX, ADBE, ASML, TSM, DAL, MSFT. |

## 2. Targeted before/after acceptance

Before values are the accepted Milestone 7.5.3.1 records
(`docs/audit/m7_5_3_1_operating_forecasts.json` / `m7_5_3_1_acceptance.json`); after values are from
the new production functions on the same frozen documents/cache at their document cutoffs.

| Ticker | Before basis / confidence / y1 growth | After basis / classification / confidence / y1 growth | Integrity change and reconciliation outcome |
|---|---|---|---|
| **NFLX** | `memberships_x_derived_arpu` / high / +15.02% | `historical_revenue_trend` / low / +15.46% | Memberships last observed 2024-12-31 and are `discontinued` at 2026-12-20; ARPU is only regional/ambiguous and cannot replace global observed ARPU. Derived ARPU rejected as circular. Confidence high → low. Guidance FY2026 is base-year/current → both rows `incompatible_basis` (previously revenue cited stale Q1 2024 interim). |
| **ADBE** | `component_revenue_trend` / high / +11.26% | `component_revenue_trend` / `independently_forecast_factor` / high / +11.26% | Component identity valid and unchanged; now explicitly classified and checked for component overlap, identity compounding and current freshness. Reconciliation changed from `independent_forecast_more_credible` to **`unresolved_disagreement`** after Adobe investigation. Non-GAAP margin remains `incompatible_basis`. |
| **ASML** | `units_x_realized_price` / medium / +22.23% | `equipment_units_x_derived_price_plus_service` / `conditional_operating_forecast` / low / +26.51% | Service series identified as a **subset** (“of which installed base management sales”); non-service price is a derived conditional proxy, not pure realized equipment price. Scope/method reliability low. Base-year FY2026 guidance now correctly selected (`incompatible_basis`; previously stale FY2023 guidance); margin `insufficient_evidence`. |
| **TSM** | refused (no supported identity) | refused: `insufficient_operating_evidence` / `insufficient_operating_history` | Explicit classification added to the refusal; no fabricated identity or trend from unsupported tables. Reconciliation `insufficient_evidence`. |
| **DAL** | `capacity_load_yield` / low / +2.10% | `capacity_load_yield` / `conditional_operating_forecast` / low / +3.10% | Yield convention inferred under plausible scales; 18% non-passenger residual preserved explicitly (no negative-residual overwrite); load factor bounded. Revenue FY2027 `insufficient_evidence`; margin FY2026 base-year `incompatible_basis` (no stale Q1 2025 reference). |
| **MSFT** | `component_revenue_trend` / low / +17.42% | `component_revenue_trend` / `independently_forecast_factor` / medium / +17.42% | Cross-definition conflicts no longer mark consolidated component series `definition_changed`; current annual component freshness restored. Base-alignment lag versus later TTM base caps confidence at medium rather than high. No target-year guidance → `insufficient_evidence`. |

### Key before → after corrections

- **NFLX:** old high confidence relied on algebraically derived ARPU and ignored discontinued global
  membership disclosure. New result does not claim an operating identity.
- **ADBE:** old rule treated low aggregate credibility as independent superiority; new metric-aware
  assessment finds 3 conservative revenue beats + 1 small miss, so the disagreement is unresolved and
  both views are preserved.
- **ASML:** old result claimed “realized equipment price” from total revenue / units and cited old
  FY2023 guidance as base-year. New result discloses the subset service perimeter and selects the
  actual FY2026 base-year guidance.
- **DAL:** residual is preserved exactly (`passenger + residual = reported revenue`) and the yield
  scale is inferred rather than assuming cents or overwriting negatives. FY2026 margin guidance is
  not compared against FY2027.
- **MSFT:** conflict detection now matches values to the selected series, so unrelated segment/table
  conflicts do not invalidate total/component revenue; confidence reflects base-alignment lag.
- **TSM:** remains an honest refusal with explicit `insufficient_operating_evidence` classification.

## 3. Adobe 11.3% vs 5.1% reconciliation detail

- Guidance: FY2027 total revenue **$27.90–28.10bn**, midpoint **$28.00bn**, reported GAAP USD.
- Independent base: FY2026 reported revenue **$26.642bn** → midpoint implies **5.0972%** growth
  (range 4.722–5.473%); independent component trend **11.26497%**.
- Evidence (`EARN_0000796343-26-000177`) discloses FY2026's **additional week ≈ $520m** vs a 52-week
  year and guides FY2027 **ending ARR ≈ +3%**, Creativity subscription revenue roughly flat,
  Productivity high single digits, CXO low double digits.
- No parsing/midpoint/denominator/fiscal/currency/accounting error was found. The gap is economic:
  forward ARR slowdown and extra-week rollover versus extrapolated trailing product-line components.
- Management revenue history: 3 conservative favourably-beaten outcomes, 1 small miss. Aggregate
  credibility 0.43 is not evidence of over-optimistic revenue guidance.
- Decision: **`unresolved_disagreement`**. No averaging; independent 11.26% remains adopted policy
  base; management 5.10% is preserved; manual review required before any adoption change.

## 4. Mandatory mathematical/metamorphic tests (WP6)

`tests/analysis/test_m7_5_3_2_forecast_integrity.py` (22 tests, all pass):

- Membership identity reconciliation, higher membership growth → higher revenue, higher ARPU growth
  → higher revenue.
- Derived ARPU circularity rejection / `historical_identity_reconstruction` classification; ambiguous
  regional ARPU scope rejection; discontinued memberships → low-confidence fallback.
- Freshness statuses (`current`, `delayed`, `stale`, `discontinued`, `definition_changed`,
  `insufficient_history`, `unavailable`), joint comparable-period stale gating, cross-definition
  conflict non-invalidation, matching conflict invalidation.
- Point-in-time future-period and future-publication exclusion.
- Component identity sum/compounding, monotonic component growth, overlapping-component rejection.
- Airline residual identity (`passenger + residual = reported revenue`), positive residual retention,
  load-factor `[0,1]` bound, yield-scale reconciliation.
- Damped growth clips extreme observations and converges toward the long-run anchor.
- Reconciliation: unresolved disagreement without averaging, missing management evidence not
  independent superiority, validated weak management + strong independent → independent credible,
  validated reliable management + weak independent → guidance recommended but **not automatically
  adopted**, corroboration tolerance, FX-neutral/non-GAAP incompatibility, base-year guidance selects
  FY2026 rather than stale Q1 2024.
- Runtime stage-vs-orchestrator-style operating intelligence parity (same frozen inputs/fingerprint/
  growth/margin/outcomes) and shared final-selection no-auto-adoption policy.

## 5. Validation

- Targeted tests: `scripts/run-tests.sh uv run python -m unittest tests.analysis.test_m7_5_3_2_forecast_integrity tests.analysis.test_m7_5_3_1_independent_forecast tests.analysis.test_m7_5_3_1_production_integration tests.analysis.test_operating_drivers tests.analysis.test_guidance_integration tests.analysis.test_m7_5_3_guidance_regressions` — **147 tests OK**.
- Mandatory integrity tests: **22/22 OK**.
- Ruff format check on changed files: **5 files already formatted**; Ruff lint: **All checks passed**.
- Unfiltered Pylint: new core modules + mandatory test module **10.00/10**; integration modules `orchestrator.py` + `stages.py` **9.53/10** (pre-existing lazy-import/docstring/complexity warnings; repository baseline is already below fail-under 10); combined all changed modules **9.72/10**.
- Full offline regression suite (`scripts/run-tests.sh -j 8`): **172 modules OK** in 83.1s with 8 workers.
- Isolated offline ADBE stages (`independent_operating_forecast`, `forecast_comparison`, `valuation_attribution`, `production_integration_check`): **all OK**, 0 external requests, 0 AI; forecast is high-confidence/current `independently_forecast_factor`, reconciliation is `incompatible_basis` + `unresolved_disagreement`, final attribution uses the shared independent-default selector, production checks pass.

## 6. Remaining limitations / non-goals

- No live OpenAI or full-company live analysis; quality of live AI narrative unchanged and untested.
- NFLX has no fresh global paid membership disclosure; result is trend-only.
- ASML service perimeter is a disclosed subset, not total service revenue; derived price remains
  conditional/low confidence.
- DAL identity has only two annual transitions; low confidence.
- TSM remains refused due absent compatible multi-period operating table extraction.
- MSFT annual component base alignment lag caps confidence at medium.
- These limitations are preserved in structured output; no gate was relaxed and no ticker-specific
  production logic was introduced.
