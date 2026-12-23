"""Offline IBKR Flex normalization and connector tests (synthetic XML only)."""

import unittest
from xml.etree import ElementTree

from invest.brokers.config import load_ibkr_config
from invest.brokers.errors import BrokerConfigurationError, BrokerReportIncompleteError
from invest.brokers.ibkr_flex_connector import IbkrFlexConnector
from invest.brokers.ibkr_flex_normalize import normalize_statements

FLEX_XML = b"""<FlexQueryResponse>
  <FlexStatements>
    <FlexStatement accountId="U1234567">
      <AccountInformation currency="USD" accountId="U1234567"/>
      <EquitySummaryInBase>
        <EquitySummaryByReportDateInBase reportDate="2026-12-22" total="100000.0" cash="5000.0" currency="USD"/>
      </EquitySummaryInBase>
      <OpenPositions>
        <OpenPosition conid="265598" symbol="AAPL" position="10" currency="USD" markPrice="190.0" positionValue="1900.0" costBasisPrice="150.0" assetCategory="STK" listingExchange="NASDAQ"/>
        <OpenPosition conid="13466" symbol="IBM" position="5" currency="USD" markPrice="140.0" positionValue="700.0" costBasisPrice="130.0" assetCategory="STK" listingExchange="NYSE"/>
      </OpenPositions>
      <CashReport>
        <CashReportCurrency currency="USD" endingCash="5000.0" settledCash="5000.0"/>
        <CashReportCurrency currency="BASE" endingCash="5000.0"/>
      </CashReport>
    </FlexStatement>
  </FlexStatements>
</FlexQueryResponse>"""


def _statements():
    root = ElementTree.fromstring(FLEX_XML)
    return tuple(root.find("FlexStatements").findall("FlexStatement"))


class FlexNormalizeTests(unittest.TestCase):
    def test_positions_cash_and_totals(self):
        batches = normalize_statements(_statements(), evidence=FLEX_XML, fetched_at="2026-12-23T10:00:00+00:00", imported_at="2026-12-23T10:00:00+00:00")
        self.assertEqual(len(batches), 1)
        batch = batches[0]
        self.assertEqual(batch["broker"], "ibkr")
        self.assertEqual(batch["accounts"]["U1234567"]["base_currency"], "USD")
        self.assertEqual(len(batch["lots"]), 2)
        self.assertEqual(batch["lots"][0]["market_value"], 1900.0)
        self.assertEqual(batch["lots"][0]["cost_basis"], 1500.0)
        self.assertEqual(len(batch["cash_positions"]), 1)
        self.assertEqual(batch["cash_positions"][0]["settled_amount"], 5000.0)
        self.assertEqual(batch["broker_totals"][0]["total_net_assets"], 100000.0)
        self.assertEqual(len(batch["instruments"]), 2)

    def test_missing_open_positions_section_rejected(self):
        xml = b"""<FlexQueryResponse><FlexStatements><FlexStatement accountId="U1"><AccountInformation currency="USD"/></FlexStatement></FlexStatements></FlexQueryResponse>"""
        statements = tuple(ElementTree.fromstring(xml).find("FlexStatements").findall("FlexStatement"))
        with self.assertRaises(BrokerReportIncompleteError):
            normalize_statements(statements, evidence=xml, fetched_at="2026-12-23T10:00:00+00:00", imported_at="2026-12-23T10:00:00+00:00")

    def test_no_statements_rejected(self):
        with self.assertRaises(BrokerReportIncompleteError):
            normalize_statements((), evidence=b"x", fetched_at="2026-12-23T10:00:00+00:00", imported_at="2026-12-23T10:00:00+00:00")


class _FakeFlexClient:
    def __init__(self, statements):
        self._statements = statements
        self.calls = []

    def send_request(self, query_id, *, from_date=None, to_date=None, period_days=None):
        self.calls.append(("send", query_id, from_date, to_date, period_days))
        return "1234567890"

    def get_statement(self, reference):
        from invest.brokers.ibkr_parser import FlexEnvelope

        return FlexEnvelope(kind="report", statements=self._statements)


class FlexConnectorTests(unittest.TestCase):
    def _config(self):
        return load_ibkr_config(env_map={"IBKR_FLEX_TOKEN": "tok", "IBKR_FLEX_ACTIVITY_QUERY_ID": "999"})

    def test_fetch_builds_acquisition(self):
        connector = IbkrFlexConnector(self._config())
        acquisition = connector.fetch(_FakeFlexClient(_statements()))
        self.assertEqual(len(acquisition.batches), 1)
        self.assertEqual(len(acquisition.evidence), 1)
        self.assertEqual(acquisition.evidence[0][0], "ibkr_flex_report")

    def test_unconfigured_rejected(self):
        with self.assertRaises(BrokerConfigurationError):
            IbkrFlexConnector(load_ibkr_config(env_map={}))

    def test_env_digest_not_in_repr(self):
        connector = IbkrFlexConnector(self._config())
        self.assertNotIn("tok", repr(connector))
        self.assertNotIn("999", repr(connector))


if __name__ == "__main__":
    unittest.main()
