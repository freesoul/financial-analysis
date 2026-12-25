# Milestone 7.5.2B — Financial Reconciliation, Capital Claims and Valuation Readiness

## Mission
Improve financial statement reconciliation, missing observation recovery, capital-claim identification/verification,
accounting interpretation, economic materiality, valuation input completeness and consistency between financial
readiness, valuation publication and portfolio eligibility, using existing recorded financial evidence and targeted
free public primary-source acquisition where genuinely needed.

Starting point (verified 7.5.2 final pass): 47 research-eligible issuers; 44 annual statements; 41 basic-ready;
39 historical-cash-flow-ready; 88.57% NAV basic-ready; 87.58% NAV cash-flow-ready; 4 independently reconciled;
0/38 conventional FCFF-ready; 1/6 specialized-ready; 10 publishable valuations; 0 allocation-eligible.

## Constraints and economy
- Branch `feat/financial-reconciliation` from main including accepted corrections through `bd8e5d2`.
- Reuse existing financial acquisition, normalization, claim-bound, reconciliation and valuation eligibility architecture;
  no new financial acquisition engine, valuation framework, evidence registry or portfolio optimizer.
- No Milestone 7.5.3/7.5.4/8; no new optimization methodologies; no broker changes/trading/live sync.
- Maximum live AI spend €0.25; prefer €0; deterministic calculations and recorded documents first; no AI to verify
  deterministic arithmetic; targeted free public primary acquisition allowed.
- Component-level workflow: frozen documents, isolated production functions, targeted tests, one full offline suite at
  acceptance, preserve caches and private artifacts. Distinguish INSPECT / VALIDATE / RECOMPUTE / ACQUIRE.
- Do not increase readiness by weakening safeguards; do not require every issuer to receive a publishable valuation.

## Work packages
- **WP1 authoritative readiness matrix:** verify the 7.5.2 blocker figures for all 47 issuers; per issuer/material
  observation establish applicability, public disclosure, acquisition, extraction, normalization, accounting scope,
  verification status, readiness blocker and valuation effect; classify root causes; private issuer matrix +
  sanitized aggregate counts/NAV-weighted results; marginal/combined readiness improvement by blocker category.
- **WP2 ten publishable valuations vs zero FCFF-ready:** trace ADBE, AMZN, ASML, AVGO, GOOG, MU, NFLX, NVDA, MSFT, META
  through source → package → completeness → reconciliation → claims → forecast inputs → methodology → validation →
  publication → expected return → allocation; reconcile differing reconciliation definitions across
  `statements/inline_statements.py`, `analysis/eligibility.py`, `analysis/revalidation.py`, `analysis/reliability.py`;
  distinguish reporting problem, methodology difference and eligibility defect; no blanket revoke/preserve;
  methodology-specific requirements through shared financial evidence.
- **WP3 independent liabilities:** recover disclosed total liabilities from balance sheets, filing-specific inline XBRL,
  Company Facts, company-specific/IFRS concepts, calculation/presentation relationships, notes; hierarchy
  A direct independent reconciliation; B independent component reconstruction; C independently corroborated derivation;
  D identity-only derivation; E inconsistent/unresolved. Never call identity-only independent; separate independent
  balance-sheet verification from method-specific financial sufficiency.
- **WP4 non-circular reconciliation:** balance sheet (assets/liabilities/equity, current/non-current, NCI, temporary/
  redeemable equity, financial debt, leases), income statement (revenue/COGS/gross profit/opex/operating income/interest/
  pretax/tax/net income/attributable earnings), cash flow (operating/investing/financing/FX/restricted cash/other/
  beginning-ending cash), cross-statement checks (net income/CF start, cash across statements, D&A, capex, interest,
  equity changes); compatible definitions only; provenance lineage prevents self-validation; tolerances from precision/
  rounding/materiality; signed residuals/relative differences/materiality/unresolved causes; no plugs.
- **WP5 minority/NCI:** investigate sources (balance sheet, equity statement, income attribution, ownership/acquisition
  notes, NCI/redeemable NCI disclosures, extensions); statuses explicit reported/zero; wholly owned evidence; included in
  consolidated equity; parent vs total equity; redeemable NCI; immaterial bounded; unresolved; economic treatment
  (deduct once where enterprise value includes minority cash flows; book vs economic basis; no inferred zero from absent
  standardized row; supported inapplicability acceptable).
- **WP6 preferred/senior equity:** distinguish authorized-but-unissued vs issued vs outstanding vs explicit zero vs
  redeemed vs liability-classified vs economically inapplicable vs unresolved; authorized shares are not an obligation;
  "no preferred issued/outstanding" disclosure is meaningful evidence; deterministic parsing first; targeted AI only if
  needed; avoid duplicate deduction with debt/diluted shares.
- **WP7 financial debt reconstruction:** short-term borrowings/commercial paper/revolvers/current maturities/non-current/
  bonds/notes/finance leases/convertible/financing subsidiaries/discontinued ops; distinguish total liabilities vs
  financial debt vs operating liabilities vs leases vs net debt vs debt-like vs bank operating liabilities; never
  substitute total liabilities; prevent double-counting subtotal/components; financing-subsidiary scope/methodology;
  reconcile maturity tables/notes/balance sheet/interest/financing flows; preserve gross and net debt; investigate
  inconsistencies.
- **WP8 cash/investments/non-operating assets:** cash/restricted cash/short-term investments/marketable securities/
  long-term non-operating/equity-method investments; distinguish combined concepts, separately disclosed securities,
  operating cash needs, restricted cash, operating financial assets, excess cash, assets already in operating flows;
  prevent duplicate additions; no all-cash-as-excess; banks different; investigate whether unresolved ST investments are
  included elsewhere.
- **WP9 leases/debt-like:** US GAAP operating/finance, IFRS 16, lease expense in operating costs/reclassified; debt
  including leases; consistency of operating income/forecast/reinvestment/discount-rate/bridge; no double deduction;
  other obligations (pension deficits, ARO, environmental, deferred payments, redeemable interests, senior claims) only
  with explicit economic/accounting mechanism; not every provision is debt.
- **WP10 claim assessment/materiality:** shared interpretation preserving identity/issuer/date/source/concept/currency/
  scale/scope/value/derivation/economic treatment/overlap/evidence strength/materiality/uncertainty; statuses
  directly verified/independently derived/explicitly zero/economically inapplicable/included elsewhere/evidence-bounded
  immaterial or material/missing unresolved/conflicting/stale; audit 15% equity threshold across individual/aggregate
  claims, publication, confidence, expected return, eligibility; evaluate EV share, common equity share, per-share,
  valuation range, expected return, investment conclusion; no circular threshold; preserve conservative treatment of
  material unresolved liabilities; aggregate uncertainty/direction/overlap/shared exposures; report separately from
  forecast uncertainty.
- **WP11 unified readiness/publication semantics:** shared financial evidence assessment consumed by statement
  completeness, reconciliation, validation, claim bounds, valuation, publication, expected returns, portfolio
  eligibility, coverage reporting; distinguish basic research, historical cash-flow, independent reconciliation,
  enterprise valuation, common-equity bridge, specialized valuation, diagnostic valuation, publication eligibility,
  company-specific expected return, allocation eligibility. Conventional FCFF requirements (operating history/profit/
  taxes/reinvestment/cash-flow consistency/discount rate/EV/non-operating assets/financial claims/shares/currency),
  EV vs common equity; enterprise analysis may remain useful when common-equity claim unresolved; publication
  invariants (no authoritative common-equity publication with unbounded material bridge uncertainty; diagnostic distinct;
  no actionable portfolio input without compatible evidence; bounded immaterial may publish conditionally/authoritatively
  without purchase eligibility; preserve red-flag/manual-review; explain every discrepancy through named requirements and
  evidence).
- **WP12 specialized methodologies:** inspect six specialized issuers (2 banks, 4 REITs); banks: common equity, preferred,
  TCE, goodwill/intangibles, attributable income, diluted shares, regulatory capital, ROE/ROTE, provisions, NIM; bank
  funding vs industrial debt. REITs: reported FFO/AFFO, net-income reconciliation, maintenance capex, property operating
  income, occupancy, debt, preferred, NCI, shares/OP units; official earnings releases/supplementals/exhibits/notes;
  do not assume XBRL FFO/AFFO; no manufactured AFFO; validate availability independently of multiples/cap rates; attempt
  targeted recovery for existing REITs; demonstrate at least one real primary-source FFO/AFFO extraction/reconciliation.
- **WP13 isolated components:** total liabilities, financial liabilities, balance-sheet reconciliation, minority,
  preferred, financial debt, cash/investments, lease treatment, claim applicability/materiality, aggregate uncertainty,
  financial readiness, enterprise-to-equity bridge, specialized readiness, publication eligibility, expected-return
  eligibility; existing scripts/dev.py/production functions; no parallel calc in dev utilities; illustrative stages
  financial-reconciliation, capital-claims, equity-bridge, reit-financials; demonstrate frozen input, function, expected/
  actual result, source evidence, time, external calls (0), AI cost.
- **WP14 mandatory regression/metamorphic tests:** 24 hand-solvable cases listed in the milestone brief (direct liabilities,
  component reconstruction, identity-only cannot self-verify, missing ≠ zero, authorized unissued preferred no deduction,
  outstanding preferred reduces equity, minority deducted once, parent vs consolidated scope, subtotal not double-added,
  absent debt not replaced by liabilities, combined cash/investments not double-counted, restricted cash not excess,
  leases not double-deducted, stale not override current, multiple immaterial aggregate material, increased unresolved
  liabilities cannot increase conservative equity, currency translation, wrong scale rejected, unbounded material blocks
  publication, justified immaterial keeps disclosure, missing eligibility status not authorization, bank no capex,
  REIT appropriate evidence, isolated=production); do not encode expected real valuations as production logic.
- **WP15 real accuracy:** representative US tech, capital-intensive manufacturer, foreign IFRS, cross-listed, material
  NCI, preferred/explicitly unissued preferred, bank, REIT; existing recorded primary documents first + targeted missing
  notes/exhibits; independently verify assets/liabilities/equity/debt/cash/investments/minority/preferred/leases/shares/
  common-equity bridge; reconstruct from primary observations without production calculation; improvements from better
  evidence/justified interpretation; avoid new expensive blind campaign.
- **WP16 portfolio acceptance:** apply corrected components to all compatible existing packages; same frozen snapshot/
  accounting basis; no full research rerun; one integrated offline coverage rebuild; before/after table including all
  requested metrics, issuer counts and applicable NAV-weighted denominators preserving research-eligible/conventional/
  specialized/total accounting NAV; JSON/Markdown agreement; attribute improvement to acquisition vs recovered
  observations vs extraction vs normalization vs reconstruction vs applicability vs materiality vs readiness logic;
  remaining blockers with root cause/issuers/NAV/public evidence/acquirability/expert judgment/future milestone;
  prioritize by financial impact.

## Acceptance objectives
Substantial improvement in independent reconciliation from genuine evidence; substantial reduction in unresolved
minority/preferred claims; material improvement in justified enterprise and common-equity readiness; explicit
reconciliation of all 10 publishable valuations with applicable readiness requirements; no unexplained contradictions;
no unsupported observations; no circular reconciliation; no material double counting; no regression in currency/identity/
point-in-time; independently testable accounting components; no weakened safeguards.
Aspirational where evidence supports: ≥70% applicable issuer NAV independently corroborated balance-sheet reconciliation;
≥80% applicable NAV adequately resolved financial debt/cash; ≥60% conventional operating-company NAV with sufficient
accounting evidence to attempt conventional enterprise/common-equity valuation (not forecasts/publication/recommendations).
Where unmet, establish actual cause; do not manufacture results.

## Deliverables
- `docs/02_development_plan/milestone_7.5.2b.md`
- `docs/audit/m7_5_2b_reconciliation.md`
- `docs/audit/m7_5_2b_capital_claims.md`
- `docs/audit/m7_5_2b_readiness_consistency.md`
- `docs/audit/m7_5_2b_financial_accuracy.md`
- `docs/audit/m7_5_2b_component_testing.md`
- `docs/audit/m7_5_2b_acceptance.md`
- machine-readable aggregates as useful; private issuer-level inventories in gitignored storage.
- update README, PROGRESS and existing component-testing guide.
- targeted component tests, independent numerical reconstructions, final full offline suite, ruff check/format changed
  files, pylint changed modules; report measured results/baselines; commit coherent WPs independently; push branch;
  do not merge main until reviewed.

## Priorities / stopping rules
1. Explain 10 publishable vs 0 FCFF-ready inconsistency. 2. Recover independent liabilities. 3. Resolve minority/preferred
claims. 4. Improve debt/cash/lease verification. 5. Consistent readiness semantics. 6. Specialized evidence. 7. Component
numerical correctness. 8. Portfolio improvements. Do not build abstractions/infrastructure/docs instead of work; no
repeated complete analyses; no unrelated research; continue alternative sources if one unavailable; preserve work and
prioritize highest-value blockers if prolonged; answer the nine completion questions at the end.
