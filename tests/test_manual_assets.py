"""Offline manual external-asset tests (synthetic only)."""

import tempfile
import unittest
from pathlib import Path

from invest.brokers.manual_assets import add_asset, build_asset_lot, load_manual, remove_asset, save_manual


class ManualAssetTests(unittest.TestCase):
    def test_gold_valuation_fine_weight_times_spot(self):
        lot = build_asset_lot("gold", {"name": "Gold", "weight_grams": 100, "purity": 0.999, "spot_price_per_gram": 60, "currency": "EUR"})
        self.assertAlmostEqual(lot["market_value"], 100 * 0.999 * 60)
        self.assertTrue(lot["external_asset"] and lot["manual"])
        self.assertFalse(lot["metadata"]["liquid"])

    def test_cash_and_crypto(self):
        self.assertEqual(build_asset_lot("cash", {"amount": 500, "currency": "EUR"})["market_value"], 500.0)
        self.assertEqual(build_asset_lot("crypto", {"quantity": 0.5, "unit_price": 100, "currency": "USD"})["market_value"], 50.0)

    def test_add_is_idempotent_and_remove_only_manual(self):
        doc = load_manual(Path(tempfile.mkdtemp()) / "manual.json")
        add_asset(doc, "gold", {"name": "G", "weight_grams": 1, "purity": 1.0, "spot_price_per_gram": 10})
        add_asset(doc, "gold", {"name": "G", "weight_grams": 2, "purity": 1.0, "spot_price_per_gram": 10})
        self.assertEqual(len(doc["lots"]), 1)  # same name -> same lot id, replaced
        lot_id = doc["lots"][0]["lot_id"]
        doc["lots"].append({"lot_id": "broker-lot", "account_id": "U1"})
        self.assertFalse(remove_asset(doc, "broker-lot"))
        self.assertTrue(remove_asset(doc, lot_id))

    def test_persist_roundtrip(self):
        tmp = Path(tempfile.mkdtemp()) / "manual.json"
        doc = load_manual(tmp)
        add_asset(doc, "cash", {"amount": 10, "currency": "EUR"})
        save_manual(tmp, doc)
        self.assertEqual(len(load_manual(tmp)["lots"]), 1)


if __name__ == "__main__":
    unittest.main()
