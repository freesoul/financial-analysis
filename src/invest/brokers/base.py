"""Private connector boundary: one account per normalized M7 import."""

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from ..portfolio.accounting import new_portfolio


@dataclass(repr=False)
class Acquisition:
    """Evidence is private; never serialize this container into reports."""

    batches: list[dict] = field(default_factory=list)
    evidence: list[tuple[str, bytes, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class BrokerConnector(Protocol):
    """Only diagnostics and read acquisition; no account actions."""

    broker: str
    environment: str
    profile: str

    def capabilities(self) -> dict:
        """Describe documented, implemented and verified operations separately."""

    def auth_diagnostics(self) -> dict:
        """Return redacted credential and access diagnostics."""

    def discover_accounts(self) -> list[dict]:
        """Discover accounts without changing broker account state."""

    def test_connection(self) -> dict:
        """Return status and counts only, never the account payload."""

    def fetch(self, start: date | None = None, end: date | None = None) -> Acquisition:
        """Read snapshot and optional history, without committing portfolio state."""


def batch(broker: str, account: str, currency: str, day: str, basis: str, *, mode: str = "snapshot") -> dict:
    """Initialize a normalized import. Connectors must explicitly certify completeness."""
    result = new_portfolio(currency)
    for key in ("created_at", "updated_at", "imports", "snapshots", "portfolio_id"):
        del result[key]
    result.update(broker=broker, statement_date=day, accounting_basis=basis, import_mode=mode, complete=False, valid_empty=False, issues=[], historical_balances=[])
    result["accounts"][account] = {"account_id": account, "broker": broker, "base_currency": currency, "account_type": "brokerage"}
    return result
