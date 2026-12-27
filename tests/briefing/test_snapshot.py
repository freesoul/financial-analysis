"""Offline tests for authoritative portfolio snapshot loading."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from invest.briefing.snapshot import load_portfolio_snapshot, snapshot_fingerprint
from invest.portfolio.accounting import new_portfolio


def _raw_portfolio(*, quantity: float = 10.0, price: float = 100.0, updated_at: str = "2026-12-20T08:00:00Z", broker: str = "ibkr") -> dict:
    """Build a minimal hand-solvable canonical portfolio (EUR, one lot, EUR cash)."""
    portfolio = new_portfolio(base_currency="EUR", portfolio_id="default")
    portfolio["updated_at"] = updated_at
    portfolio["accounts"] = {"ACC1": {"account_id": "ACC1", "broker": broker, "name": "Main", "base_currency": "EUR"}}
    portfolio["issuers"] = {"issuer_acme": {"issuer_id": "issuer_acme", "name": "Acme Corp", "sector": "Technology", "country": "US"}}
    portfolio["instruments"] = {
        "inst_acme": {
            "instrument_id": "inst_acme",
            "issuer_id": "issuer_acme",
            "symbol": "ACME",
            "name": "Acme",
            "asset_class": "equity",
            "isin": "US0000000001",
            "currency": "EUR",
        }
    }
    portfolio["listings"] = {"listing_acme": {"listing_id": "listing_acme", "ticker": "ACME", "exchange": "XETRA", "currency": "EUR"}}
    portfolio["lots"] = [
        {
            "lot_id": "lot1",
            "account_id": "ACC1",
            "instrument_id": "inst_acme",
            "listing_id": "listing_acme",
            "issuer_id": "issuer_acme",
            "quantity": quantity,
            "market_price": price,
            "currency": "EUR",
            "cost_basis": quantity * 50.0,
        }
    ]
    portfolio["cash_positions"] = [{"cash_id": "cash1", "account_id": "ACC1", "currency": "EUR", "settled_amount": 500.0, "unsettled_amount": 0.0, "unclassified_amount": 0.0}]
    portfolio["imports"] = [{"import_id": "imp1", "broker": broker, "statement_date": updated_at[:10], "source_sha256": "abc123", "import_mode": "snapshot"}]
    return portfolio


def _write_json(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class PortfolioPathTests(unittest.TestCase):
    """Explicit portfolio_path handling: overview, raw canonical, missing."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_computed_overview_returned_with_identity(self):
        overview = {
            "positions": [{"lot_id": "lot1", "symbol": "ACME", "quantity": 10.0, "market_value_base": 1000.0}],
            "totals": {"total_net_assets": 1500.0},
            "portfolio_id": "default",
            "base_currency": "EUR",
            "updated_at": "2026-12-26T08:00:00Z",
        }
        path = _write_json(self.root / "overview.json", overview)
        snapshot = load_portfolio_snapshot(portfolio_path=path, as_of="2026-12-27")
        self.assertEqual(snapshot["status"], "available")
        self.assertEqual(snapshot["source"], "portfolio_path_overview")
        self.assertEqual(snapshot["positions_count"], 1)
        self.assertFalse(snapshot["stale"])
        again = load_portfolio_snapshot(portfolio_path=path, as_of="2026-12-27")
        self.assertEqual(snapshot["snapshot_fingerprint"], again["snapshot_fingerprint"])

    def test_raw_canonical_document_is_computed(self):
        path = _write_json(self.root / "raw.json", _raw_portfolio())
        snapshot = load_portfolio_snapshot(portfolio_path=path, as_of="2026-12-27")
        self.assertEqual(snapshot["status"], "available")
        self.assertEqual(snapshot["source"], "portfolio_path")
        self.assertEqual(snapshot["positions_count"], 1)
        self.assertEqual(snapshot["lots_count"], 1)
        self.assertEqual(snapshot["accounting_nav"], 1500.0)  # 10 x 100 EUR lot + 500 EUR cash
        self.assertEqual(snapshot["investable_nav"], 1500.0)

    def test_stored_file_never_mutated_on_read(self):
        path = _write_json(self.root / "raw.json", _raw_portfolio())
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        load_portfolio_snapshot(portfolio_path=path, as_of="2026-12-27")
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)

    def test_missing_explicit_path_is_unavailable_not_invented(self):
        snapshot = load_portfolio_snapshot(portfolio_path=self.root / "nope.json", as_of="2026-12-27")
        self.assertEqual(snapshot["status"], "unavailable")
        self.assertEqual(snapshot["positions_count"], 0)
        self.assertTrue(any("not_found" in reason for reason in snapshot["reasons"]))

    def test_market_data_fx_reported(self):
        path = _write_json(self.root / "raw.json", _raw_portfolio())
        market = {"prices": {}, "fx": {"USD": [{"date": "2026-12-24", "rate": 1.16, "source": "test"}]}}
        snapshot = load_portfolio_snapshot(portfolio_path=path, market_data=market, as_of="2026-12-27")
        self.assertEqual(snapshot["status"], "available")
        self.assertEqual(snapshot["fx_status"]["status"], "available")
        self.assertIn("USD", snapshot["fx_status"]["currencies"])


class IdentityAndFreshnessTests(unittest.TestCase):
    """Fingerprint determinism and stale-age reporting."""

    def test_fingerprint_ignores_updated_at_but_not_holdings(self):
        base = _raw_portfolio()
        touched = _raw_portfolio()
        touched["updated_at"] = "2026-12-27T23:59:59Z"  # volatile metadata only
        self.assertEqual(snapshot_fingerprint(base), snapshot_fingerprint(touched))
        changed = _raw_portfolio(quantity=11.0)
        self.assertNotEqual(snapshot_fingerprint(base), snapshot_fingerprint(changed))

    def test_stale_age_from_snapshot_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write_json(Path(tmp) / "raw.json", _raw_portfolio(updated_at="2026-12-20T08:00:00Z"))
            snapshot = load_portfolio_snapshot(portfolio_path=path, as_of="2026-12-27")
            self.assertEqual(snapshot["snapshot_as_of"], "2026-12-20")
            self.assertEqual(snapshot["age_days"], 7)
            self.assertTrue(snapshot["stale"])
            self.assertEqual(snapshot["broker_snapshot_dates"], {"ibkr": "2026-12-20"})

    def test_fresh_snapshot_not_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write_json(Path(tmp) / "raw.json", _raw_portfolio(updated_at="2026-12-26T08:00:00Z"))
            snapshot = load_portfolio_snapshot(portfolio_path=path, as_of="2026-12-27")
            self.assertEqual(snapshot["age_days"], 1)
            self.assertFalse(snapshot["stale"])


class ConsolidationAndRefreshTests(unittest.TestCase):
    """Consolidated broker files, explicit unavailability and refresh semantics."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.broker_dir = Path(self.tmp.name) / "brokers"
        self.broker_dir.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _patched(self):
        return mock.patch("invest.brokers.cli.BROKER_CACHE_DIR", self.broker_dir)

    def test_consolidates_saved_broker_files(self):
        _write_json(self.broker_dir / "ibkr-default.json", _raw_portfolio(broker="ibkr"))
        with self._patched():
            snapshot = load_portfolio_snapshot(as_of="2026-12-27", restricted_assets_path=self.broker_dir / "absent.json")
        self.assertEqual(snapshot["status"], "available")
        self.assertEqual(snapshot["source"], "consolidated_broker_files")
        self.assertEqual(snapshot["positions_count"], 1)
        self.assertEqual(snapshot["accounting_nav"], 1500.0)

    def test_no_broker_files_is_explicitly_unavailable(self):
        with self._patched():
            snapshot = load_portfolio_snapshot(as_of="2026-12-27")
        self.assertEqual(snapshot["status"], "unavailable")
        self.assertTrue(snapshot["reasons"])
        self.assertIsNone(snapshot["portfolio"])

    def test_refresh_failure_preserves_last_valid_snapshot(self):
        path = _write_json(self.broker_dir / "raw.json", _raw_portfolio())

        def failing_refresh():
            raise RuntimeError("gateway unreachable")

        snapshot = load_portfolio_snapshot(
            portfolio_path=path,
            refresh=True,
            offline=False,
            refresh_fn=failing_refresh,
            as_of="2026-12-27",
            restricted_assets_path=self.broker_dir / "absent.json",
        )
        self.assertEqual(snapshot["refresh_status"], "failed")
        self.assertIn("gateway unreachable", snapshot["refresh_error"])
        self.assertEqual(snapshot["status"], "available")
        self.assertEqual(snapshot["positions_count"], 1)
        self.assertEqual(snapshot["accounting_nav"], 1500.0)

    def test_refresh_success_reports_ok(self):
        path = _write_json(self.broker_dir / "raw.json", _raw_portfolio())
        snapshot = load_portfolio_snapshot(
            portfolio_path=path,
            refresh=True,
            offline=False,
            refresh_fn=lambda: None,
            as_of="2026-12-27",
            restricted_assets_path=self.broker_dir / "absent.json",
        )
        self.assertEqual(snapshot["refresh_status"], "ok")
        self.assertIsNone(snapshot["refresh_error"])

    def test_refresh_while_offline_is_not_attempted(self):
        path = _write_json(self.broker_dir / "raw.json", _raw_portfolio())
        calls: list[int] = []
        snapshot = load_portfolio_snapshot(
            portfolio_path=path,
            refresh=True,
            offline=True,
            refresh_fn=lambda: calls.append(1),
            as_of="2026-12-27",
            restricted_assets_path=self.broker_dir / "absent.json",
        )
        self.assertEqual(calls, [])
        self.assertEqual(snapshot["refresh_status"], "not_requested")
        self.assertEqual(snapshot["status"], "available")


class RestrictedAssetTests(unittest.TestCase):
    """Persisted restricted declarations attach before accounting."""

    def test_restricted_declaration_reduces_investable_nav(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = _write_json(root / "raw.json", _raw_portfolio())
            declarations = _write_json(
                root / "restricted.json",
                {"restricted_assets": [{"symbol": "ACME", "status": "restricted", "reason": "frozen account line"}]},
            )
            snapshot = load_portfolio_snapshot(
                portfolio_path=path,
                restricted_assets_path=declarations,
                as_of="2026-12-27",
            )
            self.assertEqual(snapshot["restricted"]["declarations_count"], 1)
            self.assertEqual(snapshot["accounting_nav"], 1500.0)
            self.assertEqual(snapshot["investable_nav"], 500.0)  # lot excluded, EUR cash remains

    def test_missing_restricted_file_is_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = _write_json(root / "raw.json", _raw_portfolio())
            snapshot = load_portfolio_snapshot(
                portfolio_path=path,
                restricted_assets_path=root / "absent.json",
                as_of="2026-12-27",
            )
            self.assertEqual(snapshot["restricted"]["declarations_count"], 0)
            self.assertEqual(snapshot["warnings"], [])


if __name__ == "__main__":
    unittest.main()
