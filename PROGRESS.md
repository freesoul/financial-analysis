# Progress

Last updated: 2026-12-27

## Current state

The repository is at **Milestone 7.5.6.1** on `main`: evidence-grounded research, financial
reconciliation, portfolio integration, risk/optimization and event intelligence are implemented and
tested offline. The system is **supervised-research ready**; allocation and automatic execution
remain intentionally disabled by publication/allocation safeguards.

### Capability matrix

| Capability | Status | Authority / notes |
|---|---|---|
| Company research and evidence acquisition | Implemented | Staged pipeline; SEC/ESEF/macro/news routing, point-in-time cutoffs, bounded acquisitions; see `docs/architecture.md`, `docs/research_and_evidence.md` |
| Equibles structured evidence enrichment | Implemented (quota-aware) | Shared CachedHttpClient adapter and account-wide cross-process quota ledger; canonical facts/history merge, segments/geography, KPI observations for operating history/forecast, guidance evidence/promise ledger, transcripts, canonical dividend-event evidence transmitted into existing distribution/expected-return yield logic, buybacks/splits, insiders, risk disclosures, customer-concentration red-flag scope, post-freeze estimates comparison; source-lineage and conflict handling; `EQUIBLES_API_KEY`, 80/day automated budget |
| Financial statements, reconciliation and capital claims | Implemented | Inline XBRL/company facts + filing text; explicit zero/absence/missing states, equity bridge, no double count; some legacy/international extraction gaps remain |
| Classification, operating economics, guidance | Implemented with gaps | Generic multi-archetype classification and guidance extraction/reconciliation; KPI/segment coverage and guidance breadth still incomplete |
| Independent forecasts and valuation | Implemented | Guidance-blind operating identities, versioned templates (industrial/bank/REIT/etc.), economic validation, diagnostic vs publishable states |
| Dependencies and event transmission | Implemented | A–F evidence hierarchy, double-count guards, duration/scenarios, currency translation, thesis changes; legal/product applicability can stay unresolved |
| Peer discovery and relative valuation | Implemented | Multi-basket verified comparability, purpose-specific contributor universes, beta eligibility; some issuers lack sufficient contributors |
| Adversarial validation and red flags | Implemented | Frozen training/holdout benchmarks, severity/lifecycle/gates; live-AI falsification beyond benchmarks remains open |
| Portfolio accounting and coverage | Implemented | Multi-broker/currency lots, restricted assets, identity/coverage denominators; disclosed FX/tax/broker data gaps |
| Risk, covariance and expected returns | Implemented | Pairwise 120-observation engine, PSD/shrinkage, DCF roll-forward, ordered scenario bounds, distribution evidence |
| Optimization, rebalancing and decision reports | Implemented, allocation-gated | Solver/feasibility/eligibility separated, constraints/permissions/costs/tax gates; zero allocation-eligible assets in latest recorded offline acceptance |
| Offline replay, fixtures and benchmarks | Maintained | `scripts/dev.py`, frozen checkpoints, strict replay, `fixtures/`, `tests/fixtures/`, `benchmarks/`, `tests/validation/` |
| Broker integration | Read-only | IBKR/eToro snapshot import only; see `docs/broker_integration.md`; no orders |

See `docs/known_limitations.md` for current gaps and `docs/*_methodology.md` for rules.

## Current verification

- Full offline regression suite passes through `scripts/run-tests.sh -j 8` (~200 test modules).
- Independent reconstruction (`tests/validation/m7_3_1_reconstruction.py` via
  `tests/portfolio/test_reconstruction.py`) is part of the suite.
- Offline component stages and frozen-report replay (`scripts/dev.py run-stage|report|revalue|
  redflags|offline-replay`) are the preferred development checks.
- Latest recorded offline portfolio rebuild: 21 full-research issuers, 18 guidance issuers,
  21 quantified-dependency issuers (~65% NAV), 12 publishable valuations (~50% NAV), 0
  allocation-eligible. Independent verification of 9 companies/90 checks had 0 failures.
- No live AI, broker or paid provider calls are required for development validation.
- Milestone 7.5.6.1 Equibles acceptance (recorded offline replay, 8 issuers): 0 additional provider
  requests and €0 AI on replay; TSM moved from `partially_complete` to usable financial package with
  29 new actuals and 30 new KPI observations; ADBE added 21 actuals, reconciled segment/geography
  groups, 135 KPI observations, 18 guidance commitments and 4 transcript excerpts; O added 315 KPI
  observations;   184 unique numerical filing checks matched; 35 material disagreements and rejected
  stale aliases were preserved for investigation rather than overwritten. Offline replay confirmed
  Equibles dividend-event evidence reaches the distribution classifier and expected-return yield path
  (KO corroborated existing filing-derived interim DPS without overriding it; non-payer absence was
  not promoted to verified zero); offline replay made zero new HTTP or AI calls. Live Free-tier
  verification used 49 requests before provider-reported remaining quota reached zero
  (account-shared allowance).

## Priorities (not started unless noted)

1. **Report and extraction quality**: resolve remaining guidance/KPI/scale anomalies found by report
   reading; broaden earnings-release guidance evidence and new-conversion capital-claim recovery;
   fix advisory/asset revenue extraction for cohort failures.
2. **Specialized methodologies**: wire named assumptions for REIT/insurer/commodity cases where
   evidence exists; keep explicit refusals where evidence is absent.
3. **International coverage**: improve ESEF/UK structured extraction or document unsupported
   PDF-only/F-6/ambiguous issuers; keep restricted assets separate.
4. **Publication vs allocation**: reduce unsupported claim-bound and distribution blockers without
   weakening publication/manual-review/allocation safeguards; allocation remains separate.
5. **Adversarial validation**: extend live-AI challenge falsification/evaluation beyond frozen
   benchmarks while preserving evidence/period/scope corroboration.
6. **Research depth**: expand operating KPI/segment coverage and shared-factor dependency mapping
   beyond currently cached full-research issuers; keep offline replay cheap.

## Roadmap (future, not started)

- **Milestone 8**: global investment screening and opportunity discovery (universe, multi-stage
  screening, portfolio-aware candidates, candidate comparison/funding).
- **Milestone 9**: backtesting, calibration, point-in-time historical reconstruction and paper
  portfolio evaluation.
- **Milestones 10–13 (recommended extensions)**: continuous intelligence, dashboard, controlled
  execution and commercialization, only after supervised-research validation and explicit safety
  gates.

No Milestone 8 code or automatic trading/allocation should begin until the remaining publication,
manual-review and validation gaps are addressed.
