"""Offline CLI sync, persistence and redaction checks."""

import argparse
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from invest.brokers.base import Acquisition, batch
from invest.brokers.cli import default_portfolio_name, handle_brokers, resolve_portfolio_path
from invest.brokers.errors import BrokerConfigurationError
from invest.brokers.storage import PrivateBrokerStore
from invest.cli import LIVE_PORTFOLIO_ID
from invest.portfolio.accounting import new_portfolio


def synthetic_acquisition():
    """Construct one private synthetic account snapshot."""
    raw = b"synthetic evidence without credentials"
    record = batch("ibkr", "U123456", "USD", "2026-12-23", "snapshot")
    record.update(complete=True, import_id="gateway-test", source_sha256=hashlib.sha256(raw).hexdigest(), fetched_at="2026-12-23T10:00:00+00:00", imported_at="2026-12-23T10:00:00+00:00")
    record["lots"].append({"account_id": "U123456", "lot_id": "position", "quantity": 1})
    return Acquisition(batches=[record], evidence=[("gateway_evidence", raw, "application/json")])


class BrokerGatewayCliTests(unittest.TestCase):
    """Mock the connector: no gateway network access occurs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = PrivateBrokerStore(self.root / "private")
        self.portfolio = self.root / "portfolio.json"
        self.args = argparse.Namespace(brokers_command="sync", broker="ibkr", profile="default", output_format="json", portfolio=str(self.portfolio), base_currency="EUR", dry_run=False)
        session = patch("invest.brokers.cli.prepare_session", return_value={"authenticated": True, "account_count": 1})
        session.start()
        self.addCleanup(session.stop)

    def test_bare_portfolio_names_resolve_into_repo_cache_dir(self):
        cache = Path(".cache") / "invest" / "brokers"
        self.assertEqual(resolve_portfolio_path(None, "ibkr"), cache / default_portfolio_name("ibkr"))
        self.assertEqual(resolve_portfolio_path(None, "etoro"), cache / default_portfolio_name("etoro"))
        self.assertEqual(resolve_portfolio_path(None, "ibkr").name, "ibkr-default.json")
        self.assertEqual(resolve_portfolio_path(None, "etoro", "growth").name, "etoro-growth.json")
        self.assertEqual(resolve_portfolio_path(None, "ibkr", "growth"), cache / "ibkr-growth.json")
        self.assertNotEqual(resolve_portfolio_path(None, "ibkr"), resolve_portfolio_path(None, "etoro"))
        self.assertNotEqual(resolve_portfolio_path(None, "ibkr", "a"), resolve_portfolio_path(None, "ibkr", "b"))
        self.assertEqual(resolve_portfolio_path("x.json", "etoro"), cache / "x.json")
        self.assertEqual(resolve_portfolio_path("sub/x.json", "etoro"), Path("sub/x.json"))
        self.assertEqual(resolve_portfolio_path(str(self.root / "abs.json"), "ibkr"), self.root / "abs.json")
        with self.assertRaises(BrokerConfigurationError):
            resolve_portfolio_path(None, "ibkr", "bad id!")
        # Live and demo portfolio ids are namespaced into distinct files.
        with patch("invest.brokers.cli.BROKER_CACHE_DIR", self.root):
            live = resolve_portfolio_path(None, "manual", LIVE_PORTFOLIO_ID)
            demo = resolve_portfolio_path(None, "manual", "demo")
        self.assertNotEqual(live, demo)
        self.assertEqual(live.name, "manual-default.json")
        self.assertEqual(demo.name, "manual-demo.json")

    def test_disabled_fails_before_constructing_connector(self):
        with self.assertRaises(BrokerConfigurationError):
            handle_brokers(self.args, env_map={"IBKR_GATEWAY_ENABLED": "false"}, store=self.store)
        self.assertFalse(self.portfolio.exists())

    def test_dry_run_then_private_evidence_and_manual_preservation(self):
        original = new_portfolio()
        original["accounts"]["manual"] = {"account_id": "manual", "broker": "manual"}
        original["lots"].append({"account_id": "manual", "lot_id": "manual", "quantity": 3})
        self.portfolio.write_text(json.dumps(original), encoding="utf-8")
        self.args.dry_run = True
        with patch("invest.brokers.cli.IbkrGatewayClient") as connector:
            connector.return_value.fetch.return_value = synthetic_acquisition()
            preview = handle_brokers(self.args, env_map={"IBKR_GATEWAY_ENABLED": "true"}, store=self.store)
            self.assertEqual(json.loads(preview)["accepted"], 1)
            self.assertEqual(json.loads(self.portfolio.read_text(encoding="utf-8")), original)
            self.assertEqual(list(self.store.raw_root.rglob("*.bin")), [])
            self.args.dry_run = False
            output = handle_brokers(self.args, env_map={"IBKR_GATEWAY_ENABLED": "true"}, store=self.store)
        self.assertNotIn("U123456", output)
        portfolio = json.loads(self.portfolio.read_text(encoding="utf-8"))
        self.assertEqual({row["account_id"] for row in portfolio["lots"]}, {"manual", "U123456"})
        evidence = list(self.store.raw_root.rglob("*.bin"))
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0].stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.portfolio.stat().st_mode & 0o777, 0o600)

    def test_failed_atomic_write_preserves_original_portfolio(self):
        original = json.dumps(new_portfolio())
        self.portfolio.write_text(original, encoding="utf-8")
        with patch("invest.brokers.cli.IbkrGatewayClient") as connector, patch("invest.brokers.cli._atomic_portfolio_write", side_effect=OSError("synthetic")):
            connector.return_value.fetch.return_value = synthetic_acquisition()
            with self.assertRaises(OSError):
                handle_brokers(self.args, env_map={"IBKR_GATEWAY_ENABLED": "true"}, store=self.store)
        self.assertEqual(self.portfolio.read_text(encoding="utf-8"), original)

    def test_rejected_account_does_not_block_independent_account(self):
        acquisition = synthetic_acquisition()
        bad = batch("ibkr", "U999999", "USD", "2026-12-23", "snapshot")
        bad.update(complete=False, import_id="invalid", source_sha256="0" * 64, fetched_at="2026-12-23T10:00:00+00:00", imported_at="2026-12-23T10:00:00+00:00")
        acquisition.batches.append(bad)
        with patch("invest.brokers.cli.IbkrGatewayClient") as connector:
            connector.return_value.fetch.return_value = acquisition
            result = json.loads(handle_brokers(self.args, env_map={"IBKR_GATEWAY_ENABLED": "true"}, store=self.store))
        self.assertEqual((result["accepted"], result["rejected"]), (1, 1))
        portfolio = json.loads(self.portfolio.read_text(encoding="utf-8"))
        self.assertIn("U123456", portfolio["accounts"])
        self.assertNotIn("U999999", portfolio["accounts"])
