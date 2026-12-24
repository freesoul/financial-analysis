"""Synthetic broker instrument identity safety checks."""

import unittest

from invest.brokers.instruments import InstrumentIdentityError, resolve_instrument


class BrokerInstrumentTests(unittest.TestCase):
    """Never merge unrelated instruments on ticker/name alone."""

    def test_equal_symbols_and_isin_do_not_imply_verified_mapping(self):
        common = {"symbol": "XYZ", "isin": "SYNTHETIC", "currency": "USD", "exchange": "NYSE", "ownership_classification": "real_asset"}
        first = resolve_instrument("ibkr", {**common, "conid": 123})
        second = resolve_instrument("etoro", {**common, "instrument_id": 123})
        self.assertNotEqual(first["instrument_id"], second["instrument_id"])

    def test_mapping_requires_verified_matching_ownership(self):
        registry = {"ibkr:123": {"verified": True, "instrument_id": "canonical", "issuer_id": "issuer", "ownership_classification": "real_asset"}}
        stock = resolve_instrument("ibkr", {"conid": 123, "ownership_classification": "real_asset"}, registry)
        cfd = resolve_instrument("ibkr", {"conid": 123, "ownership_classification": "cfd"}, registry)
        self.assertEqual(stock["instrument_id"], "canonical")
        self.assertNotEqual(stock["instrument_id"], cfd["instrument_id"])
        self.assertFalse(cfd["identity_verified"])

    def test_rejects_missing_broker_instrument_id(self):
        with self.assertRaises(InstrumentIdentityError):
            resolve_instrument("etoro", {"symbol": "XYZ"})

    def test_unknown_listing_remains_unknown_and_account_data_not_copied(self):
        result = resolve_instrument("ibkr", {"conid": 123, "account_id": "synthetic-private"})
        self.assertIsNone(result["listing_id"])
        self.assertIsNone(result["instrument_id"])
        self.assertIsNone(result["issuer_id"])
        self.assertNotIn("account_id", result["metadata"])

    def test_lossy_verified_ids_are_rejected(self):
        registry = {"ibkr:123": {"verified": True, "instrument_id": "SEC-A", "ownership_classification": "real_asset"}}
        with self.assertRaises(InstrumentIdentityError):
            resolve_instrument("ibkr", {"conid": 123, "ownership_classification": "real_asset"}, registry)
