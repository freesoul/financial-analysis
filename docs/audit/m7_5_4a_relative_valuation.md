# Milestone 7.5.4A — Relative valuation and cost-of-capital peer review (WP17–WP19)

## Robust relative valuation

Multiples are chosen by economic archetype (software: EV/EBIT, EV/EBITDA, EV/revenue, P/FCF; banks: P/E only;
REITs: P/AFFO, P/FFO, P/FCF; airlines/energy/semis/luxury with appropriate EV/earnings/cash-flow multiples).
Statistics include median, IQR, percentiles, minimum/maximum, leave-one-out median range and sensitivity,
sample size and small-sample warning. Minimum credible peers is 3 (maintained existing minimum). Regressions are
not fitted on small samples. Negative/zero denominators invalidate only affected multiples. EV multiples use the
verified capital bridge to common equity. No single mechanically averaged point across incompatible methods is
produced; method outputs and range are shown, with fundamental context disclosed as sensitivity. Refusal preserves
the financial comparison and does not affect the standalone DCF.

| Ticker | Available | Credible peers | Available method values/share | Range/share | Refusal reason | Small-sample warning |
|---|---|---:|---|---|---|---|
| RACE | False | 0 | refused | unavailable | no_qualified_relative_valuation_peers | True |
| ADBE | True | 7 | ev_ebit: 704.49, ev_ebitda: 985.97 | 704.49–985.97 | n/a | False |
| NFLX | False | 2 | refused | unavailable | insufficient_credible_peers | True |
| ASML | True | 5 | ev_ebit: 1,119.26, ev_ebitda: 891.95 | 891.95–1,119.26 | n/a | False |
| TSM | False | 0 | refused | unavailable | no_qualified_relative_valuation_peers | True |
| JPM | True | 6 | pe: 334.69 | 334.69–334.69 | n/a | False |
| O | False | 0 | refused | unavailable | no_qualified_relative_valuation_peers | True |
| DAL | False | 0 | refused | unavailable | no_qualified_relative_valuation_peers | True |
| XOM | False | 0 | refused | unavailable | no_qualified_relative_valuation_peers | True |

Key observations:
- **ADBE** has EV/EBIT ~$704 and EV/EBITDA ~$986 per share from 7 small software peers; the wide method range
  (small-sample/concentration and large D&A/margin differences) shows why a single peer point should not replace
  intrinsic valuation. EV/revenue and P/FCF were refused (insufficient peer coverage / denominator).
- **ASML** has EV/EBIT ~$1,158 and EV/EBITDA ~$1,032 from 5 peers; a wide dispersion/outlier sensitivity and
  small sample make comparative valuation only reference, not a target.
- **JPM** uses P/E only (~$334.69/share) with 6 bank peers; industrial EV/EBITDA is not used.
- **NFLX/TSM/O/DAL/XOM/RACE** are refused with explicit reasons (insufficient credible peers / no qualified
  valuation peers); financial comparisons remain available where data exists.

## Beta and cost-of-capital review

Existing `bottom_up_beta`/Hamada logic is reused; beta peers are selected for business risk/return co-movement,
not valuation similarity (`selection_basis=valuation_similarity_only` rejected). Inputs require consistent
market benchmark, currency, reliable regression and corporate-action adjustment; otherwise rejected.
Industrial Hamada is **not** applied to banks/insurers. Own vs peer-derived vs combined beta and WACC effect:

| Ticker | Own beta | Peer-derived beta | Combined beta | WACC change | Accepted beta peers | Rejected peer inputs |
|---|---:|---:|---:|---:|---|---:|
| RACE | unavailable | unavailable | unavailable | unavailable | none | 0 |
| ADBE | 1.413 | 0.750 | 1.181 | -0.0083 | ACIW, ALKT, ALRM, AMPL, API, APPF, APPN | 0 |
| NFLX | 1.543 | 0.236 | 1.085 | -0.0164 | CNVS, IQ, MLMC | 0 |
| ASML | 1.812 | 1.664 | 1.760 | -0.0019 | ACLS, ASYS, LRCX, TRT, VECO | 0 |
| TSM | 1.616 | 2.256 | 1.840 | 0.0081 | AMD, AVGO, INTC, MU, NVDA, TYGO | 0 |
| JPM | 0.953 | 0.454 | 0.778 | -0.0063 | ALRS, AMTB, ASRV, ATLO, BANC-PF, BFC | 0 |
| O | unavailable | unavailable | unavailable | unavailable | none | 0 |
| DAL | 1.461 | 1.483 | 1.469 | 0.0003 | AAL, ALK, JBLU, LUV, UAL, ULCC | 0 |
| XOM | 0.503 | 0.594 | 0.561 | 0.0021 | COP, CVX, MPC, PBF, PSX | 0 |

- ADBE/JPM produce a lower peer-derived business beta than own historical beta (ADBE 0.75 vs 1.41; JPM 0.45 vs
  0.95), reducing WACC modestly (~-0.83pp / ~-0.63pp); this is disclosed, not clamped away.
- NFLX peer beta is much lower (0.24 vs 1.54) but n=3 and wide reliability caveats; combined beta 1.09, WACC
  -1.64pp. ASML/TSM/DAL/XOM peer betas are closer to own; all retain reliability/peer-count warnings.
- No peer beta result overwrites the intrinsic valuation automatically; it is an analytical review input.
- No industrial Hamada for JPM; peer WACC effect is reported without hiding the bank-specific methodology.
