# Milestone 7.5.4A — Economic peer discovery, verification and baskets (WP4–WP8, WP21)

Execution: offline frozen evidence/caches; **0 live AI calls, €0.00**. The existing peer system in
`src/invest/analysis/peers.py` and `src/invest/company/analysis.py` was audited before changes. Its strongest
reusable services (description token overlap, revenue-model signals, SIC/profile discovery, SEC companyfacts
support metrics, robust beta/cost-of-capital code) are reused; no parallel peer framework was introduced.

## WP4 baseline before implementation

The prior system used SEC SIC adjacent baskets and available companyfacts. It produced useful names but:
- broad adjacent-SIC candidates often lacked business-model descriptions and real financials (NFLX 3 peers,
  TSM/DAL/XOM 6 rows with no description and no defensible relative valuation; O had 0);
- old peer-market eligibility was a coarse flag (`peer_multiple_eligible`) applied to 6–7 rows even when
  business evidence was missing; relative valuation benchmark coverage was low (~12.5% in prior audits);
- same-issuer cross-listing duplication was possible (ASMLF/ASML subject duplicate in the frozen ASML row set);
- peer suggestions did not reliably become acquired, normalized comparison evidence, and stale/missing data
  was not separated from economic similarity;
- JPM bank peers were exposed to industrial EV/EBITDA-style presentation, which is economically inappropriate;
- peer evidence rarely produced comparative answers or a frozen-forecast challenge.

## After: discovery and basket coverage

`baseline candidate` = old peer rows/queries in the frozen document; `baseline metrics` = old rows with
financial metrics; `old rel flags` = old `peer_multiple_eligible`. New counts come from
`docs/audit/m7_5_4a_acceptance.json` (same frozen documents/cutoffs; offline).

| Ticker | Base candidates | Base metrics | Old rel flags | New candidates | Verified issuers | Business-verified | With metrics | Baskets A/B/C/D/E/F/G |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| RACE | 0 | 0 | 0 | 6 | 2 | 6 | 0 | 2/0/0/0/0/0/0 |
| ADBE | 16 | 7 | 7 | 7 | 7 | 7 | 7 | 7/7/0/7/7/7/0 |
| NFLX | 3 | 3 | 2 | 3 | 3 | 3 | 3 | 3/1/0/1/3/3/0 |
| ASML | 15 | 6 | 6 | 5 | 5 | 5 | 5 | 5/5/0/5/5/5/0 |
| TSM | 16 | 6 | 0 | 6 | 6 | 3 | 6 | 1/1/0/0/1/1/0 |
| JPM | 9 | 6 | 6 | 6 | 6 | 6 | 6 | 6/6/0/6/6/6/0 |
| O | 0 | 0 | 0 | 1 | 1 | 1 | 1 | 1/0/0/0/1/0/0 |
| DAL | 10 | 6 | 0 | 6 | 6 | 0 | 6 | 0/0/0/0/0/0/0 |
| XOM | 11 | 6 | 0 | 6 | 6 | 0 | 6 | 0/0/0/0/0/0/0 |

Baskets: A direct competitors, B economic comparables, C segment peers, D relative valuation, E cost-of-capital,
F operating benchmark, G adjacent/substitutes. Participation is independent per basket. Missing data reduces
similarity/coverage and confidence; it is never treated as a match. Valuation multiples are never selection
inputs (`selection_uses_valuation_multiples: false` in every result).

### Accepted and rejected examples with reasons

- **ADBE — accepted:** 7 verified software peers (ACIW, ALKT, ALRM, AMPL, API, APPF, APPN) pass A/B/D/E/F with
  medium/low confidence depending on coverage; they are rejected from segment peers because no explicit Adobe
  segment mapping was supplied and from adjacent/AI substitutes because no substitute-overlap evidence was
  supplied. Their independent description overlap supports comparison, but they are mostly smaller vertical
  software businesses—not automatically ideal Adobe valuation comparables.
- **ADBE — rejected/unverified:** old candidate list had 16 candidates; 9 are gone after canonicalization/removal
  of non-comparable/unverified suggestions. Any candidate lacking independent business description remains a
  candidate hypothesis, not an economic peer.
- **RACE — accepted:** Hermès (CIK 0001436949, verified identity/business) and Toyota (CIK 0001094517) are direct
  automotive/luxury comparison candidates; Porsche, Mercedes-Benz, Moncler and Richemont are business-description
  verified candidates but remain **identity-unverified** (no canonical CIK/ISIN/LEI in the frozen snapshot), so
  they are not promoted into quantitative baskets. Hermès is not automatically a relative-valuation peer;
  Toyota/Porsche/Mercedes are manufacturing/industrial-risk candidates, illustrating distinct luxury versus
  manufacturing baskets.
- **NFLX — accepted/rejected:** CNVS, IQIYI and MLMC verify as business peers and direct/operating peers; IQIYI
  also passes economic and relative-valuation eligibility. CNVS/MLMC lack sufficient similarity/coverage and are
  rejected from economic/valuation baskets. A diversified media conglomerate without a streaming segment match
  is rejected; whole-company similarity alone is insufficient.
- **ASML — accepted/rejected:** LRCX, ACLS, VECO, TRT and ASYS pass operating/economic/valuation baskets. The
  old ASMLF row (same CIK 0000937966 as the subject) is now removed as the subject issuer, eliminating the
  cross-listing duplicate. A conventional relative valuation is still refused where peer coverage/denominators
  are insufficient; no target was forced.
- **TSM — accepted:** AVGO and MU are verified semiconductor economic/operating/beta peers after cached public
  profile descriptions were applied; one direct competitor was identified. AMD/INTC/TYGO remain unverified
  business candidates due missing cached descriptions; no relative valuation is forced.
- **O — accepted/limited:** VICI is verified direct/cost-of-capital peer from the recorded REIT input and verified
  identity registry; only one qualified peer is available in the frozen cache, so relative valuation (FFO/AFFO)
  and peer-basket breadth targets are not met rather than fabricated.
- **DAL / XOM — rejected:** old SIC rows have financial metrics but no cached independent business descriptions;
  the new policy refuses to promote them into quantitative economic baskets solely from SIC/size similarity.
  This is an honest coverage gap caused by missing Level-1 profile/evidence cache, not a valuation judgment.

## Economic conclusions for the four requested companies

### Ferrari (RACE)
The annual report describes a luxury performance-car business with brand scarcity, racing heritage and
high-performance manufacturing. The new profile captures luxury and automotive manufacturing economics.
Candidates from the frozen discovery universe (Hermès, Porsche, Mercedes-Benz, Moncler, Richemont, Toyota)
separate luxury-brand economics from automotive industrial risk. Only Hermès and Toyota have verified issuer
identities in the frozen public registry snapshot; the others remain unverified hypotheses pending identity
resolution. No defensible relative valuation is claimed from this evidence, consistent with the instruction
not to assume Hermès or mass-market manufacturers are automatically valuation peers.

### Adobe (ADBE)
Economic profile: subscription software with recurring revenue, high gross margin, low capex intensity and
strong operating cash conversion. Peer comparison shows Adobe's 11.35% revenue CAGR is below the available
vertical-software peer median (~18.45%), while its operating margin (~35.4%), FCF margin (~39.9%) and ROIC
equivalent (~60%) are far above that small-cap peer set. The peer set is economically related but not a
like-for-like large-cap creative/AI platform basket; ARR/RPO and pricing evidence is not comparable across it.
This supports the need to keep independent 11.26% versus management 5.10% as an unresolved scenario rather
than forcing peer convergence.

### Netflix (NFLX)
Economic profile: streaming/subscription entertainment with content investment and subscription recurring
revenue. The peer set (Cineverse, iQIYI, MLMC) is economically relevant on business model but much smaller and
less profitable; median peer growth is negative (~-15.9%) and median operating margin ~-23%, while Netflix is
~10.9% growth and ~31% operating margin. Peer comparison supports Netflix's superior execution versus this
narrow set but does not justify direct extrapolation or a mechanical median valuation; relative valuation is
refused with only one qualified valuation peer. A diversified media conglomerate without a streaming segment
match is not treated as a direct comparison.

### ASML
Economic profile: semiconductor capital equipment with lithography monopoly-like technology, high R&D/capex
intensity, cyclicality and installed-base service. Verified peers LRCX/ACLS/VECO/TRT/ASYS show lower median
growth (~8%) and margins (~7%) than ASML (~18% revenue CAGR and ~38.6% operating margin in the comparison
basis), with ASML higher capital intensity; these are operating/cost-of-capital peers but peer-median multiples
remain unstable/small-sample. The old cross-listed ASMLF self-row is removed. Relative valuation is available
only with a visible small-sample/concentration warning and wide EV/EBIT vs EV/EBITDA range; a conventional
industrial median should not override ASML's installed-base/monopoly economics.

## Remaining limitations / root causes
- **Missing public/cached Level-1 descriptions:** DAL, XOM and most O peers; cannot be promoted from SIC alone.
- **Identity resolution gap:** RACE candidate names from the annual report (Porsche, Mercedes, Aston Martin,
  McLaren, etc.) lack verified identifiers in the frozen registry snapshot; they remain hypotheses.
- **Provider entitlements/data:** no additional paid provider data purchased; no full analyses for peers.
- **Diversified companies:** segment matching requires explicit segment evidence; whole-company labels are not
  enough and segment share/definition differences are surfaced.
