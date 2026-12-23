# Milestone 7.1.3 final acceptance check — restricted assets, NAV-bridge statuses, credential verification

Sanitized, aggregate-only record. Private values live in gitignored local storage
(`.cache/`), never in version control. This is **not** an allocation or trading
recommendation.

## 1. Unresolved instruments (latest stored portfolio, as of 2026-12-23)

Two instruments lacked an independent price at the prior check. Detailed below
without substituting economically different instruments.

### 1a. OM3G — resolved by the investigation

| Field | Value |
| --- | --- |
| Broker / terminal | IBKR (conid 521962047) |
| Name | OM3G (IBKR `type=ETF`, `assetClass=STK`) |
| Identified instrument | **iShares $ Ultrashort Bond UCITS ETF, USD (Acc), ISIN IE00BGCSB447** |
| Symbol / ISIN / exchange | OM3G / IE00BGCSB447 / Gettex (also Xetra, Munich, Frankfurt, Düsseldorf, Hamburg, Hanover, Tradegate per FIRDS) |
| Quantity | 1,410 |
| Broker price / date | latest broker mark (2026-12-23, IBKR statement); value omitted per privacy policy |
| EUR market value | omitted per privacy policy (material: ~5.6% of NAV) |
| Share of NAV | ~5.6% |

**Why independent pricing failed initially:** the acquisition tried Yahoo
`OM3G.DE`/`OM3G.F` and EODHD `OM3G.F/.XETRA/.DE/.PA/.AS/.US`, all 404. The
instrument is a German **OTC/Gettex distribution line** not carried under those
symbols.

**Sources investigated (no substitution):** Yahoo's Munich feed `OM3G.MU`
resolves to "iShares IV … iShares $ Ultrashort Bond UCITS ETF" (short name
"iShsIV-DL Ultrashort Bd U.ETF R"), EUR, with an independently observed price
matching the broker mark to within intraday/EOD timing. ISIN confirmed via issuer (iShares/BlackRock
product page, IE00BGCSB447) and ESMA FIRDS listings (Düsseldorf/Hamburg/Hanover/
Munich-Gettex/Tradegate). The EODHD Xetra/LSE lines (IS3L €92.9, ERND $99.4) are
**different share classes** and were correctly not used.

**Fix applied:** market-data acquisition now tries same-currency German venue
alternates (`.MU`, `.SG`, `.DU`, `.F`, `.DE`) after the primary symbol for Gettex/OTC
EUR lines. OM3G now prices from the independent Yahoo feed. Coverage is 68/69.

### 1b. NOVATEK — acknowledged restricted/stranded asset

| Field | Value |
| --- | --- |
| Broker / account | eToro real account |
| Name | NOVATEK OAO |
| Symbol / ISIN / exchange | NVTKL.L / US6698881090 / LSE (GDR) |
| Quantity | three fractional lots totalling ≈0.059 DR |
| Broker price / date | $0.64 per DR (2026-12-23, eToro statement) |
| EUR market value | ≈€0.04 (immaterial; <0.01% of NAV) |
| Share of NAV | ≈0.00% |

The user confirmed this is a **known stranded Russian investment** inaccessible
in the account for ~3 years (sanctions/delisting). It is now declared a
restricted/inaccessible asset (see §2), so it is treated as **acknowledged
restricted exposure**, not an unexpected market-data acquisition failure.

**Carrying vs observable vs recovery value:** broker carrying value is $0.64/DR
(≈€0.04); no independent observable market price exists (Yahoo `NVTKL.L`, EODHD
`NVTKL.L/.LSE` all 404 — suspended/delisted); the position is **not tradable**
in this account; recovery value is therefore uncertain and is expressed only as
explicit, user-supplied recovery scenarios (default carrying value = no
write-down; a zero-recovery floor for the conservative NAV) with **no fabricated
probability**. The position is never automatically written down or removed.

## 2. Generic restricted / frozen asset mechanism

`src/invest/portfolio/restricted_assets.py` provides a data-driven declaration
(persisted under `restricted_assets`, matched by ISIN then exact symbol) with
statuses: restricted, frozen, suspended, inaccessible, delisted, stranded. A
declaration records the reason, tradability, liquidation limitation and recovery
scenarios. It never alters accounting value and never fabricates a probability.

The portfolio now exposes, in parallel:

- **accounting NAV** — every position at carrying value (unchanged);
- **investable NAV** — accounting NAV minus restricted value (deployable /
  rebalanceable capital);
- **conservative recovery-adjusted NAV** — restricted carried at an explicit
  recovery scenario (default zero).

Declarations live in a gitignored file
`.cache/invest/brokers/restricted-assets-<portfolio>.json` (override with
`--restricted-assets`), so they survive re-consolidation from broker snapshots.
A schema example is at `docs/examples/restricted-assets.example.json`.

## 3. NAV-bridge reporting

The strict overall failure threshold is preserved. The bridge now exposes
separate machine-readable `statuses`:

- `accounting_reconciliation` — does broker NAV + explained deltas reproduce
  market NAV (within the 0.5% / €1 threshold)?
- `independent_pricing_coverage` — share of NAV with an independent price;
- `unexplained_residual` — bridge residual beyond €1;
- `price_freshness` — stale observations;
- `liquidation_value_verification` — unresolved/restricted valuation.

The overall `status` remains **worst-of** these (any fail ⇒ fail). A
`downstream_hint` separates `unavailable_capital` (exposure that cannot be
independently priced) from `accounting_discrepancy` (broker-vs-market NAV gap)
and reports `acknowledged_restricted_capital` distinctly, so allocation can tell
unavailable capital apart from accounting noise. Acknowledged restricted assets
are never counted as acquisition failures.

**Bug fixed:** `nav_bridge.py` no longer raises on `None` percent-formatting when
market NAV is zero/absent (reports `accounting_reconciliation=unknown`).

Latest real result: overall **pass**; accounting_reconciliation=pass,
independent_pricing_coverage=pass (100% of securities independently priced),
unexplained_residual=pass, price_freshness=pass, liquidation_value_verification=pass;
unavailable capital €0; acknowledged restricted €0.04; accounting discrepancy
within threshold. Coverage is measured over securities (not total NAV, which
would include non-priceable cash).

## 4. Credential-exposure verification

Checked working-tree caches (`.cache/invest/**`), generated reports
(`.cache/reports/**`), logs, tracked working-tree files, and full Git history
(`git log --all -S <each key value>`) for every configured provider/AI key.

- No real key value appears in any cache, report, log, tracked file or commit.
- `.env` is gitignored; no `.cache` artifact is tracked.
- 35 tracked files carry the `REDACTED` marker (sanitized provenance).
- **No credentials were exposed outside private local storage; rotation is not
  required.** (Secret values are never printed.)

Regression coverage: `tests/test_data_providers_new.py` asserts provider
`source_url` is redacted for keyed endpoints and `sanitize_url` redacts all
secret query keys; `raise_for_status` sanitizes exception URLs.

## 5. Risk / readiness verification and thresholds

Latest stored portfolio, real data, thresholds **unchanged** (market-data
coverage ≥80%, bridge residual 0.5%/€1, correlation/observation gates):

- Historical performance: `eligible_with_conditions` (hypothetical basis,
  disclosed).
- Portfolio risk / covariance / strategic asset allocation:
  `eligible_with_conditions` (risk `ok`, 59 monthly obs; 120 effective pairwise
  observations, PSD).
- Fundamental scenario and valuation-driven optimization: `ineligible`
  (company-analysis coverage), as before.

**Remaining unresolved exposure:** €0.04 acknowledged restricted (NOVATEK),
carried at accounting value and excluded from investable NAV. No unexpected
unresolved market-data exposure remains.
