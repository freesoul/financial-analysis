"""7.2D allocation simulation, stress and robustness tests."""

import itertools
import json
import unittest

from invest.portfolio.allocation import ASSET_ORDER, covariance_matrix
from invest.portfolio.allocation_sim import (
    allocation_stress,
    block_bootstrap_returns,
    default_stress_scenarios,
    monte_carlo_wealth,
    multi_period_projection,
    portfolio_moments,
    robustness_tests,
)

MU = {
    "equities": 0.07,
    "government_bonds": 0.025,
    "corporate_bonds": 0.035,
    "cash": 0.015,
    "gold": 0.04,
    "commodities": 0.035,
    "crypto": 0.09,
    "real_estate": 0.05,
}
VOL = {
    "equities": 0.16,
    "government_bonds": 0.05,
    "corporate_bonds": 0.07,
    "cash": 0.01,
    "gold": 0.14,
    "commodities": 0.18,
    "crypto": 0.55,
    "real_estate": 0.12,
}
WEIGHTS = {
    "equities": 0.50,
    "government_bonds": 0.20,
    "corporate_bonds": 0.10,
    "cash": 0.05,
    "gold": 0.05,
    "commodities": 0.03,
    "crypto": 0.02,
    "real_estate": 0.05,
}
MONTHLY_RETURNS = [0.01, -0.02, 0.015, 0.005, -0.01, 0.02, 0.0, -0.005, 0.008, 0.012, 0.003, -0.004]


class AllocationSimTests(unittest.TestCase):
    def test_portfolio_moments_equal_weight_and_explicit_cov(self):
        result = portfolio_moments(MU, VOL)
        self.assertAlmostEqual(result["expected_return_annual"], sum(MU.values()) / len(ASSET_ORDER), places=5)
        self.assertGreater(result["volatility_annual"], 0.0)
        explicit = portfolio_moments(MU, VOL, covariance_matrix(VOL))
        self.assertAlmostEqual(explicit["expected_return_annual"], result["expected_return_annual"], places=5)
        self.assertAlmostEqual(explicit["volatility_annual"], result["volatility_annual"], places=5)
        json.dumps(result)

    def test_block_bootstrap_percentiles_and_histogram(self):
        # Guard: fewer observations than the block size refuses to bootstrap.
        self.assertEqual(block_bootstrap_returns([0.01, -0.01], block_size=6), {"status": "insufficient_observations"})
        # Determinism under a fixed seed.
        det_first = block_bootstrap_returns(MONTHLY_RETURNS, n_sims=100, horizon_years=2, block_size=4, seed=7)
        det_second = block_bootstrap_returns(MONTHLY_RETURNS, n_sims=100, horizon_years=2, block_size=4, seed=7)
        self.assertEqual(det_first, det_second)
        result = block_bootstrap_returns(MONTHLY_RETURNS, n_sims=200, horizon_years=3, block_size=4, seed=7)
        self.assertEqual(result["n_sims"], 200)
        self.assertEqual(result["horizon_years"], 3)
        self.assertEqual(result["periods_per_year"], 12)
        self.assertLessEqual(result["p05"], result["p25"])
        self.assertLessEqual(result["p25"], result["median_cumulative_return"])
        self.assertLessEqual(result["median_cumulative_return"], result["p75"])
        self.assertLessEqual(result["p75"], result["p95"])
        self.assertGreaterEqual(result["prob_loss"], 0.0)
        self.assertLessEqual(result["prob_loss"], 1.0)
        self.assertGreaterEqual(result["prob_exceed_inflation"], 0.0)
        self.assertLessEqual(result["prob_exceed_inflation"], 1.0)
        self.assertEqual(sum(bucket["count"] for bucket in result["histogram"]), 200)
        for bucket in result["histogram"]:
            self.assertLessEqual(bucket["bucket_lo"], bucket["bucket_hi"])
        json.dumps(result)

    def test_monte_carlo_depletion_with_large_withdrawals(self):
        result = monte_carlo_wealth(
            MU,
            VOL,
            WEIGHTS,
            horizon_years=10,
            n_sims=150,
            periods_per_year=1,
            withdrawals=0.5,
            inflation=0.02,
            seed=11,
            goal=5.0,
        )
        self.assertGreater(result["prob_of_depletion"], 0.9)
        self.assertEqual(result["prob_met_goal"], 0.0)
        self.assertIn("p50", result["max_drawdown_distribution"])
        self.assertIn("p90", result["max_drawdown_distribution"])
        self.assertIn("p95", result["max_drawdown_distribution"])
        real = result["real_terminal_wealth"]
        nominal = result["nominal_terminal_wealth"]
        for summary in (real, nominal):
            self.assertLessEqual(summary["p05"], summary["p25"])
            self.assertLessEqual(summary["p25"], summary["median"])
            self.assertLessEqual(summary["median"], summary["p75"])
            self.assertLessEqual(summary["p75"], summary["p95"])
        self.assertLessEqual(real["median"], nominal["median"])
        self.assertTrue(result["sequence_risk_note"])
        json.dumps(result)

    def test_monte_carlo_contributions_and_determinism(self):
        first = monte_carlo_wealth(MU, VOL, WEIGHTS, horizon_years=5, n_sims=150, periods_per_year=12, contributions=0.01, seed=11)
        second = monte_carlo_wealth(MU, VOL, WEIGHTS, horizon_years=5, n_sims=150, periods_per_year=12, contributions=0.01, seed=11)
        self.assertEqual(first, second)
        self.assertEqual(first["periods_per_year"], 12)
        self.assertGreater(first["nominal_terminal_wealth"]["median"], 1.0)
        self.assertIsNone(first["prob_met_goal"])
        self.assertEqual(first["prob_of_depletion"], 0.0)
        json.dumps(first)

    def test_multi_period_projection_monotonic_contributions(self):
        result = multi_period_projection(
            MU,
            VOL,
            WEIGHTS,
            horizon_years=5,
            start_wealth=0.0,
            contributions=100.0,
            withdrawals=0.0,
            inflation=0.02,
        )
        years = result["years"]
        self.assertEqual(result["projection"], years)
        self.assertEqual([row["year"] for row in years], [1, 2, 3, 4, 5])
        self.assertEqual(len(years), 5)
        for previous, current in itertools.pairwise(years):
            self.assertGreater(current["nominal_value"], previous["nominal_value"])
        for row in years:
            self.assertLessEqual(row["real_value"], row["nominal_value"])
        self.assertAlmostEqual(result["total_contributed"], 500.0, places=5)
        self.assertAlmostEqual(result["total_withdrawn"], 0.0, places=5)
        self.assertIsNone(result["cagr"])

        funded = multi_period_projection(MU, VOL, WEIGHTS, horizon_years=5, start_wealth=1000.0, contributions=100.0)
        self.assertIsNotNone(funded["cagr"])
        self.assertGreater(funded["cagr"], 0.0)
        json.dumps(result)

    def test_allocation_stress_incomplete_scenario_flag(self):
        weights = {"equities": 0.6, "government_bonds": 0.3, "cash": 0.1}
        scenarios = {
            "recession": {"equities": -0.3, "government_bonds": 0.05},
            "complete": {"equities": -0.1, "government_bonds": 0.02, "cash": 0.01},
        }
        result = allocation_stress(weights, scenarios)
        recession = result["recession"]
        self.assertTrue(recession["incomplete_scenario"])
        self.assertEqual(recession["missing_classes"], ["cash"])
        self.assertAlmostEqual(recession["portfolio_return"], 0.6 * -0.3 + 0.3 * 0.05, places=6)
        self.assertAlmostEqual(recession["contributions"]["equities"], -0.18, places=6)
        self.assertAlmostEqual(recession["contributions"]["government_bonds"], 0.015, places=6)
        self.assertAlmostEqual(recession["contributions"]["cash"], 0.0, places=6)

        complete = result["complete"]
        self.assertFalse(complete["incomplete_scenario"])
        self.assertEqual(complete["missing_classes"], [])
        self.assertAlmostEqual(complete["portfolio_return"], -0.053, places=6)
        json.dumps(result)

    def test_robustness_perturbations(self):
        result = robustness_tests(MU, VOL, WEIGHTS, return_errors=(-0.02, 0.02), vol_multipliers=(0.5, 1.5), seed=13)
        base = result["base"]
        self.assertEqual(len(result["return_errors"]), 2)
        self.assertEqual(len(result["vol_multipliers"]), 2)
        self.assertAlmostEqual(result["return_errors"][0]["expected_return_annual"], base["expected_return_annual"] - 0.02, places=5)
        self.assertAlmostEqual(result["return_errors"][1]["expected_return_annual"], base["expected_return_annual"] + 0.02, places=5)
        self.assertLess(result["vol_multipliers"][0]["volatility_annual"], base["volatility_annual"])
        self.assertGreater(result["vol_multipliers"][1]["volatility_annual"], base["volatility_annual"])
        self.assertGreater(result["sensitivity"]["expected_return_range"], 0.0)
        self.assertGreater(result["sensitivity"]["volatility_range"], 0.0)
        breakdown = result["correlation_breakdown"]
        self.assertAlmostEqual(breakdown["expected_return_annual"], base["expected_return_annual"], places=5)
        self.assertGreater(breakdown["volatility_annual"], base["volatility_annual"])
        self.assertGreater(result["sensitivity"]["correlation_breakdown_volatility_delta"], 0.0)
        self.assertIn("missing_data", result)
        self.assertTrue(result["missing_data"])
        self.assertEqual(result, robustness_tests(MU, VOL, WEIGHTS, return_errors=(-0.02, 0.02), vol_multipliers=(0.5, 1.5), seed=13))
        json.dumps(result)

    def test_default_stress_scenarios_completeness(self):
        scenarios = default_stress_scenarios()
        required = {
            "global_recession",
            "severe_equity_crash",
            "stagflation",
            "interest_rate_shock",
            "credit_crisis",
            "semiconductor_downturn",
            "ai_investment_slowdown",
            "taiwan_disruption",
            "energy_crisis",
            "eur_appreciation",
            "eur_depreciation",
            "simultaneous_equity_and_bond_losses",
            "gold_decline",
            "crypto_collapse",
        }
        self.assertGreaterEqual(len(scenarios), 14)
        self.assertTrue(required.issubset(scenarios))
        for name, shocks in scenarios.items():
            self.assertIsInstance(shocks, dict, name)
            self.assertTrue(shocks, name)
            for asset, shock in shocks.items():
                self.assertIn(asset, ASSET_ORDER)
                self.assertIsInstance(shock, float)
        self.assertEqual(scenarios["severe_equity_crash"]["equities"], -0.35)
        self.assertGreater(scenarios["severe_equity_crash"]["government_bonds"], 0.0)
        self.assertLessEqual(scenarios["crypto_collapse"]["crypto"], -0.6)
        self.assertEqual(scenarios, default_stress_scenarios())
        json.dumps(scenarios)


if __name__ == "__main__":
    unittest.main()
