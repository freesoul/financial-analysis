"""Synthetic Gateway normalization and accounting tests."""

import copy
import hashlib
import unittest
from datetime import date

from invest.brokers.base import Acquisition
from invest.brokers.errors import BrokerReportIncompleteError
from invest.brokers.ibkr_gateway_normalize import normalize_account
from invest.brokers.sync import sync_acquisition
from invest.portfolio.accounting import compute_portfolio, new_portfolio

STAMP = "2026-12-23T10:00:00+00:00"
RAW = b"synthetic evidence"


def inputs():
    """Provide a consistent synthetic account response."""
    meta = {"accountId": "U123", "currency": "USD"}
    summary = {key: {"amount": value, "currency": "USD"} for key, value in (("netliquidation", 70), ("totalcashvalue", 20), ("grosspositionvalue", 50))}
    ledger = {"accountId": "U123", "BASE": {"currency": "USD", "cashbalance": 20}, "USD": {"cashbalance": 20}}
    positions = [
        {
            "conid": 123,
            "assetClass": "OPT",
            "currency": "USD",
            "exchange": "SMART",
            "listingExchange": "CBOE",
            "multiplier": 100,
            "expiry": "20270101",
            "putOrCall": "P",
            "undConid": 234,
            "position": 2,
            "avgCost": 10,
            "avgPrice": 11,
            "mktPrice": 25,
            "mktValue": 50,
            "realizedPnl": 1,
            "unrealizedPnl": 2,
        }
    ]
    return meta, summary, ledger, positions


def normalize(values, *, evidence=RAW):
    """Normalize with fixed aware timestamps."""
    return normalize_account("U123", *values, evidence=evidence, fetched_at=STAMP, imported_at=STAMP)


class GatewayNormalizeTests(unittest.TestCase):
    """Verify evidence, accounting and conservative identity semantics."""

    def test_fields_provenance_and_reconciliation(self):
        result = normalize(inputs())
        self.assertEqual(result["source_sha256"], hashlib.sha256(RAW).hexdigest())
        self.assertFalse(result["pending_orders_complete"])
        self.assertEqual(len(result["cash_positions"]), 1)
        self.assertEqual(result["cash_positions"][0]["unclassified_amount"], 20)
        lot = result["lots"][0]
        for field in (
            "conid",
            "exchange",
            "listingExchange",
            "currency",
            "multiplier",
            "expiry",
            "putOrCall",
            "undConid",
            "assetClass",
            "position",
            "avgCost",
            "avgPrice",
            "mktPrice",
            "mktValue",
            "realizedPnl",
            "unrealizedPnl",
        ):
            self.assertEqual(lot["metadata"][field], inputs()[3][0][field])
        self.assertIsNone(lot["acquisition_date"])
        self.assertTrue(lot["metadata"]["position_is_aggregate_not_tax_lot"])
        synced = sync_acquisition(new_portfolio("USD"), Acquisition(batches=[result], evidence=[("synthetic", RAW, "application/json")]))
        self.assertEqual(synced.status["accepted"], 1)
        report = compute_portfolio(synced.portfolio, as_of=date(2026, 12, 23))
        self.assertEqual(report["totals"]["total_cash"], 20)
        self.assertEqual(report["totals"]["available_cash"], 0)
        self.assertEqual(report["totals"]["total_net_assets"], 70)
        self.assertEqual(report["broker_reconciliation"]["status"], "pass")

    def test_empty_requires_zero_summary_and_verified_currency_ledger(self):
        meta, summary, ledger, _positions = inputs()
        for value in summary.values():
            value["amount"] = 0
        ledger["BASE"]["cashbalance"] = 0
        ledger["USD"]["cashbalance"] = 0
        empty = normalize((meta, summary, ledger, []))
        self.assertTrue(empty["valid_empty"])
        broken = copy.deepcopy(ledger)
        del broken["USD"]
        with self.assertRaises(BrokerReportIncompleteError):
            normalize((meta, summary, broken, []))
        summary["grosspositionvalue"]["amount"] = 1
        with self.assertRaises(BrokerReportIncompleteError):
            normalize((meta, summary, ledger, []))

    def test_partial_or_duplicate_positions_fail_closed(self):
        meta, summary, ledger, positions = inputs()
        for mutation in (lambda row: row.pop("conid"), lambda row: row.pop("mktValue"), lambda row: row.update(position=float("nan"))):
            candidate = copy.deepcopy(positions)
            mutation(candidate[0])
            with self.assertRaises(BrokerReportIncompleteError):
                normalize((meta, summary, ledger, candidate))
        with self.assertRaises(BrokerReportIncompleteError):
            normalize((meta, summary, ledger, positions * 2))

    def test_live_gateway_shapes_base_label_and_null_optional_fields(self):
        meta, summary, ledger, positions = inputs()
        ledger["BASE"]["currency"] = "BASE"
        for row in positions:
            row["multiplier"] = 0.0
            row["expiry"] = None
            row["putOrCall"] = None
            row["undConid"] = 0
        result = normalize((meta, summary, ledger, positions))
        self.assertEqual(result["base_currency"], "USD")
        self.assertEqual(result["lots"][0]["metadata"]["multiplier"], 0.0)
        self.assertIsNone(result["lots"][0]["metadata"]["putOrCall"])
