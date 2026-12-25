# Milestone 7.3.5 — final targeted efficiency & acceptance pass

Branch `feat/ai-efficiency` (isolated from `main`; `feat/milestone-7.3.1` untouched; no 7.3.6/7.4 work).
Companion artifacts: `m7_3_5_final_before_after.json`, `m7_3_5_prompt_context_measurement.json`,
`m7_3_5_ai_efficiency_acceptance.md`, `m7_3_5_dev_workflow_acceptance.md`,
`m7_3_5_ai_execution_inventory.md`, `m7_3_5_baseline_reconstruction.json`,
`m7_3_5_measurement_{adbe,nflx}.json`. Plan: `docs/02_development_plan/milestone_7.3.5.md`.
Workflow rules: `AGENTS.md` §"Development and validation workflow".

Additional live spend this pass: **€0.553** (allowance €1.0). Cumulative 7.3.5 (records): **≈ €1.18** of €5.
All figures are provider-reported-usage estimates reconciled from the usage ledger/accepted artifacts, not invoices.

## 1. Persistent default acquisition cache — DONE (deterministic tests)

`invest analyze` without `--cache-dir` now uses the persistent, freshness-aware cache
`<cache>/analyze` (env `INVEST_CACHE_DIR` or `.cache/invest`) instead of a temp dir. Explicit
`--cache-dir` (isolated experiment), `--refresh` (fresh temp dir, cold AI: result cache disabled),
`--offline` (persistent/local cache; explicit `OfflineViolation` on any miss) and `--no-ai-cache`
(temp AI cache, evidence reuse) keep their semantics. A price refresh only refetches the stale provider
entry — fresh SEC filings and other cached requests are untouched. Offline mode serves recorded responses
regardless of freshness (incl. recorded negative responses) so replay stays deterministic; it is read-only
for the result cache and for cache metadata (in-memory metrics, no quota persistence). `--refresh-tickers`
acquires into a fresh temp scope and merges the refreshed responses into the canonical ticker dir, leaving
other tickers untouched.

Tests: `tests/analysis/test_analyze_cache_defaults.py` (default persistent, explicit dir, refresh,
no-ai-cache, offline stale replay, price-vs-filing freshness isolation, result-cache isolation, offline
read-only metadata).

## 2. Recurring `classification_analyst` failure — root cause found & fixed (measured + live)

- **Root cause:** at `max_output_tokens=1400` the model spent the entire completion budget on reasoning
  tokens (1400 reasoning / 1400 completion) and returned an **empty message content**
  (`finish_reason=length`). `json.loads("")` raised; `classify_company` caught `ValueError` and silently
  returned the deterministic baseline. Recorded responses confirm for both ADBE and NFLX
  (empty content, reasoning 1400/1400).
- **Consumed paid tokens?** Yes — ~1400 output tokens per company (≈€0.0096) for an unusable result.
- **Redundant?** In practice yes: the AI call never produced output, so classification was the
  deterministic baseline while still costing money. It is the only open-vocabulary classification layer
  (the `business_model` company role is descriptive and does not set the archetype), so it was **repaired,
  not removed**.
- **Fix:** `reasoning_effort="low"` + `max_output_tokens=2600` (prompt unchanged); explicit
  `EmptyAIResponseError`; honest `ai_classification_unavailable:<Type>` warning on fallback; single usage
  record per call with billed usage retained on failures; non-string citations/non-object payloads rejected.
- **Live verification (production-identical prompt, 1 call, €0.0097):** valid JSON with 11 keys,
  input 3,264 tokens, output 1,434, reasoning 56. Both re-recorded analyses now report
  `classification.source="ai"` with specific archetypes ("Subscription and cloud software provider",
  "Subscription video streaming and content production").
- **Related bug fixed:** the company-role validator ran before the short evidence refs (E1…) were resolved,
  so every role failed validation and triggered a repair (7 wasted calls, €0.0641). Refs are now resolved
  inside the validator before citation/grounding checks.

## 3. Compact evidence & financial representations (B2/B3) — MEASURED, IMPLEMENTED

`invest.company.prompt_context` builds the company-role prompt as: compact facts (current scalars + a
columnar benchmark-history table) → metrics → compacted conditions (provenance, previous values,
uncertainty, freshness, USD/EUR risk returns and a compact source-symbol table kept; verbose titles/notes
and repeated URLs dropped) → deduplicated source table → relevance/document-diverse evidence with short
refs `E1…En` (mapped server-side, never reconstructed by the model) → optional short role-specific evidence
tail. The previous prompt truncated the 14k-char JSON and sent only the first ~8–11 evidence items,
**silently dropping facts, metrics, guidance and conditions**.

Measured on six frozen real reports (`m7_3_5_prompt_context_measurement.json`):

| Company | Old prompt (truncated) | Facts/metrics/conditions in old | New shared (+tail) | Evidence covered old→new | Smaller vs verbose equivalent | Facts verbose→compact | Conditions verbose→compact | Evidence metadata verbose→compact |
|---|---|---|---|---|---|---|---|---|
| NFLX | 14,000 (8 ev) | no / no / no | 21,907 (12 + 3) | 8 → 15 of 30 | **−40.1%** | 14,676→2,655 | 2,359→2,195 | 4,243→879 |
| ADBE | 14,000 (9 ev) | no / no / no | 21,665 (13 + 3) | 9 → 16 of 26 | **−26.4%** | 7,528→2,357 | 2,347→2,183 | 4,468→950 |
| NVDA | 14,000 (10 ev) | no / no / no | 21,985 (5 + 3) | 10 → 8 of 30 | **−47.0%** | 7,343→1,779 | 26,643→12,673 | 694→156 |
| V | 14,000 (10 ev) | no / no / no | 21,889 (5 + 3) | 10 → 8 of 32 | **−54.3%** | 13,762→1,605 | 26,643→12,673 | 632→156 |
| ASML | 14,000 (26 ev) | yes / yes / no | 21,998 (18 + 3) | 26 → 21 of 24 | **−47.7%** | 16,516→1,957 | 16,340→10,448 | 1,364→471 |
| NVO | 14,000 (11 ev) | no / no / no | 21,836 (11 + 3) | 11 → 14 of 27 | **−40.3%** | 14,576→1,900 | 7,118→6,766 | 3,522→779 |

Average **−42.6% chars** versus a verbose serialization of the *same* selected content; facts 5–9× smaller;
evidence metadata 4–9× smaller; duplicate excerpts removed. The new prompt is larger than the previous
*truncated* prompt only because it now actually contains facts/metrics/conditions and more evidence
(coverage above). For two companies with very large macro/sector condition blocks (NVDA/V) the selection
yields fewer excerpts than before, but now alongside the structured facts/metrics/conditions that were
previously dropped entirely. Prompts stay well below the long-context boundary. The shared context is identical across the seven roles; observed
provider cache reads occur for identical repeated requests (the planners and classification across runs);
the seven role prompts differ in their tail so cross-role prefix reuse was not observed and is not claimed.

## 4. Targeted individual AI-role evaluation — DELIVERED

`invest.dev.role_eval` + `scripts/dev.py eval-role` / `capture-prompts`:
- build one role prompt from a frozen `analyze` report (`classification_analyst` with the **production
  valuation-template ids**, and any company role; production-identical assembly);
- `capture-prompts TICKER --cache-dir … --out …` records every assembled prompt from an offline replay;
- inspect (`--print-prompt`), estimate tokens (typical/conservative) and EUR cost (standard/cached);
- inject a recorded response offline (`--recorded`) with citation validation against prompt refs;
- explicitly request **ONE** live call (`--live`, budget/call-capped; isolates the ambient offline default
  for that call only and restores the exact previous env; budget/offline errors returned as `live_error`).

Tests: `tests/dev/test_role_eval.py` (8). A fixture injection is never presented as live quality proof.

## 5. Controlled cost and quality acceptance (identical frozen evidence)

Both runs used the same frozen evidence/market cutoff (`2026-12-20`) and company research inputs.
"Old" = pre-compaction 7.3.5 prompt (truncated) recorded run; "new" = compact context + refs + hardened
validators. Billed figures come from per-run call records / the usage ledger (`m7_3_5_final_before_after.json`).

| Metric | ADBE old → new | NFLX old → new |
|---|---|---|
| Calls / billed calls | 14 / 13 → 14 / **8** (−38.5%) | 16 / 14 → 15 / **7** (−50.0%) |
| Repair calls | 0 → 1 (one grounding rejection, repaired) | 0 → 0 |
| Billed input tokens | 53,696 → 48,914 (−8.9%) | 57,569 → 43,097 (−25.1%) |
| Provider cached input tokens | 18,401 → 0 (first run of new prompts) | 0 → 0 |
| Billed output tokens | 15,057 → 6,966 (−53.7%) | 17,578 → 6,470 (−63.2%) |
| **Estimated billed cost** | **€0.1041 → €0.0782 (−24.9%)** | **€0.1359 → €0.0705 (−48.1%)** |
| All input tokens (incl. local-cache calls) | 58,276 → 81,020 (+39%) | 72,472 → 90,756 (+25%) |
| Facts/metrics/conditions supplied to roles | no → **yes** | no → **yes** |
| Evidence items supplied per role | 8–9 → 15–16 | 8 → 15 |
| AI-role grounded claims checked / supported | 25/25 → **31/31** | 23/23 → **30/30** |
| Synthesis claims | 3 → 4 | 3 → 4 |
| Red-flag findings | 39 → 39 | 35 → 35 |
| Guidance & dependencies present | yes → yes | yes → yes |
| Base value per share | 318.85292 → 318.85275 (0.00005%) | 35.119889 → 35.119893 (<0.00002%) |
| Classification | baseline → **AI** ("Subscription and cloud software provider") | baseline → **AI** ("Subscription video streaming and content production") |
| Offline replay (zero external calls) | 1.82 s, €0.000 | 1.69 s, €0.000 |

Interpretation: cold **cost** and **billed output** fell materially while **evidence/facts coverage and
grounded-claim counts increased** and base values are unchanged (to five decimals). "All input tokens"
rose because the previous prompt was truncated (facts/metrics/conditions absent); like-for-like compaction
saves 26–54% (Section 3). ADBE's provider cached-input difference is a first-run effect (new prompt vs
earlier run prompts); repeated identical requests still hit the provider cache.

Diverse-company coverage: representation comparison covers NFLX, ADBE plus four more recorded companies
(NVDA, V, ASML, NVO) from `docs/audit/generic_analysis_results_final.json` — **offline only** for those four.

Measurement classification:

- **Measured (live ledger):** ADBE/NFLX cold billed cost/tokens/calls, classification production-prompt
  check, offline replays, zero-external deltas, base values, grounding and red-flag counts.
- **Estimated (reconstruction):** cumulative spend reconciliation, deferred cost projections.
- **Offline-proven:** default cache/freshness, offline stale replay, ref resolution/validation, role-eval,
  compaction/coverage on six frozen reports.
- **Unverified live:** compact-prompt quality on the four diverse companies; cross-role provider prompt-cache
  reuse; broader unseen-company sample.

## 6. Budget correctness and reconciliation

- **Reservation estimate:** conservative upper bound `chars // 3 + 64` (was `chars // 4`) plus full
  `max_output_tokens`; documented as a guardrail, not a tokenizer (non-Latin text can exceed it; actual
  usage is reconciled from provider-reported tokens). Reservations are atomic under a lock, released in a
  `finally` exactly once (verified on success, parse failure, validation failure, auth/provider error and
  unexpected exceptions).
- **Failures with billable usage:** a 200 response whose body fails parsing/validation records **one** error
  record retaining actual tokens/cost/cache provenance (no duplicate ok+error rows). Non-object JSON and
  non-string/unhashable citations are handled as validation errors, never dropped or crashed.
- **Repairs:** tracked separately (`repair` flag; ledger `retry_calls`). Identified waste: 7 repair calls
  from the ref-ordering bug (€0.0641) and earlier empty-content classification bills (≈€0.019) — both fixed.
- **Reconciliation (records, not invoices):**

| Component | € |
|---|---|
| Original 7.3.5 acceptance (2 ADBE + 2 NFLX measurement runs) | 0.2832 |
| Dev-workflow addendum recordings (ADBE + NFLX) | 0.2400 |
| Final pass: classification checks (0.0073 + 0.0097) + pre-fix re-records (0.1506 + 0.0880) + intermediate (0.0780 + 0.0802) + final records (0.0686 + 0.0705) | 0.5529 |
| Usage ledger total recorded (since 08:38; includes addendum + final pass + small probes) | 0.8923 |
| **Cumulative 7.3.5 estimate** | **≈ 1.18 of €5** |

Limitation: the ledger was reset during earlier dev experiments before the workflow rule existed, so
pre-08:38 spend is reconstructed from acceptance artifacts; earlier repeated re-records in this pass were
forced by prompt-representation changes (they produced the recorded fixtures used for offline replay).

## 7. Deferred to 7.4 / 7.3.6 (explicitly out of scope here)

- Cross-company shared research registry & portfolio-scale scheduler (Work Packages E/K).
- Batch API / background-window execution (assessed: 50% / 30–40% discount; interface prepared).
- AI-role consolidation and broader role redesign (the seven company roles remain separate calls).
- Compact evidence references for the planner/forecast/adversarial prompts (implemented for the seven
  company-research roles only).
- Embeddings/semantic retrieval; field-level minimal-context repair (Work Package L refinement).
- Live quality evaluation across a broader unseen-company sample; cross-role provider prompt-cache reuse.

## 8. Independent review and repairs (this pass)

An independent targeted review (`git diff 8c8e51f..HEAD`) raised material findings; all were repaired with tests:

1. `eval-role classification_analyst` now passes the production valuation-template ids (`_available_template_ids`)
   instead of the archetype vocabulary (live check re-run with the production-identical prompt).
2. Validators treat non-string/unhashable citations as `CitationError`; non-object JSON is rejected;
   `chat_json` has a catch-all that records exactly one billed error row for any unexpected failure.
3. AI result cache is isolated: `--refresh` disables it (cold AI), an explicit `--cache-dir` keeps its result
   cache inside the experiment dir, the persistent default shares the global cache; offline replay never
   writes it and is read-only for cache metrics/quotas. `--refresh-tickers` merges into the canonical ticker
   dir instead of leaving orphan temp dirs in the cache.
4. Compact-conditions preservation improved (provenance, previous value/date, uncertainty, freshness,
   USD/EUR returns, FX, compact source-symbol table), with a refreshed measurement.
5. `role_eval.run_role` live path isolates `INVEST_OFFLINE` (restores the exact previous value in `finally`)
   and catches `BudgetExceededError`/`OfflineViolation`.
6. Offline mode enforces the offline transport at the client boundary (never a live transport with a
   placeholder key).
7. Trim path keeps the ref→canonical map consistent; canonical ids shaped like refs are never remapped.
8. Docs updated (module counts, result-cache wording).

## 9. Readiness verdict

The milestone closes with the requested efficiency work completed and measured: a persistent
freshness-aware default cache, the recurring classification failure explained and repaired, a compact
evidence/financial representation with measured savings and **higher** evidence/grounding coverage, a
single-role evaluation tool, hardened budget accounting, and an offline-first workflow at ~2 s/company
replay. Cold billed cost fell **24.9% (ADBE)** and **48.1% (NFLX)** with base values unchanged, red-flag
counts unchanged and more grounded claims. Live-unverified items are listed above.
**Ready for Milestone 7.4 integration**; no 7.3.6/7.4 work started.
