# Milestone 7.5.4A — Comparative intelligence, forecast challenge and Adobe reassessment (WP16)

## Frozen-standalone protocol

`challenge_independent_forecast` deep-copies and hashes the 7.5.3.2 standalone independent forecast before any
peer evidence is inspected. Peer operating evidence may corroborate assumptions, identify unsupported
extrapolation, suggest alternative scenarios, widen uncertainty or trigger targeted research. Peer market
multiples and analyst price targets are explicitly excluded from intrinsic-forecast revision. Any numerical
revision requires an explicit mechanism, evidence IDs and deterministic formula/calculation; default is no
revision and no forced convergence to peer medians. The frozen hash is preserved in every component run.

| Ticker | Forecast growth y1 | Guidance-implied growth | Peer median historical growth | Challenge outcome | Exceptional assumptions | Revision applied | Frozen preserved |
|---|---:|---:|---:|---|---:|---|---|
| RACE | unavailable | unavailable | unavailable | inconclusive | 0 | False | True |
| ADBE | 11.26% | 5.10% | 18.45% | supports_independent_forecast | 2 | False | True |
| NFLX | 15.46% | unavailable | -15.92% | corroborated_by_peer_history | 2 | False | True |
| ASML | 26.51% | unavailable | 7.99% | corroborated_by_peer_history | 2 | False | True |
| TSM | unavailable | unavailable | 66.11% | inconclusive | 0 | False | True |
| JPM | unavailable | unavailable | -1.05% | inconclusive | 1 | False | True |
| O | unavailable | unavailable | unavailable | inconclusive | 0 | False | True |
| DAL | 3.10% | unavailable | 1.44% | corroborated_by_peer_history | 1 | False | True |
| XOM | unavailable | unavailable | -1.29% | inconclusive | 1 | False | True |

- ADBE: 1 exceptional assumption (growth above/below peer context) and peer evidence supports the independent
  side relative to management; no revision was applied automatically.
- NFLX: forecast ~15.46% vs management-comparable ~13% and small negative-growth peer median; peer history
  does not support extrapolating the higher trend blindly; no numerical change applied.
- ASML: forecast ~26.51% vs peer median ~11.55%; high dispersion; challenge flags exceptional level rather than
  forcing convergence; guidance is base-year/incompatible so no guidance-implied comparable growth.
- DAL: 3.10% forecast vs peer median 1.44% corroborates the modest trend; no revision.
- TSM refused forecast and O/others insufficient; no fabricated challenge.

## Mandatory Adobe disagreement reassessment

Independent growth **11.26%** vs management-implied **5.10%** (FY2027 $27.90–28.10bn midpoint $28.00bn on FY2026
base $26.642bn). The available peer comparison:
- ADBE peer median revenue CAGR ~18.45% (IQR ~14.6pp, n=7); Adobe's independent 11.26% is below that peer median
  but closer to it than management's 5.10%. On peer history alone, the comparison does **not** corroborate a
  slowdown to 5.10%.
- The peer set is small/vertical software (ACIW, ALKT, ALRM, AMPL, API, APPF, APPN), lacking large-cap creative
  software, AI transition, ARR/RPO and comparable customer-spending disclosures. No peer ARR/RPO trend is
  available to validate management's guided ending ARR ~+3%. Pricing/AI/customer transition claims remain
  unresolved qualitative hypotheses.
- Management's FY2026 extra fiscal week (~$520m contribution) and ARR/segment commentary (Creative roughly flat,
  Productivity high single-digit, CXO low double-digit) remain specific company evidence that peer medians do not
  capture; this is why the disagreement is not resolved by peer averages.
- **Conclusion: inconclusive overall.** Peer evidence leans toward the independent side (or at least does not
  support 5.10%); management evidence explains why the guide is below trailing growth, but comparable peer
  ARR/RPO evidence is missing. No averaging, no automatic guidance adoption, no forced revision.
- **Valuation implications (from WP3):** standalone independent 11.3% valuation ~$329.10/share; FY2027 explicit
  management 5.10% then independent ~$310.75/share (~-$18.35); legacy mechanical guidance extrapolation
  ~$270.57/share (~-$58.53). Defensible alternatives materially change value; the final adopted base remains the
  frozen independent forecast with the management scenario preserved and manual review flagged.

## ASML growth increase investigation (22.23% → 26.51%)

The old 7.5.3.1 forecast used total revenue / equipment units as "realized price", conflating service revenue
with equipment price. M7.5.3.2 split reported service revenue from total revenue: service is forecast separately
and the non-service derived price is applied to units. Because ASML's service business grows slower than the
equipment cycle in the frozen history, removing it from the price numerator raises equipment-price growth and
the combined y1 growth to ~26.51%. This is a mathematical/scope correction, not an AI change; confidence dropped
because the reported service series is only a subset ("of which installed base management sales") and the
derived price is a conditional proxy. WP3 valuation rose ~$499.44→~$527.16 (≈+5.6%), explained by higher y1
revenue (~+4.3pp growth) with unchanged base margin and no automatic guidance adoption.

## NFLX replacement of circular membership forecast

M7.5.3.2 replaced `memberships × derived ARPU` (algebraically revenue/memberships) with a low-confidence
historical revenue trend because global paid memberships are discontinued at the 2024-12-31 observation. The
7.5.3.1 y1 15.02% → 7.5.3.2 15.46% (+0.44pp) and valuation ~$39.17→~$39.49 (+0.8%) are a small consequence of
recomputed damped revenue trend, **not** restoration of an operating identity. Confidence fell high→low and
classification is `historical_revenue_trend`; no peer relative valuation is forced with only one qualified peer.
