# Milestone 7.5 WP13 — Progressive coverage baseline and controlled experiment

Offline, zero-cost baseline against the authoritative stored portfolio snapshot and recorded
research inventory. No broker authentication, no new provider fetches and no AI calls were used.
All figures are aggregate counts/NAV shares or share counts.

## Frozen experiment inputs

- Portfolio: authoritative stored broker snapshot (IBKR + eToro + manual), base currency EUR;
  no orders, no broker mutation.
- Analytical as-of: 2026-12-25; market/FX data from the existing recorded cache.
- Configuration: default integrated portfolio analysis, offline mode, `equity_decline_20` stress
  scenario included.
- Initial compatible research inventory: 24 cached company documents matched point-in-time
  (8 full research analyses + 16 statements-only documents); 31 company-research-eligible issuers
  have no current compatible company research.

## Baseline before Phase A–C corrections (aggregate)

| Dimension | Baseline |
|---|---|
| Total assessed issuers/instruments | 67 |
| Company-research-eligible NAV | 62.02% of total NAV (55 operating companies) |
| Non-operating instruments (funds/ETFs/gold/crypto/cash) | 32.23% of total NAV (12 instruments; misclassified as missing research) |
| Investable / operating-company / security-optimization denominators | all 71.95% (coincidental; misclassified base) |
| Integrating eToro cash currency | missing, silently treated as EUR (≈1.52% NAV) |
| Company-specific expected returns | 8 issuers / 13.91% NAV despite 0 publishable valuations |
| Publishable valuations | 0 |
| Financial statement availability | 8 issuers (full research documents only) |
| Peer availability known | 0 known for company-research-eligible issuers |
| Risk/decision audit (per-security weights, risk contributions, covariance coverage) | not serialized |
| Paid AI spend | €0 (0 calls) |

## Incremental recovery executed at zero cost

1. **Existing cache inventory reused** (Stage 0/1): no new acquisition; point-in-time matching and
   compatibility diagnostics already identified 24 compatible documents.
2. **Statements-only evidence recovered** from 16 cached `financial_package` documents into the
   security assessment: financial statement availability increased from 8 to 24 issuers
   (27.92% total NAV; 44.98% of company-research-eligible NAV), with multi-period history, core
   metric presence and claim-status buckets surfaced; no valuation or expected return fabricated.
3. **Peer financial comparisons surfaced** for the 8 full cached analyses (14.37% NAV), keeping
   relative-valuation adequacy separate; 16 statements-only issuers honestly reported unavailable
   and 31 missing-research issuers honestly unknown.
4. **Bounded optional-claim correction** (WP5) makes the 8 conditional full analyses publishable
   with disclosure/manual-review flag upon revalidation; their legacy cached records remain
   diagnostic-only until re-analysed (WP1 affirmative publication gate).
5. **Accounting and denominator corrections** (WP2) and **risk/decision auditability** (WP3)
   established a reconciled, non-overlapping baseline for subsequent incremental research.

## Resulting baseline (post Phase A–C)

| Dimension | Result |
|---|---|
| Total accounting NAV | 100.00% |
| Accessible NAV | 100.00% |
| Investable securities NAV | 94.31% |
| Deployable cash | 5.69% |
| Operating-company equity NAV | 62.08% |
| Company-research-eligible NAV | 62.08% |
| Asset-class-analysis-eligible NAV | 32.23% |
| Security-optimization universe | 62.08% |
| Valuation-driven allocation universe | 0.00% |
| Restricted and unresolved capital | 0.00% |
| Company-specific expected returns | 0 issuers / 0.00% NAV (8 diagnostic-only) |
| Publishable valuations | 0 (legacy cache; eligibility correction ready for revalidation) |
| Financial statement availability | 24 of 67 instruments (available); 8 of 55 eligible full research; 16 statements-only partial |
| Peer availability | 8 available / 16 unavailable / 31 unknown (company-research-eligible) |
| Management evidence | 8 available (~14.37% NAV) |
| Dependency coverage | 8 available (~14.37% NAV) |
| Risk weight decomposition & contribution reconciliation | pass (1.00 weight; contributions = volatility) |
| Paid AI spend | €0 (0 calls) |

## Prioritized incremental queue (next stages)

| Priority | Task cohort | Economic weight / evidence | Proposed stage | Cost |
|---|---|---|---|---|
| P0 | 31 company-research-eligible issuers with no current compatible research | 34.16% NAV; identity resolved; no company analysis | Stage 2 deterministic primary-filing/cached-evidence acquisition, then targeted research; never blind deep analyses of all 55 | Deterministic first |
| P1 | 16 statements-only issuers with cached financial statements | 13.55% NAV; financial history already cached | Deterministic financial/management/guidance extraction and targeted completion before full research | Low |
| P2 | 7 unresolved-claims issuers | 11.53% NAV; bounded optional claims where present | Revalidate cached full documents against WP5 bounded-claim correction; acquire only missing material claims | Low |
| P3 | 1 unavailable-external-provider issuer | 2.84% NAV | Retry only its missing provider stage within budget cap | Low |
| P4 | Valuation-eligible follow-up | 0% currently allocation-eligible; 8 conditional candidates | After revalidation and manual review, consider one-company trial | Budgeted |

## Budget and stopping decision

- Budget cap: €5.00; spent: **€0.00**; AI calls: 0; provider calls: 0 (offline).
- No live acquisition or AI call was made because the implemented Phase A–C corrections are fully
  validated from recorded evidence and no offline question required live inference to answer.
- The unused budget is deliberately not spent merely because it is available. The next bounded
  experiment should start with Stage 2 deterministic cached-filing acquisition for the highest-NAV
  missing-research issuer, then re-evaluate before any AI-assisted interpretation or full analysis.
- Explicit stopping reason for this phase: `offline_evidence_sufficient_for_implemented_corrections;
  live_acquisition_deferred_to_next_experiment`.

## Limitations
- No new issuer research was acquired; the 31 missing-research issuers and 16 statements-only
  partials remain the dominant gap.
- Live provider/AI quality improvements (WP8/WP9/WP11/WP12) are not claimed; their evaluation
  requires recorded or budgeted live evidence.
