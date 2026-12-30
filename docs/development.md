# Development and offline validation

Development is offline-first and cost-disciplined. Use the smallest validation tier that answers
the question; live inference is acceptance-only and requires explicit justification.

## Setup

- Python 3.11+ and `uv`. Install with `uv sync --extra dev`. Copy `.env.example` only for the
  providers you need; never commit `.env`.
- Use `uv run invest --help` (or `<subcommand> --help`) for the CLI surface. `scripts/dev.py`
  provides the maintained development commands.
- Set `INVEST_OFFLINE=1` for deterministic cache-only execution. Unexpected external requests raise
  `OfflineViolation`. Never delete shared caches to simulate a cold start; use a new scoped
  directory (for example `.cache/invest/dev/<experiment>`).

## Validation tiers

| Tier | Purpose | Command / target |
|---|---|---|
| L1 | Targeted unit tests for one module | `scripts/run-tests.sh uv run python -m unittest tests.<module>` (<~2s) |
| L2 | Isolated production stage on a frozen report | `python scripts/dev.py report\|revalue\|redflags <frozen-report.json>` (<~1s) |
| L3 | Full offline pipeline replay on a recorded cache | `INVEST_OFFLINE=1 python -m invest analyze TICKER --offline --cache-dir .cache/invest/dev/analyze --as-of <ISO> --research-depth <quick\|standard\|deep>` (~2s) |
| L4 | Full offline regression suite | `scripts/run-tests.sh -j 8` (~200 modules; seconds to a few minutes depending on host) |
| L5 | Live acceptance (rare) | Only for a named question offline evidence cannot resolve; scoped cache, explicit `--max-ai-calls`/budget, then replay offline |

Tests use a lock; invoke them through `scripts/run-tests.sh` (or `python scripts/dev.py test`).
Each parallel worker gets a private `INVEST_CACHE_DIR`.

## Component runners and fixtures

Run a single production component on frozen evidence without company research or AI:

```bash
INVEST_OFFLINE=1 uv run python scripts/dev.py run-stage \
  --ticker ADBE --stage financials --offline \
  --evidence fixtures/real/research/m7_3_6_1_regression_ADBE.json
```

Useful stages include `financials`, `debt`, `cash_flow`, `financial_reconciliation`, `capital_claims`,
`equity_bridge`, `reit_financials`, `geography`, `segments`, `operating_kpis`, `guidance`,
`guidance_reconciliation`, `management_evidence`, `management_redflags`, `peers`, `news`,
`forecast`, `reinvestment_validation`, `valuation`, `valuation_eligibility`, `expected_return`,
`capital_allocation`, `business_model`, `guidance_document_acquisition`, `operating_forecast`,
`valuation_attribution`, `dependency_transmission`, `worker_*`/event and portfolio stages. See
`equibles_evidence`, `equibles_estimate_comparison`, `python scripts/dev.py run-stage --help` and
`data/dev/dev_stage_aliases.json` for aliases.

Equibles isolated stages:

- `equibles_evidence` (alias `equibles`): inspects a frozen report's Equibles facts merge,
  period-statement gap fills/conflicts, non-GAAP reconciliations and recurring labels, provider
  calls/cache hits, accepted/rejected/conflicting observations, segment reconciliation, KPI
  observations consumed by operating history, Equibles guidance commitments, distribution and
  expected-return yield consumption of Equibles dividend history, governance/disclosure evidence,
  debt/ATM/per-share economics, change-summary items, post-freeze multiples context and credential
  redaction. It performs no network calls.
- `equibles_estimate_comparison` (alias `estimate_comparison`): recomputes the post-freeze
  independent-forecast vs Equibles consensus comparison (revenue and compatible EPS), verifies the
  forecast payload contains no leaked consensus fields, and reports stale/limitation controls.
- Focused Equibles tests: `tests.data.test_equibles_client`,
  `tests.analysis.test_equibles_integration`, `tests.analysis.test_equibles_plus` and
  `tests.analysis.test_equibles_reporting` (offline/unit; no live provider or AI calls).

Equibles configuration: `EQUIBLES_API_KEY` (`.env`, never committed), `EQUIBLES_ENABLED` (default
true), `INVEST_EQUIBLES_DAILY_BUDGET` (default 8,000/day; provider Free tier 100/day and Plus 10,000/day shared with MCP),
optional `INVEST_EQUIBLES_QUOTA_PATH` (default `$INVEST_CACHE_DIR/http/quotas.json`, shared across
per-ticker analyze caches) and optional `INVEST_EQUIBLES_ENRICHMENTS` (comma-separated capability
override for controlled experiments). Offline replay serves recorded Equibles responses from the
shared cache even when stale or when the live quota is zero; cache misses are skipped without
external requests or negative-cache poisoning.

- Frozen regression reports for ADBE/ASML/DE/TSM and NFLX live under
  `fixtures/real/research/`; `resolve_evidence_path` finds them automatically when `--evidence` is
  omitted. Recorded portfolio dependencies are in
  `fixtures/real/dependencies/wp_a_dependency_results_v2.json`.
- Output can be written with `--out-json`; keep generated output under `.cache/` or print the
  compact summary.
- Frozen-report helpers: `scripts/dev.py report`, `revalue`, `redflags`, `offline-replay`,
  `timings`, `ai-cache-check`, `capture-prompts` and `eval-role`. `recompute_valuation`,
  `regenerate_report` and `regenerate_html` avoid re-acquiring data or paying for AI.
  `scripts/dev.py report <frozen-report.json> --out report.md --html-out report.html` regenerates
  both the Markdown report and the standalone interactive HTML research report offline. The HTML
  renderer (`invest.reporting.research_html.render_analysis_html`) reads structured results
  directly; `render_markdown_html` remains the fallback for arbitrary Markdown and failure status
  pages. See `docs/research_report_html.md` for the report structure, interactions and acceptance
  criteria.
- Offline AI substitutes (`invest/dev/ai_substitutes.py`): `ScriptedAI` for ok/malformed/refusal/
  timeout/quota/auth and `StrictReplayAI` for exact recorded request replay (fails on unexpected
  prompts). Fixture injection tests downstream logic only; it is not evidence that a prompt change
  preserves live AI quality.
- Checkpoints (`save_checkpoint`/`load_checkpoint`) record schema/provenance/fingerprints and
  refuse incompatible or tampered checkpoints.

## Tests, fixtures and benchmarks

- `tests/` contains offline unit/integration tests. Add or update focused tests when behavior
  changes; test observable behavior and meaningful failure cases. Never weaken assertions or add
  skips to pass.
- `fixtures/real/` holds recorded real evidence (statements, valuation assumptions, provider
  responses, portfolio/dependency evidence); `fixtures/synthetic/` holds clearly synthetic cases.
  Preserve raw-source structure where parser correctness depends on it.
- `tests/fixtures/` holds minimal regression inputs/expected outcomes (including compact recorded
  translation evidence and adversarial benchmark fixtures). `benchmarks/` holds reusable labelled
  benchmark datasets and evaluation scripts; write evaluation output under
  `.cache/benchmarks/`. `tests/validation/` holds independent reconstruction/accuracy utilities;
  run them offline and keep their results under `.cache/validation/` (except the compact financial
  accuracy result fixture used by tests).
- Never equate fixture-injection tests with live AI quality validation. Do not delete recorded
  payable evidence or large primary-source fixtures merely because they are large; prune only
  proven unused historical reports.

## Live experiments

Only when a specific uncertainty cannot be resolved offline:

1. State the uncertainty and why recorded evidence is insufficient.
2. Use a scoped cache directory and explicit `--max-ai-calls`/budget caps.
3. Record the result once; replay offline afterwards.
4. Never run full live analyses during ordinary debugging.

Single-role evaluation: `python scripts/dev.py capture-prompts TICKER --cache-dir ... --out
.cache/invest/dev/prompts/ticker.prompts.json`, then `python scripts/dev.py eval-role <role>
--prompt-file <artifact>` (inspect/estimate/validate recorded), adding `--live` only explicitly.

Paired optimization evaluation (offline):

```bash
python scripts/dev.py eval-paired --baseline baseline.json --candidate candidate.json \
  --labels labels.json --baseline-kind measured --candidate-kind measured
```

Use the same issuers and as-of dates on both sides. Supply independently labeled material
findings (`paired_eval_labels_v1`), not the baseline's findings. The scorecard reports issuer
runtime p50/p95, missed labeled findings, and cost per explicitly accepted evidence item;
collected evidence inventory is never a substitute for accepted evidence. Run manifests
(`paired_eval_run_v1`) can supply metrics absent from older frozen reports. Label invented
comparisons `synthetic`, and use the capped `eval-role` workflow to measure live model quality.

## Code and documentation hygiene

- Follow `AGENTS.md` (typed internal code, boundary validation, reuse existing services/tables,
  avoid speculative abstractions, preserve unrelated changes).
- Run `scripts/run-tests.sh uv run ruff check .` and format changed Python files (`ruff format`).
- Update existing methodology documentation rather than appending chronological milestone reports.
  Read only the documentation relevant to the task; source code and executable tests are the
  authority for implemented behavior. Historical acceptance audits are available in Git history
  (`git log -- docs/audit`), not as runtime dependencies.
- Broker setup: see `broker_integration.md`.


### Milestone 7.6 daily briefing stages

Offline component stages share the production functions used by `invest briefing`
(`data/dev/dev_stage_aliases.json` maps `briefing_*` aliases). Each takes a JSON evidence
document via `--evidence`:

```bash
scripts/run-tests.sh uv run python -m unittest discover -s tests/briefing -t .
INVEST_OFFLINE=1 uv run python scripts/dev.py run-stage --stage briefing_calendar --evidence <doc.json>
```

Stages: `briefing_calendar`, `briefing_snapshot`, `briefing_changes`, `briefing_environment`,
`briefing_transmission`, `briefing_upcoming`, `briefing_company` (`action=inventory|developments|
theses|valuations|attribution`), `briefing_portfolio` (`action=reconcile|risk|opportunities|
decisions|priorities`), `briefing_render`, and `briefing_run` (full offline orchestrator; same
path as the CLI for production/component parity). Private acceptance artefacts belong under
`.cache/reports/briefing/acceptance/` and are never committed.
