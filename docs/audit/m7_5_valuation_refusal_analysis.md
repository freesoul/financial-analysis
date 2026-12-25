# Milestone 7.5 WP5 — Valuation refusal funnel and eligibility investigation

Offline analysis of the recorded research cache and the canonical integrated report. Zero publishable valuations in the current book; zero live/AI calls. Aggregate counts only.

## Refusal funnel (company-research-eligible issuers)

- Company-research-eligible issuers: 55.
- Compatible cached company documents: 24 (8 full research documents, 16 statements-only documents).
- No current company research (valuation not attempted; acquisition blocker, not a valuation refusal): 31.
- Full research documents with a valuation calculation: 8.
- Full research documents with an affirmative publishable-publication field: 0.
- Full research documents conditional on unresolved claims: 8 of 8.
- Unbounded-claim refusals: 0; material bounded-claim refusals: 0; point-estimate refusals: 0.
- Documents whose unresolved optional claims are fully bounded and immaterial (materiality threshold: bound < 15% of base equity): 8 of 8; maximum bounded claim bound/equity: 2.03%.
- Statements-only documents carrying financial-package history: 16 of 16.
- Canonical report outcomes: publishable valuations 0; diagnostic-only expected returns 8; company-specific expected returns 0 (0.00% of NAV).

## Refusal conditions and classification

| Condition | Evidence (count / share of full cached documents) | Classification | Resolution path |
|---|---|---|---|
| Conditional claim bridge (optional unresolved claims) | 8/8 | Overly broad application of a valid rule in the previous gate | Bounded immaterial optional claims are now publishable with disclosure and manual-review flag (generic correction implemented, WP5); material/unbounded claims still block |
| Unbounded senior/required claims | 0/8 | Economically necessary safeguard | Unchanged: refusal remains |
| Material bounded claim uncertainty (bound >= 15% equity) | 0/8 | Economically necessary | Remains conditional/unpublishable |
| Missing legacy publication fields | 8/8 full documents lack `eligibility.point_estimate_publishable`/publication block | Software/data compatibility gate (WP1) | Requires revalidation against current eligibility; legacy missing field never implies publishability |
| Statements-only analysis (no valuation attempted) | 16/24 cached documents | Missing research/valuation acquisition, not an eligibility refusal | Full research pass scheduled; financial statements are already cached and recoverable |
| No current company research | 31/55 eligible issuers | Acquisition backlog | Phase C bounded acquisition |
| Inadequate peer sample / adversarial high challenges / model uncertainty / data quality | Allocation-reliability flags on full documents; not unanimous | Correctly separated from publication; economically necessary for authoritative allocation | Publication can proceed when research/valuation valid; allocation remains gated and manual review required |
| Missing analyst targets/consensus | Not required by publication or allocation eligibility | Irrelevant to the selected independent-DCF methodology | No change; external consensus remains context only |

Unresolved optional-claim frequencies in the full cached documents: `lease_claim`: 4, `minority_interest`: 7, `preferred_stock`: 3, `short_term_investments`: 1.

## Eligibility layers and duplication findings

- The conditional claim bridge was applied in four layers (valuation status, eligibility conditional flag, publication gate, portfolio expected-return gate). The WP1 affirmative publication gate now prevents legacy missing fields from leaking, and the WP5 correction lets immaterial bounded optional claims pass publication while preserving disclosure and manual review.
- Missing analyst targets, peer multiples and governance metrics do **not** block publication of an otherwise valid independent DCF. Peers affect allocation reliability only; publication and allocation eligibility are distinct as required.
- Specialized-methodology refusals (bank/REIT/insurer/negative-margin) do not appear among these full documents; the portfolio's operating companies use the generic FCFF path.

## Controlled offline marginal-effect notes

- Resolving the bounded optional-claim condition (generic correction) would move the 8 conditional documents from diagnostic-only to publishable **after revalidation** (their cached legacy records remain unpublishable by design under WP1). This is an eligibility-layer effect, not a claim that cached diagnostics are now authoritative valuations.
- Because every full document also carries allocation-reliability flags (adversarial high challenges etc.), publication would increase; authoritative valuation-driven allocation eligibility would still require manual review (safeguard preserved).
- Statements-only documents are not refused valuations; they lack a valuation run. Their cached financial history is usable evidence for the next full analysis and should not be counted as valuation refusal.
- No hypothetical recovered input was promoted into real evidence; all counterfactual effects are theoretical next-step implications from existing recorded data.

## Implemented generic correction and regression evidence

- `assess_eligibility` now distinguishes bounded immaterial optional claims from material/unbounded claims: when the claim-bridge layer has evaluated bounds, reports no unbounded items, does not refuse the point estimate and the total claim bound is immaterial, the point estimate remains publishable with `bounded_claim_uncertainty=True` and a `bounded_optional_claim_uncertainty` manual-review flag.
- Material bounds, unbounded items, required-claim refusals and legacy documents without evaluated claim bounds remain conditional/unpublishable.
- Regression tests cover bounded immaterial, bounded material, unbounded/refused and legacy-without-bounds cases, plus the expected-return publication gate respecting bounded-claim resolution.
