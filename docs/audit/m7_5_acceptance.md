# Milestone 7.5 — Acceptance summary

Offline acceptance of Phases A–D against the authoritative stored portfolio snapshot and recorded
research cache. No broker authentication, no orders/broker mutation and no paid AI calls.

## Phases committed independently (main)

1. **Phase A — Integration correctness, denominators and auditability** (`3a79a9b`)
   - WP1: affirmative publication eligibility; legacy missing fields never publishable; diagnostic
     expected returns labelled separately; 8 leaked company-specific returns → 0 sequential
     authoritative; publishable 0/company-specific 0 consistent; allocation eligibility gate.
   - WP2: reconciled eleven-denominator NAV decomposition with explicit checks; fixed investable
     base classification (operating companies vs funds/gold/crypto); non-research assets excluded
     from missing-company-research gaps; eToro cash currency emitted and recovered from broker
     metadata; unrecoverable currency given explicit conditional treatment (never silently EUR).
   - WP3: `risk_decision_audit` per-security weights/risk contributions/covariance coverage/
     optimizer-vs-implementable gaps/expected-return provenance; weights and contribution
     reconciliations pass.
2. **Phase B — Research bottleneck and valuation refusal analysis** (`d95d12b`)
   - WP4: private issuer-level bottleneck matrix + sanitized aggregate report
     (`m7_5_research_bottleneck.md`) with root-cause cohorts, coverage contribution and priority.
   - WP5: refusal funnel (`m7_5_valuation_refusal_analysis.md`); 8/8 conditional full analyses had
     fully bounded immaterial optional claims (max bound 2.03% equity, no unbounded items, no
     refusal) → generic bounded-immaterial-claims publication correction implemented with
     regression tests; material/unbounded/legacy cases remain blocked; allocation/manual-review
     safeguard preserved.
3. **Phase C — Research evidence recovery and comparative intelligence** (`d41e880`)
   - WP7: statements-only cached `financial_package` evidence recovered into financial-performance
     assessment (availability 8 → 24 issuers; 27.92% NAV), missing metrics/claims preserved,
     no fabricated valuation/expected return.
   - WP10: peer financial comparison surfaced from recorded peer baskets (8 available; relative
     valuation adequacy kept separate and not lowered).
   - WP6/WP8/WP9/WP11/WP12 investigated and documented; no unsupported live/AI or fabricated
     coefficients; remaining gaps explicit.
4. **Phase D — Coverage baseline and controlled experiment**
   - WP13: zero-cost incremental baseline/recovery (`m7_5_coverage_baseline.md`); prioritized queue;
     €0 spent / 0 AI calls; unused budget not spent without an unresolved acceptance question.

## Verification evidence

- Targeted: `PYTHONPATH=src python -m unittest tests.portfolio.test_m7_5_integration` — 14 tests OK.
- Related eligibility/valuation regression tests — 81+ tests OK.
- Full regression: `PYTHONPATH=src scripts/run-tests.sh -j 8` — **154 modules OK**.
- Ruff check on changed files — clean.
- Offline integrated rebuild (`as_of=2026-12-25`, frozen snapshot + recorded cache): denominators
  reconcile; risk contributions reconcile to volatility; weight decomposition 1.00; financial
  statement coverage 24; peer coverage explicit; publishable valuations 0; company-specific
  expected returns 0; diagnostic-only 8.

## Acceptance criteria checklist

- [x] Valuation publication requires affirmative positive eligibility; legacy missing fields are
      never publishable; diagnostic research calculations are preserved but isolated.
- [x] Economically different NAV denominators are documented, distinct and reconciled; non-research
      assets are not counted as missing company research.
- [x] Missing cash currency is recovered from permitted broker evidence or carries explicit
      conditional accounting treatment; never silently assumed base currency.
- [x] Per-security weights, risk contributions, covariance coverage, optimizer-vs-implementable
      targets and expected-return provenance are machine-readable and reconciled.
- [x] Bottleneck and valuation-refusal analyses are evidence-based, offline, issuer-level private
      data kept out of committed aggregate reports.
- [x] Bounded immaterial optional-claim correction is generic, tested and preserves material/
      unbounded safeguards and manual review.
- [x] Statements-only cached evidence and peer comparisons are recovered/surfaced without
      fabricating valuation, forecast or coverage claims.
- [x] Controlled baseline reuses recorded evidence, avoids duplicate paid work, documents priority
      and leaves unused budget unspent.

## Residual limitations (explicit, not hidden)

- 31 of 55 company-research-eligible issuers still lack current compatible research (34.16% NAV);
  16 statements-only issuers lack full research/valuation (13.55% NAV); 7 unresolved-claims and 1
  provider-unavailable issuer remain.
- No live acquisition/AI acceptance run was performed in this milestone (€0 of €5 budget used);
  WP8 driver-forecast attribution, WP9 guidance precision sample, WP11 material-development
  coverage and WP12 transmission examples require recorded or budgeted live evidence.
- Legacy cached analyses remain diagnostic-only until revalidated against the new eligibility
  rules; no historical cache was rewritten.
- Issuer identity duplication across broker listings remains visible but unmerged.
