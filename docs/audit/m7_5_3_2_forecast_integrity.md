# Milestone 7.5.3.2 — Independent forecast mathematical integrity

Status: implementation and offline acceptance complete on `main`. Live AI spend: **€0** (no live calls).
All evidence used below is frozen primary-document cache/audit evidence; see
`docs/audit/m7_5_3_2_acceptance.json` for the machine-readable before/after record.

## 1. Forecast classification and provenance

Every factor observation is separated by provenance instead of being labelled generically as an
“independent driver”:

| Classification | Meaning |
|---|---|
| `independently_observed_factor` | Reported operating factor (memberships, ARPU, units, ASM, load factor, yield, service or product-line revenue). |
| `derived_operating_factor` | Algebraically derived factor (aggregate realized/derived price, residual revenue, average memberships). |
| `independently_forecast_factor` | Revenue forecast assembled from independently observed factor/component series without deriving the forecast from the same revenue total. |
| `historical_identity_reconstruction` | An identity that algebraically reproduces reported revenue because a required factor was derived from revenue itself; recorded as rejected/non-independent, never ranked as an independent forecast. |
| `historical_revenue_trend` | Explicit low-confidence fallback when no defensible fresh operating identity exists. |
| `conditional_operating_forecast` | Factor identity with material scope/mix limitations (e.g. quarter-only sample, derived aggregate price, subset service perimeter). |
| `insufficient_operating_evidence` | Refusal when neither a supported identity nor a usable historical revenue trend can be built. |

The independent forecast remains completely guidance-blind. Management guidance, analyst estimates
and market-implied expectations cannot enter `compute_independent_operating_forecast`.

## 2. Circularity repairs (WP1)

- **Memberships × ARPU:** a derived ARPU (`revenue / memberships`) is never accepted as observed ARPU.
  The candidate requires an independently reported ARPU series that (a) aligns with the membership and
  revenue perimeter, (b) reconciles economically to the perimeter (median explained share 0.75–1.05),
  and (c) is unique in definition/scope. Regional ARPU series whose geographic labels are lost are
  rejected as ambiguous instead of cherry-picked. When only a derived ARPU exists, a
  `memberships_x_derived_arpu_identity_reconstruction` candidate is recorded as
  `historical_identity_reconstruction` and excluded from eligibility.
- **Units × price:** the old “equipment price = consolidated revenue / units” construction was
  circular and overstated independence. The new candidate requires an explicit service revenue series
  and splits consolidated revenue into service plus non-service. The non-service price is explicitly
  a derived aggregate factor; only the independently observed service series counts toward
  `independently_forecast_revenue_share`. If the service series is a subset (ASML: “of which installed
  base management sales”), the candidate is classified `conditional_operating_forecast` with low scope
  reliability and unresolved perimeter differences rather than claiming a complete equipment split.
- **No fictional residual:** identities no longer add an “other revenue” bucket that is identically
  zero. Zero residual is shown as zero; any unexplained/perimeter difference is explicit.

## 3. Economic scope and identities (WP2)

- Memberships use global/paid membership definitions where available and prefer reported subscription
  revenue. Consolidated revenue is used only as an explicitly broader proxy with separate residual
  revenue; non-subscription/advertising revenue is never silently attributed to memberships.
- Average active memberships are a documented opening/closing stock average, not treated as a
  reported average metric.
- Airline identity forecasts ASM, bounded load factor (`[0, 1]`) and passenger yield separately, plus
  an explicit non-passenger residual. The yield convention is inferred by reconciling implied
  passenger revenue to reported total revenue under plausible scales; residuals are never overwritten
  to force a fit. Historical AM/load/yield-derived RPM is compared to reported RPM where available.
- Component forecasts require mutually exclusive reported components; components summing above
  consolidated revenue (>2% tolerance) are rejected as overlapping rather than rescaled. Residual
  revenue is forecast separately and `explained_share + residual_share = 1`.
- Reported operating margin uses reported statement operating income/revenue and explicitly excludes
  “non-operating” or adjusted rows. Non-GAAP margin guidance is never compared directly with reported
  margin.

## 4. Freshness (WP3)

Freshness statuses are assigned per factor: `current`, `delayed`, `stale`, `discontinued`,
`definition_changed`, `insufficient_history`, `unavailable`.

- A factor record keeps both its own freshness and the freshness at the **latest joint comparable
  period** shared with the other identity factors.
- Essential factor eligibility requires both statuses to be `current` or `delayed`; effective forecast
  freshness is the worst joint/individual status of the factors before candidate ranking.
- `definition_changed` is raised only when a conflict actually matches the selected series' values at
  the conflicting period (or the observation is marked superseded/restated). Cross-definition/segment
  conflicts sharing a canonical metric no longer invalidate an unrelated consolidated total (this
  previously marked MSFT component revenue as changed).
- Discontinued/stale/definition-changed factors cannot support high confidence. NFLX memberships last
  observed 2024-12-31 are `discontinued` at the 2026-12-20 cutoff; the old high-confidence derived-ARPU
  forecast is gone.
- Point-in-time filtering drops observations whose period end or publication date is after the
  analytical cutoff.

## 5. Guidance reconciliation and selection (WP4)

`reconcile_independent_with_guidance` now:

1. Selects only guidance for the explicit annual forecast year matching the assumption's period.
2. Separates historical/expired periods from current-year/TTM guidance and interim guidance. A
   base-year annual or interim target is `incompatible_basis` with that actual period (not an ancient
   Q1 table row). Non-GAAP, FX-neutral, non-reported or wrong-currency guidance is `incompatible_basis`.
3. Converts revenue-level guidance using the frozen independent base revenue and records the
   midpoint, range, conversion denominator and source excerpt.
4. Assesses management evidence by relevant metric history (including conservative favourably-beaten
   guidance) as well as overall credibility, and assesses independent evidence strength from
   classification, confidence, freshness, scope, sample quality and explained share.
5. Uses only the outcomes `independently_corroborated`, `guidance_more_credible`,
   `independent_forecast_more_credible`, `unresolved_disagreement`, `incompatible_basis`,
   `insufficient_evidence`.
6. Never averages independent and management values, never treats missing/ambiguous management
   evidence as evidence of independent superiority, and never automatically adopts guidance.
   `guidance_more_credible` is a recommendation requiring explicit review; the adopted policy base
   remains the independent forecast. Both ordinary analysis and the attribution stage call the shared
   `select_final_forecast_driver`, which enforces this policy.

### Adobe 11.3% independent vs 5.1% management investigation

The gap was not a parsing, midpoint, denominator, currency or accounting error:

- FY2027 management revenue guidance is **$27.90–28.10bn**, midpoint **$28.00bn**, reported-basis USD;
  independent FY2026 base revenue is **$26.642bn**, implying **5.0972%** growth (range 4.722–5.473%).
- The evidence disclosure (`EARN_0000796343-26-000177`) explicitly says FY2026 includes an **additional
  week contributing approximately $520m** versus a typical 52-week year, a headwind when FY2027 is
  compared with the FY2026 base.
- The same release guides FY2027 **ending ARR +~3%**, **Creativity subscription revenue roughly flat**,
  **Productivity high single-digit growth** and **CXO low double-digit growth**. That is economically
  specific evidence of deceleration that the guidance-blind independent model cannot see.
- The independent forecast extrapolates fresh, mutually exclusive reported product-line components
  (subscription/product/services) at about **11.26%** year 1 with high confidence and 100% historical
  identity reconciliation. It has no forward ARR/RPO input by design; RPO is not a direct target here.
- Management's relevant revenue guidance history shows **3 conservative favourably-beaten outcomes and
  1 small miss**; the aggregate low credibility score reflects other metrics/range mechanics and does
  not establish over-optimistic revenue guidance.

Outcome: **`unresolved_disagreement`** — both views have material evidentiary support; guidance has
specific forward ARR/extra-week support while the independent component history is fresh and strong.
Neither automatically dominates. The independent 11.26% remains the adopted policy base, the management
5.10% view is preserved for scenario/uncertainty widening, and manual review is required before any
different adoption decision.

## 6. Production parity and tests (WP5/WP6)

- `orchestrator.analyze_ticker` and isolated stages share `build_operating_intelligence`;
  `stage_valuation_attribution` now calls the shared `select_final_forecast_driver` rather than a
  duplicate final-adoption implementation. The production final-adoption policy never auto-adopts a
  `guidance_more_credible` recommendation.
- `tests/analysis/test_m7_5_3_2_forecast_integrity.py` contains 22 mandatory mathematical/metamorphic
  tests: membership/ARPU and component monotonicity, derived-ARPU circularity rejection, ambiguous
  regional ARPU scope, stale/discontinued and joint freshness gating, cross-definition versus matching
  conflict behavior, future period/publication leakage, component identity compounding, overlapping
  component rejection, airline residual preservation and load-factor bounds, damped-growth bounds, all
  guidance outcomes (corroborated, unresolved, guidance-more-credible recommendation-only, independent
  more credible only with validated weak management history, missing management evidence, FX/non-GAAP
  incompatible, base-year period selection), runtime stage-vs-orchestrator-style bundle parity, and
  shared final-selection adoption policy.

## 7. Known limitations preserved honestly

- NFLX paid membership disclosure is discontinued at the cutoff; no replacement indicator exists in
  frozen evidence. The result is an explicit low-confidence historical revenue trend, not an operating
  identity.
- ASML service series is a reported subset (“of which installed base management sales”); the
  non-service derived price is conditional and low-confidence.
- DAL has only two annual identity transitions and yield convention is inferred; the forecast stays
  low-confidence conditional with explicit ~18% non-passenger residual.
- TSM has no multi-period compatible operating table extraction in the frozen cache; it is refused
  with `insufficient_operating_evidence` (refusal detail `insufficient_operating_history`).
- MSFT annual component history is current for the annual reporting cycle but base alignment lag
  versus the later TTM base caps confidence at medium; quarterly component extraction was insufficient.
- No ticker-specific forecasting logic, allocation/publication gate weakening, live AI, cache deletion
  or broker/trading changes were made.
