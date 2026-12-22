# pylint: disable=line-too-long,duplicate-code
"""Tests for Milestone 7.0 read-only portfolio ingestion, accounting, exposures, reconciliation and CLI."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

from invest.portfolio.accounting import (
    compute_portfolio,
    load_analysis_results,
    merge_import,
    new_portfolio,
)
from invest.portfolio.importers import parse_statement

ROOT = Path(__file__).resolve().parents[1]
FX_DIR = ROOT / "fixtures" / "synthetic" / "portfolio"


def _build_portfolio() -> dict:
    portfolio = new_portfolio("EUR", "synthetic-test")
    fx = json.loads((FX_DIR / "fx_rates.json").read_text())["fx_rates"]
    for filename, broker, account in (
        ("ibkr_statement.csv", "ibkr", None),
        ("etoro_statement.csv", "etoro", "ETORO123"),
        ("generic_portfolio.csv", "generic", None),
        ("manual_assets.json", "manual", None),
    ):
        parsed = parse_statement(FX_DIR / filename, broker=broker, base_currency="EUR", account_id=account)
        merge_import(portfolio, parsed, fx_rates=fx)
    return portfolio


def _run_cli(args: list[str]) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run([sys.executable, "-m", "invest", *args], cwd=ROOT, env=env, text=True, capture_output=True, check=False)


class PortfolioInventoryTests(unittest.TestCase):
    """Synthetic multi-broker inventory, accounting identities and exposure tests."""

    def test_all_formats_consolidated_totals_and_provenance(self):
        portfolio = _build_portfolio()
        self.assertEqual(len(portfolio["imports"]), 4)
        self.assertEqual({row["broker"] for row in portfolio["imports"]}, {"ibkr", "etoro", "generic", "manual"})
        self.assertEqual(len(portfolio["lots"]), 8 + 4 + 1 + 2)
        self.assertEqual(len(portfolio["transactions"]), 6 + 7 + 1)
        self.assertTrue(all(row.get("source_sha256") and row.get("raw_rows") for row in portfolio["imports"]))
        self.assertGreater(sum(len(row["raw_rows"]) for row in portfolio["imports"]), 20)
        report = compute_portfolio(portfolio, as_of=date(2026, 12, 22))
        totals = report["totals"]
        self.assertAlmostEqual(totals["invested_value"], 34368.65, places=2)
        self.assertAlmostEqual(totals["liquid_positions_value"], 16668.65, places=2)
        self.assertAlmostEqual(totals["locked_or_restricted_positions_value"], 17700.00, places=2)
        self.assertAlmostEqual(totals["settled_cash"], 12571.98, places=2)
        self.assertAlmostEqual(totals["unsettled_cash"], 500.00, places=2)
        self.assertAlmostEqual(totals["reserved_cash"], 2000.00, places=2)
        self.assertAlmostEqual(totals["locked_cash"], 500.00, places=2)
        self.assertAlmostEqual(totals["available_cash"], 10071.98, places=2)
        self.assertAlmostEqual(totals["total_cash"], 13071.98, places=2)
        self.assertAlmostEqual(totals["liquid_value"], 26740.63, places=2)
        self.assertAlmostEqual(totals["total_net_assets"], 47440.63, places=2)
        self.assertAlmostEqual(totals["illiquid_or_restricted_value"], totals["total_net_assets"] - totals["liquid_value"], places=2)
        self.assertEqual(set(report["accounts"]), {"DU1234567", "ETORO123", "GEN_GBP", "external_wallet"})
        # Multi-currency conversion: GBP 500*1.17=585, USD 650*.93519=607.87, CHF 5000*1.04=5200.
        self.assertAlmostEqual(report["accounts"]["GEN_GBP"]["total_net_assets"], 819.0, places=2)
        self.assertIn("CHF", report["currency_exposure"])
        self.assertAlmostEqual(report["currency_exposure"]["CHF"]["value"], 5200.0, places=2)
        # Asset classes include stocks, ETF/fund, bond, money market, physical and listed precious metals, crypto, cash.
        for asset_class in ("equity", "fund", "bond", "money_market", "physical_precious_metal", "listed_precious_metal", "crypto", "cash"):
            self.assertIn(asset_class, report["asset_classes"])
        # SAP ordinary + ADR share issuer; AAPL across IBKR/eToro lots share issuer; foreign listings stay separate in currency exposure.
        issuers = {row["issuer_id"]: row for row in report["issuer_concentration"]}
        self.assertAlmostEqual(issuers["sap"]["value"], 1200.0 + 650.0 * 0.93519, places=2)
        self.assertEqual(len(issuers["sap"]["listing_ids"]), 2)
        self.assertAlmostEqual(issuers["apple"]["value"], (600.0 + 400.0 + 800.0) * 0.93519, places=2)
        self.assertEqual(len(issuers["apple"]["lots"]), 3)
        # Fund look-through is exposure-only and never added to NAV; external gold/crypto counted exactly once.
        self.assertFalse(report["lookthrough_exposure"]["included_in_nav"])
        self.assertAlmostEqual(sum(row["exposure_value_base"] for row in report["lookthrough_exposure"]["rows"]), 2000.0, places=2)
        nav_without_lookthrough = totals["total_net_assets"]
        self.assertAlmostEqual(nav_without_lookthrough, 47440.63, places=2)
        self.assertIn("SAP", {row["issuer_name"] for row in report["issuer_concentration"]})
        self.assertEqual(report["broker_reconciliation"]["status"], "pass")
        self.assertTrue(all(rec["status"] == "pass" for rec in report["broker_reconciliation"]["accounts"]))
        # Locked/restricted, pending order, unsettled and external wallet are reported explicitly.
        self.assertEqual(len(report["pending_orders"]), 1)
        self.assertTrue(any(p["locked"] for p in report["positions"]))
        self.assertTrue(any(p["external_asset"] for p in report["positions"]))
        self.assertTrue(any(t["type"] == "dividend" for t in portfolio["transactions"]))
        self.assertTrue(any(t["type"] == "fee" for t in portfolio["transactions"]))
        self.assertTrue(any(t["type"] == "deposit" for t in portfolio["transactions"]))
        self.assertTrue(any(t["type"] == "withdrawal" for t in portfolio["transactions"]))

    def test_idempotency_duplicate_lot_and_discrepancy_exposure(self):
        portfolio = _build_portfolio()
        before = compute_portfolio(portfolio, as_of=date(2026, 12, 22))["totals"]["total_net_assets"]
        parsed = parse_statement(FX_DIR / "ibkr_statement.csv", broker="ibkr", base_currency="EUR")
        again = merge_import(portfolio, parsed)
        self.assertFalse(again["imported"])
        self.assertEqual(again["reason"], "duplicate_import_batch")
        self.assertAlmostEqual(compute_portfolio(portfolio, as_of=date(2026, 12, 22))["totals"]["total_net_assets"], before, places=2)
        # New batch containing duplicate lot id should not double-count.
        duplicate = copy.deepcopy(parsed)
        duplicate["import_id"] = "ibkr_duplicate_test"
        duplicate["source_sha256"] = "different-hash"
        merge_import(portfolio, duplicate)
        self.assertAlmostEqual(compute_portfolio(portfolio, as_of=date(2026, 12, 22))["totals"]["total_net_assets"], before, places=2)
        issues = compute_portfolio(portfolio, as_of=date(2026, 12, 22))["validation"]["issues"]
        self.assertTrue(any(issue["type"] == "duplicate_lot_id" for issue in issues))
        # Broker total mismatch is exposed.
        bad = copy.deepcopy(portfolio)
        bad["broker_totals"][0]["total_net_assets"] = 99999.0
        report = compute_portfolio(bad, as_of=date(2026, 12, 22))
        self.assertEqual(report["broker_reconciliation"]["status"], "discrepancy")
        self.assertTrue(any(issue["type"] == "broker_reconciliation_discrepancy" for issue in report["data_quality"]["errors"]))
        # Missing FX rate is an error and excludes unconvertible values from base totals.
        nofx = copy.deepcopy(portfolio)
        nofx["fx_rates"].pop("USD")
        report_nofx = compute_portfolio(nofx, as_of=date(2026, 12, 22))
        self.assertEqual(report_nofx["data_quality"]["status"], "error")
        self.assertTrue(any(issue["type"] == "missing_fx_rate" for issue in report_nofx["data_quality"]["errors"]))

    def test_corporate_action_split_and_ticker_change(self):
        portfolio = new_portfolio("EUR", "ca")
        portfolio["accounts"]["A1"] = {"account_id": "A1", "broker": "manual", "name": "A1", "base_currency": "EUR"}
        portfolio["issuers"]["test"] = {"issuer_id": "test", "name": "Test Co", "tickers": ["OLD"], "sector": "Technology", "country": "United States"}
        portfolio["instruments"]["test_eq"] = {
            "instrument_id": "test_eq",
            "issuer_id": "test",
            "name": "Test Co",
            "asset_class": "equity",
            "instrument_type": "equity",
            "isin": "US0000000010",
            "currency": "USD",
            "tradable": True,
        }
        portfolio["listings"]["nasdaq_old_usd"] = {"listing_id": "nasdaq_old_usd", "instrument_id": "test_eq", "ticker": "OLD", "exchange": "NASDAQ", "currency": "USD", "tradable": True}
        portfolio["lots"].append(
            {
                "lot_id": "lot1",
                "account_id": "A1",
                "listing_id": "nasdaq_old_usd",
                "instrument_id": "test_eq",
                "issuer_id": "test",
                "quantity": 2.0,
                "cost_basis": 200.0,
                "cost_currency": "USD",
                "market_price": 100.0,
                "market_value": 200.0,
                "market_value_currency": "USD",
                "currency": "USD",
                "locked": False,
                "restricted": False,
                "nontradable": False,
                "external_asset": False,
            }
        )
        portfolio["corporate_actions"].append({"action_id": "split1", "type": "split", "symbol": "OLD", "effective_date": "2026-06-01", "ratio": 2.0, "applied": False})
        portfolio["corporate_actions"].append(
            {"action_id": "ticker1", "type": "ticker_change", "symbol": "OLD", "new_symbol": "NEW", "new_exchange": "NYSE", "effective_date": "2026-07-01", "applied": False}
        )
        report = compute_portfolio(portfolio, as_of=date(2026, 12, 22))
        position = report["positions"][0]
        self.assertAlmostEqual(position["quantity"], 4.0)
        self.assertAlmostEqual(position["market_price"], 50.0)
        # FX is absent in this focused CA fixture, so the base value is intentionally excluded with an error;
        # local split-preserved market value is asserted below.
        self.assertEqual(len(report["applied_corporate_actions"]), 2)
        self.assertEqual(position["listing_id"], "nyse_new_usd")
        self.assertEqual(len(position["corporate_action_history"]), 2)
        # Split before ticker change combined: 2 shares -> 4 shares -> mapping NEW; market value preserved.
        self.assertAlmostEqual(position["market_value_local"], 200.0)

    def test_optional_analysis_enrichment_and_price_fallback_without_requiring_valuation(self):
        portfolio = new_portfolio("USD", "analysis-link")
        portfolio["fx_rates"]["EUR"] = {"rate": 1.0 / 1.07, "source": "test"}
        portfolio["accounts"]["M1"] = {"account_id": "M1", "broker": "manual", "name": "Manual", "base_currency": "USD"}
        for symbol, name, price, value in (("TEST", "Test Co", None, None), ("NOANALYSIS", "No Analysis Co", 20.0, 200.0)):
            instrument_id = f"{symbol.lower()}_equity"
            listing_id = f"nasdaq_{symbol.lower()}_usd"
            portfolio["issuers"][symbol.lower()] = {"issuer_id": symbol.lower(), "name": name, "tickers": [symbol], "sector": "Technology", "country": "United States"}
            portfolio["instruments"][instrument_id] = {
                "instrument_id": instrument_id,
                "issuer_id": symbol.lower(),
                "name": name,
                "asset_class": "equity",
                "instrument_type": "equity",
                "isin": f"US{symbol:0>10}"[:12],
                "currency": "USD",
                "tradable": True,
            }
            portfolio["listings"][listing_id] = {"listing_id": listing_id, "instrument_id": instrument_id, "ticker": symbol, "exchange": "NASDAQ", "currency": "USD", "tradable": True}
            portfolio["lots"].append(
                {
                    "lot_id": f"lot-{symbol}",
                    "account_id": "M1",
                    "listing_id": listing_id,
                    "instrument_id": instrument_id,
                    "issuer_id": symbol.lower(),
                    "quantity": 10.0,
                    "cost_basis": 100.0,
                    "cost_currency": "USD",
                    "market_price": price,
                    "market_value": value,
                    "market_value_currency": "USD",
                    "currency": "USD",
                    "locked": False,
                    "restricted": False,
                    "nontradable": False,
                    "external_asset": False,
                }
            )
        analysis = load_analysis_results([FX_DIR / "analysis_enrichment.json"])
        report = compute_portfolio(portfolio, as_of=date(2026, 12, 22), analysis_results=analysis)
        positions = {p["symbol"]: p for p in report["positions"]}
        self.assertEqual(positions["TEST"]["analysis"]["status"], "not_available")
        self.assertEqual(positions["TEST"]["valuation_basis"], "cost_basis_fallback")
        self.assertEqual(positions["NOANALYSIS"]["analysis"]["status"], "not_available")
        self.assertIn("TEST", report["data_quality"]["missing_information"]["unavailable_analysis_tickers"])
        # Add a synthetic analysis result for TEST with price fallback and eligibility metadata.
        analysis["TEST"] = {
            "ticker": "TEST",
            "price": 50.0,
            "price_currency": "USD",
            "sector": "Technology",
            "country": "United States",
            "valuation_available": True,
            "research_available": True,
            "base_value_per_share": 55.0,
            "eligible_for_portfolio_risk_analysis": True,
            "eligible_for_valuation_driven_allocation": False,
            "manual_review_required": True,
        }
        analysis["test"] = analysis["TEST"]
        report = compute_portfolio(portfolio, as_of=date(2026, 12, 22), analysis_results=analysis)
        positions = {p["symbol"]: p for p in report["positions"]}
        self.assertEqual(positions["TEST"]["valuation_basis"], "analysis_market_price_fallback")
        self.assertAlmostEqual(positions["TEST"]["market_value_base"], 500.0)
        self.assertEqual(positions["TEST"]["analysis"]["status"], "linked")
        self.assertIn("TEST", report["eligibility_summary"]["eligible_for_portfolio_risk_tickers"])
        self.assertIn("TEST", report["eligibility_summary"]["manual_review_tickers"])
        # Position without analysis remains in NAV and inventory.
        self.assertAlmostEqual(report["totals"]["total_net_assets"], 700.0)
        self.assertIn("NOANALYSIS", report["data_quality"]["missing_information"]["unavailable_analysis_tickers"])


class PortfolioCliTests(unittest.TestCase):
    """End-to-end read-only portfolio CLI import and all reporting views."""

    def test_cli_import_validate_and_all_views(self):
        with tempfile.TemporaryDirectory() as tmp:
            portfolio_path = Path(tmp) / "portfolio.json"
            commands = [
                [
                    "portfolio",
                    "import",
                    "--broker",
                    "ibkr",
                    "--file",
                    str(FX_DIR / "ibkr_statement.csv"),
                    "--portfolio",
                    str(portfolio_path),
                    "--fx-rates",
                    str(FX_DIR / "fx_rates.json"),
                    "--as-of",
                    "2026-12-22",
                ],
                [
                    "portfolio",
                    "import",
                    "--broker",
                    "etoro",
                    "--file",
                    str(FX_DIR / "etoro_statement.csv"),
                    "--portfolio",
                    str(portfolio_path),
                    "--fx-rates",
                    str(FX_DIR / "fx_rates.json"),
                    "--account",
                    "ETORO123",
                    "--as-of",
                    "2026-12-22",
                ],
                [
                    "portfolio",
                    "import",
                    "--broker",
                    "generic",
                    "--file",
                    str(FX_DIR / "generic_portfolio.csv"),
                    "--portfolio",
                    str(portfolio_path),
                    "--fx-rates",
                    str(FX_DIR / "fx_rates.json"),
                    "--as-of",
                    "2026-12-22",
                ],
                [
                    "portfolio",
                    "import",
                    "--broker",
                    "manual",
                    "--file",
                    str(FX_DIR / "manual_assets.json"),
                    "--portfolio",
                    str(portfolio_path),
                    "--fx-rates",
                    str(FX_DIR / "fx_rates.json"),
                    "--as-of",
                    "2026-12-22",
                ],
            ]
            for args in commands:
                result = _run_cli(args)
                self.assertEqual(result.returncode, 0, result.stderr)
            # All views run in text and JSON modes.
            for view in ("validate", "overview", "accounts", "asset-classes", "currencies", "exposures", "issuers", "data-quality"):
                result = _run_cli(["portfolio", view, "--portfolio", str(portfolio_path), "--as-of", "2026-12-22", "--format", "json", "--analysis-results", str(FX_DIR / "analysis_enrichment.json")])
                self.assertEqual(result.returncode, 0, f"{view}: {result.stderr}")
                payload = json.loads(result.stdout)
                self.assertIn("totals", payload)
            overview = _run_cli(["portfolio", "overview", "--portfolio", str(portfolio_path), "--as-of", "2026-12-22", "--format", "text"])
            self.assertEqual(overview.returncode, 0, overview.stderr)
            self.assertIn("Total net assets", overview.stdout)
            self.assertIn("Broker reconciliation: pass", overview.stdout)
            quality = _run_cli(
                ["portfolio", "data-quality", "--portfolio", str(portfolio_path), "--as-of", "2026-12-22", "--format", "json", "--analysis-results", str(FX_DIR / "analysis_enrichment.json")]
            )
            dq = json.loads(quality.stdout)
            self.assertGreaterEqual(dq["data_quality"]["raw_rows_preserved"], 20)
            # Output parameter writes the selected view.
            out_path = Path(tmp) / "overview.txt"
            write = _run_cli(["portfolio", "overview", "--portfolio", str(portfolio_path), "--as-of", "2026-12-22", "--format", "text", "--output", str(out_path)])
            self.assertEqual(write.returncode, 0, write.stderr)
            self.assertIn("Total net assets", out_path.read_text())


if __name__ == "__main__":
    unittest.main()
