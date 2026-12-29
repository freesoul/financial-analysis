# Portfolio research completion: diagnosis and repair plan

**Decision:** Fix what qualifies as completed research before increasing the €3 cap. The run finished its queue; it did not exhaust its budget. The biggest opportunity is to finish the 24 companies for which the system reused financial statements as if they were completed research. Verify issuer identity before spending anything on them.

**Scope:** Investigation and proposed work only. Source inspected at `8efefe4`. No live rerun, paid calls, cache changes or implementation.

## Evidence from the 29 December 2026 run

```sh
uv run invest portfolio analyze --latest --refresh-missing   --research-depth standard --budget 3 --format markdown   --report .cache/reports/portfolio/analysis.md
```

The requested HTML, its Markdown sibling and `.cache/rebuild/portfolio/portfolio-analyze.json` match at `2026-12-29T10:16:00.080702Z`. The JSON contains failure reasons and decision evidence omitted from the rendered tables. The counts below join `integrated.research.plan.issuers`, `execution.issuers` (under the same research block), `security_assessments` and `research.per_issuer_coverage` by issuer, checked against all 44 linked reports in `.cache/reports/research/portfolio_companies/` and their cache sources. These paths are mutable local evidence, not proposed test dependencies.

**61 assessed groups ≠ 61 companies to value.** The plan excludes 14 groups, including funds, cash, crypto and restricted exposure. Of 47 eligible issuers, 44 were cache hits, three acquisition attempts failed, **zero were newly researched** and zero were deferred for budget. Section 7 counts only three of the 44 as fully available research and 41 as partial.

| Actual outcome | Issuers | Share of research-eligible NAV | Published point values |
|---|---:|---:|---:|
| Cached statements only, no valuation | 24 | 37.62% | 0 |
| Cached quick research | 7 | 33.12% | 7 |
| Cached standard research, published | 4 | 8.72% | 4 |
| Cached standard research, withheld or refused | 9 | 14.93% | 0 |
| No analysis acquired | 3 | 5.62% | 0 |
| **Total** | **47** | **100% before rounding** | **11** |

This accounts for all **36 missing company valuations**: 24 never calculated, nine withheld/refused and three absent. The 11 published values cover **41.84% of eligible NAV, or 25.58% of total NAV**. Section 13 shows eight conditional and three verified company-specific returns. None cleared the separate allocation gate. A published value, a fully researched company and a security eligible for purchase are different outcomes.

## A. Did research stop too early?

**Yes at selection, not because of a crash or a depleted budget.** The CLI describes `--refresh-missing` as refreshing missing, stale or incompatible caches. `portfolio/integrated.py:1068–1082` selects only rows not marked `available_current`. `portfolio/research_orchestration.py:620–679` treats compatible records up to 90 days old as current. Explicit `standard` applies to new work; it does not upgrade a current `quick` or statements-only record. A material-gap branch exists for auto mode, not this invocation. Source paths here and below are relative to `src/invest/`.

- **ASML, priority 2:** the plan lists seven missing stages, including valuation, peers and red flags, but sets `needs_refresh=False`, depth `cached` and cost zero. All 24 statements-only cases have valuation in `missing_stages` and the same no-refresh decision. Their sources under `.cache/invest/analyze/*/analysis.json` explicitly say `mode=statements_only`; all lack a valuation and company quote. The seven quick analyses also stayed quick. Repeating the command with more money and unchanged inputs would not select them.
- **No second pass:** `execute_research_plan` runs one acquisition per selected issuer. It counts only deferred rows as `remaining_priorities` (`:1224–1230`), hence zero remaining despite three failures. It does not revisit the subsequent publication or allocation blockers.
- **€0.400671 is not a bill.** The plan estimated 39 AI calls and 78 provider requests. Execution booked three standard estimates of €0.133557 each, even though all three failed at ticker resolution. The arithmetic remainder is €2.599329, not verified account credit. Advisory review reports €0 spent. Neither local usage ledger under `.cache/invest/ai/` has a 29 December entry. This is consistent with no paid research, not proof of provider billing; the report lacks run-scoped actual research usage.
- **Latent budget bottleneck:** both planning and execution stop admitting paid jobs after the first estimate that won't fit, even if later jobs are cheaper. Estimates charge failures and assume a 50% reuse discount for any cached analysis, even when force-refresh bypasses it. The shared AI client separately reserves and settles calls. These controls can disagree; **they did not defer anyone here**. At the undiscounted estimate, 24 standard jobs alone would cost about €3.21. Do not promise full coverage for €3 or force spending to the cap.

## B. What data was actually missing?

1. **Three acquisition failures, not demonstrated absence of filings.** `research.acquisition_diagnostics.failures` says Rheinmetall AG had no SEC-usable ticker; LDO and RMS were absent from the SEC ticker registry. `redflags/portfolio_service.py::_acquire_one` passes a ticker to `analysis/orchestrator.py::analyze_ticker`, which begins with `dependencies/cold_start.py::resolve_unseen_company`. The integrated path supplies no international resolver. The alternative resolver branch alone would return statements, not a finished valuation.
2. **There are alternative sources, not guaranteed coverage.** `analysis/financial_acquisition.py` supports issuer reports and ESEF. Its directory fallback can retrieve facts yet leave normalized actuals empty (`:678–706`). A separate 26 December Rheinmetall capture in `.cache/rebuild/portfolio/m7_5_5/acquisition/financials/rheinmetall.json` found no annual ESEF filing and requested a direct report. That is evidence of a source limitation on that route, not a failure of ESEF in this run.
3. **Statements are not the only constraint.** The funnel reports 42 available and two partial statement sets (HRS and MC). ASML's linked report shows interim revenue and operating income while its headline actuals are blank. A broker mark exists, but is not automatically a comparable company quote. Do not infer the filing was missing from an empty report field.
4. **Nine standard cases need different evidence.** The linked reports show six diagnostic calculations and three refusals without a numeric result. Blockers overlap:

   | Examples | Evidence needed before reconsideration |
   |---|---|
   | MELI, DG, RACE, TSM, AEM | Establish or bound minority interests, leases, preferred stock or investments as applicable. RACE also needs reconciliation; TSM and AEM have economic validation failures. |
   | VICI, O; UNH | Support REIT `affo_multiple` and `noi_cap_rate`; support insurer `normalized_roe` and `growth`. Claims and other gates may still apply. |
   | NOV | Verify the issuer first. The linked analysis rejects extreme implied incremental ROIC; more narrative cannot validate the forecast. |

5. **Risk history is a separate input.** Historical coverage is 0/61 and stress testing reports no market data supplied. The command omitted `--market-data`. A local `.cache/reports/market_data.json` exists dated 23 December; check freshness, instrument mappings, FX and overlap before explicit use. This is not a cure for missing intrinsic valuations.

## C. Where logic or reporting misleads

- **Possible wrong-company research is more serious than a blank.** The SBF/EUR MC holding links to Moelis & Co; IBIS/EUR NOV links to NOV Inc. The earlier market-data file maps the same listings to `MC.PA` and `NOV.DE`. These are conflicts to verify, not proof of the correct replacement. Both cache hits used a CIK, so audit how that CIK was assigned. `_issuer_stub_from_plan_row` drops exchange; `_acquire_one` can refresh on the broker symbol instead of a verified research ticker (e.g. UT8 versus UBER). Do not bulk-refresh on raw symbols.
- **Presence is not sufficiency.** `_stage_presence` counts nonempty containers: metadata counts as market data, and all nine withheld cases count as having a valuation. Conversely, `coverage.py` scans nested prose and orders keyword matches. The 24 statements-only rows are labelled `insufficient_management_evidence`; eight published names are labelled `unsupported_specialized_methodology`. Generic limitations contain the matching language. These labels do not identify the next effective action.
- **The allocation refusal is defensible.** Every published issuer has explicit allocation eligibility `False`. Nine have unresolved adversarial challenges; the other two (KO and MCD) require red-flag review. Some also lack peers, reconciliation or sufficient evidence. `optimizer.py::_expected_returns` preserves observations but substitutes the generic baseline for allocation. `counterfactuals.py::_company_specific_fraction` tests portfolio **weight** by return source against 50%, not the number of published names or their contribution to returns. The resulting 0% does not mean no company returns exist. Do not lower this threshold to improve the report.
- **Presentation obscures the distinction.** The header says `complete` and `Authoritative eligible: True` despite partial acquisition and a withheld recommendation. Section 12 shows `Publishable: n/a` on all 61 rows: `integrated.py::_valuation_summary` reads a bounded-return field instead of `publication_evidence.publishable`. Statements-only cases show `Withheld: False` and zero missing items; the stock template renders `None`/`unknown`. These are not successful valuations.

## Proposed implementation order

### 1. Establish trustworthy identity and a measurable baseline (P0)

- Preserve a private, frozen input snapshot, selected cache fingerprints and the above counts. Use small anonymized cases for tests. Keep broker listing, exchange, currency, share class, verified issuer identifiers and canonical research ticker separate through planning, lookup, acquisition and linking. Reuse existing issuer resolution and financial identity services. Reject conflicting identities before cache reuse or paid work; show what confirmation is needed.
- Derive one issuer outcome from existing acquisition diagnostics, stage evidence, `publication_evidence`, `decision_dimensions`, `blocker_explanations` and `minimum_additional_evidence`. Prefer structured reasons over text; retain secondary blockers. Separate excluded, failed, statements-only, incomplete, refused, diagnostic, published and allocation-eligible states. Report run completion separately from research and recommendation readiness.
- **Acceptance:** reconcile all 61 groups and the 47-company breakdown before changing selection. MC/NOV conflicts cannot silently pass; a verified UT8 refresh targets UBER once across listings. ASML shows statements and missing stages, not zero missing inputs. JSON, HTML, Markdown and linked reports agree on state, price basis, currency, valuation basis and reasons.

### 2. Make `--refresh-missing` finish useful work under the cap (P0)

- Extend `build_research_plan` and the CLI help so this flag means **missing required outcomes at the requested depth**, not just missing files. Keep ordinary cache reuse, explicit full refresh, offline, plan-only and cache-only controls distinct. Surface all 24 partials, seven depth gaps, nine refusals and three failures for triage without automatically purchasing 43 reruns. Avoid duplicating an issuer's actions across categories.
- Start with free identity checks, cached statement normalization, valid quote lookup, deterministic revaluation and revalidation. For verified issuers rank remaining actions by affected eligible NAV, likelihood of removing a specific blocker and incremental cost. Pilot ASML, UT8/UBER and VX1/VRTX. Use the existing analysis pipeline for missing stages; preserve good inputs, older usable evidence and provenance on failure. Prefer the best valid, as-of-compatible result on the next run rather than blindly preferring exported files (`_entry_sort_key`).
- Use estimates to rank, not as actual debits. Reconcile run-scoped client reservations, settled cost, cache hits, failed calls and remaining global/research caps. Retain the hard pre-call limit; reserve conservatively for unknown charges. Skip unaffordable tasks and try cheaper ones. Reassess after each batch; allow one targeted follow-up per blocker only with new evidence or a different viable route. Bound transient retries; stop paid work on authentication failure. Stop when complete, nothing useful fits, or only unsupported/manual cases remain. Record each stop reason and unattempted priority.
- **Acceptance:** scripted €3 run selects material partials despite current caches. A pre-AI registry miss uses no AI budget; a charged failure still counts. An expensive item cannot starve cheaper work. No overspend, repeated identical failure, loss of a valid previous result or new charge on an unchanged successful replay.

### 3. Address data and valuation blockers selectively (P1)

- Route verified non-SEC listings through `resolve_financial_identity` and `acquire_financials`. Try permitted issuer reports and ESEF, enforce the filing cutoff on every route, normalize periods, units and currency, then check valuation readiness. Connect validated inputs to downstream analysis rather than returning a statements-only success. If blocked, identify the exact missing source, unsupported format, entitlement or manual input. Never retry a permanent registry miss unchanged.
- Reuse claim revalidation and `analysis/orchestrator.py::_acquire_specialized_inputs`. Seek filing notes and reconciliations first; source specialist assumptions from dated, defensible evidence or request review. Recompute affected models and test forecast economics. For published names address specific challenges with cited evidence; retain genuine manual-review requirements. Never assume unknown claims are zero, invent multiples, promote diagnostics or relax gates.
- **Acceptance:** demonstrate a valid statements-to-valuation transition on recorded evidence and a safe refusal without it. Exercise Rheinmetall/LDO/RMS, MELI, VICI/O, UNH, a verified economic-validation case, GOOG and KO. Distinguish evidence actually recovered from an improved explanation. Test market-history ingestion separately.

### 4. Prove the result before rollout (P1)

Extend `tests/portfolio/test_m7_4_research_orchestration.py` and `test_m7_4_integrated.py` with the above cases. Run focused tests offline through `scripts/run-tests.sh`, then replay frozen stages with recorded responses and run the locked regression suite at the implementation boundary. Never clear shared caches. Only if offline evidence cannot settle a provider or model question, use a separately authorized, capped live pilot in a scoped cache and record it once.

Compare identical holdings and cutoff against **11/47 published, 41.84% eligible NAV, 0 allocation-eligible**, reporting any identity corrections separately. Measure new valid valuations and NAV, depth upgrades, allocation blockers resolved, remaining reasons, actual euros and repeat-run cost. Show per-issuer changes and failures, not just cache hits. Require demonstrable coverage gains where evidence supports them and explicit reasons everywhere else. A justified refusal is a valid outcome; a forced trade or spending the full €3 is not a success criterion.
