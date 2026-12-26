# Milestone 7.5.6 — Component testing and verification evidence

Run `python3 docs/audit/m7_5_6_component_testing.py` (writes
`.cache/rebuild/portfolio/m7_5_6/component_testing_results.json`) and
`scripts/run-tests.sh -j 8` for the full regression suite. All commands are offline; no paid AI
calls are made.

| Work package / checkpoint | Command (via `scripts/run-tests.sh uv run python -m unittest ...`) | Result |
|---|---|---|
| WP1 classification | `test_m7_5_6_classification`, `test_m7_5_6_classification_revalidation`, `test_classification`, `test_company_intelligence` | 101 tests OK (4.1 s) |
| WP2 capital claims/revaluation | `test_m7_5_6_claim_evidence`, `test_m7_5_6_revalidation_integration`, `test_m7_5_6_short_term_investments_absence`, `test_m7_5_2b_correctness`, `test_m7_5_2b_reconciliation_claims` | 87 tests OK (4.4 s) |
| WP3/WP4 bounds & distributions | `test_m7_5_6_expected_returns`, `test_m7_5_6_distributions`, `test_m7_4_returns`, `tests.dev.test_stages` | 102 tests OK (3.8 s) |
| WP5/WP6/WP7 adversarial & explanations | `test_m7_5_6_adversarial_validation`, `test_m7_5_6_eligibility_explanations`, `test_m7_5_6_explanations`, `test_generic_analysis`, `test_m7_4_eligibility` | 82 tests OK (0.1 s) |
| WP8/WP10/WP11 operating, conditions, dependencies | `test_m7_5_6_operating_extraction`, `test_m7_5_6_operating_pipeline`, `test_m7_5_6_dependencies`, `test_m7_5_6_share_units`, `test_m7_5_6_conditions`, `test_conditions` | 51 tests OK (0.4 s) |
| Checkpoint WP6 benchmark | `python3 docs/audit/m7_5_6_adversarial_benchmark.py` | Exit 0; holdout TP/FP/FN/TN 11/0/0/14, training 1/0/11/21 (adjudicated legacy labels), see results JSON |
| WP16 independent verification | `python3 docs/audit/m7_5_6_independent_verification.py` | 9 companies, 90 checks: 76 pass, 14 warn, 0 fail; see `m7_5_6_independent_verification_results.md` |
| Checkpoint B/G offline portfolio | `python3 docs/audit/m7_5_6_build_portfolio.py --checkpoint F` | 0 AI calls; 21 full-research docs, 12 publishable valuations (50.34% research NAV), 21 quantified-dependency issuers (65.2% NAV), 0 allocation eligible; private report/dossier rebuilt |
| Checkpoint D/E live experiment | `python3 docs/audit/m7_5_6_cohort.py run ... --stage-cap-eur ...` | 13 live attempts/160 calls/€1.7293 ledger incremental; 11 usable new full-research docs; MC failed honestly; details in `m7_5_6_company_research_experiment.md` and `m7_5_6_cost_benefit.md` |
| Full L4 regression | `scripts/run-tests.sh -j 8` | **201 modules OK** (199.6 s) |

Additional checks: changed-file `uv run ruff check` and `uv run ruff format --check` clean (51
Python files); `uv run pylint` on changed production modules 9.91/10 (style/complexity/duplicate
code warnings retained honestly; functional issues found were fixed); privacy review confirmed
tracked audit docs contain only public issuer info and aggregate sanitized metrics, with private
portfolio outputs under gitignored `.cache/reports/portfolio/7_5_6/`. Frozen benchmark/holdout
digests were verified before evaluation and the historical training fixture was not edited.

| Checkpoint | Evidence |
|---|---|
| A — frozen 7.5.5 baseline | `m7_5_6_baseline.md/json`; hashes under `.cache/rebuild/portfolio/m7_5_6/baseline/` |
| B — deterministic recovery (€0 AI) | offline portfolio rebuild to 10 publishable valuations; claim/classification integration tests |
| C — free acquisition/preflight (€0 AI) | preflight records under `.cache/rebuild/portfolio/m7_5_6/preflight/`; cohort cache growth table in experiment doc |
| D — pilot (cap €0.75) | KO and MCD complete/publishable; cost €0.2806; pilot review found issues fixed in WP1/2/4/5 |
| E — expanded cohort (cap €3.00) | remaining cohort plus KO rerun; incremental total €1.7293 (ledger) |
| F — targeted investigation | classification/guard and claims/expected-return fixes applied; no full-pipeline rerun loops; KO rerun only after defects fixed |
| G — final offline integration | rebuilt report/dossier with `INVEST_OFFLINE=1`, 0 AI calls; 201-module L4 and component groups pass |
