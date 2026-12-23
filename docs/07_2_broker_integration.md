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

1. Sign in manually, then go to **Settings → Trading → API Key Management → Create New Key**. Select **Real** for the actual account and **Read** only; do not enable Write. Choose an expiration date and optionally an IP whitelist, then complete the mobile verification.
2. Copy the generated **User Key** locally into `.env` as `ETORO_USER_KEY`. The separate application **Public API Key** is required as `ETORO_API_KEY`. The [builder authentication guide](https://builders.etoro.com/learn/authentication-and-api-keys) says to copy both at key creation; the [API portal authentication guide](https://api-portal.etoro.com/core/getting-started/authentication) explicitly explains only where the User Key appears. If the interface does not show both, consult eToro support rather than reusing the User Key as the Public API Key. Personal-key eligibility remains unverified.
3. Set `ETORO_ENVIRONMENT=real`. If testing demo separately, generate a separate **Demo**, **Read** key and use `ETORO_DEMO_API_KEY` and `ETORO_DEMO_USER_KEY`; do not mix real and demo data.

The official [OpenAPI](https://api-portal.etoro.com/api-reference/openapi.json) retrieved during review identifies version v1.471.0. It documents portfolio and P&L endpoints, closed-trade history with required `minDate` and pagination, historical balances limited to the last 12 months and 365 days per request, and cursor-paginated cash-account transactions. The latter two require separate money-read scopes in the API specification; whether the personal key can access them is **unknown until tested**. Trade-history's documented less-than-one-year lookback and absence of an end-date parameter make older backfill uncertain; a 200 response does not prove complete coverage. A full historical financial ledger may require an official statement export. eToro's [builder guide](https://builders.etoro.com/learn/portfolio-management-and-positions) contains examples that differ from the API reference; use the OpenAPI schemas rather than assuming those example fields or query parameters are authoritative. The supplied `https://builders.etoro.com/get-started` returned HTTP 404 during review.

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

## Next checkpoint

Configuration and live validation will be requested only after the offline scaffolding and its tests are ready. No real broker calls or account changes have been performed. Existing manual CSV imports remain available but are not evidence of live API coverage.
