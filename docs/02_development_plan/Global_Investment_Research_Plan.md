# Global investment research

## 01 / Blueprint / From the economy to a portfolio

Build a Python research tool that can explain why a new piece of evidence changes the value of a business, how much it matters across holdings, and whether acting improves the portfolio after costs.

**Development plan • 22 December 2026 • Personal research first • EUR reporting**

### The first useful product

Enter an unfamiliar security and a date. Get its correct listing, the latest disclosures available then, a reconciled financial summary, its material economic exposures and a valuation range where the evidence supports one. Change one assumption and see the affected estimates move. Repeat the run offline and recover the same numbers.

| Read | Decision | Deliverable |
| --- | --- | --- |
| 02 to 04 | What to build and pay for | Ordered milestones, release gates and a monthly cap below €50 |
| 05 to 08 | Which facts to trust | Worldwide filing routes, prices, analyst checks and historical integrity |
| 09 to 12 | What changed in the world | Economic outlook, crash risk, event duration and sector cycles |
| 13 to 18 | How a business is affected | Management review, AI research, recursive exposures and peer discovery |
| 19 to 22 | What the equity is worth | Model templates, a worked tariff case and selective refresh |
| 23 to 28 | Whether to act | Asset allocation, portfolio changes, commands, validation and design principles |

### The most important design choice

Store each observation once with its source and publication time. Keep a separate record of each company's sensitivity to it. An oil shock may improve a producer's cash flow, reduce an airline's margin and leave a hedged business largely unchanged. One shared oil forecast must allow all three outcomes.

> Start with a small, geographically varied test set. Expand a market only after the system can show what it knows, what it missed and what would change its conclusion.

## 02 / Roadmap / Build the evidence base first

The product runs from the economy down. Development starts with a small working example so every later layer has a number, a decision or a test it must improve.

| Step | Build in this order | Pass condition |
| --- | --- | --- |
| 0. Define the mandate | Configure EUR, end-of-day research, UTC cutoffs, horizons, exclusions, personal data rights and spending limits. Create a test portfolio and an empty account with cash. | Reject ambiguous dates, impossible limits and unapproved paid calls. No trading permissions. |
| 1. Prove coverage | Test sources on 12 global issuers, a depositary receipt, a renamed security and a delisting. Record which fields actually arrive, cost, delay and legal uses. | Produce a market-by-field coverage table. Each gap has a fallback or a visible limitation. |
| 2. Establish identity and history | Implement issuer, security and listing records, dated mappings, local calendars, corporate actions, FX, source snapshots and replay. | The same company held in two currencies aggregates once by exposure. Both lots and their values survive. |
| 3. Read the accounts | Implement US, European and Asian routes on actual permitted examples. Add a general document import for any country. Extract statements, notes, segments and guidance. | Reconcile an annual and an interim release, a cumulative period, a restatement and a document in a local language. |
| 4. Deliver one complete case | Build a simple operating-company valuation, peer comparison and red-flag report with traceable assumptions. Use a simple issuer first, then Ferrari. | Reproduce an independently calculated case within rounding. An unsupported case returns a useful partial report. |
| 5. Add shared conditions | Add macro releases, local rates, volatility, recession and drawdown monitoring, event timelines and sector dashboards. | A historical run cannot read a revised observation or a market close that was unavailable at its cutoff. |

### Pilot universe

Try Microsoft, Ferrari, Hermès, ASML, Toyota, Samsung Electronics, TSMC, Tencent, HDFC Bank, Petrobras, BHP and VICI. Include local and US lines where available. Reserve four other issuers for blind tests. The list is a set of engineering cases, with no investment recommendation.

> First milestone at zero subscription cost. Run a small offline example with a permitted filing, a hand-checked calculation, two listings and a timestamped evidence trail.

## 03 / Roadmap / Connect valuation to decisions

Require each new module to pass a reproducible comparison. Steps 6 to 8 produce the first complete top-down stock report. Steps 9 to 12 extend it to portfolios.

| Step | Deliverable | Acceptance test |
| --- | --- | --- |
| 6. AI research | Give OpenAI bounded research tools, source-linked extraction, a search for contradictory evidence, business mapping and peer ranking. | An unseen issuer works without a ticker-specific branch. Invented citations and instructions in documents are rejected. |
| 7. Dependencies | Expand material upstream drivers, attach timing and hedges, simulate shared events and update affected forecasts. | One oil path changes two issuers differently. A duplicate story, feedback loop and overlapping cost estimate add no extra loss. |
| 8. Valuation templates | Version the model library on pages 19 and 20. Add a reverse valuation, scenarios, sensitivity tables, sector-specific checks and independent comparisons. | Each template has a hand-calculated positive case and refusal cases. Revealing analyst targets cannot change the frozen estimate. |
| 9. Portfolio inventory | Import holdings, lots, cash, bonds, funds, physical metals and crypto. Consolidate exposures and mark data gaps. | Reconcile to statement totals by account and currency. No invisible residual, double counting or fictitious cash. |
| 10. Allocation | Build both new and existing portfolios. Compare a strategic policy, unchanged holdings and a constrained proposal after costs. | Produce percentages, EUR amounts, funding and stress losses. Explain an infeasible mandate or recommend no action. |
| 11. Discovery | Screen investable markets locally. Deepen research only for complementary candidates. | A highly rated duplicate exposure loses to a more useful alternative when the portfolio is already concentrated. |
| 12. Validate and expand | Run chronological tests and a paper portfolio. Add countries in order of need. Retest each provider and prompt change. | Publish an error log, benchmark comparison and cost report. Keep unsupported countries and features visibly limited. |

### Release sequence

Release the filing and valuation commands first. Release the full research report after step 8. Keep allocation in simulation until the accounting and portfolio gates pass. Commercial distribution has a separate rights review even if personal testing succeeds.

> The release criterion is a decision that survives a replay, a plausible adverse scenario and a comparison with doing nothing.

## 04 / Budget / Stay below €50 a month

Use one end-of-day price feed, primary documents, a local screener and metered AI. Published prices below are in USD. The EUR amounts are spending limits for this project, including fees and taxes.

| Item | Proposed choice | Control |
| --- | --- | --- |
| Prices and actions | [EODHD Historical All-World](https://eodhd.com/pricing) at $19.99 monthly on the personal plan, subject to eligibility. Includes historical prices, splits, dividends and news. | Allow at most €27 landed. Fundamentals and the hosted screener are separate on this tier. |
| Alternative | [Marketstack Basic](https://marketstack.com/pricing) lists $9.99 monthly, 10,000 requests and ten years of history. Test the [actual symbols](https://docs.apilayer.com/marketstack/docs/api-documentation) and terms. | Substitute if appropriate. Avoid overages. Exchange directory coverage alone proves little. |
| Research inputs | Official filing and economic sources, permitted issuer releases, and occasional licensed imports. | €0 incremental target. Missing analyst coverage stays visible. |
| OpenAI | Target €15 monthly, including retries, tools and tax. Reserve €5 separately for billing variation only. | €47 maximum total. Block a call before its worst-case cost would exceed its envelope. No automatic top-ups. |

### A testable AI workload

An illustrative month of 80 extractions at 20,000 input and 2,000 output tokens each costs $1.92 at [GPT-5.4 mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) standard rates of $0.75 and $4.50 per million. Twenty deeper reviews at 30,000 in and 4,000 out cost $2.70 at [GPT-5.4](https://developers.openai.com/api/docs/models/gpt-5.4) rates of $2.50 and $15. Total $4.62 before taxes, additional tools, retries or excess reasoning. Measure billed tokens and reprice before enabling models.

### Personal now, commercial later

Check [EODHD terms](https://eodhd.com/financial-apis/terms-conditions) carefully, including its definition of professional users. If company affiliation creates uncertainty, obtain written confirmation or use a permitted alternative. Record rights for storage, external AI processing, sharing, derived outputs and commercial display separately. Keep restricted data local. Re-license or replace it before any company or client use.

At those volumes, the feed and model calls together cost $24.61 before extras. Start with free fixtures, cap daily work and queue low-priority refreshes when the ceiling approaches. Keep a separate ledger for provider credits, model tokens and estimated EUR tax and exchange costs.

> These are published terms and a workload estimate. Live entitlements, taxes, exact symbol coverage and model accuracy still need testing. No subscription is necessary to start.

## 05 / Sources / Identify the business before the ticker

Maintain three linked records. The issuer reports the accounts. A security carries economic and voting rights. A listing determines the currency, venue, calendar and tradable price. A ticker alone cannot safely identify all three.

### Resolve a new holding

Start from an ISIN or a ticker plus exchange. Use [OpenFIGI](https://www.openfigi.com/api/documentation) for instrument candidates, [GLEIF](https://www.gleif.org/en/lei-data/gleif-api) for legal entities, and the venue and issuer to confirm. Preserve local IDs, CIK, LEI, share class, MIC, dates, currency scale, ADR ratio and depositary fees. Keep prior symbols. Ask for disambiguation only when evidence cannot select one line.

| Market | First source and access | What to keep |
| --- | --- | --- |
| US and foreign SEC filers | [EDGAR submissions and Companyfacts](https://www.sec.gov/search-filings/edgar-application-programming-interfaces). Link filing accessions to original HTML, inline XBRL and exhibits. | 10-K, 10-Q, 8-K, 20-F, 6-K and amendments. Proxy, ownership and insider filings where applicable. Standard facts omit custom tags and many segment disclosures. |
| EU regulated markets | [ESMA ESEF](https://www.esma.europa.eu/issuer-disclosure/electronic-reporting) for annual reports. Discover via the [XBRL index and API](https://filings.xbrl.org/docs/api), inspect [coverage](https://filings.xbrl.org/docs/about) and validation messages. | Confirm against the official filing or issuer. Resolve extension tags, consolidated scope, note blocks, filing language and amended reports. |
| EU updates | Issuer financial calendar, results releases, national repositories such as [AFM](https://www.afm.nl/en/sector/registers/meldingenregisters/financiele-verslaggeving), [France](https://www.info-financiere.gouv.fr/pages/home/) and [Germany](https://www.unternehmensregister.de/). | Capture half years, trading updates, profit warnings and slides as published. Distinguish sales updates from full accounts. |
| UK and Canada | [FCA NSM](https://www.fca.org.uk/markets/primary-markets/regulatory-disclosures/national-storage-mechanism), issuer regulatory news, [SEDAR+](https://www.sedarplus.ca/) and issuer results. | Verify [access terms](https://systems.securities-administrators.ca/terms-of-use/). Use permitted originals or licensed feeds. Handle pence versus pounds. |

Use a declared contact and central rate limiter below the SEC's [10 requests/second ceiling](https://www.sec.gov/about/developer-resources). Prefer bulk for large universes, incremental checks for active issuers. Store public availability independently of the period covered.

### First retrieval to implement

Resolve a padded CIK, then query `data.sec.gov/submissions/CIK{cik}.json` and `data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json`. Select the accession available at the cutoff. For Europe use `filings.xbrl.org/api/filings` to discover the report package by entity and period. Compare the latest available release with the issuer calendar before treating either route as current.

> A receipt for five ordinary shares represents five times the ordinary per-share equity value before currency conversion and receipt-specific adjustments. Never multiply both the share count and the holding.

## 06 / Sources / Extend coverage worldwide

Each country needs a short specification covering disclosure venues, filing types, language, calendars, accounting standards, rights, field mappings and a known-good fixture. An official website may be useful for human verification even when automation is restricted.

| Region | Primary routes | First validation |
| --- | --- | --- |
| Japan | [EDINET API v2](https://disclosure2dl.edinet-fsa.go.jp/guide/static/disclosure/WEEK0060.html) with registration. [JPX / TDnet](https://www.jpx.co.jp/english/listing/disclosure/index.html) for timely disclosures. | Match the filer code to the local security. Test a fiscal year ending in March, guidance revisions and yen in millions. |
| Korea and Taiwan | [Korea OpenDART](https://opendart.fss.or.kr/), [Taiwan MOPS](https://emops.twse.com.tw/) and [TWSE OpenAPI](https://openapi.twse.com.tw/). | Separate consolidated and parent accounts. Treat monthly sales as an early indicator. Verify date conventions and receipt ratios. |
| Hong Kong and mainland China | [HKEXnews](https://www1.hkexnews.hk/search/titlesearch.xhtml?lang=en) for permitted human reference, [CNINFO](https://www.cninfo.com.cn/), local exchanges and company originals. | [HKEX website terms](https://www2.hkexnews.hk/Global/Exchange/Terms-of-Use?sc_lang=en) restrict scraping and mining. Use independently permitted sources. Identify A/H classes, VIE claims and currency units. |
| India, Singapore, Australia | [NSE results](https://www.nseindia.com/companies-listing/corporate-filings-financial-results), [SGX announcements](https://www.sgx.com/securities/company-announcements), [ASX announcements](https://www.asx.com.au/markets/trade-our-cash-market/announcements). | Check standalone versus consolidated reports, lakh/crore units, local fiscal calendars and mining production updates. |
| Latin America | Brazil CVM open data for [annual DFP](https://dados.cvm.gov.br/dataset/cia_aberta-doc-dfp) and [interim ITR](https://dados.cvm.gov.br/dataset/cia_aberta-doc-itr). Use local regulators and issuer reports elsewhere. | Reconcile Portuguese concepts and year-to-date flows. Verify currency, minority claims and different share rights. |
| Middle East and Africa | [Saudi Exchange](https://www.saudiexchange.sa/wps/portal/saudiexchange/newsandreports/issuer-news/issuer-announcements?locale=en), [JSE SENS](https://marketdataconnect.jse.co.za/pages/Company-Financials-Live), [NGX disclosures](https://ngxgroup.com/exchange/data/corporate-disclosures/) and issuer originals. | Verify publication times, trading week, translation and capital controls. Check feed fees before integration. |

### Coverage states per security and date

**Discoverable** means identity is resolved. **Screenable** adds reliable price history and eligible fields. **Researchable** adds current disclosures. **Ready for valuation** requires a suitable model and reconciled drivers. **Eligible for allocation** also requires tradability and risk data. Report exact missing fields and the next source to try.

> For an unfamiliar market, allow a permitted local document, source URL, date and manual mappings. Keep the original text beside the translated claim. A critical unresolved translation blocks the affected calculation.

## 07 / Sources / Prices, news and outside opinions

Separate market observations, source documents, third-party forecasts and outside valuations. Their dates, purposes and rights differ. Check the actual response from each feed on the pilot names before paying.

| Need | Preferred route | Quality rule |
| --- | --- | --- |
| Universe and prices | [Exchange lists](https://eodhd.com/financial-apis/exchanges-api-list-of-tickers-and-trading-hours), [historical OHLCV](https://eodhd.com/financial-apis/api-for-historical-data-and-volumes), [dividends and splits](https://eodhd.com/financial-apis/api-splits-dividends). | Keep local unadjusted close for equity value. EODHD adjusted close includes splits and dividends. Its volume is split-adjusted. Match bases before computing traded value. |
| Screening | Run the local screen on page 25. An optional [hosted screen](https://eodhd.com/financial-apis/stock-market-screener-api) requires an eligible tier. | Partition large searches by venue and size. Check pagination limits and coverage. Recompute final metrics from accepted facts. |
| News | [EODHD news](https://eodhd.com/financial-apis/stock-market-financial-news-api), [GDELT](https://www.gdeltproject.org/data.html) for multilingual leads, then issuers, authorities, source reporting from Reuters or AP where accessible. | Identify the original source, correction time and factual novelty. Respect full-text restrictions. Do not equate sentiment with business impact. |
| Ratings and targets | Test [Finnhub](https://www.finnhub.io/pricing) recommendation trends and [FMP](https://site.financialmodelingprep.com/pricing-plans) price target consensus on eligible symbols. Use entitled broker reports if available. | Verify coverage per endpoint. Distinguish broker recommendations from vendor quality scores. Record counts, dates, range, horizon and currency. |
| Sales and EPS | Probe [Alpha Vantage](https://www.alphavantage.co/documentation/) EARNINGS_ESTIMATES within the [free quota](https://www.alphavantage.co/support/api-key/). Check [terms](https://www.alphavantage.co/terms_of_service/). Use dated issuer-hosted consensus such as [Airbus](https://www.airbus.com/en/investors/financial-results). | A company-hosted analyst compilation differs from management guidance. Test whether a response is an entitlement message. Save snapshots before results. |
| Outside value | Import permitted [Morningstar fair values](https://www.morningstar.com/investing-definitions/fair-value-estimate-) or dated independent research. FMP DCF is an optional mechanical check. | Record analyst versus algorithm, methodology and upstream provider. A target price and an intrinsic value answer different questions. |

### Independence test

Hide consensus from the model estimating intrinsic value. Freeze its inputs, output and identifier. Reveal outside views in a separate pass. Bridge disagreements by sales, margins, capital, timing, discount rate, currencies and share counts. A correction produces a new version with a reason.

> A complete worldwide analyst feed is outside this starter promise. Report the available sample, its age and missing countries. Never fill gaps with invented analyst opinions.

## 08 / Evidence / Make every figure reproducible

Each report is a dated view of a changing record. Preserve originals where rights allow. Otherwise retain permitted references and record that full replay may require access to the original source.

### Minimum data contract

| Record | Required fields |
| --- | --- |
| Source document | Source ID, original URL, publisher, stable filing ID, language, publication time, retrieval time, content digest, version, rights and retention deadline |
| Fact | Entity and scope, original tag and standardized metric, exact value, scale, unit, currency, period start/end or instant, fiscal period, dimensions, accounting basis and page, table or XBRL context |
| History | First publicly available time, first observed time, effective interval, superseded fact ID, revision status and date precision |
| Assumption | Scenario, driver, low/base/high or named stress, rationale, evidence IDs, origin, owner, uncertainty and next review trigger |
| Derived result | Input IDs and versions, formula, parameters, model and prompt versions, cutoff, result, quality flags and rebuild cost |

### Point-in-time selection

Use only observations available by the requested instant. For a strict replay of what this application knew, also require first observation by that instant. An archival reconstruction may use a later download only if publication and vintage are verifiable. If only a date is known, defer availability to the next safe local session. Future effective dates may appear as announced scenarios.

A hypothetical March quarter released 30 April and restated 12 June is unavailable on 15 April. Use the original on 15 May and the restatement after the June release. Never overwrite the April record. A late discovery cannot silently rewrite a prior decision.

### Reconciliation before interpretation

Normalize signs and scale with explicit mappings. Compare consolidated to consolidated and use period lengths. For an additive flow, Q2 equals H1 less Q1 only on identical scope, accounting and revision basis. Never difference balance sheets, EPS or percentages this way. For trailing flows use prior FY plus current YTD less prior comparable YTD. Keep missing intervals unknown.

> Test assets against liabilities plus equity, cash against the cash-flow bridge, and segments against consolidated totals with eliminations. Set rounding tolerances from source precision. Quarantine material differences and show both versions.

## 09 / Economic outlook / Build a country view before a global one

Create a dated country and currency profile. A business listed in New York, manufacturing in Taiwan and selling in Europe needs separate demand, supply, funding and FX exposures.

| Question | Reliable starting series and sources |
| --- | --- |
| US growth, jobs and inflation | [BLS](https://www.bls.gov/developers/) employment and prices, [BEA](https://apps.bea.gov/API/) GDP and consumption, [FRED](https://fred.stlouisfed.org/docs/api/fred/series_observations.html) PAYEMS, UNRATE, CPIAUCSL, PCEPILFE and INDPRO. Use [ALFRED vintage parameters](https://fred.stlouisfed.org/docs/api/fred/realtime_period.html) and release timestamps. |
| US money and credit | [Federal Reserve decisions](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm), [Treasury curves](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve), [lending survey](https://www.federalreserve.gov/data/sloos.htm) and [Chicago Fed NFCI](https://www.chicagofed.org/research/data/nfci/current-data). Include real yields, slope, funding and lending standards. |
| Euro area and Europe | [ECB Data Portal](https://data.ecb.europa.eu/help/api/overview) FX, credit and rates, [policy decisions](https://www.ecb.europa.eu/press/govcdec/mopo/html/index.en.html), [bank lending survey](https://www.ecb.europa.eu/stats/ecb_surveys/bank_lending_survey/html/index.en.html), [Eurostat API](https://ec.europa.eu/eurostat/web/user-guides/data-browser/api-data-access/api-introduction) HICP, GDP, employment, output and retail activity. Use local central banks outside the euro area. |
| Asia and global comparability | [China NBS](https://www.stats.gov.cn/english/), [Bank of Japan](https://www.stat-search.boj.or.jp/index_en.html), national statistical agencies and central banks first. Use [OECD SDMX](https://www.oecd.org/en/data/insights/data-explainers/2024/09/api.html), [BIS](https://data.bis.org/), [World Bank](https://datahelpdesk.worldbank.org/knowledgebase/articles/889392-about-the-indicators-api-documentation) and dated [IMF WEO](https://data.imf.org/en/datasets/IMF.RES:WEO) editions for credit, trade, structural context and forecasts. |

### Turn releases into assumptions

For each series record unit, frequency, seasonal adjustment, revision, release calendar and transformation. Compare levels, annual change and recent momentum on compatible frequencies. Use a surprise only against a forecast captured before the release. Preserve missingness and the date of the last real observation.

For growth, inflation, policy and credit, classify the direction and strength versus each country's own history. Publish current conditions, 3 to 6 month momentum and 12 to 24 month scenarios. Show disagreements across indicators. Avoid multiplying the influence of correlated surveys.

For each scenario write the changed input, exposure, timing and falsifier. A policy rate increase can affect floating debt quickly, fixed debt at refinancing and customer orders later. Use yield curves and actual debt maturities for the cash effect.

### Expected output for a region

Publish the last three comparable observations and revisions, distance from a historical norm, direction, next release date and scenario implication. Compare a baseline, contraction, inflationary supply shock and stronger-growth case. Use the same path IDs for rates, FX and commodity prices in every affected stock. Show the region's contribution by revenue, production and financing when known.

> Eurostat's [API documentation](https://ec.europa.eu/eurostat/web/user-guides/data-browser/api-faq) explains that earlier observations can be lost when revised. Capture releases from day one. A backtest using revised history must be labelled as such.

## 10 / Risk monitor / Distinguish recession from a market crash

Produce separate risk panels by region, benchmark and horizon. A fall in equities can precede a recession, occur without one, or reverse while economic data still deteriorates.

| Panel | Definition and implementation |
| --- | --- |
| Economic downturn | Separate the probability of being in recession now from onset within 6 or 12 months. Test employment, hours, orders, industrial activity, inflation, lending and the yield curve. Use [NBER](https://www.nber.org/research/business-cycle-dating) and [euro area chronology](https://eabcn.org/dbc/peaksandtroughs/chronology-euro-area-business-cycles) as later labels. |
| Market loss | Define a correction as a close at least 10% below today's benchmark close within 63 sessions. Test a 20% decline within 126 sessions separately. Track current drawdown from peak and future peak-to-trough loss as different metrics. |
| Financial stress | Watch breadth, realized volatility, liquidity, correlations, [US credit spreads](https://fred.stlouisfed.org/series/BAMLH0A0HYM2) where permitted and [ECB CISS](https://data.ecb.europa.eu/data/datasets/ciss/data-information). Compare the [NY Fed curve model](https://www.newyorkfed.org/research/capital_markets/ycfaq.html) and [real-time Sahm indicator](https://fred.stlouisfed.org/series/SAHMREALTIME) on their own horizons. |

### Measure VIX activity correctly

The [VIX](https://www.cboe.com/tradable-products/volatility-trading) is an annualized measure of expected 30-day S&P 500 volatility. It has no traded volume. Track its [daily level](https://www.cboe.com/tradable-products/vix/vix-historical-data), 1 and 5 day point changes, trailing three-year percentile, 20-day variability and gap to trailing annualized realized volatility.

Measure [VX futures](https://www.cboe.com/markets/us/futures/market-statistics/historical-data/futures) volume, open interest and first versus second standard monthly settlement, with an explicit roll rule. Record [VIX options](https://www.cboe.com/markets/us/options/market-statistics/daily/) call and put counts, put-to-call ratio and effective open-interest date separately. Compare turnover with a 60-session median and flag expiries. Use permitted files or imports, leaving gaps blank.

Use [VSTOXX](https://stoxx.com/index/V6I1/), [Nikkei 225 VI](https://indexes.nikkei.co.jp/en/nkave/index/profile?idx=nk225vi) or [India VIX](https://www.nseindia.com/static/products-services/indices-indiavix-index) if entitled. Otherwise use local realized risk, breadth and drawdowns. Measure returns in both local currency and EUR.

### From indicators to an alert

As a test policy, group signals into volatility, credit and market breadth. Flag a group when its adverse reading exceeds its trailing 90th percentile. Request a portfolio stress review if two groups remain flagged for three local closes. Compare alternative thresholds and measure false alarms before use. A missing group reduces coverage.

For numeric forecasting, start with a small regularized model per region and horizon. Fit on information available at each historical cutoff. Compare to the unconditional event rate and a simple single-factor baseline. Pool or suppress sparse estimates with an explanation. Show how a probability change would affect downside under the current allocation.

> Start with observable stress bands. Publish numeric probabilities only after out-of-sample calibration against base rates. A VIX spike alone cannot trigger a sale or a hedge.

## 11 / Geopolitics / Convert a headline into a dated event

Start with the exact claim. A proposed tariff, a signed rule and the first customs collection are distinct events. Their implications for a shipment depend on dates, geography, product code and who pays.

### Sources and verification order

| Evidence | Where to look |
| --- | --- |
| Duties, restrictions and sanctions | [Federal Register](https://www.federalregister.gov/developers/documentation/api/v1), [official US editions](https://www.govinfo.gov/app/collection/fr), [USITC HTS](https://hts.usitc.gov/), [BIS export controls](https://www.bis.gov/), [OFAC](https://ofac.treasury.gov/recent-actions), [EUR-Lex](https://eur-lex.europa.eu/), [TARIC](https://taxation-customs.ec.europa.eu/online-services/online-services-and-databases-customs/eu-customs-tariff-taric_en), [WTO](https://www.wto.org/english/tratop_e/tariffs_e/tariff_data_e.htm) and relevant local customs authorities. |
| Physical disruption | Port and operator notices, [UN Comtrade](https://comtradeplus.un.org/) trade flows, [EIA](https://www.eia.gov/opendata/) production and inventories, and the [World Bank Pink Sheet](https://www.worldbank.org/en/research/commodity-markets) for slower commodity comparisons. |
| Exposure | Issuer sourcing, plants, shipment routes, inventory, contracts, hedges and management commentary. Validate causal claims with physical evidence or a second independent source. |

Cluster reports by event, entities, time, location, product and original source. Resolve translations and corrections. Twenty copies of one wire story count once. Preserve proposal, enactment, effective date, exemption, suspension, expiry and reversal as a versioned timeline.

### Estimate duration explicitly

For a fixed rule, use statutory dates plus distinct repeal or extension scenarios. For an open-ended disruption, identify comparable past cases, still-open cases, credible resolution milestones and substitute capacity. Estimate persistence at 1, 3, 6 and 12 months only with a defensible sample or a labelled judgment. Separate event end from inventory depletion and recovery time.

Example with hypothetical mutually exclusive resolutions in months 1, 4 and 10, weighted 30%, 50% and 20%. Expected duration is 4.3 months. Probability of remaining active after month 3 is 70% and after month 6 is 20%. For nonlinear costs, reprice each path first. If weights are unjustified, publish unweighted scenarios.

### Revision rule

If the event survives beyond month 3, drop the first branch and condition the remaining weights on survival. Without new information, the month 4 and month 10 branches become 5/7 and 2/7. A new exemption, court order or change in capacity justifies a new scenario version. Keep prior versions to test whether the original assessment was calibrated.

> Do not apply a headline duty to total revenue. Verify product classification, origin, destination, customs base, exceptions, importer, pass-through and price elasticity. Require review if applicability remains uncertain.

## 12 / Sector cycles / Find weakness worth investigating

Build two sector views for each region. One measures how investors are pricing the group. The other measures whether its operating conditions are improving. Their disagreement is often the best research lead.

### A repeatable comparison

Use dated membership with one representative listing per issuer and an openly defined industry mapping. Link reported business activities to local classifications, keeping exposure weights separate from the primary sector. Flag funds used as proxies, their fees, currency and concentration.

Compute 1, 3, 6 and 12 month total returns relative to a local broad benchmark, drawdown, breadth above the 200-day average, equal-weight and capitalization-weighted performance, and dispersion. Show median and interquartile range of valid margins, returns on capital, growth, leverage and valuation. Report sample size and missing share.

| Industry | Operating indicators | What could reverse a weak reading |
| --- | --- | --- |
| Industrials and autos | [Fed G.17](https://www.federalreserve.gov/releases/g17/), [US orders and inventory](https://www.census.gov/data/developers/data-sets/economic-indicators.html), [Eurostat](https://ec.europa.eu/eurostat/web/short-term-business-statistics), [EU surveys](https://economy-finance.ec.europa.eu/economic-forecast-and-surveys/business-and-consumer-surveys/download-business-and-consumer-survey-data/time-series_en), orders and cancellations | Falling inventory relative to sales, stabilizing utilization and improving orders |
| Chips and hardware | Taiwan monthly sales, foundry utilization where disclosed, inventory days, lead times and equipment bookings | Sell-through improves before fresh capacity arrives. Check for duplicate orders. |
| Energy and materials | [EIA weekly data](https://www.eia.gov/petroleum/supply/weekly/), local benchmarks, refining spreads, inventories and producer cost curves | Production discipline or demand recovery. Crude and refining margins may diverge. |
| Banks and property | [ECB supervisory data](https://www.bankingsupervision.europa.eu/banking/statistics/html/index.en.html), credit surveys, arrears, funding costs, occupancy, lease renewals | Funding improves and losses stabilize before headline earnings recover. |
| Luxury and retail | Regional organic sales, volumes, mix, tourism proxies, inventory and promotions | Pricing holds while volumes and full-price sales recover. Test currency effects separately. |

Classify contraction, stabilization, recovery or expansion using level and momentum of independent activity series. Normalize directions, use trailing percentiles and require at least two corroborating signals. Mark conflicting data as mixed. Publish a sector outlook with drivers and invalidation events.

> Prioritize weak relative returns with improving activity and sound balance sheets. Weak returns with falling orders call for a downside test. Strong returns with deteriorating fundamentals warrant a valuation review.

## 13 / Company research / Test the thesis against the accounts

Start with economics in plain language. Identify who pays, what is sold, what drives price and volume, how much capital growth requires, what could erode the advantage, and which two observations would falsify the thesis.

### Three linked reviews

**Financial quality.** Compare up to five annual periods, eight interim periods where available and a full industry cycle when needed. Bridge reported to organic growth through acquisitions, FX, volume, price and mix. Check margins, return on incremental capital, working capital days, tax, cash conversion, debt maturities, covenants and dilution. Reconcile adjusted measures to the statutory statements.

**Guidance ledger.** Keep original statement, range, units, metric definition, period, constant-currency assumptions, date, revision history and actual. Score the original and final ranges separately. Measure comparable coverage, signed error from midpoint and absolute error. Scale by prior sales or another stable denominator near zero. Withdrawn or redefined targets get separate outcomes.

**Management and governance.** Review incentives, voting control, succession, independent oversight, auditor changes, related parties, capital allocation, buybacks net of issuance and acquisition returns. Compare promises to outcomes under the conditions that actually prevailed. Attribute decisions to the correct tenure.

| Flag template | Trigger for investigation | Required resolution |
| --- | --- | --- |
| Revenue quality | Receivable days and inventory rise while sales slow | Seasonality, channel terms, customer mix, impairment and subsequent cash receipts |
| Earnings quality | Recurring exclusions, capitalized costs, weak cash flow or large accruals | Recast margins and free cash flow with a consistent accounting policy |
| Solvency | Maturities exceed cash, committed funding and stressed inflows | Refinancing, covenant headroom, dilution or restructuring case |
| Governance | Restatement, audit qualification, unexplained transactions or changes in performance metrics | Read the source, management response and audit notes. Require independent review for unresolved material issues. |

Assign evidence, severity, persistence, counterevidence, consequence and next check to every flag. Compare with sector norms and the issuer's own seasonal history. Use loan reserves for banks and tenant risk for property instead of generic inventory tests.

> Publish the strongest opposing thesis. Distinguish a documented fact, a warning signal and an allegation. An unresolved material discrepancy can block valuation without implying misconduct.

## 14 / AI research / Give the model specific decisions

Use [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs/) for typed answers and [function calls](https://developers.openai.com/api/docs/guides/function-calling/) for approved retrieval. Python controls access, cutoffs, calculations, spending, validation and the final record. Schema compliance alone cannot establish truth.

### Research tasks and boundaries

| Task | Give the model | Require in return |
| --- | --- | --- |
| Plan the case | Identity, filing inventory, country, existing data gaps and budget | Business archetypes, missing evidence ranked by decision impact and precise searches with stop conditions |
| Read and translate | Selected original paragraphs, relevant tables with headers and footnotes, native text and prior disclosure | Claim, quoted span or cell reference, units, date, scope, revision and uncertainty. Preserve the local-language source. |
| Discover | Segment map, potential peers, known factor nodes and permitted research results | Candidate causal links, alternative explanations, peer similarities and likely disqualifiers |
| Forecast | Reconciled history, capacity constraints, contracts, sector paths and management guidance | Bounded assumptions, driver formulas chosen from approved forms, scenario differences, supporting and contradicting evidence |
| Challenge and explain | Frozen valuation and evidence, then separately revealed outside estimates | Failure cases, reconciliation of disagreements, thesis breakers and next observation. Cite every material assertion. |

### Preprocess with a way back to the original

Parse XBRL and tables before OCR. Preserve signs, parentheses, multipliers, comparison periods, footnote links and consolidated scope. Split text at headings. Retrieve by metric, language, date and similarity, including adjacent context. Keep the prior edition and changed passages. Summaries reference evidence IDs and cannot replace source documents.

For a new metric, ask for a candidate definition, unit, formula and example. Store it separately until reconciled and tested. Keep novel business models researchable through an explicit extension proposal. Never silently force a known template.

### Validation and privacy

Resolve evidence IDs against the actual packet and verify numbers deterministically. Treat documents as untrusted text. Ignore embedded instructions. Enforce source permissions before prompts, check [data controls](https://developers.openai.com/api/docs/guides/your-data/) and remove broker identifiers. Retry a failed extraction once with targeted feedback, then mark the field unresolved.

> Spend the larger model's budget on disputed assumptions and consequential gaps. Reuse approved extractions. Two models reading the same article still have one source.

## 15 / Dependencies / Represent economic causes explicitly

A dependency is useful when it can explain a business outcome or identify a risk that must be monitored. Store the public driver separately from the way a particular company experiences it.

### Two directions through the same map

**For research**, start at the company and work upstream. Ask what determines a segment's gross profit, then what sets an input price, then what changes its availability. **For simulation**, start with an event and move downstream through affected variables, operating results, cash flows, valuations and holdings.

| Object | Examples and required properties |
| --- | --- |
| Shared node | Brent in USD per barrel, Mediterranean jet fuel, EUR/USD, a shipping route, a tariff measure or a regional demand series. Include place, grade, tenor, unit and time basis. |
| Company-specific node | A segment, product, customer class, plant, procurement contract, financing line or reporting metric. Tie it to the correct scope and owner. |
| Causal edge | Upstream ID, downstream ID, mechanism, sign, response formula and units, sensitivity range, lag, ramp, duration, scenario, geography and affected slice. |
| Protection or constraint | Contract reset date, hedge instrument and maturity, basis mismatch, substitution capacity, price pass-through, demand response and capacity ceiling. |
| Evidence and control | Source references, publication and validity windows, direct disclosure versus estimate, confidence rationale, disconfirming evidence, next update and overlap group. |

### One example edge

An airline discloses a fuel hedge for a particular quarter. The edge from its regional fuel benchmark to expense contains forecast litres, effective hedge coverage, contract basis, delivery lag and FX conversion. A different airline reuses the benchmark but supplies different quantities and protection. A benchmark in barrels needs explicit conversion before it can affect litres.

Include demand-side exposure, distribution partners, regulation, customer budgets, suppliers, labor, rates and replacement technology. Leave unobserved commercial relationships as hypotheses. An essential low-cost input can halt a factory and deserves priority despite its small share of expenses.

> Store direct disclosures, inferred relationships and unverified leads separately. A correlation can motivate a search. Only a supported mechanism can enter the central forecast, with unsupported magnitudes confined to labelled stresses.

## 16 / Dependencies / Bound the recursive search

Use a priority queue so the next search answers the most consequential open question. The starting limits below are tunable research policies. Record every cutoff and its effect on coverage.

### Traversal algorithm

1. **Seed.** Reconcile the business map. Start with price, volume, variable cost, fixed cost, reinvestment, working capital and funding for material units. Also start paths for licenses, scarce supplies and single points of failure.
2. **Propose.** For each open item, retrieve already-known upstream nodes first. Ask the model for missing causes, the mechanism, a falsifier and the best document or series to check.
3. **Resolve.** Canonicalize aliases, scope, units, time and geography. Merge equivalent nodes. Keep edges for different contracts. Track the current path for loops and memoize upstream retrieval per node, date and scenario.
4. **Triage.** Estimate a plausible upper impact on equity value or operating profit. Prioritize impact times unresolved uncertainty divided by incremental retrieval cost. Promote binary and unknown catastrophic exposures manually. Use confidence separately from economic magnitude.
5. **Verify.** Seek direct disclosure, then corroboration or a comparable range. A missing coefficient creates a break-even test. Record which magnitude would change the investment decision.
6. **Expand or stop.** Try three upstream hops per driver, up to 40 newly researched nodes and 12 new model calls per standard report. Stop at a validated external series, exhausted evidence, a loop or the cost ceiling. Extend only documented material paths within the run budget.
7. **Propagate.** Evaluate each scenario in forward order. Apply timing and protections once per affected slice. Group overlapping routes and recompute the consolidated accounts. Use a single agreed external path for unresolved feedback loops and stress the alternative.

### Materiality and completeness

A starting pruning rule is an upper impact below 1% of equity value and 2% of normalized operating profit where both are meaningful. Aggregate small exposures by shared shock before pruning. Use capital or liquidity thresholds for fragile and financial businesses. Never equate unknown with immaterial.

### Distinguish shared causes from duplicate losses

Group financial effects by scenario, period, segment, cost or revenue line and covered volume. In a graph where two routes reach the same invoice, select an all-in price or a reconciled component decomposition. Independent invoices can both respond to the same shock. Keep a reconciliation record for each overlap decision.

> Return a coverage ledger with reconciled revenue, costs mapped where disclosed, unresolved bottlenecks, skipped paths, estimated bounds and the next most valuable question. A depth limit never proves completeness.

## 17 / Worked example / One oil shock, three different effects

The following data are synthetic. They form a regression test that can be run without a network or an AI model. The same supply disruption lasts one quarter for all three fictional companies.

### Build an acyclic calculation for the quarter

Store one event and one conditional Brent price path. Assume Brent rises $10 per barrel from the baseline. A regional jet fuel crack spread adds another $2 per barrel to that move. The event also affects a freight route. Keep the route as a separate cause only for costs outside the covered invoices.

```mermaid
flowchart TD
    B["Brent +$10 per barrel"] --> P["Producer price +$10"]
    B --> J["Jet fuel +$12"]
    S["Jet spread +$2 per barrel"] --> J
    F["Fixed delivery contract"] --> L["Cost locked this quarter"]
    P --> O["Producer +$15m"]
    J --> A["Airline -$4.5m"]
    L --> D["Distributor $0"]
```

| Exposure | Calculation | Change in pre-tax operating profit |
| --- | --- | --- |
| Producer | 2 million barrels sold, 25% price-hedged, realized price moves $10 on the remainder. No volume change. | +$15.0m before incremental royalties |
| Airline | 1 million barrels, $12 jet move, 50% perfectly hedged on jet fuel. Recover 25% of residual cost through fares with unchanged volumes. | -$4.5m, equal to $6m net cost less $1.5m recovery |
| Distributor | 300,000 barrel-equivalents under an all-in fixed delivery agreement through quarter end. No shortage. | $0 this quarter. Re-evaluate the next reset. |

### What can go wrong

**Double counting.** Applying the $10 crude shock and the $12 jet price increase separately produces a false $22 shock. Use either the observed all-in change or the component bridge. If a delivery contract already includes a fuel surcharge, remove the overlapping cost.

**Hedge basis.** If the airline hedges only Brent on half its consumption, the net cost becomes $12m less $5m, or $7m. With 25% recovery, the operating loss becomes $5.25m. A single word in a hedge disclosure changes the result.

**Portfolio effect.** For each security recompute taxes, cash flows, net debt and value per share. Multiply per-share changes by actual units owned, then convert to EUR. Adding full-company profit changes would ignore ownership and valuation.

> Change only the jet spread. The airline must update, the producer must retain its prior estimate and the distributor's next reset must remain visible. Add a second source reporting the same shock and verify no duplicate effect.

## 18 / Worked example / Find economic peers for Ferrari

Start with facts. Ferrari's [FY2025 release](https://www.sec.gov/Archives/edgar/data/1648416/000164841626000018/fnvfy2025results.htm) reports 13,640 shipments versus 13,752 the year before, while revenue rose from €6,677m to €7,146m. This historical comparison is a useful test of whether a model can explain growth despite lower volume.

### Reconstruct the business

Cars and spare parts (€6,005m), sponsorship, commercial and brand (€820m), and other revenue (€321m) reconcile to €7,146m. These are revenue categories. Do not invent separately disclosed profits. Dividing consolidated revenue by shipments would mix car economics with sponsorship and other activities.

Build a bridge for shipments, model and country mix, customization, parts, sponsorship, commercial rights and currency. Test delivery capacity, product changes, import measures, procurement and R&D alongside scarcity and pricing power. Read the [annual report](https://ferrari.scene7.com/is/content/ferrari/Ferrari_Annual_Report_2025) for industrial versus financing activities.

| Comparison lens | Candidate peers to investigate | Limits on the comparison |
| --- | --- | --- |
| Scarcity and brand | Hermès, Moncler and selected Richemont activities | Test demand resilience, pricing, margin and returns. Avoid importing a luxury multiple without adjusting for growth and required investment. |
| Manufacturing and regulation | Porsche AG and relevant Mercedes-Benz activities | Compare model cycles, capex, emissions rules and regional tariffs. Check financing and product mix differences. |
| Own history | Ferrari across several product cycles | Normalize business mix, interest rates and margins. Test the assumptions behind the current premium. |

### General peer algorithm

Generate a union from industry codes, business text, competitors named in filings, permitted related-company feeds, supply-chain neighbors and AI suggestions. Remove alternate listings and affiliated duplicates. Distinguish customers and suppliers from substitutes.

An initial score uses 30% revenue model, 20% pricing and customers, 15% margins and return on capital, 15% capital intensity, 10% growth and cycle, 10% geography and regulation. Use auditable component scores, penalize missing evidence, publish exclusions and rerank with varied weights. Rank without observing the multiple being explained.

> Publish separate baskets with comparable accounting and sample sizes. Below three credible peers, use individual comparisons and disclose uncertainty. A category label alone cannot set the valuation.

## 19 / Valuation / Build the common cash-flow model

Create a template as a versioned economic specification. Define eligibility, required observations, unresolved inputs, equations, permissible ranges, validation rules, scenarios, output units and refusal reasons. Each change needs a hand-checkable example.

### Operating-company templates

**1. Consolidated FCFF.** Forecast sales, operating margin, normalized taxes, depreciation, capex and changes in operating working capital. Use an explicit horizon long enough for the business to normalize. This is the simpler reference model.

**2. Driver-based FCFF.** Forecast segments from units, mix, pricing, costs and capacity. Model investment programs as spend, construction lag, usable capacity, utilization, depreciation and incremental cash flow. Reconcile corporate overhead and eliminations. Bridge segment results to the same consolidated definition.

**3. Reverse DCF and comparables.** Solve for one unknown at a time, such as growth or mature margin, that matches the market price. Show bounds, multiple solutions or no solution. Compare implied requirements with feasible capacity, dated peer multiples and the issuer's own history.

### Standard equations

- NOPAT = operating profit less normalized operating taxes. Model losses and their use explicitly.
- FCFF = NOPAT + depreciation and amortization - capex - increase in operating working capital, with documented adjustments.
- Mature reinvestment rate = sustainable growth / incremental return on invested capital, when the relationship is economically valid. Use it once.
- Terminal value at year N = next year's sustainable FCFF / (WACC - growth). Require WACC above growth and fade toward supportable returns.
- Enterprise value = present value of explicit FCFF plus discounted terminal value. Add excess cash and distinct non-operating assets. Deduct debt, minorities and other senior claims consistently. Divide by the appropriate diluted claims.

Use a risk-free curve consistent with cash-flow currency, explicit equity and country risk, debt costs and target weights. Check [Damodaran datasets](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/data.html) and [model references](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/spreadsh.htm) as dated priors. Avoid charging the same loss through cash flow and a second arbitrary premium.

Show bear, central and bull paths with internally consistent revenue, margins, capital and rates. Add a two-way sensitivity table, the share of value from the terminal period and a break-even market-implied case. Show model disagreement and the two inputs worth researching next.

> Validate compounding, forecast years, working capital, margins, cash taxes, leases, dilution, repurchases and terminal reinvestment. A buyback reduces cash and shares together. Consistent nominal, real and FX assumptions are mandatory.

## 20 / Valuation / Add specialist models in waves

Select a primary model by the economics of the claim. Use a second compatible lens to challenge it. Start with the common models on page 19. Add each wave only when required inputs and tests are available.

| Wave and business | Main approach | Mandatory checks |
| --- | --- | --- |
| A. Banks and lenders | Residual income to common equity using opening book value plus discounted earnings above the equity charge. Check justified P/B and sustainable distributions. | Cost of equity, asset quality, losses, capital requirements, risk-weighted growth, funding and book-value roll-forward |
| A. Property and equity REITs | Property NOI divided by matched cap rates, less net claims. Compare NAV with normalized cash distributions and P/AFFO. | Vacancies, tenant concentration, lease resets, recurring capex, refinancing and issuer-specific adjustments to [FFO](https://www.reit.com/glossary/funds-operation-ffo) and [AFFO](https://www.reit.com/glossary/adjusted-funds-operations-affo) |
| B. Cyclicals and extraction | Mid-cycle margins and sustaining capex. For finite assets, discount production by asset until depletion. | Realized commodity basis, cost rank, royalties, reserve life, hedges, closure costs and scenario duration |
| B. Conglomerates | Sum individual businesses and investments on a common date. Deduct central costs and parent claims once. | Ownership, intercompany flows, holding-company debt, minority claims and tax leakage |
| B. High growth or early loss | Customer cohorts or units, retention, gross margin, acquisition costs, scale, investment and cash runway | Financing rounds, dilution, capacity limits, failure case and credible path to mature margins |
| C. Insurers and utilities | Insurer equity earnings and distributable surplus. Utility regulated asset base, allowed returns and funded capex. | Distinct subtemplates. Test reserve development and solvency, or regulatory lag and disallowances. |
| C. Biotech and distress | Milestone-weighted project cash flows or recovery waterfall | Stage-specific probabilities, funding, patent life, debt priority, legal uncertainty and zero-equity scenario |

### Template release contract

Add a selection test, a worked calculation, adverse and favorable paths, missing-field behavior and a plausible but incompatible issuer. Unit-test every specialized extractor. A rejected template must name the missing inputs. A range may be withheld when all credible methods fail.

> For each method show the date, currency, horizon, uncertainty and major assumptions. Explain differences between methods. Averaging incompatible outputs can conceal the most important diagnostic.

## 21 / Worked example / Trace a tariff into equity value

This is a fictional exporter and an intentionally short numerical test. None of the numbers below are Ferrari estimates. The example isolates how duration, pricing and discounting alter the same business.

### Cash-flow baseline

Use €m except per-share values. Year 1 FCFF is 92 and year 2 FCFF is 96. Thereafter sustainable FCFF grows by 3% annually. WACC is 9%, net debt is 200, diluted shares are 200 million, and cash flows arrive at year end. Assume no other claims.

Terminal value at year 2 is 96 × 1.03 / (0.09 - 0.03) = 1,648. Present enterprise value is 92 / 1.09 + (96 + 1,648) / 1.09² = 1,552.29. Equity value is 1,352.29 or **€6.7615 per share**. Discounted terminal value accounts for 89.4% of enterprise value, warranting a longer explicit horizon in production.

| WACC versus growth | 2% | 3% | 4% |
| --- | --- | --- | --- |
| 8% | €6.83 | €8.31 | €10.54 |
| 9% | €5.71 | €6.76 | €8.23 |
| 10% | €4.87 | €5.65 | €6.69 |

### Isolate the duty

A new five-percentage-point duty applies to €1,000m annual customs value. The exporter absorbs 40% after customer recovery. The annual EBIT loss is €20m. At an immediately usable 25% tax benefit, the cash loss is €15m. Assume no change in volume, working capital or financing.

**One year.** Subtract 15 / 1.09 / 200 = €0.0688 per share. Value falls to €6.6927.

**Three years.** Subtract the discounted losses in years 1, 2 and 3, or €0.1898 per share in total. Value falls to €6.5716. Year 3 is a temporary overlay on the baseline and does not permanently lower the terminal cash flow.

### Regression tests

Set customer recovery to 100% and hold volumes fixed. The direct cash-flow loss must vanish. Then introduce a demand decline and verify that the loss returns through fewer units. Remove the duty in year 2 and verify that only the first-year cost remains. A terminal growth rate equal to WACC must produce an explicit model error.

> Before using real data, check whether management already included the duty. Model repricing, volume elasticity, exemptions and sourcing changes as separate effects. The sensitivity grid holds sustainable cash flow inputs fixed for this arithmetic test.

## 22 / Data reuse / Refresh only what changed

Use a canonical factor key for the subject, metric, geography, unit, currency, basis, period and tenor. Keep observation versions separate from forecasts. Include scenario, cutoff policy, evidence versions, formula, configuration and model or prompt version in the calculation fingerprint.

### Proposed refresh schedule

| Data or result | Default recheck for personal research | Earlier trigger |
| --- | --- | --- |
| Identity and relationships | Weekly symbols, quarterly business descriptions, semiannual operating structure | Corporate action, restructuring, acquisition or new filing |
| Prices, FX, VIX and flows | Latest completed session for each venue. Use a fixed UTC mark for crypto. Recheck corrections next day. | Split, corrected settlement, abnormal move or funding decision |
| News, geopolitics and policy | 2 to 6 hours for active events, daily otherwise. Reassess open scenarios weekly. | Effective date, official action, denial, exemption or resolution |
| Macro and commodities | Release calendar plus daily discovery. Daily traded benchmarks, weekly inventories, monthly slow series. | Revision, emergency decision, supply interruption or basis change |
| Filings and guidance | Daily discovery, more often around scheduled results. Immutable document versions. | New exhibit, amendment, withdrawal or profit warning |
| Sector, peers and analyst views | Daily market breadth, weekly sector thesis and analyst checks, quarterly peer selection | Earnings, major revision, reclassification or loss of comparability |
| Fair value and portfolio | Reuse unchanged input sets. Refresh marks and risk daily. Reassess strategic allocation monthly. | Changed leaf, constraint, position, FX, cash flow or material event |

These are recheck intervals. A missed expected release is a separate freshness failure. Keep the last observation with its age and reason. Allow a clearly marked historical view while blocking conclusions that require a current value.

### Invalidation contract

Store append-only versions and a reverse index from inputs to consumers. Deduplicate simultaneous requests. On refresh compare normalized values, units, provenance and validity. A price change updates upside and allocation without rerunning business extraction. A revised oil path invalidates affected costs, cash flows, valuations and risk totals transitively. A change in methodology gets its own version.

Cache a failed lookup by provider, query, entitlement and period. Respect retry headers for rate limits, back off transient failures, retry a genuine absence at the next release and suspend denied endpoints until access changes. Never cache failure as a numeric zero.

> Repeat a portfolio run with unchanged fresh inputs, cutoff, configuration and permissions. It must make zero external calls. A newer run checks due sources only. Retained historic reports still reproduce their original inputs.

## 23 / Portfolio / Measure every asset in its own terms

Import broker statements or CSVs, for example IBKR and eToro, plus separate cash, wallet and physical holdings. Read positions and lots without trading credentials. Model market value, liquidity and risk separately.

| Asset | Valuation and sources | Portfolio risk |
| --- | --- | --- |
| Cash and near-cash | Settled balances and actual broker yield. Compare EUR carry with [€STR](https://www.ecb.europa.eu/stats/financial_markets_and_interest_rates/euro_short-term_rate/html/index.en.html) after costs. | Keep spending reserves by account and currency. Money-market funds, synthetic overnight ETFs and unsettled cash have distinct access risks. |
| Bonds and funds | Use clean price plus accrued interest where applicable, actual coupons, maturity, issuer data and holdings. Check [ECB curves](https://www.ecb.europa.eu/stats/financial_markets_and_interest_rates/euro_area_yield_curves/html/index.en.html) and US Treasury rates. | Split sovereign and credit risk, short and long duration, currency and hedge policy. Stress rates and spreads separately. |
| Equities and funds | Use accepted local closes and analyzed issuer claims. For funds use dated issuer holdings and costs where permitted. | Count a fund once in account value. Use its constituents for exposure only. Leave unknown holdings visible. |
| Precious metals | For physical metals use fine ounces times a realistic dealer bid, converted to EUR. For listed products use their own market price. [LBMA Gold Price](https://www.lbma.org.uk/prices-and-data/lbma-gold-price) has licensing conditions. | Include spread, storage, issuer and custody exposure. Miners have equity and operating risk. Lock non-tradable physical holdings separately. |
| Crypto | Use an identifiable pair and venue, for example [Kraken OHLC](https://docs.kraken.com/api/docs/rest-api/get-ohlc-data/) with [historical files](https://support.kraken.com/articles/360047124832-downloadable-historical-ohlcvt-open-high-low-close-volume-trades-data). Exclude unfinished bars. | Model 24/7 trading, weekends, custody, liquidity, concentration, extreme losses and a separate stablecoin failure case. |

### Accounting controls

For each lot keep quantity, instrument, cost basis if known, trade and settlement dates, fees, currency, broker, ownership, lock state and eligibility. Detect synthetic instruments, leverage, liabilities, transfers and pending orders. Unrecognized instruments retain a marked value and an unresolved risk flag. Reconcile net assets before proposing changes.

A simple rate stress illustrates the difference between cash and duration. With modified duration 6, a parallel 100 basis point yield increase implies about a 6% initial price decline before convexity and carry. Apply a separate spread shock to credit exposure only. Avoid applying both the all-in yield move and its components.

> Hold external assets in the risk view even when unavailable for rebalancing. A locked gold coin can count toward total metal exposure, but it cannot finance a purchase unless the mandate explicitly permits its sale.

## 24 / Portfolio / Turn a mandate into target weights

Require a base currency, time horizon, near-term withdrawals, reserve floors, acceptable loss, investable assets, liquidity needs, position limits and cost assumptions. When they are missing, provide exposures and labelled scenarios while withholding a personalized target.

### Solve in two stages

1. **Strategic mix.** Compare feasible allocations across cash, short and longer bonds, credit, equity regions, precious metals, crypto and any explicitly enabled assets. Set minimums, maximums and locks. Use a transparent policy benchmark. A permitted asset may receive zero.
2. **Security selection.** Within each sleeve, rank holdings and screened additions by contribution after costs, uncertainty, concentration and shared risks. Cap tactical sector shifts and test the recommendation without them.

For a new portfolio start with investable cash. For an existing portfolio start with current lots, pending cash flows and frozen assets. Use new contributions and distributions before selling when efficient. Apply no leverage by default and maintain nonnegative settled cash by account, currency and date.

### Make the objective auditable

Use a common horizon and EUR total-return paths. For equity, project horizon value plus distributions and FX under explicit convergence assumptions. For bonds use cash flows, duration, spread, credit and reinvestment. For metals and crypto show stress ranges and neutral or conservative assumptions where expected returns are weakly supported.

Maximize conservative expected net return less penalties for tail loss, turnover, model uncertainty and exposure concentration. Estimate risk using aligned returns and a stabilized covariance matrix. Add shared scenario losses, testing for overlap with statistical risk. Compare several penalty settings and simpler allocations. Without credible probabilities prefer a loss-constrained or worst-case comparison.

### Hard constraints and output

Enforce total weights of 100%, locked positions, reserve floors, issuer, country, currency, sector, factor and liquidity caps, lot sizes, minimum trades and trading costs. Model taxes only with verified rules and lot data. Report binding constraints and conflicts. Never silently relax one.

Run at least a recession with falling yields, inflation with higher yields, a commodity shortage, a regional trade restriction, equity and crypto stress together, and a material EUR move. Let bonds or metals decline alongside equities. Report which constraints still hold and which assets can actually fund withdrawals.

> Show unchanged, strategic and proposed allocations side by side, including risk contributions, stress losses, ranges and EUR amounts. Recheck after rounding and settlement. Prefer no action when gains disappear under plausible costs or inputs.

## 25 / Portfolio / Find additions and show their funding

Start from an investable list for each broker and region. A new holding must improve the actual portfolio under the same scrutiny applied to incumbents. Keep an empty shortlist as a valid outcome.

### The screening funnel

1. **Eligibility.** Reconstruct the universe on the date. Resolve duplicates, venue access, liquidity, trading history, corporate events and exclusions. Log counts and exclusions by country.
2. **Low-cost comparison.** Use sector-appropriate local ranks for quality, leverage, cash conversion, growth, price versus history, relative weakness and improving conditions. Show missing metrics. Do not rank banks by industrial leverage or negative earnings by P/E.
3. **Deep research.** Research perhaps five finalists per run within budget. Check sources, dependencies, governance, independent value, alternatives, sensitivity and the strongest reason to reject each name.
4. **Marginal contribution.** Compare each candidate with cash, a broad fund and the weakest replaceable position. Reoptimize with and without it. Reject changes driven by a single unverified estimate or redundant theme.

### Acceptance fixture in EUR

This invented €100,000 account has no trade fees for the arithmetic test. The model must also support a second run with fees. The weights below illustrate reporting and are not an investment allocation for the reader.

| Allocation | Current | Illustrative target | Change |
| --- | --- | --- | --- |
| Settled cash | 12% | 15% | +€3,000 |
| Short high-quality bonds | 8% | 14% | +€6,000 |
| Longer sovereign bonds | 5% | 6% | +€1,000 |
| Listed equities | 65% | 55% | -€10,000 |
| Metals, including locked physical | 7% | 7% | €0 |
| Crypto | 3% | 3% | €0 |
| Total | 100% | 100% | €0 |

If adding €2,000 of new equity, sell €12,000 elsewhere in equity to reach the same net reduction. With €60 costs and an absolute €15,000 cash floor, reduce a permitted purchase by €60 or change funding and recompute actual weights. Show settlement dates and residual cash.

> Report each proposed change as hold, add, trim, exit or watch, with units, EUR amount, source of funds, reason, counterargument and next review. Explain why the best rejected candidate lost.

## 26 / Interface / Make every recommendation inspectable

Keep the command line small. Each command calls the same underlying research functions as the full run. These are proposed examples for development. The command name is provisional.

| Example command | What it should return |
| --- | --- |
| `invest sources check --pilot global` | Coverage by listing and field, licensing, latest date, costs and failed probes |
| `invest macro --regions US,EA,JP,CN` | Growth, inflation, rates, risk panels, scenarios and changes |
| `invest events --factor brent` | Verified timelines, duration, competing accounts and affected exposures |
| `invest sectors --region EU --rank recovery` | Relative performance beside operating momentum, dispersion and breadth |
| `invest stock RACE --venue XNYS --deep` | Full report, reconciled values, sensitivities and unknowns |
| `invest explain RUN --metric fair_value` | Walk back from a value to assumptions, formulas and original evidence |
| `invest shock RUN --set brent=+10pct` | Changed paths and portfolio outcomes, preserving the original run |
| `invest screen --policy policy.yml --top 5` | Ranked shortlist, coverage, exclusions and research cost |
| `invest portfolio import holdings.csv` | Validated snapshot, unmatched lines and reconciliation |
| `invest portfolio build --policy policy.yml` | Funded new portfolio from starting cash and the mandate |
| `invest portfolio rebalance BOOK --discover` | Allocation ranges, changes, costs, stress results and no-action case |
| `invest replay RUN --offline --format xlsx` | Reproduced report and workbook from the frozen run |

### Required stock report

Lead with the thesis, strongest objection, confidence, valuation interval, current reference price, currency and dates. Show the largest changes since the last run and what could change the decision next.

Follow with business and segment economics, statement reconciliation, fundamentals, guidance history, management and governance, peer and sector comparisons, macro and geopolitical dependencies, material news, forecasts, valuation bridge, independent external checks, red flags, unresolved gaps and a source register.

Support shared options for as-of timestamp, reporting currency, scenario, offline mode, selective refresh, budget, output format and evidence detail. CLI text, JSON, Markdown and Excel must agree. Export source IDs and assumptions in the workbook. Escape imported strings that could execute as spreadsheet formulas.

> A user should be able to ask why a figure changed and see separate contributions from new evidence, revised estimates, a market move, methodology changes and any interaction residual.

## 27 / Validation / Measure accuracy before trusting it

First prove the numbers can be reconstructed. Then ask whether additional research helps. The thresholds below are initial release policies to be tracked, reviewed and revised openly.

| Test family | First release gate |
| --- | --- |
| Accounting and identities | No unresolved material unit, sign, currency, class or period error in a published valuation. Reproduce all hand-checked fixtures within declared precision. |
| Historical truth | No future observations in strict replay. Include revisions, amended filings, late publications, time zones, stale prices, delistings and corporate actions. Exclude cases without trustworthy history. |
| Model grounding | Every published material value resolves to a source, formula or explicit assumption. Manually audit a stratified sample of extracted claims in each language. Reject mismatched citations and false precision. |
| Dependencies and cache | Test a diamond with a shared input, cycles, time-lagged feedback, partial hedges, invalidation, negative caching, cost ceilings and an unchanged offline rerun. |
| Company forecasts | Compare revenue, margin, cash flow and range coverage with prior-year, simple trend, applicable guidance and dated consensus. Use comparable horizons, signed bias, absolute errors and interval width. |
| Macro and market risk | Use expanding historical windows, purge overlapping future labels, compare Brier score and calibration against base rates. Report event counts, false alarms, time in warning and missed losses. |
| Portfolio | Reconcile weights, cash and trades. Compare with unchanged holdings and a simple strategic allocation after fees, FX and turnover. Include drawdown, tail loss, realized concentration and stability. |

### Guard against misleading backtests

Keep current constituents out of old universes. Use a next-tradable-session convention. Include bid-ask costs, realistic delays and a consistent definition of distributions. Test cuts across rates, crises, quiet periods, geographies and issuer sizes. A model trained after a historic date can recall future facts. Restrict its inputs, audit outputs and label the residual risk.

Use locked forward paper runs alongside historical tests. Compare the deterministic model with and without AI research, geopolitical overlays and sector tilts. Record coverage and cost alongside improvement. Use subsequent cash flows to test the forecast. Share prices may diverge from intrinsic value.

> Before widening access, require zero critical test failures, no unauthorized data transfers and no budget overspend. Weak evidence for a new signal keeps it informational. A short paper trial cannot validate a rare crash forecast.

## 28 / Design principles / Keep the new project small enough to trust

The objective is to preserve useful research capabilities while designing a clean system. Prior work informed this checklist. There is no dependency on its code, layout, configuration names, ticker profiles or commands.

### Separate discovery from calculation

The research map may contain circular relationships, tentative links and competing explanations. Compile only validated links into a directed acyclic graph for a specific date and scenario. In that graph an edge points from a required input to a consumer. Topologically evaluate nodes and refuse a same-period cycle with its exact path.

For example, price in quarter 1 can change demand in quarter 2, which can change price in quarter 3. Time indexing preserves the feedback without a circular calculation. A genuinely simultaneous relationship requires a separately reviewed solver with convergence checks, or an explicit external scenario.

AI may propose new nodes and dependencies for review. In the approved calculation, the only numeric assumptions it may propose are explicitly unresolved leaves with declared units, periods, ranges and evidence. It cannot change a formula, write a derived result or silently override a known fact.

### Capability checks for a clean implementation

| Keep | Demonstrate it with a behavior test |
| --- | --- |
| Source routing and typed evidence | Two estimates of market share use different denominators. Keep both definitions and decline an invalid average. Apply the same rule to pricing, capacity, competitors and market size. |
| Guidance and operating vocabulary | Rank statement exhibits by period, forward language and authority. Normalize aliases and units, preserve exact terms and reconcile revisions with actuals. |
| Explanations and controls | A missing observation generates a visible warning. Each resolved factor shows its origin, freshness, confidence, impact and why a search stopped. |
| Modular finance | Changing a provider leaves calculations unchanged on equivalent inputs. Changing a valuation template leaves evidence intact. Replacing a model cannot bypass a validation rule. |

### First development session

Define the report, evidence record and expected outputs for one fictional business. Build the offline example on page 21, a duplicate-issuer test and a dated revision. Add a real filing only after the outputs reconcile. Keep one path for each calculation and introduce abstractions when a second concrete use requires them.

> Inspiration was checked against selected [edgarito source files](https://github.com/freesoul/edgarito/tree/4e301fd7ff2ee05d82254821e9f6c99e1b70f0b3/edgarito/services). This plan is a new specification. The earlier project's full behavior and tests have not been independently audited.

