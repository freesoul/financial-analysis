# Milestone 7.3.6 — Independent financial review

**Reviewer:** independent `domain-expert` pass over the frozen artifacts (benchmark, holdout, benchmark evaluation, depth evaluation, acceptance report and rendered holdout reports). No production code, prompts or thresholds were changed in response (holdout freeze upheld).

## Findings recorded

1. **Valuation trust limitations (not fabrication):**
   - **TSM:** The $149.31 base value assumes capex and D&A of **5% of revenue for six years** against reported historical anchors of **45.9% and 23.4%**, while revenue grows **15.5% annually**. The assumptions were flagged `kept_but_flagged_unsubstantiated`, yet the DCF reports no warnings and the published range does not demonstrate that it captures this reinvestment risk. This undermines the standalone base value.
   - **Point-in-time market comparison:** TSM's −57.9% downside and 6.6% implied WACC use a $355.06 quote retrieved 2026-12-25 against the 2026-12-20 cutoff. The report discloses the retrieval date but does not establish the quote existed at the cutoff; UNH's displayed quote has the same issue.
   - **ASML:** A single annual guidance point became 34.7% revenue growth in all seven forecast years (already recorded in the benchmark evaluation).
2. **Classification/consistency contradictions:** UNH's `bank` classification contradicts its own health-insurance description and drives valuation refusal; TSM reports `single_business` consolidation while segment financials are unavailable and shows FCF/net income 0.02 despite displayed n/a OCF/capex, without reconciling the derivation.
3. **Honest refusals confirmed:** Guidance credibility is withheld rather than scored zero; unknown geography is not treated as zero; UNH publishes no point value; content FCFF bridge and REIT crash failures are transparent.
4. **Summary wording corrected:** The holdout summary previously said "DE/TSM transmitted at least one" (DE actually 0) and "Every company reported remaining questions" (VICI produced no report); both statements were corrected.
5. **Acceptance framing tightened:** Acceptance is explicitly **partial**, outputs are useful for **research triage, not standalone valuation or point-in-time benchmarking**, and the TSM reinvestment and cutoff-quote limitations are listed as material documented limitations.

## Residual financial-quality gaps
- Sector-specific classification, KPIs and valuation methods (managed care, REIT AFFO, energy, airline, semiconductor).
- Reconciled segment/geography denominators for exposure and sum-of-the-parts valuation.
- Foreign-issuer interim cash flows, consistent units/periods and traceable financial-input derivations.
- Guidance noise/horizon discipline and non-monotonic guidance/news coverage across depths.
- Evidence-backed reinvestment assumptions, claim bounds, peer selection and cutoff-aligned market inputs.

## Verdict
No fabrication was established from the reviewed artifacts, and missing data is generally refused honestly. The frozen outputs are trustworthy only within tight documented limitations; they are **not** a reliable standalone valuation basis for the failed/partial cases above. Those defects remain original, recorded failures from the frozen implementation.
