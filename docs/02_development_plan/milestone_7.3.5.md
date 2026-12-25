# Milestone 7.3.5 — AI Efficiency, Research Reuse & Quality Optimization

Status: **implementation plan + acceptance requirements (persisted before implementation).**
Branch/worktree: `feat/ai-efficiency` (isolated from `main`; `feat/milestone-7.3.1` frozen, not touched).
No Milestone 7.3 integration or 7.4 work in this branch. Live OpenAI budget for the milestone: **≤ €5**
(includes diagnostics, failures, retries, validation). Prefer offline replay and existing artifacts.

The goal is **maximal analytical value per euro spent**, not token reduction at the cost of quality. A
cheaper-but-worse analysis is a failure. This document is refined as work lands; measured results are
appended to the acceptance record `docs/audit/m7_3_5_ai_efficiency_acceptance.md`.

## 0. Official API capability & pricing audit (Work Package 3)

Verified **2026-12-25** against official OpenAI documentation:

- Pricing: <https://platform.openai.com/docs/pricing>
- Prompt caching: <https://platform.openai.com/docs/guides/prompt-caching>

Configured models (must remain GPT-6-generation; the project forbids models older than GPT-6):

| Model | Std input $/M | Std output $/M | Cached input $/M | Batch input/output $/M | Long-ctx (≥272K) in/out $/M |
|---|---|---|---|---|---|
| `gpt-6.1-terra` (default) | 1.00 | 5.00 | **0.05** (0.05× input) | 0.50 / 2.50 | 2.00 / 7.50 |
| `gpt-6.1-sol` | 2.00 | 10.00 | 0.10 | 1.00 / 5.00 | 4.00 / 15.00 |

Capabilities relevant to this milestone:

- **Automatic prompt caching** is enabled by default. For pre-GPT-5.6 models (gpt-6.1-terra is "earlier
  model" per the guide — implicit-only): implicit breakpoints at model-dependent intervals; reuse needs an
  identical rendered **prefix** (system + early user content). Cache read = **0.05×** input for gpt-6.1-terra
  (i.e. 95% cheaper). No write surcharge on the chat/completions path for these models; retention controlled
  by `prompt_cache_retention` (`in_memory` ~5–10 min, `24h` up to 24 h). A stable **`prompt_cache_key`** improves
  cache routing on pre-5.6 models. Minimum cacheable prefix ≈ 1–2k tokens (varies by settings) — do not inflate
  prompts to qualify (cost trap documented in the guide).
- **Cached-token accounting**: reported in `usage.prompt_tokens_details.cached_tokens` (chat completions).
  Reasoning tokens in `usage.completion_tokens_details.reasoning_tokens`. (Responses API names them
  `input_tokens_details`/`output_tokens_details`; this project uses chat/completions.)
- **Structured outputs / JSON Schema**: supported on GPT-6+ via `response_format` json_schema on chat
  completions; the project currently uses `json_object` + hand-described schema + Python validation.
- **Configurable reasoning effort / verbosity**: supported on GPT-6 (Responses API `reasoning.effort`,
  `text.verbosity`; chat completions via `reasoning_effort`). The project currently sets neither.
- **Batch API**: 50% discount, separate endpoint, up to 24 h turnaround (non-urgent only).
- **Background/Flex**: 30–40% discounted completion windows for eligible background requests.
- **Context limits**: Short-context rate applies up to 272,000 input tokens; above that Long rates. Current
  prompts are ≤ ~9k tokens, far below the boundary.
- **Data retention / privacy**: standard API retention; ZDR changes cache default to `in_memory`. No
  private portfolio data is ever sent (existing allowlists enforced; preserved).

**Do not assume** every optimization applies to every model, and do not downgrade models indiscriminately.
Model routing is investigated only where configurable, economically justified and empirically quality-preserving;
the default stays `gpt-6.1-terra`, and no GPT-<6 model or other vendor is introduced.

## 1. Baseline audit summary (Work Package A)

Full inventory: `docs/audit/m7_3_5_ai_execution_inventory.md`. Summary:

- **One client** `OpenAIClient.chat_json` (`src/invest/company/ai.py`) → `chat/completions`,
  `response_format=json_object`. Only `prompt_tokens`/`completion_tokens` are read; **cached-input and
  reasoning tokens are not read**; no `reasoning_effort`/`verbosity`; budget is a per-process in-memory
  counter (no persistence, no concurrency safety; `spent_eur + reserve` checked without deducting in-flight).
- **~15 call sites / ~20 roles.** Biggest waste: (a) the 7 company-research roles share one **identical**
  14k-char context, differentiated only by a `Role:` prefix; (b) three independent classifications and three
  adversarial reviews; (c) up to 3 planner rounds + 3 estimator passes with near-identical context; (d) the
  recursive dependency path re-sends full evidence per node (case-only, superseded).
- **Caching** is HTTP-response-only (byte-identical payload, 1-day TTL). There is **no semantic AI-result
  cache**, so any prompt change / depth change / temp-dir / TTL expiry re-spends. No cross-run AI usage ledger;
  `metrics.json` records OpenAI requests at €0 cost.
- **CLI**: no `invest ai` group; scattered `--ai/--budget-eur`; `providers status` shows OpenAI requests only.

Baseline measurement uses recorded usage in existing artifacts (see acceptance record §A3). Historical references
(NFLX deep 15 calls/81,889 in/19,212 out; ADBE quick 13/67,505/14,885) will be **recalculated** from the current
implementation.

## 2. Design — implementation scope (what this milestone actually builds)

Delivered as small, independently reviewable commits. Everything is deterministic-tested and offline-testable;
live inference is used only for a small, representative before/after comparison within budget.

### Commit 1 — AI cost accounting (A, H, M) — `company/ai.py`, `data/resilience.py`/ledger
- Read and price **cached-input tokens** (`prompt_tokens_details.cached_tokens`) at the cached rate, and
  **reasoning tokens** (`completion_tokens_details.reasoning_tokens`), with per-model price table (standard /
  cached / long-context / batch) and honest "estimated" labeling.
- A **persistent, concurrency-safe usage ledger** (`<cache_dir>/ai/usage_ledger.json`, file lock, atomic write)
  accumulating per call: role, model, stage, ticker, input/cached/output/reasoning tokens, cost, cache-source
  (local-http / provider-prompt / none), status, latency. Enables `invest ai usage --period/--by-role/...`.
- Budget reserve accounts for cached-vs-uncached input and concurrent in-flight reservations (a shared
  reservation counter under a lock; portfolio threadpool safe).

### Commit 2 — Prompt-cache-friendly shaping + prompt_cache_key (H)
- Reorder every prompt so a **stable prefix** (system instructions + schema + static policy) precedes dynamic
  evidence; deterministic ordering; strip volatile timestamps/random ids from the reusable prefix.
- Send a stable `prompt_cache_key` (role + company + prompt-version) on pre-5.6 models for cache routing.
- Never inflate prompts to hit the cache minimum. Measure actual `cached_tokens` from usage.

### Commit 3 — Context compaction + compact evidence refs + B4 precompute (B, C)
- Replace repeated long evidence IDs in prompts with compact request-scoped refs (`E1…En`) and a deterministic
  server-side map; model cites `E12`; app resolves to canonical IDs before validation. Reversible + validated.
- Compact financial-table/actuals serialization (shared metadata header + aligned rows) instead of verbose
  nested JSON with nulls/empties; keep units/currency/basis/period/missing-vs-zero/restatement.
- Per-role evidence selection already exists (`_select_role_evidence`); extend so each role receives only its
  objective's context; **consolidate the 7 company-research roles** into a bounded, role-targeted call set
  (preserving independent synthesis that consumes the other roles' outputs).

### Commit 4 — Semantic AI-result cache + incremental reuse (D, F, J)
- A semantic cache keyed by **effective analytical identity**, not the byte payload:
  `(role, prompt_version, output_schema_version, model, evidence_digest_set, as_of/observation_window,
  upstream_dependency_fingerprints, methodology/quality)`. A stock-price change does not invalidate a
  management assessment; a new filing invalidates only affected conclusions. Versioned artifacts, replayable.
- Freshness policy per research object (D4 table) with **event-driven invalidation** (D5) that never lets TTL
  override a known material event; point-in-time safety (no future info into historical analysis).
- Depth reuse (J): a deeper run reuses verified lower-depth artifacts; quick may reuse deeper verified work with
  provenance; depth is **not** a cache-key axis where the operation is identical; capability/quality metadata
  prevents a preliminary artifact satisfying a deeper requirement.

### Commit 5 — Retry/repair efficiency (L)
- Bounded retries, classified error handling, negative-cache transient failures (short TTL, never poisoning),
  field-level repair with minimal context, preserve valid response portions, track repair cost separately.
  Never accept an invalid financial answer because repair was expensive.

### Commit 6 — CLI: `invest ai` group (M)
- `usage [--period --by-role --by-model --by-company]`, `cache-stats`, `budget`, `estimate TICKER
  --research-depth`, `benchmark`, `diagnostics`. `--estimate-only` performs **no** billable inference. `analyze`
  gains `--estimate-only`, `--no-ai-cache`, `--max-ai-calls` (reuse existing `--budget/--offline/--refresh`
  where equivalent). Every analysis exposes calls/calls-avoided/tokens/cached/reasoning/cost/local+provider
  savings/retry spend/duration/expensive stages/budget remaining. Privacy: no credentials/holdings/balances.

### Commit 7 — Benchmark harness + regression cases (N)
- Offline deterministic harness measuring token/cost/quality deltas per optimization axis, plus a small live
  before/after for NFLX + ADBE (and XOM/DAL shared-Brent, ASML FX, JPM specialized, a REIT, an unseen
  multi-segment industrial) **within budget**.

### Investigated, documented, not fully built in this branch (honest scope)
- **E cross-company registry** and **K portfolio scheduler**: design + compatible interfaces + partial
  implementation where the shared-factor registry already exists; full portfolio scheduler deferred to 7.4.
- **Batch API / background windows** for non-urgent research: assessed, interface prepared, not enabled by
  default (needs async operator); economic estimate in P.
- **Embeddings/semantic retrieval**: assessed against cost-benefit; only if materially favorable.

## 3. Quality & safety invariants (N4) — must not regress

Issuer isolation; financial units; point-in-time controls; corrective-filing selection; numeric evidence
validation; citation integrity; red-flag severity; independent valuation freeze-before-external; portfolio-data
privacy; cache invalidation; missing-vs-zero; material refusal behavior. Do not weaken validation thresholds to
improve benchmarks; no loss of a known material adverse finding; no new fabricated claims.

## 4. Optimization targets (O, aspirational — never at quality's expense)

| Scenario | Target |
|---|---|
| Cold input-token reduction | 30–60% |
| Cold output-token reduction | 20–40% |
| Cold monetary cost reduction | 25–50% |
| Identical repeated analysis | 95–100% |
| Price-only refresh | 90–100% |
| Report-format change | 100% |
| Same-sector multi-company | 20–40% |
| Quick→deep incremental | reuse all compatible validated work |
| Identical historical replay | zero external AI calls |

If a target is unattainable without hurting quality, preserve quality and explain. Never meet targets by
skipping research, cutting evidence, disabling adversarial review, lowering confidence, using only cached test
cases, reducing depth, failing early, or switching to inferior models.

## 5. Acceptance (definition of done)

Equivalent-or-stronger research at demonstrably lower cost, reliable cache reuse, transparent cost attribution,
all invariants preserved, before/after measurements and quality matrix recorded, full suite + ruff + format +
pylint + clean-checkout green, independent review of cache correctness/staleness/cross-company reuse/privacy/
token accounting/budget enforcement/quality regressions performed and material findings repaired. Deliverables
1–10 produced. Update README/PROGRESS. Commit and push `feat/ai-efficiency` only; do not merge to main; do not
start 7.4/8.
