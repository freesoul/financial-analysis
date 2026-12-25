# Milestone 7.3.6 — Independent financial review

**Reviewer:** independent `domain-expert` review of the frozen artifacts (benchmark, holdout, benchmark evaluation, depth evaluation, acceptance report and rendered holdout reports), followed by a shorter confirmation pass. No production code, prompts or thresholds were changed in response; the holdout freeze was upheld.

**Verdict:** Do **not** claim financial-quality completion for Milestone 7.3.6. Frozen outputs are useful as research leads and a record of unresolved limitations, but **not trustworthy as decision-grade valuations or as proof of benchmark coverage**. Genuine source data were misclassified, misdated or misapplied in places. No evidence was found that underlying issuer statements were invented.

## Findings that block financial-quality completion

| Severity | Finding |
|---|---|
| **Blocker** | **TSM — $149.31 is reproducible but not economically bounded.** Arithmetic reconciles to 5 ordinary shares per ADS and a 57.9% discount to $355.06. The DCF nevertheless uses **5% of sales for both capex and D&A** with no supporting mechanism while growing revenue 15.5% annually for six years. The cached 2025 20-F gives NT$1.272T capex on NT$3.809T sales (**33.4%**) and a 2026 capex outlook of US$52–56B. The raw result also assigns **100% U.S. domicile exposure** to the Taiwanese issuer for country risk, and the report labels USD-translated statement figures as TWD. Low confidence, manual review and blocked allocation are appropriate, but they do not justify calling the valuation "fully bounded" or the $126–168 sensitivity range economically plausible. |
| **High** | **Deere — a reported actual became guidance, and disclosed debt was missed.** The report calls **$12.115B** a pending Q4 revenue commitment, while the same November earnings release identifies it as the Q4 **actual** and gives genuine FY27 net-income guidance of **$4.50–5.25B** (missed). The report calls a stale **$32.888B** debt figure a conservative bound; the release and annual filing disclose **$61.217B** of consolidated borrowings before valuation-specific adjustments. Withholding the point estimate was right; the guidance claim and debt bound were not. |
| **High** | **Guidance did not reliably anchor the modeled revenue level.** ASML's €44–45B FY26 range was parsed as **€44B–€44B**; the resulting **34.7%** growth was applied to an already-updated TTM base and repeated for seven years. Adobe quick shows the same base mismatch: **11.7%** derived from FY25 vs FY26 guidance was applied to **$25.970B TTM**, yielding **$29.009B** in year one instead of the cited **$26.55B** midpoint. By the cutoff Adobe had already reported **$26.642B** for FY26. Disclosure of extrapolation does not cure the mismatch. |
| **High** | **The benchmark evaluation overstates matches.** JPM's "formal quantitative guidance correctly absent" contradicts benchmark item `JPM.07.latest`, which records roughly **$97.2B NII ex-Markets** and **$108.6B adjusted expense** guidance. Netflix's claimed FY26 **32.6%** margin match is a **Q2** forecast; the October FY26 outlook was **31.5%**. The deep NFLX run scored an **8.0M paid-net-additions** excerpt as a missed FY24 *revenue* target, making the reported **0.1 credibility score** unreliable. Verified-news counts do not establish coverage: none of the ten ranked verified Netflix events was the **$2.8B WBD termination fee**, and the evaluation does not establish that the fee was removed from normalized economics. |

## Honest refusals and coverage findings

- Netflix correctly withheld exact Q3 memberships/ARM and declined to book an FCFF adjustment without compatible amortization and cash-spend basis. The benchmark's **$14.98B** nine-month cash-spend proxy is recoverable as a labelled calculation, not an independently reported cash payment.
- UNH and Deere correctly published no point estimate, though UNH's `bank` routing is a known classification error.
- O and VICI were transparently recorded as **crashes** (`KeyError: affo_multiple`), not graceful refusals.
- TSM's missing guidance was an extraction miss: the cached October 6-K exhibit gives **$52.3–54.3B** Q4 revenue guidance.
- Deere's geography report does show a **20.8%** remainder, contrary to the summary's implication, but calls it *undisclosed*; the cached 10-K's six-region table reconciles to **$47.704B** including the three omitted rows.
- Acceptance evidence: the holdout produced **one complete run (TSM), two partial runs (UNH, DE) and one failure (VICI)** — not three independently verified financial analyses. The benchmark evaluation lacks the item-level denominators needed to demonstrate the specified coverage and accuracy targets.
- Holdout quotes retrieved 2026-12-25 were observed **2026-12-18** (verified by the reviewer), so the price itself is not look-ahead; full point-in-time integrity beyond this, all source citations and end-to-end valuation correctness remain unverified.

## Residual financial-quality gaps
- Sector-specific classification, KPIs and valuation methods (managed care, REIT AFFO, energy, airline, semiconductor).
- Reconciled segment/geography denominators for exposure and sum-of-the-parts valuation.
- Foreign-issuer interim cash flows, consistent units/periods and traceable financial-input derivations.
- Guidance noise/horizon discipline, base-period alignment and non-monotonic guidance/news coverage across depths.
- Evidence-backed reinvestment assumptions, claim bounds, peer selection and cutoff-aligned market inputs.

## Response
Recorded as original failures/limitations in `m7_3_6_acceptance.md`, `m7_3_6_holdout_results.*`, `m7_3_6_depth_evaluation.*` and `m7_3_6_benchmark_evaluation.*`. No post-freeze production changes were made; these defects remain for a future milestone.
