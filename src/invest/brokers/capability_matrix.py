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

# Officially documented by the vendor for that provider/endpoint family.
_DOCUMENTED = {
    "ibkr_flex": {
        "authentication_diagnostics",
        "current_portfolio_snapshot",
        "open_positions",
        "tax_lots",
        "cash_balances",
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
    },
    "ibkr_gateway": {"authentication_diagnostics", "account_discovery", "account_metadata", "current_portfolio_snapshot", "open_positions", "cash_balances", "pending_orders", "executions"},
    "etoro": {
        "authentication_diagnostics",
        "account_discovery",
        "current_portfolio_snapshot",
        "open_positions",
        "cash_balances",
        "pending_orders",
        "closed_positions",
        "historical_transactions",
        "historical_account_balances",
        "dividends",
        "fees_and_commissions",
        "currency_conversions",
        "deposits_and_withdrawals",
    },
}
_RESTRICTED = {"ibkr_gateway": {"executions", "pending_orders"}, "etoro": {"historical_account_balances", "historical_transactions"}}

# What the code currently fetches *and* normalizes for that provider.
_IMPLEMENTED = {
    # eToro live connector currently fetches the portfolio snapshot only.
    "etoro": {"authentication_diagnostics", "account_discovery", "current_portfolio_snapshot", "open_positions", "cash_balances"},
    # IBKR Client Portal Gateway fetches current account snapshots.
    "ibkr_gateway": {"authentication_diagnostics", "account_discovery", "account_metadata", "current_portfolio_snapshot", "open_positions", "cash_balances", "pending_orders"},
    # IBKR Flex client exists but is not wired to a live transport/normalizer yet.
    "ibkr_flex": set(),
}

# Provider names as presented to users map onto one or more capability providers.
BROKER_PROVIDERS = {
    "ibkr": ("ibkr_flex", "ibkr_gateway"),
    "etoro": ("etoro",),
}

# Verified live by a human run; updated deliberately, never inferred from code.
_LIVE_VERIFIED_FALSE = frozenset()


def _as_tuple(values) -> tuple[str, ...]:
    return tuple(values) if values is not None else ()


def matrix(provider: str, implemented=None, live_tested=None) -> dict:
    """Return one row per concept; no inference of successful personal key access.

    ``implemented`` and ``live_tested`` default to the recorded capability sets so
    every caller sees the same truth unless it deliberately overrides them.
    """
    implemented = _as_tuple(implemented) if implemented is not None else _as_tuple(_IMPLEMENTED.get(provider, ()))
    live_tested = _as_tuple(live_tested) if live_tested is not None else _as_tuple(_LIVE_VERIFIED_FALSE)
    documented = _DOCUMENTED.get(provider, set())
    restricted = _RESTRICTED.get(provider, set())
    return {
        key: {
            "officially_documented": True if key in documented else None,
            "implemented": key in implemented,
            "successfully_tested_live": key in live_tested,
            "permission_restricted": key in restricted,
            "unavailable_for_personal_accounts": None,
            "requires_manual_statement_import": None,
            "manual_import_note": "Older balance history may require a statement; API history is documented for the last 12 months."
            if provider == "etoro" and key == "historical_account_balances"
            else None,
            "access": "unknown_awaiting_verification",
        }
        for key in CAPABILITIES
    }


def broker_coverage(broker: str, implemented=None, live_tested=None) -> dict:
    """Aggregate every provider backing one user-facing broker into a single matrix."""
    providers = BROKER_PROVIDERS.get(broker, ())
    if not providers:
        raise ValueError(f"unsupported broker: {broker}")
    merged = {}
    for provider in providers:
        rows = matrix(provider, implemented=implemented, live_tested=live_tested)
        for key, row in rows.items():
            existing = merged.get(key)
            if existing is None:
                merged[key] = {**row, "providers": [provider]}
                continue
            existing["providers"].append(provider)
            for field in ("officially_documented", "implemented", "successfully_tested_live", "permission_restricted"):
                if row[field]:
                    existing[field] = row[field]
    return merged
