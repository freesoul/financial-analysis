# Portfolio documentation appendix 07.2: broker integration setup and verification

This documentation appendix number does not indicate implementation of project Milestone 7.2.

**In progress; not operational.** No live connector, synchronization, account access or reconciliation is validated yet. Do not rely on this scaffold for investment decisions. Keep credentials and statements on your own machine; never paste them into chat or put them in command arguments. No trading or account-changing operations are in scope.

Before adding credentials to the local `.env`, restrict its containing directory to your account and ensure the file is owner-readable/writable only (for example `chmod 700` on an appropriate private directory and `chmod 600 .env`). Check permissions on an existing `.env` too. Do not replace existing settings. Private financial evidence should remain outside the repository.

## Interactive Brokers Flex

1. Sign in manually to Client Portal. Select the intended accounts. Open **Performance & Reports → Flex Queries**, or **Menu → Reporting → Flex Queries**. If accounts are linked, the master-account selection may be needed to see the service configuration and token.
2. Open **Flex Web Service Configuration** on the right, enable **Flex Web Service Status**, and **Save**. The resulting **Current Token** goes in local `.env` as `IBKR_FLEX_TOKEN`. A newly generated token can expire in six hours to one year; choose a practical expiration such as 90 days and record a private reminder. Restrict allowed IPs to your stable outbound IP only if you can maintain the restriction; changing IPs will otherwise block access. Rotation may invalidate the previous token.
3. Under **Activity Flex Query**, click **+**, choose the account(s), name the query, and select the sections below. Within each section select **all available fields**; this avoids missing identifier and reconciliation columns when IBKR labels vary by account or product. Save each section. Do not filter symbols. Select all relevant accounts/models, **XML**, and **Last 365 Calendar Days** for history. Choose the most detailed transaction/lot level offered. Continue, review and create. This is the history template; copy its query ID from the Flex Queries list to `IBKR_FLEX_ACTIVITY_QUERY_ID`.
4. Create a second Activity Flex Query, also XML, for **Last Business Day**, with Account Information, Open Positions (lot-level detail), Cash Report, Net Asset Value and relevant financial instrument information. Select all available fields and all accounts/models; save its query ID as `IBKR_FLEX_PORTFOLIO_QUERY_ID`. End-of-day reports are not live valuations.
5. Under **Trade Confirmation Flex Query Templates**, click **+**. Choose execution-level detail and all fields, including account, trade/execution IDs, original/corrected/cancelled trade IDs, order ID, instrument identifiers, quantity, trade and settlement dates, time, price, exchange, currency, proceeds, commissions and fees. Enable cancelled trades and audit-trail fields if offered. Choose XML, all relevant accounts, no symbol filter, and a recent period such as Last Business Day. Create it and save its query ID as `IBKR_FLEX_TRADES_QUERY_ID`. Intraday availability must be verified with IBKR, not assumed.

For the history Activity query, select the available equivalents of **Account Information**, **Net Asset Value**, **Change in NAV**, **Cash Report**, **Cash Transactions**, **Trades**, **Open Positions**, **Closed Lots**, **Realized and Unrealized Performance**, **Dividends**, **Withholding Tax**, **Interest**, **Fees**, **Deposits & Withdrawals**, **Transfers**, **FX Transactions**, **Corporate Actions**, **Conversion Rates** and **Financial Instrument Information**. All-fields selection includes identifiers, currency, quantities, prices, cost basis, dates, proceeds, P&L, and transaction references when IBKR offers them. Section names and detail options are account/product dependent: if a section is absent, note it as a coverage gap rather than substituting a made-up value. These are recommended templates, not a claim that the current scaffold can parse every selection.

IBKR documents Flex v3 report generation (`SendRequest`) followed by report retrieval (`GetStatement`), with at most one request per second and ten per minute per token. Reports may be pending or incomplete and error XML can have HTTP 200. Its [Flex Queries guide](https://www.ibkrguides.com/clientportal/performanceandstatements/flex.htm) describes saved queries as covering the current and four previous calendar years; actual account history and request range remain to be verified. See [token configuration](https://www.interactivebrokers.com/docs/web-api/flex-web-service/client-portal-configuration/enable-and-create-access-token), [Activity query](https://www.ibkrguides.com/clientportal/performanceandstatements/activityflex.htm), [Trade Confirmation](https://www.ibkrguides.com/clientportal/performanceandstatements/tradeflex.htm), [SendRequest](https://www.interactivebrokers.com/docs/web-api/api-reference/send-request), [GetStatement](https://www.interactivebrokers.com/docs/web-api/api-reference/get-statement), and [error codes](https://www.ibkrguides.com/brokerportal/performanceandstatements/flex3error.htm).

### Optional Gateway

Leave `IBKR_GATEWAY_ENABLED=false` for unattended Flex-only operation. Gateway support is not implemented. IBKR documents that individual Web API access requires a fully open, funded IBKR Pro account; browser authentication is manual, and a username can have only one brokerage session across platforms. Portfolio endpoints can use a read-only session; `/iserver` endpoints require a brokerage session and may compete with TWS/mobile. Never automate login, scrape browser cookies, or disable TLS verification. See the [official Web API documentation](https://www.interactivebrokers.com/campus/ibkr-api-page/webapi-doc/).

## eToro

1. Sign in to the eToro account that owns the portfolio, then open **Settings → Trading → API Key Management → Create New Key** (the API portal documents the same path at https://api-portal.etoro.com).
2. In **Key Generation**, enter a name (for example `local-read-only`), choose **Environment = Real**, choose **Permissions = Read** only (never Write), optionally set an **Expiration Date** and **IPS Whitelist**, then click **Generate Key** and complete the mobile verification code.
3. Immediately copy both credentials shown at key creation into your local `.env`:
   - **Public API Key** → `ETORO_API_KEY` (the application identifier, sent as `x-api-key`).
   - **User Key** → `ETORO_USER_KEY` (your account key, sent as `x-user-key`; normally shown only once in the Generated Keys list).
   The builder guide says to copy both at creation. Some portal screens only show the User Key afterwards; if the Public API Key is not displayed, obtain it from the API portal application/key details or eToro support. Do not reuse the User Key as the Public API Key.
4. Set `ETORO_ENVIRONMENT=real`. For a separate demo test, create a second key with **Environment = Demo** and **Read**, then enter it under `ETORO_DEMO_API_KEY` and `ETORO_DEMO_USER_KEY`; never mix real and demo data.

The official [OpenAPI](https://api-portal.etoro.com/api-reference/openapi.json) retrieved during review identifies version v1.471.0. It documents portfolio and P&L endpoints, closed-trade history with required `minDate` and pagination, historical balances limited to the last 12 months and 365 days per request, and cursor-paginated cash-account transactions. The latter two require separate money-read scopes in the API specification; whether the personal key can access them is **unknown until tested**. Trade-history's documented less-than-one-year lookback and absence of an end-date parameter make older backfill uncertain; a 200 response does not prove complete coverage. A full historical financial ledger may require an official statement export. eToro's [builder guide](https://builders.etoro.com/learn/portfolio-management-and-positions) contains examples that differ from the API reference; use the OpenAPI schemas rather than assuming those example fields or query parameters are authoritative. The supplied `https://builders.etoro.com/get-started` returned HTTP 404 during review.

eToro's [account statement guide](https://www.etoro.com/help/my-account/what-is-the-etoro-account-statement/) describes PDF/Excel exports and sections for Summary, Closed Positions, Account Activity, Dividends and Financial Summary, but does not publish workbook columns or date formats. The existing synthetic CSV importer is **not** verified against that export. An official schema or an authorized, non-personal sample is needed before implementing a reliable statement importer; do not send a real statement to an AI service.

## Capability matrix — preliminary

Documentation is not proof of personal-account access. Every live status below is **not tested**; none of these acquisition capabilities has been implemented in the scaffold.

| Broker / capability | Official documentation | Availability and remaining evidence |
| --- | --- | --- |
| IBKR Flex reports, positions, cash, trades and history | Documented through configurable Activity / Trade Confirmation queries | Account, template fields, report completeness and coverage require validation. |
| IBKR Client Portal portfolio and ledger | Documented | Local Gateway and authenticated session required; session-dependent `/iserver` reads need explicit opt-in and may conflict with an existing session. |
| eToro portfolio, P&L, pending orders and closed positions | Documented | Personal-key permission and real/demo response semantics require validation. |
| eToro historical balance snapshots | Documented | Limited to 12 months; money-balance read scope required. Older evidence may require a manual statement. |
| eToro cash-account transactions | Documented | Separate cash-transaction read scope; personal-key eligibility and relationship to investment-account cash history unknown. |
| eToro complete dividends, financing, tax, FX and corporate-action ledger | Not established by reviewed sources | Unknown; an official statement import may be required. |
| Capabilities unavailable to personal accounts | None established | Do not label an endpoint unavailable merely because eligibility has not been verified. |

The framework's future synchronization, reconciliation and performance integration are not yet implemented. No capability is marked live-tested based on documentation or synthetic tests alone.

## Configure locally now

Edit the repository's gitignored `.env` (do not paste values into chat or commit them). Preserve unrelated settings and set owner-only permissions (`chmod 600 .env`). A private data directory outside Git is recommended:

```dotenv
# IBKR Flex (start with Activity history; add portfolio/trades IDs when created)
IBKR_FLEX_TOKEN=
IBKR_FLEX_ACTIVITY_QUERY_ID=
IBKR_FLEX_PORTFOLIO_QUERY_ID=
IBKR_FLEX_TRADES_QUERY_ID=
# Optional ISO dates only, not credentials
IBKR_FLEX_TOKEN_EXPIRES=
IBKR_FLEX_TOKEN_CREATED_AT=
IBKR_GATEWAY_ENABLED=false
IBKR_GATEWAY_URL=https://localhost:5000/v1/api

# eToro real account, read-only key pair
ETORO_ENVIRONMENT=real
ETORO_API_KEY=
ETORO_USER_KEY=
# Optional separate demo key pair
ETORO_DEMO_API_KEY=
ETORO_DEMO_USER_KEY=
ETORO_KEY_EXPIRES=
ETORO_KEY_CREATED_AT=

# Private broker evidence/checkpoints; keep outside any Git worktree
INVEST_PRIVATE_DATA_DIR=~/.local/share/invest/private
INVEST_BROKER_PROFILE=default
```

Verify only configuration presence/redaction locally (these commands make no broker calls yet):

```bash
invest brokers status --format text
invest brokers setup ibkr
invest brokers setup etoro
```

Confirm in your reply once the local `.env` is populated (do not include any key/token/account values). Then live read-only validation can be run. Existing manual CSV imports remain separate and are not evidence of API coverage.
