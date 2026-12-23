"""7.2 reliability: empirical covariance estimator tests (offline synthetic data)."""

import math
import random
import unittest

from invest.portfolio.empirical_covariance import (
    build_asset_class_returns,
    covariance_correlation_matrix,
    default_static_covariance,
    estimate_asset_class_covariance,
)


def _synthetic_returns(n_months=72, seed=3):
    rng = random.Random(seed)
    # Two correlated classes + one independent; monthly returns as {month: ret}.
    rets = {"equities": {}, "government_bonds": {}, "crypto": {}}
    for m in range(n_months):
        e = rng.gauss(0.006, 0.04)
        rets["equities"][f"2020-{m:02d}"] = e
        rets["government_bonds"][f"2020-{m:02d}"] = -0.2 * e + rng.gauss(0.002, 0.01)
        rets["crypto"][f"2020-{m:02d}"] = rng.gauss(0.01, 0.15)
    return rets


class EmpiricalCovarianceTests(unittest.TestCase):
    def test_empirical_estimate_is_psd_and_ordered(self):
        rets = _synthetic_returns()
        est = estimate_asset_class_covariance(rets, method="historical", min_observations=24)
        self.assertEqual(est["status"], "empirical")
        self.assertTrue(est["covariance_positive_semidefinite"])
        self.assertIn("equities", est["asset_ids"])
        # Equity vol should exceed govt-bond vol in this construction.
        vols = est["volatility_annual"]
        self.assertGreater(vols["equities"], vols["government_bonds"])

    def test_shrinkage_and_stress_and_forward_modes(self):
        rets = _synthetic_returns()
        for mode in ("shrinkage", "stress_regime", "forward_adjusted"):
            est = estimate_asset_class_covariance(rets, method=mode, min_observations=24)
            self.assertEqual(est["status"], "empirical", mode)
            self.assertTrue(est["covariance_positive_semidefinite"], mode)

    def test_insufficient_observations_falls_back(self):
        rets = _synthetic_returns(n_months=10)
        est = estimate_asset_class_covariance(rets, method="historical", min_observations=24)
        self.assertEqual(est["status"], "fallback_static")
        self.assertEqual(est["reason"], "insufficient_common_observations")

    def test_static_fallback_shape(self):
        fb = default_static_covariance()
        self.assertEqual(fb["status"], "fallback_static")
        self.assertEqual(len(fb["asset_ids"]), 8)

    def test_correlation_from_covariance_is_unit_diagonal(self):
        rets = _synthetic_returns()
        est = estimate_asset_class_covariance(rets, method="shrinkage", min_observations=24)
        corr = covariance_correlation_matrix(est["covariance"])
        for i in range(len(corr)):
            self.assertAlmostEqual(corr[i][i], 1.0, places=9)

    def test_build_returns_monthly(self):
        rows = [{"date": f"2026-{m:02d}-28", "close": 100.0 + m, "currency": "EUR"} for m in range(1, 13)]
        built = build_asset_class_returns({"equities": rows}, base_currency="EUR")
        rets = built["per_class_returns"]["equities"]
        self.assertEqual(len(rets), 11)  # 12 month-ends -> 11 returns


if __name__ == "__main__":
    unittest.main()
