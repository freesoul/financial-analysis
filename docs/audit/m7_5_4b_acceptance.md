# Milestone 7.5.4B acceptance — Event intelligence, source routing, economic transmission and portfolio exposure

Date: 2026-12-26
Status: **Accepted** (offline regression suite, isolated stages, bounded live public acquisition)
Delivery: pushed directly to `main` (no additional branch/PR per milestone workflow) — implementation commit `0978504`; audit artifacts commit `bbde561`

## 1. Objective and deliverables

**Objective:** improve the quality of financial analysis by implementing reliable, source-routed event
intelligence that discovers relevant company, sector and geopolitical events, separates headlines and evidence,
deduplicates reporting, preserves point-in-time history, transmits events through evidence-graded economic
mechanisms and duration-aware scenarios, discovers beneficiaries and thesis changes, refreshes selectively and
produces portfolio-level event exposure briefings — while keeping deterministic controls and privacy boundaries.

Delivered audit artifacts:

- `docs/audit/m7_5_4b_acceptance.md` (this report) and `m7_5_4b_acceptance.json`
- `docs/audit/m7_5_4b_source_entitlements.md` / `.json`
- `docs/audit/m7_5_4b_event_case_studies.md` / `.json` plus per-company case studies
- `docs/audit/m7_5_4b_economic_transmission.md`
- `docs/audit/m7_5_4b_component_testing.md` / `.json`
- Supporting reconciliation / briefing artifacts: `m7_5_4b_peer_forecast_reconciliation.md`/`.json`,
  `m7_5_4b_portfolio_event_briefing.md`/`.json`
- Gitignored private human-readable briefing: `.cache/invest/events/portfolio_events_briefing.md` (synthetic illustrative evidence in this acceptance; not committed)
- Raw bounded live acquisition evidence: `m7_5_4b_live_*_acquisition.json`
- Reusable artifact builder: `docs/audit/m7_5_4b_build_artifacts.py`

## 2. Existing-service baseline (Phase B)

New capabilities extend existing services rather than replacing them:

| Existing service | Reused for | Extension in 7.5.4B |
| --- | --- | --- |
| `invest.data.http.CachedHttpClient` + provider policies + `invest.dev.offline` | cached HTTP, quota/policy, offline violation, provenance | new source routes/policies (GDELT, Fed, ECB, EIA); excerpt acquisition with rights gate |
| `invest.data.sec.SecEdgarClient` / submissions | primary SEC filing metadata | company filing events (`acquire_sec_company_events`) |
| `invest.data.fred.FredClient` | FRED/ALFRED observations and vintages | point-in-time macro acquisition (`acquire_fred_series_points`) |
| `invest.dependencies.estimation` methods A–F, `dependencies.graph`, `conditions.model.event_duration_metrics` | quantification hierarchy, dependency graph safeguards, duration model | event transmission relationship/graph compiler, event duration/scenario integration |
| `invest.redflags.thesis.assess_thesis` | consequence/threshold thesis evolution | event-driven thesis change assessment preserving user thesis origin |
| `invest.analysis.peer_comparison.challenge_independent_forecast` | frozen standalone forecast challenge | corrected historical-divergence vs forward-challenge methodology (WP1) |
| `invest.analysis.news.assess_news_evidence` | existing news verification | verified events preserve source quality and claim status ladder |
| `invest.dev.stages` / `scripts/dev.py` | isolated component stages, evidence loading, offline mode | 16 event-intelligence stages; `acquire-news`/`acquire-events` |
| `invest.cli` / orchestrator / reporting | production CLI, integrated analysis, markdown reporting | `invest news/events`, `invest portfolio news/events`, event-driven `thesis-changes`; deterministic `event_intelligence` summary in analysis |

Baseline conclusion: the existing news module previously concentrated on relevance and verification of a
news list; the peer challenge methodology conflated historical peer divergence with a material contradiction.
This milestone adds canonical event identity/versioning, source-routed acquisition, evidence-graded economic
transmission, duration/scenario modelling, beneficiary/thesis analysis, cache reuse/invalidation and portfolio
aggregation, while reusing the existing abstractions above.

## 3. Implemented modules and contracts

- `invest.analysis.peer_comparison` (WP1): documented 9-classification forecast-challenge taxonomy
  (`historical_peer_divergence`, `historical_peer_consistency`, `forward_peer_corroboration`,
  `forward_peer_challenge`, `structural_competitive_difference`, `potential_market_share_change`,
  `unresolved_disagreement`, `insufficient_comparable_evidence`, `incompatible_comparison`). Material challenge
  requires comparable forward evidence / traceable economic evidence / corroborated guidance against a broad,
  comparable sample. Historical divergence creates investigative questions; market-share changes require an
  independent denominator; frozen standalone forecast is preserved.
- `invest.analysis.event_sources`: source catalog (official corporate, official government, monetary/macro,
  commodities/energy, global discovery, financial news providers, geopolitical datasets) with route, tier,
  claim-dependent authority, rights/licensing, entitlements, acquisition adapters, source probes and bounded
  primary document excerpt acquisition. Discovery-only feeds never establish material quantitative claims.
- `invest.analysis.event_registry`: canonical event registry with append-only versions, open category taxonomy,
  lifecycle statuses, deduplication (exact, syndicated, repeated, independent corroboration, material update,
  correction, amendment, reversal, related distinct), timeline diffs, point-in-time reconstruction, source
  provenance, freshness policies, consumer fact-fingerprint registration and selective invalidation.
- `invest.analysis.event_duration`: formal/economic duration separation, scheduled review/expiration dates,
  persistence/escalation/reversal factors, six unweighted scenario paths, explicit probability-basis types
  (unweighted, empirical, external, analyst assumption), no invented probabilities.
- `invest.analysis.event_transmission`: evidence-graded economic relationships, exploratory vs quantitative
  graphs with cycle/materiality/dedup/time-index safeguards, financial transmission (line effects through FCFF,
  taxes, margin), hedging/contract-lock/pass-through coverage, double-count isolation, systematic-risk and
  intrinsic-value/market-loss separation, currency translation, beneficiaries, thesis changes, red-flag dedup.
- `invest.analysis.event_intelligence`: dynamic grounded research agenda, deterministic query validation,
  relevance by company exposure dimensions, verification, geopolitical exposure distinctions, assessment
  assembly, cross-company cache reuse service and local federal-style portfolio briefing primitives.
- `invest.analysis.event_portfolio`: portfolio exposure aggregation separating direct, verified fund look-through,
  unmapped, qualitative, evidence-based quantified, assumption-based scenario and immediate market-price
  estimates; issuer/NAV denominators, coverage statuses, opposing/concentrated exposures, overlap reconciliation,
  short-interest exclusion from verified long exposure, privacy-safe briefing.
- `invest.analysis.event_pipeline`: 16 production-backed stage functions and compact deterministic analysis
  summary.
- `scripts/dev.py`: `acquire-news` (bounded acquisition + source entitlement probe, cache-only default) and
  `acquire-events` (event ingestion/dedup into shared registry; explicit live mode).
- `invest.dev.stages`: `run-stage` aliases and wrappers for all 16 components returning the common contract.
- `invest.cli`: `invest news TICKER`, `invest events TICKER`, `invest portfolio news|events`,
  `invest portfolio event-thesis-changes`, and `invest portfolio thesis-changes --event-driven`.
- Orchestrator/reporting: deterministic `event_intelligence` summary attached to analysis results and rendered in
  the markdown report with zero additional network/AI calls.

## 4. Isolation and component evidence

`docs/audit/m7_5_4b_component_testing.json` records all 16 components executed with frozen evidence:
16/16 pass, 0 external API calls, 0 AI calls, €0.00 AI cost, all contract fields present
(`stage, ticker, inputs, outputs, validation, source_references, elapsed_seconds, api_calls, ai_calls, ai_eur,
cache_hits, cache_misses`). Details and commands: `docs/audit/m7_5_4b_component_testing.md`.

Key isolation properties verified by tests:

- downstream logic runs from cached/frozen evidence with zero external requests (offline cache misses raise
  `OfflineViolation` explicitly rather than going live);
- one provider failure does not invalidate another provider's successful evidence;
- automatic evidence acquisition respects source rights (metadata/excerpt restrictions, no paywall bypass, no
  commercial redistribution assumed);
- no private portfolio values are sent to AI; portfolio aggregation is deterministic and local with zero AI calls.

## 5. WP1 forecast-challenge reconciliation

Artifact: `docs/audit/m7_5_4b_peer_forecast_reconciliation.md`/`.json` (offline, 0 AI, 0 external calls).
Recorded 7.5.4A.1 benchmark cases were replayed through the corrected function:

| Ticker | Before material challenge | After classification | Material after |
| --- | --- | --- | --- |
| ADBE | True (`challenged`) | `unresolved_disagreement` | False |
| ASML | True (`challenged`) | `historical_peer_divergence` | False |
| NFLX | True (`challenged`) | `historical_peer_divergence` | False |
| DAL | False (`corroborated`) | `historical_peer_consistency` | False |
| RACE / TSM / JPM / O / XOM | False (insufficient) | `insufficient_comparable_evidence` | False |

Frozen standalone forecast hashes are unchanged. Raw peer rows were not retained in the aggregate 7.5.4A.1
artifact, so peer distributions were reconstructed from recorded min/q1/median/q3/max and contributor counts for
classification replay only. The portfolio aggregate artifact stores counts only; benchmark-level recomputation is
asserted directly and the three downgraded benchmark names are part of the portfolio material-challenge
population. New peer-forward/structural/market-share classification tests: 14 in
`tests/analysis/test_m7_5_4b_peer_forecast.py`.

## 6. Live event cases (WP18)

Bounded live public acquisition was run for ASML, DAL, ADBE and NFLX, saved under
`docs/audit/m7_5_4b_live_*_acquisition.json`, then replayed offline. No paid AI call was made (€0 of €0.50 reserved
cap). Full details and excerpts: `docs/audit/m7_5_4b_event_case_studies.md`/`.json` and per-company artifacts.

Provider outcomes across final artifact runs: ASML base 6 requests/5 HTTP successes (GDELT failure isolated);
ASML targeted 6/6; DAL base 6/5 (GDELT failure isolated); DAL targeted 7/7; ADBE 4/4; NFLX 4/4. Final runs:
33 provider requests, 31 HTTP successes; plus 9 bounded primary-excerpt fetches (all operational) and the
entitlement probe (9 sources: 7 operational, 1 missing credentials, 1 rate-limited; see below).

Observed source/coverage facts:

- ASML: Federal Register final rule `2026-25447`
  ("Implementation of Certain Controls on Critical Quantum and Semiconductor Technologies", BIS, published
  2026-12-15) with retrieved official raw text excerpt; SEC 6-K excerpt (filed 2026-10-14); Google News discovery
  leads including export-control headlines. Product-level applicability to ASML remains explicitly
  `unresolved_applicability` because the frozen profile lacks structured products/geography — geography is never
  converted into a legal conclusion.
- DAL: FRED/ALFRED Brent crude oil `DCOILBRENTEU` latest observation `93.05` for 2026-12-22 (vintage 2026-12-26);
  Federal Reserve FOMC statement 2026-12-09 excerpt; SEC 8-K excerpts (2026-10-09 item 2.02; 2026-11-06 item 1.01);
  Google News/Finnhub leads (including noisy unrelated "Dal" results filtered as irrelevant). Airline adverse fuel
  cost vs low-cost producer beneficial hypothesis remains qualitative/unverified capture capability.
- ADBE: SEC 8-K excerpt (filed 2026-12-09, items 2.02/9.01) verified primary; Google News/Finnhub discovery
  headlines about weak 2027 outlook remain leads with verification `unknown`; no quantitative forecast impact
  asserted from discovery-only sources.
- NFLX: SEC 8-K excerpt (filed 2026-10-20, items 2.02/9.01) verified primary; Google News/Finnhub leads remain
  unverified; 10-Q metadata retained as metadata-only (not verified primary content).
- Sector/geopolitical: cross-company relevance separates company mentions from generic sector headlines; ADBE and
  NFLX noisy provider feeds illustrate why the relevance filter rejects most headlines (e.g., ADBE 174/260 and
  NFLX 212/256 irrelevant in the recorded replay); portfolio briefing shows ASML export-control and DAL
  fuel/commodity events with opposing exposures kept unresolved.

## 7. Source entitlements and rights

Credential query parameters (`token`, `api_key`, etc.) are redacted before storage in acquisition provenance and error messages (`redact_url_secrets`/`redact_secrets_in_text`, covered by test). Committed artifacts were verified to contain no configured API keys, tokens or SEC contact email.

`docs/audit/m7_5_4b_source_entitlements.md`/`.json` records the live bounded probe on 2026-12-26:
SEC EDGAR, Federal Register, Federal Reserve, ECB, Google News RSS, Finnhub and FRED operational; GDELT
rate-limited; EIA missing credentials (`EIA_API_KEY` absent). Unsupported/unprobed candidate routes are labelled
honestly. Source catalog tracks rights classes (public domain, metadata/excerpts only, discovery-only, issuer
release, statistical series), access basis, claim-dependent authority, coverage limitations and candidate global
routes (EDINET, OpenDART, BIS, OFAC, EUR-Lex, EU Commission, UK GOV, MOFCOM, METI, World Bank, IMF, OECD, Eurostat,
FAO, USGS, OPEC, IEA, WTO, ReliefWeb, ACLED, Alpha Vantage, FMP, EODHD).

## 8. Portfolio briefing and privacy

Synthetic illustrative portfolio only (no real private holdings): `docs/audit/m7_5_4b_portfolio_event_briefing.md`
and `.json`. It demonstrates:

- gross adverse/beneficial and net exposure reconciliation (evidence-based separately from assumption-based
  scenario; combined net = beneficial − adverse), qualitative and unmapped categories kept distinct;
- verified fund look-through is exposure-only and never added to NAV again; short-interest position excluded from
  NAV/verified long exposure and marked `unmapped`;
- opposing issuer exposures preserved for ASML export-control (ASML/FUND/short adverse vs alternative supplier
  beneficial) and DAL fuel/commodity (airline adverse vs low-cost producer beneficial);
- concentration by event/category/issuer, opposing exposures, coverage (processed/unprocessed/unavailable/
  genuinely unaffected), and investigation priorities;
- private amounts hidden (`nav_amount = null`, total NAV omitted in committed briefing), zero AI calls, no private
  portfolio data transmitted; absence of acquired news explicitly not treated as absence of risk;
- intrinsic-value changes never converted to immediate market-price losses; explicit estimate required.

Limitation: the private real portfolio was not used for committed artifacts; issuer-level event assessments for
all real holdings were not built for this milestone. The production CLI supports the real portfolio locally with
private amounts hidden; committed evidence is synthetic and labelled.

## 9. Mandatory regression / metamorphic scenarios (WP19)

All 35 mandatory scenarios are covered by automated tests (98 tests in 6 new offline modules, all passing):

| # | Scenario | Test evidence |
| --- | --- | --- |
| 1 | Different articles/databases → one canonical event | `test_m7_5_4b_events.RegistryDeduplicationTests.test_exact_duplicate_and_syndication_not_corroboration`, `test_independent_corroboration_requires_distinct_accessible_publisher` |
| 2 | Identical article multiple sources = exact duplicate, not multiple evidence | `...test_exact_duplicate_and_syndication_not_corroboration` |
| 3 | Syndicated reporting not independent corroboration | `...test_exact_duplicate_and_syndication_not_corroboration` |
| 4 | Duplicate snapshot unchanged result, no duplicate event | `test_m7_5_4b_mandatory.test_duplicate_snapshot_sent_twice_is_idempotent` |
| 5 | Material development creates new event version | `test_m7_5_4b_events...test_material_update_amendment_and_timeline_versions` |
| 6 | Correction/amendment/reversal updates lifecycle, preserves prior version | `...test_correction_reversal_and_lifecycle_taxonomy` |
| 7 | Regulatory proposal → finalization version/timeline | `...test_material_update_amendment_and_timeline_versions` |
| 8 | Later-unavailable evidence excluded from as-of reconstruction | `...test_point_in_time_reconstruction_prevents_later_interpretation_leakage` |
| 9 | Later article about earlier event does not contaminate point-in-time | `...test_point_in_time_reconstruction_prevents_later_interpretation_leakage` |
| 10 | Local-language translation preserves original provenance | `test_m7_5_4b_mandatory.test_translation_preserves_original_language_title_and_provenance` |
| 11 | Global discovery source cannot alone verify material quantitative claim | `test_m7_5_4b_event_sources...test_global_discovery_sources_are_not_primary_evidence` |
| 12 | Discovered lead usable only after primary source recorded | `test_m7_5_4b_mandatory.test_discovery_lead_becomes_usable_only_after_primary_source_recorded` |
| 13 | Missing entitlement recorded without invalidating other evidence | `test_m7_5_4b_event_sources...test_entitlement_probe_classifies_statuses_without_invalidating_others`, `test_finnhub_requires_credentials_and_records_entitlement_failure` |
| 14 | Acquisition respects source rights | `test_m7_5_4b_mandatory.test_source_rights_preserved_and_discovery_items_do_not_grant_redistribution_or_storage`, `test_m7_5_4b_event_sources...test_catalog_has_required_families_and_rights` |
| 15 | Provider failure does not invalidate previous evidence | `test_m7_5_4b_mandatory.test_provider_failure_does_not_invalidate_previous_evidence`, `test_m7_5_4b_event_sources...test_gdelt_429_is_rate_limited_and_isolated` |
| 16 | Event relevant to one company, irrelevant to another | `test_m7_5_4b_events...test_cross_company_reuse_with_different_consequences`, `...test_relevance_material_contextual_irrelevant`, `test_m7_5_4b_portfolio...test_opposing_exposures_and_concentration_and_priorities` |
| 17 | No direct/verified look-through exposure → unmapped/contextual, not verified zero | `test_m7_5_4b_portfolio...test_unverified_lookthrough_and_qualitative_are_unresolved_not_quantified`, `test_m7_5_4b_mandatory.test_portfolio_short_interest_and_fund_exposures_never_become_verified_long_company_exposure` |
| 18 | Country exposure ≠ legal applicability | `test_m7_5_4b_events...test_geopolitical_exposure_distinguishes_geography_from_legal_restriction` |
| 19 | Indirect customer/supplier exposure preserved as hypothesis | `...test_geopolitical_exposure_distinguishes_geography_from_legal_restriction` |
| 20 | Event affects companies with opposing consequences | `test_m7_5_4b_portfolio...test_opposing_exposures_and_concentration_and_priorities` |
| 21 | Positive opportunity requires ability to capture; competitor weakness insufficient | `test_m7_5_4b_event_transmission...test_price_decline_and_competitor_weakness_are_not_opportunity_mechanisms` |
| 22 | Falling share price not treated as opportunity | `...test_price_decline_and_competitor_weakness_are_not_opportunity_mechanisms` |
| 23 | Qualitative relationship never becomes numeric | `test_m7_5_4b_event_transmission...test_method_f_qualitative_never_numeric` |
| 24 | AI-generated coefficient without evidence rejected | `...test_ai_generated_coefficient_without_evidence_rejected` |
| 25 | Method-E assumption not promoted to disclosed fact | `...test_method_e_requires_explicit_scenario_assumption_range` |
| 26 | Hedging/contract locks affect only covered exposure | `...test_hedging_and_contract_locks_affect_only_covered_exposure` |
| 27 | Before/after earnings without double counting guidance/commodity cost | `...test_double_counting_guards_guidance_current_actuals_existing_commodity_and_prior_mechanism`, `...test_distinct_mechanisms_on_same_line_are_preserved`, `...test_tax_and_fcff_line_propagation` |
| 28 | Event duration changes cumulative consequences | `...test_duration_and_lag_cumulative_effects` |
| 29 | Multiple duration scenarios transparent when distribution unavailable | `test_m7_5_4b_events...test_comparable_durations_use_empirical_basis_not_invented_probability`, `test_m7_5_4b_event_transmission...test_duration_and_lag_cumulative_effects` |
| 30 | Likelihood/status/duration conditional on evidence gaps | `test_m7_5_4b_events...test_duration_separates_formal_event_from_economic_impact_duration`, `...test_ended_status_and_scenario_paths` |
| 31 | Commodity price effect differentiated adverse consumer / positive low-cost producer | `test_m7_5_4b_mandatory.test_commodity_price_change_has_company_specific_direction_and_magnitudes` |
| 32 | Reporting-currency strengthening reduces translated revenue without full cost offset | `test_m7_5_4b_mandatory.test_reporting_currency_strengthening_reduces_translated_revenue_without_full_cost_offset` |
| 33 | Direct holding and fund look-through exposure without double counting | `test_m7_5_4b_portfolio...test_positions_consolidate_by_issuer_and_lookthrough_never_adds_nav`, `test_m7_5_4b_mandatory.test_portfolio_short_interest_and_fund_exposures_never_become_verified_long_company_exposure` |
| 34 | Short interest and fund exposures not verified company exposure | `test_m7_5_4b_mandatory.test_portfolio_short_interest_and_fund_exposures_never_become_verified_long_company_exposure` |
| 35 | Offline acquisition/stages make zero external/AI calls | `test_m7_5_4b_portfolio...test_all_sixteen_event_stages_are_registered_and_return_contract`, `test_cli_news_events_and_portfolio_events_offline`, `test_m7_5_4b_event_sources...test_offline_http_cache_miss_raises_explicitly` |

Additional metamorphic coverage: duplicate/syndication/repeated reporting, different company/country/product
scope, correction/amendment/reversal/material update, source/sample/peer changes, currency/unit/tax-basis/period
preservation, missing exposure never zero, idempotent duplicate snapshots, overlap reconciliation, nonexistent
evidence rejected, offline/online evidence mismatch handling, provider failure isolation, cache reuse and
selective invalidation.

## 10. Validation results

- Targeted new tests: `scripts/run-tests.sh uv run python -m unittest tests.analysis.test_m7_5_4b_peer_forecast tests.analysis.test_m7_5_4b_event_sources tests.analysis.test_m7_5_4b_events tests.analysis.test_m7_5_4b_event_transmission tests.analysis.test_m7_5_4b_portfolio tests.analysis.test_m7_5_4b_mandatory` → **98 tests OK** (offline, 0 external/AI calls).
- Full offline regression suite: `scripts/run-tests.sh -j 8` → **181 modules OK in 82.5s** (8 workers).
- Ruff check on all new/changed files: **clean**; new production/test modules and artifact builder formatted with `ruff format` (existing large legacy modules retain their pre-existing formatting to keep changes cohesive). Repo-wide scan shows only pre-existing warnings in unrelated files: `news.py`, `valuation/engine.py`, `test_guidance_integration.py`, `test_stages.py`, `test_security_optimization.py`.
- Pylint: new production modules and changed peer modules (`event_sources`, `event_registry`, `event_duration`, `event_transmission`, `event_intelligence`, `event_portfolio`, `event_pipeline`, `peer_comparison`, `peer_intelligence`) and new test modules → **10.00/10** each. Existing large modules (`dev/stages.py`, `cli.py`, `orchestrator.py`, `reporting.py`, `policies.py`, `scripts/dev.py`) retain pre-existing below-10 warnings (baseline 9.7-class), with no new warnings introduced by the new code paths (imports/docstrings/lines fixed).
- Component stages offline: 16/16 pass, 0 API calls, 0 AI calls, €0.00 (`m7_5_4b_component_testing.json`).
- Live acquisition: bounded public HTTP only; AI calls **0**, AI spend **€0.00** of the €0.50 reserve (whole milestone live AI spend €0). Shared HTTP/AI caches preserved; no broker, trading, subscription or private portfolio data changes.

## 11. Honest limitations and open work

1. **Structured profile coverage:** frozen ASML/DAL/ADBE/NFLX evidence lacks structured product/segment/geography
   fields, so product-level legal applicability remains `unresolved_applicability`; relevance uses available
   industry/description/dependency evidence and may surface contextual/noisy headlines as leads (all discovery
   items remain unverified unless an accessible primary source is recorded).
2. **GDELT:** unavailable/rate-limited during the live runs and entitlement probe; all case-study evidence comes
   from successful providers without depending on GDELT. GDELT remains a documented discovery-only route with
   isolated failure handling.
3. **Portfolio briefing:** committed briefing uses a synthetic illustrative portfolio; a real private portfolio
   briefing was not generated for audit artifacts. Production CLI supports local aggregation without exposing
   private amounts or transmitting data to AI.
4. **No paid AI event interpretation:** deterministic extraction/verification/duration/transmission exercised all
   new functionality on live-acquired public evidence; new AI narratives were not necessary for acceptance and
   would add cost without resolving an offline-unresolvable question. Legacy recorded evidence was used where
   present.
5. **WP1 portfolio-wide forecast coverage:** the aggregate portfolio artifact stores counts only; benchmark-level
   recomputation is asserted directly. Exact portfolio-wide recomputation requires retaining per-issuer peer rows
   in future artifacts (recommended improvement, not silently guessed).
6. **Source catalog breadth:** many global official routes (EDINET, OpenDART, EUR-Lex, BIS, OFAC, MOFCOM, METI,
   ReliefWeb, ACLED, etc.) are catalogued with entitlements/rights/limitations and status `not_probed_in_this_run`
   or `unsupported_query` where no automated adapter exists yet; no coverage completeness is claimed.
7. **Discovery-only provider noise:** Finnhub company-news endpoints returned broad market news for some tickers;
   relevance filtering correctly drops most of it, but provider relevance quality remains a limitation and is
   recorded in the case studies.

## 12. Conclusion

Milestone 7.5.4B is complete against the acceptance scope: source routing and rights, canonical event registry,
point-in-time history, source verification, duration/scenario discipline, evidence-graded economic transmission,
beneficiary/thesis analysis, freshness/cache reuse, production CLI/stage integration, portfolio briefing,
corrected forecast-challenge methodology, live bounded evidence cases and complete offline/regression
verification are implemented and recorded. Remaining limitations are disclosed above and do not silently weaken
any acceptance criterion.
