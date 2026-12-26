# Milestone 7.5.6 — Adversarial challenge validation and eligibility explanations (WP5/WP6/WP7)

## WP5 — Audited challenge pipeline and production repair

Raw AI adversarial challenges were previously accepted as high severity by default: the schema
had only metric/challenge/severity/evidence_ids/mechanism_flaw/suggested_review, no materiality
or resolution fields, no validation of cited evidence, no duplicate handling, and every raw high
blocked allocation and reduced reliability. Live KO audit also found a prompt-truncation defect:
the reviewer prompt serialized a large profile first and cut the JSON at 20,000 characters,
truncating assumptions, evidence and peers mid-structure (so the reviewer reported "No forecast
assumptions were supplied" despite 8 supplied assumptions).

**Repair.** `analysis/economic_validation.py` now contains a deterministic offline
`validate_adversarial_review(...)` and a bounded prompt-context builder that whitelists compact
profile fields and bounds each section separately (never slicing the JSON mid-structure), keeping
assumptions/evidence always present. The validator:
- preserves raw challenges and returns normalised fields: effective severity, status
  (`validated_material`, `unsupported`, `duplicate`, `resolved`, `missing_evidence_only`),
  blocking flag, basis type/summary, materiality basis, valid/invalid evidence ids, reasons,
  duplicate linkage and resolution basis;
- validates high severity only when a concrete economically material mechanism is tied to a
  specific model metric/forecast/historical/actual value and corroborated by context/evidence,
  checking period, scope, denominator and active-model use so non-comparable numeric objections
  (quarter-vs-year, total-vs-incremental, segment-vs-consolidated, peer-business-model
  mismatches), reconciled baselines, stale corrections and composition reconciliations do not
  become blocking highs;
- rejects/downgrades generic scepticism and missing-evidence-only objections (text preserved in
  `missing_evidence`), links near-duplicates on economic concern and retains the strongest
  supported challenge regardless of order, and routes credible but unproven material concerns
  to `credible_unresolved` manual review instead of clearing them;
- allows zero challenges / `mostly_supported` rather than forcing objections. The AI
  prompt/schema now records basis_type, materiality/quantified impact, confidence and
  suggested_review, and returns both raw and validated challenge sets. Eligibility/reliability
  use validated blocking/credible-unresolved highs, keeping raw counts visible; genuine
  challenges remain blocking and no eligibility was bought by downgrading.

**Independent domain adjudication of the five existing publishable docs.**
`docs/audit/m7_5_6_existing_challenge_adjudication.json` records the financial review of all 25
recorded challenges against cached SEC TTM/annual bridges, active forecast rows, assumptions and
claims: **1 keep as blocking high** (NFLX content cash investment vs amortization omitted),
**12 downgrade to medium**, **1 unsupported** (NVDA peer-margin comparison), **4 resolved/stale**
(challenged premise rebutted by the report's cached TTM/trace), and **7 manual-review
sensitivities** (e.g. Alphabet growth/margin paths, Micron cyclical margins). The adjudication
also identifies ambiguous/unsupported labels in the original recorded training fixture. After
the repair, offline production revalidation flags on the five docs show NFC remains the single
blocking high (1), with the other concerns routed to credible-unresolved manual review (ABEC 3,
ASML 2, NVD 1, MSF 2, AMZ 2, AVGO 1, META 1, Adobe 1, Micron 2); allocation eligibility remains
0 before and after. Existing public documents and cached files were not rewritten.

## WP6 — Independent labelled benchmark

Two frozen fixtures are used; evaluation is offline via
`docs/audit/m7_5_6_adversarial_benchmark.py`, which verifies each fixture's frozen SHA-256 label
digest before scoring and writes `m7_5_6_adversarial_benchmark_results.json`:

- **Independent holdout** (`tests/fixtures/m7_5_6_adversarial_holdout.json`, sha256
  `1e321cef…97cf23`): 24 contexts / 25 occurrences / 11 expected blocking highs, authored by a
  financial domain reviewer before scoring (with explicit note that concurrent validator edits
  had begun, so it is a pre-scoring rather than pre-implementation freeze). Final results:
  blocking-high precision/recall/accuracy **1.00/1.00/1.00**, FPR/FNR **0.00/0.00**, confusion
  TP/FP/FN/TN **11/0/0/14**, category accuracy **1.00**, duplicate linkage **1.00**,
  no-challenge verdict agreement **1.00**, severity agreement **0.64 raw → 1.00 validated**,
  eligibility consequences **11/11 expected-blocking routed to blocking/manual review, 13/13
  expected-nonblocking unblocked**.
- **Original training/regression fixture** (`m7_5_6_adversarial_benchmark.json`, sha256
  `f46f8d88…29ea9`; labels frozen before implementation, preserved unchanged): after domain
  adjudication showed several legacy labels were financially overstated/ambiguous, the repaired
  validator reports TP/FP/FN/TN **1/0/11/21**, precision 1.00, recall 0.083, accuracy 0.667,
  category accuracy 0.970, duplicate linkage 1.00; of 12 legacy expected-blocking cases, 1
  remains validated blocking high and 11 are routed to credible-unresolved manual review
  (allocation still blocked), while 21/21 expected-nonblocking cases are unblocked. This honest
  drop from the pre-repair perfect score is intentional: it reflects the adjudicated flaws in
  the original labels rather than weakening safeguards.

**Limits.** These are deterministic labelled regression/holdout benchmarks built from recorded
public-model excerpts and explicitly synthetic negatives; they measure financial-materiality
label agreement and clean-base eligibility consequences, not real-world AI predictive accuracy.
The holdout was seen during iterative repair and is not an untouched out-of-sample test; residual
live-AI falsification risk remains and is documented in `m7_5_6_acceptance.md`.

## WP7 — Structured eligibility explanations

`assess_eligibility` now returns separate `decision_dimensions` (publication: publishable/withheld
with reasons; risk/manual review; expected-return availability/limits; allocation eligibility)
and `blocker_explanations` with per-blocker code, category (evidence gap, claim uncertainty,
model uncertainty, intrinsic valuation, expected return, risk/governance, manual review, peer
coverage, red-flag coverage, forecast disagreement), summary, why-it-blocks text, affected
decisions and actionable `minimum_additional_evidence`. Adversarial blockers enumerate each
validated/credible-unresolved challenge with metric, severity, basis summary, evidence ids and
suggested review; claim, peer-sample, red-flag, forecast-disagreement and uncertainty blockers
name the exact missing evidence/data quality needed. `portfolio/eligibility.action_permissions`
and `security_assessment` carry the structured explanations alongside the existing strings, and
publication remains visible while allocation is blocked (e.g. baseline Netflix: publication
publishable, expected return available, allocation blocked by validated adversarial high(s),
inadequate peer sample and red-flag coverage, each with minimum evidence).

## Verification

New tests `test_m7_5_6_adversarial_validation`, `test_m7_5_6_eligibility_explanations`,
`test_m7_5_6_explanations` and the component-test runner cover validator rules, prompt-context
truncation protection, duplicate ordering, holdout/training scoring, eligibility/explanation
serialisation and action permissions; full L4 is 201 modules OK. Detailed benchmark methodology,
frozen labels and digest references are in `m7_5_6_adversarial_benchmark.md`.
