# Milestone 7.3.6 — Blind holdout results (frozen implementation)

- Frozen commit: `63ee39c7c7ad9d6f866e91e384558354d4d2901f`
- Code diff vs main SHA-256: `bb70c8b7deaeb7af9f405340a1b5fb223dbe90e9e5a96f2264327561c1bd0b90`
- Rule: `docs/audit/m7_3_6_holdout_selection.md`
- Cutoff: 2026-12-20
- No code, prompts, thresholds or per-company rules changed after holdout launch.

## Summary

| Ticker | Company | Run status | Analysis status | Base value | Evidence | Segments | Geo available | Guidance | Dependencies affecting val. | AI evidence calls / cost | Report |
|---|---|---|---|---:|---:|---|---|---|---:|---|---|
| UNH | UnitedHealth Group | partial | partial | None | 152 | consolidated | False | 0 | 0 | 10 / €0.128066 | docs/audit/m7_3_6_holdout_unh.md |
| DE | Deere & Company | partial | partial | None | 136 | consolidated | True | 1 | 0 | 10 / €0.115066 | docs/audit/m7_3_6_holdout_de.md |
| TSM | Taiwan Semiconductor | complete | complete | 149.3084106728683 | 48 | consolidated | False | 0 | 1 | 10 / €0.091863 | docs/audit/m7_3_6_holdout_tsm.md |
| VICI | VICI Properties | failed | failed | None | - | - | - | - | - | - / €- | none |

## Original failures (as observed; not repaired after freeze)

### UNH

- Classification misclassifies managed-care health insurer as canonical archetype bank.
- FOUR business segments and revenue are sourced from inline XBRL but SOTP refuses with insufficient_segment_evidence because inline names (Optumhealth/Optuminsight/Optumrx) do not normalize to AI hint names (Optum Health/Optum Insight/Optum Rx); only UnitedHealthcare matched.
- No geography exposure, no guidance, no material news events, driver forecast refused, no quantitative dependency transmits to statements/valuation.

### DE

- Four business segments sourced but SOTP refuses with insufficient_segment_evidence due segment-name matching (Production And Precision Agriculture Segment vs Production & Precision Agriculture; etc.).
- Geography shares (US 53.7%, Europe 14.8%, Latin America 10.7%) sum to 79.2%, leaving ~20.8% undisclosed/omitted without an explicit remainder reconciliation; the selected dimensional group is not reconciled to consolidated revenue.
- Only one guidance commitment acquired (quarterly); driver forecast refuses on guidance_period_quarterly; 3 quantitative dependencies do not transmit.

### TSM

- Canonical archetype resolves to other instead of semiconductor foundry; semiconductor-specific mechanics/templates not engaged.
- No segment revenue map and no geography exposure extracted from the 20-F/6-K evidence set; guidance unavailable; operating drivers 0 (only refused customers KPI); news 0.

### VICI

- Analysis crashed with KeyError: affo_multiple during REIT valuation (no report produced, run_status=failed).

## What succeeded under blind conditions
- UNH, DE and TSM produced complete 25-section reports without crashes and with explicit refusals/limitations for absent data.
- Inline-XBRL sourced business-segment revenue for UNH and DE, including correct amounts (e.g. UNH UnitedHealthcare 342,730m; DE Production & Precision Agriculture 16,101m) even though SOTP naming reconciliation failed.
- TSM (foreign private issuer) produced a bounded USD valuation with verified ADS ratio 5.0 and honest missing-data treatment; TSM transmitted one quantitative dependency to valuation; DE transmitted zero.
- UNH, DE and TSM reported explicit research-loop remaining questions/stopping reasons without fabricating missing guidance/memberships/news; VICI produced no report.

## Failure themes for future work (not applied during this frozen evaluation)
1. Segment/consolidation name normalization must ignore spacing, ampersands, and "Segment" suffixes and use compact alphanumeric keys; SOTP failed on UNH/DE solely because of this.
2. Insurer archetype rules must distinguish managed-care health insurance from banks/insurers; TSM needs an explicit semiconductor-foundry archetype mapping.
3. Geography dimensional group selection needs complete-member/reconciliation validation; DE showed 79.2% coverage without an explicit remainder.
4. REIT valuation must handle a missing AFfO multiple without crashing (VICI KeyError affo_multiple).
5. Foreign private issuer statement/KPI/guidance extraction needs broader 20-F/6-K coverage and fiscal-quarter mapping.

