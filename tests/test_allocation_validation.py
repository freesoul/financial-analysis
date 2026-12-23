"""7.2 audit 4: independent numerical validation of the allocation methods.

These tests check the optimizers against hand-solvable examples and known properties
rather than trusting the implementation.
"""

import unittest

from invest.portfolio.allocation import (
    ASSET_ORDER,
    _reference_mix,
    _risk_contributions,
    _traditional_mix,
    black_litterman,
    covariance_matrix,
    min_variance,
    risk_parity,
)

LOOSE = {"long_only": True, "min_cash": 0.0, "max_single_class": 1.0, "max_equities": 1.0, "max_illiquid": 1.0}


def _diag_cov(vols: dict[str, float]) -> list[list[float]]:
    n = len(ASSET_ORDER)
    idx = {a: i for i, a in enumerate(ASSET_ORDER)}
    cov = [[0.0] * n for _ in range(n)]
    for a, v in vols.items():
        cov[idx[a]][idx[a]] = v**2
    return cov


class MinVarianceValidation(unittest.TestCase):
    def test_single_low_variance_asset_gets_all_weight_when_unconstrained(self):
        # Cash is by far the lowest-variance asset -> unconstrained min-variance holds cash.
        # All assets need a realistic (nonzero) variance for a well-posed problem.
        vols = {a: 0.15 for a in ASSET_ORDER}
        vols.update({"government_bonds": 0.06, "cash": 0.001})
        cov = _diag_cov(vols)
        w = min_variance(LOOSE, cov)
        idx = ASSET_ORDER.index("cash")
        self.assertGreater(w[idx], 0.85)  # cash dominates the minimum-variance solution

    def test_weights_sum_to_one_and_long_only(self):
        cov = covariance_matrix({a: 0.1 for a in ASSET_ORDER})
        w = min_variance(LOOSE, cov)
        self.assertAlmostEqual(sum(w), 1.0, places=5)
        self.assertTrue(all(x >= -1e-9 for x in w))


class RiskParityValidation(unittest.TestCase):
    def test_two_asset_equal_vol_gives_equal_weight(self):
        # With only equities and government_bonds uncorrelated, equal vol -> equal risk -> equal weight.
        n = len(ASSET_ORDER)
        cov = [[0.0] * n for _ in range(n)]
        ei, gi = ASSET_ORDER.index("equities"), ASSET_ORDER.index("government_bonds")
        cov[ei][ei] = cov[gi][gi] = 0.04
        cons = {"long_only": True, "min_cash": 0.0, "max_single_class": 1.0, "max_equities": 1.0, "max_illiquid": 1.0}
        # Force other classes to zero variance so they get ~0 risk/weight.
        w = risk_parity(cons, cov, iters=800)
        self.assertAlmostEqual(w[ei], w[gi], places=1)  # equal risk contribution

    def test_risk_contributions_are_roughly_equal(self):
        cov = covariance_matrix({"equities": 0.16, "government_bonds": 0.06, "cash": 0.005, "gold": 0.16})
        cons = dict(LOOSE)
        w = risk_parity(cons, cov, iters=1000)
        contrib = [c for c in _risk_contributions(w, cov) if c > 1e-6]
        if contrib:
            self.assertLess(max(contrib) / min(contrib), 3.0)  # reasonably equalized


class BlackLittermanValidation(unittest.TestCase):
    def test_no_views_returns_prior(self):
        n = len(ASSET_ORDER)
        cov = covariance_matrix({a: 0.1 for a in ASSET_ORDER})
        prior = [0.05] * n
        bl = black_litterman(prior, cov, [])
        self.assertEqual(bl["posterior_returns"], prior)
        self.assertEqual(bl["n_views"], 0)

    def test_view_moves_viewed_asset_and_propagates(self):
        n = len(ASSET_ORDER)
        cov = covariance_matrix({a: 0.1 for a in ASSET_ORDER})
        prior = [0.03] * n
        eq = ASSET_ORDER.index("equities")
        # A high-confidence view equities = 0.08 should raise the equity posterior above prior
        # and, because equities correlate with real_estate, also nudge real_estate up.
        bl = black_litterman(prior, cov, [{"asset": "equities", "return": 0.08, "confidence": 0.9}])
        self.assertGreater(bl["posterior_returns"][eq], 0.03)
        re_i = ASSET_ORDER.index("real_estate")
        # Correlated asset moves in the same direction (propagation through covariance).
        self.assertGreater(bl["posterior_returns"][re_i], 0.03)

    def test_unknown_view_asset_ignored(self):
        n = len(ASSET_ORDER)
        cov = covariance_matrix({a: 0.1 for a in ASSET_ORDER})
        prior = [0.03] * n
        bl = black_litterman(prior, cov, [{"asset": "not_an_asset", "return": 0.5}])
        self.assertEqual(bl["n_views"], 0)


class BenchmarkDifferentiation(unittest.TestCase):
    def test_reference_and_traditional_are_distinct(self):
        ref = _reference_mix({"risk_tolerance": 0.65, "max_acceptable_drawdown": 0.35, "min_cash_fraction": 0.05})
        trad = _traditional_mix()
        self.assertNotEqual([round(x, 4) for x in ref], [round(x, 4) for x in trad])
        # Traditional is a fixed 60/40: equities 0.60.
        self.assertAlmostEqual(trad[ASSET_ORDER.index("equities")], 0.60, places=6)
        self.assertAlmostEqual(trad[ASSET_ORDER.index("government_bonds")], 0.30, places=6)


if __name__ == "__main__":
    unittest.main()
