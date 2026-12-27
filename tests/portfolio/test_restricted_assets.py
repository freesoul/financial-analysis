"""Tests for generic restricted/frozen asset declarations and the three NAVs."""

import unittest

from invest.portfolio.restricted_assets import (
    apply_restricted_assets,
    declare_restricted_asset,
    match_declaration,
    recovery_value,
)


class RestrictedAssetTests(unittest.TestCase):
    def _portfolio(self):
        return {
            "base_currency": "EUR",
            "instruments": {"n": {"instrument_id": "n", "symbol": "NVTKL.L", "isin": "US6698881090"}},
            "lots": [{"instrument_id": "n", "lot_id": "l1", "quantity": 1.0}],
        }

    def test_declaration_validates_status(self):
        portfolio = self._portfolio()
        with self.assertRaises(ValueError):
            declare_restricted_asset(portfolio, {"symbol": "X", "status": "bogus"})
        with self.assertRaises(ValueError):
            declare_restricted_asset(portfolio, {"status": "frozen"})

    def test_declaration_matches_by_isin_then_symbol(self):
        portfolio = self._portfolio()
        declare_restricted_asset(portfolio, {"isin": "US6698881090", "symbol": "NVTKL.L", "status": "inaccessible", "reason": "sanctions"})
        position = {"instrument_id": "n", "symbol": "NVTKL.L", "isin": "US6698881090"}
        self.assertEqual(match_declaration(position, portfolio)["status"], "inaccessible")
        # symbol-only match still works when isin is absent
        other = {"instrument_id": "z", "symbol": "NVTKL.L"}
        self.assertIsNotNone(match_declaration(other, portfolio))

    def test_recovery_never_fabricates_probability(self):
        declaration = {"recovery_scenarios": [{"name": "carrying_value", "recovery_multiplier": 1.0}, {"name": "zero_recovery", "recovery_multiplier": 0.0}]}
        self.assertEqual(recovery_value(100.0, declaration, "carrying_value"), 100.0)
        self.assertEqual(recovery_value(100.0, declaration, "zero_recovery"), 0.0)
        for scenario in declaration["recovery_scenarios"]:
            self.assertNotIn("probability", scenario)
        # Probabilities are accepted only when explicitly supplied by the declarant.
        portfolio = self._portfolio()
        entry = declare_restricted_asset(portfolio, {"symbol": "X", "status": "frozen", "recovery_scenarios": [{"name": "partial", "recovery_multiplier": 0.5, "probability": 0.3}]})
        self.assertAlmostEqual(entry["recovery_scenarios"][0]["probability"], 0.3)
        # A zero floor is added but carries no fabricated probability.
        floor = next(s for s in entry["recovery_scenarios"] if s["recovery_multiplier"] == 0.0)
        self.assertNotIn("probability", floor)

    def test_three_navs_exclude_restricted_from_investable(self):
        portfolio = self._portfolio()
        declare_restricted_asset(portfolio, {"isin": "US6698881090", "status": "inaccessible"})
        positions = [
            {"instrument_id": "n", "symbol": "NVTKL.L", "isin": "US6698881090", "market_value_base": 50.0},
            {"instrument_id": "m", "symbol": "LIQ", "market_value_base": 950.0},
        ]
        totals = {"total_net_assets": 1000.0}
        summary = apply_restricted_assets(portfolio, positions, totals)
        self.assertEqual(summary["accounting_nav"], 1000.0)
        self.assertEqual(summary["investable_nav"], 950.0)
        self.assertEqual(summary["conservative_recovery_adjusted_nav"], 950.0)
        self.assertEqual(summary["restricted_value_base"], 50.0)
        self.assertTrue(positions[0]["restricted_nontradable"])
