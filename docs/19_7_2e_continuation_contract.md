# 7.2E continuation — binding interface contract (all sub-agents)

This file is the **single source of truth** for cross-module signatures in the 7.2E
continuation. Do NOT change a signature or payload key here without flagging it to the
coordinator in your final message. Writing only within your assigned files is mandatory; do
not edit files owned by other agents.

Repo: `/home/freesoul/projects/financial-analysis`. Python ≥3.11, `PYTHONPATH=src`.
Tests: `PYTHONPATH=src uv run python -m unittest discover -s tests/redflags -q`. Lint:
`uv run ruff check <files>` and `uv run ruff format <files>`. Full checks via
`scripts/run-tests.sh uv run python -m unittest discover -s tests -q`,
`uv run ruff check .`, `uv run pylint src tests` (score must not drop below 9.93 and no new
message categories). Never run suites concurrently; the coordinator serializes.

**Test lock:** Launch *every* test/build with `flock .testlock …` or `scripts/run-tests.sh …`
so parallel agents do not collide on shared caches/sqlite/ports.

Always go through paper trail: `git` write is done by the coordinator only. You implement +
test + lint locally; the coordinator commits.

## Existing foundation (do not duplicate)

- `src/invest/redflags/`: `models.py` (Finding, enums, RuleDefinition, RuleResult),
  `engine.py` (`evaluate_all(ctx, registry)`, `summarise`), `context.py` (`CompanyContext`),
  `registry.py` (`build_default_registry()`), `coverage.py` (NEW: evidence coverage,
  `assess_coverage`, `RULE_EVIDENCE` profiles per rule id, `SCOPE_SHAPE`),
  `integration.py` (`consequence_model`, `issuer_assessment(..., coverage=)`,
  `portfolio_red_flag_summary`), `service.py` (`run_red_flags`, `run_portfolio_red_flags`,
  `render_text`, `render_markdown`), `ledger.py`, `thesis.py`, `ai_investigation.py`,
  `validation.py`, `store.py`, `diagnostics.py`.
- `src/invest/analysis/orchestrator.py::analyze_ticker(ticker, ...) -> dict` (unified pipeline
  producing `financial_package.company_inputs.{actuals,facts,history}`, `market`,
  `research`, `valuation`, `confidence`, `eligibility`, `evidence`, `conditions_report`,
  `dependencies`, `profile`, `identity`, `peers`, `cost_of_capital`). Accepts
  `cache_dir`, `as_of`, `ai_client`, `research_depth`, `budget_eur`.
- `src/invest/analysis/financials.py::acquire_financial_package(...)` returns
  `{"company_inputs": {...}, "financial_data_quality": {...}, "fx_translation": {...}, ...}`.
  `company_inputs.history` is a list of `{period_end, metrics, sources}` oldest→newest with
  those metrics the extractor found (annual). `company_inputs.facts` maps metric ->
  `{metric, value_m, unit, period_end, filed, form, ...}` (latest). `actuals` is a flat dict
  (million reporting-currency units) of the latest period.
- `src/invest/data/sec.py`: `SecEdgarClient(http)`, `fetch_submissions(cik)`,
  `fetch_companyfacts(cik)`, `fetch_filing_document(cik, accession, primary_document)`,
  `filing_document_url`, `SecCompanySnapshot({...})` with `.filings`, `.facts_as_of`.
- `src/invest/data/http.py`: `CachedHttpClient(cache_dir, user_agent, min_interval_seconds)`.
- `src/invest/config.py`: `env(name)`, `load_dotenv()`, `sec_user_agent()`.
- `src/invest/reporting/render.py::report_to_json(obj)`.
- `src/invest/company/analysis.py`: `_financial_metrics(facts) -> dict` (legacy metrics),
  `_red_flags(company, facts, metrics, evidence_ids) -> list[dict]` (legacy flags; must be
  reconciled/retired).
- `src/invest/valuation/workbook.py::write_xlsx(sheets: list[{"name","rows"}], path)` writes
  a real multi-sheet XLSX **without** extra dependencies.

## Canonical metric keys (normalized facts / context.facts and .history metrics)

Use these exact keys (values in millions of the reporting currency unless noted):
`revenue, operating_income, pretax_income, net_income, interest_expense, income_tax_expense,
depreciation_amortization, depreciation, capex, capex_intangible, sbc, receivables, inventory,
payables, total_assets, stockholder_equity, total_debt, current_assets, current_liabilities,
total_liabilities, ppe, cogs, sga, retained_earnings, working_capital, goodwill,
goodwill_and_intangibles, short_term_investments, cash_and_equivalents, shares_outstanding,
diluted_shares, dividends_paid, buybacks, acquisitions, operating_cash_flow`. Derived
convenience aliases allowed: `assets = total_assets`, `equity = stockholder_equity`,
`ebit = operating_income` (document any alias in `extra.aliases`).

`CompanyContext` fields populated by the adapter (`redflags/context_builder.py`):

- `issuer_id`, `industry` (normalized industry tag, see `industry.py`), `segments` (from
  research), `facts` (dict above + `_evidence_ids`), `prior_facts` (dict), `history` (dict:
  canonical metric -> `[(period_end_iso, value), …]` oldest→newest), `metrics` (derived:
  `roic, wacc, net_debt, ebitda, gross_margin, prior_gross_margin, operating_margin,
  prior_operating_margin, dso, dio, dpo, prior_cash_conversion_cycle, free_cash_flow,
  fcf_conversion, net_debt_over_ebitda, auditor_changed_recently, …`), `peers` (calc stats),
  `governance` (dict; see governance contract), `guidance` (`{"commitments": [...],
  "sources": [...]}`), `capital` (see capital contract), `dependencies`, `conditions`,
  `business` (industry/business dict with `industry_template_result` etc.), `evidence`
  (evidence_id -> EvidenceRef-like dict with `evidence_id, source_url, locator, quote, kind,
  published_at`), `as_of`, `period_end`, `extra` with at least: `provenance` (dict: original
  publication dates, restatements, reconciliations, currencies, units), `limitations`
  (list[str]), `governance_filings` (dict: `annual_reports_retrieved, proxy_retrieved,
  insider_forms_retrieved, internal_control_retrieved, enforcement_retrieved,
  annual_periods, quarterly_periods, source`), `filings_complete` (bool), `restatements`
  (list), `aliases`, `market_value_equity`, `altman_variant`.

## Coverage scopes (redflags/coverage.py `_present_scope`) — must be satisfied by the adapter

The coverage layer reads these from `ctx.governance`, `ctx.business`, `ctx.capital`,
`ctx.extra.governance_filings` (see coverage.py). Adapter/governance modules MUST populate:

- governance scopes: `executive_turnover` (list) + `turnover_covered` (bool),
  `independent_director_pct` (float), `voting_structure` (dict: `dual_class`,
  `founder_control_pct`), `compensation` (dict: `ceo_total_comp, tsr_3y, pay_vs_peer_median`),
  `insider_transactions` (list) + `insider_covered` (bool), `insider_pledged_pct` (float),
  `related_party_transactions` (list) + `rpt_covered` (bool), `litigation` or `investigations`
  (list) + `litigation_covered` (bool), `auditor` (dict: `name, changed_recently,
  change_reason`), `internal_control_weaknesses` (list).
- `extra.governance_filings`: `annual_reports_retrieved (bool), proxy_retrieved (bool),
  insider_forms_retrieved (bool), internal_control_retrieved (bool),
  enforcement_retrieved (bool), annual_periods (int), quarterly_periods (int), source (str)`.
  These gates `ACC_RESTATEMENT/AUDITOR_CHANGE/MATERIAL_WEAKNESS` and all GOV rules.
- business scopes: `market_share`+`prior_market_share`, `pricing_change`,
  `top_customer_share`, `decline_signals` (list of `{name, structural}`),
  `industry_template_result` (dict passed to `BUS_INDUSTRY_TEMPLATE`), `cyclical` and
  `supported_industries`.
- capital scopes: `buyback_spend`, `net_share_reduction`, `debt_increase_same_period`,
  `sbc_dilution`, `acquisitions` (list `{spend, subsequent_impairment, ...}`),
  `acquisitions_covered` (bool), `dividends_paid`.

**Governance unavailable ≠ good governance.** When evidence could not be retrieved, set the
`*_covered=False` flags and the `*_retrieved=False` flags; never leave a scope falsely
"present". Distinguish "not retrieved" from "retrieved & clean".

## Industry tag taxonomy (`redflags/industry.py`, owned by Industry agent)

`classify_industry(source: dict) -> dict` returns `{industry, template, confidence, basis,
unsupported}` with `industry` ∈ `{software, semiconductors, bank, insurance, reit, luxury,
energy, pharma, industrials, retail, utilities, airlines, other}`. `template` is the canonical
business template id. Normalization maps free text SIC/GICS/description -> tag. Additional
industry rules live in `rules_industry.py` (rule ids prefixed `IND_`, see coverage profiles
already declared in `coverage.py`). Template availability checks must emit explicit unsupported
states (never silently apply business ratios to a bank).

## Adapter contract (`redflags/context_builder.py`)

- `build_payload_from_analysis(analysis: dict, *, governance: dict | None = None,
  guidance: dict | None = None, capital: dict | None = None, industry: str | None = None,
  as_of: str | None = None, timeframe: dict | None = None) -> dict`
  Returns a fully populated normalized payload (keys accepted by `service.build_context`).
  `analysis` is the dict from `analyze_ticker` (or a JSON file of it).
- `build_payload_from_financial_package(financial_package: dict, *, market: dict | None = None,
  ...) -> dict` (lighter path without valuation).
- `load_or_analyze(ticker, cache_dir, *, as_of, ai_client=None, research_depth="standard",
  refresh=False, governance_fetcher=None) -> dict` convenience.
- `history_timeframe(annual_years: int, quarterly_periods: int) -> dict` returns available
  and requested annual/quarter, with explicit `limitations` when history is shorter than
  5–10 annual / 8–12 quarterly.
- Provenance (`extra.provenance`, `extra.limitations`) must preserve currencies, units,
  accounting standard, restatements, original filing dates.
- CLI `invest red-flags TICKER` (and management/guidance-history/capital-allocation) must
  auto-analyze when no `--context` is passed. Keep `--context` for replay/testing.
  The coordinator wires the CLI handler in `src/invest/cli.py` — provide a helper
  `payload_for_cli(ticker, *, context_path, cache_dir, as_of, allow_live=True) -> dict` in
  `context_builder.py` returning a payload (auto-analyze when `context_path` is None and
  `allow_live`), and degrade gracefully with a clear limitation on network failure.

## Governance contract (`redflags/governance_fetch.py`)

- `acquire_governance(issuer: dict, *, http: CachedHttpClient, as_of: datetime) -> dict`
  where `issuer = {"ticker","cik","name","is_foreign"}`. Returns
  `{"governance": dict, "filings": dict, "evidence": dict, "limitations": list}` suitable to
  merge into adapter output. Must be fully offline-testable with a recorded fixture; perform
  real network calls when a client is available and degrade to `covered=False` cleanly.
- Sources per spec (DEF 14A, Form 4, 8-K exec changes, auditor changes, ICFR, restatements,
  related-party, SEC enforcement; 20-F/6-K/annual reports/remuneration/governance statements
  for foreign). Distinguish unavailable from good; never treat foreign absence as lower risk.

## Management promise ledger (`redflags/promise_ledger.py`)

- `extract_commitments(disclosures: list[dict], *, metrics_series: dict, as_of: str) -> list[dict]`
  returns commitments in the `ledger.py` input shape (see its docstring) **with point-in-time
  `published`**; reconcile against actual results from the series; include revisions,
  definition changes, deadline slips, abandoned objectives, external shocks, explanations.
- `build_ledger_inputs(analysis: dict, *, as_of: str) -> dict` returns
  `{"commitments": [...], "sources": [...]}` to drop into payload `guidance`.

## AI investigation (`redflags/ai_investigation.py`, extended)

- `plan_followups(findings: list) -> list[dict]` bounded follow-up investigations for material
  deterministic anomalies (e.g. receivables vs revenue, accruals, Beneish breach), each with
  question + evidence needs.
- `run_controlled_investigation(payload, findings, *, client, cache_dir, budget_eur,
  roles=None, max_followups=2) -> dict` uses existing `OpenAIClient` (budget/cache/replay),
  validates citations + quantitative claims, reuses negative caching; offline when no client.

## Legacy reconciliation (`analysis/reliability.py`, `analysis/orchestrator.py`)

- One authoritative advanced finding/consequence model. The legacy count-based penalty must
  be replaced by `redflags` causes; no duplicate finding, no duplicate confidence penalty.
  When a risk already affects forecasts, no additional valuation haircut. Preserve
  backwards-compatible keys where practical. `analyze_ticker` result gains
  `red_flags` (full result dict), `redflag_consequences` (consequence model + coverage),
  and its `confidence`/`eligibility` derive from the same model.

## Thesis automation (`redflags/thesis.py`, `redflags/thesis_automation.py`)

- `generate_thesis(payload, findings) -> dict` evidence-grounded AI thesis (origin `ai`;
  deterministic fallback when no AI client).
- `auto_create_and_assess(store_path, payload, findings, *, as_of) -> dict` creates an
  initial thesis for previously unseen issuers when evidence suffices, preserves any
  user-authored thesis separately, and assesses evolution vs the original dated thesis.
- `thesis_evidence_from_payload(payload) -> dict` maps context -> `assess_thesis` evidence keys.

## Portfolio service (`redflags/portfolio_service.py`)

- `build_portfolio_report(portfolio: dict, *, analyses_dir | cached_analyses,
  thesis_store, governance_cache, as_of, ai_client=None, budget_eur=0.0) -> dict` reads the
  latest consolidated portfolio (`compute_portfolio`/overview positions), resolves unique
  issuers (dedup across brokers/listings), reuses cached analyses, avoids repeated
  investigation, and returns `portfolio_red_flag_summary` plus `thesis-changes`,
  `management`, `guidance-history` aggregates and coverage by category & NAV.
- `write_portfolio_reports(report, *, out_dir, formats=("md","json","xlsx")) -> dict` writes
  private (gitignored) reports; never include quantities/balances in anything except the
  private out_dir.

## Privacy / budget

- Never send portfolio quantities/balances/account ids/tax lots to OpenAI. Public issuer
  identifiers only. Live AI budget cap €4 total for this milestone. No new subscriptions.

## Commit ownership (coordinator commits; agent works in place)

Record in your final message: files changed, tests added, commands run + results, lint
status, and any deviation from this contract.
