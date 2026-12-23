"""Documentation, software support and observed entitlement are distinct."""

CAPABILITIES = [
    "authentication_diagnostics",
    "account_discovery",
    "account_metadata",
    "current_portfolio_snapshot",
    "open_positions",
    "tax_lots",
    "cash_balances",
    "pending_orders",
    "executions",
    "closed_positions",
    "historical_transactions",
    "historical_account_balances",
    "dividends",
    "interest",
    "fees_and_commissions",
    "financing_costs",
    "withholding_taxes",
    "currency_conversions",
    "deposits_and_withdrawals",
    "corporate_actions",
    "account_statements",
    "reconciliation",
    "incremental_synchronization",
]
_DOCUMENTED = {
    "ibkr_flex": {"authentication_diagnostics", "current_portfolio_snapshot", "open_positions", "account_statements"},
    "ibkr_gateway": {"account_discovery", "account_metadata", "open_positions", "cash_balances", "pending_orders", "executions"},
    "etoro": {"current_portfolio_snapshot", "open_positions", "pending_orders", "closed_positions", "historical_account_balances"},
}
_RESTRICTED = {"ibkr_gateway": {"executions", "pending_orders"}, "etoro": {"historical_account_balances", "historical_transactions"}}


def matrix(provider: str, implemented: tuple[str, ...] = ()) -> dict:
    """Return one row per concept; no inference of successful personal key access."""
    return {
        key: {
            "officially_documented": True if key in _DOCUMENTED[provider] else None,
            "implemented": key in implemented,
            "successfully_tested_live": False,
            "permission_restricted": key in _RESTRICTED.get(provider, set()),
            "unavailable_for_personal_accounts": None,
            "requires_manual_statement_import": None,
            "manual_import_note": "Older balance history may require a statement; API history is documented for the last 12 months."
            if provider == "etoro" and key == "historical_account_balances"
            else None,
            "access": "unknown_awaiting_verification",
        }
        for key in CAPABILITIES
    }
