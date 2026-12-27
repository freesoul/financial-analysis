# pylint: disable=line-too-long,duplicate-code
"""Tests for Milestone 7.0 read-only portfolio ingestion, accounting, exposures, reconciliation and CLI."""

from __future__ import annotations

import copy
import csv
import json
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

try:
    from tests._helpers import run_cli, run_cli_subprocess
except ImportError:  # pragma: no cover - direct module execution
    from _helpers import run_cli, run_cli_subprocess

ROOT = Path(__file__).resolve().parents[1] if (Path(__file__).resolve().parents[1] / "src" / "invest").is_dir() else Path(__file__).resolve().parents[2]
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
        # Manual rows carry no statement date. Fix their synthetic evidence date
        # so the historical 2026-12-22 assertion does not depend on today's clock.
        manual_date = "2026-12-22" if broker == "manual" else None
        merge_import(portfolio, parsed, fx_rates=fx, statement_date=manual_date)
    return portfolio


def _run_cli(args: list[str]):
    return run_cli(args)


GENERIC_COLUMNS = (
    "row_type",
    "account_id",
    "account_name",
    "account_currency",
    "account_type",
    "symbol",
    "name",
    "asset_class",
    "currency",
    "quantity",
    "price",
    "market_value",
    "cost_basis",
    "isin",
    "exchange",
    "issuer_id",
    "issuer_name",
    "sector",
    "country",
    "acquisition_date",
    "lot_id",
    "locked",
    "restricted",
    "external_asset",
    "settled_amount",
    "unsettled_amount",
    "reserved_amount",
    "locked_amount",
    "transaction_type",
    "transaction_id",
    "amount",
    "date",
    "order_id",
    "side",
    "reserved_cash",
    "status",
    "total_net_assets",
    "as_of",
    "action_id",
    "action_type",
    "effective_date",
    "ratio",
    "new_symbol",
    "new_exchange",
    "statement_date",
    "reflected_in_statement",
)


def _generic_row(account_id: str, row_type: str, on_date: str, **fields) -> dict:
    row = {
        "row_type": row_type,
        "account_id": account_id,
        "account_name": f"{account_id} Account",
        "account_currency": "USD",
        "account_type": "brokerage",
        "currency": "USD",
        "date": on_date,
    }
    row.update(fields)
    return row


def _write_generic_statement(directory: Path, filename: str, rows: list[dict]) -> Path:
    path = directory / filename
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=GENERIC_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in GENERIC_COLUMNS})
    return path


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
        # New batch containing the same statement replaces the account snapshot rather than double-counting lots.
        duplicate = copy.deepcopy(parsed)
        duplicate["import_id"] = "ibkr_duplicate_test"
        duplicate["source_sha256"] = "different-hash"
        duplicate_result = merge_import(portfolio, duplicate)
        self.assertTrue(duplicate_result["active_state_updated"])
        self.assertAlmostEqual(compute_portfolio(portfolio, as_of=date(2026, 12, 22))["totals"]["total_net_assets"], before, places=2)
        self.assertEqual(len(portfolio["lots"]), 8 + 4 + 1 + 2)
        report = compute_portfolio(portfolio, as_of=date(2026, 12, 22))
        self.assertFalse(any(issue["type"] in {"duplicate_lot_ids", "duplicate_lot_id"} for issue in report["validation"]["issues"]))
        # Broker total mismatch is exposed on the active/latest snapshot state.
        bad = copy.deepcopy(portfolio)
        for total in bad["broker_totals"]:
            total["total_net_assets"] = 99999.0
        for snapshot in bad.get("snapshots", []):
            for total in snapshot.get("broker_totals", []):
                total["total_net_assets"] = 99999.0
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

    def test_snapshot_replacement_closed_positions_orders_cash_and_as_of_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            account = "SNAP_ACC"
            v1 = _write_generic_statement(
                tmp_path,
                "snapshot_v1.csv",
                [
                    _generic_row(
                        account,
                        "position",
                        "2026-01-31",
                        symbol="AAPL",
                        name="Apple Inc",
                        asset_class="equity",
                        quantity=10,
                        price=120,
                        market_value=1200,
                        cost_basis=1000,
                        exchange="NASDAQ",
                        issuer_id="apple",
                        issuer_name="Apple",
                        acquisition_date="2025-01-15",
                        lot_id="LOT-AAPL-1",
                    ),
                    _generic_row(
                        account,
                        "position",
                        "2026-01-31",
                        symbol="MSFT",
                        name="Microsoft Corp",
                        asset_class="equity",
                        quantity=5,
                        price=200,
                        market_value=1000,
                        cost_basis=800,
                        exchange="NASDAQ",
                        issuer_id="microsoft",
                        issuer_name="Microsoft",
                        acquisition_date="2025-03-01",
                        lot_id="LOT-MSFT-1",
                    ),
                    _generic_row(account, "cash", "2026-01-31", settled_amount=500),
                    _generic_row(account, "pending_order", "2026-01-31", order_id="ORD-1", symbol="AAPL", side="BUY", quantity=2, reserved_cash=200, status="pending"),
                    _generic_row(account, "broker_total", "2026-01-31", total_net_assets=2700),
                    _generic_row(account, "transaction", "2026-01-10", symbol="AAPL", transaction_type="dividend", amount=10, transaction_id="TX-DIV-1"),
                ],
            )
            v2 = _write_generic_statement(
                tmp_path,
                "snapshot_v2.csv",
                [
                    _generic_row(
                        account,
                        "position",
                        "2026-02-28",
                        symbol="AAPL",
                        name="Apple Inc",
                        asset_class="equity",
                        quantity=7,
                        price=130,
                        market_value=910,
                        cost_basis=700,
                        exchange="NASDAQ",
                        issuer_id="apple",
                        issuer_name="Apple",
                        acquisition_date="2025-01-15",
                        lot_id="LOT-AAPL-1",
                    ),
                    _generic_row(
                        account,
                        "position",
                        "2026-02-28",
                        symbol="GOOG",
                        name="Alphabet Inc",
                        asset_class="equity",
                        quantity=3,
                        price=100,
                        market_value=300,
                        cost_basis=250,
                        exchange="NASDAQ",
                        issuer_id="alphabet",
                        issuer_name="Alphabet",
                        acquisition_date="2026-02-10",
                        lot_id="LOT-GOOG-1",
                    ),
                    _generic_row(account, "cash", "2026-02-28", settled_amount=800),
                    _generic_row(account, "pending_order", "2026-02-28", order_id="ORD-1", symbol="AAPL", side="BUY", quantity=2, reserved_cash=0, status="cancelled"),
                    _generic_row(account, "pending_order", "2026-02-28", order_id="ORD-2", symbol="GOOG", side="BUY", quantity=1, reserved_cash=150, status="pending"),
                    _generic_row(account, "broker_total", "2026-02-28", total_net_assets=2010),
                    _generic_row(account, "transaction", "2026-01-10", symbol="AAPL", transaction_type="dividend", amount=10, transaction_id="TX-DIV-1"),
                    _generic_row(account, "transaction", "2026-02-15", symbol="GOOG", transaction_type="buy", quantity=3, amount=300, transaction_id="TX-BUY-2"),
                ],
            )
            portfolio = new_portfolio("USD", "snapshot-semantics")
            parsed_v1 = parse_statement(v1, broker="generic", base_currency="USD")
            self.assertEqual(parsed_v1["import_mode"], "snapshot")
            self.assertEqual(parsed_v1["statement_date"], "2026-01-31")
            first = merge_import(portfolio, parsed_v1)
            self.assertEqual(first["statement_date"], "2026-01-31")
            self.assertTrue(first["active_state_updated"])
            parsed_v2 = parse_statement(v2, broker="generic", base_currency="USD")
            self.assertEqual(parsed_v2["statement_date"], "2026-02-28")
            second = merge_import(portfolio, parsed_v2)
            self.assertTrue(second["active_state_updated"])
            self.assertFalse(second["stale"])

            # Active state is exactly the newer statement: no obsolete MSFT, no duplicate AAPL lot, cancelled order gone.
            active_lots = {lot["lot_id"]: lot for lot in portfolio["lots"]}
            self.assertEqual(set(active_lots), {"lot_aapl_1", "lot_goog_1"})
            self.assertAlmostEqual(active_lots["lot_aapl_1"]["quantity"], 7.0)
            self.assertAlmostEqual(active_lots["lot_goog_1"]["quantity"], 3.0)
            self.assertEqual(len(portfolio["cash_positions"]), 1)
            self.assertAlmostEqual(portfolio["cash_positions"][0]["settled_amount"], 800.0)
            self.assertEqual([order["order_id"] for order in portfolio["pending_orders"]], ["ord_2"])
            self.assertEqual(len(portfolio["broker_totals"]), 1)
            self.assertAlmostEqual(portfolio["broker_totals"][0]["total_net_assets"], 2010.0)
            self.assertEqual(len(portfolio["transactions"]), 2)

            # Append-only historical snapshots preserve prior state, provenance and tax-lot identity.
            snapshots = portfolio["snapshots"]
            self.assertEqual(len(snapshots), 2)
            self.assertEqual([row["statement_date"] for row in snapshots], ["2026-01-31", "2026-02-28"])
            for snapshot in snapshots:
                self.assertTrue(snapshot["snapshot_id"])
                self.assertTrue(snapshot["import_id"])
                self.assertTrue(snapshot["imported_at"])
                self.assertTrue(snapshot["source_sha256"])
                self.assertTrue(snapshot["raw_rows"])
            self.assertEqual(len(snapshots[0]["lots"]), 2)
            self.assertEqual({lot["lot_id"] for lot in snapshots[0]["lots"]}, {"lot_aapl_1", "lot_msft_1"})
            self.assertAlmostEqual(snapshots[0]["cash_positions"][0]["settled_amount"], 500.0)
            self.assertEqual([order["order_id"] for order in snapshots[0]["pending_orders"]], ["ord_1"])
            self.assertAlmostEqual(snapshots[0]["broker_totals"][0]["total_net_assets"], 2700.0)
            self.assertEqual(len(snapshots[1]["pending_orders"]), 2)
            self.assertAlmostEqual(snapshots[1]["lots"][0]["quantity"], 7.0)
            self.assertEqual(len(portfolio["imports"]), 2)
            self.assertTrue(all(row.get("raw_rows") and row.get("source_sha256") for row in portfolio["imports"]))

            # As-of historical reconstruction uses the latest statement snapshot at or before the requested date.
            historical = compute_portfolio(portfolio, as_of=date(2026, 2, 15))
            historical_positions = {row["symbol"]: row for row in historical["positions"]}
            self.assertEqual(set(historical_positions), {"AAPL", "MSFT"})
            self.assertAlmostEqual(historical_positions["AAPL"]["quantity"], 10.0)
            self.assertEqual([order["order_id"] for order in historical["pending_orders"]], ["ord_1"])
            self.assertAlmostEqual(historical["totals"]["settled_cash"], 500.0)
            self.assertAlmostEqual(historical["totals"]["total_net_assets"], 2700.0)
            self.assertEqual(historical["broker_reconciliation"]["status"], "pass")
            self.assertAlmostEqual(historical["broker_reconciliation"]["accounts"][0]["broker_total_base"], 2700.0)

            latest = compute_portfolio(portfolio, as_of=date(2026, 3, 5))
            latest_positions = {row["symbol"]: row for row in latest["positions"]}
            self.assertEqual(set(latest_positions), {"AAPL", "GOOG"})
            self.assertAlmostEqual(latest_positions["AAPL"]["quantity"], 7.0)
            self.assertAlmostEqual(latest["totals"]["settled_cash"], 800.0)
            self.assertAlmostEqual(latest["totals"]["total_net_assets"], 2010.0)
            self.assertEqual([order["order_id"] for order in latest["pending_orders"]], ["ord_2"])
            self.assertEqual(latest["broker_reconciliation"]["status"], "pass")
            self.assertAlmostEqual(latest["broker_reconciliation"]["accounts"][0]["broker_total_base"], 2010.0)
            self.assertEqual(len(latest["broker_reconciliation"]["accounts"]), 1)

            before_history = compute_portfolio(portfolio, as_of=date(2025, 12, 1))
            self.assertEqual(before_history["positions"], [])
            self.assertEqual(before_history["pending_orders"], [])
            self.assertAlmostEqual(before_history["totals"]["total_net_assets"], 0.0)

    def test_identical_repeated_statement_and_older_statement_after_newer(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            account = "REPEAT_ACC"
            statement = _write_generic_statement(
                tmp_path,
                "repeat.csv",
                [
                    _generic_row(
                        account,
                        "position",
                        "2026-01-31",
                        symbol="AAPL",
                        name="Apple Inc",
                        asset_class="equity",
                        quantity=10,
                        price=120,
                        market_value=1200,
                        cost_basis=1000,
                        exchange="NASDAQ",
                        issuer_id="apple",
                        issuer_name="Apple",
                        acquisition_date="2025-01-15",
                        lot_id="LOT-AAPL-1",
                    ),
                    _generic_row(account, "cash", "2026-01-31", settled_amount=500),
                    _generic_row(account, "broker_total", "2026-01-31", total_net_assets=1700),
                    _generic_row(account, "transaction", "2026-01-10", symbol="AAPL", transaction_type="buy", quantity=10, amount=1200),
                ],
            )
            portfolio = new_portfolio("USD", "repeat-idempotent")
            parsed = parse_statement(statement, broker="generic", base_currency="USD")
            merge_import(portfolio, parsed)
            duplicate = merge_import(portfolio, parse_statement(statement, broker="generic", base_currency="USD"))
            self.assertFalse(duplicate["imported"])
            self.assertEqual(duplicate["reason"], "duplicate_import_batch")
            # Identical statement with a different batch id replaces state and does not double count.
            repeated = parse_statement(statement, broker="generic", base_currency="USD")
            repeated["import_id"] = "repeat_different_batch"
            repeated["source_sha256"] = "different-hash"
            repeated_result = merge_import(portfolio, repeated)
            self.assertTrue(repeated_result["imported"])
            self.assertTrue(repeated_result["active_state_updated"])
            self.assertFalse(any(issue["type"] == "older_snapshot_preserved" for issue in portfolio["import_issues"]))
            self.assertEqual(len(portfolio["lots"]), 1)
            self.assertAlmostEqual(portfolio["lots"][0]["quantity"], 10.0)
            self.assertEqual(len(portfolio["cash_positions"]), 1)
            self.assertEqual(len(portfolio["broker_totals"]), 1)
            self.assertEqual(len(portfolio["transactions"]), 1)
            repeated_report = compute_portfolio(portfolio, as_of=date(2026, 2, 1))
            self.assertAlmostEqual(repeated_report["totals"]["total_net_assets"], 1700.0)
            self.assertEqual(len(repeated_report["positions"]), 1)
            self.assertEqual(len([snap for snap in portfolio["snapshots"] if snap["account_id"] == account]), 2)

            # Import a newer statement first, then an older statement: history retains both but active stays newer.
            newer_path = _write_generic_statement(
                tmp_path,
                "newer.csv",
                [
                    _generic_row(
                        account,
                        "position",
                        "2026-03-31",
                        symbol="AAPL",
                        name="Apple Inc",
                        asset_class="equity",
                        quantity=5,
                        price=130,
                        market_value=650,
                        cost_basis=500,
                        exchange="NASDAQ",
                        issuer_id="apple",
                        issuer_name="Apple",
                        acquisition_date="2025-01-15",
                        lot_id="LOT-AAPL-1",
                    ),
                    _generic_row(account, "cash", "2026-03-31", settled_amount=700),
                    _generic_row(account, "broker_total", "2026-03-31", total_net_assets=1350),
                ],
            )
            older_path = _write_generic_statement(
                tmp_path,
                "older.csv",
                [
                    _generic_row(
                        account,
                        "position",
                        "2026-02-28",
                        symbol="AAPL",
                        name="Apple Inc",
                        asset_class="equity",
                        quantity=8,
                        price=130,
                        market_value=1040,
                        cost_basis=800,
                        exchange="NASDAQ",
                        issuer_id="apple",
                        issuer_name="Apple",
                        acquisition_date="2025-01-15",
                        lot_id="LOT-AAPL-1",
                    ),
                    _generic_row(
                        account,
                        "position",
                        "2026-02-28",
                        symbol="MSFT",
                        name="Microsoft Corp",
                        asset_class="equity",
                        quantity=2,
                        price=200,
                        market_value=400,
                        cost_basis=350,
                        exchange="NASDAQ",
                        issuer_id="microsoft",
                        issuer_name="Microsoft",
                        acquisition_date="2025-03-01",
                        lot_id="LOT-MSFT-1",
                    ),
                    _generic_row(account, "cash", "2026-02-28", settled_amount=600),
                    _generic_row(account, "broker_total", "2026-02-28", total_net_assets=2040),
                ],
            )
            ordered = new_portfolio("USD", "older-after-newer")
            merge_import(ordered, parse_statement(newer_path, broker="generic", base_currency="USD"))
            stale_result = merge_import(ordered, parse_statement(older_path, broker="generic", base_currency="USD"))
            self.assertFalse(stale_result["active_state_updated"])
            self.assertTrue(stale_result["stale"])
            self.assertEqual(stale_result["stale_accounts"], [account])
            active_symbols = {position["symbol"] for position in compute_portfolio(ordered, as_of=date(2026, 4, 1))["positions"]}
            self.assertEqual(active_symbols, {"AAPL"})
            self.assertAlmostEqual(compute_portfolio(ordered, as_of=date(2026, 4, 1))["totals"]["total_net_assets"], 1350.0)
            self.assertEqual(len(ordered["snapshots"]), 2)
            self.assertEqual([snap["statement_date"] for snap in ordered["snapshots"]], ["2026-03-31", "2026-02-28"])
            stale_issues = [issue for issue in ordered["import_issues"] if issue["type"] == "older_snapshot_preserved"]
            self.assertEqual(len(stale_issues), 1)
            self.assertEqual(stale_issues[0]["severity"], "info")
            mid = compute_portfolio(ordered, as_of=date(2026, 3, 15))
            self.assertEqual({position["symbol"] for position in mid["positions"]}, {"AAPL", "MSFT"})
            self.assertAlmostEqual(mid["totals"]["total_net_assets"], 2040.0)
            self.assertTrue(any(issue["type"] == "older_snapshot_preserved" for issue in mid["data_quality"]["info"]))
            latest = compute_portfolio(ordered, as_of=date(2026, 4, 1))
            self.assertEqual(latest["positions"][0]["quantity"], 5.0)
            self.assertAlmostEqual(latest["totals"]["settled_cash"], 700.0)

    def test_transaction_only_import_preserves_positions_cash_and_reports_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            account = "TX_ACC"
            snapshot_path = _write_generic_statement(
                tmp_path,
                "snapshot.csv",
                [
                    _generic_row(
                        account,
                        "position",
                        "2026-01-31",
                        symbol="AAPL",
                        name="Apple Inc",
                        asset_class="equity",
                        quantity=10,
                        price=120,
                        market_value=1200,
                        cost_basis=1000,
                        exchange="NASDAQ",
                        issuer_id="apple",
                        issuer_name="Apple",
                        acquisition_date="2025-01-15",
                        lot_id="LOT-AAPL-1",
                    ),
                    _generic_row(account, "cash", "2026-01-31", settled_amount=500),
                    _generic_row(account, "broker_total", "2026-01-31", total_net_assets=1700),
                ],
            )
            tx_path = _write_generic_statement(
                tmp_path,
                "transactions_only.csv",
                [_generic_row(account, "transaction", "2026-02-15", symbol="MSFT", transaction_type="buy", quantity=1, amount=200, transaction_id="TX-ONLY-1")],
            )
            portfolio = new_portfolio("USD", "tx-only")
            merge_import(portfolio, parse_statement(snapshot_path, broker="generic", base_currency="USD"))
            parsed_tx = parse_statement(tx_path, broker="generic", base_currency="USD")
            self.assertEqual(parsed_tx["import_mode"], "transactions")
            self.assertEqual(parsed_tx["statement_date"], "2026-02-15")
            result = merge_import(portfolio, parsed_tx)
            self.assertEqual(result["import_mode"], "transactions")
            self.assertFalse(result["active_state_updated"])
            self.assertEqual(len(portfolio["lots"]), 1)
            self.assertAlmostEqual(portfolio["lots"][0]["quantity"], 10.0)
            self.assertEqual(len(portfolio["cash_positions"]), 1)
            self.assertAlmostEqual(portfolio["cash_positions"][0]["settled_amount"], 500.0)
            self.assertEqual(len(portfolio["broker_totals"]), 1)
            self.assertEqual(len(portfolio["snapshots"]), 1)
            self.assertEqual([tx["transaction_id"] for tx in portfolio["transactions"]], ["tx_only_1"])
            self.assertEqual(len(portfolio["imports"]), 2)
            report = compute_portfolio(portfolio, as_of=date(2026, 3, 1))
            self.assertAlmostEqual(report["totals"]["total_net_assets"], 1700.0)
            self.assertEqual(len(report["positions"]), 1)
            self.assertEqual(len(report["data_quality"]["imports"]), 2)
            self.assertEqual([row["import_mode"] for row in report["data_quality"]["imports"]], ["snapshot", "transactions"])

    def test_corporate_actions_reflected_in_statement_snapshot_and_future_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            account = "CA_ACC"
            snapshot_path = _write_generic_statement(
                tmp_path,
                "corporate_action_snapshot.csv",
                [
                    _generic_row(
                        account,
                        "position",
                        "2026-07-01",
                        symbol="TEST",
                        name="Test Co",
                        asset_class="equity",
                        quantity=4,
                        price=50,
                        market_value=200,
                        cost_basis=200,
                        exchange="NASDAQ",
                        issuer_id="test",
                        issuer_name="Test Co",
                        acquisition_date="2025-01-01",
                        lot_id="LOT-TEST-1",
                    ),
                    _generic_row(
                        account,
                        "corporate_action",
                        "2026-07-01",
                        action_id="SPLIT-OLD",
                        action_type="split",
                        symbol="TEST",
                        effective_date="2026-06-01",
                        ratio=2,
                    ),
                    _generic_row(
                        account,
                        "corporate_action",
                        "2026-07-01",
                        action_id="SPLIT-FUTURE",
                        action_type="split",
                        symbol="TEST",
                        effective_date="2026-08-01",
                        ratio=2,
                    ),
                ],
            )
            portfolio = new_portfolio("USD", "ca-reflected")
            merge_import(portfolio, parse_statement(snapshot_path, broker="generic", base_currency="USD"))
            actions = {row["action_id"]: row for row in portfolio["corporate_actions"]}
            self.assertTrue(actions["split_old"]["reflected_in_statement"])
            self.assertTrue(actions["split_old"]["reflected_in_snapshot"])
            self.assertTrue(actions["split_old"]["applied"])
            self.assertEqual(actions["split_old"]["source_import_mode"], "snapshot")
            self.assertEqual(actions["split_old"]["source_statement_date"], "2026-07-01")
            self.assertTrue(actions["split_old"]["source_batch_id"])
            self.assertFalse(actions["split_future"]["reflected_in_statement"])
            self.assertFalse(actions["split_future"]["applied"])

            as_of_july = compute_portfolio(portfolio, as_of=date(2026, 7, 15))
            self.assertAlmostEqual(as_of_july["positions"][0]["quantity"], 4.0)
            self.assertAlmostEqual(as_of_july["positions"][0]["market_price"], 50.0)
            self.assertEqual(as_of_july["applied_corporate_actions"], [])
            self.assertEqual(as_of_july["positions"][0].get("corporate_action_history", []), [])

            as_of_september = compute_portfolio(portfolio, as_of=date(2026, 9, 1))
            self.assertAlmostEqual(as_of_september["positions"][0]["quantity"], 8.0)
            self.assertAlmostEqual(as_of_september["positions"][0]["market_price"], 25.0)
            self.assertEqual([row["action_id"] for row in as_of_september["applied_corporate_actions"]], ["split_future"])
            self.assertEqual(len(as_of_september["positions"][0]["corporate_action_history"]), 1)

    def test_legacy_portfolio_broker_totals_latest_applicable_as_of(self):
        portfolio = new_portfolio("USD", "legacy-totals")
        portfolio["accounts"]["A1"] = {"account_id": "A1", "broker": "generic", "name": "A1", "base_currency": "USD"}
        portfolio["broker_totals"] = [
            {"account_id": "A1", "as_of": "2026-01-31", "currency": "USD", "total_net_assets": 1000.0},
            {"account_id": "A1", "as_of": "2026-02-28", "currency": "USD", "total_net_assets": 2000.0},
        ]
        portfolio["cash_positions"] = [
            {"cash_id": "a1_usd_old", "account_id": "A1", "currency": "USD", "settled_amount": 100.0, "unsettled_amount": 0.0, "reserved_amount": 0.0, "locked_amount": 0.0},
            {"cash_id": "a1_usd_new", "account_id": "A1", "currency": "USD", "settled_amount": 200.0, "unsettled_amount": 0.0, "reserved_amount": 0.0, "locked_amount": 0.0},
        ]
        feb = compute_portfolio(portfolio, as_of=date(2026, 2, 15))
        feb_rec = feb["broker_reconciliation"]["accounts"][0]
        self.assertAlmostEqual(feb_rec["broker_total_base"], 1000.0)
        self.assertAlmostEqual(feb["totals"]["settled_cash"], 200.0)
        mar = compute_portfolio(portfolio, as_of=date(2026, 3, 1))
        mar_rec = mar["broker_reconciliation"]["accounts"][0]
        self.assertAlmostEqual(mar_rec["broker_total_base"], 2000.0)
        self.assertEqual(len(mar["broker_reconciliation"]["accounts"]), 1)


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
            for index, args in enumerate(commands):
                # One real subprocess smoke for the ``python -m invest`` entry point.
                result = run_cli_subprocess(args) if index == 0 else _run_cli(args)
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


class AnalysisInjectionTests(unittest.TestCase):
    def test_analysis_matches_instrument_symbol_without_listing_or_issuer(self):
        from invest.portfolio.accounting import _match_analysis

        portfolio = {
            "listings": {},
            "issuers": {"nvda": {"tickers": ["NVDA"]}},
            "instruments": {"etoro_1137": {"instrument_id": "etoro_1137", "symbol": "NVDA", "issuer_id": None}},
        }
        lot = {"instrument_id": "etoro_1137", "listing_id": None, "issuer_id": None}
        analysis = {"NVDA": {"valuation_available": True}}
        self.assertIsNotNone(_match_analysis(portfolio, lot, analysis))

    def test_qualified_etoro_symbol_matches_base_ticker(self):
        from invest.portfolio.accounting import _match_analysis

        portfolio = {"listings": {}, "issuers": {}, "instruments": {"etoro_14263": {"symbol": "AVGO.EUR", "issuer_id": None}}}
        lot = {"instrument_id": "etoro_14263", "listing_id": None, "issuer_id": None}
        self.assertIsNotNone(_match_analysis(portfolio, lot, {"AVGO": {"valuation_available": True}}))
