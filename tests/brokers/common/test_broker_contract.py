"""Offline broker capability and acquisition contract tests."""

import unittest

from invest.brokers.base import Acquisition, batch
from invest.brokers.capability_matrix import CAPABILITIES, matrix


class BrokerContractTests(unittest.TestCase):
    """The scaffold never treats unverified capabilities as live."""

    def test_matrix_requires_real_verification(self):
        for provider in ("ibkr_flex", "ibkr_gateway", "etoro"):
            rows = matrix(provider)
            self.assertEqual(set(rows), set(CAPABILITIES))
            # Live success is never inferred from code; only a deliberate override sets it.
            self.assertTrue(all(not row["successfully_tested_live"] for row in rows.values()))
            self.assertTrue(all(row["access"] == "unknown_awaiting_verification" for row in rows.values()))
            # Implemented capabilities must already be officially documented.
            self.assertTrue(all(not row["implemented"] or row["officially_documented"] for row in rows.values()))

    def test_snapshot_is_incomplete_until_certified(self):
        result = batch("ibkr", "SYNTHETIC", "USD", "2026-01-01", "end_of_day")
        self.assertFalse(result["complete"])
        self.assertFalse(result["valid_empty"])
        self.assertEqual(result["accounts"]["SYNTHETIC"]["broker"], "ibkr")
        self.assertNotIn("SYNTHETIC", repr(Acquisition(batches=[result])))
