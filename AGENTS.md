# Large data files and token budget

This repository contains recorded regression/benchmark evidence and raw fixture data
(multiple MB each) under `fixtures/`, `tests/fixtures/` and `benchmarks/`. Reading them
wholesale inflates context and token cost dramatically. Historical audit reports are
preserved in Git history and are not runtime dependencies.

Rules for agents working in this repository:

- Do not read large files (roughly >100 KB) or generated JSON artifacts unless
  the user explicitly asks for that file or the task strictly requires its
  content.
- Prefer source code, executable tests, methodology documentation and small
  summaries next to the artifact. Docs live under `docs/`; temporary/generated
  outputs belong in gitignored `.cache/`.
- When a large JSON file is genuinely needed, query only the required fields
  with Python/jq-style code instead of dumping the whole file.
- `.rgignore` excludes the main large evidence artifacts from repository-wide
  search. If a search result is missing from `fixtures/` or `benchmarks/`, check
  there explicitly rather than broadening the search blindly.
- Permanent fixtures and frozen benchmarks under `fixtures/`, `tests/fixtures/`,
  `benchmarks/` and `tests/validation/` are curated evidence. Preserve them,
  keep them reachable by tests, and prune only proven unused historical artifacts
  when explicitly requested. Generated historical reports are not production
  dependencies; retrieve prior committed audits from Git history when needed.

# Context and repository hygiene (permanent)

- Read only the documentation relevant to the task. Never automatically read all
  historical audits or milestone documents; they are available in Git history if
  provenance is needed.
- Never load large JSON artifacts into context wholesale. Use targeted field
  extraction (Python/jq-style queries) for the minimum required fields.
- Prefer source code and executable tests as the authority for implemented
  behavior. Methodology docs under `docs/` describe the current rules; source and
  tests win when they disagree.
- Store temporary experiments, generated reports and acceptance outputs in
  gitignored `.cache/` directories. Do not commit generated reports by default.
- Persist permanent regression fixtures only where justified by a concrete test,
  reproducible financial evidence or labelled benchmark purpose.
- Do not automatically create large audit reports for every milestone. Update
  existing methodology documentation instead of appending chronological reports.
- Keep milestone completion summaries concise (current state, evidence, limits).
- Do not treat generated historical reports as permanent production dependencies.
- Do not run full analyses when isolated component tests suffice.
- Prefer `docs/development.md` for validation tiers, fixtures, benchmarks and
  independent validation utilities; update it when paths or workflows change.

Test dependency: `tests/risk/test_portfolio_risk.py` loads
`fixtures/real/dependencies/wp_a_dependency_results_v2.json`. Keep that file present.



## Economical development and testing

- Default to targeted, offline tests during development.
- Reuse recorded real provider data and AI responses.
- Prefer individual production-stage execution over full pipelines.
- Never delete shared caches to simulate cold starts.
- Never repeat paid AI calls when deterministic evidence is sufficient.
- Run full regression suites at meaningful implementation boundaries.
- Reserve live end-to-end experiments for genuine acceptance validation.
- When a live experiment is necessary, minimize its scope and cost.
- Distinguish offline correctness from live AI quality validation.
- Preserve previously paid research evidence for future reuse.



# Engineering principles

- Prefer the simplest correct implementation.
- Reuse existing services, helpers, schemas and abstractions.
- Follow established repository architecture and conventions.
- Place each responsibility in its appropriate architectural layer.
- Preserve strong typing throughout internal application code.
- Validate untrusted data at system boundaries.
- Trust established internal contracts unless evidence indicates
  they are unreliable.
- Prefer typed objects and explicit arguments over unnecessary
  dictionary conversions and dynamic argument unpacking.
- Avoid redundant normalization, speculative fallbacks and
  duplicate validation.
- Avoid pass-through wrappers and abstractions without a
  concrete present benefit.
- Avoid premature generalization and speculative extensibility.
- Prefer readable, direct control flow.
- Trace uncertain contracts instead of guessing.
- Keep changes cohesive and proportional to the problem.
- Preserve unrelated user modifications.
- Keep the data separated from the code as much as possible.
- Prioritize dynamic and OpenAI use over hard-coded values.
- Do not place the code in first place you think is fine, place it in best place where it belongs.

# Architecture

- Check existing implementations before introducing new ones.
- Respect existing separation of concerns and dependency direction.
- Keep business logic independent of presentation and transport
  layers where consistent with the existing architecture.
- Prefer extending existing services when responsibilities align.

# Compatibility

- Legacy backward compatibility is not required unless explicitly
  requested.
- Replace superseded implementations and remove obsolete code
  within the assigned scope.
- Do not maintain parallel implementations without justification.

# Testing

- Add or update focused tests when behavior changes.
- Test observable behavior and meaningful failure cases.
- Never weaken existing tests merely to make them pass.
- Follow the project's shared test locking requirements.


# Development and validation workflow

Development and validation must be fast and cheap: validate offline by default, run live inference only when it
answers a specific question offline evidence cannot, and never repeat paid work that is already recorded.

## Validation tiers (L1-L4 make no network/AI calls; L5 is live acceptance only)

- **L1 targeted unit tests** — one affected module: `scripts/run-tests.sh uv run python -m unittest tests.<module>`
  (or `python scripts/dev.py test tests.<module>`); target <2s.
- **L2 isolated production stage on a frozen analyze report** — no acquisition, no AI:
  `python scripts/dev.py report|revalue|redflags <frozen-report.json>`; target <5s (measured ~0.03-0.12s).
- **L3 full offline pipeline replay** — the real `invest analyze` pipeline against a recorded dev cache:
  `INVEST_OFFLINE=1 python -m invest analyze TICKER --offline --cache-dir .cache/invest/dev/analyze --as-of <ISO> --research-depth <quick|standard|deep>`;
  target <15s (measured ~2s for ADBE standard / NFLX deep).
- **L4 full regression** — `scripts/run-tests.sh -j 8` (~200 modules; target under a few minutes depending on host) at
  meaningful boundaries and before completion.
- **L5 live acceptance** — only for uncertainty offline validation cannot resolve. Record ONCE into a persistent
  dev cache (`.cache/invest/dev/analyze`) and replay offline afterwards for every subsequent iteration.

## Rules

- **Offline by default.** Set `INVEST_OFFLINE=1` (or pass `analyze --offline`). Any unexpected external request
  raises `OfflineViolation` explicitly — never allow it to silently go live. `offline_http`/`offline_ai_client`
  and `invest.dev.offline.offline_env()` build cache-only clients for scripts/tests.
- **Never delete caches to simulate cold starts.** Preserve `.cache/invest`, `.cache/invest/analyze`,
  `.cache/invest/ai` (AI result cache + usage ledger), recorded AI responses and permanent fixtures. For cold-start
  experiments use a fresh scoped directory (e.g. `.cache/invest/dev/<experiment>` or a temp dir) and distinguish
  cold provider cache / cold local AI cache / cold derived cache / warm caches / provider prompt cache.
- **Frozen artifacts are checkpoints.** Prefer `invest.dev.replay` over rerunning upstream: `recompute_valuation`
  (change assumptions/WACC without re-acquiring or re-running AI), `regenerate_report` (report changes cost zero AI),
  `rerun_redflags`. `save_checkpoint`/`load_checkpoint` store provenance (schema version, timestamp, config,
  input/output fingerprints) and refuse incompatible or tampered checkpoints.
- **Offline AI substitutes.** `invest.dev.ai_substitutes.ScriptedAI` covers ok/malformed/refusal/timeout/quota/auth;
  `StrictReplayAI` replays exact recorded requests and raises on any unexpected request. Fixture injection tests
  downstream logic only and is never proof that a changed prompt preserves live AI quality.
- **Single-role live experiments** require stating the uncertainty resolved and why recorded evidence is
  insufficient; use `--max-ai-calls`/`--budget` caps and a scoped cache. Never run full live analyses during
  ordinary debugging.
- **Commands** live in `scripts/dev.py` (`test`, `report`, `revalue`, `redflags`, `offline-replay`, `timings`,
  `ai-cache-check`). The parallel test runner gives each worker a private `INVEST_CACHE_DIR`, so warm caches are
  never mutated by tests.

- **Single-role evaluation:** `python scripts/dev.py capture-prompts TICKER --cache-dir .cache/invest/dev/analyze --out .cache/invest/dev/prompts/ticker.prompts.json`
  records every prompt from an offline replay; `python scripts/dev.py eval-role <role> --prompt-file <artifact>`
  (or `--report <frozen-report.json>`) inspects/estimates a single role, validates a recorded response
  (`--recorded`) offline, and runs ONE live call only when `--live` is passed explicitly.


## Git workflow

- Work directly on main by default for sequential development.
- Create feature branches and isolated worktrees only when explicitly
  requested or when concurrent development requires isolation.
- Commit independently reviewable work packages.
- Never leave unnecessary branches or worktrees after integration.
- Never delete unmerged work.