# Milestone 7.5.6 — Acceptance report

**Analytical cutoff:** 2026-12-26T19:20:00Z. **Milestone AI budget:** €5.00 incremental
(persistent ledger; actual incremental spend €1.7293, 34.6% of budget).
**Baseline:** `docs/audit/m7_5_6_baseline.md` (frozen private baseline under
`.cache/rebuild/portfolio/m7_5_6/baseline/`). **Final private integrated report:**
`.cache/reports/portfolio/7_5_6/` (portfolio-analyze JSON/MD/XLSX, conditions.json,
investment_research_dossier.md/json, company_reports/*.md).

## 1. Before/after capability table

| Capability | Baseline | Final | Target |
|---|---:|---:|---:|
| Research-eligible operating issuers | 47 | 47 | — |
| Full research documents | 10 (21.3%) | **21 (44.7%)** | ≥20 |
| Statements-only / missing documents | 34 / 3 | 23 / 3 | — |
| Usable financial statements | 41 (87.2%) | 41 (87.2%) | preserve |
| Guidance evidence issuers | 11* | **18*** | ≥18 |
| Management / governance evidence | 10 | 21 | — |
| Business-model evidence | 10 | 21 | — |
| Independent forecast | 10 | 21 | — |
| Peer comparison | 10 | 20 | — |
| Intrinsic / independent valuation | 10 | 16 | — |
| **Publishable valuations** | **5 (10.6%)** | **12 (25.5%)** | ≥12 |
| **Publishable share of research-eligible NAV** | **23.10%** | **50.34%** | ≥50% |
| Company-specific expected return | 5 | 12 | — |
| **Allocation eligible** | **0** | **0** | no forced relaxation |
| **Quantified economic dependencies** | **10 (21.3%, 46.3% NAV)** | **21 (44.7%, 65.2% NAV)** | ≥18, ≥50% NAV |
| Incorrect business classifications | 4 reported (8 labels wrong) | **0** | 0 |
| Publishable expected-return bound inconsistencies | 1 | **0** | 0 |
| Primary root causes (sum 47) | mgmt evidence 34, claims 5, specialised 4, missing research 3, provider 1 | mgmt evidence 23, specialised 9, unresolved claims 8, missing research 3, material red flags 2, economic validation 1, provider 1 | improve honestly |

*Guidance baseline 11 includes the six statements-only issuers whose guidance evidence was
acquired/cached in 7.5.5; final 18 includes 11 newly converted documents plus the preserved
7.5.5 free-acquired evidence overlay (two additional statements-only issuers; production report
without the overlay counts 16). No figure is fabricated or inferred without primary evidence.

## 2. Financial defects discovered and corrected

1. **False automotive/off-topic classifications** from all-evidence keyword matching including
   the shared Section 232 automobile-tariff condition event and `shipments`→automotive; legacy
   rule precedence; shared-condition leakage; accounting-policy/risk fragments; channel mentions
   (selling syrup to restaurants) misclassifying a beverage company as restaurant; restaurant
   operator vs customer; e-commerce/fintech precedence; REIT tenant-industry tables triggering
   consumer staples; equipment supplier vs chip foundry; brand/premium vs luxury. Repaired
   scoped-evidence classification, affirmative signals, canonical derivation, conflict downgrade
   to unclassified, canonical emission in `research.business_model`, accounting fallback
   safeguards, and in-memory reconciliation of cached documents. See
   `m7_5_6_classification_repair.md`.
2. **Withheld valuations from unresolved capital claims** despite issuer evidence already in
   cached annual reports/companyfacts (ASML/AMZN/AVGO preferred wording, table-wrapped "none
   issued", MSFT/META out-of-statement mentions, stale companyfacts zeros, NCI blocked by
   `equity_including_nci`); absence could be mistaken for zero and peer estimates could have
   been treated as publishable bounds. Repaired evidence patterns, scope/currency/period checks,
   redeemable/mezzanine conflict checks, explicit-zero vs corroborated-absence distinction,
   provenance and issuer-specific corroboration. Added claimant revaluation before unlock with
   production double-count policy. See `m7_5_6_claims_and_returns.md`.
3. **Expected-return bounds used mixed convergence assumptions** (central partial 0.5 vs bull
   full 1.0, bear clipped to central), producing Netflix expected −3.6979% above upside −5.5526%.
   Repaired same-convergence value-uncertainty bounds, explicit refusal of inversions and
   non-ordered contraction shocks; negative-terminal-price refusal; integrated headline carries
   semantics/refusal/cap status. New Netflix triple ordered (−5.80%/−3.70%/−1.76% in rebuilt
   report; direct hand reconstruction −6.1746%/−3.6979%/−1.4526%).
4. **Missing distribution evidence**: all expected returns were price-only even for dividend
   payers/non-payers/special payers; no provenance or state distinction. Added deterministic
   distribution evidence extraction and four-state classification with conditional hold-current
   DPS, issuer-policy gating (analyst prose rejected), special-dividend exclusion, split/ADS/FX
   handling, buyback non-double-counting, reconciliation/limitation labels, and strict
   cutoff/current-evidence rules. See `m7_5_6_claims_and_returns.md`.
5. **Unvalidated adversarial severity and truncated reviewer context**: raw AI highs blocked by
   default; prompt JSON sliced at 20,000 chars lost assumptions/evidence (live KO reviewer said
   "No forecast assumptions supplied"). Repaired deterministic validation (evidence/period/
   scope/denominator/active-model corroboration, duplicate strongest retention, resolved
   corrections, credible-unresolved manual review, zero-challenge support) and bounded
   per-section prompt context. See `m7_5_6_adversarial_validation.md`.
6. **Missing actionable eligibility explanations** and conflated publication/allocation
   dimensions. Added `decision_dimensions`, per-blocker categories, why-it-blocks and minimum
   additional evidence, carried into action permissions/security assessment.
7. **Statements-only full-research conversion gaps** found and repaired generically: guidance
   release evidence not merged into full `analyze` (KO guidance 1→29 commitments); peer basket
   `None` crash; revenue labels "Net operating revenues" missing; resolved-definition conflict
   blocking forecasts; share-count facts already in millions double-divided by 1e6 (MCD
   per-share 798m→284.83); missing pretax/cash-tax forecast anchors derived from accounting
   identity when absent; short-term-investments/marketable-securities corroborated absence;
   "shareowners' equity" wording; table scale/percent/duplicate columns/segment matching/
   consolidated-pair handling; conditions freshness frequency-aware (monthly first-of-month not
   falsely stale), ALFRED vintage queries, expanded sector operating series and explicit
   rotation-readiness gate; date-only portfolio cutoff including same-day analyses; string
   confidence metadata crashes; misleading claim-bridge report wording.

## 3. New material financial information acquired

Free production acquisition (SEC filings/companyfacts/earnings releases, FRED/ALFRED, market/FX,
peer data) ran before paid inference with zero paid AI (see
`m7_5_6_company_research_experiment.md`). Cached files grew across every cohort issuer (e.g.
VICI 25→415, TSM 87→333, AEM 172→410, NOV 177→423, RACE 365→553, MELI 339→551, UNH 179→381,
DG 173→383, O 379→563, KO 192→462, MCD 207→443, MC 165→425). Primary SEC earnings-release
guidance evidence supplied 97 evidence records / **223 structured commitments** across all 11
converted issuers (previously absent from statements-only documents); macro refresh requested the
full production FRED/ALFRED set (missing 0; only AMTMNO remained stale at the cutoff); sector
operating indicators now available for 10/11 sectors (Information Technology insufficient with
one indicator), sector rotation conclusions explicitly refused without valuation-cycle evidence.

## 4. Companies converted from statements-only to full research

Eleven of twelve frozen cohort issuers converted to usable full research documents (21 total
full-research documents overall): **KO, MCD, MELI, NOV, AEM, RACE, TSM, VICI, O, UNH, DG**.
MELI, NOV, AEM, RACE, TSM, VICI, DG returned `conditional_valuation` full documents with
diagnostic valuations and explicit blockers; O and UNH returned partial CLI status but produced
usable documents; KO and MCD are complete and publishable. **MC failed** because cached
statements lacked revenue and operating income; the failure is documented without fabricating a
model or report. Eleven reports were read against their source data (see
`m7_5_6_financial_quality.md` / `report_reading_part*.md`). Cohort share: 13.19% of
research-eligible NAV / 44.9% of statements-only NAV at freeze. Live cost €1.7293 ledger
incremental (13 attempts, 160 calls, 2,431.6 s); free preflight and offline work cost €0.

## 5. Valuation and expected-return improvements

Publishable valuations **5 → 12** (23.10% → 50.34% of research-eligible NAV): five previously
withheld full-research docs unlocked by issuer claim evidence at unchanged intrinsic values after
revaluation checks (ASML 411.55, MSFT 373.39, AMZN 119.77, AVGO 157.47, META 498.31), plus KO
(60.49 vs price 94.07, −35.7% diagnostic/expected comparison) and MCD (284.83 vs 287.03). Four
additional diagnostic-only valuations exist (e.g. TSM, MELI, RACE, DG) but are withheld from
publication by explicit gates. Expected returns now cover 12 publishable issuers with ordered
bounds; all publishable expected-return triples satisfy downside ≤ central ≤ upside (baseline
violation fixed). Distributions distinguish payers with conditional hold-current DPS (GOOG 0.83,
META 2.10 from interim continuity; NVDA 0.04, MSFT 3.64, ASML 7.012, AVGO 2.60, MU 0.53), verified
non-payers (NFLX/AMZN/ADBE), and missing/insufficient evidence (e.g. TSM/MELI payers with stale
annual or no interim continuity stay price-only; AMZN/NFLX/ADBE zero-yield verified state is
distinct from missing). Independent numerical verification of 9 companies (90 checks: 76 pass,
14 warning, 0 fail) confirms forecast/terminal/EV/bridge arithmetic to floating-point precision
and perturbation directions; warnings document TSM annual/ADS/FX and distribution evidence,
MELI/AEM ADS fallback, ASML TTM/debt reconciliation, and specialised refusals. No share counts
or distributions were double counted; buybacks are not added as yield.

## 6. Genuine vs unjustified adversarial challenges

Domain adjudication of 25 recorded challenges on the five original publishable docs: 1 genuine
blocking high (NFLX content cash spending), 12 medium, 1 unsupported (NVDA peer margin), 4
resolved/stale, 7 manual-review sensitivities. After repair production revalidation retains NFC's
single blocking high and routes the remaining concerns to credible-unresolved manual review;
allocation eligibility remained 0. Held-out independent domain-labelled benchmark (24 contexts,
25 occurrences): 11/11 blocking-high precision/recall, 0 FP/FN, category/duplicate/no-challenge
agreement 1.00, 11/11 expected blockers routed to blocking/manual review, 13/13 nonblocking
unblocked. Original training fixture exhibits 1 TP and 11 legacy-label false negatives after
domain adjudication exposed financially ambiguous original labels; fixture is preserved and the
limitation is reported rather than hidden. Zero AI was spent on benchmark runs.

## 7. Actual allocation blockers

Allocation eligibility remains **0/47** (as in baseline; no forced relaxation). The 12
publishable valuations are blocked by separate manual-review/risk gates: adversarial credible
highs (e.g. NFC remains high 1 plus credible-unresolved counts), red-flag coverage insufficient
(NFC, ADBE), inadequate peer sample (NFC, MCD), high model uncertainty (ABEC, MSF, Micron),
reconciliation warnings/low financial-data quality (MSF, AVGO), and conditional valuation
statuses for the 8 new withheld documents (unresolved priority claims, insufficient specialised
inputs, economic validation failures such as MC/TSM/NOV). Every blocked issuer carries structured
blocker categories and minimum additional evidence in the private report; none is marked healthy
or allocation-eligible. Publication, risk review, expected-return availability and allocation
are distinct dimensions.

## 8. Changed investment conclusions and examples

- KO changed from statements-only to complete publishable full research: branded beverage
  economics, 29 guidance commitments, 4 dependencies (2 quantified), valuation 60.49 versus
  market 94.07 (−35.7% diagnostic margin) and negative expected return; thesis is a high-quality
  cash-generating franchise priced above modelled value, counter-thesis/risk items explicit.
- MCD became publishable only after deterministic claim/accounting/share-anchor fixes: restaurant
  franchise economics, 16 guidance commitments, valuation 284.83 vs 287.03 (~flat), negative
  equity and dividend/FCF coverage flagged, manual review maintained.
- NFLX bound inversion corrected; distribution state verified non-payer; allocation remains
  blocked by the one retained genuine high challenge plus peer/red-flag coverage.
- ASML/MSFT/AMZN/AVGO/META valuations unlocked publication with unchanged intrinsic values and
  explicit claim-bridge reconciliation; previously they were withheld solely by claim-evidence
  gaps.
- Eight new conversions remain explicitly withheld/conditional (e.g. VICI/O REIT AFFO/NOI
  assumptions missing; UNH insurer normalized ROE/growth missing; AEM commodity inputs missing;
  NOV economic validation failure; TSM/MELI/DG unresolved claims/reconciliation/quality), so no
  conclusion of undervaluation is forced. No new purchase/allocation recommendation is generated.

## 9. Remaining financial-data limitations

- MC (and advisory-bank coverage generally): cached primary statements lacked revenue/operating
  income; specialised advisory template not present; generic refusal is correct.
- Specialised named-assumption wiring for REIT AFFO multiple/NOI cap rate, insurer normalized
  ROE/growth and commodity normalized price/volume/cost/royalty remains incomplete; those
  documents correctly refuse publication of point estimates.
- Claims recovery for new conversions leaves 8 documents withheld (short-term investments, lease
  claims, preferred/minority); peer statistical estimates remain sensitivity only and absence is
  never treated as verified zero.
- Report reading found extraction/consistency limitations: some guidance rows have scale/period
  anomalies (e.g. UNH, DG), operating KPIs/segment pairs are sparse or fragile, some risk/claim
  bridge wording was corrected in reports but legacy cached narrative can retain stale
  references, RACE remains labelled industrial manufacturer (imprecise vs luxury auto), governance/
  ownership evidence is thin, and some diagnostic valuations are non-publishable.
- Macro has one stale series (AMTMNO) at cutoff and sector valuation-cycle fundamentals are not
  integrated; rotation conclusions are explicitly refused. No operating leases are treated as
  EV debt (policy documented); finance-lease/debt scope and FX/ADS translation remain material
  limitations for foreign issuers.
- Independent verification warnings (14) are documented; no fabricated fills were used.

## 10. AI calls, costs and execution times

Incremental ledger **€1.7293** (baseline ledger 3.9411 → final 5.6704; €3.2707 remaining of €5.00); wrapper usage estimate sum €1.8085; 160 calls across 13 live attempts (2,431.6 s wall time;
KO rerun cost €0.0096 after cache warming; failed MC cost €0.1440). Average ≈€0.16 per usable new
conversion including failed/rerun work. Per-ticker depth was standard; no model downgrade, no
parallel duplicate pipeline, no paid AI in preflight/offline report rebuild/benchmarks/tests/
verification. Full table and cost/value analysis: `m7_5_6_cost_benefit.md`.

## 11. Verification and commits

- **Tests:** full L4 `scripts/run-tests.sh -j 8` — **201 modules OK** (202.9 s); milestone
  component runner 5 work-package groups + benchmark — all OK; changed Python files `ruff check`
  and `ruff format --check` clean (51 files); pylint changed production modules 9.91/10
  (unfiltered; style/complexity/duplicate-code warnings, including pre-existing complexity;
  functional issues found during review fixed); targeted inspection of commit diffs.
- **Independent financial review:** domain expert benchmark adjudication and methodology review;
  WP15 report reading across all 11 converted reports; WP16 independent arithmetic verification
  (9 companies, 76 pass/14 warn/0 fail) and perturbation/irrelevance tests; full results in
  `m7_5_6_financial_quality.md` and referenced fixtures/scripts.
- **Offline replay:** final integrated report/dossier rebuilt with `INVEST_OFFLINE=1` (0 AI
  calls) and reproduces capabilities; report/dossier in `.cache/reports/portfolio/7_5_6/`;
  private snapshots/hashes under `.cache/rebuild/portfolio/m7_5_6/`.
- **Committed work packages:** WP1 classification; WP2/3/4 claims, bounds, distributions and
  reporting integration; WP5-7 adversarial validation/explanation/benchmark; WP8-11 operating
  economics, conditions/dependency refresh and controlled cohort experiment; audit docs and
  component-testing evidence. Commit messages/hashes are in the repository Git history.

## 12. Honest readiness verdict

**Conditionally ready for supervised investment research; not ready for autonomous
valuation-driven allocation.** All aspirational coverage targets were met on the verified
offline report (21 full-research documents ≥20; 18 guidance issuers ≥18; 21 quantified-dependency
issuers with 65.2% NAV ≥18/≥50%; 12 publishable valuations ≥12; 50.34% publishable NAV ≥50%;
0 classification issues; 0 bound inconsistencies), while allocation eligibility remains honestly
0 and every publishable name retains a documented manual-review/risk blocker. The largest
remaining financial-quality risks are specialised-model input wiring (REIT/insurer/commodity),
new-conversion claim evidence, MC's missing statement data, and report-extraction inconsistencies
(guidance scale/KPI anomalies); these are recorded rather than hidden. No automated investment
decision should rely on these outputs without human review; live-AI falsification and holdout
benchmark limits remain as stated.
