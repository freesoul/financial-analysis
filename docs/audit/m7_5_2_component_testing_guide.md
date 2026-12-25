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
