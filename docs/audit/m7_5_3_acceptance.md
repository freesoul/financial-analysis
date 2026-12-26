# Milestone 7.5.3 WP20–WP21 — Portfolio coverage and acceptance

> **Correction note (Milestone 7.5.3.1 WP1.1):** Operating-driver-only valuations in 7.5.3 equalled
> the **historical baseline**, while guidance-only valuations equalled the **combined** valuation.
> The four 7.5.3 valuation changes were guidance-driven; independent operating-driver-only
> contribution was zero. See `m7_5_3_1_valuation_decomposition.md` and
> `m7_5_3_1_acceptance.md` for the corrected decomposition, independent forecasts and updated
> acceptance results. Historical counts below are preserved as originally reported.

Mode: final offline coverage + independent benchmarks; **0 additional live AI calls / €0** (maximum
allowed €1; reserve unused). Public SEC/issuer documents were acquired once into existing permitted
per-ticker caches and replayed offline. Machine-readable: `m7_5_3_acceptance.json`,
`m7_5_3_portfolio_coverage.json` (private issuer rows in `.cache/audit/`), `m7_5_3_*.json`.

## WP20 — Portfolio-wide coverage (47 research-eligible issuers)

44 analysis documents were loaded/revalidated (the remaining 3 rows have no compatible analysis
artifact and stay counted in the denominator); cached operating-filing and governance acquisition was
applied to the 10 highest-NAV material issuers, per the prioritisation rule. Weighted denominator uses
existing private portfolio values only in gitignored `.cache/audit/`; public JSON reports percentages.

| Coverage stage | Issuers / 44 (or stated) | NAV-weighted % | Observation |
|---|---:|---:|---|
| Information available (statements/evidence) | 44 / 44 | 94.54% | documents loaded for 44 of 47 research-eligible rows |
| Operating KPIs interpreted | 11 / 44 | 50.65% | 21 drivers across 44 loaded; 25% issuer coverage |
| Guidance documents acquired (top-10 material) | 3 issuers / 68 docs | — | TSM guidance newly recovered; existing 8-issuer acquisition audit 109 docs |
| Guidance interpreted (base evidence + top-10 cache) | 6 / 44 | 30.67% | 117 commitments on portfolio artifacts; 8/8 benchmark issuers audited separately |
| Capital allocation interpreted | 44 / 44 | 94.54% | multi-year table available wherever history exists |
| Management evidence available/interpreted | 11 / 44 | 50.65% | governance acquisition on 6 issuers; category coverage 18/36 |
| Operating evidence incorporated into forecast | 2 / 44 | 12.29% | top-10 material only measured with full attribution; 4 benchmark businesses demonstrated |
| Operating evidence affecting valuation | 2 / 44 | 12.29% | TSM/NFLX in top-10; plus ADBE/ASML in component audit = 4 real businesses |
| Allocation eligibility | 0 before → 0 after | 0% | no restriction weakened |

Baseline stored research artifacts had 0 operating drivers/guidance in the loaded statement-oriented
documents; recomputation now identifies 11 issuers with drivers and 6 with interpreted guidance from
existing evidence (plus cached top-material acquisition). The 47-issuer portfolio remains dominated by
statements-only tools/artifacts: only a small subset has full research evidence, which is the primary
limit on portfolio usefulness.

### WP1 eligibility correction (preserved)

Peer-bound correction changed publishable valuations from **7 / 47 (30.43% NAV)** to **5 / 47
(23.10% NAV)**: ADBE, GOOG, MU, NFLX, NVDA remain; AMZN and AVGO are honestly withheld because
minority-interest claims are unbounded without issuer-specific corroboration. Authoritative expected
returns 7 → 5; allocation eligibility 0 → 0. No safeguard was weakened.

## WP21 — Acceptance targets vs actual measured results

| Objective | Result | Status |
|---|---|---|
| ≥80% accessible material operating KPI observations recovered | 56 observations / 14 issuers (12/14 identified); no independently labelled accessible KPI denominator; legacy 13/17 heuristic not comparable | **Not established** (public disclosure + single-period definition depth + missing independent KPI labels) |
| ≥90% guidance recall | Independent 79-example benchmark: **53/53 = 100%**; heldout 100%; legacy 8 issuers all have current guidance (8/8) | **Met** |
| ≥95% guidance detection precision | **53/53 = 100%** detection precision; zero false-positive examples; heldout 100% | **Met** |
| ≥80% accessible material management evidence in applicable categories | Governance flags 18/36 = 50.0% across 6 reacquired issuers (legacy 13/28 = 46.4%); insider/pledging missing | **Missed** (public/insider acquisition unavailable; remaining unknown) |
| Material improvement over 39.4% forecast integration | Explicit artifact-criteria re-evaluation **24/33 = 72.7%** (model 7/8, drivers 8/8, investment 3/9, valuation 6/8) | **Met** relative to declared criteria; specialised inputs missing |
| ≥4 real businesses operating-driver-to-forecast transmission | 4 businesses (NFLX, ADBE, ASML, TSM) were guidance-driven in 7.5.3; **operating-driver-only = historical baseline** (zero incremental contribution). Corrected guidance-blind independent forecasts are reported in 7.5.3.1 | **Not met in 7.5.3** (driver-only path refused; guidance-driven results were mislabelled) |
| ≥3 real businesses traceable operating evidence affecting intrinsic value | The 7.5.3 changes (NFLX -49.4%, ADBE -17.4%, ASML +42.0%, TSM +16.4%) were guidance-only; operating-driver-only attributable change was 0. Corrected 7.5.3.1 independent valuation transmission is reported separately | **Not met in 7.5.3** (corrected in 7.5.3.1 for independent cases) |
| ≥3 historical management credibility reconstructions | NFLX (8 evaluated, 6 hits, cred 0.70), ADBE (6, 5 hits, 0.50), ASML (5, 4 hits, 0.714) with original vs revised and comparable actuals | **Met** |
| Zero known unsupported material numerical claims in audited cases | Guidance benchmark: 0/65 numerical errors; 1/65 period/full-interpretation miss; scale-mismatch guard added; independent inspection only | **Met within audited scope** |
| Zero detected future-information leakage | 0/79 benchmark items; future-dated probe 0 commitments; point-in-time filters in acquisition/build | **Met** |
| No regression in accounting or valuation eligibility | Prior accounting tests pass; WP1 intentionally tightened eligibility (7→5 publishable, 0→0 allocation) | **Met** (honest eligibility reduction, not weakened) |

## Detailed component results

- Guidance independent benchmark: **100% precision / 100% recall / 1.00 F1**; metric/numerical/unit/
  accounting/FX accuracy 65/65; period accuracy 64/65; full interpretation 64/65 = 98.46%; revision
  classification 7/7; leakage probe 0.
- Operating economics: 56 observations, 35 drivers, 5 issuers improved vs stored, 10 issuers with
  guidance; segment structured coverage 3/14 remains weak.
- Management execution: 3 credibility reconstructions; capital allocation multi-year for 4 audited
  companies and available on 44/44 loaded portfolio docs; red-flag integration resolved unknowns
  into clear/warning/informational findings without new engine or arbitrary haircuts.
- Component testing: 11/11 commands successful offline, max 2.63s, total 7.36s; all five upstream
  perturbations changed downstream results.

## Miss root causes (classified)

- **Public disclosure limitation:** exact memberships/seats, ASML China/order bookings detail, REIT
  same-property NOI, airline aircraft commitments/regulatory capital details.
- **Missing acquisition:** insider transactions/pledging/Form 4 evidence; some per-ticker annual filing
  bodies (TSM) absent from per-ticker cache; historical KPI depth not acquired.
- **Extraction/interpretation:** one guidance period/basis item; single-period KPI definitions prevent
  driver-only trends; TSM annual filing bodies missing; governance parser category gaps.
- **Definition incompatibility:** constant-currency/non-IFRS/segment guidance excluded from reported
  hit rates; adjusted expense/FFO kept as observations.
- **Integration:** portfolio-updated acquisition applied only to top-10 material issuers by design
  (60s runtime); no full AI research reruns (€0 spent).

## Answers to completion questions

1. **Recovered operating information:** ARR/RPO/price/subscription/booking/capex/production/capacity/
   load-factor/fuel/AFFO/same-store/cloud metrics and company-specific guidance across 14 benchmark
   issuers; 109 guidance disclosures and 263 commitments across 8 audited issuers.
2. **New acquisition:** targeted XOM 2027 issuer release, JPM Q3 2026 presentation, ASML older 6-K
   releases, TSM 6-K quarterly earnings release, governance DEF 14A/10-K/20-F evidence for 6 issuers.
3. **Guidance extraction accuracy:** 100% detection precision/recall and 98.46% full interpretation
   on the independent 79-example benchmark (zero numerical errors, zero leakage).
4. **Promises vs reported results:** yes; historical actuals are filtered, prior-guidance tables are
   excluded, and ledger transactions are matched only on compatible period/basis/currency/definition.
5. **Independent historical execution evaluation:** yes for NFLX/ADBE/ASML with original vs latest
   targets, beats/misses, distance/midpoint, revisions/range width; PDFs/score limitations exposed.
6. **Capital allocation explanation:** yes via multi-year allocation table, ROIC/incremental ROIC,
   buybacks vs SBC/net share dilution, funding observations and limitations; no opaque score.
7. **Operating drivers genuinely influencing forecasts:** validated operating evidence enters
   `propose_driver_forecast`/`apply_driver_forecast`; in 7.5.3 the applied paths were driven by
   structured guidance while operating-driver-only paths equalled the historical baseline. Corrected
   guidance-blind independent forecasts and reconciliation are in 7.5.3.1 artifacts. Dependency schedules changed EBIT/FCFF numerically for ADBE.
8. **Generic fallbacks remaining:** driver-only trend path fallback refused for most issuers; segment
   mix/backlog conversion/capacity utilization models not yet available; generic growth assumptions
   retained where no validated forward basis exists and clearly labelled.
9. **Operating intelligence influence on intrinsic value:** material changes for 4 businesses
   (NFLX -49.4%, ADBE -17.4%, ASML +42.0%, TSM +16.4%) were guidance-only in 7.5.3; corrected
   independent valuation attribution is reported in `m7_5_3_1_acceptance.md`.
10. **Research weaknesses limiting usefulness:** statements-only portfolio artifacts; lack of
    comparable multi-period operating KPI definitions; weak segment structured coverage (3/14);
    missing specialized REIT/bank/airline metrics; governance insider/pledging acquisition gaps.
11. **Portfolio research coverage improvement:** 47 eligible; 44 loaded; 11 with operating drivers,
    6 with interpreted guidance, 44 capital-allocation tables; 4 benchmark-level forecast/valuation
    transmissions; publishable valuations honestly reduced 7→5; allocation eligibility 0.
12. **Time/money for component development:** **€0 live AI** (cap €1 unused), public HTTP document
    acquisition only; component stages max 2.66s each, 7.42s total for 11 commands; portfolio
    coverage computation 51s offline.
