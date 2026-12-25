"""Milestone 7.4 WP8 — covariance units, optimizer covariance plumbing and edge guards."""

from __future__ import annotations

import math
import statistics
import unittest
from datetime import date

from invest.portfolio.optimizer import build_investable_base, optimize_portfolio
from invest.portfolio.security_covariance import build_security_covariance


def _monthly_closes(values, start_year=2020):
    rows = []
    year, month = start_year, 1
    for value in values:
        rows.append({"date": f"{year:04d}-{month:02d}-28", "close": value})
        month += 1
        if month > 12:
            month = 1
            year += 1
    return rows


def _computed(values):
    rows = _monthly_closes(values)
    positions = [
        {
            "lot_id": "lot_A",
            "listing_id": "listing_A",
            "issuer_id": "A",
            "symbol": "A",
            "name": "A",
            "asset_class": "equity",
            "currency": "EUR",
            "nontradable": False,
            "external_asset": False,
            "quantity": 10.0,
            "market_price": values[-1],
            "market_value_base": 10.0 * values[-1],
            "market_value": 10.0 * values[-1],
            "price_date": rows[-1]["date"],
        }
    ]
    return {
        "portfolio_id": "T",
        "base_currency": "EUR",
        "as_of": rows[-1]["date"],
        "positions": positions,
        "cash_positions": [{"account_id": "A", "currency": "EUR", "available_base": 0.0, "settled_base": 0.0, "reserved_base": 0.0, "unsettled_base": 0.0}],
        "accounts": {"A": {"account_id": "A", "broker": "ibkr"}},
        "totals": {"total_net_assets": positions[0]["market_value_base"], "available_cash": 0.0},
        "restricted_assets": {"restricted_positions": []},
    }, {"prices": {"listing_A": rows}}


class RiskUnitTests(unittest.TestCase):
    def test_security_covariance_is_annualized_at_boundary(self):
        # Alternating +2% / -2% monthly closes -> periodic sample variance ~0.0004.
        values = [100.0]
        for i in range(40):
            values.append(values[-1] * (1.02 if i % 2 == 0 else 0.98))
        computed, market = _computed(values)
        # Add a second security so the pairwise covariance engine has a pair to estimate.
        second_values = [50.0 * (value / 100.0) for value in values]
        rows_b = _monthly_closes(second_values)
        market["prices"]["listing_B"] = rows_b
        computed["positions"].append(
            {
                "lot_id": "lot_B",
                "listing_id": "listing_B",
                "issuer_id": "B",
                "symbol": "B",
                "name": "B",
                "asset_class": "equity",
                "currency": "EUR",
                "nontradable": False,
                "external_asset": False,
                "quantity": 10.0,
                "market_price": second_values[-1],
                "market_value_base": 10.0 * second_values[-1],
                "market_value": 10.0 * second_values[-1],
                "price_date": rows_b[-1]["date"],
            }
        )
        computed["totals"]["total_net_assets"] += 10.0 * second_values[-1]
        result = build_security_covariance(computed, market, min_returns=12)
        self.assertTrue(result.get("annualized"))
        self.assertEqual(result.get("periods_per_year"), 12)
        closes = [v for v in values]
        monthly_returns = [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes))]
        periodic_var = statistics.variance(monthly_returns)
        index = {aid: i for i, aid in enumerate(result["asset_order"])}
        i = index["listing_A"]
        # Shrinkage preserves diagonal variances; covariance is periodic variance * 12.
        self.assertAlmostEqual(result["covariance"][i][i], periodic_var * 12.0, places=8)
        self.assertAlmostEqual(result["sample_covariance"][i][i], periodic_var * 12.0, places=8)
        self.assertGreater(result["covariance"][i][i], periodic_var * 6.0)

    def test_portfolio_volatility_uses_annualized_covariance(self):
        from invest.portfolio.counterfactuals import _portfolio_volatility

        order = ["issuer:A", "issuer:B"]
        matrix = [[0.04, 0.01], [0.01, 0.09]]
        covariance = {"asset_order": order, "covariance": matrix}
        weights = {"issuer:A": 0.5, "issuer:B": 0.5}
        expected = math.sqrt(sum(weights[a] * weights[b] * matrix[i][j] for i, a in enumerate(order) for j, b in enumerate(order)))
        self.assertAlmostEqual(_portfolio_volatility(weights, {}, covariance), expected, places=12)

    def test_optimizer_consumes_security_covariance_key_from_decision_engine(self):
        values_a = [100.0 * (1.02 ** i) for i in range(36)]
        values_b = [50.0 * (1.01 ** i) for i in range(36)]
        rows_a = _monthly_closes(values_a)
        rows_b = _monthly_closes(values_b)
        positions = []
        for symbol, rows, price in (("A", rows_a, values_a[-1]), ("B", rows_b, values_b[-1])):
            positions.append(
                {
                    "lot_id": symbol,
                    "listing_id": f"listing_{symbol}",
                    "issuer_id": symbol,
                    "issuer_name": symbol,
                    "symbol": symbol,
                    "name": symbol,
                    "asset_class": "equity",
                    "currency": "EUR",
                    "nontradable": False,
                    "external_asset": False,
                    "quantity": 10.0,
                    "market_price": price,
                    "market_value_base": 10.0 * price,
                    "market_value": 10.0 * price,
                    "price_date": rows[-1]["date"],
                }
            )
        computed = {
            "portfolio_id": "T",
            "base_currency": "EUR",
            "as_of": rows_a[-1]["date"],
            "positions": positions,
            "cash_positions": [{"account_id": "A", "currency": "EUR", "available_base": 0.0, "settled_base": 0.0, "reserved_base": 0.0, "unsettled_base": 0.0}],
            "accounts": {"A": {"account_id": "A", "broker": "ibkr"}},
            "totals": {"total_net_assets": sum(p["market_value_base"] for p in positions), "available_cash": 0.0},
            "restricted_assets": {"restricted_positions": []},
        }
        base = build_investable_base(computed, [{"issuer_id": "A", "ticker": "A"}, {"issuer_id": "B", "ticker": "B"}])
        order = base["investable_asset_ids"]
        n = len(order)
        # Distinct covariance values so the optimizer's reported volatility differs from the 15% placeholder.
        matrix = [[0.04 if i == j else 0.01 for j in range(n)] for i in range(n)]
        # Spread diag: 4%, 9%, 16%...
        for i in range(n):
            matrix[i][i] = 0.04 * (i + 1) ** 2
        result = optimize_portfolio(
            base,
            [],
            covariance={"asset_order": order, "covariance": matrix},
            baseline_return=0.05,
            methods=["current"],
        )
        current = result["methods"]["current"]
        notes = result.get("covariance_notes") or []
        self.assertFalse(any("placeholder" in str(note) for note in notes))
        weights = [current["weights"].get(a, 0.0) for a in order]
        expected_vol = math.sqrt(sum(weights[i] * weights[j] * matrix[i][j] for i in range(n) for j in range(n)))
        self.assertAlmostEqual(current["volatility"], expected_vol, places=8)
        # Exactly the annualized covariance, not the 0.15*sqrt(sum w^2) placeholder.
        placeholder = 0.15 * math.sqrt(sum(w * w for w in weights))
        self.assertNotAlmostEqual(current["volatility"], placeholder, places=4)

    def test_risk_budget_handles_zero_budget_without_crashing(self):
        from invest.portfolio.optimizer import _risk_budget_weights

        self.assertEqual(_risk_budget_weights(["a", "b"], [[0.04, 0.0], [0.0, 0.09]], budget=0.0, max_single=1.0), [0.0, 0.0])
        self.assertEqual(_risk_budget_weights([], [], budget=0.5, max_single=1.0), [])


if __name__ == "__main__":
    unittest.main()
