# Milestone 7.4 — Acceptance and final engineering verification

Branch: `feat/portfolio-integration` (isolated worktree, not merged into `main`). Offline,
deterministic, read-only; no broker mutation, no subscription, no live AI/provider calls.

## Final verification results (actual)

| Check | Command | Result | Baseline/notes |
|---|---|---|---|
| Complete offline test suite | `scripts/run-tests.sh -j 8` | **153 modules OK in 9.9 s** | all green; no tests disabled/relaxed |
| Existing 7.3.1 numerical reconstruction | `uv run python docs/audit/m7_3_1_reconstruction.py` | **17/17 checks passed** | preserved original script/artifacts |
| Updated integrated acceptance experiments | `uv run python docs/audit/m7_4_experiments.py` | **28 scenarios, 0 invariant failures** | sanitized table/results regenerated; ~31 s offline |
| 7.4 independent reconstruction | `uv run python docs/audit/m7_4_independent_reconstruction.py` | **69/69 checks passed** | stdlib only, no production calc imports |
| Risk reconciliation | `docs/audit/m7_4_risk_reconciliation.md` | **69/69 independent checks** | F1 annualization, F2 FX injection, F3 optimizer covariance resolved |
| Ruff check | `uv run ruff check src tests docs/audit/m7_4_experiments.py docs/audit/m7_4_independent_reconstruction.py` | 10 findings | **identical to pre-existing `main` baseline**; none in 7.4 files |
| Ruff format check | `uv run ruff format --check src tests` | 33 files would be reformatted | **identical to pre-existing `main` baseline**; modified/new files formatted, no unrelated cleanup |
| Full unfiltered Pylint | `uv run pylint src/invest` | **9.93/10** (exit 30 fail-under 10) | pre-existing `main` baseline **9.92/10**; unfiltered, not hidden, threshold not relaxed |

The pre-existing ruff/pylint findings are unchanged code-quality baselines on `main` (e.g.
`analysis/news.py` long line, `valuation/engine.py` import order, existing guidance integration
test quote characters); they are recorded rather than attributed to 7.4 or suppressed.

## Acceptance outcomes

- **Merge/integration:** frozen 7.3.1 merged with non-fast-forward merge; only `PROGRESS.md`
  conflict; PROGRESS resolved; no semantic clobber; full suite green.
- **Return honesty:** company-specific expected return covers 6.91% of covered expected-return
  weight (8/55 issuers); generic fallback 93.09%; recommendation `do_nothing` /
  `withheld_insufficient_research` (`insufficient_company_specific_research`); current portfolio
  explicitly **not** claimed optimal. Price-only vs total-return incompatibility is withheld; missing
  returns are not zero; generic baseline is not company-specific or valuation-driven eligible.
- **Shareholder return / share counts:** canonical bases, conditional flags aligned, horizons
  1/3/5/10y annualized and cumulative, 24 issuers with share-count audit; share-count substitution
  prevented.
- **Risk:** covariance annualized at boundary (7.8328% annual; earlier 2.26% was monthly units on
  the complete book); covariance limited (120 obs, 50.83% shrinkage, 30 estimated / 10 substituted /
  15 missing, PSD, fingerprint verified); optimizer current volatility 7.8328% equals shared
  covariance (placeholder eliminated); stress floor applied to all off-diagonal correlations;
  independent stress/volatility checks pass.
- **Coverage:** 67 issuers; 55 research-eligible; 24 compatible cached analyses reused, 31
  deferred offline; 0 live spend/AI calls. Primary missing-coverage root causes account for 94.21%
  of accounting NAV: missing company research 64.37% (42), insufficient management evidence 13.54%
  (16), unsupported specialized methodology 5.02% (5), unresolved claims 4.97% (1), unavailable
  provider 4.78% (2), material red flags 1.53% (1); remaining 5.79% cash. Research availability is
  not reported as valuation publishability (0 publishable point-estimate rows in this run).
- **Allocation/constraints/transactions:** strategic soft/hard/user-target modes distinct; hard
  mandate and impossible mandate explicit; constraints carry enforced/partially_enforced/
  unsupported/not_applicable statuses; unsupported mandatory constraints block authoritative
  publication; restricted/locked never traded; cash-only/contributions-only deploy in a permitted
  controlled fixture (no sales/unfunded buys) and remain permission-blocked on the real book;
  taxes on signed sell quantities fixed, missing lots/cost basis/snapshot dates yield explicit
  unknown/conditional tax; multi-currency costs converted to base with FX cost.
- **Unified reporting:** `invest portfolio analyze` supports `--latest`, `--research-depth
  auto|cached|quick|standard|deep`, `--budget`, `--base-currency`, `--format`, `--report`,
  `--plan-only/--estimate-only`, scenarios, refresh/missing/all, strategic/user targets; one
  canonical report object renders 22 sections consistently to JSON/Markdown/Excel; private
  artifacts under `.cache/rebuild/portfolio/` (`portfolio-analyze.json`/`.md`/`.xlsx`).
- **Concurrency/caching:** selective invalidation verified; identical replay deterministic with zero
  repeated AI calls/spend; failures preserve successes; budget cap respected; caches never deleted.
- **Independent review:** critical C1/C2 and major M1–M7 findings fixed with regression tests;
  minor findings fixed; residuals documented (`m7_4_integration_review.md`).

## Deliverables produced

- `docs/02_development_plan/milestone_7.4.md`
- `docs/audit/m7_4_merge_reconciliation.md`
- `docs/audit/m7_4_analytical_contracts.md`
- `docs/audit/m7_4_research_coverage.md`
- `docs/audit/m7_4_expected_return_validation.md`
- `docs/audit/m7_4_risk_reconciliation.md`
- `docs/audit/m7_4_experiments.py`, `docs/audit/m7_4_experiments_results.json`, `docs/audit/m7_4_experiments_table.md`
- `docs/audit/m7_4_independent_reconstruction.py`, `docs/audit/m7_4_independent_reconstruction_results.json`
- `docs/audit/m7_4_integration_review.md`
- `docs/audit/m7_4_cost_runtime_cache_audit.md`
- `docs/audit/m7_4_recommended_next_priorities.md`
- `docs/audit/m7_4_acceptance.md`
- Production code: `portfolio/integrated.py`, `selective_inputs.py`, `research_orchestration.py`,
  `contracts.py`, extended `coverage.py`, `decision_engine.py`, `counterfactuals.py`,
  `expected_returns.py`, `optimizer.py`, `optimizer_constraints.py`, `strategic.py`,
  `security_assessment.py`, `security_covariance.py`, `eligibility.py`, `redflags/portfolio_service.py`,
  `cli.py` (`portfolio analyze`), plus 10 new 7.4 test modules and strengthened existing tests.
- Private (gitignored) integrated report generated at `.cache/rebuild/portfolio/portfolio-analyze.{json,md,xlsx}`.

## Privacy verification

- Generated 7.4 artifacts contain no absolute balances, quantities, account ids, or tax lots;
  scenarios/docs report only percentages, NAV fractions, per-100k normalised wealth, counts,
  statuses and booleans.
- The integrated report is private/gitignored under `.cache/`.
- Pre-existing tracked leakage from historical milestones was flagged by review (not introduced by
  7.4 and not modified in an unrelated cleanup): `docs/audit/m7_1_1_risk_report_real_market.json`,
  `docs/audit/m7_3_5_baseline_reconstruction.json`, `docs/audit/m7_3_6_benchmark_evaluation.json`.
- No raw broker/portfolio file was added to Git.

## Residual limitations (explicit)

1. One snapshot cash row lacks a currency (≈1.52% of NAV), treated as base EUR with a disclosed
   `missing_cash_currency` warning; its FX risk is omitted.
2. One broker reconciliation data-quality error and 3 warnings remain disclosed; decisions are not
   presented as executable while unreconciled.
3. 31 research-eligible issuers remain uncached offline; 0 publishable point-estimate valuations in
   this run, so valuation-driven optimization is ineligible and active recommendations are withheld.
4. Per-asset risk contributions and non-selected optimizer target weights are not fully serialized
   in JSON (Euler identity/current volatility verified independently).
5. The shared risk engine is periodic monthly internally; annualization is applied once at the
   security-covariance boundary (do not double-annualize).
6. Pre-existing lint/format findings on `main` are recorded, not fixed as unrelated cleanup.

## Completion verdict

Milestone 7.4 functionality is implemented across WP1–WP18, integrated, offline-verified and
independently reviewed with all critical/major findings repaired and re-tested. Branch
`feat/portfolio-integration` is ready for review and remains unmerged into `main` per instructions.
