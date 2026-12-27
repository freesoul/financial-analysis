"""Private connector boundary: one account per normalized M7 import."""

from dataclasses import dataclass, field

from ..portfolio.accounting import new_portfolio


@dataclass(repr=False)
class Acquisition:
    """Evidence is private; never serialize this container into reports."""

    batches: list[dict] = field(default_factory=list)
    evidence: list[tuple[str, bytes, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def batch(broker: str, account: str, currency: str, day: str, basis: str, *, mode: str = "snapshot") -> dict:
    """Initialize a normalized import. Connectors must explicitly certify completeness."""
    result = new_portfolio(currency)
    for key in ("created_at", "updated_at", "imports", "snapshots", "portfolio_id"):
        del result[key]
    result.update(broker=broker, statement_date=day, accounting_basis=basis, import_mode=mode, complete=False, valid_empty=False, issues=[], historical_balances=[])
    result["accounts"][account] = {"account_id": account, "broker": broker, "base_currency": currency, "account_type": "brokerage"}
    return result
