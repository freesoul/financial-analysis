# Milestone 7.3.5 — final targeted efficiency & acceptance pass

Branch `feat/ai-efficiency` (isolated from `main`; `feat/milestone-7.3.1` untouched; no 7.3.6/7.4 work).
Companion artifacts: `m7_3_5_final_before_after.json`, `m7_3_5_prompt_context_measurement.json`,
`m7_3_5_ai_efficiency_acceptance.md`, `m7_3_5_dev_workflow_acceptance.md`,
`m7_3_5_ai_execution_inventory.md`, `m7_3_5_baseline_reconstruction.json`,
`m7_3_5_measurement_{adbe,nflx}.json`. Plan: `docs/02_development_plan/milestone_7.3.5.md`.
Workflow rules: `AGENTS.md` §"Development and validation workflow".

Additional live spend this pass: **€0.246** (allowance €1.0). Cumulative 7.3.5 (records): **≈ €0.87** of €5.

## 1. Persistent default acquisition cache — DONE (measured/deterministic)

`invest analyze` without `--cache-dir` now uses the persistent, freshness-aware cache
`<cache>/analyze` (env `INVEST_CACHE_DIR` or `.cache/invest`) instead of a temp dir. Explicit
`--cache-dir` (isolated experiments), `--refresh` (fresh temp dir), `--offline` (persistent cache;
explicit failure on miss) and `--no-ai-cache` (temp AI cache, evidence reuse) keep their semantics; a
price refresh only refetches the stale provider entry — fresh SEC filings and other cached requests are
untouched. Offline mode serves recorded responses regardless of freshness (incl. recorded negative
responses) so replay stays deterministic over time; metrics record `stale_served`.

Tests: `tests/analysis/test_analyze_cache_defaults.py` (default persistent, explicit dir, refresh,
no-ai-cache, offline stale replay, price-vs-filing freshness isolation).

## 2. Recurring `classification_analyst` failure — root cause found & fixed (measured + one live check)

- **Root cause:** at `max_output_tokens=1400` the model spent the entire completion budget on reasoning
  tokens (1400 reasoning / 1400 completion) and returned an **empty message content**
  (`finish_reason=length`). `json.loads("")` raised, `classify_company` caught `ValueError` and silently
  returned the deterministic baseline. Recorded responses confirm: ADBE 3332→1400/1400 reasoning/content
  empty; NFLX 3269→1400/1400 empty.
- **Did it consume paid tokens?** Yes — ~1400 output tokens per company (≈€0.0096), and the result was
  unusable every time.
- **Redundant?** Effectively: the AI classification never produced output, so the classification was in
  practice the deterministic baseline while still costing money. The call is the only open-vocabulary
  classification layer (the `business_model` company role is descriptive and does not set the archetype),
  so it was **repaired, not removed**.
- **Fix:** `reasoning_effort="low"` + `max_output_tokens=2600` for this straightforward extraction (prompt
  unchanged); explicit `EmptyAIResponseError`; honest `ai_classification_unavailable:<Type>` warning on
  fallback (no silent concealment); one usage record per call with billed usage retained on failures.
- **Live verification (one targeted role call, €0.0073):** valid JSON with 934 output / 37 reasoning
  tokens, 3182 input tokens. New classification results are now `source="ai"` with specific archetypes
  ("Subscription and cloud software provider" for ADBE; "Subscription video streaming and content
  production" for NFLX).
- **Separate bug fixed in the same pass:** the company-role `validate` callback ran before the short
  evidence refs (E1…) were resolved, so every role failed validation and triggered a repair (7 wasted
  calls, €0.0641). Refs are now resolved inside the validator before citation/grounding checks.

## 3. Compact evidence & financial representations (B2/B3) — MEASURED, IMPLEMENTED

`invest.company.prompt_context` builds the company-role prompt as: compact facts (current scalars + a
columnar benchmark-history table) → metrics → compacted conditions (drop verbose indicator metadata and
source tables) → deduplicated source table (one entry per document/URL) → relevance- and
document-diverse evidence with short refs `E1…En` (mapped server-side; never reconstructed by the model)
→ optional short role-specific evidence tail. The previous prompt truncated the 14k-char JSON and sent
only the first ~8–11 evidence items, **silently dropping facts, metrics, guidance and conditions**.

Measured on six frozen real reports (`m7_3_5_prompt_context_measurement.json`):

| Company | Old prompt | Facts/metrics/conditions in old | New shared (+tail) | Evidence covered old→new | Small vs verbose equivalent | Facts verbose→compact | Conditions verbose→compact | Evidence metadata verbose→compact |
|---|---|---|---|---|---|---|---|---|
| NFLX | 14,000 (8 ev) | no/no/no | 21,807 (12 + 3) | 8 → 15 of 30 | **−40.6%** | 14,676→2,655 | 2,359→1,879 | 4,219→877 |
| ADBE | 14,000 (9 ev) | no/no/no | 21,902 (14 + 2) | 9 → 16 of 26 | **−27.6%** | 7,528→2,357 | 2,347→1,867 | 4,805→1,023 |
| NVDA | 14,000 (10 ev) | no/no/no | 21,690 (7 + 3) | 10 → 10 of 30 | **−51.7%** | 7,343→1,779 | 26,643→9,375 | 2,273→501 |
| V | 14,000 (10 ev) | no/no/no | 21,804 (9 + 3) | 10 → 12 of 32 | **−58.1%** | 13,762→1,605 | 26,643→9,375 | 2,867→651 |
| ASML | 14,000 (26 ev) | yes/yes/no | 21,915 (20 + 1) | 26 → 21 of 24 | **−48.7%** | 16,516→1,957 | 16,340→9,978 | 3,843→1,116 |
| NVO | 14,000 (11 ev) | no/no/no | 21,836 (11 + 3) | 11 → 14 of 27 | **−40.3%** | 14,576→1,900 | 7,118→6,766 | 3,522→779 |

Average **−44.5% chars** versus a verbose serialization of the *same* selected content; facts 5–9× smaller;
evidence metadata 4–6× smaller; duplicate excerpts removed. The new prompt is larger than the previous
*truncated* one only because it now actually contains the facts/metrics/conditions and ~2× the evidence
(coverage above). It remains well below the long-context boundary. The shared context is identical across
the seven roles (ordering kept for provider prompt caching; observed provider cache reads occur for
identical repeated requests such as the planners and classification across runs; the seven role prompts
differ in their tail so cross-role prefix reuse was not observed and is not claimed).

## 4. Targeted individual AI-role evaluation — DELIVERED

`invest.dev.role_eval` + `scripts/dev.py eval-role` and `capture-prompts`:
- build a single role prompt from a frozen `analyze` report (`classification_analyst` and any company
  role; production-identical assembly via `company_role_inputs`, `build_shared_context`, `_role_user_message`);
- `capture-prompts TICKER --cache-dir … --out …` records every assembled prompt from an offline replay
  (12 roles for ADBE; `forecast_planner:*`, `research_planner:*`, `estimation_planner:*` supported by
  prefix selection);
- inspect (`--print-prompt`), estimate tokens (typical and conservative) and EUR cost (standard/cached);
- inject a recorded response offline (`--recorded`) with citation validation against the prompt refs;
- explicitly request **ONE** live call (`--live`, budget- and call-capped, offline override removed for
  that call only). Used for the classification verification above.
- The live path never runs without `--live`; fixture injection is never presented as live quality proof.

Tests: `tests/dev/test_role_eval.py` (6).

## 5. Controlled cost and quality acceptance (identical frozen evidence)

Comparison basis: both runs used the same frozen evidence/market cutoff (`2026-12-20`) and the same
company research inputs. "Old" = pre-compaction 7.3.5 prompt (truncated) recorded run; "new" = compact
context + validated refs. Billed figures come from the usage ledger (`m7_3_5_final_before_after.json`).

| Metric | ADBE old → new | NFLX old → new |
|---|---|---|
| Billed calls | 13 → 9 (−31%) | 14 → 9 (−36%) |
| Billed input tokens | 53,696 → 50,408 (−6.1%) | 57,569 → 51,694 (−10.2%) |
| Provider cached input tokens | 18,401 → 0 (first run of new prompts) | 0 → 0 |
| Billed output tokens | 15,057 → 8,437 (−44.0%) | 17,578 → 8,495 (−51.7%) |
| **Estimated billed cost** | **€0.1041 → €0.0865 (−17.0%)** | **€0.1359 → €0.0880 (−35.3%)** |
| All input tokens (incl. local-cache calls) | 58,276 → 74,152 (+27%) | 72,472 → 90,354 (+25%) |
| Facts/metrics/conditions supplied to roles | no → **yes** | no → **yes** |
| Evidence items supplied per role | 8–9 → 10–16 | 8 → 10–15 |
| AI-role grounded claims checked / supported | 25/25 → **32/32** | 23/23 → **30/30** |
| Synthesis claims | 3 → 5 | 3 → 3 |
| Red-flag findings | 39 → 39 | 35 → 35 |
| Guidance & dependencies present | yes → yes | yes → yes |
| Base value per share | 318.85 → **318.85** | 35.12 → **35.12** |
| Classification | baseline → **AI** ("Subscription and cloud software provider") | baseline → **AI** ("Subscription video streaming and content production") |
| Offline replay (zero external calls) | 1.91 s, €0.000 | 1.75 s, €0.000 |

Interpretation: cold **cost** and **billed output** fell materially (the repair-call elimination and
tighter answers) while **evidence/facts coverage and grounded-claim counts increased** and the valuation
base values were unchanged. The "all input tokens" metric rose because the previous prompt was truncated
(it did not contain facts/metrics/conditions); like-for-like compaction saves 28–58% (Section 3). The
provider cached-input difference on ADBE is a first-run effect (new prompt vs. previous run's planner /
classification prompts); repeated requests still hit the provider cache.

Diverse-company coverage: the representation comparison covers NFLX, ADBE and four more recorded
companies (NVDA, V, ASML, NVO) from `docs/audit/generic_analysis_results_final.json`. Those four were
evaluated **offline only** (prompt representation, facts/conditions compaction, evidence coverage); no
live call was made for them.

Measurement classification:
- **Measured (ledger / live):** ADBE & NFLX cold billed cost/tokens, classification live check, offline
  replays, zero external-call deltas, base values, grounding counts, red-flag counts.
- **Estimated (offline reconstruction):** cumulative spend reconciliation, cost projections for deferred
  items.
- **Offline-proven:** default cache/freshness behaviour, offline stale replay, ref resolution and
  validation, role-eval behaviour, compaction measurements on six frozen reports.
- **Unverified live:** quality of the new compact prompts for the four diverse companies; cross-role
  provider prompt-cache reuse; the impact on a broader unseen-company sample. No claim is made there.

## 6. Budget correctness

- **Reservation estimate:** input tokens are now reserved with a conservative upper bound
  `chars // 3 + 64` (was `chars // 4`), plus the full `max_output_tokens`; documented as a guardrail, not
  a tokenizer (non-Latin text can still exceed it; actual usage is reconciled from provider-reported
  tokens). Reservations are atomic under a lock and released in a `finally` (no double release/leak).
- **Failures with billable usage:** a 200 response whose content fails parsing/validation now records
  **one** error record that retains the actual input/output/reasoning tokens, cost and cache provenance
  (previously an `ok` record plus a zero-token `error` record — duplication and under-accounting fixed).
- **Repairs:** tracked separately (`repair` flag; ledger `retry_calls`); the 7 wasted repair calls
  (€0.0641) are identified above.
- **Reconciliation (records, not invoices):**

| Component | € |
|---|---|
| Original 7.3.5 acceptance (2 ADBE + 2 NFLX measurement runs) | 0.2832 |
| Dev-workflow addendum recordings (ADBE + NFLX) | 0.2400 |
| This pass: classification live check (0.0073) + ADBE re-record (0.1506) + NFLX re-record (0.0880) | 0.2459 |
| Usage ledger total recorded since 08:38 (includes addendum + this pass + small probes) | 0.5855 |
| **Cumulative 7.3.5 estimate** | **≈ 0.87 of €5** |

Limitation: the ledger was reset during earlier dev experiments before the workflow rule existed, so
pre-08:38 spend is reconstructed from acceptance artifacts; verify against the provider invoice.

## 7. Deferred to 7.4 / 7.3.6 (explicitly out of scope here)

- Cross-company shared research registry & portfolio-scale scheduler (Work Packages E/K).
- Batch API / background-window execution (assessed: 50% / 30–40% discount; interface prepared).
- AI-role consolidation and broader role redesign (the seven company roles still make separate calls).
- Compact evidence references for the planner/forecast/adversarial prompts (implemented only for the
  seven company-research roles).
- Embeddings/semantic retrieval; field-level minimal-context repair (Work Package L refinement).
- Live quality evaluation across a broader unseen-company sample; cross-role provider prompt-cache reuse.

## 8. Readiness verdict

The milestone closes with the requested efficiency work done and measured: a persistent freshness-aware
default cache, the recurring classification failure explained and repaired, a compact
evidence/financial representation with measured savings and **higher** evidence/grounding coverage, a
single-role evaluation tool, hardened budget accounting, and an offline-first workflow timed at ~2 s per
company replay. Cold billed cost fell 17–35% on the controlled comparisons with unchanged base values,
unchanged red-flag counts and more grounded claims. Live-unverified items are listed above.
**Ready to hand over for Milestone 7.4 integration**; no 7.3.6/7.4 work started.
