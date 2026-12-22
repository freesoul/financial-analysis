# Milestone 7.0 — Portfolio Inventory and Accounting

**Scope:** generic read-only portfolio ingestion and accounting infrastructure. No trading, broker write permissions, optimization, allocation recommendations or Milestone 7.1 optimization were implemented.

## Entry points

```bash
# Import synthetic or user-provided statements (CSV/JSON; read-only local file import)
invest portfolio import --broker ibkr|etoro|generic|manual --file <statement> \
  --portfolio <portfolio.json> [--base-currency EUR] [--fx-rates <fx.json>] [--account <override>]

# Views/reports (text or JSON; --analysis-results optional enrichment only)
invest portfolio validate --portfolio <portfolio.json> [--as-of YYYY-MM-DD] [--format text|json]
invest portfolio overview --portfolio <portfolio.json> [--analysis-results <analysis.json> ...]
invest portfolio accounts --portfolio <portfolio.json>
invest portfolio asset-classes --portfolio <portfolio.json>
invest portfolio currencies --portfolio <portfolio.json>
invest portfolio exposures --portfolio <portfolio.json> [--analysis-results ...]
invest portfolio issuers --portfolio <portfolio.json> [--analysis-results ...]
invest portfolio data-quality --portfolio <portfolio.json> [--analysis-results ...]
```

All commands only read/write local statement input and canonical portfolio JSON. No broker connections, order submission, rebalancing or recommendations exist.

## Architecture (`src/invest/portfolio/`)

| Module | Responsibility |
|---|---|
| `importers.py` | Read-only statement parsers: Interactive Brokers Activity Statement CSV (section Header/Data format), eToro account-statement CSV, flexible generic CSV/JSON (`row_type`-driven) and manual asset JSON. Preserves every raw row and source file SHA-256 in each import batch; parser version recorded. |
| `accounting.py` | Canonical portfolio merge, idempotent imports, corporate actions, FX translation, valuation/price fallback, issuer/instrument/listing/lot identities, cash/reserved/locked accounting, look-through exclusion, exposures, analysis enrichment, broker reconciliation and validation. |
| `reporting.py` | Human-readable and JSON views for overview, accounts, asset classes, currency, sector/geography, issuer concentration, validation and data quality. |

## Identities and provenance

- **Issuer** (`issuers`): normalized issuer identity (ticker/name/LEI-like key), sector, country and tickers. ADR/ordinary listings share issuer identity; issuer concentration combines them without merging distinct instrument custody lots.
- **Instrument** (`instruments`): economic instrument (ISIN preferred; asset class: equity, fund/ETF, bond, money_market, physical_precious_metal, listed_precious_metal, crypto; maturity/coupon/underlying-link).
- **Listing** (`listings`): exchange/ticker/currency/ADS ratio; duplicate listings and ADRs remain separate listings under the same issuer/instrument where ISIN/instrument_id matches.
- **Account** (`accounts`): broker/account id, account name/type, base currency, external wallet/vault accounts.
- **Lot** (`lots`): individual holdings and tax lots with quantity, cost basis/currency, acquisition date, price/market value/currency, locked/restricted/nontradable/external flags, source batch and raw row index.
- **Transactions** (`transactions`): buy/sell/trades, dividends, withholding tax, fees, deposits, withdrawals, interest, transfers with raw provenance; statements' positions are authoritative for inventory, trades/transactions remain for audit and reconciliation.
- **Import batch** (`imports`): import_id, broker, source filename, SHA-256, parser version, timestamp, row count and **full raw rows preserved**. Duplicate identical imports are idempotent (same batch is not re-applied); duplicate canonical lot IDs across batches are rejected/warned rather than double-counted.
- **FX** (`fx_rates`): base-currency-per-foreign-currency rates with as-of/source. Missing rates are explicit errors; unconvertible values are excluded from base totals rather than assumed 1:1.

## Accounting definitions and safeguards

- **Invested value** = base-currency market value of all non-cash positions/lots (including locked/restricted and external/physical assets).
- **Liquid positions value** = non-cash positions that are not locked/restricted/nontradable.
- **Available cash** = settled cash − reserved cash (pending orders) − locked cash, per account/currency, converted to base.
- **Total cash** = settled + unsettled cash (settled includes reserved/locked cash; reserved/locked is not spendable but remains an asset).
- **Liquid value** = liquid non-cash positions + available cash.
- **Illiquid/restricted value** = total net assets − liquid value (locked/restricted positions, reserved/locked cash, unsettled cash).
- **Total net assets** = invested value (all non-cash positions) + total cash. Fund look-through rows are marked `counted_in_nav=false` and are **never added to NAV**, so a fund position and its look-through exposures are not double counted. External assets (physical gold vault, self-custody crypto wallet) are counted once in their external account; duplicate lot IDs are rejected/warned.
- **Pending orders/reserved cash**: reserved cash is taken from Cash Report when present; otherwise pending order reserved cash is used (never both); pending orders are listed separately.
- **Corporate actions**: splits/reverse splits adjust quantity inversely to price while preserving total cost basis and market value; ticker-change/merger remaps the listing; spin-offs/other terms are flagged for manual review. Action history is preserved on lots; corporate actions are non-destructive (raw imported lots remain in provenance).
- **Valuation/price**: uses statement market value/price; if absent and company analysis is linked, uses analysis market price × quantity; if still absent, uses cost basis with an explicit warning; if none, excludes from totals with an error. No valuation is required to include a position in inventory.
- **Reconciliation**: broker statement total net assets per account is converted to base currency and compared with computed account NAV using explicit tolerance (`max(tolerance, 0.5% of broker total)`), exposing pass/discrepancy and degree of difference.
- **Data quality**: validation reports errors/warnings/info for missing FX, missing prices, missing identity/ISIN, duplicate lots/transactions, corporate-action review, broker discrepancies, pending-order reserved cash without cash balance, imports, raw rows preserved, and unavailable analysis links. Missing company analysis or valuation does **not** remove a position from inventory or invalidate the accounting.

## Optional company-analysis integration

`--analysis-results` accepts existing `invest analyze` result JSON(s)/directories or M6 report JSON. It enriches positions with company name, sector, country, valuation availability, confidence and eligibility flags (`eligible_for_portfolio_risk_analysis`, `eligible_for_valuation_driven_allocation`, `manual_review_required`). Positions without analysis remain in inventory marked `analysis.status = not_available`; research-only or conditional companies remain usable for inventory/risk with flags. External analyst consensus is not required.

## Synthetic verification fixtures

Under `fixtures/synthetic/portfolio/`:
- `ibkr_statement.csv` — multi-currency account with stock/ADR duplicate issuer, tax lots, ETF/fund, bond, money-market instrument, locked/restricted position, settled/unsettled/reserved/locked cash, dividend/fee/deposit/withdrawal transactions, pending order and broker total.
- `etoro_statement.csv` — stocks, crypto, listed-gold ETF, ETF fund, cash, deposit/dividend/fee and total, imported under account `ETORO123`.
- `generic_portfolio.csv` — flexible generic CSV position/cash/dividend rows for a GBP account.
- `manual_assets.json` — external physical gold vault and self-custody ETH wallet plus fund look-through exposure rows (not counted in NAV).
- `fx_rates.json`, `analysis_enrichment.json` — synthetic FX and analysis enrichment metadata.

The combined fixture produces a reconciled multi-account portfolio: EUR base, total net assets ≈ **€47,440.63**, invested value **€34,368.65**, liquid value **€26,740.63**, available cash **€10,071.98**, total cash **€13,071.98**, locked/restricted positions **€17,700**, broker reconciliation **pass** (IBKR and eToro), zero errors/warnings, with look-through exposure **€2,000** excluded from NAV. Tests cover idempotency, duplicate lot detection, split/ticker-change corporate actions, missing FX and broker discrepancy exposure, analysis enrichment/price fallback, and every CLI import/view (JSON/text/output file).

## Limitations and real-statement compatibility

- Only synthetic statements were available in this milestone; anonymized real IBKR/eToro statement examples are requested to validate field variants, section names, PDF/XLSX exports and multi-account quirks. Current parsers support CSV/JSON; PDF/XLSX/IBKR Flex XML/eToro XLSX are not yet supported and should be added only after real formats are inspected.
- eToro statement exports vary; synthetic columns follow the common `Date,Type,Details,Amount,Units,Realized Equity,Position ID,Asset type,ISIN` style plus Symbol/Price/Currency/Exchange fields; some real exports may require a configurable column mapping.
- Corporate actions cover splits, reverse splits, ticker changes/mergers and flag spin-offs/other events for manual review; complex merger consideration, withholding tax, reorganizations and fractional shares are not fully automated.
- Fund look-through is supplied by the user/statement and never automatically derived from fund holdings; exposure-only rows are not added to NAV. No double counting is possible when flagged look-through rows are used.
- Values depend on statement prices or user-supplied analysis prices; there is no live market-price feed in inventory commands. Stale prices are not yet automatically aged/staled.
- No tax-lot FIFO/LIFO gain accounting, realized P&L tax reporting, performance time series, benchmark comparison or currency hedging analysis is included.
- No trading, broker write permissions, optimization or allocation recommendations; Milestone 7.1 and portfolio optimization are intentionally not started.

## Readiness for Milestone 7.1

The inventory/accounting framework is ready as a **generic read-only foundation for Milestone 7.1** with synthetic verification, clean separation of issuer/instrument/listing/account/lot identities, provenance, reconciliation, currency/asset/sector/geography/issuer views and optional analysis linkage. Before real-money operational use, obtain and test anonymized real broker statements (IBKR/eToro), add XLSX/PDF/Flex adapters as needed, and add stale-price/corporate-action operational controls.

## Snapshot accounting repair (2026-12-22)

Consecutive broker statements now have explicit snapshot semantics rather than blindly appending rows:

- Import metadata records `statement_date` (derived from statement NAV/report/row dates or explicit `--as-of`/`--statement-date`), `statement_date_source`, and `import_mode` (`snapshot` vs `transactions`).
- Append-only per-account `snapshots` preserve immutable lots, cash, pending orders, broker totals, raw rows, source hash and parser provenance. A newer full snapshot replaces the account's active lots/cash/pending/broker totals, so sold/closed positions disappear, updated quantities replace old lots, cancelled orders disappear from active state, and updated cash/reconciliation totals supersede old ones without accumulating obsolete holdings.
- Older statements imported after newer ones are preserved in history but do not override active state (`older_snapshot_preserved` info issue). `compute_portfolio(as_of=...)` reconstructs each account from the latest snapshot with `statement_date <= as_of`, enabling historical as-of reconstruction.
- Identical repeated imports remain idempotent (`duplicate_import_batch`); identical repeated snapshots with new batches do not double-count. Transaction-only imports append/deduplicate transaction history and preserve active positions/cash/pending orders.
- Corporate actions imported with a statement snapshot that already reflects the action are marked `reflected_in_statement`/`applied` and are not applied a second time to snapshot lots; actions remain effective only when `effective_date <= as_of`. Legacy/manual corporate-action behavior remains intact.
- Broker reconciliation and cash positions use the latest applicable per-account state for the as-of date.

Tests in `tests/test_portfolio.py` cover identical repeats, quantity updates, partial/full sales, new positions, cash updates, older-after-newer imports, overlapping periods, changed/cancelled pending orders, updated broker totals, actions already reflected in statements, as-of reconstruction, transaction-only imports and raw/history/tax-lot provenance. Full suite is 299 tests; portfolio tests 10 passed.

## Historical FX, price and cross-listing integrity (M7.1 preliminary correction)

- FX imports preserve dated `fx_rate_history` and active `fx_rates`; historical `as_of` reconstruction selects only rates available on/before the cutoff and rejects future rates (`missing_fx_rate` if none).
- `market_price_history` supplies point-in-time prices; future analysis prices are blocked for historical cutoffs (`analysis_price_after_cutoff_blocked`).
- Issuer-level research may be reused across listings for context, but price fallback requires exact listing identity and matching currency (or an explicit listing price entry); cross-currency/share-class/ADR transfers without verified conversion/identity are blocked.
