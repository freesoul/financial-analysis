# Provider entitlement and cost-benefit audit (2026-12-24)

Read-only. **No subscriptions purchased.** Quotas respected (FMP/Marketstack/EODHD
were *already* exhausted by earlier work before this audit; only the documented
per-request budgets were consumed). Raw probe evidence is gitignored at
`.cache/entitlement_audit_raw.json` (92 probes). This is **not** an allocation or
trading recommendation.

The core question — *"will FMP Starter fix European instrument identification and
financial-statement acquisition?"* — is answered **no**, with an important
qualification: **Europe is not the coverage gap.** The portfolio's non-US exposure
is almost entirely US/ADR issuers whose statements the free SEC route already
covers; the real blocker is **instrument identification of German WKN-coded lines**,
which is a *labeling* problem no subscription cures, plus **ETF holdings** for 28%
of NAV, which only the most expensive global tiers sell.

## 1. Actual entitlements (live-verified)

| Provider | Configured state | Live result (2026-12-24) | Classification |
|---|---|---|---|
| **FMP** | Key set | **HTTP 429 "Limit Reach"** on *every* endpoint incl. US AAPL profile | **Daily quota exhausted** (not geo/entitlement — the message is the daily "Limit Reach", and the free plan's 250/day cap was used up earlier). Cannot test geo gating live. |
| **EODHD** | `subscriptionType: free`, `paymentMethod: Not Available` (nothing paid) | `/user` OK; **`402 exceeded daily limit (20/day)`** on data; **`/fundamentals → 403 "Only EOD data allowed for free users"`**; `/eod-bulk → 423 "prohibited for free"` | **Entitlement + quota**: free tier is EOD-only, no fundamentals, 20 calls/day. |
| **Finnhub** | Key set (free plan, 60/min) | US OK (quote/profile/metric/financials-reported/recommendation/earnings/news); **every non-US quote `.DE .PA .AS .MI .T .KS .HK .L .TO .AX` → 403**; `/search` **does** return global symbols; `/etf/holdings`, `/etf/profile`, `/stock/price-target`, `/stock/transcripts*`, `/stock/ownership` → **403** | **US-only free tier**. Search/identity works globally; prices, estimates, transcripts, ETF holdings gated. |
| **Marketstack** | Key set | `/v1/eod` + `/v1/tickers/SAP.XETRA` **OK** (exchange suffix accepted); **`429 usage_limit_reached` ("monthly usage limit")** on the daily endpoint and v2 | **Monthly quota exhausted.** v2 ticker endpoint has **no XETRA/exchange-suffix** rows (SAP.XETRA → 406). |
| **Alpha Vantage** | Key set | `GLOBAL_QUOTE` OK; `OVERVIEW` → "this is a premium endpoint"; others → **"1 request per minute" throttle** | **Throttled + premium-gated** (US only). |
| **SEC EDGAR / EFTS** | Contact set | 20-F full-text search `200` (free); covers SEC-registered FPIs only | **Free, works.** |
| **TWSE OpenAPI** | none | `200` | Free price route for Taiwan. |
| **ESEF (filings.xbrl.org)** | policy configured, *not integrated* | not wired into pipeline | Free EU statements route, **not integrated**. |
| **EDINET (JP)** | `EDINET_API_KEY` **empty** | requires registration | Not available. |

Rate-limit vs entitlement is therefore **cleanly separable**: FMP = *daily quota*
(recoverable, but the free plan only ever serves ~87 symbols); EODHD/AV = *quota +
entitlement*; Finnhub/Marketstack = *tier entitlement* (US-only / no suffixes),
not throttling.

## 2. Instrument identification — the actual root cause

The portfolio carries German **WKN** codes (`ABEC, MSF, UT8, BRYN, NOV, NVD, VX1,
C67, RME, M1Z, MLB1, A58, NFC, NRA, TSFA, LE6N, 33L, AE9, 2VZ, 1YD, AMZ, FB2A,
HRS, MC, RMS, BNP, DG, RACE, LDO, UNH`) with `issuer_id`/ISIN unset, and the raw
broker snapshot exposes **no ISIN at all** (all 40 EUR-venue lines store only the
IBKR `conid`, e.g. `ibkr_conid_29612163`, never an ISIN). Finnhub `/search`
resolves the WKNs cheaply and unambiguously, e.g.:

- `ABEC.DE → Alphabet Inc-C`, `MSF.DE → Microsoft`, `NVD.DE → NVIDIA`,
  `BRYN.DE → Berkshire Hathaway B`, `NOV.DE → Novo Nordisk`, `TSFA.F → TSMC ADR`,
  `MLB1.F → MercadoLibre`, `M1Z.F → Nu Holdings`, `AE9.F → Agnico Eagle`,
  `2VZ.F → Leonardo DRS`, `33L → Lululemon`, `LDO.MI → Leonardo SpA`, etc.

Every one of those 35+ WKN lines is a **US-listed or US-ADR issuer already covered
by SEC 10-K/20-F**, not an anonymous European company. **FMP cannot supply this
mapping** (it keys on its own tickers, not German WKNs), so FMP Starter/Premium
would not identify these lines either. Identity is a *normalization* fix (Finnhub
`/search`, or OpenFIGI keyed by ISIN once the ISIN is obtained from IBKR/FIRDS/
broker statements), **not a purchase**. A cheap free corroboration: the 20-F/10-K
name search on SEC-EFTS. (Direct XIOR/ISIN mapping from the broker is the
authoritative source and should be captured on the next sync.)

## 3. Independent acquisition routes (non-subscription)

- **SEC EDGAR** (verified working) covers **53 of 55** equity issuers with
  statements (10-K, or 20-F for FPIs: ASML, Ferrari, LVMH, Hermès, BNP, Vinci,
  Novo, TSMC, MercadoLibre, Agnico Eagle, Nu, …). This is the workhorse and costs €0.
- **ESEF / filings.xbrl.org** would cover non-ADR DE/FR/NL/IT issuers (Rheinmetall)
  — *policy exists, not integrated* (a code task, not a purchase).
- **Finnhub `/search` / OpenFIGI** solve identification — free.

## 4. NAV-weighted coverage, by issuer (base EUR 158,407 NAV)

| Bucket | Market value | % NAV | n lines |
|---|---|---|---|
| SEC/ADR-reachable equity | 90,117 | **56.9%** | 53 |
| Funds (ETFs/ETCs) | 44,712 | **28.2%** | 8 |
| Non-equity (cash/crypto/gold/stranded) | 19,720 | 12.4% | 7 |
| Non-SEC EU/UK equity (Rheinmetall, Rolls-Royce) | 3,858 | **2.4%** | 2 |

**Distinct equity issuers: 55** (53 SEC/ADR, 2 non-SEC EU/UK). Coverage that
**cannot** be obtained without a subscription: **2 of 55 issuers / 2.4% of NAV**
(Rheinmetall ~€3,761 = 2.37%, Rolls-Royce ~€97 = 0.06%). Everything else is
reachable free *once identification is fixed*.

## 5. Plan comparison — *incremental* coverage for the requested features

Prices are the **2026 advertized list** (FMP monthly, annualized $99/$69/$49/$29;
EODHD monthly). FX €1 = $1.09.

| Need | FMP Starter $19/mo | FMP Premium $49/mo | FMP Ultimate $99/mo (ann.) | EODHD Fundamentals $59.99/mo | Already held (free) |
|---|---|---|---|---|---|
| International statements | **No** (US only) | **No** (US/UK/CA only) | **Yes** global | **Yes** global | SEC 20-F/10-K (53/55 issuers) |
| Historical ratios | annual only | 30y US/UK/CA | **Yes** | **Yes** | Finnhub metric (US only) |
| Analyst estimates / PT | **No** | **No** | **Yes** | partial | Finnhub PT **403** |
| Earnings transcripts | **No** | **No** | **Yes** | **No** | none |
| ETF holdings | **No** | **No** | **Yes** | ETF factsheets (not full holdings) | **none (28% NAV gap)** |
| Global screening | US only | US/UK/CA | **Yes** | **Yes** | partial |
| Instrument identification | **No** (WKN unresolved) | **No** | No (different symbology) | partial | Finnhub `/search` (free) |

EODHD's free tier does **not** stack with anything: buying "Fundamentals $59.99"
does *not* include EOD prices; "All-In-One $99.99" is needed for prices+fundamentals
together.

## 6. Cost-benefit — incremental equity NAV / unique issuers per €/month

| Scenario | €/mo | +equity MV %NAV | +issuers | €/mo vs €50 budget |
|---|---|---|---|---|
| Current (all free) | 0 | 0% | 0 | ✅ |
| **EODHD EOD Historical** (prices/FX) | 18.34 | 0% | 0 | ✅ fits, but *no* fundamentals |
| **FMP Starter** (US) | 17.43 | **0%** | **0** | ✅ but delivers **no** requested increment |
| EODHD Fundamentals (global statements) | 55.04 | 2.4% | 2 | ❌ exceeds budget alone |
| FMP Premium | 44.95 | 0.1% | 1 | ❌ 90% of budget for 0.1% NAV |
| FMP Ultimate (annual) | 90.83 | 2.4% | 2 | ❌ 182% of budget |

**Efficiency (incremental equity-MV-points per €/mo):**
EODHD-Fundamentals **0.044** > FMP-Ultimate 0.027 > FMP-Premium 0.001 >
FMP-Starter **0.000** > EODHD-EOD 0.000.

**Conclusion on spend:** every paid option that adds the *requested fundamentals*
(global statements, ratios, estimates, transcripts, ETF holdings) **exceeds or
dominates the €50 budget**. The only budget-fitting purchases (FMP Starter,
EODHD EOD-Historical) add **essentially zero** incremental issuer/NAV coverage for
the stated needs. Best value-per-€ among paid options is EODHD Fundamentals, but
it still only closes the last **2.4% of NAV / 2 issuers**, which free ESEF
integration closes at €0.

## 7. Replacement analysis

None of the paid options **replaces** an existing service more cheaply:

- **Finnhub free** (prices US, financials, recommendations) — cheapest competitor
  (FMP Starter $19) is *more expensive and narrower* (no global search, no
  financials-as-reported). Keep.
- **Marketstack** (monthly exhausted, US-only EOD) could be **replaced** by
  EODHD EOD-Historical $19.99 → **unlimited global EOD + FX** replaces both
  Marketstack *and* removes the 20/day EODHD quota wall. This is the single
  highest-value *consolidation* and fits budget — but it buys **prices, not
  the requested fundamentals**. Marketstack currently delivers no EOD data.
- **FMP** (free, exhausted) is redundant with SEC for statements; a paid FMP tier
  only becomes the right choice if **transcripts + ETF holdings for 28% of NAV**
  are truly needed — and then only Ultimate ($90.83/mo) does it, which blows the budget.

## 8. Recommendation

1. **Do not buy FMP Starter** (or Premium) — they add ~0% issuer/NAV coverage and
   do **not** fix European identification.
2. **Unblock the free 97% path** first: (a) resolve WKN→issuer/ISIN via
   Finnhub `/search` + OpenFIGI/FIRDS (71% of unfixed lines, all SEC-reachable);
   (b) integrate **ESEF** for the one non-ADR EU issuer (Rheinmetall); (c) fix the
   FMP Basic query to use only the ~87 free symbols so its 250/day quota is spent
   on covered US statements. This lifts statements coverage from the current
   **0%** (red-flag `covered_nav=0`, WKN identity broken) toward ~97%.
3. **If any spend is justified**, the only budget-fitting, genuinely additive move
   is **EODHD EOD Historical $19.99/mo (~€18.3)** to consolidate/replace the
   exhausted Marketstack and remove the EODHD 20/day wall — *prices/FX only*.
4. **ETF holdings (28% NAV) and transcripts/estimates are not purchasable within
   €50.** Declare them explicitly out-of-budget rather than half-buying FMP.
5. Keep the **€50/month** cap; the fully free SEC + ESEF + Finnhub-search path
   covers ~97% of equity issuers at €0, reserving budget for AI research.
