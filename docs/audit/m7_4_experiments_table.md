# Milestone 7.4 — Integrated acceptance experiments (sanitized)

- As of: **2026-12-25**
- Mode: **offline cached research only** (no live network/AI calls; controlled fixtures labelled)
- Privacy: sanitized: percentages, NAV fractions, per-100k normalised wealth, counts, statuses and booleans only; no balances/quantities/accounts/tax lots
- Executable invariant failures: **0**

## Experiment results

| # | Scenario | Evidence | Selection / status | Key result | Invariant |
|---|---|---|---|---|---|
| 1 | current vs itself | real portfolio | do_nothing / withheld_insufficient_research | trades=0; turnover=0.0%; cost=0.0%; vol=7.8328%; net/100k=116157.63; company-specific=8; root-causes=6; equity_decline_20:loss=18.7082%,unresolved=0.0% | pass |
| 2 | no trading | real portfolio | do_nothing / withheld_insufficient_research | trades=0; turnover=0.0%; cost=0.0%; vol=7.8328%; net/100k=116157.63; company-specific=8; root-causes=6; equity_decline_20:loss=18.7082%,unresolved=0.0% | pass |
| 3 | existing policy | real portfolio | do_nothing / withheld_insufficient_research | trades=0; turnover=0.0%; cost=0.0%; vol=7.8328%; net/100k=116157.63; company-specific=8; root-causes=6; equity_decline_20:loss=18.7082%,unresolved=0.0% | pass |
| 4 | cached research only | real portfolio | do_nothing / withheld_insufficient_research | trades=0; turnover=0.0%; cost=0.0%; vol=7.8328%; net/100k=116157.63; company-specific=8; root-causes=6; equity_decline_20:loss=18.7082%,unresolved=0.0% | pass |
| 5 | budget limited incremental research | real portfolio | n/a / budget_exhausted | spent/€0.5=0.400671 | pass |
| 6 | strategic soft preference | real portfolio | do_nothing / withheld_insufficient_research | trades=0; turnover=0.0%; cost=0.0%; vol=7.8328%; net/100k=116157.63; company-specific=8; root-causes=6; equity_decline_20:loss=18.7082%,unresolved=0.0% | pass |
| 7 | strategic hard mandate | real portfolio | do_nothing / withheld_insufficient_research | trades=0; turnover=0.0%; cost=0.0%; vol=7.8328%; net/100k=116157.63; company-specific=8; root-causes=6; equity_decline_20:loss=18.7082%,unresolved=0.0% | pass |
| 8 | impossible mandate | real portfolio | do_nothing / infeasible | trades=0; turnover=0.0%; cost=0.0%; vol=7.8328%; net/100k=116157.63; company-specific=8; root-causes=6; equity_decline_20:loss=18.7082%,unresolved=0.0% | pass |
| 9 | restricted asset present | controlled | n/a / n/a | trades=0; restricted=3.8108%NAV,traded=False | pass |
| 10 | critical red flag present | controlled | n/a / n/a | recorded | pass |
| 11 | manual review security | real portfolio | do_nothing / n/a | manual-review=67,traded=0 | pass |
| 12 | missing company valuation | real portfolio | n/a / n/a | company-specific=8 | pass |
| 13 | diagnostic only valuation | controlled | n/a / n/a | recorded | pass |
| 14 | price only vs total return incompatibility | controlled | do_nothing / withheld_incompatible_return_bases | incompatible_withheld=True | pass |
| 15 | unknown material tax liability | controlled | do_nothing / feasible_do_nothing | trades=0; vol=4.74%; net/100k=143562.93; tax_unknown_flag=True | pass |
| 16 | high transaction costs | controlled | do_nothing / feasible_do_nothing | trades=0; vol=11.759%; net/100k=161051.0; high_cost_net_lower=True | pass |
| 17 | multi broker funding restriction | controlled | do_nothing / feasible_do_nothing | trades=0; vol=7.109%; net/100k=170411.97; unfunded_buys=1 | pass |
| 18 | cash only deployment | real portfolio | do_nothing / withheld_insufficient_research | trades=0; turnover=2.2121%; cost=0.0%; vol=7.3512%; net/100k=115107.52; company-specific=8; root-causes=6; equity_decline_20:loss=18.7082%,unresolved=0.0%; real_cash_target_delta=0.0567,controlled_cash_trades=1,controlled_contrib_trades=1,real_perm_blocked_trades=0 | pass |
| 19 | withdrawal requiring liquidity | real portfolio | do_nothing / withheld_insufficient_research | trades=0; turnover=0.0%; cost=0.0%; vol=7.8328%; net/100k=116157.63; company-specific=8; root-causes=6; equity_decline_20:loss=18.7082%,unresolved=0.0% | pass |
| 20 | increased equity correlations | real portfolio | do_nothing / withheld_insufficient_research | trades=0; turnover=0.0%; cost=0.0%; vol=16.3918%; net/100k=116157.63; company-specific=8; root-causes=6; equity_decline_20:loss=18.7082%,unresolved=0.0%; baseline_vol=7.8328%,stressed=16.3918%,floor=0.85 | pass |
| 21 | interest rate shock | real portfolio | do_nothing / withheld_insufficient_research | trades=0; turnover=0.0%; cost=0.0%; vol=7.8328%; net/100k=116157.63; company-specific=8; root-causes=6; rates_up_100bp:loss=0.0%,unresolved=38.2746%; shared-factor-scenarios=1; loss=0.0%,unresolved=38.2746% | pass |
| 22 | commodity shock opposing exposures | controlled | n/a / n/a | losers=1,gainers=1,gross_gain=0.2675%,net_loss=-0.122% | pass |
| 23 | currency shock | real portfolio | do_nothing / withheld_insufficient_research | trades=0; turnover=0.0%; cost=0.0%; vol=7.8328%; net/100k=116157.63; company-specific=8; root-causes=6; eur_depreciation_10:loss=-2.8024%,unresolved=0.0%; EUR-dep loss=-2.8024%,EUR-app loss=2.2929%,opposes=True | pass |
| 24 | material concentration limit | real portfolio | do_nothing / infeasible | trades=0; turnover=0.0%; cost=0.0%; vol=7.8328%; net/100k=116157.63; company-specific=8; root-causes=6; equity_decline_20:loss=18.7082%,unresolved=0.0%; position_limits=enforced,constraints={'enforced': 4, 'not_applicable': 10, 'partially_enforced': 2} | pass |
| 25 | changed company filing | real portfolio | n/a / n/a | refreshed_selected=1/55,unchanged_depths=54 | pass |
| 26 | price only refresh | real portfolio | n/a / n/a | affected=8,unaffected=7,reanalysis=['ai_role:adversarial_review'] | pass |
| 27 | repeated identical analysis | real portfolio | do_nothing / withheld_insufficient_research | trades=0; turnover=0.0%; cost=0.0%; vol=7.8328%; net/100k=116157.63; company-specific=8; root-causes=6; equity_decline_20:loss=18.7082%,unresolved=0.0%; deterministic_replay=True,ai_calls_repeated=0 | pass |
| 28 | deliberately incomplete research | real portfolio | do_nothing / withheld_insufficient_research | trades=0; turnover=0.0%; cost=0.0%; vol=7.8328%; net/100k=119328.79; company-specific=0; root-causes=2; equity_decline_20:loss=18.7082%,unresolved=0.0%; company_specific=0,generic_weight=1.0 | pass |

## Executable invariant failures

None — all required invariant assertions passed.

Notes:
- Controlled fixtures are deterministic, labelled, and use no private balances.
- Private absolute balances, quantities, account ids and tax lots are excluded from this artifact.
