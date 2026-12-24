"""Economic guides and hard feasibility constraints for forecasts."""

import unittest

from invest.valuation.forecast_context import validate_forecast
from invest.valuation.forecasting import validate_assumption_bundle
from invest.valuation.methods import assumption_map_first_tax


class ForecastContextTests(unittest.TestCase):
    def test_legacy_bounds(self):
        for metric, good, bad in (("revenue_growth", 1, 1.01), ("terminal_growth", 0.08, 0.081), ("gross_margin", 0, -0.01), ("ebit_margin", -3, -3.1)):
            with self.subTest(metric=metric):
                self.assertTrue(validate_forecast({metric: good}, context={})["accepted"])
                self.assertTrue(validate_forecast({metric: bad}, context={})["rejected"])

    def test_inflation_requires_mechanism(self):
        context = {"currency": "XYZ", "inflation": 0.12}
        self.assertTrue(validate_forecast({"terminal_growth": 0.1}, context=context)["rejected"])
        result = validate_forecast({"terminal_growth": {"value": 0.1, "mechanism": "persistent currency inflation"}}, context=context)
        self.assertTrue(result["accepted"])

    def test_history_and_peer_departures(self):
        context = {"history": {"ebit_margin": [0.1, 0.15]}, "industry": {"ebit_margin": [0.3, 0.35]}}
        self.assertTrue(validate_forecast({"ebit_margin": 0.12}, context=context)["rejected"])
        result = validate_forecast({"ebit_margin": {"value": 0.12, "mechanism": "different cost structure"}}, context=context)
        self.assertTrue(result["accepted"])
        self.assertTrue(result["flags"])

    def test_ai_hypothesis(self):
        self.assertTrue(validate_forecast({"revenue_growth": {"value": 0.1, "source": "ai"}}, context={})["rejected"])
        self.assertTrue(validate_forecast({"revenue_growth": {"value": 0.1, "source": "hypothesis", "evidence": "filing"}}, context={})["accepted"])

    def test_feasibility(self):
        for feasibility in ({"wacc": 0.1, "terminal_growth": 0.1}, {"terminal_fcff": -1}, {"wacc": float("nan")}):
            with self.subTest(feasibility=feasibility), self.assertRaises(ValueError):
                validate_forecast({}, context={"inflation": 0.2}, feasibility=feasibility)
        with self.assertRaises(ValueError):
            validate_forecast({"revenue_growth": -1}, context={})

    def test_bundle_integration_and_tax_override(self):
        row = {"metric": "terminal_growth", "value": 0.1, "provenance": "independent_forecast", "rationale": "inflation", "context": {"inflation": 0.12}, "mechanism": "currency inflation"}
        self.assertTrue(validate_assumption_bundle([row], horizon=1)["accepted"])
        del row["mechanism"]
        self.assertTrue(validate_assumption_bundle([row], horizon=1)["rejected"])
        self.assertEqual(assumption_map_first_tax([], cash_tax_rate=0.3), 0.3)


if __name__ == "__main__":
    unittest.main()
