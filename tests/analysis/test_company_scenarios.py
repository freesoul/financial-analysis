"""Focused tests for company-specific scenario building and market counter-thesis plausibility."""

import unittest

from invest.analysis.company_scenarios import assess_market_counterthesis, build_company_scenarios
from invest.valuation.methods import _with_scenario_assumption_overrides

BASE_ASSUMPTIONS = [
    {"metric": "revenue_growth", "values": [0.09, 0.08, 0.07, 0.06, 0.05], "provenance": "independent_forecast", "evidence_ids": [], "rationale": "base"},
    {"metric": "ebit_margin", "values": [0.36, 0.36, 0.37, 0.37, 0.37], "provenance": "independent_forecast", "evidence_ids": [], "rationale": "base"},
    {"metric": "capex_pct_revenue", "values": [0.008, 0.008, 0.008, 0.008, 0.008], "provenance": "independent_forecast", "evidence_ids": [], "rationale": "base"},
]


class CompanyScenarioTests(unittest.TestCase):
    def _build(self, competitive=None, guidance=None):
        science = {
            "company": "Example Corp",
            "profile": {"actuals": {"revenue": 1000.0}},
            "history": [
                {"period_end": "2023-12-31", "metrics": {"revenue": 850.0, "operating_income": 280.0, "capex": 10.0}},
                {"period_end": "2024-12-31", "metrics": {"revenue": 920.0, "operating_income": 320.0, "capex": 9.0}},
                {"period_end": "2025-12-31", "metrics": {"revenue": 1000.0, "operating_income": 350.0, "capex": 8.0}},
            ],
            "assumptions_fixture": {"terminal_growth": 0.025, "terminal_roi": 0.20, "terminal_margin": 0.38},
        }
        return build_company_scenarios(
            base_assumptions=BASE_ASSUMPTIONS,
            assumptions_fixture=science["assumptions_fixture"],
            profile=science["profile"],
            history=science["history"],
            guidance=guidance,
            competitive_intelligence=competitive,
        )

    def test_adverse_case_challenges_growth_margin_reinvestment_and_terminal(self):
        result = self._build()
        self.assertTrue(result["available"])
        adverse = result["scenarios"]["company_adverse"]
        self.assertEqual(adverse["scenario_type"], "company_specific")
        self.assertTrue(adverse["comprehensive_adverse_base_favorable_case"])
        self.assertIn("revenue_growth", adverse["assumption_overrides"])
        self.assertIn("ebit_margin", adverse["assumption_overrides"])
        self.assertIn("capex_pct_revenue", adverse["assumption_overrides"])
        self.assertLess(adverse["assumption_overrides"]["revenue_growth"]["values"][0], 0.09)
        self.assertLess(adverse["assumption_overrides"]["ebit_margin"]["values"][0], 0.36)
        self.assertGreater(adverse["assumption_overrides"]["capex_pct_revenue"]["values"][0], 0.008)
        self.assertLess(adverse["terminal_assumption_overrides"]["terminal_growth"], 0.025)
        self.assertLess(adverse["terminal_assumption_overrides"]["terminal_roi"], 0.20)
        self.assertTrue(adverse["stress_assumptions"])
        self.assertTrue(adverse["observable_indicators"])
        # Favorable case requires support; without evidence it is not manufactured.
        self.assertNotIn("company_favorable", result["scenarios"])

    def test_guidance_and_competitive_evidence_anchor_scenarios(self):
        guidance = {
            "commitments": [
                {
                    "metric": "revenue_growth",
                    "period": "FY2027",
                    "low": 0.04,
                    "high": 0.05,
                    "midpoint": 0.045,
                    "source_evidence_ids": ["E-GUIDE"],
                }
            ]
        }
        competitive = {
            "assumption_links": [
                {"assumption": "revenue_growth", "direction": "risk", "mechanism": "retention pressure", "evidence_ids": ["E-RISK"], "status": "evidenced"},
                {"assumption": "revenue_growth", "direction": "support", "mechanism": "new driver evidence", "evidence_ids": ["E-SUPPORT"], "status": "evidenced"},
            ],
            "moat": {"deterioration_indicators": []},
        }
        result = self._build(competitive=competitive, guidance=guidance)
        adverse = result["scenarios"]["company_adverse"]
        self.assertLess(adverse["assumption_overrides"]["revenue_growth"]["values"][0], 0.09)
        self.assertIn("E-RISK", adverse["evidence_ids"])
        self.assertIn("company_favorable", result["scenarios"])
        self.assertIn("E-SUPPORT", result["scenarios"]["company_favorable"]["supporting_evidence_ids"])
        self.assertAlmostEqual(result["plausible_ranges"]["revenue_growth_year1"]["low"], adverse["assumption_overrides"]["revenue_growth"]["values"][0], places=6)

    def test_explicit_scenario_override_preserves_base_and_records_provenance(self):
        scenario = {
            "label": "Company adverse",
            "description": "stress",
            "assumption_overrides": {
                "revenue_growth": {"values": [0.03, 0.03, 0.03, 0.02, 0.02], "basis": "stress"},
                "ebit_margin": {"values": [0.32, 0.31, 0.30, 0.30, 0.30], "basis": "stress"},
            },
        }
        rows, applied = _with_scenario_assumption_overrides(BASE_ASSUMPTIONS, scenario, "company_adverse", 5)
        self.assertEqual(BASE_ASSUMPTIONS[0]["values"][0], 0.09)
        growth = next(row for row in rows if row["metric"] == "revenue_growth")
        self.assertEqual(growth["values"][0], 0.03)
        self.assertEqual(growth["provenance"], "scenario_assumption")
        self.assertEqual(growth["evidence_ids"], [])
        self.assertEqual(len(applied), 2)
        from invest.valuation.forecasting import build_fcff_forecast

        actuals = {
            "revenue": 1000.0,
            "operating_income": 360.0,
            "cash_tax_rate": 0.21,
            "depreciation_amortization": 30.0,
            "capex": 8.0,
            "nwc_change": 5.0,
        }
        forecast = build_fcff_forecast(actuals, rows, horizon=5, scenario="company_adverse", evidence_by_id={})
        self.assertEqual(len(forecast["rows"]), 5)
        self.assertLess(forecast["rows"][0]["revenue"], 1090.0)


class MarketCounterthesisTests(unittest.TestCase):
    def test_break_even_outside_evidence_range_is_not_forced(self):
        bundle = {
            "plausible_ranges": {
                "revenue_growth_year1": {"low": 0.055, "high": 0.11, "basis": "test"},
                "operating_margin_year1": {"low": 0.32, "high": 0.37, "basis": "test"},
                "terminal_growth": {"low": 0.015, "high": 0.03, "basis": "test"},
            },
            "evidence_summary": {"supporting_evidence_ids": ["E-S"], "opposing_evidence_ids": ["E-R"]},
        }
        valuation = {
            "reverse_dcf": {
                "growth_shift": {"solved": True, "implied_parameter": -0.07, "implied_path": [0.005]},
                "margin_shift": {"solved": True, "implied_parameter": -0.05, "implied_path": [0.33]},
                "terminal_growth": {"solved": True, "implied_parameter": 0.01},
                "wacc": {"solved": False},
            }
        }
        cost_cap = {
            "risk_free_rate": 0.045,
            "equity_risk_premium": 0.04,
            "country_risk_premium_weighted": 0.0,
            "capital_structure": {"equity_weight": 1.0, "debt_weight": 0.0},
            "after_tax_cost_of_debt": 0.03,
            "beta_uncertainty_range": {"low": 0.9, "high": 1.2},
        }
        result = assess_market_counterthesis(valuation, bundle, cost_cap)
        self.assertEqual(result["break_even_assessment"]["growth_shift"]["status"], "outside_evidence_range")
        self.assertEqual(result["break_even_assessment"]["margin_shift"]["status"], "within_evidence_range")
        self.assertEqual(result["conclusion"], "market_price_partially_explainable_requires_outside_range_assumptions")
        self.assertIn("E-R", result["evidence_for"])
        self.assertEqual(result["break_even_assessment"]["wacc"]["status"], "not_solved")


if __name__ == "__main__":
    unittest.main()
