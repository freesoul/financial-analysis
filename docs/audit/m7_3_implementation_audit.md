# Milestone 7.3 — Security optimization and rebalancing implementation audit

Status: **implemented (7.3A–7.3D); read-only.** The specification is persisted at
`docs/19_security_optimization_and_rebalancing_spec.md` (from `docs/02_development_plan/milestone_7.3.md`).
This audit is **sanitised**: it records coverage, methodology and findings with percentages and
counts only. It contains **no absolute portfolio balances, quantities, tax lots or private reports**;
private outputs are written under the gitignored `.cache/rebuild/portfolio/` directory.

No broker order was placed, cancelled or modified. No subscription was purchased. Milestone 8 was
not started. No live AI spend was incurred (the adversarial review stayed unavailable/offline).

## Packages

| Package | Modules | Responsibility |
|---|---|---|
| 7.3A | `portfolio/expected_returns.py`, `security_assessment.py`, `eligibility.py`, `research_plan.py`, `research_decisions.py` | Conditional expected returns; unified assessment; action-specific permissions + red-flag calibration; research-completion plan |
| 7.3B | `portfolio/optimizer.py`, `optimizer_constraints.py`, `security_covariance.py`, `concentration.py` | Investable base, shrunk security covariance, multi-method optimization, hidden economic concentration, hard/soft constraints |
| 7.3C | `portfolio/multiaccount.py`, `costs.py`, `costs_defaults.py` | Broker/listing implementability, funding, pending orders, transaction costs, Luxembourg tax lots |
| 7.3D | `portfolio/decisions.py`, `counterfactuals.py`, `ai_review.py`, `decision_engine.py` | Per-security classifications, counterfactual comparison, advisory AI adversarial review, CLI + Markdown/JSON/Excel |

## Design invariants honoured

- **Reuse, not duplication.** The 7.2E red-flag portfolio assessment (M4 research + M6 valuation +
  findings) and its acquisition chain (`_acquire_analyses`) supply the analyses; no valuation or
  research pipeline was re-implemented. Visibility is derived from the cached analysis and the
  valuation block.
- **Discount ≠ return.** Expected returns apply an explicit convergence fraction to today's
  valuation gap (full / partial / persistent / contraction); the fundamental component is the DCF
  FCF-per-share yield plus the *fixed* convergence amount, so growth/reinvestment/terminal effects
  are not double-counted. Cash distributions are reported unavailable, not assumed zero.
- **Missing evidence is never health.** Unassessed issuers are `insufficient evidence` and kept at
  their current weight; purchase actions are blocked. Manual-review never forces a sale; risk-reduction
  sales remain permitted.
- **A model cannot clear its own finding.** Analyst-review decisions are dated, evidence-linked,
  expiring and `analyst`-origin; AI-originated upgrades and decisions without evidence are rejected.
- **Deterministic sizing.** Projected-gradient mean-variance with shrunk, capped expected returns and
  shrunk covariance; single-position and turnover caps put excess in cash rather than leverage.
- **No silent relaxation.** Infeasible mandates/alternatives return `infeasible`/`feasible=False` with
  binding constraints and are never recommended.
- **No cross-broker funding.** Purchases are funded from same-broker proceeds and cash; unfunded buys
  are reported, never fabricated. Restricted assets are never funding sources.
- **Tax honesty.** Luxembourg rules are versioned and `conditional`; a universal six-month exemption
  or universal loss-deductibility is not assumed.

## Real-portfolio acceptance (sanitised)

Run against the latest synchronized consolidated portfolio: 67 issuers assessed; security decisions
classify 9 issuers `increase` (fundable within the investable budget), 60 `insufficient evidence`
(retained, not sold), with 0 forced sales. Findings and coverage highlights:

- Security-level covariance: **limited** (13 common monthly returns across 40 securities; 5 without
  enough history reported as missing, never as zero-volatility/independent).
- Optimizer: `turnover_penalized` is the only feasible improvement over current holdings; the
  unconstrained-risk methods are **infeasible** because they exceed the turnover cap (correctly
  reported, not relaxed). Feasibility is never fabricated and per-broker/factor hard constraints are
  evaluated rather than silently dropped.
- Rebalancing: `no_action` — the rebalance-plan purchases fall on issuers without purchase
  permission (insufficient evidence / manual review), so the trade engine rejects them and proposes
  no trades, correctly keeping capital with analysed issuers only. Cash conservation holds; sell
  proceeds are positive and fund same-broker purchases; tax-lot estimates are `conditional` (or
  `unknown` when the holding period cannot be established, never assumed exempt).
- Counterfactual comparison: recommendation `do_nothing` for the full rebalance (material
  concentration and drawdown cost not justified by expected wealth at 5y); trades that would worsen
  concentration/HHI are surfaced.
- Disclosures: acquisition-date (tax-lot) coverage **66%**; IBKR transaction ledger not exposed
  read-only (snapshot lots only). No stale sessions/prices were found in this run.
- Research coverage (fraction of assessed issuers): statements diagnostics / independent valuation /
  management / dependencies ≈ **7.5%** each; expected returns **93%** (includes the labelled market
  baseline for unvalued holdings); implementable decisions restricted to analysed issuers. This
  honesty is the intended behaviour — coverage is limited by cached company analyses, not by the
  decision engine.

Machine-readable summary: `docs/audit/m7_3_acceptance_summary.json` (aggregated percentages/counts).

## Known limitations / follow-ups

- Company-analysis coverage remains the binding constraint; the plan prioritises further research by
  weight × risk × uncertainty × red-flag severity ÷ cache availability.
- IBKR historical transaction ledger is not available read-only, so lot-level holding periods are
  snapshot-derived; this is disclosed per position.
- Security covariance uses monthly returns; short-history securities fall back to a labelled
  placeholder variance in the optimiser (disclosed).
- Cash distributions (dividends/buybacks) are not a field of the research pipeline; expected returns
  are conservative fundamental-plus-convergence estimates, not total-return claims.

## Validation

`tests/portfolio/test_security_optimization.py` (35 deterministic tests) covers expected-return
decomposition, refusals, eligibility/permission invariants (missing evidence, AI self-clearance,
analyst upgrade), optimiser feasibility, locked assets, covariance PSD, transaction costs, FIFO lot
selection, conditional Luxembourg tax, multi-broker/no-cross-funding, pending orders, insufficient-
evidence decisions, counterfactual do-nothing and the adverse/concentration case. Ruff and unfiltered
Pylint pass on the new modules; the full suite is run under `scripts/run-tests.sh`.
