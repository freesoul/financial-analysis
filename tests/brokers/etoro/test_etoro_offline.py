"""Synthetic, offline eToro portfolio semantics."""

import unittest

from invest.brokers.etoro_parser import EToroPayloadError, parse_portfolio
from invest.brokers.instruments import resolve_instrument


class EToroParserTests(unittest.TestCase):
    """A portfolio response alone never certifies the account NAV."""

    def test_positions_keep_semantics_and_do_not_double_count_mirrors(self):
        position = {"positionID": 42, "instrumentID": 3, "units": 1.5, "isBuy": True, "leverage": 1, "settlementTypeID": 0, "amount": 100}
        payload = {"clientPortfolio": {"positions": [position], "mirrors": [{"mirrorID": 4, "availableAmount": 9, "positions": [position]}], "orders": [], "credit": 10}}
        parsed = parse_portfolio(payload)
        self.assertEqual(len(parsed.positions), 1)
        self.assertEqual(parsed.positions[0]["ownership"], "cfd")
        self.assertEqual(parsed.positions[0]["mirror_references"], [4])
        self.assertNotIn("market_value", parsed.positions[0])
        self.assertFalse(parsed.complete)
        self.assertNotIn("42", repr(parsed))

    def test_missing_sections_and_conflicting_duplicates_are_rejected(self):
        with self.assertRaises(EToroPayloadError):
            parse_portfolio({"clientPortfolio": {}})
        first = {"positionId": 1, "instrumentId": 2, "units": 1}
        second = {"positionId": 1, "instrumentId": 2, "units": 2}
        with self.assertRaises(EToroPayloadError):
            parse_portfolio({"clientPortfolio": {"positions": [first, second], "mirrors": [], "orders": []}})

    def test_derivative_and_real_asset_remain_distinct(self):
        rows = [
            {"positionID": 1, "instrumentID": 8, "settlementTypeID": 0},
            {"positionID": 2, "instrumentID": 8, "settlementTypeID": 1},
        ]
        parsed = parse_portfolio({"clientPortfolio": {"positions": rows, "mirrors": [], "orders": []}})
        ids = [resolve_instrument("etoro", row)["instrument_id"] for row in parsed.positions]
        self.assertNotEqual(ids[0], ids[1])

    def test_malformed_and_duplicate_mirrors_rejected(self):
        with self.assertRaises(EToroPayloadError):
            parse_portfolio({"clientPortfolio": {"positions": [{"positionID": {}, "instrumentID": False}], "mirrors": [], "orders": [42]}})
        mirror = {"mirrorID": 4, "availableAmount": 9, "positions": []}
        result = parse_portfolio({"clientPortfolio": {"positions": [], "mirrors": [mirror, mirror], "orders": []}})
        self.assertEqual(len(result.mirrors), 1)
