# Milestone 7.4 — Merge reconciliation (WP1)

Branch: `feat/portfolio-integration` (isolated worktree). Base: accepted `main` at `888d79d`.

## Merge performed

- Merged the frozen `feat/milestone-7.3.1` tip (`24a0de8`) into `feat/portfolio-integration` with a non-fast-forward merge commit: `367ed84` (`Merge frozen feat/milestone-7.3.1 into feat/portfolio-integration`).
- The only text conflict was in `PROGRESS.md`; both milestone status entries were kept and the conflict markers were removed in `266a5bb` (`docs: resolve PROGRESS merge conflict`).
- The frozen 7.3.1 branch was not modified. Original 7.3.1 and 7.3.6 acceptance artifacts are preserved unchanged.
- `docs/02_development_plan/milestone_7.4.md` was persisted into the repository in `acc1b01`.

## Semantic reconciliation

The 7.3.1 branch is the newer, benchmark-validated line of work, so conflicting analytical behavior follows 7.3.1 where the two lines overlapped. The following integration surfaces were inspected after the merge and then re-verified by the full suite:

| Surface | 7.3.1 behavior retained | 7.4 integration change |
|---|---|---|
| `portfolio/expected_returns.py` | exact DCF roll-forward, convergence scenarios 1/3/5/10y, shareholder distribution bases, share-count audit, conditional implied payout | canonical return-basis classification and provenance; publishable/withheld gates preserved; conditional flag now aligns with canonical conditional basis |
| `portfolio/eligibility.py` | action-specific permissions, valuation-driven allocation gate, manual-review rules | red-flag `blocked`/`unassessed` purchase gates propagated from assessment components; publishable gate now populated on production assessments |
| `portfolio/security_assessment.py` | component-honest assessment, listing price rows, red-flag component | red-flag critical findings & purchase eligibility propagated; listing valuation comparison withheld when valuation/listing currency differs without verified conversion |
| `portfolio/counterfactuals.py` | implementable trade-based alternatives, net-cost/env wealth, do-nothing semantics | alternative set extended (contributions-only, risk-reduction-only, strategic-adjustment, deferred-pending-research); basis compatibility and insufficient-research withholding; cash/contribution deployment fixed; mandate-infeasibility logic no longer marks feasible rebalances infeasible |
| `portfolio/optimizer.py` / `optimizer_constraints.py` | convergence/feasibility/eligibility separation, hard constraint enforcement, permission weight bounds | strategic soft/hard/user-target modes, explicit constraint enforcement statuses, unsupported mandatory constraint blocks authoritative publication, security covariance consumed instead of placeholder, generic baseline not counted as valuation-driven available |
| `portfolio/security_covariance.py` / `decision_engine.py` | shared 7.1.3 covariance engine, shrinkage, PSD, stress correlation | covariance annualized once at the security boundary; stress floor applies to all off-diagonal correlations; optimizer receives the covariance block |
| `redflags/portfolio_service.py` | acquisition chain, per-issuer isolation, research eligibility and coverage | cache-root + exported analyses indexing, wrapper unwrapping, identity matching, schema-version rejection, no base-symbol issuer merge, preacquired outcomes reuse |
| `cli.py` | existing security/portfolio commands | unified `portfolio analyze` command; market FX injected into the raw portfolio before accounting; no change to existing command semantics other than shared validation improvements |
| `tests/` | 7.3.1 tests retained and strengthened | new 7.4 test modules plus regression tests for every review repair; no existing threshold relaxed |

## Verification after merge and integration

- Full offline suite after the merge: 153 modules green.
- Full offline suite after all 7.4 work and review repairs: **153 modules OK in 9.9s** (`scripts/run-tests.sh -j 8`).
- Existing 7.3.1 independent reconstruction: **17/17 checks passed**.
- 7.4 independent reconstruction: **69/69 checks passed**.
- 7.4 integrated acceptance harness: **28 scenarios, 0 invariant failures**.
- Ruff check: 10 findings, identical to the `main` pre-existing baseline (none in 7.4 files).
- Ruff format check: 33 pre-existing files on `main`; branch count matches baseline after formatting modified/new files.
- Unfiltered Pylint: branch **9.93/10** vs pre-existing `main` baseline **9.92/10**; no filtering or thresholds relaxed.

No merge into `main` was performed. All work remains on `feat/portfolio-integration` for review.
