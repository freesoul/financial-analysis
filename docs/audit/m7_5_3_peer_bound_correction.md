# Milestone 7.5.3 WP1 — Peer-derived financial claim bound correction

Execution mode: **RECOMPUTE** on frozen cached evidence and the existing integrated
portfolio baseline; **0 live AI calls / €0.00**; no new acquisition; no full company analysis.

## Defect

`invest.analysis.reliability._compute_claim_bounds` previously converted a peer 75th-percentile
ratio × company revenue × 1.25 conservatism directly into a publishable claim/asset bound
(`peer_ratio_bound`). It also treated a calculated percentile of zero as proof that every
reporting peer disclosed an explicit zero (`peer_explicit_zero_bound`).

Both behaviours were incorrect:

- A statistical peer estimate is a scenario assumption, not a defensible upper bound for an
  issuer-specific legal/financial obligation.
- A zero 75th percentile can occur with positive peer observations (e.g. `[0,0,0,0,0,0.08]`).
  Even when every reporting peer disclosed zero, that does not establish zero for the subject.
- Missing peer fields must remain missing, not explicit zeros.

## Corrected production behaviour

`_compute_claim_bounds` now emits an explicit evidence taxonomy:

- `direct_issuer_disclosed_observation`
- `explicit_issuer_disclosed_zero`
- `independently_corroborated_absence`
- `deterministically_derived_issuer_bound`
- `evidence_grounded_contractual_bound`
- `statistical_peer_estimate`
- `analyst_assumption`
- `unbounded_unresolved_claim`

Peer ratios are preserved under `peer_estimates` and `peer_estimate_sensitivity` with peer counts,
explicit-zero peers, missing peers, nonzero observations and a conditional low/high per-share
sensitivity range (`publishable_bound=false`). They never populate `claim_bounds`/`asset_bounds`
and never establish publishability. Only issuer-specific corroboration (explicit issuer zero,
independently corroborated absence, deterministic issuer derivation, or evidence-grounded
contractual bound) can bound an unresolved claim for publication. Stale observations remain
historical evidence only.

Regression tests cover the `[0,0,0,0,0,0.08]` zero-percentile defect, all-zero peer disclosure
(which still does not bound the subject), missing-vs-explicit-zero peers, peer-only refusal, and
issuer-specific corroborated bounds.

## Revalidation: AMZN and AVGO

Baseline: `.cache/rebuild/portfolio/m7_5_2b_corrected_after/portfolio-analyze.json`
(47 research-eligible issuers), revalidated through the real cached-analysis path
(`_revalidated_cached_analysis` → `revalidate_components`).

| Issuer | Previous evidence | Previous status | Corrected evidence | Corrected status |
|---|---|---|---|---|
| AMZN | `minority_interest` bounded by peer p75 ratio 0.88% × revenue × 1.25 = **8,774.6** (`peer_ratio_bound`) | Publishable valuation + authoritative expected return; allocation ineligible; conditional bridge | Peer-only statistical estimate retained for conditional sensitivity (6 peers, 4 explicit-zero, 2 positive); no issuer-specific corroboration; **unbounded unresolved** | Publication **withheld**, authoritative expected return **withdrawn** (diagnostic only), allocation remains ineligible; `unbounded_senior_claims_point_estimate_refused` |
| AVGO | `minority_interest` peer p75 = **0.0** treated as all-zero peer bound; `short_term_investments` peer bound **19,271.6** (recovery later resolved STI and leases, leaving minority) | Publishable valuation + authoritative expected return; allocation ineligible; conditional bridge | `minority_interest` peer-only statistical estimate (p75 zero with positive observations, not all-zero); **unbounded unresolved** | Publication **withheld**, authoritative expected return **withdrawn** (diagnostic only), allocation remains ineligible; same blocker |

## Portfolio effect (research-eligible denominator = 47 issuers)

| Metric | Before | After |
|---|---:|---:|
| Publishable valuations | 7 (30.43% NAV) | **5 (23.10% NAV)** |
| Authoritative expected returns | 7 | **5** |
| Allocation-eligible issuers | 0 | **0** |
| Withdrawn publishable valuations | — | **AMZN, AVGO** |
| Remaining publishable | ADBE, GOOG, MU, NFLX, NVDA | ADBE, GOOG, MU, NFLX, NVDA |

The honest coverage reduction is accepted: no safeguard was weakened and no peer-only estimate
was reclassified as a bound.

## Artifacts

- Machine-readable: `docs/audit/m7_5_3_peer_bound_correction.json`
- Recompute script: `docs/audit/m7_5_3_peer_bound_correction.py`
- Private issuer matrix (gitignored): `.cache/audit/m7_5_3_peer_bound_issuers.json`
