"""7.2A investor profile and capital market assumption tests."""

import unittest

from invest.portfolio.assumptions import (
    ASSET_CLASSES,
    build_capital_market_assumptions,
    build_investor_profile,
    cma_annual_returns,
    validate_profile,
)


class InvestorProfileTests(unittest.TestCase):
    def test_presets_span_preservation_to_aggressive(self):
        prev = build_investor_profile(preset="capital_preservation")
        agg = build_investor_profile(preset="aggressive_growth")
        self.assertLess(prev["max_acceptable_drawdown"], agg["max_acceptable_drawdown"])
        self.assertGreater(agg["risk_tolerance"], prev["risk_tolerance"])
        self.assertFalse(prev["leverage_allowed"])

    def test_invalid_fraction_rejected(self):
        with self.assertRaises(ValueError):
            validate_profile({"risk_tolerance": 1.5})

    def test_manager_hard_cap_enforced(self):
        with self.assertRaises(ValueError):
            validate_profile({"max_leverage": 0.5})

    def test_overrides_applied(self):
        profile = build_investor_profile({"max_acceptable_drawdown": 0.25, "name": "custom"})
        self.assertEqual(profile["max_acceptable_drawdown"], 0.25)
        self.assertEqual(profile["name"], "custom")


class CapitalMarketAssumptionTests(unittest.TestCase):
    def test_all_asset_classes_and_horizons_present(self):
        cmas = build_capital_market_assumptions()
        for asset in ASSET_CLASSES:
            self.assertIn(asset, cmas["assumptions"])
            for horizon in (1, 3, 5, 10):
                block = cmas["assumptions"][asset]["horizons"][horizon]
                for key in ("nominal_annual_central", "nominal_annual_downside", "nominal_annual_upside", "real_annual_central", "confidence"):
                    self.assertIn(key, block)

    def test_downside_le_central_le_upside(self):
        cmas = build_capital_market_assumptions()
        for _asset, data in cmas["assumptions"].items():
            for block in data["horizons"].values():
                self.assertLessEqual(block["nominal_annual_downside"], block["nominal_annual_central"])
                self.assertLessEqual(block["nominal_annual_central"], block["nominal_annual_upside"])

    def test_anchors_override_and_cash_tracks_policy(self):
        cmas = build_capital_market_assumptions({"policy_rate": 0.03, "inflation": 0.025})
        self.assertAlmostEqual(cma_annual_returns(cmas)["cash"], 0.03)
        self.assertAlmostEqual(cmas["inflation_assumption"], 0.025)

    def test_crypto_is_low_confidence(self):
        cmas = build_capital_market_assumptions()
        self.assertEqual(cmas["assumptions"]["crypto"]["horizons"][5]["confidence"], "low")

    def test_horizon_selector_variants(self):
        cmas = build_capital_market_assumptions()
        central = cma_annual_returns(cmas, "central_5y")
        downside = cma_annual_returns(cmas, "downside_5y")
        self.assertTrue(all(downside[a] <= central[a] for a in central))


if __name__ == "__main__":
    unittest.main()
