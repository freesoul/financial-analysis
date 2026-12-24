"""Hermetic tests for evidence-ordered jurisdiction assumptions."""

import inspect
import unittest

from invest.valuation.inputs import build_cost_of_capital, synthetic_cost_of_debt
from invest.valuation.jurisdiction import resolve_cost_of_debt, resolve_tax_rate


class TaxTests(unittest.TestCase):
    def test_priority_and_zero(self):
        evidence = {
            "guidance": 0.0,
            "historical_effective": [0.2, {"rate": 0.9, "exceptional": True}, 0.3],
            "statutory": 0.3,
            "geographic_weights": {"A": 0.25, "B": 0.75},
            "statutory_by_country": {"A": 0.1, "B": 0.3},
            "scenario_range": (0.1, 0.4),
        }
        for tier, value, remove in (
            ("tier_1", 0, "guidance"),
            ("tier_2", 0.25, "historical_effective"),
            ("tier_3", 0.3, "statutory"),
            ("tier_4", 0.25, "geographic_weights"),
            ("tier_5", 0.25, "scenario_range"),
        ):
            result = resolve_tax_rate(**evidence)
            self.assertEqual(result["tier"], tier)
            self.assertAlmostEqual(result["rate"], value)
            del evidence[remove]
        result = resolve_tax_rate(**evidence)
        self.assertTrue(result["refused"])
        self.assertIsNone(result["rate"])
        self.assertTrue(result["reason"])

    def test_adjustments_and_range(self):
        result = resolve_tax_rate(historical_effective=[{"rate": 0.3, "exceptional": True}, 0.25], carryforward_benefit=0.03, deferred_tax_effect=0.02, tax_incentive=0.01)
        self.assertAlmostEqual(result["rate"], 0.23)
        self.assertIn("carryforward", result["basis"])
        result = resolve_tax_rate(scenario_range=(0.1, 0.3), carryforward_benefit=0.05)
        self.assertAlmostEqual(result["range"][0], 0.05)
        self.assertAlmostEqual(result["range"][1], 0.25)
        self.assertIn("conditional", result["reason"])

    def test_incomplete_geographic_evidence_refuses(self):
        self.assertTrue(resolve_tax_rate(geographic_weights={"A": 0.5, "B": 0.5}, statutory_by_country={"A": 0.2})["refused"])

    def test_missing_profile_tax_uses_conditional_estimate(self):
        # No cash_tax_rate: instead of aborting, use a disclosed conditional estimate
        # (15%-35% band midpoint) rather than a bare default.
        profile = {"company_id": "X", "valuation_currency": "USD", "actuals": {}, "market_cap": 1000.0, "claims": {"total_debt": 100.0, "leases": 0.0}, "archetype": "operating company"}
        cap = {"risk_free_rates": {"USD": {"value_pct": 4}}, "damodaran": {"ctryprem": {"source": "t", "mature_market_erp": 0.05, "country_table": {"United States": {"country_risk_premium": 0}}}}}
        result = build_cost_of_capital(profile, cap, beta_data={"company_beta": {"beta": 1.0}, "peers": []})
        self.assertAlmostEqual(result["tax_rate"], 0.25, places=6)
        self.assertTrue(result["tax_basis"].get("conditional"))


class DebtTests(unittest.TestCase):
    def test_order_and_spreads(self):
        evidence = {"reported_yield": 0.07, "refinancing": 0.08, "company_spread": 0.03, "rating_spread": 0.04, "normalized_borrowing_cost": 0.09, "comparable_benchmark": 0.10}
        for index, value, key in (
            (1, 0.07, "reported_yield"),
            (2, 0.08, "refinancing"),
            (3, 0.07, "company_spread"),
            (4, 0.08, "rating_spread"),
            (5, 0.09, "normalized_borrowing_cost"),
            (6, 0.10, "comparable_benchmark"),
        ):
            result = resolve_cost_of_debt(risk_free_rate=0.04, **evidence)
            self.assertEqual(result["tier"], f"tier_{index}")
            self.assertAlmostEqual(result["rate"], value)
            del evidence[key]
        result = resolve_cost_of_debt(risk_free_rate=0.04, **evidence)
        self.assertEqual(result["tier"], "tier_7")
        self.assertAlmostEqual(result["rate"], 0.065)
        self.assertIn("bounded", result["basis"])

    def test_coverage_table_and_synthetic(self):
        for coverage, spread in ((12, 0.008), (8, 0.012), (4, 0.02), (2, 0.035), (1, 0.06)):
            result = synthetic_cost_of_debt({"interest_expense": 1, "total_debt": 10, "operating_income": coverage}, 0.04)
            self.assertAlmostEqual(result["synthetic_spread"], spread)
            self.assertEqual(result["tier"], "tier_7")
        self.assertAlmostEqual(resolve_cost_of_debt(risk_free_rate=0.04, coverage=5, coverage_table=[(0, 0.01)])["rate"], 0.05)

    def test_no_location_argument(self):
        parameters = inspect.signature(resolve_cost_of_debt).parameters
        self.assertFalse(any(name in parameters for name in ("location", "country", "domicile", "emerging_market")))
        with self.assertRaises(TypeError):
            resolve_cost_of_debt(risk_free_rate=0.04, location="emerging")


if __name__ == "__main__":
    unittest.main()
