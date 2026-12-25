# Milestone 7.5.2B — Correctness pass (absence evidence, cutoff, production integration)

Date: 2026-12-28. Scope: narrowly scoped correctness corrections on `main` at `e9f7e4f`; frozen documents/component runners only, no live company analyses, no agents, live AI spend **€0.00**. Machine-readable results: `docs/audit/m7_5_2b_correctness_pass.json`; private issuer matrix: gitignored `.cache/audit/m7_5_2b_correctness_issuers.json`.

## 1. Absence of evidence versus verified financial zero

`extract_filing_claim_text_evidence` no longer converts a failed keyword match into `economically_inapplicable` with `value_m=0.0`. It now distinguishes:

- **Explicitly disclosed zero** (`explicitly_zero`, numeric 0): explicit “no … issued/outstanding”/zero disclosure wording (including alternative wording such as “no non-controlling shareholders”).
- **Independently corroborated absence** (`independently_corroborated_absence`, `value_m=None`): complete audited primary statements (balance sheet, income statement, cash flow markers), complete balance-sheet equity composition for preferred stock, no claim term anywhere in the document, and (during recovery) complete package statements and no corresponding claim tags. This is a corroborated absence, **not** a verified numeric zero.
- **Economically inapplicable** only where affirmative evidence applies (e.g., already-included elsewhere, explicit no-obligation disclosure).
- **Evidence-backed immateriality** (`evidence_bounded_immaterial`, qualitative “not material”).
- **No disclosure detected** (`no_disclosure_detected`, unresolved): claim terminology is present (including alternative variants: NCI, non-controlling shareholders/stockholders/ownership, minority shareholders, outside stockholders, redeemable NCI, or preferred/preference shares outside the selected equity section) without extractable zero/value/reconciliation.
- **Incomplete document extraction** (`incomplete_document_extraction`, unresolved): primary-statement/equity-section structure is incomplete, so absence cannot establish zero or inapplicability.
- **Unresolved material uncertainty**: retained when conflicting/missing evidence cannot be bounded.

### Quantification of absence-based treatment before correction

Before this pass, **13 minority-interest claims (40.62% of research-eligible NAV)** and **8 preferred-equity claims (22.77% NAV)** were resolved solely through keyword absence (classified as `economically_inapplicable` with `value_m=0.0`).

After correction:
- Minority: **28/44 resolved (73.09% NAV)** — 16 directly verified, 1 independently derived, 1 explicit zero, **10 independently corroborated absence (32.92% NAV)**; **5 uncorroborated/no-disclosure (10.34% NAV)** and 11 missing/unresolved (11.10% NAV).
- Preferred: **29/44 resolved (66.55% NAV)** — 26 explicit zero, 2 directly verified, **1 independently corroborated absence (0.58% NAV)**; **10 no-disclosure (23.21% NAV)** plus 1 incomplete-document (2.36% NAV) and 4 missing/unresolved (2.42% NAV). Uncorroborated absence/incomplete total 11 issuers / 25.57% NAV.

New tests cover incomplete documents, alternative minority terminology, preferred stock disclosed outside the selected equity window, complete-document corroborated absence, and explicit zero preservation (`tests/analysis/test_m7_5_2b_correctness.py`).

## 2. Hardcoded point-in-time fallback removed

`recover_frozen_financial_evidence` no longer defaults to `2026-12-25`.

- Analytical cutoff is taken from an explicit supplied `as_of`, else the document/package `as_of`, else an explicitly supplied `current_run_timestamp` for current-mode execution.
- Missing cutoff returns `status=missing_analytical_cutoff`, `executed=false`; malformed cutoff returns `status=malformed_analytical_cutoff`; no observations are merged and unresolved status is retained.
- Historical cutoffs are passed unchanged to SEC extraction; regression tests verify a 2024-06-30 cutoff is used rather than 2026, and that current mode requires an explicit timestamp.

## 3. Production integration verification

`prepare_financial_package_evidence` in `invest.analysis.financial_reconciliation` is the shared production preparation path: cached-public-fact/filing-text recovery + A–E reconciliation + capital-claim assessment/materiality/equity bridge + statement completeness. It is now used by:

- ordinary `invest analyze` after `acquire_financial_package` (newly acquired packages receive the same recovery/reconciliation/claims/completeness);
- the lightweight `acquire-financials` wrapper;
- cached research loading/revalidation in portfolio service (previously portfolio-specific recovery logic replaced by shared preparation).

Production integration tests use recorded documents: a stripped MSFT package is recovered through the shared preparation (liabilities restored, grade A, claims/statement reconciliation present, absence-based preferred not treated as verified zero), and offline `acquire_financials('ASML')` returns shared `capital_claims`, statement reconciliation and completeness.

## 4. Before / after results

| Metric | Before correction (7.5.2B) | After correctness pass |
|---|---:|---:|
| Independent reconciliation capability (grade A/B/C, no balance-sheet material diff) | 37/47 (81.11% NAV; 37 grade A) | **36/47 (79.35% NAV; 37 grade A)** — UNH parent-equity+NCI discrepancy now reported without plug |
| Minority-interest resolved | 31 issuers (80.79% NAV) | **28 issuers (73.09% NAV)** — 10 corroborated absence, 5 no-disclosure, 11 missing |
| Preferred-equity resolved | 36 issuers (88.73% NAV) | **29 issuers (66.55% NAV)** — 1 corroborated absence, 10 no-disclosure, 1 incomplete, 4 missing |
| Conventional FCFF readiness | 14/38 applicable (62.94% applicable NAV) | **9/38 applicable (36.68% applicable NAV; 32.34% research NAV)** |
| Common-equity bridge readiness | 14/47 (55.50% NAV) | **9/47 (32.34% NAV)** |
| Publishable valuations | 10 (46.26% NAV) | **7 (30.43% NAV): GOOG, NVDA, NFLX, AMZN, AVGO, ADBE, MU** |
| Expected-return available | 10 | **7** |
| Allocation eligible | 0 | **0** |

**Valuations withheld because previous eligibility relied on unsupported absence-based inference:** **ASML, MSFT, META** — preferred-equity claims were previously resolved solely by absence of terminology in the selected window; now `no_disclosure_detected` (preferred/preference terms appear elsewhere in the report), peer zero defaults removed, claim bound unbounded → point-estimate publication withheld. **AMZN and AVGO** retain publication with an explicitly bounded **positive peer-ratio** minority-interest bound (previously they used absence-based minority inapplicability); their conventional FCFF readiness honestly drops to false because the minority claim is unresolved. GOOG, NVDA, NFLX, ADBE, MU remain publishable with corroborated absence/explicit-zero/verified claim evidence. No valuation was preserved through unsupported absence inference or blanket-revoked.

Honest coverage reductions are retained: independent reconciliation 81.11% → 79.35% (UNH equity/NCI inconsistency exposed), minority resolved 80.79% → 73.09%, preferred resolved 88.73% → 66.55%, FCFF ready 62.94% → 36.68% of applicable NAV, publishable 10 → 7.

## 5. Verification

- New correctness tests: 12 pass (absence/incomplete/alternative terminology/outside-window, missing/malformed/historical/current cutoff, production integration via shared preparation and offline acquisition).
- Mandatory 24 reconciliation/claim tests, inline translation, existing stage contracts and docs consistency tests: 67 targeted tests pass.
- Full offline regression suite and ruff/pylint results reported in the final summary.
