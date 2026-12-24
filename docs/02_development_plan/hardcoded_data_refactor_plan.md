# Plan: De-hardcoding the generic `invest analyze` path

Status: plan only. No code changed. This revision folds in the reviewer's ten
additional requirements and is the authoritative version.

**Objective:** eliminate unjustified hardcoded *economic assumptions* while
retaining deterministic mathematics, explicit contracts, reproducibility and
financial validation.

**Guiding invariant (restated):** the only things allowed to remain hardcoded are
(a) mathematical invariants and accounting identities (e.g. `AFFO = FFO −
recurring_capex + adjustments`, `EV = equity + debt − cash`, NPV/IRR
definitions), (b) deterministic financial *protections* (refusal on missing
material input, positivity/feasibility checks, bounds that encode arithmetic
impossibility), and (c) provider *technical* mappings (a FRED series id → the
series; a venue → ticker suffix). Everything that encodes an *economic
judgement* about a company, sector, country or currency must come from verified
data, an explicit configurable policy, or an evidence-grounded AI proposal —
never a bare literal defaulted in code.

**Verified findings that anchor this revision** (from source, not inference):

- `valuation/engine.py:716` — `recurring_capex = float(reit.get("recurring_capex", 1.238))`:
  a bare company-scale literal silently becomes a generic REIT default.
- `valuation/engine.py:717` — `computed_ffo = net_income  # VICI real estate
  depreciation reported as zero…`: a company-specific (VICI) assumption is baked
  into the generic REIT path.
- `valuation/inputs.py:402-416` — cost-of-capital already carries
  `country_risk_reflected_in_cash_flows=False` and a domicile exposure proxy
  warning (`:454`), i.e. the double-counting guard and revenue-weighted exposure
  gap both exist as hooks.
- `cases/valuation_report.py:112` — evidence inclusion is gated by a hardcoded
  ticker allowlist (`microsoft, jpmorgan, …, vici, xom, delta, tsmc, ferrari,
  salesforce`).

**Coordination constraint:** Milestone 7.3 is active in another worktree. All
work here proceeds in a **separate Git worktree/branch** (see §10) and touches
no shared files of that milestone beyond an explicit documented merge checkpoint.

---

## §1 — Systematic hardcoding audit (gate before any code)

Deliverable: `docs/audit/production_hardcoding_audit.md` (a small Markdown
report; large raw extracts, if any, go to a git-ignored scratch file and are not
committed).

**Coverage — every stage of `invest analyze`:** upstream acquisition
(`analysis/acquisition.py`, `analysis/market_data.py`, `data/*`), orchestrator
(`analysis/orchestrator.py`), forecasting (`valuation/forecasting.py`,
`valuation/forecast_ai.py`, `cases/stock_valuation.py`), dependency analysis
(`analysis/dependencies.py`, `dependencies/*`), valuation
(`valuation/engine.py`, `library.py`, `specialized.py`, `inputs.py`,
`cost_of_capital.py`), red flags (`redflags/*`), reporting
(`reporting/*`, `cases/valuation_report.py`).

**Required hunt list:** ticker-specific branches; company-specific financial
values; hardcoded company assumptions; fixed economic forecasts; static
geographic mappings; fixed sector/industry lists; default currency assumptions;
hardcoded valuation parameters; company-specific evidence identifiers;
fixture-derived financial assumptions used at runtime; silent numerical
fallbacks; arbitrary regulatory/tax assumptions; fixed industry sensitivity
coefficients; keyword-based business classification.

**Classification vocabulary (every occurrence gets exactly one):**

1. Mathematical invariant — keep.
2. Validated financial methodology — keep; cite the validation test.
3. Configurable policy — move to config, do not delete.
4. Provider-specific technical mapping — keep, isolate to provider module.
5. Observable input requiring dynamic acquisition — replace with provider fetch.
6. Economic interpretation requiring AI assistance — replace with evidence-grounded AI + deterministic validation.
7. **Unjustified hardcoding requiring removal** — the target of this plan.
8. Test fixture or demonstration only — must not be reachable from production path; if it is, reclassify 7 + move.

**Mandatory deep-dive (severity-ordered), with the two named items first:**

- **A1 — REIT `recurring_capex=1.238`** (`engine.py:716`). Classify as
  Unjustified hardcoding. Replace: recurring capex must be a sourced figure
  (issuer AFFO reconciliation: `recurring/maintenance capex` from filings) or an
  evidence-grounded assumption with explicit provenance; if unavailable, the
  template refuses AFFO or runs NAV-only and discloses. No silent literal, and
  no company-specific scale disguised as a default.
- **A2 — `computed_ffo = net_income` “VICI” branch** (`engine.py:717`).
  Classify as Unjustified hardcoding + company-specific value. Replace:
  `computed_ffo = net_income + depreciation_amortization − gains_on_real_estate_sales`
  with the real D&A and gains inputs (already parameters of `reit_ffo_affo`);
  where a REIT genuinely reports zero real-estate depreciation, that comes from
  the filing as a verified zero, not a code comment.
- Other candidates already spotted to be sweeped in the audit (not exhaustive):
  `_fallback_assumptions` literals (`stock_valuation.py:94-185`), REIT cap-rate
  grid `[0.065,0.07,0.075]` and AFFO multiple grid `[10,12,14]`
  (`engine.py` sensitivity), `_country_exposure` alias table +
  US fallback (`stock_valuation.py:201-241`), fixed tax default 21% clamps,
  `synthetic_cost_of_debt` spreads, `structurely` keyword buckets
  (`redflags/*`), `_sector_from_sic`, `_classify_archetype`, `FX_SERIES`,
  `SECTOR_PROXIES`/`SECTOR_OPERATING_SERIES`, TSMC/Ferrari condition proxies,
  `valuation_report.py:112` ticker allowlist, `forecast_ai.py:77-88` Microsoft
  special-case.

**Exit criterion:** audit table complete with counts per class per file; the
"Unjustified hardcoding" set becomes the work backlog for §2–§8; no phase below
begins until this is reviewed.

---

## §2 — Dynamic financial reference data (centralized market-reference service)

Turns the audit's "observable input / default currency" items into verified
fetches. Numeric values **always** originate from a provider; AI only proposes
*which* series/strategy.

### 2.1 New module `src/invest/data/market_reference.py`

Explicitly separate the currency/geo dimensions into a typed structure
(`CurrencyDimension`), never a single "currency" field:

- `reporting_currency` — currency of the primary financial statements.
- `trading_currency` — currency the security trades in.
- `valuation_currency` — target of the DCF/NAV outputs (user/policy).
- `cash_flow_currency` — currency of projected cash flows (may differ from
  reporting under segment/foreign-ops translation).
- `debt_currency` — currency of debt (may be multi-currency; carry a mapping).
- `country_of_incorporation` — legal domicile (from filing/profile).
- `geographic_operating_exposure` — revenue/asset-weighted country weights
  (evidence-derived; replaces the domicile-only proxy at `inputs.py:454` and the
  hardcoded alias/fallback at `stock_valuation.py:201-241`).
- `risk_free_reference_currency` — currency whose sovereign curve anchors the
  risk-free rate.
- `sovereign_and_country_credit_risk` — separately tracked country risk premium.

### 2.2 Resolution contracts

- `fx_rate(base, quote, as_of, http)` resolution order: exact pair in an expanded
  static `DEX*` map → **validated triangulation via USD** (and any common numeraire
  where both legs exist) → optional ECB/EODHD provider pair → **AI-proposed
  series id validated against an allowlist then fetched** → explicit
  `ValidationError`. Support **inverse rates** explicitly (derive `rate` from the
  stored orientation, never double-invert silently).
- `risk_free_rate(currency, as_of, http)` must **distinguish** a *sovereign
  yield* from a *default-risk-adjusted reference rate*: prefer the currency's
  benchmark sovereign (e.g. USD→UST, EUR→Bund); if a country's own curve is
  used, its sovereign spread is booked in the **country risk** term, not the
  risk-free term — and the two must never both contain it (**no double-counting**).
- `country_risk_premium(exposure_weights, cap_data, ...)` consumes the
  revenue/asset-weighted `geographic_operating_exposure`, not domicile alone;
  must check `country_risk_reflected_in_cash_flows` before adding CRP to the
  discount rate (`inputs.py:402-416` hook) and refuse to add it twice.
- **Nominal/real and currency consistency validator:** assert that
  `valuation_currency == discount_rate currency == terminal-growth currency ==
  cash-flow currency` after translation; a nominal growth rate in one currency may
  not be discounted with a real rate in another; reject mixed real/nominal.

### 2.3 Validation of every series/AI proposal

`validate_series(spec, as_of)` must check: series **identity**, **units**,
**frequency**, **geography**, **maturity** (e.g. 10y vs 3m), **date/observation
recency**, and **economic meaning**. An allowlisted but economically *incorrect*
series (right units, wrong meaning — e.g. a 3-month bill proposed as a 10-year
government yield) is **rejected** with a typed error. Reuse the
`evidence_supports_claim`/`validate_claim_grounding` helpers for any
AI-proposed id and record an `AICallRecord`.

### 2.4 Caching

Cache **validated series mappings** (currency→series id→semantics, provenance)
in a separate store from **observations** (values with retrieved_at/sha256).
Never let a cached mapping silently outrank a freshly validated one; mapping
cache is invalidated on validation failure.

### 2.5 Wiring

- `analysis/financials.py` — delete local `FX_SERIES`; call
  `market_reference.fx_rate`.
- `valuation/inputs.py:78,201,305,313` — `build_profile`/`build_cost_of_capital`
  obtain FX and risk-free via the service (thread `http`/`as_of`).
- `analysis/acquisition.py:154,166,201` and `analysis/market_data.py:381,497` —
  remove silent `"USD"` coercion; return `None` + `currency_unknown`
  intervention; the pipeline then either derives currency from verified
  metadata or refuses.

### Tests (§2)

`tests/analysis/test_market_reference.py` (hermetic, fake client): exact pair,
inverse, USD triangulation, provider fallback, AI-proposed series (mock
`chat_json`), **economically-wrong-but-allowlisted series rejected**, double
country-risk refusal, nominal/real mismatch refusal, mapping/observation cache
separation. `tests/analysis/test_financials_fx.py`: SEK/KRW/BRL now resolve;
unknown currency refuses. Regression: current USD/EUR path unchanged
(`test_valuation_generic_pipeline.py`).

---

## §3 — Open-vocabulary business classification

### 3.1 Evidence-grounded classifier

New `src/invest/analysis/classification.py`: `classify_company(ai_client,
evidence, market, *, snapshot=None)`. Consumes the filling-text/research evidence
already assembled (`analysis/research.py`, `company/analysis.py` helpers). Prompts
with "Do not restrict yourself to a fixed taxonomy" (mirror
`dependencies/discovery.py:17`). Output separates:

- **Descriptive open vocabulary** (free text, quoted + cited): business model,
  sector, industry, revenue mechanisms, cost structure, economic dependencies,
  cyclicality, competitive dynamics, capital intensity, regulatory environment,
  relevant operational metrics.
- **Controlled machine-readable identifiers**: `canonical_economic_concepts[]`
  (mapped to existing canonical concept ids where a semantic equivalent exists),
  `valuation_template_id` (must exist in `valuation/library.py` registry),
  `geographic_exposure` hints (go to §2 evidence resolution), `scope_catalog`
  hints (for red-flag scopes).

Rules enforced in code:

- **Never force an unfamiliar company into the nearest known category.** If no
  canonical concept fits, emit a new free-text concept + a `candidate_new_concept`
  flag for review; do not invent an alias and do not duplicate an existing
  economic factor (dedupe against the factor/concept registry before persisting).
- Every identifier/value carries `citations:[evidence_id]`; uncited → dropped and
  logged; grounding failure → fall back.
- Offline (`ai_client is None`) → deterministic baseline relocated here
  (`_classify_archetype` + `_sector_from_sic`), tagged
  `classification_source="offline_heuristic"`.

### 3.2 Consistent consumption

Carry `profile["classification"]` (descriptive + identifiers) and feed **all**
of: sector conditions (replaces `sectors[0]` fallback / substring in
`research.py:71-80`, `evidence.py:235-240`), peer discovery (seed from
classification, not just SIC), dependency research (seed business model into
`dependencies` discovery), forecasting (archetype/segment-aware defaults),
red-flag applicability (tag + scopes), valuation template selection (§5),
portfolio economic exposure (expose identifiers; see §10 non-interference), and
future screening (store canonical concepts).

### 3.3 Red-flag business context = sourced values only

`redflags/context_builder.py:988-1034` — populate `business` scopes
(`software.nrr`, `bank_capital.cet1_ratio`, `reit_affo.affo_ps`,
`energy_reserves.reserve_life_years`, `patents[]`, …) from **sourced,
economically-meaningful values** (cited financials/filing facts). **Do not treat
AI-generated business descriptions as observed quantitative business metrics**: a
narrative like "high customer retention" is not an NRR number; scopes stay `{}`
(→ `UNKNOWN`) until a real value is sourced. `redflags/industry.py` closed tags
become a *scope-schema catalog* only; brand-name keyword lists deleted.

### Tests (§3)

`tests/analysis/test_classification.py`: open-vocab classification with
citations applied; uncited/low-confidence → offline heuristic; unfamiliar
company → new concept, not forced; semantic-equivalent resolution; red-flag
scopes populated only from sourced values (grounded vs narrative-only).
Fixture `fixtures/synthetic/unseen_business/` (shipping/telco-tower, non-English
description) with recorded AI snapshot.

---

## §4 — Multi-archetype and segment classification

- **No single-archetype assumption.** Classification output may carry
  `primary_archetype` + `secondary_archetypes[]` + `segments[]`, each with its
  own business model, revenue mechanism, geographic exposure, capital
  requirements, cyclical sensitivity and candidate valuation methodology.
- Segment-aware analysis: where evidence is sufficient, propose
  **segment-specific valuation and sum-of-the-parts** (the
  `sum_of_the_parts` template already exists in `library.py:277`); where not,
  disclose the limitation and use a defensible consolidated method.
- **Reconciliation to consolidated statements** (new helper, e.g.
  `valuation/segments.py`): reconcile segment values to consolidated revenue /
  EBITDA; subtract **corporate costs**, **minority interests**, and apply
  **taxes** consistently; add **cash**, subtract **debt**. Prevent
  **double-counting** of shared assets, overlapping revenue, intercompany
  transactions and consolidated dependencies — explicit checks that segment
  revenues sum ≤ consolidated revenue (with a reconciling "unallocated" bucket),
  and that shared assets aren't counted in two segments.
- Feed AMZN/MELI/NEE-style multi-model names (see §9 matrix) through segment +
  SOTP, not a single operating DCF.

### Tests (§4)

`tests/valuation/test_segments.py`: two-segment company reconciles to
consolidated; shared-asset double-count is caught; insufficient segment evidence
→ consolidated with disclosure; minority/corporate-cost/tax bridge ties out.

---

## §5 — Specialized valuation routing

### 5.1 Replace substring dispatch with explicit applicability contracts

`valuation/engine.py:926-960 value_company` — drop
`if "bank" in archetype` / `if "reit" in archetype`. Introduce an
`ApplicabilityContract` per template (extend `TemplateSpec` in
`valuation/templates.py`): declared `archetype_tags`,
`required_statement_structure`, `required_inputs`, `freshness_rule`,
`currency_unit_rule`, `methodology_validators`, `maturity` (draft/validated/
production). `TemplateRegistry.select` matches a classification/segment to
templates via these **contracts**, not string heuristics.

### 5.2 AI proposes, registry disposes

AI may return a **ranked list of candidate templates with economic rationale**;
the deterministic registry **independently validates**: business compatibility,
required financial-statement structure, required-input availability, data
freshness, unit/currency compatibility, methodological applicability, template
maturity/validation status. An **explicitly requested template must not bypass
economic-compatibility checks**. Distinguish *available* from
*production-ready* templates in output and reporting.

### 5.3 Upstream refusal reconsidered

`analysis/orchestrator.py:638-642` — remove the blanket
`archetype != "operating company"` refusal. Keep the positive
revenue/operating-income gate (`:634-637`) **only** for operating/FCFF templates;
specialized templates declare their own required inputs. Refusal happens only
when no applicable template can be satisfied.

### 5.4 Missing-input acquisition loop (explicit, ordered)

1. Identify economically applicable methodologies (contracts).
2. Determine required missing inputs.
3. Search existing cached evidence.
4. Acquire targeted information from permitted providers (respecting provider
   fixes/privacy limits).
5. Reconcile and validate evidence.
6. Reassess methodology eligibility.
7. Execute supported valuations, **or explicitly refuse**
   (`template_refused:<id>:<reason>`). **Never fill essential missing inputs with
   arbitrary defaults** — a specialized valuation missing a core input refuses,
   it does not silently borrow `1.238` or `computed_ffo = net_income`.

### 5.5 Make specialized models actually work through analyze

Wire and prove end-to-end through `invest analyze` (not only isolated template
tests): **bank, REIT, insurer, commodity producer, regulated utility,
high-growth**. Includes fixing the REIT A1/A2 hardcodes (§1) so REIT succeeds
honestly or refuses explicitly.

### Tests (§5)

`tests/valuation/test_template_dispatch.py`: each archetype → intended
`template_id`; explicit-request-but-incompatible → rejected; bank without ROE
path → `template_refused`; missing-input acquisition loop resolves from cache,
else refuses. `tests/analysis/test_generic_analysis.py`: bank/REIT/insurer/
commodity/utility/high-growth run through the full orchestrator on fixtures.

---

## §6 — Dynamic tax and financing assumptions

New `src/invest/valuation/jurisdiction.py`.

### 6.1 Tax evidence hierarchy (ordered, first available wins; each step cited)

1. Explicit **management guidance** tax rate.
2. **Normalized historical effective tax rate** (with exceptional-item
   exclusion).
3. **Verified statutory** rate for the jurisdiction(s).
4. **Geographic profit exposure** weighting of statutories.
5. **Evidence-grounded scenario range**.
6. **Explicit refusal or conditional estimate** (never a bare 21%).

Must consider **exceptional items, loss carryforwards, deferred taxes, tax
incentives**. Replaces the fixed 21% default + `[0,35%]` clamp
(`inputs.py:317-318`); the clamp remains only as an arithmetic sanity bound.

### 6.2 Cost of debt evidence hierarchy (ordered)

1. Observable **debt yields**.
2. Current **refinancing conditions**.
3. Company-specific **credit spreads**.
4. Verified **credit ratings + market spreads**.
5. Normalized effective **borrowing cost**.
6. Comparable **credit benchmarks**.
7. Explicit **bounded assumption**.

**Do not auto-assign an EM spread merely because of location** — country/location
may inform but cannot alone justify a spread; it must be evidenced. Replaces the
unconditional EM widening tentatively proposed earlier and the fixed
`rf+120bp` for financials/REITs (`inputs.py:380`) with the above hierarchy.

### Tests (§6)

`tests/valuation/test_jurisdiction.py`: each tax tier selected with citation;
carryforward/deferred handling; cost-of-debt tier selection; an EM-located issuer
with low-evidenced yields does **not** get an automatic EM spread.

---

## §7 — Forecast constraints

Replace universal bounds (`forecasting.py:171-198`, `methods.py`) with
**context-aware validation** driven by: historical company behavior, industry
distributions, business maturity, inflation regime, currency, capital structure,
market growth, reinvestment requirements, capacity constraints, management
guidance, competitive position. Concretely:

- Bounds become **functions** of context (e.g. growth ceiling tracks the
  valuation currency's long-run inflation/market-growth proxy from §2; margin
  band tracks the company's own history + industry distribution), not constants.
- **Retain universal mathematical feasibility checks** (WACC > g, no negative
  terminal FCFF, arithmetic domain checks) — these are invariants.
- **Material departures** from historical or peer evidence require an **explicit
  economic mechanism** (a cited driver), else the assumption is rejected/flagged.
- **AI-generated assumptions are hypotheses until validated** — they enter the
  engine only after passing the context validators; never as verified facts.

### Tests (§7)

Extend `tests/valuation/test_valuation_core.py`: high-inflation currency allows a
higher nominal g with a cited mechanism; an unjustified departure is rejected;
feasibility invariants still enforced; AI hypothesis rejected when uncited.

---

## §8 — International benchmarks (promoted to core roadmap)

Elevate former Phase 3:

- Resolve **local, regional and global beta benchmarks** (`analysis/acquisition.py`)
  by suitability: economic exposure (from §3 geographic exposure), **return
  currency**, trading venue, liquidity, data quality, **historical overlap**.
- **Do not assume listing geography determines the benchmark** (a US-listed ADR
  of a European issuer may benchmark to a home index).
- **Preserve consistent FX treatment** when estimating beta: if the stock return
  is in its trading currency and the benchmark in another, apply the same FX
  translation as the valuation (§2) so beta is not contaminated by FX noise
  unless economically intended; document the choice.
- `brokers/market_data_acquire.py:32-104` — extend venue→suffix/currency to APAC/
  CA and make benchmark/risk-free configurable (not `ACWI`/`^IRX`).

### Tests (§8)

`tests/analysis/test_market_data_routing.py`: benchmark suitability selects a
home index for a US ADR; FX-consistent beta on a recorded fixture; APAC venue
resolution; fallback to SPY is disclosed, not silent.

---

## §9 — Generalization and regression validation

### 9.1 Diverse validation matrix

Real-world validation using **genuine available evidence**, plus synthetic exact
cases:

| Ticker | Purpose | Expected routing |
|---|---|---|
| NFLX | ordinary operating company | operating FCFF |
| RACE | luxury vs automobile classification | operating; classification distinguishes |
| AMZN | multiple business models | segments + SOTP |
| MELI | commerce + financial services | segments (commerce + fintech) |
| JPM | bank | bank residual income |
| VICI | REIT | REIT NAV/AFFO (honest, A1/A2 fixed) |
| ALL | insurance | insurer |
| XOM | commodity producer | commodity normalized cycle |
| NEE | regulated utility + generation | utility (+ segment generation) |
| ASML | international reporting/exposure | operating; correct benchmark/FX |
| NVO | DKK valuation | DKK resolves via §2 |
| TSM | TWD reporting + USD ADR | TWD→USD, ADR benchmark |
| + ≥3 previously unseen international issuers | generalization | classification→routing→value |

Synthetic exact cases for **unsupported markets** and **missing-data** scenarios
must exercise explicit refusal paths.

**No issuer may succeed via ticker-specific logic** — a grep test asserts no
production-path literal references any matrix ticker/company id (excludes
`tests/`, `fixtures/`, provider mapping).

### 9.2 Metamorphic tests

- Changing an **irrelevant ticker label** must not change economic
  classification.
- **Equivalent currency translations** preserve economic value (within rounding).
- **Different listings of the same share class** reconcile.
- Equivalent metrics in **different unit scales** (thousands vs millions) produce
  identical results.
- **Missing evidence must never improve confidence** (remove an input → confidence
  non-increasing).
- Changing **business evidence** changes classification **when economically
  justified**.
- **Unsupported specialized models refuse safely**.

### 9.3 Regression baselines

Preserve previous verified valuations as **regression baselines**; investigate
**legitimate differences** rather than forcing identical values (e.g. REIT after
A1/A2 fix will legitimately differ — record why). Baseline file under
`tests/cases/` with a documented tolerance and an allowlist of
"intended-change" deltas.

---

## §10 — Delivery and coordination

- **Plan first:** this document is the updated plan; implementation is
  independently reviewable per phase (§1 is a gate; then §2→§3→{§4,§5,§6,§7,§8}
  in dependency order §4/§5 depend on §3; §6 depends on §2/§3; §7 depends on §2;
  §8 depends on §2/§3; §9 continuously).
- **Separate Git worktree/branch** (do not edit `.kilo/agent-manager.json`): e.g.
  `feat/dehardcode-analyze` in a distinct worktree; keep changes off the active
  Milestone 7.3 branch. Documented **merge checkpoint** with explicit file list +
  a rerun of the **complete combined test suite** afterward
  (`backend/run-tests.sh` for backend; `scripts/run-tests.sh` for other checks).
- **Backwards-compatible result contracts where feasible:** new fields are
  additive (`classification`, `template_selection.candidates`,
  `reference_data.provenance`, `segment_valuation`); existing keys keep shape;
  where a contract must change, version it and document the migration in the
  phase report.
- **Correctness of provider/guard behaviour over results-parity:** when in doubt,
  prefer refusing over defaulting (financial-validity requirement).
- **Budget:** max **€3** additional live-AI development expenditure, within the
  existing monthly budget. Prefer recorded snapshots for deterministic tests;
  reserve live AI for the validation matrix where genuine evidence demands it.
- **Provider/privacy:** honour existing provider fixes and privacy sanitisation
  (`economic_intelligence` allowlist, private-data rules); no new provider that
  stores or exfiltrates private broker data.
- **No subscriptions or trading;** broker connectors remain read-only.
- **Do not modify unrelated portfolio optimization** functionality
  (`portfolio/optimizer.py`, `allocation_sim.py`, `risk_market.py` allocation
  paths) — the plan exposes classification identifiers but does not rewire the
  optimizer; any needed portfolio-touch is a separate plan.
- **Test lock discipline:** every test/build launch goes through
  `backend/run-tests.sh` / `scripts/run-tests.sh`; no two suites concurrently.

---

## Phase sequencing summary

| Phase | Depends on | Nature | Gate |
|---|---|---|---|
| §1 Audit | — | read-only analysis | audit report reviewed; unjustified-set fixed |
| §2 Reference data | §1 | deterministic service | reference-data + FX tests green |
| §3 Open-vocab classification | §2 | AI + validation | classification/scope tests; offline parity |
| §4 Segments/SOTP | §3 | AI + reconciliation | segment tests |
| §5 Dispatch + missing-input loop | §3 (and §1 A1/A2) | deterministic + AI-ranked | dispatch + end-to-end archetype tests |
| §6 Tax/financing | §2,§3 | AI tier + bounds | jurisdiction tests |
| §7 Forecast constraints | §2 | deterministic + AI hypotheses | forecast tests |
| §8 International benchmarks | §2,§3 | provider + selection | benchmark tests |
| §9 Validation matrix | all | tests | matrix + metamorphic + baselines pass |
| §10 Delivery | — | coordination | merge checkpoint + full suite rerun |

## Out of scope (follow-ups, explicitly not this plan)

- `portfolio/classification.py` `_CURATED`/`_SECTOR_LOOKUP`/`_COUNTRIES` and
  `CURATED_FUND_HOLDINGS` (same pattern, portfolio path; broaden `ai_classify` to
  open vocab + move rows to a data file — separate plan).
- `dependencies/research_workflow.py` 5-company templates (reachable only via
  `drivers-research`) — convert to generic AI discovery or retire.
- `portfolio/factors.py` `_sector_default` tech-centric defaults.
- SEC-only identity/filings for non-SEC-registered issuers (needs a filing-source
  abstraction — much larger).

---

## IMPLEMENTATION STATUS (branch `feat/dehardcode-analyze`)

All phases §1–§10 implemented and committed in an isolated worktree. The
reproducible `valuation-case` golden report (`tests/cases/baselines/
valuation_case_baseline.txt`, fixture-only, offline) is byte-identical modulo run
id / AI-usage / retrieval timestamps. Full suite: 108 test modules OK.

### Delivered per phase
- **§1** — `docs/audit/production_hardcoding_audit.md`: 137 items classified across
  the 8-class vocabulary; 63 class-7 "unjustified hardcoding" backlog.
- **§2** — `invest/data/market_reference.py`: `MarketReference` with validated FX
  (exact/inverse/USD-triangulation/AI-proposed-then-verified), sovereign
  risk-free resolution, economic-meaning series validation
  (`validate_yield_series`), country-risk double-count guard
  (`assert_no_country_double_count`), nominal-currency consistency, separate
  mapping vs observation caches, and `CurrencyDimensions` (9 dimensions). Wired
  into `build_cost_of_capital`, `build_profile`, and `financials._resolve_fx`
  (removed the 9-pair `FX_SERIES`). Silent USD defaults removed in
  `valuation/data.py` (price currency, country, `_to_millions` now scales any
  ISO monetary unit).
- **§3** — `invest/analysis/classification.py`: open-vocabulary, evidence-grounded
  `classify_company` with descriptive-vs-controlled split, canonical concept
  mapping, new-concept preservation (no aliasing/duplication), template-candidate
  validation against the registry, offline heuristic fallback. Red-flag
  `business` scopes now populated from **sourced** metrics only
  (`context_builder._business_scopes`); narrative is never inserted as a metric.
- **§4** — `invest/valuation/segments.py`: primary/secondary archetypes, segment
  model, reconciliation to consolidated statements (revenue-overlap and
  shared-asset double-count rejection), and SOTP-vs-consolidated decision that
  discloses the limitation when segment evidence is insufficient. Orchestrator
  records `profile["segmentation"]`.
- **§5** — `TemplateRegistry.assess()` applicability contracts (compatibility
  without naive substring matching, available vs missing-inputs vs incompatible
  vs not-production-ready, explicit request cannot bypass compatibility);
  `engine.value_company` normalized-archetype dispatch; specialized
  insurer/commodity/utility routing with explicit `template_refused` when inputs
  are missing (never arbitrary defaults); upstream blanket refusal replaced by
  specialized routing. **REIT A1/A2 fixed**: `recurring_capex` no longer defaults
  to `1.238` (refuses without a sourced value) and FFO is no longer `net_income`
  (uses reported FFO, or NI + depreciation − gains, refusing without either).
- **§6** — `invest/valuation/jurisdiction.py`: `resolve_tax_rate` and
  `resolve_cost_of_debt` evidence hierarchies; no bare 21% default, no
  location-triggered EM spread.
- **§7** — `invest/valuation/forecast_context.py`: context-aware `validate_forecast`
  that keeps feasibility invariants, requires a mechanism for material
  departures, treats AI assumptions as hypotheses, and falls back to legacy
  bounds only when no context is supplied.
- **§8** — `invest/analysis/benchmarks.py`: exposure/currency/venue-driven
  benchmark resolution (`resolve_benchmark`; listing geography does not determine
  benchmark; disclosed SPY fallback) and FX-consistent beta; venue suffix/currency
  catalog extended.
- **§9** — `tests/analysis/test_generalization.py` (metamorphic: irrelevant label,
  unit-scale equivalence, missing-evidence never raises confidence, business
  evidence changes classification, specialized refusal safety) +
  no-ticker-literal and no-VICI/1.238 production guards +
  `tests/analysis/test_unseen_matrix.py` (unsupported market, missing data) +
  baseline lock.

### Coordination notes (§10)
- Branch `feat/dehardcode-analyze`, worktree `/tmp/kilo/dehardcode-analyze`, cut
  from clean `main` (`d23dd87`) so the active Milestone 7.3 working tree is not
  disturbed.
- Result contracts are additive (`classification`, `segmentation`,
  `template_selection` via `assess`, `reference` provenance); existing keys
  preserved. No change to portfolio optimization.
- Merge checkpoint: rebase `feat/dehardcode-analyze` onto the then-current
  `main`, resolve only overlapping edits to `analysis/orchestrator.py` and
  `valuation/inputs.py`, then rerun the full combined suite and the
  `valuation-case` golden diff.

### Independent review pass (post-implementation)
An independent code review of the full changeset requested changes, all addressed
with regression tests:
- **FX direction (critical):** `_resolve_fx` now stores `reporting_per_valuation`
  as the reciprocal of the service's valuation-per-reporting rate, and the
  `build_profile` reference fallback likewise; added direction tests.
- **Triangulation cache:** synthetic triangulated ids are no longer written to the
  direct-series cache (legs remain cached); repeat requests are stable.
- **Specialized fallthrough:** a single `valuation/archetypes.canonical_family`
  resolver is shared by orchestrator and engine; when `require_specialized` is set
  and no handler fits, the engine returns an explicit refusal envelope (with
  `base_value_per_share=None`, `methods`, `method_combination`) instead of an
  operating DCF. Explicitly-opted-out callers (valuation-case demo) keep DCF with
  disclosure.
- **Routing grounding:** an AI archetype that differs from the deterministic
  baseline requires `archetype_evidence_ids`; otherwise it reverts to the baseline.
- **Reference series:** AI-proposed FX requires both currency codes; proposals are
  not cached (orientation-safe); EUR sovereign aggregate is labelled a
  sovereign-yield proxy with an embedded-spread warning.
- **Mixed-currency beta:** missing FX for a cross-currency pair returns empty
  series (candidate unusable) rather than a mixed-currency beta.
- **Template compatibility:** negation-aware, stopword-filtered, canonical-family
  matching; "operating company" and "not a bank" no longer match the bank template.
- **REIT:** `reported_affo` missing now computes AFFO from sourced FFO less capex
  (never a silent zero); the residual is labelled `unexplained_reconciliation_adjustment`.
- Insurer/utility templates keep their registry `experimental` status (not upgraded
  to production).

Result: lint clean on all new/changed modules; `valuation-case` golden unchanged;
108 test modules OK.
