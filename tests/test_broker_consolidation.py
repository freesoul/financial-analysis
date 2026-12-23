"""Offline tests for consolidation, capability coverage and multi-broker sync wiring."""

import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from invest.brokers.broker_report import build_identity_coverage, build_reconciliation
from invest.brokers.capability_matrix import CAPABILITIES, broker_coverage, matrix
from invest.brokers.cli import handle_brokers
from invest.brokers.consolidate import ConsolidationError, consolidate_portfolios
from invest.brokers.errors import BrokerConfigurationError
from invest.brokers.sync import _enriches
from invest.portfolio.accounting import compute_portfolio, merge_fx_rates, new_portfolio


def _doc(broker, account, lots):
    doc = new_portfolio()
    doc["accounts"][account] = {"account_id": account, "broker": broker}
    for index in range(lots):
        doc["lots"].append({"account_id": account, "lot_id": f"{account}_{index}", "instrument_id": f"{broker}_{index}", "quantity": 1})
    doc["snapshots"].append({"account_id": account, "broker": broker})
    return doc


class ConsolidateTests(unittest.TestCase):
    def test_merges_distinct_accounts(self):
        merged = consolidate_portfolios([("ibkr.json", _doc("ibkr", "U1", 2)), ("etoro.json", _doc("etoro", "etoro_real", 3))])
        self.assertEqual(set(merged["accounts"]), {"U1", "etoro_real"})
        self.assertEqual(len(merged["lots"]), 5)
        self.assertEqual(len(merged["snapshots"]), 2)

    def test_duplicate_account_is_rejected(self):
        with self.assertRaises(ConsolidationError):
            consolidate_portfolios([("a.json", _doc("ibkr", "U1", 1)), ("b.json", _doc("ibkr", "U1", 1))])

    def test_empty_documents_rejected(self):
        with self.assertRaises(ConsolidationError):
            consolidate_portfolios([])

    def test_fx_history_deduplicated(self):
        a = new_portfolio()
        a["fx_rate_history"] = [{"currency": "USD", "rate": 1.1, "as_of": "2026-01-01"}]
        a["accounts"]["U1"] = {"account_id": "U1", "broker": "ibkr"}
        b = new_portfolio()
        b["fx_rate_history"] = [{"currency": "USD", "rate": 1.1, "as_of": "2026-01-01"}]
        b["accounts"]["E1"] = {"account_id": "E1", "broker": "etoro"}
        merged = consolidate_portfolios([("a", a), ("b", b)])
        self.assertEqual(len(merged["fx_rate_history"]), 1)


class ConsolidationComputeTests(unittest.TestCase):
    def test_issuer_concentration_tolerates_null_listing(self):
        from invest.brokers.consolidate import consolidate_portfolios as merge

        ibkr = new_portfolio()
        ibkr["accounts"]["U1"] = {"account_id": "U1", "broker": "ibkr"}
        ibkr["lots"].append(
            {
                "account_id": "U1",
                "lot_id": "l1",
                "instrument_id": "ibkr_1",
                "listing_id": "L1",
                "issuer_id": "iss1",
                "quantity": 1,
                "market_value": 100.0,
                "market_value_currency": "EUR",
                "currency": "EUR",
            }
        )
        etoro = new_portfolio()
        etoro["accounts"]["etoro_real"] = {"account_id": "etoro_real", "broker": "etoro"}
        # eToro lots have no listing identity yet; consolidation must not crash.
        etoro["lots"].append(
            {
                "account_id": "etoro_real",
                "lot_id": "l2",
                "instrument_id": "etoro_2_real_asset",
                "listing_id": None,
                "issuer_id": None,
                "quantity": 1,
                "market_value": 50.0,
                "market_value_currency": "USD",
                "currency": "USD",
            }
        )
        merged = merge([("a", ibkr), ("b", etoro)])
        merge_fx_rates(merged, {"fx_rates": {"USD": 0.9}, "as_of": "2026-12-23", "source": "test"})
        computed = compute_portfolio(merged, as_of=None)
        self.assertIn("issuer_concentration", computed)


class IdentityAndEnrichmentTests(unittest.TestCase):
    def test_enriches_only_pure_superset(self):
        old = {"instrument_id": "x", "asset_class": "other", "name": None}
        self.assertTrue(_enriches(old, {"instrument_id": "x", "asset_class": "other", "name": "N", "symbol": "S"}))
        self.assertFalse(_enriches(old, {"instrument_id": "x", "asset_class": "equity", "name": "N"}))
        self.assertFalse(_enriches(old, {"instrument_id": "x"}))

    def test_identity_coverage_counts_and_nav(self):
        import json
        import tempfile
        from pathlib import Path

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        doc = new_portfolio()
        doc["accounts"]["E1"] = {"account_id": "E1", "broker": "etoro", "base_currency": "USD"}
        doc["instruments"]["etoro_1_real_asset"] = {"instrument_id": "etoro_1_real_asset", "symbol": "AAPL", "identity_resolved": True}
        doc["instruments"]["etoro_2_real_asset"] = {"instrument_id": "etoro_2_real_asset", "name": None}
        doc["lots"] = [
            {"account_id": "E1", "lot_id": "a", "instrument_id": "etoro_1_real_asset", "market_value": 100.0, "market_value_currency": "USD"},
            {"account_id": "E1", "lot_id": "b", "instrument_id": "etoro_2_real_asset", "market_value": 50.0, "market_value_currency": "USD"},
        ]
        (root / "etoro-default.json").write_text(json.dumps(doc))
        report = build_identity_coverage([root / "etoro-default.json"])
        self.assertEqual(report["brokers"]["etoro"]["positions"], 2)
        self.assertEqual(report["brokers"]["etoro"]["resolved"], 1)
        self.assertEqual(report["brokers"]["etoro"]["count_pct"], 50.0)


class ReconciliationBridgeTests(unittest.TestCase):
    def test_bridge_attaches_components(self):
        import json
        import tempfile
        from pathlib import Path

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        doc = new_portfolio()
        doc["accounts"]["E1"] = {"account_id": "E1", "broker": "etoro", "base_currency": "USD"}
        doc["instruments"]["i"] = {"instrument_id": "i"}
        doc["lots"] = [{"account_id": "E1", "lot_id": "a", "instrument_id": "i", "quantity": 1, "market_value": 100.0, "market_value_currency": "USD"}]
        doc["cash_positions"] = [
            {"account_id": "E1", "cash_id": "c", "currency": "USD", "settled_amount": 50.0, "unsettled_amount": 0.0, "unclassified_amount": 0.0, "reserved_amount": 0.0, "locked_amount": 0.0}
        ]
        doc["broker_totals"] = [{"account_id": "E1", "as_of": "2026-12-23", "currency": "USD", "total_net_assets": 150.0, "cash": 50.0, "positions_market_value": 100.0, "source_batch_id": "b1"}]
        doc["snapshots"] = [{"account_id": "E1", "broker": "etoro"}]
        (root / "etoro-default.json").write_text(json.dumps(doc))
        report = build_reconciliation([root / "etoro-default.json"], base_currency="USD")
        self.assertIn("status", report)
        self.assertTrue(report.get("explanation"))
        # When the accounting layer produces an account row, bridge components attach.
        for row in report["accounts"]:
            self.assertIn("broker_cash", row)
            self.assertIn("broker_positions", row)


class CapabilityTests(unittest.TestCase):
    def test_matrix_has_every_capability(self):
        rows = matrix("etoro")
        self.assertEqual(set(rows), set(CAPABILITIES))
        self.assertTrue(rows["open_positions"]["implemented"])
        self.assertTrue(rows["current_portfolio_snapshot"]["implemented"])
        self.assertFalse(rows["dividends"]["implemented"])

    def test_broker_coverage_unions_providers(self):
        coverage = broker_coverage("ibkr")
        self.assertEqual(set(coverage), set(CAPABILITIES))
        # Gateway implements account_discovery, Flex documents dividends.
        self.assertTrue(coverage["account_discovery"]["implemented"])
        self.assertEqual(set(coverage["dividends"]["providers"]), {"ibkr_flex", "ibkr_gateway"})
        self.assertFalse(coverage["dividends"]["implemented"])

    def test_override_sets_are_honoured(self):
        rows = matrix("ibkr_flex", implemented=("dividends",), live_tested=("open_positions",))
        self.assertTrue(rows["dividends"]["implemented"])
        self.assertTrue(rows["open_positions"]["successfully_tested_live"])

    def test_unknown_broker_rejected(self):
        with self.assertRaises(ValueError):
            broker_coverage("kraken")


class CoverageCliTests(unittest.TestCase):
    def test_coverage_text_and_json(self):
        args = argparse.Namespace(brokers_command="coverage", broker=None, output_format="json")
        payload = json.loads(handle_brokers(args))
        self.assertIn("ibkr", payload)
        self.assertIn("etoro", payload)
        text = handle_brokers(argparse.Namespace(brokers_command="coverage", broker="etoro", output_format="text"))
        self.assertIn("etoro:", text)


class SyncAllWiringTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _sync_args(self):
        return argparse.Namespace(
            brokers_command="sync",
            broker=None,
            all_brokers=True,
            profile="default",
            output_format="json",
            output=None,
            portfolio=None,
            portfolio_id="default",
            base_currency="EUR",
            dry_run=True,
        )

    def test_sync_all_reports_each_broker(self):
        observed = []

        def fake_single(args, broker, store, env_map):
            observed.append(broker)
            return {"status": "complete", "dry_run": True, "accepted": 0}

        with patch("invest.brokers.cli._run_single_broker", side_effect=fake_single):
            payload = json.loads(handle_brokers(self._sync_args(), env_map={"ETORO_SYNC_ENABLED": "true"}, store=None))
        self.assertEqual(observed, ["ibkr", "etoro"])
        self.assertEqual(payload["etoro"]["status"], "complete")

    def test_missing_broker_and_all_errors(self):
        args = self._sync_args()
        args.all_brokers = False
        with self.assertRaises(BrokerConfigurationError):
            handle_brokers(args, env_map={}, store=None)


if __name__ == "__main__":
    unittest.main()
