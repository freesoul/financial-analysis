# Milestone 7.3.5 — fast, economical development and validation workflow (acceptance)

Addendum to `docs/audit/m7_3_5_ai_efficiency_acceptance.md`. Branch `feat/ai-efficiency`, isolated from
`feat/milestone-7.3.1`; no 7.3.6/7.4 work. Machine artifact: `docs/audit/m7_3_5_dev_workflow_acceptance.json`.
Developer instructions: `AGENTS.md` §"Development and validation workflow (Milestone 7.3.5)".

Goal: make **developing and testing** the application fast and cheap (in addition to the application's own
runtime/AI cost). Measured, not asserted.

## A. Existing infrastructure audit (reused, not duplicated)

- `invest replay` replays frozen M0–M6 case reports from a manifest with SHA-256 fixture digests (recomputes the
  fingerprint, raises on mismatch, stamps `external_calls: 0`); `ai_snapshot`/`recorded_snapshot` already replay
  recorded AI per role for company/classification/forecast/dependencies cases.
- `CachedHttpClient` + `ResponseStore` already record every provider response as `<sha256(method|url|body)>.body`
  (a warm cache dir is a byte-exact replay); `AIConclusionCache` (7.3.5) caches validated AI result payloads keyed by
  analytical identity.
- **Gaps found:** the generic `analyze` pipeline had no stage checkpoints/resume, no offline guard, a fresh temp
  cache by default (cold on every dev run), no replay entry point for a frozen analyze result, and repeated
  rebuilding of conditions in case builders. Development cost came from live AI at ~6 pipeline stages and full
  pipeline re-execution on any change — not from AI alone (provider acquisition and sequential latency dominate).

## B. Tiered validation (measured; no network/AI in L1–L4)

| Tier | What | How | Measured |
|---|---|---|---|
| L1 | Targeted unit tests | `python scripts/dev.py test tests.ai.test_ai_accounting` (or `run-tests.sh ... -m unittest`) | **0.22 s** |
| L2 | Isolated component on a frozen report | `python scripts/dev.py report\|revalue\|redflags <report.json>` | report **0.001 s**, isolation valuation **0.116 s**, red flags **0.032 s** |
| L3 | Full offline pipeline replay | `python -m invest analyze TICKER --offline --cache-dir .cache/invest/dev/analyze ...` | **ADBE 1.78 s**, **NFLX 1.73 s** (~2.0 s wall) |
| L4 | Full regression | `scripts/run-tests.sh -j 8` | **7.83 s** for 132 modules at measurement time (136 modules after the four test modules added in the final pass, ~7.8 s) |
| L5 | Live acceptance | record once into a persistent dev cache, then replay | ADBE 240 s / €0.104; NFLX deep 244 s / €0.136 (one-time) |

## C. Reusable fixtures, checkpoints and offline AI

- `invest.dev.replay`: `recompute_valuation(report, assumption_overrides=...)` reruns only the valuation engine
  from frozen profile/assumptions/cost-of-capital; `regenerate_report`; `rerun_redflags`. Zero external calls.
- `save_checkpoint`/`load_checkpoint`: versioned JSON with `stage`, `schema_version`, `created_at`, `config`,
  `inputs_fingerprint`, `output_fingerprint`, payload. Refuses missing, tampered (output fingerprint mismatch),
  wrong schema version, or mismatched input fingerprints — never silently reuses incompatible checkpoints.
- `invest.dev.ai_substitutes`: `ScriptedAI` (ok/malformed/refusal/timeout/quota/auth) for downstream logic;
  `StrictReplayAI` replays exact recorded requests and raises `OfflineViolation` on any unexpected request.
- Offline guard: `OfflineTransport` raises `OfflineViolation`; `INVEST_OFFLINE=1` makes the default transport
  refuse; `analyze --offline` uses recorded caches and never silently goes live. `offline_http`/`offline_ai_client`
  build cache-only clients; `offline_env()` is a context manager.

## D. Non-destructive experimental isolation

- Never delete `.cache/invest*`. Cold-start experiments use a scoped `--cache-dir` or temp namespace.
- The recorded dev cache for the acceptance is `.cache/invest/dev/analyze` (evidence + AI HTTP responses) and
  `.cache/invest/ai/{results,usage}` (AI result cache + ledger) — preserved for reuse.
- Layers are reported separately: `local_cache` (HTTP cache hit), `ai_result_cache` (analytical-identity hit),
  `provider_prompt_cache` (provider cached-input hit), billed (`none`).

## E. Commands

`python scripts/dev.py test|report|revalue|redflags|offline-replay|timings|ai-cache-check` (documented in
`AGENTS.md` and the script docstring). All default to `INVEST_OFFLINE=1`.

## F. Acceptance demonstrations (NFLX and ADBE)

| # | Demonstration | Result |
|---|---|---|
| 1 | Full offline analysis replay, zero external calls | ADBE standard **1.78 s**, NFLX deep **1.73 s**; `external_calls` delta = **0** across every provider and `openai`; base value identical to the recording; status `complete` |
| 2 | Isolated valuation recalculation, zero external calls | **0.116 s**; revalue matches frozen base exactly (38.61) |
| 3 | Isolated report regeneration, zero external calls | **0.001 s** (49 KB Markdown) |
| 4 | Isolated red-flag evaluation, zero external calls | **0.032 s** (deterministic engine over frozen result) |
| 5 | AI cache hit/miss/invalidation (deterministic) | `ai-cache-check`: identical request hit, changed prompt miss, key covers output limit; unit tests cover validation gating, cutoff, concurrency |
| 6 | Changed valuation assumption → expected downstream change, no upstream rerun | revenue growth 10%→4%: base 38.61→**32.31**; EBIT margin 31.5%→26%: 38.61→**35.24** |
| 7 | Unexpected network requests fail explicitly offline | `OfflineViolation` raised on cache miss (`GET https://financialmodelingprep.com/...`); guarded transport verified |

### Before/after (measured)

| Metric | ADBE standard record (live) | ADBE standard offline replay | NFLX deep record (live) | NFLX deep offline replay |
|---|---|---|---|---|
| Wall duration | 240.4 s | **1.78 s** (~135× faster) | 243.8 s | **1.73 s** (~141× faster) |
| External requests | acquisition + 12 OpenAI calls | **0** (delta verified) | acquisition + 13 OpenAI calls | **0** |
| AI calls (provider vs local) | 14 (13 provider, 1 local) | 14 (**13 local cache**, 1 provider-prompt) | 16 (14 provider, 2 local) | 16 (**15 local cache**, 1 provider-prompt) |
| Input / output tokens billed | 58,276 / 16,891 | 32,088 / 10,904 (§) | 72,472 / 23,452 | 47,789 / 18,108 (§) |
| Estimated cost | €0.104 | **€0.000** | €0.136 | **€0.000** |
| Base value / share | 318.85 | **318.85** (identical) | 35.12 | **35.12** (identical) |

(§) Offline replays report the token counts of the cache-served responses; nothing is billed.

## G. Performance / bottleneck findings

- Dominant development cost: live AI latency (avg ~9 s/call × ~15 calls ≈ 2 min) plus SEC/FMP acquisition; not
  tokens alone. The offline replay removes both (~2 s).
- Default `analyze` used a fresh temp cache every run, forcing cold acquisition + AI even for iterative work.
  `--offline` now defaults to the persistent analyze cache; `scripts/dev.py` pins a dev cache.
- Full-pipeline re-execution on any change was the second cost; L2 isolated stages remove it for valuation,
  red flags and reports.
- Sequential execution inside the pipeline and repeated conditions rebuilding remain; not changed here (out of
  scope, documented).

## H. Limitations

- Offline replay requires a recorded dev cache for the current prompts (the recording is one paid run per company;
  kept for reuse). A changed prompt misses the AI result cache by design and will go live (or fail offline).
- One `classification_analyst` call consistently returns an error in the pipeline (pre-existing, deterministic
  baseline fallback is used); it is reproduced identically offline and does not affect the base value.
- `provider_prompt_cache` hits cannot be controlled locally (provider-side); recorded as observed.
- No Milestone 7.3.6/7.4 work; the live budget was not increased (recording cost ≈ €0.24 this addendum).
