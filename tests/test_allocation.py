"""7.2B strategic allocation tests."""

import unittest

from invest.portfolio.allocation import _apply_bounds_and_normalise, strategic_allocation
from invest.portfolio.assumptions import build_capital_market_assumptions, build_investor_profile


def _cmas():
    return build_capital_market_assumptions()


class StrategicAllocationTests(unittest.TestCase):
    def test_methodologies_present_and_weights_sum_to_one(self):
        result = strategic_allocation(_cmas(), build_investor_profile({"risk_tolerance": 0.6}))
        for name in ("reference", "equal_weight", "traditional", "min_variance", "risk_parity", "mean_variance", "robust", "scenario_constrained", "black_litterman"):
            self.assertIn(name, result["methodologies"])
            weights = result["methodologies"][name]["weights"]
            self.assertAlmostEqual(sum(weights.values()), 1.0, places=4)

    def test_capital_vs_risk_contribution_diverge(self):
        # Equal weight heavily under-weights risk of crypto; risk contribution should not be 1/N.
        result = strategic_allocation(_cmas(), build_investor_profile({"risk_tolerance": 0.6}))
        w = result["methodologies"]["equal_weight"]
        self.assertEqual(w["top_risk_class"] if "top_risk_class" in w else max(w["risk_contribution"], key=w["risk_contribution"].get), "crypto")

    def test_no_leverage_long_only(self):
        result = strategic_allocation(_cmas(), build_investor_profile({"risk_tolerance": 0.8}))
        for method in result["methodologies"].values():
            for weight in method["weights"].values():
                self.assertGreaterEqual(weight, -1e-9)

    def test_min_cash_and_crypto_cap_respected(self):
        constraints = {"min_cash": 0.10, "max_crypto": 0.05}
        result = strategic_allocation(_cmas(), build_investor_profile({"risk_tolerance": 0.7}), constraints=constraints)
        for method in result["methodologies"].values():
            self.assertGreaterEqual(method["weights"].get("cash", 0.0), 0.10 - 1e-6)
            self.assertLessEqual(method["weights"].get("crypto", 0.0), 0.05 + 1e-6)

    def test_infeasible_profile_reports_incompatibility(self):
        # A 2% drawdown budget with meaningful equities is infeasible for the reference mix.
        result = strategic_allocation(_cmas(), build_investor_profile({"risk_tolerance": 0.9, "max_acceptable_drawdown": 0.02}))
        self.assertIsNotNone(result["incompatibility"])

    def test_bounds_normaliser(self):
        w = _apply_bounds_and_normalise([0.9, 0.3, -0.2, 0.0, 0.0, 0.0, 0.5, 0.0], {"max_single_class": 0.6, "min_cash": 0.05})
        self.assertAlmostEqual(sum(w), 1.0, places=6)
        self.assertLessEqual(max(w), 0.6 + 1e-6)


if __name__ == "__main__":
    unittest.main()
