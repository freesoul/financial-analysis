# Milestone 7.5.4A — Economic peer discovery and comparative financial intelligence

Status: implemented and accepted offline on `main` (2026-12-26). Live AI: **€0.00** of the €3.00 ceiling;
€3.00 remains unspent. No portfolio-wide AI, full live analyses, subscriptions, broker mutations or cache
deletions were performed.

## Objective

Replace ticker-list / median-P/E peer treatment with a reusable economic comparison system that discovers
candidates from multiple sources, verifies identity and business-model comparability, keeps separate
analytical peer baskets, progressively acquires reusable public peer financials, normalizes accounting and
period differences, produces evidence-grounded comparative intelligence, challenges the frozen standalone
operating forecast, and supports robust relative valuation and business-risk beta review.

## Architecture (extends existing services; no parallel framework)

| Area | Production module | Reuses / relationship |
|---|---|---|
| Canonical economic profile (WP5) | `analysis/economic_profile.py` | Extends existing classification/profile/archetype fields and industry templates; multiple archetypes per company; explicit facts/calculations/AI hypotheses/unknowns. |
| Candidate discovery, identity/business verification, similarity, baskets (WP6–8) | `analysis/peer_discovery.py` | Builds on `analysis/peers.py` (`_tokens`, `_overlap_ratio`, revenue-model signals) and existing provider/SEC/fixture data; AI is optional candidate/profile assistance only. |
| Progressive reusable financial acquisition, normalization, metrics (WP9–14) | `analysis/peer_financials.py` | Reuses `analysis/financial_acquisition.py` as the lightweight acquisition boundary, existing FX/accounting conventions and valuation inputs; append-only canonical-issuer cache. |
| Comparative intelligence, forecast challenge, relative valuation, beta review (WP15–19) | `analysis/peer_comparison.py` | Reuses existing `valuation/cost_of_capital.py` beta/unlevering, `valuation/engine.py` inputs, existing peer-metric shape consumed by `_peer_metrics_for_engine`; standalone DCF stays isolated. |
| Integration and isolated stages (WP20) | `analysis/peer_intelligence.py`, `dev/stages.py`, `scripts/dev.py` | Production orchestrator and isolated stages call the same functions; peer intelligence is exposed separately in ordinary analysis results. |

## Work packages

- **Phase A (7.5.3.2 closure):** genuine `analyze_ticker` integration tests (accepted + unresolved + refused);
  forecast manual-review flags propagate into eligibility/allocation without suppressing research or
  risk-analysis eligibility; six-company valuation comparison regenerated including ASML/NFLX/ADBE causes.
- **Phase B (WP4):** existing peer baseline documented (see `docs/audit/m7_5_4a_peer_discovery.md`).
- **Phase C (WP5–8):** canonical economic profiles; multi-source discovery from frozen filings/evidence,
  existing peer evidence, provider/profile library and controlled AI hypotheses; identity canonicalization
  and cross-listing de-duplication; seven independent baskets; transparent configurable similarity with
  missing-evidence penalty and no valuation-multiple circularity.
- **Phase D (WP9–11):** Level 0–6 progressive acquisition; qualitative fallback; canonical issuer cache with
  append-only versions and selective invalidation; point-in-time filtering; cross-company reuse.
- **Phase E (WP12–14):** normalized metrics with definitions/period/basis/currency/evidence/comparability;
  accounting treatments; negative-denominator selective invalidation; industry templates for software,
  streaming, semiconductors, airlines, energy, banks, REITs and luxury.
- **Phase F (WP15–16):** evidence-grounded performance answers, relative changes, causal uncertainty;
  frozen standalone forecast challenge and mandatory Adobe reinvestigation.
- **Phase G (WP17–19):** robust median/IQR/leave-one-out relative valuation with minimum credible peers and
  refusal; standalone intrinsic valuation isolation; business-risk beta review using existing beta code and
  no industrial Hamada for banks/insurers.
- **Phase H (WP20):** stages `economic_profile`, `peer_discovery`, `peer_identity_resolution`,
  `peer_business_verification`, `peer_similarity`, `peer_baskets`, `peer_financial_acquisition`,
  `peer_financial_normalization`, `peer_metrics`, `peer_operating_comparison`,
  `peer_forecast_challenge`, `peer_relative_valuation`, `peer_beta`, `peer_integration`; CLI `acquire-peers`.
- **Phase I/J (WP21–27):** benchmark/holdout runs, independent reconstruction, robustness tests, 47-issuer
  lightweight coverage, docs and JSON artifacts.

## Constraints and gates

- €3.00 AI ceiling; at least €0.75 reserved for final acceptance; actual live spend is reported in
  `docs/audit/m7_5_4a_acceptance.json`.
- No private portfolio data to AI providers; no private NAV amounts in committed artifacts.
- No ticker-specific production lists/overrides; benchmark fixtures only supply public evidence.
- Relative valuation cannot feed hard claim bounds or silently change the frozen standalone DCF.
- Missing peer evidence is recorded as insufficient and does not raise similarity.
