"""7.2 reliability: canonical asset-class mapping regression tests."""

import unittest

from invest.portfolio.allocation_mapping import (
    _detailed_from,
    classify_positions_for_allocation,
    optimisable_weights,
)


class MappingRegressionTests(unittest.TestCase):
    def test_om3g_is_corporate_bond_not_equity(self):
        # Broker tags OM3G as equity; curated classification/risk class must win.
        detailed = _detailed_from({"asset_class": "corporate_bond"}, "corporate_bond", "OM3G", "equity")
        self.assertEqual(detailed, "corporate_bond")

    def test_xeon_is_cash_like(self):
        self.assertEqual(_detailed_from({"asset_class": "overnight_rate_etf"}, "cash", "XEON", "equity"), "overnight_rate")
        self.assertEqual(_detailed_from({}, "cash", "Xtrackers Overnight", "equity"), "money_market")

    def test_physical_and_listed_gold(self):
        self.assertEqual(_detailed_from({"asset_class": "listed_precious_metal"}, "listed_precious_metal", "WGLD"), "listed_precious_metal")
        self.assertEqual(_detailed_from({}, "listed_precious_metal", "Physical Gold ETC"), "listed_precious_metal")

    def test_unrecognised_is_unknown_not_equity(self):
        # No classification, no risk-class evidence, no canonical class -> unknown, never equity.
        self.assertEqual(_detailed_from({}, "other", "ZZZZ", None), "unknown")

    def test_broker_equity_canonical_is_used_only_as_last_resort(self):
        self.assertEqual(_detailed_from({}, "other", "MSF", "equity"), "ordinary_equity")

    def test_short_duration_detected(self):
        self.assertEqual(_detailed_from({"asset_class": "government_bond"}, "government_bond", "iShares Treasury 0-1yr"), "short_duration_bond")

    def test_unresolved_and_restricted_not_redistributed(self):
        computed = {
            "positions": [
                {"instrument_id": "eq", "symbol": "AAA", "asset_class": "equity", "market_value_base": 600.0},
                {"instrument_id": "unk", "symbol": "ZZZZ", "asset_class": "other", "market_value_base": 100.0},
                {"instrument_id": "res", "symbol": "RESTRICTED", "asset_class": "equity", "market_value_base": 50.0},
            ],
            "totals": {"total_cash": 0.0},
            "restricted_assets": {"restricted_positions": [{"instrument_id": "res"}]},
        }
        portfolio = {"instruments": {"eq": {"symbol": "AAA", "classification": {"asset_class": "equity"}}}}
        result = classify_positions_for_allocation(computed, portfolio)
        self.assertAlmostEqual(result["coarse_weights"]["equities"], 0.8, places=4)  # 600/800 (resolved only)
        self.assertGreater(result["unresolved_weight"], 0.0)  # unknown + restricted disclosed
        self.assertAlmostEqual(result["restricted_weight"], 50.0 / 750.0, places=4)
        opt = optimisable_weights(result)
        self.assertAlmostEqual(sum(opt.values()), 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
