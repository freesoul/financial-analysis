# Milestone 7.3.6 — Cost, runtime and cache audit

**Date:** 2026-12-25
**Frozen commit evaluated:** `63ee39c7c7ad9d6f866e91e384558354d4d2901f`
**Budget context:** configured monthly AI budget €50; default per-run allowance €15. Total provider-estimated AI spend attributed to this milestone's live experiments: **€2.3028** (well below the €10 experiment budget), 194 paid calls; 89 additional local-cache hits cost €0. No paid call was repeated where deterministic evidence or a recorded response sufficed.

## Validation tiers

| Tier | Check | Measured | Notes |
|---|---|---|---|
| L1 targeted unit tests | `tests.analysis.test_operating_drivers` (74 tests) | 0.23 s | All targeted modules pass; 141 modules in full suite |
| L2 isolated report regeneration | `render_company_report` on frozen ADBE quick result | 0.03 s | No acquisition/AI; output 65 KB Markdown |
| L3 full offline replay | `NFLX` quick | 2.72 s | `INVEST_OFFLINE=1`, warm recorded cache, zero paid calls |
| L3 full offline replay | `ADBE` quick | 3.27 s | Same; base value/archetype/segments/deps/news identical to live except cost accounting (€0 offline) |
| L4 full regression | `scripts/run-tests.sh` (141 modules, 24 workers) | 7.4 s | All green |
| L5 live acceptance | quick/standard/deep + 8-company benchmark + 4-company holdout | see below | Bounded per-run budget, point-in-time cutoff 2026-12-20 |

## Live experiment spend (provider-estimated, EUR)

| Bucket | Paid calls / cost | Notes |
|---|---:|---|
| NFLX (quick v1/v2/final, standard, deep, offline attempts) | €0.4406 | Only adversarial/uncached planner calls paid; most roles served from recorded cache |
| ADBE (quick v1/v2/final, standard, deep, offline attempts) | €0.4307 | Same |
| Holdout UNH / DE / TSM / VICI | €0.1165 / €0.1032 / €0.0823 / €0.1108 | Fresh isolated scoped caches; no shared AI/result responses |
| Benchmark XOM / DAL / ASML / JPM / O / SAP | €0.1249 / €0.1255 / €0.1125 / €0.1210 / €0.1284 / €0.1156 | Quick production runs |
| Shared role entries (planner/classifier/adversarial with no ticker key) | €0.16 approx | Attributed across companies in ledger |
| **Total** | **€2.3028** | 288 ledger rows: 185 ok (194 paid calls incl. multi-call roles), 89 cached, 14 zero-cost offline error rows |

Estimated per-company result metadata: ADBE quick final 12 calls / €0.0139 (mostly cached); NFLX quick final 12 calls / €0.0120; cold holdout quick runs 10 calls each / €0.082–€0.116; standard runs 14 calls / €0.16; deep runs 15–16 calls / €0.17–€0.19.

## Runtime observations

- Cold quick runs (new tickers / fresh holdout cache): ~2.5–3.5 minutes wall-clock including free SEC/FMP evidence acquisition and 10 sequential AI role calls, dominated by provider latency.
- Warm-cache quick runs (NFLX/ADBE final after recorded evidence/AI): ~30–60 seconds, with most roles local-cache hits.
- Standard ~2–4 minutes; deep ~3–5 minutes when uncached; offline replay <4 seconds.
- **Recorded environment failure:** running standard and deep for the same ticker concurrently against the shared cache caused `metrics.json.tmp` replacement `FileNotFoundError` in the two standard processes. They were re-run sequentially after the deep runs finished; final artifacts are complete. This is an execution-infrastructure concurrency race (same ticker, shared cache), not an analytical defect; future parallel live runs should use isolated per-run caches or avoid same-ticker concurrency.

## Cache audit

| Path | Size / count | Treatment |
|---|---:|---|
| `.cache/invest` (total) | 2.4 GB | Preserved; nothing deleted |
| `.cache/invest/analyze` | 1.9 GB, 107 ticker/root entries | Shared point-in-time evidence cache reused; new XOM/DAL/O evidence downloaded and cached once |
| `.cache/invest/analyze/_ai_cache` | 8.8 MB, 850 HTTP fixtures | Recorded provider/AI responses reused for offline replay |
| `.cache/invest/ai` | 2.6 MB, 269 files | Usage ledger and result/AI cache preserved |
| `.cache/invest/dev` | 192 MB, 12 scoped files | New scoped holdout caches and copied raw holdout/groupA outputs; separate from shared cache |

- **Warm-cache reuse demonstrated:** live NFLX/ADBE quick runs recorded responses; subsequent `INVEST_OFFLINE=1` replays reproduced identical base values, archetypes, segments, dependencies and news with zero network/logging calls and sub-4-second runtime.
- **Cold-start discipline:** holdout companies used fresh isolated `--cache-dir .cache/invest/dev/m736_holdout/<ticker>` caches; no shared caches were deleted or reset to simulate cold starts.
- **Cost discipline:** deep/standard used recorded/deterministic evidence where available; benchmark/holdout claims were verified from free SEC/issuer documents; no paid research provider was added. Remaining live spend is well inside budget.
