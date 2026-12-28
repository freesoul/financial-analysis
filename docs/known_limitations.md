# Known limitations

This page records current, durable limitations. It is not a chronological defect log; historical
regressions and acceptance evidence are preserved in Git history.

## Publication and allocation

- The latest recorded offline portfolio acceptance produces publishable valuations for a subset of
  research-eligible issuers (12 valuations, ~50% of research-eligible NAV) with **zero
  allocation-eligible assets**. This reflects explicit claim-bounds, distribution, manual-review
  and validation safeguards, not a missing calculation path.
- Diagnostic/conditional valuations remain visible but are not publishable point estimates.
  Statement-only coverage does not imply a valuation-ready financial package.
- Some issuers remain statements-only after the latest conversion cohort; one cohort company failed
  on missing statement revenue/operating income. Three international issuers remain unsupported
  (PDF-only ESEF, F-6-only/no structured ESEF, ambiguous identity). NOVATEK is restricted/inaccessible
  and excluded from investable/research denominators while accounting NAV is preserved.
- Unresolved capital claims (short-term investments, minority interest, debt for banks/legacy
  packages, preferred equity, leases) can block the common-equity bridge and publication. These are
  public-evidence/extraction gaps, not assumptions that the claims are zero.
- Expected-return bounds and distribution evidence can block publication/allocation; bounds are
  never mechanically sorted or clipped to remove inconsistency.
- Recommendations are withheld when company-specific research coverage is below the configured
  minimum or return bases are incompatible. The system never claims a portfolio is proven optimal
  and never places trades.

## Financial data and accounting

- Legacy packages may lack cached annual-report text/facts needed for issuer-specific claims;
  company-fact zeros are accepted only when current and scope-matched.
- TTM assembly requires compatible concept families; mixed families are refused. Some international
  and IFRS presentations still need manual/extraction support.
- Specialized models (REIT FFO/AFFO, insurer, commodity, utility) can refuse when named inputs are
  missing. Generic defaults are not substituted for missing model inputs; some real-company reports
  still show specialized-methodology refusals or partial inputs.
- Guidance/KPI/report reading uncovered stale or contradictory figures, scale/period wording issues
  and unsupported sections in some generated reports. Classification was repaired for a set of
  legacy labels, but some issuers still have generic labels or weak segment/KPI coverage.
- Guidance acquisition covers a subset of issuers; broader earnings-release evidence, advisory/asset
  revenue extraction and new-conversion claim recovery remain open. Guidance reconciliation never
  auto-adopts management guidance.

## Forecasting and research quality

- Operating-factor coverage is incomplete: some issuers lack fresh, mutually exclusive reported
  drivers. Recorded examples include discontinued membership disclosure (NFLX), a subset service
  series (ASML), inferred yield with a material non-passenger residual (DAL), insufficient
  multi-period operating history (TSM) and base-alignment lag (MSFT). These produce explicit
  low-confidence trends/refusals, not fabricated high-confidence drivers.
- Research depth affects evidence coverage, not the economic forecast horizon. Deeper runs can still
  be limited by cached evidence availability and provider entitlements.
- AI outputs are evidence-cited and validated for schema/grounding, but are not human-verified
  investment theses. Live AI behavior is non-deterministic; offline fixture/replay tests do not
  establish live AI quality or predictive accuracy.
- Adversarial validation benchmarks measure agreement with frozen materiality labels, not real-world
  predictive accuracy. Live adversarial falsification beyond the frozen/held-out benchmarks remains
  an open evaluation priority.
- Competitive/moat and structural-disruption intelligence is deterministic extraction from the
  supplied evidence register and peer data; it never invents competitor names, market shares or
  disruption revenue/cost figures. Management/marketing assertions are separated from evidenced
  operational facts, and undisclosed dimensions remain explicit gaps.
- Company-specific adverse/favorable scenarios are deterministic joint stress cases, not
  probability-weighted forecasts. Growth, margin, reinvestment and terminal assumptions are
  challenged jointly, with parameters anchored to disclosed guidance/history where available and
  labelled explicitly as stress assumptions otherwise. Market counter-thesis break-evens are
  single-variable solutions compared against evidence-grounded ranges; no joint market-consistent
  path is forced when no plausible combination exists.
- The engine has no demonstrated predictive accuracy or excess-return claim. It is suitable for
  supervised research and analyst review, not unsupervised allocation or execution.

## Risk, covariance and portfolio accounting

- Covariance uses pairwise-complete monthly observations with shrinkage and proxies for
  thin-history names; proxies and correlation-floor stress assumptions are estimates, not
  guarantees. VaR/CVaR tail reliability is reported and can be limited by sample size.
- Historical performance can include reconstructed holdings history and hypothetical
  counterfactuals; these are labelled and are not actual investor results. FX attribution and
  local-return decomposition depend on recorded FX/market data coverage.
- Missing cash currency, broker reconciliation discrepancies, unknown tax lots/cost basis/snapshot
  dates and restricted/locked assets are disclosed and can feed material-unknown gates. Unknown tax
  is never assumed zero; snapshot dates are never treated as acquisition history.
- Multi-broker cash conservation forbids cross-broker funding and leverage; restricted/locked
  assets are preserved but not deployable. Corporate actions/ADS/FX transforms depend on verified
  source evidence.

## Macro, events and providers

- Macro/sector series may be stale, discontinued or frequency-mismatched; frequency-aware freshness
  is disclosed. Some sector operating-cycle or rotation conclusions are refused when valuation-cycle
  evidence is missing.
- Event legal/product applicability can remain unresolved when structured product/geography evidence
  is absent; such cases stay qualitative/assumption-only rather than numeric. Discovery-only news
  remains unverified until a primary source is acquired.
- Provider entitlements/free tiers have rate limits, missing fields and occasional outages; EIA/GDELT
  may require credentials or back off. ESEF/UK structured coverage is incomplete. Paid tiers are not
  assumed to solve coverage gaps.
- Equibles Free is a scarce shared allowance (100 requests/day including MCP, reset 00:00 UTC;
  Plus is 10,000/day; local automated budget defaults to 8,000/day, reserving ~2,000 for
  interactive use). Plus follow-up probes verified listings/identity selection, period statements,
  ATM programs, non-GAAP bridge, insider ownership, executive compensation, shareholder votes,
  IR news and valuation multiples; prices, intraday/options, screening and ETF/fund routes remain
  documented but unintegrated. Coverage is still incomplete: `XETR:RHM` profile resolved while its
  financial facts returned 404, RACE returned only five balance-sheet lines, and provider EV claim
  status `None` is preserved as unknown rather than zero.
- Equibles financial facts and period statements are filing-derived, not independent corroboration
  of SEC/ESEF facts. They can contain stale concept aliases (rejected for current actuals), provider
  share-count scale inconsistencies (inferred only when corroborated), mixed currency contexts
  (monetary facts rejected rather than risking TSM-style TWD/USD mixing), and disagreements with
  existing packages. Statement fills occur only for missing canonical metrics; income/cashflow fills
  require verifiably annual periods, lease duplicate-row sums are explicitly disclosed as a possible
  overstatement, and existing authoritative values are never silently overwritten or averaged.
  Absence of a preferred/minority-interest line is not verified zero; only an explicit reported zero
  (such as MCD's preferred-stock disclosure) produces `verified_zero`.
- Equibles dividends do not label special dividends; only regular monthly/quarterly/semiannual
  cadences feed the existing distribution DPS/yield path (annual cadence only as a fallback when no
  annual DPS basis exists), filing-derived interim/anchor values win on overlap, and observed history
  is never extrapolated as a future commitment. Provider absence in the requested window is not
  verified non-payer evidence. Analyst-estimate pages and valuation multiples are fetched only
  post-freeze; revenue/EPS comparisons are withheld on basis, currency, period or staleness
  mismatch, and per-row estimate revisions appear only when previous-capture evidence exists.
  Transcript pagination is bounded to three pages over the first 200-turn page and remains
  management testimony, not verified fact. Non-GAAP adjustment labels recurring across periods are
  highlighted without equating adjusted earnings with cash economics; debt/ATM/governance data is
  material only where the underlying filing coverage is disclosed, and authorizations or partial
  instrument schedules are never treated as executed capital allocation or absence of risk.
- Non-SEC primary listings resolved through Equibles can produce canonical financial packages via
  `acquire_financials`/peer research (Hermès FR ISIN resolves to `XPAR:RMS`, Leonardo IT ISIN to
  `MTAA:LDO`), but full `invest analyze` remains SEC/ESEF-filing-centric for ordinary shares; clearly
  labelled partial research is retained where filing evidence is unavailable.
- Offline testing cannot prove live provider or live AI quality; those require controlled live
  acceptance with explicit cost and scope.

## Development and repository boundaries

- Shared caches and private portfolio reports are gitignored and must be preserved; cold-start
  experiments require a fresh scoped directory. Offline replay never mutates shared caches.
- Historical audits were removed from the working tree to reduce clutter; use Git history for
  provenance. Do not reintroduce generated reports/acceptance outputs as production dependencies.
