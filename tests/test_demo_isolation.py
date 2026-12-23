"""Regression tests: demonstration/synthetic assets must never touch the live portfolio (7.1.3 item 5)."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from invest.brokers.cli import resolve_portfolio_path
from invest.brokers.manual_assets import add_asset, load_manual, save_manual
from invest.cli import LIVE_PORTFOLIO_ID


class DemonstrationIsolationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_live_namespace_ignores_demo_ids(self):
        # A demonstration asset written to a demo namespace must not share storage
        # with the live portfolio document.
        demo_path = self.root / "manual-demo.json"
        live_path = self.root / "manual-default.json"
        demo = load_manual(demo_path)
        add_asset(demo, "gold", {"name": "Example Gold", "weight_grams": 100, "purity": 1.0, "spot_price_per_gram": 60, "currency": "EUR"})
        save_manual(demo_path, demo)
        self.assertTrue(demo_path.is_file())
        # The live manual document does not exist / has no lots.
        self.assertFalse(live_path.is_file())
        self.assertEqual(len(load_manual(live_path).get("lots", [])), 0)

    def test_resolve_portfolio_path_namespaces_by_id(self):
        with patch("invest.brokers.cli.BROKER_CACHE_DIR", self.root):
            live = resolve_portfolio_path(None, "manual", LIVE_PORTFOLIO_ID)
            demo = resolve_portfolio_path(None, "manual", "demo")
        self.assertNotEqual(live, demo)
        self.assertEqual(live.name, "manual-default.json")
        self.assertEqual(demo.name, "manual-demo.json")


if __name__ == "__main__":
    unittest.main()
