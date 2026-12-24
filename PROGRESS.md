# Progress

Last updated: 2026-12-24

## Current status

- **Milestone 7.3: implemented (A–D), read-only; acceptance run complete.** Individual security optimization,
  portfolio construction and actionable rebalancing. Spec: `docs/19_security_optimization_and_rebalancing_spec.md`
  (from `docs/02_development_plan/milestone_7.3.md`); sanitised audit: `docs/audit/m7_3_implementation_audit.md`.
  New modules under `src/invest/portfolio/`: `expected_returns` (1/3/5/10y convergence scenarios with an explicit
  convergence fraction, fundamental FCF-yield component, no double counting, refusals not fabricated forecasts),
  `security_assessment` (coverage-honest per-issuer components), `eligibility` (action-specific permissions + red-flag
  calibration without lowering thresholds), `research_plan` (value-of-information prioritisation; unresolved holdings
  stay in risk), `research_decisions` (dated, evidence-linked, expiring analyst decisions; AI cannot self-clear),
  `optimizer` (investable base, projected-gradient mean-variance, equal-risk, downside, uncertainty-adjusted,
  turnover-penalised; capped/shrunk inputs; current always a candidate), `optimizer_constraints` (hard/soft limits),
  `security_covariance` (shrunk security covariance, PSD), `concentration` (gross/net overlapping economic factors,
  marginal impacts), `multiaccount` (broker/listing funding, no cross-broker funding, pending orders, no leverage),
  `costs`/`costs_defaults` (transaction costs; versioned conditional Luxembourg tax lots, FIFO/AVCO),
  `decisions`, `counterfactuals` (do-nothing valid; infeasible alternatives excluded), `ai_review` (advisory, public
  facts only) and `decision_engine` (orchestration + CLI/Markdown/JSON/Excel, private under `.cache/rebuild/portfolio`).
  CLI: `portfolio security-assessment|opportunities-existing|optimize|rebalance|actions|decision-report`.
  35 deterministic tests (`tests/portfolio/test_security_optimization.py`) cover expected-return decomposition,
  refusals, eligibility/permission invariants, optimizer feasibility, locked assets, PSD covariance, costs, FIFO lots,
  conditional/unknown LU tax, multi-broker funding (positive sell proceeds, no cross-broker funding, purchase-permission
  enforcement), pending orders, insufficient-evidence decisions, do-nothing and the adverse/concentration case. An
  independent review found and we fixed: signed sell proceeds, base-vs-local currency sizing, broker-by-account, purchase
  permissions gated before trades, optimizer budget from actual investable NAV (no leverage), no fabricated feasibility,
  projection `<= budget`, hard broker/factor constraints evaluated, fundamental-component expected returns, unknown
  holding period not treated as tax-exempt, validated review decisions, target-row scaling and constraint-aware
  counterfactuals. Ruff and unfiltered Pylint clean (10.00) on the new modules. Real-portfolio acceptance: 69 issuers
  assessed; covariance limited (13 monthly observations); turnover-penalised is the only feasible optimiser improvement;
  rebalance `no_action` because the optimiser's buys fall on issuers without purchase permission (capital stays with
  analysed issuers); counterfactual recommendation do-nothing; tax-lot coverage ~66% disclosed. No broker mutations, no trade execution,
  no new subscriptions, no live AI spend, Milestone 8 not started. Private absolute balances omitted (privacy).

- **Hardcoded-data de-hardcoding refactor (branch `feat/dehardcode-analyze`, isolated worktree): implemented (§1–§10).** Systematic audit of the production `invest analyze` path (`docs/audit/production_hardcoding_audit.md`, 137 items classified, 63 class-7 removals). Central verified `invest/data/market_reference.py` (FX exact/inverse/USD-triangulation/AI-proposed-then-verified, sovereign risk-free with economic-meaning validation, country-risk double-count guard, 9 currency dimensions); removed the 9-pair `FX_SERIES` and silent USD defaults. Open-vocabulary evidence-grounded `invest/analysis/classification.py` (replaces keyword/SIC archetype dispatch; sourced red-flag `business` scopes). Multi-archetype/segment + SOTP reconciliation (`valuation/segments.py`). `TemplateRegistry.assess()` applicability-contract dispatch routing bank/REIT/insurer/commodity/utility/high-growth through `analyze` with explicit missing-input refusals (REIT `recurring_capex` 1.238 default and VICI FFO=NI assumption removed). Tax/cost-of-debt evidence hierarchies (`valuation/jurisdiction.py`), context-aware forecast validators (`valuation/forecast_context.py`), and international benchmark resolution + FX-consistent beta (`analysis/benchmarks.py`). Metamorphic + no-ticker-logic + unseen/missing-data tests; `valuation-case` golden preserved; 108 test modules green. Plan: `docs/02_development_plan/hardcoded_data_refactor_plan.md`.
- **7.2F free-acquisition strategy (in progress): identifier semantics + autonomous international identification (WP1–WP2).** New `redflags/identifiers.py` keeps every identifier type separate (conid, instrument id, exchange trading symbol, WKN, ISIN, FIGI, MIC, venue, CIK, issuer, share class, ADR) with per-value verification; a trading symbol is never accepted as a WKN (6-char format enforced; `A14Y6H`/`909800` valid, `ABEC`/`TSFA` rejected). The issuer resolver is now a deterministic-before-AI, free-before-paid chain: broker CIK → verified ISIN/OpenFIGI → SEC registry name → SEC ticker → verified WKN/FIGI/OpenFIGI → **Finnhub global `/search`** (primary free identifier for German trading symbols and EU/Asia) → FMP last resort. Finnhub results are bounced onto the SEC registry by ticker and by token-overlap fuzzy name (truncated ADR descriptions), with fund/ETF names, leveraged ETPs and unrelated same-symbol shells explicitly refused. Live identification lifts the real portfolio from 0 to **49/64 research-eligible issuers SEC-reachable** (60/64 identified), with verified mappings persisted for cross-broker reuse and transient 429s cached briefly (never poisoning).

- **Milestones 0–7.1.1: complete and verified.** The engine covers evidence acquisition and identity, global statements, shared conditions, company intelligence, recursive economic dependencies, deterministic valuation, generic research, read-only portfolio accounting, portfolio risk/stress analysis, and numerical validation.
- **Milestone 7.1.1: complete.** Corrected performance/risk/stress numerics, added real-market-data reconstruction and independent comparisons, and added machine-readable allocation-readiness gates.
- **Milestone 7.1.3: complete (B–E), not pushed.** Historical-performance semantics labelled hypothetical with full bias disclosures (never realized outperformance); overview-vs-risk-report NAV discrepancy root-caused (inverted FX direction) and closed with a position/currency reconciliation bridge (residual ~€0); 13 unresolved symbols investigated and coverage raised to 67/69 holdings; correlation coverage fixed (pairwise complete-case, 120 effective monthly obs vs 14, PSD); deterministic economic classification with cached provider names and budgeted AI assist; fund look-through + company research; registry-aware factor map; real-portfolio acceptance run with readiness (historical performance, portfolio risk, covariance and strategic asset allocation now `eligible_with_conditions` on real data; fundamental/valuation remain ineligible for company-analysis coverage). See docs/11 and docs/12.
- **Milestone 7.2E (advanced red flags / management integrity / thesis monitoring): implemented (A–L); operational acceptance reached with an honest coverage report; 7.3 not started.**
  Spec: `docs/17_advanced_red_flags_and_thesis_monitoring_spec.md`; contract `docs/19_7_2e_continuation_contract.md`; sanitized audit: `docs/18_red_flags_implementation_audit.md`.
  Dedicated `invest.redflags` package (30 modules, 58 versioned rules incl. 23 industry-specific): finding model with independent
  severity/confidence/materiality axes, statuses, claim taxonomy and append-only lifecycle + point-in-time
  replay; missing-evidence=>unknown (never clear); verified diagnostic models (Beneish M, Altman Z variants,
  Piotroski F, accruals); accounting, governance, capital-allocation, business, guidance ledger, thesis monitoring,
  source-grounded AI investigation, and integration by economic cause.
  **7.2E continuation (this pass), all items 1–12 delivered:**
  (1) evidence-based coverage model (`coverage.py`): fully/partially assessed, insufficient-evidence, unassessed,
  not-applicable, tracked per category and per applicable rule; `run_red_flags` no longer passes `covered=True`;
  unknown-only findings are unassessed (never "healthy"); critical blocks, serious→manual_review; category filters
  never conceal issuer-wide eligibility. (2) production adapter `context_builder.py` reusing M2–M6/M4 research →
  canonical facts/history/metrics/provenance/limitations; no manual `--context` needed; context-file replay kept.
  (3) `governance_fetch.py` real acquisition/extraction (8-K 5.02/4.01/ICFR/4.02, DEF 14A, litigation, 20-F/6-K);
  unavailable≠good, foreign≠lower-risk; live-validated on Apple; fixed a Ferrari clawback false-positive.
  (4) `promise_ledger.py` real earnings-release (8-K Item 2.02/6-K) guidance extraction + SEC XBRL quarterly
  actuals, point-in-time, revisions counted once; demonstrated AAPL (24 commitments/12 evaluated), ASML (9),
  MSFT honestly none. (5) `industry.py`+`rules_industry.py` 23 industry rules (software, semis, banks, REITs,
  luxury, energy, pharma) with availability checks/unsupported states. (6) `ai_investigation.py` bounded
  follow-ups on material anomalies reusing OpenAIClient budget/cache/replay, quantitative-claim verification,
  privacy guard; offline proposals when no client. (7) one authoritative consequence model in
  analyze/eligibility/reliability (count-based penalty removed; no duplicate penalty; no arbitrary haircut;
  legacy flags marked superseded). (8) `thesis_automation.py` auto thesis creation/monitoring, user-thesis
  preserved, two-cutoff chronology demonstrated (ASML under_pressure, NVDA intact). (9) `portfolio_service.py`
  + CLI `portfolio red-flags|thesis-changes|management|guidance-history` reading the latest sync, dedup,
  research-eligible vs total NAV, private MD/JSON/XLSX. (10) `real_validation.py` 8-case real-data set with
  Wilson CIs, documented contamination, misses and false positives. (11) real-portfolio acceptance run
  (68 issuers; research-eligible NAV was ~36% of total; 4 issuers analysed with consequences; unassessed NAV
  reported, not healthy) — coverage limited by European-only listings needing SEC tickers and FMP quota.
  Absolute balances are omitted from tracked docs (privacy).
  (12) privacy: no portfolio data to OpenAI; reports under gitignored `.cache/`; live AI spend €0 of the
  €4 budget. Full suite ~888 tests; Ruff clean; unfiltered Pylint 9.93/10 (baseline maintained).
  **Post-implementation independent review fixes:** (a) an upstream "allowed" gate can no longer
  override missing-evidence/partial coverage (eligibility ordering now restrictive); (b) a serious
  finding (manual review) no longer reads as generic `eligible` for initiation; (c) promise-ledger
  actuals respect a reporting lag (no period-end hindsight) and never mix annual and quarterly
  points (FY never reads a quarter and vice versa); (d) mixed million/billion guidance ranges are
  scaled per endpoint; (e) AI investigation applies whole-token quantitative verification to all
  claims and quarantines unverified numbers; (f) thesis monitoring persists dated evidence
  snapshots (append-only) so repeated runs compare against the prior cutoff, and supplied findings
  drive invalidation. Regression tests added for every case.

- **7.2E coverage-and-acceptance pass (international portfolio): complete.** (a) NAV reconciled to the
  authoritative accounting total; the earlier inflated figure came from an enriched stored overview
  mixing manual demonstration assets (gold/crypto/cash) and stale prices; red-flags no longer substitutes
  a larger reconstructed sum and reports residual explicitly (regression tests). (b) Research eligibility
  is now market-aware (reuses authoritative classification): REITs, banks, insurers, ADRs, foreign shares
  and broker `other/real_asset` operating companies are included; funds/ETC/cash/crypto/restricted excluded
  with per-instrument reasons and NAV in an instrument-level funnel; eligible issuers 30→55. (c) Statements-
  only international acquisition (SEC 10-K/20-F incl. foreign private issuers) with verified name→CIK
  resolution, cached/negative-cached/resumable, partial reuse — assessed issuers 4→21, core financial
  diagnostics 11%→40% of research-eligible NAV, deterministic across runs. (d) Real-finding review fixed
  systematic false positives (amended-and-restated plans, ICFR/auditor boilerplate, duplicate restatement
  events, mixed-unit dilution) and thesis first-baseline bias; demonstrated allowed/clear, serious and
  insufficient-evidence outcomes. (e) Controlled live AI investigation validated (grounded, whole-token
  numeric verification, privacy-safe, ~€0.01/issuer, within €4). Remaining gap: FMP/EODHD quota-limited,
  so 34 XETRA/Euro codes (a majority of research-eligible NAV) stay unassessed-not-healthy until quota resets.
  Tests, Ruff, unfiltered Pylint pass; 7.3 not started. Absolute balances omitted (privacy).
- **Milestone 7.2 reliability audit: complete (10 items).** Corrected automatic CMA acquisition (live FRED, provenance/freshness/confidence, default-vs-acquired), tactical-from-conditions wiring (signals/hysteresis/persistence, unavailable≠neutral), honest recommendation selection (all methods + current portfolio, accept/reject rationale, no forced change), audited methods (analytic min-variance, coordinate-descent risk-parity, Lipschitz mean-variance, verified scenario constraint, full-markets Black-Litterman, distinct 60/40), empirical covariance (historical/shrinkage/stress/forward, PSD/coverage), canonical asset-class mapping (no silent equity fallback; OM3G→corporate_bond), simulation drawdown + constraint audit (tolerance vs capacity, revalidated after tactical), comprehensive Markdown/JSON/Excel report, opt-in privacy-guarded budgeted AI. Real-portfolio acceptance experiments show coherent responses. Readiness thresholds unchanged; 7.2E/7.3 not started. Records: docs/15, docs/16.
- **Milestone 7.2 final quantitative correction (post-audit): complete.** Independent inspection of `4dd23cb` found three defects and a defensive-bias question; all corrected with regression tests (`tests/test_allocation_quant_corrections.py`): (1) drawdown exceedance is now an empirical per-path count with a 95% Wilson CI from the single reconciled Monte-Carlo path set (no interpolation; zero observed ≠ zero risk; removed the separate 1,500-path sim); (2) one shared covariance model (source/fingerprint/asset_order/window/fallback) now drives scoring, current/proposed risk, risk contributions, tactical tracking error, Monte Carlo, drawdown, robustness and reporting (previously the report rebuilt static covariance), with missing-class zero-cross-correlation flagged; (3) infeasible mandates return `recommendation=None`/`status=infeasible` with binding constraints and are never turned into a least-bad recommendation; (4) `estimation_robustness` no longer double-counts intrinsic volatility, and a 7-candidate × 5/10/15/20y CRN comparison plus scoring-sensitivity shows the defensive allocation costs real wealth at every horizon for lower drawdown (disclosed trade-off, not a return chase); (5) CMA `data_quality` now distinguishes observed-fresh/stale/estimated/assumption/fallback and discloses `equity_valuation_observed=False`. 657 tests pass; Ruff clean; unfiltered Pylint 9.93/10 (unchanged from baseline, no new message categories). 7.2E not started.
- **7.2E-C3 (targeted acquisition / coverage / finding-lifecycle correction): complete.** (1) Classified issuer resolution with nine explicit outcomes (resolved/no_match/ambiguous/rate_limited/auth_failure/missing_entitlement/provider_outage/network_failure/insufficient_evidence), per-outcome TTLs and a two-store cache keeping verified mappings separate from failed attempts, so a transient HTTP 429 can never poison the cache (429->200 recovery tested on both resolver layers); legacy one-store back-compat removed (dev). (2) Instrument-level diagnostic table (`instrument_diagnostics.py`) grouping unresolved issuers by root cause with per-instrument reasons and NAV share. (3) Finding lifecycle: ACC_RESTATEMENT/ACC_MATERIAL_WEAKNESS are age+remediation aware — an active/unremediated/undated event stays critical, an old+remediated event downgrades to a historical warning, recurrence stays critical; NVIDIA's flagged event verified as an ACTIVE 2026 ICFR non-reliance (correctly critical), distinct from its resolved 2006 options restatement. (4) Privacy: personal NAV balances removed from tracked docs (docs/18, PROGRESS) — percentages/issuer counts only; prior exposure in 62e5a7a noted, history not rewritten. (5) Provider assessment (docs/audit/provider_entitlement_and_cost_benefit_audit_2026-12-24.md): SEC + Finnhub search cover 53/55 equity issuers free; only 2 non-SEC EU/UK issuers (~2.4% NAV) need ESEF integration; no in-budget paid tier adds material incremental coverage. After the identifier/resolution repairs, core financial-statement diagnostics reached **82% of research-eligible NAV (target met)** and 42 issuers assessed (from 21). NOTE: the final 82% figure relies on a concurrent 7.2F Finnhub/identifier resolver rework in the same worktree (uncommitted by this session); the committed 7.2E-C3 resolver (classified outcomes, no poison) is green (258 redflags tests). Full suite pass except one pre-existing environment-dependent providers-status test (also fails on 62e5a7a). 7.3 not started.

- **7.2E-C3 + 7.2F combined integration acceptance: complete.** Both workstreams reconciled on the combined tree (typed identifiers, Finnhub/OpenFIGI/SEC mapping, classified outcomes with separate verified vs failed caches and expiring negatives, 429 recovery, ESEF/40-F acquisition, fund identification) — nothing bypassed; 977 tests pass. Generic control-disclosure taxonomy added (financial-statement restatement vs ICFR non-reliance vs auditor opinion on FS vs on ICFR vs material weakness without misstatement vs confirmed misstatement vs investigation vs remediation/resolved), with per-category severity/eligibility; NVIDIA's 2026 ICFR non-reliance (explicitly no misstatement of issued financials) is now correctly a control-integrity SERIOUS (manual review), not a blocking financial restatement, and related weaknesses/investigations are de-duplicated (not counted as independent risks). Final combined portfolio run: 67 unique issuers / 55 research-eligible operating companies, 53/54 identified (SEC-reachable 92.6% of eligible NAV), **48 issuers assessed, financial-statement diagnostics at 90.4% of research-eligible NAV** (up from 42 / 82.2% — no regression), eligibility split allowed 2 / partial 12 / manual_review 33 / insufficient 1. Non-SEC EU/UK statements (Rheinmetall, BNP, Rolls-Royce) remain unacquired because filings.xbrl.org is unreachable from this environment (code path present; documented limitation). Privacy: real NAV balances removed from all tracked docs (incl. the 7.2F entitlement audit), no history rewrite. Quality: ruff clean (3 pre-existing unformatted files untouched), providers-status test made hermetic; unfiltered Pylint 9.91 (the -0.02 vs 9.93 baseline is from concurrent 7.2F modules, not this pass). No new subscriptions, no trading, no additional AI spend. **Milestone 7.3 not started.**

- **Milestone 7.2G (autonomous equity research quality & valuation integration for `invest analyze`): in progress.** Authoritative plan/acceptance in `docs/02_development_plan/milestone_7.2g.md` (audit of the full execution graph, root-cause trace of 19 observed defects, per-package corrections). Landed packages (each a separate commit, full suite green): **(D) evidence-scoped classification** — new `analysis/classification.py` classifies from the issuer's revenue-recognition/business-descriptive evidence only and suppresses model-irrelevant generic tags, so NFLX → "media and content business", ADBE → "subscription-based recurring revenue business" (previously both "enterprise cloud software platform" with aerospace_defense/banking/retail junk); **(H) sector resolution** — an unresolved sector stays explicitly unresolved instead of silently defaulting to sectors[0]/Materials-XLB; news filters out cover pages/addresses/tables; **(B, #8) evidence-registry sync** — the economic-validation forecast rebuild uses the full evidence registry (removes Adobe's spurious `unknown_evidence_ids` rebuild failure); **(C, #7/#6/#14) financial correctness** — TTM cash flows bridged and `metric_periods` recorded with mixed-period ratio refusal (fixes contradictory cash conversion), newer earnings-release freshness disclosed (Adobe Dec 8-K vs Aug anchor), and missing peer claim fields become unbounded rather than fabricated zero; **(J, #16) uncertainty** — valuation range reconciles with WACC/terminal sensitivity (plausible range 36.71–47.59 vs previously 37.99–41.31 for NFLX); **(L, #15) coverage-aware business risk** — insufficient red-flag coverage can never read as low risk; **(E, #19) depth** — forecast horizon derives from business economics, independent of research depth; **(M, #18) report** — readable status/coverage header and no raw dict/tuple dumps in prose; **(G, #10/#11) scenario transmission** — the shared-macro overlay now applies alongside dependency schedules, so scenarios no longer collapse (NFLX bear $39.25 / bull $42.57 vs all-~$41.31). Open: management/guidance (#4/#5), streaming/software accounting (#12/#13), peer economic similarity (#11), autonomous research-loop refinement, and Package N real-world validation (NFLX/ADBE quick/std/deep before-after, ≥6 diverse companies cold-cache, metamorphic suite). Concurrent `feat/dehardcode-analyze` merged underneath (cd03046) without loss. **Milestone 7.3 not started; screener/trading/broker untouched.**

- **Milestone 7.2 comparison-report correction (post-0967f9d): complete.** Independent review found numerical defects in the allocation comparison report; fixed with production invariants (`tests/test_allocation_report_invariants.py`): (1) no double-counted initial capital — simulations return a real terminal-wealth MULTIPLIER (1.0=principal) mapped once via `terminal_multiplier_to_wealth`/`_to_gain`; (2) opportunity cost is a difference of absolute per-€100k real WEALTH vs 80/20 growth (growth-vs-itself = 0); (3) CAGR is the simulated geometric branch of the terminal-wealth distribution, separate from the CMA arithmetic expectation; (4) scoring sensitivity preserves the real profile and hard constraints (`policy_compliant`) vs a labelled `unconstrained_diagnostic`, and the base scheme reproduces the primary `robust` selection. Regenerated 5/10/15/20y real comparison (per €100k: selected median €109.8k→€143.6k, growth €118.7k→€193.9k; defensive mix trails growth ~€8.9k→€50k real for ~10pt lower p95 drawdown). The erroneous 0967f9d table is preserved as an identified artifact in docs/16. 668 tests, Ruff clean, Pylint 9.93/10 unchanged.
- **Milestone 7.2: complete (A–D), not yet 7.3.** Strategic and adaptive asset allocation: investor profiles + capital market assumptions (7.2A, includes the currency/exposure model and OM3G regression); strategic allocation across 9 methodologies with capital vs risk contribution and hard constraints (7.2B); bounded evidence-tagged tactical overlays + dynamic cash reserves (7.2C); Monte Carlo/block bootstrap/multi-period projections, 14 stress scenarios, robustness and allocation report (7.2D). CLI: `portfolio policy|assumptions|strategic-allocation|tactical-allocation|allocation-compare|allocation-stress|allocation-report`. Deterministic, no AI/subscriptions. Report: `docs/15_strategic_and_adaptive_allocation.md`. 7.2E (advanced red flags / management integrity / thesis monitoring) is scoped in `docs/14` for the next milestone before 7.3.
- **Milestone 7.1.2: substantially complete (acceptance pass done; not pushed).** Read-only live sync verified for IBKR (Client Portal Gateway: positions, cash, pending orders, NAV) and eToro (public API: positions, current value, cash, broker NAV, closed trades). 100% instrument identity coverage by count and NAV. Per-broker sync, cross-broker consolidation, dated snapshot accumulation with staleness, revision-aware historical-balance persistence, manual external assets, reconciliation-bridge components, and an allocation-readiness audit with explicit structured codes are implemented. Inventory/NAV accounting is ready; historical performance, market-risk, covariance allocation, fundamental-scenario and valuation readiness are ineligible for lack of market-data history and company analysis (reported with codes and NAV coverage, gaps do not block inventory accounting). Deep historical transaction ledger is not exposed read-only (Flex parked). See docs/07_3_broker_implementation_audit.md.
- **Quality:** `scripts/run-tests.sh uv run python -m unittest discover -s tests -q` passes all offline tests (full suite ~880 tests after 7.2E). Ruff check and format check are clean. Full Pylint (`uv run pylint src tests`, no message filtering) scores 9.93/10: the residual messages are long-standing pre-existing style/design debt (missing test-class docstrings, import-outside-toplevel, duplicate-code, a pre-existing portfolio cyclic import) that is unchanged by the 7.2 work. The correction modules add only more of the same already-pervasive message types (import-outside-toplevel, test-class docstrings, consider-using-max-builtin) and the score is identical to the pre-correction baseline; no new message category (no new errors, no new cyclic imports — the single pre-existing cyclic import is preserved). The Gateway path is verified read-only for one account; no live trading or account-changing call was made.
- Milestone 0–7.1.1 live AI spend stayed within the configured budgets; no paid subscriptions were purchased.


## Milestone 7.1.3 continuation plan (in progress)

Goal: connect existing market-data / company research / dependency / readiness engines to the real synchronized portfolio. IBKR Flex parked; no new subscriptions; read-only.

### Completed
- 7.1.3B (1/2) currency-correct market data + NAV bridge (commits `28611c3`, `159dcd7`, `dcd3921`): FX direction bug (base-per-unit map used as currency-per-base) removed; the overview-vs-risk-report NAV gap (a ~4% overstatement, exact figures not disclosed) is explained and closed. Provider series accepted only when the quote currency matches the holding; eToro pseudo-suffixes / currency-tagged tickers resolved to the domestic venue and FX-converted; GBp rescaled; bare-symbol collisions not written; Yahoo query2 retry + end-of-day period2; EODHD fallback with venue suffixes; risk-free decimal conversion; NAV-weighted coverage and collision disclosure. New `portfolio nav-bridge` (position/currency reconciliation with explicit residual, fails rather than masking). `performance_disclosure` block prevents hypothetical/reconstructed results being read as realized outperformance. Coverage now 66/69 holdings (~93% of priceable NAV; NOVATEK delisted, two exotic German venues). Record: `docs/11_economic_classification_and_market_data_coverage.md`.
- 7.1.2 accepted and pushed (`83a963e`). Full-history privacy audit clean.
- Item 1 (NAV bridge): the example manual assets (gold/cash/crypto) inflated NAV; removed; real consolidated NAV restored (exact figure not disclosed); no duplicate accounts/lots; no example assets in any stored snapshot.
- Item 2: `src/invest/brokers/fx_acquire.py` — automatic ECB FX (required-pair detection, inverse + EUR triangulation, as-of/staleness, market-vs-broker labels); portfolio views auto-acquire FX when none supplied. Commit `83a963e`.
- Item 5: demonstration isolation — live namespace mutations require `--real`; demo assets use separate `--portfolio-id`; regression tests. Commit `66a8e12`.
- 7.1.3B market data: `src/invest/brokers/market_data_acquire.py` builds the risk engine `market_data` dict (prices/fx/benchmark/risk_free) from real holdings via the keyless Yahoo chart route, with instrument/listing symbol resolution + exchange suffixes; live 55/68 symbols (~84% NAV price coverage). Commit `35bd576`. The existing risk engine then computes historical performance + risk on the real portfolio (TWR/benchmark/excess, correlations).

### Remaining / follow-ups (not 7.2)
- 7.1.3 is complete; the open work items are data entitlements, not code defects: (a) full fund issuer holdings require a holdings provider entitlement (curated fact-sheet top holdings with disclosed residual used meanwhile); (b) company analysis is limited to SEC-covered issuers, so foreign/bank/REIT issuers need specialised acquisition before fundamental-scenario/valuation engines can become eligible; (c) actual investor history needs a longer snapshot series or the parked transaction ledger; (d) NOVATEK is delisted and left stale (disclosed).
- **7.1.3B remaining — economic classification (item 3):** sector/industry/geo/ADR/fund-vs-equity/CFD from deterministic metadata first (EODHD/FMP/Marketstack/Finnhub + instrument metadata), AI only when needed; persist cache; report confidence + NAV coverage. Wire into instruments so sector/geography exposures populate (currently "Unknown").
- **7.1.3C:** fund look-through (ETF holdings), company research integration via existing `invest analyze` (issuer-level reuse, freshness), research depth tiers + prioritization + cost estimate + resume (budget: EUR 3 cumulative, OpenAI).
- **7.1.3D:** portfolio-wide economic dependency aggregation; coverage/readiness by NAV and eligible denominator (asset-class aware); CLI: `portfolio enrich`, `enrich --market-only`, `coverage`, `research-plan`, `analyze --depth --budget`, `dependencies`, keep `refresh` lightweight.
- **7.1.3E:** run market-only then standard-depth analysis on the real portfolio; private consolidated report; NAV-weighted coverage table; independent checks; docs; acceptance.

### Open issue to investigate
- Risk report NAV vs overview NAV (a ~4% gap, exact figures not disclosed): market-data FX vs broker FX / applied prices. Resolved in 7.1.3D/E by an inverted-FX-direction fix; broker vs independent valuation kept distinct, not masked.

### Budget
- OpenAI: 7.1.3 research spent ~EUR 0.49 of the EUR 3 cumulative budget.

### Relevant modules
- `src/invest/brokers/{fx_acquire,market_data_acquire,manual_assets,broker_report}.py`, `src/invest/portfolio/{risk_market,readiness,accounting}.py`, `src/invest/data/providers.py`, `scripts/fetch_real_portfolio_data.py`.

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
