"""Read-only IBKR Flex acquisition: generate a report, poll it, normalize to batches.

Generation and retrieval stay separate so a pending report can be resumed by
its private reference code. Evidence is the deterministically re-serialized
FlexStatement XML (the parsed report), not the raw HTTP bytes, and is stored
only in the private broker store.
"""

from __future__ import annotations

from datetime import UTC, datetime
from xml.etree import ElementTree

from .base import Acquisition
from .errors import BrokerConfigurationError, BrokerError
from .ibkr_flex import IbkrFlexClient
from .ibkr_flex_normalize import normalize_statements


def _report_evidence(statements) -> bytes:
    root = ElementTree.Element("FlexQueryResponse")
    container = ElementTree.SubElement(root, "FlexStatements")
    for statement in statements:
        container.append(statement)
    return ElementTree.tostring(root, encoding="utf-8")


class IbkrFlexConnector:
    """Fetch current Activity Flex snapshots; no account state is changed."""

    broker = "ibkr"
    environment = "real"

    def __init__(self, config: dict, *, now=None):
        flex = config.get("ibkr_flex")
        if flex is None or not flex.configured:
            raise BrokerConfigurationError("IBKR Flex is not configured; set IBKR_FLEX_TOKEN and IBKR_FLEX_ACTIVITY_QUERY_ID")
        self.profile = config.get("profile", "default")
        self._token = flex.get("token")
        self._query_id = flex.get("activity_query_id")
        self._now = now or (lambda: datetime.now(UTC))

    def __repr__(self):
        return "<IbkrFlexConnector private>"

    def _client(self, client: IbkrFlexClient | None) -> IbkrFlexClient:
        if client is None:
            raise BrokerConfigurationError("Flex transport is required")
        return client

    def fetch(self, client: IbkrFlexClient, *, from_date: str | None = None, to_date: str | None = None, period_days: int | None = None) -> Acquisition:
        """Generate, poll and normalize one Activity Flex report."""
        client = self._client(client)
        reference = client.send_request(self._query_id, from_date=from_date, to_date=to_date, period_days=period_days)
        envelope = client.get_statement(reference)
        now = self._now()
        if not isinstance(now, datetime) or now.utcoffset() is None:
            raise BrokerConfigurationError("Flex clock must be timezone-aware")
        timestamp = now.astimezone(UTC).isoformat()
        evidence = _report_evidence(envelope.statements)
        acquisition = Acquisition()
        try:
            batches = normalize_statements(envelope.statements, evidence=evidence, fetched_at=timestamp, imported_at=timestamp)
        except BrokerError:
            acquisition.warnings.append("The IBKR Flex statement was incomplete and was skipped; existing holdings remain unchanged.")
            return acquisition
        name = "ibkr_flex_report"
        acquisition.batches.extend(batches)
        acquisition.evidence.append((name, evidence, "application/xml"))
        return acquisition
