"""7.2B strategic allocation tests."""

import unittest

from invest.portfolio.allocation import _apply_bounds_and_normalise, strategic_allocation
from invest.portfolio.assumptions import build_capital_market_assumptions, build_investor_profile


def _cmas():
    return build_capital_market_assumptions()


# strategic_allocation runs the full candidate/selection pipeline (~0.5s/solve);
# cache the immutable default-CMA results per (profile, constraints) so tests
# sharing a profile do not re-solve it.
_SOLVE_CACHE: dict = {}


def _solve(profile, constraints=None):
    key = (tuple(sorted(profile.items())), tuple(sorted((constraints or {}).items())))
    if key not in _SOLVE_CACHE:
        _SOLVE_CACHE[key] = strategic_allocation(_cmas(), build_investor_profile(profile), constraints=constraints)
    return _SOLVE_CACHE[key]


class StrategicAllocationTests(unittest.TestCase):
    def test_methodologies_present_and_weights_sum_to_one(self):
        result = _solve({"risk_tolerance": 0.6})
        for name in ("reference", "equal_weight", "traditional", "min_variance", "risk_parity", "mean_variance", "robust", "scenario_constrained", "black_litterman"):
            self.assertIn(name, result["methodologies"])
            weights = result["methodologies"][name]["weights"]
            self.assertAlmostEqual(sum(weights.values()), 1.0, places=4)
        # The profile-scaled reference must not collapse onto the fixed traditional benchmark.
        ref = {k: round(v, 4) for k, v in result["methodologies"]["reference"]["weights"].items()}
        trad = {k: round(v, 4) for k, v in result["methodologies"]["traditional"]["weights"].items()}
        self.assertNotEqual(ref, trad)

    def test_capital_vs_risk_contribution_diverge(self):
        # Equal weight heavily under-weights risk of crypto; risk contribution should not be 1/N.
        result = _solve({"risk_tolerance": 0.6})
        w = result["methodologies"]["equal_weight"]
        self.assertEqual(w["top_risk_class"] if "top_risk_class" in w else max(w["risk_contribution"], key=w["risk_contribution"].get), "crypto")

    def test_no_leverage_long_only(self):
        result = _solve({"risk_tolerance": 0.8})
        for method in result["methodologies"].values():
            for weight in method["weights"].values():
                self.assertGreaterEqual(weight, -1e-9)

    def test_min_cash_and_crypto_cap_respected(self):
        constraints = {"min_cash": 0.10, "max_crypto": 0.05}
        result = _solve({"risk_tolerance": 0.7}, constraints)
        for method in result["methodologies"].values():
            self.assertGreaterEqual(method["weights"].get("cash", 0.0), 0.10 - 1e-6)
            self.assertLessEqual(method["weights"].get("crypto", 0.0), 0.05 + 1e-6)

    def test_infeasible_profile_reports_incompatibility(self):
        # A 2% drawdown budget with meaningful equities is infeasible for the reference mix.
        result = _solve({"risk_tolerance": 0.9, "max_acceptable_drawdown": 0.02})
        self.assertIsNotNone(result["incompatibility"])

    def test_bounds_normaliser(self):
        w = _apply_bounds_and_normalise([0.9, 0.3, -0.2, 0.0, 0.0, 0.0, 0.5, 0.0], {"max_single_class": 0.6, "min_cash": 0.05})
        self.assertAlmostEqual(sum(w), 1.0, places=6)
        self.assertLessEqual(max(w), 0.6 + 1e-6)


if __name__ == "__main__":
    unittest.main()


class CovarianceOverrideTests(unittest.TestCase):
    def test_empirical_override_used_and_hybrid_psd(self):
        from invest.portfolio.allocation import _build_covariance
        from invest.portfolio.assumptions import ASSET_VOLATILITY

        # 7 of 8 classes empirically estimated (cash synthetic) -> hybrid must be PSD and used.
        emp_ids = ["equities", "government_bonds", "corporate_bonds", "gold", "commodities", "crypto", "real_estate"]
        n = len(emp_ids)
        diag = [0.04, 0.006, 0.004, 0.03, 0.09, 0.28, 0.02]
        emp_cov = [[diag[i] if i == j else 0.0 for j in range(n)] for i in range(n)]
        override = {"status": "empirical", "method": "shrinkage", "asset_ids": emp_ids, "covariance": emp_cov, "n_obs": 42, "estimation_confidence": "medium"}
        _cov, meta = _build_covariance(ASSET_VOLATILITY, override)
        self.assertIn(meta["source"], {"empirical_hybrid", "empirical"})
        self.assertEqual(meta["coverage_fraction"], 0.875)
        self.assertTrue(meta["psd"])

    def test_insufficient_coverage_falls_back(self):
        from invest.portfolio.allocation import _build_covariance
        from invest.portfolio.assumptions import ASSET_VOLATILITY

        override = {"status": "empirical", "asset_ids": ["equities"], "covariance": [[0.04]]}
        _, meta = _build_covariance(ASSET_VOLATILITY, override)
        self.assertEqual(meta["source"], "static_fallback")
        # No override at all is likewise the static fallback.
        _, meta_none = _build_covariance(ASSET_VOLATILITY, None)
        self.assertEqual(meta_none["source"], "static_fallback")
