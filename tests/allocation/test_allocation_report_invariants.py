"""7.2 final correction: numerical invariants of the allocation comparison report.

These exercise the PRODUCTION helpers used by the report and the production
``compare_candidates`` output (not isolated arithmetic re-implementations), pinning the
double-counted-principal, opportunity-cost and CAGR defects that an independent review of
0967f9d found.
"""

import random
import unittest

from invest.portfolio.allocation_report import (
    PER_100K,
    _terminal_stats,
    compare_candidates,
    geometric_annual_from_multiplier,
    terminal_multiplier_to_gain,
    terminal_multiplier_to_wealth,
)
from invest.portfolio.allocation_sim import _standard_normals, covariance_model, simulate_paths

ASSET_ORDER = ("equities", "government_bonds", "corporate_bonds", "cash", "gold", "commodities", "crypto", "real_estate")


def _flat_mu(rate):
    return {a: rate for a in ASSET_ORDER}


def _zero_model():
    n = len(ASSET_ORDER)
    return covariance_model([[0.0] * n for _ in range(n)], source="deterministic", method="zero")


class TerminalWealthMappingTests(unittest.TestCase):
    """Absolute-wealth mapping from real terminal multipliers (production helpers)."""

    def test_zero_return_zero_inflation_is_principal(self):
        # A multiplier of exactly 1.0 (no return, no inflation) leaves principal unchanged.
        self.assertAlmostEqual(terminal_multiplier_to_wealth(1.0), 100_000.0, places=6)
        self.assertAlmostEqual(terminal_multiplier_to_gain(1.0), 0.0, places=6)

    def test_deterministic_five_percent_five_year_annual_compound(self):
        # 100,000 * 1.05^5 = 127,628.15625 -> 127,628.16 (annual compounding).
        mult = 1.05**5
        self.assertAlmostEqual(terminal_multiplier_to_wealth(mult), 127_628.16, places=2)
        self.assertAlmostEqual(geometric_annual_from_multiplier(mult, 5), 0.05, places=10)

    def test_multiplier_1p097_is_109700(self):
        self.assertAlmostEqual(terminal_multiplier_to_wealth(1.097), 109_700.0, places=2)

    def test_multiplier_0p905_is_90500(self):
        self.assertAlmostEqual(terminal_multiplier_to_wealth(0.905), 90_500.0, places=2)
        self.assertAlmostEqual(terminal_multiplier_to_gain(0.905), -9_500.0, places=2)

    def test_multiplier_zero_is_zero_wealth(self):
        self.assertEqual(terminal_multiplier_to_wealth(0.0), 0.0)
        self.assertAlmostEqual(terminal_multiplier_to_gain(0.0), -100_000.0, places=6)
        self.assertEqual(geometric_annual_from_multiplier(0.0, 5), -1.0)


class TerminalStatsDistinctionTests(unittest.TestCase):
    """The stats object distinguishes multiplier / cumulative / geometric, no double count."""

    def test_fields_are_unambiguous_and_consistent(self):
        mults = [0.9, 1.0, 1.1, 1.2, 1.4]
        stats = _terminal_stats(mults, horizon_years=5)
        m = stats["terminal_wealth_multiplier_real"]
        c = stats["cumulative_return_real"]
        g = stats["geometric_annual_return_real"]
        for q in (5, 25, 50, 75, 95):
            self.assertAlmostEqual(c[q], m[q] - 1.0, places=6)  # cumulative = multiplier - 1
            self.assertAlmostEqual(g[q], m[q] ** (1 / 5) - 1.0, places=6)
        # median multiplier is 1.1 -> median terminal wealth 110,000 (NOT 100k*(1+0.1)=110k twice).
        self.assertAlmostEqual(m[50], 1.1, places=6)
        self.assertAlmostEqual(terminal_multiplier_to_wealth(m[50]), 110_000.0, places=2)


class CompareCandidatesInvariantTests(unittest.TestCase):
    """Structural invariants on the production compare_candidates output."""

    @staticmethod
    def _strategic():
        # A minimal strategic dict exposing the candidate methodologies compare_candidates reads.
        def w(**kw):
            base = {a: 0.0 for a in ASSET_ORDER}
            base.update(kw)
            return base

        methods = {
            "reference": {"weights": w(equities=0.6, government_bonds=0.3, cash=0.1)},
            "traditional": {"weights": w(equities=0.6, government_bonds=0.3, corporate_bonds=0.08, cash=0.02)},
            "risk_parity": {"weights": w(equities=0.1, government_bonds=0.45, cash=0.45)},
            "mean_variance": {"weights": w(equities=0.25, government_bonds=0.4, cash=0.35)},
        }
        return {"methodologies": methods, "recommendation_method": "reference", "recommendation": methods["reference"]}

    N_PATHS = 500

    def _compare(self, horizons=(5,)):
        model = covariance_model(
            [[0.0225 if i == j else 0.002 for j in range(8)] for i in range(8)],
            source="test",
            method="test",
        )
        return compare_candidates(
            strategic=self._strategic(),
            current_weights={"equities": 0.62, "government_bonds": 0.01, "corporate_bonds": 0.06, "cash": 0.19, "gold": 0.09, "real_estate": 0.03},
            mu_central=_flat_mu(0.05),
            model=model,
            inflation=0.02,
            max_dd=0.35,
            horizons=horizons,
            n_paths=self.N_PATHS,
        )

    @classmethod
    def setUpClass(cls):
        # Deterministic and read-only: compare once, share across the invariant checks.
        cls.comp = cls._compare(cls)

    def test_growth_vs_itself_zero_opportunity_cost(self):
        comp = self.comp
        growth = comp["results"]["5y"]["growth_80_20"]
        self.assertEqual(growth["opportunity_cost_vs_growth_per_100k_real_median"], 0.0)

    def test_terminal_wealth_and_gain_reconcile(self):
        comp = self.comp
        for row in comp["results"]["5y"].values():
            tw = row["terminal_wealth_per_100k_real"]
            gl = row["gain_loss_per_100k_real"]
            for q in (5, 25, 50, 75, 95):
                self.assertAlmostEqual(tw[q] - gl[q], PER_100K, places=2)  # wealth - gain == principal
            # geometric reconciles to median multiplier.
            mm = row["terminal_wealth_multiplier_real"][50]
            self.assertAlmostEqual(row["simulated_geometric_annual_real"][50], mm ** (1 / 5) - 1.0, places=6)

    def test_loss_probability_implies_p5_below_principal(self):
        comp = self.comp
        for name, row in comp["results"]["5y"].items():
            if row["prob_capital_loss_after_inflation"] > 0.05:
                self.assertLess(row["terminal_wealth_per_100k_real"][5], PER_100K, f"{name}: P5 must be below initial real capital when loss prob > 5%")

    def test_mean_vs_geometric_are_distinct(self):
        comp = self.comp
        row = comp["results"]["5y"]["risk_parity"]
        # Simulated geometric median should generally be below the arithmetic expected return.
        self.assertLess(row["simulated_geometric_median_annual_real"], row["expected_arithmetic_nominal_annual"] + 1e-9)

    def test_percentiles_reconcile_to_paths(self):
        # Independently resimulate growth_80_20 with the documented seed block and compare.
        model = covariance_model([[0.0225 if i == j else 0.002 for j in range(8)] for i in range(8)], source="test", method="test")
        from invest.portfolio.allocation_report import COMPARISON_SEED

        normals = _standard_normals(random.Random(COMPARISON_SEED + 5), self.N_PATHS, 60, 8)
        growth = {a: 0.0 for a in ASSET_ORDER}
        growth.update(equities=0.8, government_bonds=0.2)
        paths = simulate_paths(model, growth, _flat_mu(0.05), horizon_years=5, n_paths=self.N_PATHS, periods_per_year=12, normals=normals, active_assets=list(ASSET_ORDER), inflation=0.02)
        term = paths["terminal_real"]
        comp = self.comp
        row = comp["results"]["5y"]["growth_80_20"]
        # Independent recomputation of the loss probability matches production (same paths/seed).
        indep_prob = sum(1 for m in term if m < 1.0) / len(term)
        self.assertAlmostEqual(indep_prob, row["prob_capital_loss_after_inflation"], places=9)
        med_mult = sorted(term)[len(term) // 2]
        self.assertAlmostEqual(row["terminal_wealth_per_100k_real"][50], med_mult * PER_100K, delta=PER_100K * 0.01)


if __name__ == "__main__":
    unittest.main()
