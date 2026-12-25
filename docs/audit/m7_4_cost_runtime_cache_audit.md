# Milestone 7.4 — Cost, runtime and cache audit (WP14 support)

All runs were offline against recorded data; zero live provider/AI calls and zero monetary spend.
No shared cache was deleted. Private caches and the private integrated report remain under the
gitignored `.cache/` tree.

## Runtime measurements (offline)

| Operation | Time | Notes |
|---|---:|---|
| Full offline regression suite (`scripts/run-tests.sh -j 8`) | 9.9 s | 153 test modules, all green |
| Integrated `portfolio analyze --latest --offline --market-data .cache/reports/market_data.json` | 4.3 s | full research plan/execution, decision report, covariance, stress, optimization, counterfactuals and JSON/MD/XLSX output |
| Integrated `portfolio analyze --latest --offline` (no market data) | ~1.1 s | covariance/stress explicitly unavailable; FX limitation disclosed |
| 28-scenario acceptance harness (`m7_4_experiments.py`) | 31.1 s | includes 28 controlled/real integrated scenarios and invariant assertions |
| 7.4 independent reconstruction (69 checks, stdlib only) | ~1 s | no production calculation imports |
| 7.3.1 independent reconstruction | 0.022 s | 17/17 checks |
| L2 isolated stage on frozen report (existing workflow) | <0.2 s | no acquisition/AI |

## Research plan cost estimate (deterministic, not spent)

For the real book's full auto-depth plan over 31 missing issuers:

- estimated provider requests: **662**;
- estimated AI calls: **355**;
- estimated tokens: **2,309,000** (1,916,000 input / 393,000 output);
- estimated expenditure: **€3.62** (plan estimate at recorded pricing/model; budget cap €0 in the
  offline run, so executed spend = €0 and 0 AI calls);
- expected NAV research-availability improvement: **+55.02 pp** (44.98% → 100% of
  research-eligible NAV weight), subject to budget; within-budget improvement €0 in this run.

Budget exhaustion was exercised deterministically with a €0.50 cap: a priority prefix completed,
spend stayed within cap (€0.40), completed analyses were preserved, and remaining priorities were
reported for resumption. Estimate-only/plan-only mode forces cache-only execution (`estimated_spent_eur = 0`,
no live research or AI), verified in `tests/portfolio/test_m7_4_integrated.py`.

## Cache inventory and reuse

| Private cache/artifact | Size / count | 7.4 behavior |
|---|---|---|
| `.cache/invest/analyze` (company research cache) | 1.9 GB; 33 `*/analysis.json` | indexed read-only by the acquisition library; reused 24/55 research-eligible issuers; never deleted |
| `.cache/reports/research` (exported analyses) | 34 MB; 20 JSON files | wrapper exports unwrapped and indexed; 24 successes matched by verified identity |
| `.cache/invest/ai` (AI result cache/usage ledger) | 2.7 MB; 457 files | reused by content-addressed request; 0 new AI calls/spend in 7.4 offline runs; estimate-only/AI reuse verified |
| `.cache/reports/market_data.json` (recorded market data/FX) | 66 MB | loaded read-only for covariance/stress and FX injection before accounting |
| Private integrated report (`.cache/rebuild/portfolio/portfolio-analyze.*`) | JSON 35 MB, Markdown 72 KB, XLSX 16 KB | generated from one canonical report object; JSON/MD/XLSX agree; gitignored |
| Private research resume state | small JSON under `.cache/rebuild/portfolio/` | resumable state; no raw secrets; gitignored |

## Selective invalidation and cache hygiene

- Price-only refresh: 8 affected consumers, 7 unaffected; company research and
  management/guidance/red-flags/thesis AI conclusions remain reusable; only adversarial review
  requires re-analysis.
- Macro factor refresh: `DependencyResultCache.invalidate_factor` invalidates dependent consumers
  only; unrelated issuer analyses remain cached and reusable.
- Company filing change: selective refresh of 1/55 issuers; 54 planned depths unchanged.
- Repeated identical analysis: deterministic replay (same selection, status, volatility, expected
  return, trades and provenance, zero mismatch), zero repeated AI calls, zero spend.
- The acquisition library records the match basis and schema status per issuer; legacy/incompatible
  caches are rejected explicitly rather than silently reused.

## Cost/resource limitations

- 31 missing issuers remain uncached; closing them with the full plan is estimated at €3.62 and
  2.3M tokens (deterministic estimate, not a quote from a provider), before live validation of
  research quality.
- Full unfiltered Pylint and pre-existing ruff findings are unchanged baselines (see
  `m7_4_acceptance.md`) and do not consume runtime budgets.
- No paid research was needed for 7.4 acceptance because the objective was integration and
  offline correctness; any future live acceptance must reuse recorded responses and state its
  resolved uncertainty and budget cap before execution.
