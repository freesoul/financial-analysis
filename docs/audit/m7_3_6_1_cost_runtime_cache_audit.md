# Milestone 7.3.6.1 — Cost, runtime and cache audit

- Branch: `feat/financial-correctness` (base `main@78f4f90`), cutoff `2026-12-20`.
- Budget cap: €5 additional live AI/paid search; no new subscriptions or purchases; no private
  portfolio data sent externally.

## Recorded live AI spend (completed runs)

| Run | Result | Calls | Estimated cost (€) |
|---|---|---:|---:|
| FICO quick (fresh holdout) | complete (diagnostic; economic blocker) | 13 | 0.165897 |
| RTO quick (fresh holdout) | partial (claims/reconciliation refusal) | 12 | 0.137769 |
| UNP quick (fresh holdout, first run) | complete (misclassified commodity; preserved) | 13 | 0.149268 |
| UNP quick post-repair | complete (railroad canonical) | 13 | 0.013710 |
| ASML quick regression | complete | 14 | 0.153673 |
| ASML quick regression (review-fixed currency) | complete | 14 | 0.000000 (cache reuse) |
| ADBE quick regression (first live) | complete | 12 | 0.013520 |
| TSM quick regression | complete | 12 | 0.141761 |
| DE quick regression | partial (no crash; claims refused) | 12 | 0.149261 |
| **Recorded completed total** | | | **0.924859** |

Additional interrupted/aborted runs: one ADBE run failed in red-flag context building before its
usage was persisted (conservative upper estimate €0.16), one O quick attempt timed out at 300 s
without producing a report (conservative estimate ≤€0.05), and the final ADBE/TSM/DE review-fix
batch was aborted during execution after ADBE completed. Conservative total including these is
**≤€1.15**, leaving ≥€3.8 of the €5 cap. No paid search spend was incurred.

## Runtime

- Full test suite: **1863 tests in 46.2 s** (last full run before the final review-fix batch;
  targeted 36-test correctness module also green).
- Ruff check on changed/new files: green; full repository check has 8 pre-existing `RUF001`
  ambiguous-apostrophe errors in `tests/analysis/test_guidance_integration.py` (baseline, untouched).
- Ruff format check: new/changed files formatted; repository baseline has 30 pre-existing
  unformatted files.
- Pylint: changed source files 9.86/10; new test/reconstruction files 10.00/10; full unfiltered
  `pylint src tests` 9.86/10 (repository fail-under threshold of 10 is not met by baseline either;
  pre-existing duplicate-code/cyclic-import/complexity findings dominate).

## Cache behaviour

- Reused persistent `.cache/invest`, recorded HTTP/AI caches and recorded primary documents throughout.
- No shared caches were deleted. `.cache` is git-ignored and must not be committed.
- Frozen 7.3.6 artifacts remain untouched; new post-repair outputs are written separately.
- Live runs reused AI cache where prompts matched (ASML review rerun €0; UNP post-repair €0.0137).
