"""7.2 correction: quantitative regressions for drawdown exceedance, covariance consistency,
infeasible-mandate refusal and common-random-numbers simulation.

These pin the fixes made in the final 7.2 quantitative correction so the previously observed
defects (interpolated exceedance frequency, static covariance reconstructed downstream,
'least_bad_all_disqualified' recommendations, covariance-inconsistent simulations) cannot
silently return.
"""

import random
import unittest

from invest.portfolio.allocation_sim import (
    _standard_normals,
    covariance_model,
    covariance_model_from_override,
    monte_carlo_wealth,
    simulate_paths,
)
from invest.portfolio.constraints import assess_drawdown
from invest.portfolio.selection import evaluate_candidates

ASSET_ORDER = ("equities", "government_bonds", "corporate_bonds", "cash", "gold", "commodities", "crypto", "real_estate")


def _vols():
    return {"equities": 0.16, "government_bonds": 0.06, "corporate_bonds": 0.07, "cash": 0.005, "gold": 0.16, "commodities": 0.20, "crypto": 0.55, "real_estate": 0.15}


def _mu():
    return {"equities": 0.05, "government_bonds": 0.03, "corporate_bonds": 0.04, "cash": 0.02, "gold": 0.03, "commodities": 0.03, "crypto": 0.06, "real_estate": 0.04}


def _model():
    return covariance_model_from_override(_vols(), None)


class DrawdownExceedanceTests(unittest.TestCase):
    def _dd(self, tol, n_sims=200, weights=None):
        w = weights or {"equities": 0.9, "government_bonds": 0.05, "cash": 0.05}
        return assess_drawdown(w, _mu(), _vols(), horizon_years=10, investor_max_drawdown=tol, n_sims=n_sims, model=_model())

    def test_exceedance_is_empirical_not_interpolated(self):
        res = self._dd(0.20)
        ex = res["drawdown_exceedance"]
        # frequency equals the count / paths exactly (no 0.05 shortcut).
        self.assertEqual(ex["n_paths"], 200)
        self.assertAlmostEqual(ex["empirical_frequency"], ex["n_exceedances"] / ex["n_paths"], places=9)
        self.assertEqual(res["frequency_exceeding_tolerance"], ex["empirical_frequency"])

    def test_threshold_below_distribution_high_frequency(self):
        # Very small tolerance -> (almost) every path exceeds it.
        res = self._dd(0.001)
        self.assertGreater(res["drawdown_exceedance"]["empirical_frequency"], 0.95)

    def test_threshold_above_distribution_zero_but_not_zero_risk(self):
        # Tolerance above all simulated drawdowns -> 0 exceedances, but Wilson upper bound > 0.
        res = self._dd(0.999, n_sims=500)
        ex = res["drawdown_exceedance"]
        self.assertEqual(ex["n_exceedances"], 0)
        self.assertEqual(ex["empirical_frequency"], 0.0)
        self.assertGreater(ex["ci95_high"], 0.0)  # zero observed != zero true risk
        self.assertLessEqual(ex["ci95_high"], 0.01)  # but bounded by sample size (n=500)

    def test_threshold_within_distribution_intermediate(self):
        res = self._dd(0.15)
        freq = res["drawdown_exceedance"]["empirical_frequency"]
        self.assertGreater(freq, 0.0)
        self.assertLess(freq, 1.0)
        # frequency is monotone decreasing in the threshold around the median.
        lower = self._dd(0.10)["drawdown_exceedance"]["empirical_frequency"]
        self.assertGreaterEqual(lower, freq)

    def test_percentiles_and_exceedance_share_paths(self):
        res = self._dd(0.20)
        # Both drawdown percentiles and exceedance must come from the same n_sims set.
        self.assertEqual(res["n_sims"], res["drawdown_exceedance"]["n_paths"])
        self.assertEqual(res["drawdown_exceedance"]["n_paths"], res["n_sims"])


class CovarianceConsistencyTests(unittest.TestCase):
    def test_report_and_simulation_share_fingerprint(self):
        model = _model()
        w = {"equities": 0.6, "government_bonds": 0.2, "cash": 0.2}
        mc = monte_carlo_wealth(_mu(), _vols(), w, horizon_years=5, n_sims=200, model=model)
        self.assertEqual(mc["covariance_fingerprint"], model["fingerprint"])
        self.assertEqual(mc["covariance_source"], model["source"])

    def test_fingerprint_changes_with_model(self):
        static = covariance_model_from_override(_vols(), None)
        override = {
            "status": "empirical",
            "asset_ids": list(ASSET_ORDER),
            "covariance": [[0.04 if i == j else 0.0 for j in range(8)] for i in range(8)],
            "method": "shrinkage",
            "n_obs": 60,
            "estimation_confidence": "high",
        }
        empirical = covariance_model_from_override(_vols(), override)
        self.assertNotEqual(static["fingerprint"], empirical["fingerprint"])
        self.assertEqual(empirical["source"], "empirical")

    def test_hybrid_zero_cross_correlation_is_labelled(self):
        # Empirical override covering only 5 of 8 classes -> hybrid; missing classes flagged.
        ids = ["equities", "government_bonds", "corporate_bonds", "gold", "commodities"]
        n = len(ids)
        cov = [[0.04 if i == j else 0.0 for j in range(n)] for i in range(n)]
        override = {"status": "empirical", "asset_ids": ids, "covariance": cov, "method": "shrinkage", "n_obs": 60, "estimation_confidence": "medium"}
        model = covariance_model_from_override(_vols(), override)
        self.assertEqual(model["source"], "empirical_hybrid")
        self.assertIn("crypto", model["meta"]["artificial_diversification_classes"])
        self.assertIn("cash", model["meta"]["artificial_diversification_classes"])

    def test_simulation_reproduces_target_covariance(self):
        # Empirical covariance of simulated asset returns must match the model within tolerance.
        vols = {a: 0.12 for a in ASSET_ORDER}
        n = len(ASSET_ORDER)
        cov = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(n):
                cov[i][j] = 0.0144 * (1.0 if i == j else (0.3 if abs(i - j) == 1 else 0.1))
        model = covariance_model(vols and cov, source="test", method="test")
        mu = {a: 0.0 for a in ASSET_ORDER}
        n_sims = 2000
        normals = _standard_normals(random.Random(42), n_sims, 12, n)
        # Recover per-period asset returns via a unit-weight trick: simulate each asset alone.
        # Cheaper: use the same engine with weights = e_i to isolate column i, then cov.
        idx = {a: i for i, a in enumerate(ASSET_ORDER)}
        series = {}
        for a in ASSET_ORDER:
            w = {a: 1.0}
            sim = simulate_paths(model, w, mu, horizon_years=1, n_paths=n_sims, periods_per_year=12, normals=normals, active_assets=list(ASSET_ORDER), inflation=0.0)
            series[a] = sim["terminal_nominal"]
        # Annualised realised covariance vs target (approximate, sampling error ~ 1/sqrt(n)).
        for i, a in enumerate(ASSET_ORDER):
            for j, b in enumerate(ASSET_ORDER):
                if i > j:
                    continue
                xi = [v - 1.0 for v in series[a]]
                xj = [v - 1.0 for v in series[b]]
                mi = sum(xi) / len(xi)
                mj = sum(xj) / len(xj)
                realised = sum((xi[k] - mi) * (xj[k] - mj) for k in range(len(xi))) / (len(xi) - 1)
                if i == j:
                    self.assertAlmostEqual(realised, cov[idx[a]][idx[b]], delta=0.15 * cov[idx[a]][idx[b]] + 1e-6)
                else:
                    self.assertAlmostEqual(realised, cov[idx[a]][idx[b]], delta=abs(cov[idx[a]][idx[b]]) * 0.35 + 2e-4)


class CommonRandomNumbersTests(unittest.TestCase):
    def test_identical_normals_identical_single_asset_paths(self):
        model = _model()
        w = {"equities": 0.7, "cash": 0.3}
        normals = _standard_normals(random.Random(7), 300, 60, len(ASSET_ORDER))
        a = simulate_paths(model, w, _mu(), horizon_years=5, n_paths=300, normals=normals, active_assets=list(ASSET_ORDER), inflation=0.02)
        b = simulate_paths(model, w, _mu(), horizon_years=5, n_paths=300, normals=normals, active_assets=list(ASSET_ORDER), inflation=0.02)
        self.assertEqual(a["terminal_nominal"], b["terminal_nominal"])
        self.assertEqual(a["drawdown_paths"], b["drawdown_paths"])

    def test_different_normals_differ(self):
        model = _model()
        w = {"equities": 0.7, "cash": 0.3}
        n1 = _standard_normals(random.Random(1), 200, 24, len(ASSET_ORDER))
        n2 = _standard_normals(random.Random(2), 200, 24, len(ASSET_ORDER))
        a = simulate_paths(model, w, _mu(), horizon_years=2, n_paths=200, normals=n1, active_assets=list(ASSET_ORDER), inflation=0.02)
        b = simulate_paths(model, w, _mu(), horizon_years=2, n_paths=200, normals=n2, active_assets=list(ASSET_ORDER), inflation=0.02)
        self.assertNotEqual(a["terminal_nominal"], b["terminal_nominal"])


class InfeasibleMandateTests(unittest.TestCase):
    def _candidates(self):
        return {
            "equity_heavy": {"weights": {"equities": 0.9, "government_bonds": 0.05, "cash": 0.05}},
            "mild": {"weights": {"equities": 0.6, "government_bonds": 0.2, "cash": 0.2}},
        }

    def test_all_disqualified_returns_no_recommendation(self):
        # Impossible drawdown tolerance and cash floor -> every candidate disqualified.
        profile = {"max_acceptable_drawdown": 0.0001, "min_cash_fraction": 0.99}
        res = evaluate_candidates(
            self._candidates(),
            profile=profile,
            cmas={},
            horizon=10,
            mu_central=_mu(),
            mu_down={a: -0.2 for a in ASSET_ORDER},
            vol=_vols(),
            inflation=0.02,
            current_weights=None,
            covariance_model=_model(),
        )
        self.assertEqual(res["status"], "infeasible")
        self.assertTrue(res["infeasible"])
        self.assertIsNone(res["selected"])
        self.assertIsNone(res["selected_detail"])
        self.assertTrue(res["binding_constraints"])
        self.assertIsNotNone(res["diagnostic_alternatives"])  # diagnostics provided separately

    def test_feasible_mandate_still_selects(self):
        profile = {"max_acceptable_drawdown": 0.9, "min_cash_fraction": 0.0}
        res = evaluate_candidates(
            {
                "a": {"weights": {"equities": 0.3, "government_bonds": 0.4, "cash": 0.3}},
                "b": {"weights": {"equities": 0.5, "government_bonds": 0.3, "cash": 0.2}},
            },
            profile=profile,
            cmas={},
            horizon=10,
            mu_central=_mu(),
            mu_down={a: -0.2 for a in ASSET_ORDER},
            vol=_vols(),
            inflation=0.02,
            current_weights=None,
            covariance_model=_model(),
        )
        self.assertEqual(res["status"], "selected")
        self.assertIsNotNone(res["selected"])

    def test_strategic_allocation_propagates_infeasible_as_null(self):
        from invest.portfolio.allocation import strategic_allocation
        from invest.portfolio.assumptions import build_capital_market_assumptions

        cmas = build_capital_market_assumptions({}, base_currency="EUR", as_of="2026-12-22")
        profile = {"horizon_years": 10, "max_acceptable_drawdown": 0.0001, "min_cash_fraction": 0.99, "leverage_allowed": False}
        res = strategic_allocation(cmas, profile, current_weights={"equities": 0.9, "cash": 0.1}, horizon=10)
        self.assertTrue(res["infeasible"])
        self.assertIsNone(res["recommendation"])
        self.assertIsNone(res["recommendation_method"])
        self.assertEqual(res["status"], "infeasible")


if __name__ == "__main__":
    unittest.main()
