# Progress

Last updated: 2026-12-23

## Current status

- **Milestones 0–7.1.1: complete and verified.** The engine covers evidence acquisition and identity, global statements, shared conditions, company intelligence, recursive economic dependencies, deterministic valuation, generic research, read-only portfolio accounting, portfolio risk/stress analysis, and numerical validation.
- **Milestone 7.1.1: complete.** Corrected performance/risk/stress numerics, added real-market-data reconstruction and independent comparisons, and added machine-readable allocation-readiness gates.
- **Milestone 7.1.2: in progress, substantially functional, not fully accepted.** Read-only live sync verified for one IBKR account (Client Portal Gateway: positions, cash, pending orders, NAV) and one eToro account (public API: positions, per-position current value, cash, broker NAV, closed trades). Per-broker files sync via `invest brokers sync [ibkr|etoro|--all]`, consolidate via `invest portfolio refresh` / `invest portfolio <view> --latest`, and are audited offline via `invest brokers reconcile|history|diagnostics` and `invest brokers coverage`. Reconciliation passes within tolerance for both accounts (IBKR diff ~0.03%, eToro ~0.48%). Not yet done: deep historical transaction reconstruction (Gateway is current-snapshot only; a full historical ledger is not exposed read-only and Flex is not used), eToro instrument identity resolution, persisted historical balance series, and historical performance validation. Milestone 7.2 remains out of scope.
- **Quality:** `flock .testlock env uv run python -m unittest discover -s tests -q` passes all offline tests. Ruff and formatting are clean; Pylint reports 10.00/10 with only existing duplicate-code notices. The Gateway path is verified read-only for one account; no live trading or account-changing call was made.
- Milestone 0–7.1.1 live AI spend stayed within the configured budgets; no paid subscriptions were purchased.

## Milestone summary

- **M0 offline case:** FCFF/tariff valuation, two listings of one issuer, versioned evidence, point-in-time cutoff, replay and validation.
- **M1 data/identity:** pilot provider scorecard, identity registry (LEI/CIK/ISIN/FIGI/MIC), corporate actions, lots, provider-response fixtures and real filing facts.
- **M2 global statements:** SEC 10-K/10-Q, Ferrari ESEF xBRL-JSON, TSMC MOPS inline XBRL, bilingual labels/units, corrected-release versions and initial real cash-flow bridge.
- **M3/M3.1 conditions:** dated macro, volatility, event-duration and sector-cycle panels with FRED/ALFRED vintages, risk bands, freshness fallbacks and explicit uncertainty/missingness.
- **M4 company intelligence:** generic business/segment/financial/management/guidance/red-flag/peer/conditions analysis with grounded AI research, citation and claim validation, and live AI cost accounting.
- **M5/M5.1 dependencies:** canonical shared factors, recursive discovery, graph compilation, shock transmission, cache invalidation, evidence-linked research planner/executor and deterministic estimation hierarchy A–F; real XOM/DAL/TSMC/Ferrari/Salesforce validation and shared numerical scenarios.
- **M6.0/M6 valuation:** metric/tax-basis guards, 17 versioned templates, currency-matched cost of capital, transparent deterministic models, scenario/decision analysis, frozen-before-external cross-checks, nine-company report and XLSX/replay support.
- **M6 independent audit → reliability work:** corrected XBRL freshness, capex/leases/claims, bank/REIT/SBC/terminal assumptions, full-model reverse DCF, generic cold-cache valuation, and explicit eligibility/confidence gates. Reports: `docs/04_valuation_audit.md`, `docs/05_generic_research_reliability.md`, `docs/06_valuation_reliability_improvements.md`.
- **Integration correctness repair:** dependency deduplication/lifecycle counts, canonical direction/sign handling, shared-factor transmission fixes, robust multi-window/peer beta/WACC, and snapshot-replacement accounting. Report: `docs/08_dependency_valuation_correctness_repair.md`; canonical artifact: `docs/audit/wp_a_dependency_results_v2.json`; pre-repair JSON archived as `docs/audit/wp_a_dependency_results_v2_pre_repair.json`.
- **M7.0 portfolio inventory:** read-only IBKR/eToro/generic/manual importers with raw-row provenance, issuer/instrument/listing/account/lot identities, multi-currency accounting, corporate actions, reconciliation, look-through exposure and analysis enrichment. Report: `docs/07_portfolio_inventory.md`.
- **M7.1 portfolio risk/stress:** historical TWR/XIRR performance, volatility/downside/drawdown/VaR/CVaR/beta/Sharpe/Sortino/Calmar, correlations/risk contributions, factor look-through, multi-asset models, historical/hypothetical/custom stress, liquidity/survivability, JSON/Markdown/XLSX/SVG exports. Report: `docs/09_portfolio_risk_and_stress_testing.md`; reports under `docs/audit/m7_1_risk_report_*`.
- **M7.1.1 correctness/readiness:** fixed XIRR signs, TWR flow handling, local/FX attribution, coverage gates, PSD covariance validation, CVaR tail reliability, stress precedence/attribution and allocation readiness. Added real-market reconstructed reference validation and independent numerical comparisons (35/35 synthetic, 31/31 real). Report: `docs/10_portfolio_correctness_and_allocation_readiness.md`; artifacts under `docs/audit/m7_1_1_*` and `fixtures/real/portfolio/`.

## Readiness and limitations

- **Not ready for autonomous portfolio construction or valuation-driven allocation.** Current verdicts: supervised single-name research and portfolio risk analysis are usable with explicit conditions; production allocation/optimization remains blocked.
- Key blockers: unresolved/conditional claim bridges (especially foreign issuers and bank/REIT specialty data), incomplete peer/beta coverage, uneven quantitative dependency transmission (SF/NVDA/NVO gaps and method-E assumptions), AI forecast dispersion, live-snapshot rather than historical point-in-time runs, and reconstructed (not actual investor) portfolio history.
- Portfolio allocation-readiness gates are machine-readable; synthetic demonstrations are ineligible; real reconstructed reference is conditionally eligible for strategic/covariance/risk/performance analysis only.
- M7.1.2 broker integration must not claim account access until validated against anonymized/real broker statements.

## Commands

```bash
uv sync --extra dev
flock .testlock env PYTHONPATH=src uv run python -m unittest discover -s tests -q
uv run ruff check .
uv run ruff format --check .
uv run pylint src tests
```

CLI examples are in `README.md`.

## Key invariants

- Store each observation once with source, availability time and digest; never overwrite dated evidence or frozen reports.
- Keep deterministic calculations separate from AI; AI outputs are advisory, structurally and textually grounded, and never replace evidence.
- Preserve explicit units, period kinds (`instant`, `standalone`, `year_to_date`, `annual`), currency, tax basis and claim status; refuse rather than fabricate missing material inputs.
- Scenarios are unweighted unless a calibrated probability basis exists; internal valuations are fingerprinted before external data is attached.
- Audit artifacts are historical evidence; query large generated JSON/Markdown files explicitly rather than reading them wholesale.
