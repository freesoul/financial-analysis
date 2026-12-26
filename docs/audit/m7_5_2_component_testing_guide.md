# Milestone 7.5.2 — Component testing quick guide (updated)

Date: 2026-12-25. Extends the M7.5.1 component tester (`m7_5_1_component_testing_guide.md`). All commands run from the repository root; `scripts/dev.py` is offline by default (external requests refused unless `--live` is explicitly passed). Shared caches under `.cache/invest` must never be deleted.

## Commands

```bash
# Acquire issuer-level statements/documents without company research/AI
python scripts/dev.py acquire-financials --ticker ASML                 # SEC route (offline cache replay)
python scripts/dev.py acquire-financials --ticker ASML --documents-only # documents only, no statement extraction
python scripts/dev.py acquire-financials --ticker ASML --mode annual    # annual-only request
python scripts/dev.py acquire-financials --ticker ASML --mode interim   # interim/TTM request
python scripts/dev.py acquire-financials --ticker BNP                    # non-SEC ESEF/issuer-hosted route
python scripts/dev.py acquire-financials --ticker "WP Carey Inc" --live # explicit public acquisition (writes to permitted cache)

# Execute one production component independently on frozen evidence
python scripts/dev.py run-stage --stage financials --ticker BNP --offline --mode recompute
python scripts/dev.py run-stage --stage financials --ticker "WP Carey Inc" --evidence .cache/invest/analyze/wpc/analysis.json --offline --mode recompute
python scripts/dev.py run-stage --stage debt --ticker ASML --offline --mode recompute
python scripts/dev.py run-stage --stage cash-flow --ticker ASML --offline --mode recompute
python scripts/dev.py run-stage --stage valuation_eligibility --ticker NFLX --evidence .cache/reports/research/NFLX_72g2.json --offline --mode recompute
python scripts/dev.py run-stage --stage debt --ticker ASML --offline --mode inspect   # frozen summary only

# Focused component tests (offline, zero external/AI calls)
scripts/run-tests.sh uv run python -m unittest tests.analysis.test_m7_5_2_translation
scripts/run-tests.sh uv run python -m unittest tests.statements.test_m7_5_2_inline_statements
scripts/run-tests.sh uv run python -m unittest tests.statements.test_m7_5_2_component_isolation
scripts/run-tests.sh uv run python -m unittest tests.redflags.test_m7_5_2_issuer_identity
scripts/run-tests.sh uv run python -m unittest tests.portfolio.test_m7_5_2_history_coverage
scripts/run-tests.sh uv run python -m unittest tests.dev.test_stages

# Independent accuracy and audited coverage evidence
uv run python docs/audit/m7_5_2_financial_accuracy.py
uv run python docs/audit/m7_5_2_component_testing.py
uv run python docs/audit/m7_5_2_build_audit.py
```

## Modes

- **INSPECT**: frozen-only summary; `recomputation.executed=false`.
- **VALIDATE**: production checks/recomputation + validation output.
- **RECOMPUTE**: re-execute production calculation from frozen upstream evidence (default for `run-stage`).
- **ACQUIRE**: `acquire-financials ... --live` (public primary sources only; AI is not invoked; deterministic parsing/reconciliation only).

## Key components

- `invest.analysis.financial_acquisition.acquire_financials` — identity → route → single document acquisition → statements/completeness; no research, valuation or portfolio optimization.
- `invest.statements.inline_statements.extract_inline_statements` — generic IFRS/ESEF/Inline XBRL extraction, concept-priority consensus, reconciliation, completeness; supports company-specific extension taxonomy local names.
- `invest.analysis.statement_components` — debt/cash reconstruction, business-model claim classification (industrial/bank/REIT), no silent zeroing, no balancing plugs.
- `invest.analysis.translation` — isolated currency/ADS/instrument treatment (used by both orchestrator and revalidation).
- `invest.analysis.revalidation.revalidate_components` — shared production claim-bound/eligibility revalidation used by isolated stages and cached full-document portfolio loading.
- `invest.redflags.issuer_identity` — verified issuer identity enrichment, dedup and fuzzy collision rejection.

## Verified locator / capability notes (final verification pass)

- `config/issuer_report_sources.json` contains **manually verified document locators** for BNP Paribas and Rolls-Royce; it does not yet demonstrate autonomous international report discovery or automatic issuer-IR URL resolution.
- `assess_statement_completeness(package, business_model=..., sector=...)` now returns business-model-aware capabilities: `basic_fundamental_research_ready`, `financial_statements_reconciled`, `historical_cash_flow_analysis_ready`, `conventional_fcff_valuation_ready` and `specialized_methodology_ready`. `verified_financial_debt` requires a debt observation, never total liabilities; banks/REITs do not inherit industrial capex requirements.
- Restricted/inaccessible declarations are attached in the integrated analysis path; restricted assets remain in accounting NAV and are excluded from research-eligible/actionable denominators.

## Current limitations to test around

- Non-SEC annual Inline XBRL extraction currently yields annual + comparative periods; interim/half-year TTM for non-SEC issuers still requires an interim report source.
- Legacy statements-only packages can be explicitly partial (e.g. missing revenue observations); completeness never treats package presence as completeness.
- Unterminated/only-PDF issuer reports are classified unsupported format; do not add ticker-specific branches.


## Milestone 7.5.2B additions (financial reconciliation and capital claims)

New isolated stages (frozen evidence, offline recompute):

```bash
python scripts/dev.py run-stage --stage financial-reconciliation --ticker MSFT --evidence .cache/reports/research/msft.json --offline --mode recompute
python scripts/dev.py run-stage --stage capital-claims --ticker NVDA --evidence .cache/reports/research/nvda.json --offline --mode recompute
python scripts/dev.py run-stage --stage equity-bridge --ticker ADBE --evidence .cache/reports/research/ADBE_72g.json --offline --mode recompute
python scripts/dev.py run-stage --stage reit-financials --ticker O --evidence .cache/invest/analyze/o/analysis.json --offline --mode recompute

scripts/run-tests.sh uv run python -m unittest tests.analysis.test_m7_5_2b_reconciliation_claims
INVEST_OFFLINE=1 uv run python docs/audit/m7_5_2b_financial_accuracy.py
INVEST_OFFLINE=1 uv run python docs/audit/m7_5_2b_build_coverage.py
```

The stages share production functions in `invest.analysis.financial_reconciliation` and
`invest.analysis.specialized_financials`; reconciliation grades A-E are non-circular, total liabilities are never
substituted for financial debt, and claims preserve evidence/materiality/economic treatment. See
`docs/audit/m7_5_2b_component_testing.md` and `m7_5_2b_acceptance.md`.


## Milestone 7.5.3 additions (operating economics, guidance, management and forecasting)

New isolated stages (all offline on frozen evidence/inputs unless `acquire-guidance --live` is explicit):

```bash
python scripts/dev.py run-stage --ticker ADBE --stage business_model --evidence docs/audit/m7_3_6_1_regression_ADBE.json --offline --mode recompute
python scripts/dev.py run-stage --ticker ADBE --stage operating_kpis --evidence docs/audit/m7_3_6_1_regression_ADBE.json --offline --mode recompute
python scripts/dev.py run-stage --ticker TSM --stage guidance_document_acquisition --evidence docs/audit/m7_3_6_1_regression_TSM.json --offline --mode recompute
python scripts/dev.py run-stage --ticker ADBE --stage guidance --evidence docs/audit/m7_3_6_1_regression_ADBE.json --offline --mode recompute
python scripts/dev.py run-stage --ticker ASML --stage guidance_reconciliation --evidence docs/audit/m7_3_6_1_regression_ASML.json --offline --mode recompute
python scripts/dev.py run-stage --ticker NFLX --stage management_evidence --evidence docs/audit/m7_2g1_nflx_deep.json --offline --mode recompute
python scripts/dev.py run-stage --ticker NFLX --stage management_redflags --evidence docs/audit/m7_2g1_nflx_deep.json --offline --mode recompute
python scripts/dev.py run-stage --ticker MSFT --evidence .cache/reports/research/msft.json --stage capital_allocation --offline --mode recompute
python scripts/dev.py run-stage --ticker TSM --stage operating_forecast --evidence docs/audit/m7_3_6_1_regression_TSM.json --offline --mode recompute
python scripts/dev.py run-stage --ticker TSM --stage valuation_attribution --evidence docs/audit/m7_3_6_1_regression_TSM.json --offline --mode recompute
python scripts/dev.py run-stage --ticker ADBE --stage dependency_transmission --evidence docs/audit/m7_3_6_1_regression_ADBE.json --offline --mode recompute

# Lightweight guidance-only acquisition (no company AI research/valuation); cache replay by default
python scripts/dev.py acquire-guidance --ticker XOM --cik 2115436 --offline --as-of 2026-12-25
python scripts/dev.py acquire-guidance --ticker XOM --url <public-guidance-url> --published 2026-12-01 --offline
python scripts/dev.py acquire-guidance --ticker XOM --cik 2115436 --live --as-of 2026-12-25  # explicit public HTTP acquisition

# Acceptance artifacts (offline, 0 AI)
uv run python docs/audit/m7_5_3_guidance_benchmark.py
uv run python docs/audit/m7_5_3_operating_economics.py
uv run python docs/audit/m7_5_3_management_execution.py
uv run python docs/audit/m7_5_3_component_testing.py
uv run python docs/audit/m7_5_3_portfolio_coverage.py
uv run python docs/audit/m7_5_3_acceptance.py
```

New production modules: `invest.analysis.operating_acquisition` (cached primary-filing KPI windows),
`invest.analysis.capital_allocation` (multi-year allocation table, ROIC/incremental ROIC, buyback/dilution,
no aggregate score). Guidance parser extensions in `invest.redflags.promise_ledger`; latest-vs-original
revision evaluation and favourable-beat/scale guards in `invest.redflags.ledger`; governance/capital/guidance
bridged into the existing `invest.redflags` payload. `run-stage --mode acquire` is accepted; actual live
public retrieval is explicit via `acquire-guidance --live` or `acquire-financials --live`. See
`docs/audit/m7_5_3_component_testing.md` and `m7_5_3_acceptance.md`.


## Milestone 7.5.3.1 additions (independent forecasts, cutoffs and production parity)

New stages: `operating_document_acquisition`, `historical_operating_kpis`,
`kpi_definition_continuity`, `independent_operating_forecast`, `forecast_comparison`,
`production_integration_check` (plus existing `guidance`, `management_credibility`,
`management_evidence`, `management_redflags`, `capital_allocation`, `operating_forecast`,
`valuation_attribution`, `dependency_transmission`). All are offline/cache-only under `run-stage`;
explicit public retrieval uses:

```bash
python scripts/dev.py run-stage --ticker ADBE --stage historical_operating_kpis --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline
python scripts/dev.py run-stage --ticker ASML --stage independent_operating_forecast --evidence docs/audit/m7_3_6_1_regression_ASML.json --mode recompute --offline
python scripts/dev.py run-stage --ticker ADBE --stage forecast_comparison --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline
python scripts/dev.py run-stage --ticker ADBE --stage valuation_attribution --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline
python scripts/dev.py run-stage --ticker ADBE --stage production_integration_check --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline

# Targeted live operating-document acquisition into the existing HTTP cache only (no research/AI)
python scripts/dev.py acquire-operating-documents --ticker TICKER --url <public-document-url> --live --cache-dir .cache/invest/analyze/ticker
```

Cutoffs: every historical stage uses `invest.analysis.cutoffs.resolve_analytical_cutoff`; an explicit
`as_of` in the request or frozen document is required. Missing/malformed cutoffs return classified
refusals. Current execution may pass an explicitly captured `current_run_timestamp` to the resolver;
there is no hardcoded fallback date.

Independent forecast isolation: `compute_independent_operating_forecast` accepts only point-in-time
historical operating observations and reported financial history; it has no guidance/analyst/market
inputs. Guidance reconciliation is a separate production function
(`reconcile_independent_with_guidance`); final adoption uses `select_final_forecast_driver` in both
ordinary `invest analyze` and the attribution stage. Production and stage share
`invest.analysis.operating_intelligence.build_operating_intelligence`.

Acceptance audit runners (offline, 0 AI): `m7_5_3_1_valuation_decomposition.py`,
`m7_5_3_1_guidance_benchmark.py`, `m7_5_3_1_operating_forecasts.py`,
`m7_5_3_1_component_testing.py`, `m7_5_3_1_production_integration.py`,
`m7_5_3_1_acceptance.py`. The acceptance script asserts consistency between Markdown claims and
authoritative JSON.


## Milestone 7.5.3.2 additions (forecast mathematical integrity)

No new stage names were required; the existing `independent_operating_forecast`,
`forecast_comparison`, `valuation_attribution` and `production_integration_check` stages now use the
corrected production forecast/reconciliation logic. Offline invocation (same as 7.5.3.1, 0 external
requests/AI):

```bash
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage independent_operating_forecast --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage forecast_comparison --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage valuation_attribution --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline
INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage production_integration_check --evidence docs/audit/m7_3_6_1_regression_ADBE.json --mode recompute --offline
```

New integrity behavior: every output exposes `forecast_classification`,
`is_independent_operating_forecast`, `factor_freshness` (individual + joint comparable period),
`effective_forecast_evidence_freshness`, `rejected_forecast_candidates`, `unresolved_differences` and
`historical_reconciliation`; guidance rows expose management/independent evidence assessments and
`adoption_status`. `compute_independent_operating_forecast` is guidance-blind; derived ARPU is
classified/rejected, not promoted; guidance reconciliation never auto-adopts and never averages.

New mandatory tests: `tests/analysis/test_m7_5_3_2_forecast_integrity.py` (22 tests). Acceptance
artifacts: `docs/audit/m7_5_3_2_forecast_integrity.md`, `m7_5_3_2_acceptance.md`,
`m7_5_3_2_acceptance.json`. Frozen 7.5.3.1 artifacts were preserved and used as before evidence.

## Milestone 7.5.4A peer intelligence components

Isolated stages (all offline by default; no full peer analyses, no live AI):

- `economic_profile` — canonical multi-archetype profile, facts/deterministic/AI-hypothesis/unknown provenance.
- `peer_discovery`, `peer_identity_resolution`, `peer_business_verification`, `peer_similarity`, `peer_baskets` —
  multi-source candidates, canonical issuer/cross-listing identity, business verification, missing-penalised
  similarity and seven independent baskets (direct, economic, segment, valuation, cost-of-capital, operating
  benchmark, adjacent/substitute).
- `peer_financial_acquisition`, `peer_financial_normalization`, `peer_metrics` — Level 0–6 progressive reusable
  acquisition, append-only canonical-issuer cache and selective invalidation, accounting/period/currency
  normalization and metric definitions with comparability status.
- `peer_operating_comparison`, `peer_forecast_challenge`, `peer_relative_valuation`, `peer_beta` —
  evidence-grounded relative performance, frozen-standalone forecast challenge, robust multiples with minimum-peer
  refusal, and business-risk beta/WACC review.
- `peer_integration` — full integrated pipeline; production `analyze_ticker` also exposes
  `peer_economic_intelligence` without altering the standalone forecast.

CLI: `INVEST_OFFLINE=1 python scripts/dev.py run-stage --ticker ADBE --stage peer_integration --mode recompute --offline`
and `INVEST_OFFLINE=1 python scripts/dev.py acquire-peers --ticker ADBE --limit 8`.

New tests: `tests/analysis/test_m7_5_4a_phase_a.py` (5 production-orchestration/eligibility/manual-review tests)
and `tests/analysis/test_m7_5_4a_peer_intelligence.py` (27 mandatory metamorphic/normalization/robustness tests).
Acceptance artifacts: `docs/audit/m7_5_4a_acceptance.md`, `m7_5_4a_acceptance.json`,
`m7_5_4a_peer_discovery.md`, `m7_5_4a_financial_comparisons.md`, `m7_5_4a_forecast_challenges.md`,
`m7_5_4a_relative_valuation.md`, `m7_5_4a_component_testing.md`, `m7_5_4a_independent_verification.json`,
`m7_5_4a_portfolio_coverage.json`, and Phase A `m7_5_4a_phase_a_valuation_comparison.json`.

## Milestone 7.5.4A.1 peer correctness and acquisition additions

- `peer_relative_valuation` now consumes authoritative capital claims; EV methods report peer-multiple,
  subject-denominator, EV-estimate, bridge, per-share, publication and investment-eligibility fields
  separately. Missing claims never become zero; peer EV capital structures are validated/rejected with
  reasons. Equity methods (P/E, P/AFFO, P/FFO, P/FCF) do not require an industrial EV bridge.
- `peer_beta` admits only verified cost-of-capital contributors with regression/observation/correlation/
  benchmark/currency/corporate-action evidence and no leverage defaults; insufficient peers/leverage remain
  diagnostic and do not alter adopted production beta/WACC. `peer_baskets`/`peer_operating_comparison`/
  `peer_forecast_challenge` receive purpose-specific eligible universes and report contributors and
  sample-size reconciliation.
- Production `analyze_ticker` now honors offline/online mode and research depth for peer acquisition.
  `acquire-peers --live` runs real public acquisition (FMP profile/search-symbol + SEC/issuer financial
  acquisition), persists reusable profile library and canonical-issuer packages, and never launches company
  research/AI. Offline stages consume acquired evidence with 0 external/AI calls. Depth limits: quick 2
  descriptions / cache financials; standard 4/4; deep 8/6 with optional AI discovery.
- Mandatory tests: `tests/analysis/test_m7_5_4a_1_correctness.py` (24), expanded
  `tests/analysis/test_m7_5_4a_peer_intelligence.py` (27), and
  `tests/analysis/test_m7_5_4a_phase_a.py` (7, including online-vs-offline production acquisition).
  Acceptance artifacts: `docs/audit/m7_5_4a_1_*.md/.json`; verification/correction reports include actual
  HTTP/AI counts and expenditure.

## Milestone 7.5.4B — event intelligence component testing

New component commands (all offline by default; zero external/AI calls in stage execution):

```bash
python scripts/dev.py run-stage --stage news_discovery --ticker ASML
python scripts/dev.py run-stage --stage news_document_acquisition --ticker ASML
python scripts/dev.py run-stage --stage news_relevance --ticker ASML
python scripts/dev.py run-stage --stage event_extraction --ticker ASML
python scripts/dev.py run-stage --stage event_deduplication --ticker ASML
python scripts/dev.py run-stage --stage event_verification --ticker ASML
python scripts/dev.py run-stage --stage event_timeline --ticker ASML
python scripts/dev.py run-stage --stage event_duration --ticker ASML
python scripts/dev.py run-stage --stage geopolitical_exposure --ticker ASML
python scripts/dev.py run-stage --stage economic_transmission --ticker ASML
python scripts/dev.py run-stage --stage event_financial_impact --ticker ASML
python scripts/dev.py run-stage --stage event_valuation_impact --ticker ASML
python scripts/dev.py run-stage --stage beneficiary_discovery --ticker ASML
python scripts/dev.py run-stage --stage thesis_changes --ticker ASML
python scripts/dev.py run-stage --stage event_portfolio_exposure --evidence <portfolio_event_document.json>
python scripts/dev.py run-stage --stage event_cache_reuse --ticker ASML

python scripts/dev.py acquire-news --ticker ASML --source federal_register --source google_news_rss --probe
python scripts/dev.py acquire-events --ticker ASML --offline
python -m invest news ASML --evidence .cache/reports/research/asml.json --offline --format json
python -m invest events ASML --evidence .cache/reports/research/asml.json --offline --format json
python -m invest portfolio events --portfolio <computed_portfolio.json> --events-file <assessments.json> --offline
```

Common stage contract: `{stage, ticker, inputs, outputs, validation, source_references, elapsed_seconds, api_calls,
ai_calls, ai_eur, cache_hits, cache_misses}`. `acquire-news` is cache-only unless `--live` is explicit; live mode
makes bounded public HTTP requests only (no research/AI). Offline cache misses are refused explicitly
(`offline_cache_miss` in the command result; `OfflineViolation` at the HTTP layer). Artifacts:
`docs/audit/m7_5_4b_component_testing.md`/`.json` and `docs/audit/m7_5_4b_acceptance.md`; tests:
`tests/analysis/test_m7_5_4b_*.py`.


## Milestone 7.5.4B.1 — event understanding, financial intelligence and benchmark additions

New targeted tests and offline builders (no network or AI unless explicitly `--live`):

```bash
scripts/run-tests.sh uv run python -m unittest \
  tests.analysis.test_m7_5_4b_1_event_quality \
  tests.analysis.test_m7_5_4b_1_runtime_integration
python docs/audit/m7_5_4b_1_build_event_quality.py --evaluate-only
python docs/audit/m7_5_4b_1_build_case_studies.py
python docs/audit/m7_5_4b_1_build_portfolio_briefing.py
python docs/audit/m7_5_4b_1_run_live_ai.py --dry-run
```

Key added component/safety checks: filing header/shell versus substantive event separation; primary verification for specific official issuer announcements; SEC filing-excerpt source identity; product-scope token hygiene (generic words never prove applicability); EIA supply disruption versus FRED price observation; easing final rule versus effective restriction; guidance issuance versus revision; corporate announcement magnitude/refinancing materiality guards; event body evidence carried into materiality; bounded analyst output cap (6000 tokens); independent numerical reconstruction of Case A engine inputs; evaluator artifact integrity.

Component matrix and results: `docs/audit/m7_5_4b_1_component_testing.md`; acceptance:
`docs/audit/m7_5_4b_1_acceptance.md` / `.json`. Live WP6 budget spent: EUR 0.075955 (7 calls incl. one bounded analyst retry), well below the EUR 3.00 cap with the EUR 0.50 reserve intact.
