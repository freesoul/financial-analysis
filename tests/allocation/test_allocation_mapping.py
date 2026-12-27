"""7.2 reliability: canonical asset-class mapping regression tests."""

import unittest

from invest.portfolio.allocation_mapping import (
    _detailed_from,
    classify_positions_for_allocation,
    optimisable_weights,
)


class MappingRegressionTests(unittest.TestCase):
    def test_canonical_mapping_regressions(self):
        # (instrument payload, risk class, name, broker canonical) -> detailed class.
        # Curated classification/risk class must win over broker tags (OM3G, XEON);
        # unrecognised instruments are unknown, never equity; broker equity is a last resort.
        cases = [
            (({"asset_class": "corporate_bond"}, "corporate_bond", "OM3G", "equity"), "corporate_bond"),
            (({"asset_class": "overnight_rate_etf"}, "cash", "XEON", "equity"), "overnight_rate"),
            (({}, "cash", "Xtrackers Overnight", "equity"), "money_market"),
            (({"asset_class": "listed_precious_metal"}, "listed_precious_metal", "WGLD"), "listed_precious_metal"),
            (({}, "listed_precious_metal", "Physical Gold ETC"), "listed_precious_metal"),
            (({}, "other", "ZZZZ", None), "unknown"),
            (({}, "other", "MSF", "equity"), "ordinary_equity"),
            (({"asset_class": "government_bond"}, "government_bond", "iShares Treasury 0-1yr"), "short_duration_bond"),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                self.assertEqual(_detailed_from(*args), expected)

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
