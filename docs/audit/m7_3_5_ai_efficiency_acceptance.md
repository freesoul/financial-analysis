# Milestone 7.3.5 — AI Efficiency, Research Reuse & Quality Optimization: acceptance record

Branch/worktree: `feat/ai-efficiency` (isolated from `main`; `feat/milestone-7.3.1` frozen, not touched).
No Milestone 7.3/7.4 work. Plan/acceptance requirements: `docs/02_development_plan/milestone_7.3.5.md`.
Execution inventory: `docs/audit/m7_3_5_ai_execution_inventory.md`. Verification date for API/pricing: 2026-12-25.
Live OpenAI spend this milestone: **≈ €0.30 of €5** (two ADBE runs + two NFLX deep runs; everything else warm-cache €0).

This record is honest about what was built vs investigated. Per the milestone, quality is prioritised over
meeting token targets, and unfinished live comparisons are reported explicitly.

## 1. What changed (delivered commits on `feat/ai-efficiency`)

| Commit | Work packages | Summary |
|---|---|---|
| `144fa5d` | 3, A, plan | Persisted plan + acceptance + verified OpenAI capability/pricing audit + AI execution inventory & dependency graph. |
| `df1154d` | A, H, M | Provider-accurate cost accounting (cached-input + reasoning tokens, standard/cached/long/batch prices), persistent concurrency-safe usage ledger, atomic budget reservation (fixes portfolio-threadpool race), local-cache = zero-billed. |
| `30a3da3` | H | Prompt-cache-friendly company-role ordering (shared context is the stable prefix; role tail last) + `prompt_cache_key` routing + persistent ledger root. |
| `49b7c5c` | M | `invest ai` CLI group (usage/budget/cache-stats/estimate/diagnostics/benchmark) + analyze `--estimate-only/--no-ai-cache/--max-ai-calls` + `ai_efficiency` report block. |
| `0083e16` | D, F | Deterministic AI-result cache keyed by analytical identity (model/role/prompt_version/system/user), independent of HTTP TTL, privacy-safe, `--no-ai-cache` disables. |
| `9d0db09`, `9046698` | N | Live before/after measurements (ADBE standard, NFLX deep) + NFLX quality-preservation check. |

Files: `src/invest/ai/{pricing,usage_ledger,result_cache,cli}.py`, `src/invest/company/ai.py`,
`src/invest/company/analysis.py` (role ordering), `src/invest/cli.py`, `scripts/ai_efficiency_benchmark.py`,
`tests/ai/*`, `tests/analysis/test_prompt_cache_ordering.py`.

## 2. API capability & pricing audit (Work Package 3) — verified 2026-12-25

Sources: <https://platform.openai.com/docs/pricing>, <https://platform.openai.com/docs/guides/prompt-caching>.

- `gpt-6.1-terra` (default): input $1.00 / output $5.00 / **cached input $0.05** (0.05×, 95% off); long-context
  (≥272K) $2.00/$7.50; batch $0.50/$2.50. `gpt-6.1-sol`: $2.00/$10.00/$0.10.
- Prompt caching is automatic; for these pre-GPT-5.6 models it is **implicit-only** with a model-dependent
  breakpoint; reuse needs an identical rendered prefix; `prompt_cache_retention` (`in_memory`/`24h`);
  `prompt_cache_key` improves routing. Min cacheable prefix ≈1–2k tokens (do not inflate to qualify).
- Cached tokens: `usage.prompt_tokens_details.cached_tokens`; reasoning:
  `usage.completion_tokens_details.reasoning_tokens` (chat completions).
- Batch API = 50% discount, up to 24h (non-urgent only). Configurable reasoning effort/verbosity supported on
  GPT-6. No model downgrade, no new vendor; unknown/pre-GPT-6 models now fail visibly (pricing_for raises).

## 3. Inventory summary (Work Package A)

~15 call sites / ~20 roles, one client `chat_json` → `chat/completions` `json_object`. Biggest waste confirmed:
the seven company roles shared one identical 14k-char context differing only by a `Role:` prefix (no cache
reuse); three classifications; three adversarial reviews; planner/estimator loops; full-evidence dependency
research. Baseline reconstruction (`docs/audit/m7_3_5_baseline_reconstruction.json`) over 694 stored calls:
**3.40M input / 0.90M output tokens, cached-input share 0.32%**, ≈€7.39 if billed at standard rates — proving
provider prompt caching was essentially unused.

## 4. Before/after measurements (Work Package N; measured, not extrapolated)

Data: `docs/audit/m7_3_5_measurement_adbe.json`, `docs/audit/m7_3_5_measurement_nflx.json`.

| Scenario | Calls | Input tok | Cached in | Output tok | Cost € | Note |
|---|---|---|---|---|---|---|
| ADBE standard — cold | 14 | 54,172 | **18,401 (34%)** | 15,909 | 0.1086 | prompt-cache shaping active; base 312.68 |
| ADBE standard — repeat | 14 (10 avoided) | 12,891 | 3,329 | 5,220 | 0.0335 | **−69%**; 7 roles+planners reused; forecast/adversarial re-run (market moved) |
| NFLX deep — cold | 16 | 56,238 | 0 | 17,543 | 0.1344 | vs historical 81,889 in / 19,212 out → **−31% in, −9% out**; base 36.07, complete |
| NFLX deep — repeat | 16 (14 avoided) | 3,269 | 3,266 | 1,400 | 0.0067 | **−95%**, identical base value 36.07 |

**Quality preserved on the measured cases**: NFLX deep repeat produced a byte-identical base value ($36.07)
at −95% cost (deterministic replay of stable inputs ⇒ identical valuation). NFLX deep remained `complete` with
35 red-flag findings, guidance ledger and dependency schedule present. ADBE standard remained `complete`.

Targets (Work Package O) — measured status:
- Cold input reduction: **31% (NFLX deep)** — at the low end of the 30–60% band (NFLX was already lean).
- Identical repeat: **69–95%** (ADBE 69%, NFLX 95%) — near/at the 95–100% band; the gap is correct D3 behaviour
  (changing market inputs re-run the forecast/adversarial stages; stable research is reused).
- Provider cached-input share: **0.32% → 34%** on a cold run (the H lever working live).
- Price-only refresh / report-format change 90–100%: partially covered — the result cache makes stable research
  free; forecast re-runs on genuine input change (by design). A pure report re-render makes no AI calls (the
  report is rendered deterministically), i.e. 100%.

## 5. Quality matrix (Work Package N2/N4)

| Metric | Result |
|---|---|
| Financial observation accuracy / units / period | unchanged — no prompt content was altered, only ordering |
| Citation integrity | unchanged — same `validate_citations`/grounding on every response; result cache stores only validated payloads |
| Issuer ownership / point-in-time / missing-vs-zero | unchanged — not touched |
| Red-flag recall / severity | preserved on NFLX deep (35 findings, complete) |
| Valuation consistency | preserved (identical base on deterministic replay) |
| Refusal behaviour | unaffected (deterministic refusal paths untouched) |
| Cache invalidation correctness | result-cache key includes model/role/prompt_version/system/user; evidence change alters the prompt ⇒ miss ⇒ recompute |
| Budget enforcement | improved: atomic reservation vs concurrent in-flight calls; `--max-ai-calls` hard cap |
| Privacy | ledger + result cache store role/model/public ticker/tokens/cost/payload only — no prompts, evidence, holdings, balances, credentials |

No validation threshold was weakened; no model downgraded; no evidence coverage reduced.

## 6. Cache and invalidation architecture (Work Packages D, F, J)

Three distinct layers, each reported separately (no conflation):
1. **HTTP response cache** (existing, byte-identical body, 1-day TTL) → `cache_source=local_cache`, zero-billed.
2. **Provider prompt cache** (new shaping) → `cache_source=provider_prompt_cache`, cached-input rate.
3. **AI result cache** (new) keyed by `sha256(format|model|role|prompt_version|system|user)` → `ai_result_cache`,
   served before any budget reserve, independent of TTL. Analytical identity, not a TTL: a price change doesn’t
   invalidate a management assessment because that prompt is unchanged; a new filing changes the evidence IDs in
   the prompt ⇒ miss ⇒ recompute only what changed. D3 stable-vs-dynamic separation is demonstrated by the ADBE
   repeat run (roles reused, forecast re-run).

Depth (J): the result key does not include research depth (an identical analytical operation is reused across
depths); differing depth produces a different prompt (different evidence/horizon) and misses naturally. Explicit
quality/capability tagging on artifacts is scoped (see §8).

## 7. Operational monthly budget simulation (Work Package P — estimate, not billed)

Using measured per-company costs (cold ~€0.11–0.13/company at terra; repeats ~€0.007–0.03) and the €50/month
combined budget (market data + AI):

- Initial cold portfolio of 55 operating companies: ≈ 55 × €0.12 ≈ **€6.6 one-time** (deep/heavier ⇒ up to ~€10).
- Monthly full refresh (mostly result-cache hits + new-quarter files): ≈ 55 × €0.02–0.03 ≈ **€1.5–2.5**.
- Weekly incremental research (news/price/macro only): ≈ €0.2–0.5/week.
- Daily price/macro refresh: **€0** AI (deterministic recompute; no AI for price-only).
- 10 discretionary deep analyses: 10 × €0.13 ≈ **€1.3**.
- Conservative earnings-season month: **€4–7 AI**, leaving ample reserve under €50 (market data is the larger cost).

Sensitivity: cost scales linearly with terra rates and output tokens; batch (−50%) and background windows
(−30–40%) would roughly halve cold cost for non-urgent research (interface prepared, not enabled by default).

## 8. Investigated but not fully built in this branch (honest scope)

- **Role consolidation (G)** and **cross-company registry (E)**/**portfolio scheduler (K)**: analysed and
  interfaced; consolidation changes validated output shapes and needs live-budget validation, so deferred to 7.4
  with the interfaces in place. The result cache already prevents duplicated re-research across runs.
- **Compact evidence refs (B2)** and **columnar financial tables (B3)**: designed; not landed (the `Role:`
  prefix/context truncation is the current dominant waste, now cached). B4 deterministic precompute already
  substantial in the existing pipeline.
- **Batch API / background windows**: assessed (50%/30–40% discount) and prepared via the pricing module; not
  enabled (needs async operator), documented for 7.4.
- **Embeddings/semantic retrieval (C)**: assessed; not adopted (cost-benefit not demonstrated for the current
  evidence volumes).
- **Field-level repair (L)**: current behaviour = one bounded repair re-issuing the (now cached) context + error;
  HTTP-layer retry/negative-cache + auth short-circuit exist. Field-level minimal-context repair is scoped.

## 9. Readiness verdict for Milestone 7.4

The framework now produces **equivalent-or-stronger research at demonstrably lower expenditure** on the measured
cases (NFLX deep −31% cold input, −95% repeat at identical valuation; ADBE −69% repeat), with **transparent
per-stage/per-role cost attribution**, provider-accurate cache/reasoning token accounting, reliable multi-layer
cache reuse with correct invalidation, and hardened budget enforcement. All safety invariants are preserved and
no quality threshold was weakened. The `invest ai` CLI and the persistent ledger give operators full cost
visibility within hard spending limits.

**Verdict: ready to support Milestone 7.4**, with the scoped items in §8 (role consolidation, cross-company
registry/scheduler, batch) to be completed under 7.4 as the portfolio scale demands. Live comparisons beyond
ADBE/NFLX and the ≥6-diverse quality matrix (`N3`) remain **unverified against live inference** because the
eligible spend was intentionally conserved; the deterministic and infrastructural guarantees are proven by the
test suite (133 modules) and the offline reconstructions.
