# Milestone 7.5.4B.1 — component testing and offline verification

All checks below run offline against frozen/cached evidence; deterministic tests perform **0 external HTTP requests** and **0 AI calls**. Live AI is isolated to the WP6 script (`m7_5_4b_1_run_live_ai.py`) and its recorded artifact.

## Production component coverage

| Component / behavior | Primary tests | Verified properties |
|---|---|---|
| Source catalog, source identity and claim-type classification | `tests/analysis/test_m7_5_4b_1_event_quality.py` (`FilingShellAndSourceClassificationRegressionTests`), `tests/analysis/test_m7_5_4b_event_sources.py` | Official Federal Register rule wording (`guidance systems`) is not management expectation; SEC filing excerpts infer `sec_edgar` source; issuer/source aliases resolve without crash; filing shell headers are not substantive; substantive 8-K agreements verify primary; issuer factual announcements verify primary only with specific substantive content. |
| Event ontology and classification | `test_m7_5_4b_1_event_quality.py` (`BusinessContextAndMaterialityTests`, regression class), `tests/analysis/test_m7_5_4b_events.py` | Routine filing shells -> `document_publication`; guidance issuance/revision distinct; bills/proposals distinct from effective restrictions; easing final rules -> `enacted_regulation`; EIA supply disruption -> `underlying_supply_demand_event`; FRED Brent -> `commodity_price_movement`; discovery-only clear corporate/guidance headlines classified without primary verification. |
| Substantive evidence and verification | `test_m7_5_4b_1_event_quality.py`, `tests/analysis/test_m7_5_4b_event_intelligence.py` | Cover pages/Item 2.02 shells and generic press-release headers cannot verify primary; substantive body terms preserve verification through registry excerpt truncation; specific issuer factual release can verify primary; discovery-only remains lead. |
| Geopolitical applicability and company relevance | `test_m7_5_4b_1_event_quality.py` | Generic product words (`systems`, `software`, `equipment`) do not establish direct scope; unrelated helium/quantum controls are contextual/relevant-but-immaterial for ASML; company name stems match common headlines without matching unrelated regulations; politician trade disclosure is irrelevant; defence/EU context matches. |
| Materiality and financial transmission | `test_m7_5_4b_1_event_quality.py`, `tests/analysis/test_m7_5_4b_event_transmission.py` | Corporate announcements without a disclosed contract value/magnitude become potential leads, not verified material; neutral debt refinancing is relevant-but-immaterial; shared factors produce opposing company impacts; temporary shocks do not alter terminal values; unsupported sensitivities refuse. |
| Event-to-dependency activation and valuation engine | `test_m7_5_4b_1_runtime_integration.py`, case-study builder `m7_5_4b_1_build_case_studies.py` | Real XOM disclosed Brent sensitivity and DAL jet-fuel bridge activate through production functions and recompute intrinsic value through the existing valuation engine; independent arithmetic reconstruction matches all 6 scenario annual effects to 0 difference. |
| Ordinary production orchestration and runtime integration | `test_m7_5_4b_1_runtime_integration.py` (3 tests), `tests/analysis/test_m7_5_4a_phase_a.py` | Analyze/report/portfolio event flow consumes the corrected event pipeline offline; unrelated/low-quality items do not become verified material events; SEC filing excerpt source inference is exercised in a full analyze run. |
| AI investigation validation and budget control | `test_m7_5_4b_1_event_quality.py` (`EventAISubstitutesTests`), `m7_5_4b_1_run_live_ai.py --dry-run` | Only real evidence citations accepted; fabricated tickers/products/queries rejected; forbidden quantitative outputs rejected; budget caps enforced; dry-run plans 6 calls within budget without network/AI. |
| Portfolio event exposure (local/private path) | `tests/analysis/test_m7_5_4b_portfolio.py`, `m7_5_4b_1_build_portfolio_briefing.py` | Look-through unavailable/partial distinguished; direct vs indirect exposure; no private values in tracked outputs; read-only local portfolio; no network/AI calls. |
| Event-quality benchmark and artifacts | `m7_5_4b_1_build_event_quality.py` | Frozen label hash verifies; 36 real cases offline; per-case metrics, confusion matrices, duplicate groups and failures recorded. |

## Commands (offline)

```bash
scripts/run-tests.sh uv run python -m unittest tests.analysis.test_m7_5_4b_1_event_quality tests.analysis.test_m7_5_4b_1_runtime_integration
python docs/audit/m7_5_4b_1_build_event_quality.py --evaluate-only
python docs/audit/m7_5_4b_1_build_case_studies.py
python docs/audit/m7_5_4b_1_build_portfolio_briefing.py
python docs/audit/m7_5_4b_1_run_live_ai.py --dry-run
scripts/run-tests.sh -j 8
```

Live verification is explicit only: `python docs/audit/m7_5_4b_1_run_live_ai.py --live` (hard cap EUR 1.50; recorded separately).

## Results

- Targeted milestone tests: 32 tests in the two new test modules; all pass.
- Full offline regression suite: 183 modules, OK in ~82 s with 8 workers.
- Offline builds: benchmark, case studies, portfolio briefing and live-AI dry run all pass with zero network/AI calls.

## Milestone 7.5.6 component testing update

The latest component-testing evidence for the subsequent milestone is in
`docs/audit/m7_5_6_component_testing.md` (five work-package groups, frozen adversarial
benchmark, independent numerical verification, offline portfolio rebuild and full L4 = 201
modules OK), with machine-readable results under
`.cache/rebuild/portfolio/m7_5_6/component_testing_results.json`.
