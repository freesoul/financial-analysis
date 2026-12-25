# Milestone 7.3.6 — Blind holdout selection and frozen evaluation rule

**Frozen before holdout execution.** Implementation commit freeze: the HEAD of branch `feat/autonomous-financial-research` immediately before the holdout runs; its commit SHA and code diff hash are recorded in `docs/audit/m7_3_6_holdout_results.json`. No production code, prompts, adapters, thresholds or per-company rules may change after the holdout starts, regardless of failures.

## Selection

Four companies **not used to discover or repair any 7.3.6 defect** and not part of the independent 7.3.6 benchmark:

| Ticker | Company | Economic archetype / stress | Why chosen |
|---|---|---|---|
| UNH | UnitedHealth Group | US health insurance / managed care, medical-loss-ratio economics, policy/regulatory exposure | Tests non-industrial archetype, policy dependency, and insurer/healthcare vocabulary without any prior tuning |
| DE | Deere & Company | Capital-intensive agricultural/construction equipment, dealer/credit exposure, commodity farm-cycle dependency | Tests industrial equipment mechanisms, cycle sensitivity, and customer financing |
| TSM | Taiwan Semiconductor Manufacturing | Non-US foundry (20-F/IFRS), semiconductor capex/cycle, customer concentration, export/tariff/geopolitical exposure | Tests foreign private issuer access, semis KPIs, geographic concentration, and limited public guidance |
| VICI | VICI Properties | Experiential net-lease REIT (gaming/hospitality), occupancy/tenant concentration, rate/refinancing exposure | Tests REIT/FFO/AFFO/NOI mechanisms and triple-net lease economics distinct from the benchmark's net-lease REIT |

All four were absent from the 7.3.6 benchmark and from the defects repaired during implementation (development used only NFLX/ADBE and generic fixtures). They are genuinely unseen outputs: their reports were not opened or inspected before launch.

## Frozen run configuration

- As-of: `2026-12-20T00:00:00Z`
- Command: production `invest analyze <TICKER> --as-of 2026-12-20T00:00:00Z --research-depth quick --budget 1.0 --max-ai-calls 10 --format json --output <path>`
- Cache: fresh isolated per-company scoped cache `.cache/invest/dev/m736_holdout/<ticker>` (explicit `--cache-dir`), no shared AI/result responses from earlier runs, no cache deletion of existing caches.
- Evaluation: inspect each report for factual/source grounding, stated uncertainty/refusals, non-fabrication, completeness of the required report topics, dependency/accounting lifecycle honesty, and whether any failure stems from a generic defect. Report original failures including any crashes, refusals, misleading outputs, or missing coverage; do not tune per company afterwards.
- Expected failure categories to watch: foreign-private-issuer statements (TSM 20-F/IFRS), insurer/REIT metrics not in generic templates, exchange/ADS ratios, missing formal guidance, policy/geopolitical exposures without dated rules, and provider candidate sparsity.

## Outputs

- `docs/audit/m7_3_6_holdout_results.json` — per-company summary metrics, AI usage/cost, runtime, cache stats, failure list, and freeze identifiers.
- `docs/audit/m7_3_6_holdout_<ticker>.md` — rendered report for each company.
- Raw JSON outputs retained in the scoped dev cache (not committed as large blobs) and referenced by path.
