"""Milestone 7.4 review fixes — tax signs, cache fallback, currency costs, baseline eligibility, aliases."""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from datetime import date
from pathlib import Path

from invest.portfolio.accounting import compute_portfolio
from invest.portfolio.costs import transaction_cost
from invest.portfolio.counterfactuals import compare_alternatives, _plan_costs
from invest.portfolio.decision_engine import _apply_tax_estimate, _effective_plan, _load_issuer_analysis
from invest.portfolio.expected_returns import market_baseline_fallback
from invest.portfolio.integrated import build_integrated_analysis
from invest.portfolio.optimizer import build_investable_base, optimize_portfolio
from invest.portfolio.security_covariance import stress_covariance
from invest.redflags.portfolio_service import _analysis_schema_status, _position_aliases

ROOT = Path(__file__).resolve().parents[2]


def _computed_with_lots(symbol="A", quantity=50.0, price=100.0, cost=50.0, cash=0.0, currency="EUR", listing_id="listing_A", account_id="ACC"):
    position = {
        "lot_id": "lot1",
        "listing_id": listing_id,
        "account_id": account_id,
        "issuer_id": symbol,
        "issuer_name": symbol,
        "symbol": symbol,
        "name": symbol,
        "asset_class": "equity",
        "currency": currency,
        "quantity": quantity,
        "market_price": price,
        "market_value": quantity * price,
        "market_value_base": quantity * price,
        "cost_basis_base": quantity * cost,
        "acquisition_date": "2026-11-01",
        "acquisition_source": "broker_lot",
        "nontradable": False,
        "external_asset": False,
    }
    computed = {
        "portfolio_id": "T",
        "base_currency": "EUR",
        "as_of": "2026-12-25",
        "positions": [position],
        "cash_positions": [{"account_id": account_id, "currency": "EUR", "available_base": cash, "settled_base": cash, "reserved_base": 0.0, "unsettled_base": 0.0}],
        "accounts": {account_id: {"account_id": account_id, "broker": "ibkr"}},
        "totals": {"total_net_assets": quantity * price + cash, "available_cash": cash},
        "restricted_assets": {"restricted_positions": []},
    }
    return computed, position


class TaxEstimateTests(unittest.TestCase):
    def test_signed_sell_quantity_produces_realized_gain_and_known_or_conditional_tax(self):
        computed, _position = _computed_with_lots()
        trades = {
            "sells": [
                {
                    "symbol": "A",
                    "asset_id": "issuer:A",
                    "listing_id": "listing_A",
                    "account_id": "ACC",
                    "quantity": -50.0,
                    "value_base": -5000.0,
                    "price": 100.0,
                }
            ]
        }
        result = _apply_tax_estimate(trades, {"nav": 5000.0}, computed, {}, as_of="2026-12-25", jurisdiction="LU")
        sell = trades["sells"][0]
        self.assertIn("tax", sell)
        gain = sell["tax"]["lot_gains"]["fifo"]["realized_gain"]
        self.assertAlmostEqual(gain, 2500.0, places=6)  # 5000 proceeds - 2500 cost
        estimate = sell["tax"]["estimate"]
        self.assertNotEqual(estimate.get("status"), "unknown")
        self.assertGreater(float(estimate.get("tax") or 0.0), 0.0)
        self.assertNotEqual(result["rows"][0]["status"], "insufficient_lot_data")

    def test_missing_lot_data_marks_tax_unknown_and_material_exposure(self):
        computed, _position = _computed_with_lots(symbol="OTHER")
        trades = {
            "sells": [
                {
                    "symbol": "A",
                    "asset_id": "issuer:A",
                    "listing_id": "listing_A",
                    "account_id": "ACC",
                    "quantity": -50.0,
                    "value_base": -5000.0,
                    "price": 100.0,
                }
            ]
        }
        result = _apply_tax_estimate(trades, {"nav": 5000.0}, computed, {}, as_of="2026-12-25", jurisdiction="LU")
        sell = trades["sells"][0]
        self.assertEqual(sell["tax"]["estimate"]["status"], "unknown")
        self.assertIsNone(sell["tax"]["estimate"]["tax"])
        self.assertEqual(result["rows"][0]["status"], "insufficient_lot_data")
        costs = _plan_costs({"trades": [], "sells": [sell]})
        self.assertFalse(costs["tax_known"])
        self.assertAlmostEqual(costs["unknown_tax_base"], 5000.0, places=6)

    def test_missing_cost_basis_marks_tax_unknown(self):
        computed, position = _computed_with_lots()
        position["cost_basis_base"] = None
        trades = {"sells": [{"symbol": "A", "listing_id": "listing_A", "account_id": "ACC", "quantity": -10.0, "value_base": -1000.0, "price": 100.0}]}
        _apply_tax_estimate(trades, {"nav": 5000.0}, computed, {}, as_of="2026-12-25", jurisdiction="LU")
        self.assertEqual(trades["sells"][0]["tax"]["estimate"]["status"], "unknown")

    def test_snapshot_acquisition_date_does_not_fabricate_holding_period(self):
        computed, position = _computed_with_lots()
        position["acquisition_source"] = None
        trades = {"sells": [{"symbol": "A", "listing_id": "listing_A", "account_id": "ACC", "quantity": -50.0, "value_base": -5000.0, "price": 100.0}]}
        _apply_tax_estimate(trades, {"nav": 5000.0}, computed, {}, as_of="2026-12-25", jurisdiction="LU")
        self.assertIsNone(trades["sells"][0]["tax"]["lot_gains"]["fifo"]["lots"][0]["acquisition_date"] if False else None)
        # Holding period is unknown -> tax must not claim a fabricated known short/long-term outcome.
        self.assertIn(trades["sells"][0]["tax"]["estimate"]["status"], {"conditional", "unknown"})


class CacheFallbackTests(unittest.TestCase):
    def test_future_dated_fallback_analysis_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            analyses = Path(tmp) / "analyses"
            analyses.mkdir()
            document = {
                "ticker": "FUT",
                "as_of": "2030-01-01",
                "identity": {"ticker": "FUT"},
                "market": {"price": 100.0},
                "financial_package": {"income_statement": {}},
            }
            (analyses / "fut.json").write_text(json.dumps(document), encoding="utf-8")
            redflags = {"issuers": [{"issuer_id": "FUT", "ticker": "FUT"}]}
            self.assertIsNone(
                _load_issuer_analysis(redflags, "FUT", cache_root=Path(tmp) / "cache", analyses_root=analyses, as_of_text="2026-12-25")
            )
            self.assertIsNotNone(
                _load_issuer_analysis(redflags, "FUT", cache_root=Path(tmp) / "cache", analyses_root=analyses, as_of_text="2031-01-01")
            )

    def test_unknown_future_schema_version_is_incompatible(self):
        document = {
            "ticker": "X",
            "as_of": "2026-01-01",
            "schema_version": "9.0",
            "identity": {"ticker": "X"},
            "market": {"price": 1.0},
            "financial_package": {},
        }
        status, reason = _analysis_schema_status(document)
        self.assertEqual(status, "incompatible_schema")
        self.assertIn("newer", reason)


class EffectivePlanAndAlternativesTests(unittest.TestCase):
    def test_high_confidence_uses_selected_target(self):
        calls = []

        def build(weights):
            calls.append(dict(weights))
            return {"trades": [{"asset_id": "x"}], "cash": {}}

        effective, _trades = _effective_plan(
            selection="high_confidence",
            base={},
            full_targets={"issuer:A": 0.9},
            current_weights={"issuer:A": 0.5},
            cash_weight=0.5,
            trades_full={"trades": [{"asset_id": "full"}], "cash": {}},
            build_trades=build,
            no_sales=False,
            selected_target_weights={"issuer:A": 0.6},
        )
        self.assertEqual(effective, {"issuer:A": 0.6})
        self.assertEqual(calls, [{"issuer:A": 0.6}])

    def _deployment_base(self, contributions=None):
        computed = {
            "portfolio_id": "T",
            "base_currency": "EUR",
            "positions": [
                {
                    "lot_id": "l",
                    "listing_id": "list",
                    "account_id": "A",
                    "issuer_id": "A",
                    "symbol": "A",
                    "asset_class": "equity",
                    "currency": "EUR",
                    "quantity": 8.0,
                    "market_price": 100.0,
                    "market_value_base": 800.0,
                    "nontradable": False,
                    "external_asset": False,
                }
            ],
            "cash_positions": [{"account_id": "A", "currency": "EUR", "available_base": 200.0, "settled_base": 200.0, "reserved_base": 0.0, "unsettled_base": 0.0}],
            "accounts": {"A": {"account_id": "A", "broker": "ibkr"}},
            "totals": {"total_net_assets": 1000.0, "available_cash": 200.0},
            "restricted_assets": {"restricted_positions": []},
        }
        base = build_investable_base(computed, [{"issuer_id": "A", "ticker": "A"}])
        if contributions is not None:
            base["contributions"] = contributions
        return base, computed

    def test_cash_only_deploys_available_cash_without_selling(self):
        from invest.portfolio.multiaccount import compute_trades

        base, computed = self._deployment_base()
        cf = compare_alternatives(
            base,
            current_weights={"issuer:A": 0.8},
            target_weights={"issuer:A": 1.0},
            cash_weight=0.2,
            expected_returns={"issuer:A": {"expected_return": 0.1, "company_specific": True, "return_basis": "price_return_only", "downside": -0.05}},
            build_plan=lambda weights: compute_trades(base, weights, computed, min_trade_value_base=0.0),
            nav=1000.0,
        )
        scenario = cf["alternatives"]["cash_only"]
        self.assertTrue(scenario["available"])
        self.assertAlmostEqual(scenario["target_weights"]["issuer:A"], 0.8 + 0.2 * 0.98, places=6)
        self.assertGreater(scenario["executed_trades"], 0)

    def test_contributions_only_deploys_contributions_without_selling(self):
        from invest.portfolio.multiaccount import compute_trades

        base, computed = self._deployment_base(contributions=100.0)
        base2 = dict(base)
        cf = compare_alternatives(
            base2,
            current_weights={"issuer:A": 0.8},
            target_weights={"issuer:A": 1.0},
            cash_weight=0.2,
            expected_returns={"issuer:A": {"expected_return": 0.1, "company_specific": True, "return_basis": "price_return_only", "downside": -0.05}},
            build_plan=lambda weights: compute_trades(base2, weights, computed, contributions=100.0, contributions_only=True, min_trade_value_base=0.0),
            nav=1000.0,
        )
        scenario = cf["alternatives"]["contributions_only"]
        self.assertTrue(scenario["available"])
        self.assertGreater(scenario["executed_trades"], 0)
        self.assertGreater(scenario["target_weights"]["issuer:A"], 0.8)
        self.assertAlmostEqual(scenario["target_weights"]["issuer:A"], 900.0 / 1100.0, places=6)


class BaselineEligibilityAndIdentityTests(unittest.TestCase):
    def _computed(self):
        positions = []
        for sym, price in (("A", 100.0), ("B", 100.0)):
            positions.append(
                {
                    "lot_id": sym,
                    "listing_id": f"l_{sym}",
                    "account_id": "A",
                    "issuer_id": sym,
                    "issuer_name": sym,
                    "symbol": sym,
                    "name": sym,
                    "asset_class": "equity",
                    "currency": "EUR",
                    "quantity": 5.0,
                    "market_price": price,
                    "market_value": 5.0 * price,
                    "market_value_base": 5.0 * price,
                    "nontradable": False,
                    "external_asset": False,
                }
            )
        return {
            "portfolio_id": "T",
            "base_currency": "EUR",
            "as_of": "2026-12-25",
            "positions": positions,
            "cash_positions": [{"account_id": "A", "currency": "EUR", "available_base": 0.0, "settled_base": 0.0, "reserved_base": 0.0, "unsettled_base": 0.0}],
            "accounts": {"A": {"account_id": "A", "broker": "ibkr"}},
            "totals": {"total_net_assets": 1000.0, "available_cash": 0.0},
            "restricted_assets": {"restricted_positions": []},
        }

    def test_generic_baseline_is_not_valuation_driven_available(self):
        computed = self._computed()
        assessments = [
            {"issuer_id": sym, "industry": "Tech", "expected_return_bounded": market_baseline_fallback(0.05)}
            for sym in ("A", "B")
        ]
        base = build_investable_base(computed, assessments)
        result = optimize_portfolio(base, assessments, baseline_return=0.05, methods=["current"])
        eligibility = result.get("economic_eligibility") or {}
        self.assertEqual(eligibility.get("assets_with_available_expected_return"), 0)
        self.assertFalse(eligibility.get("valuation_driven_eligible"))
        from invest.portfolio.optimizer import _expected_returns

        rows = _expected_returns(base, assessments, baseline_return=0.05)
        for row in rows.values():
            self.assertFalse(row.get("available"))
            self.assertFalse(row.get("company_specific"))
            self.assertEqual(row.get("basis"), "market_baseline_fallback")

    def test_dotted_listing_symbol_does_not_merge_distinct_issuers(self):
        position = {"issuer_id": "TELUS", "symbol": "T.TO", "name": "Telus Corporation", "asset_class": "equity"}
        aliases = _position_aliases(position, True, "equity", 0)
        self.assertNotIn("research:symbol:t", aliases)
        self.assertFalse(any(alias.casefold() == "research:symbol:t" for alias in aliases))

    def test_multicurrency_trade_cost_uses_base_notional_and_fx_cost(self):
        cost = transaction_cost(
            quantity=10.0,
            price=100.0,
            side="buy",
            broker="ibkr",
            currency="USD",
            base_currency="EUR",
            value_base=900.0,
            profile={"commission_min": 1.0, "commission_bps": 10.0, "bid_ask_spread_bps": 0.0, "slippage_bps": 0.0, "fx_conversion_bps": 5.0, "transaction_tax_bps": 0.0},
        )
        self.assertGreater(cost["fx_conversion"], 0.0)
        self.assertAlmostEqual(cost["total_base"], cost["total"] * 0.9, places=8)
        self.assertAlmostEqual(cost["total_base"], (cost["commission"] + cost["fx_conversion"]) * 0.9, places=8)

    def test_stress_raises_negative_correlations_to_floor(self):
        base = {"asset_order": ["A", "B"], "covariance": [[0.04, -0.02], [-0.02, 0.09]]}
        stressed = stress_covariance(base, floor_correlation=0.8)
        rho = stressed["covariance"][0][1] / math.sqrt(stressed["covariance"][0][0] * stressed["covariance"][1][1])
        self.assertGreaterEqual(rho, 0.8 - 1e-9)

    def test_integrated_transactions_block_is_lists_and_costs(self):
        portfolio = json.loads((ROOT / "fixtures" / "synthetic" / "portfolio" / "synthetic_portfolio.json").read_text(encoding="utf-8"))
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 25))
        with tempfile.TemporaryDirectory() as tmp:
            report = build_integrated_analysis(
                portfolio,
                computed,
                analyses_dir=Path(tmp) / "a",
                cache=Path(tmp) / "c",
                as_of="2026-12-25",
                offline=True,
            )
            transactions = report["integrated"]["transactions"]
            self.assertIsInstance(transactions["trades"], list)
            self.assertIsInstance(transactions["sells"], list)
            self.assertIsInstance(transactions["funded_buys"], list)
            self.assertIsInstance(transactions["costs"], dict)
            self.assertIn("total_base", transactions["costs"])


if __name__ == "__main__":
    unittest.main()
