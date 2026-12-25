import unittest

from invest.analysis.capital_allocation import analyze_capital_allocation, capital_redflag_bridge


class CapitalAllocationTests(unittest.TestCase):
    def _history(self):
        return [
            {
                "period_end": "2023-12-31",
                "metrics": {
                    "revenue": 1000.0,
                    "operating_income": 200.0,
                    "net_income": 150.0,
                    "operating_cash_flow": 220.0,
                    "capex": 60.0,
                    "rd_expense": 80.0,
                    "buybacks": 40.0,
                    "dividends_paid": 20.0,
                    "sbc": 30.0,
                    "total_debt": 100.0,
                    "cash_and_equivalents": 120.0,
                    "short_term_investments": 0.0,
                    "stockholders_equity": 500.0,
                    "shares_outstanding": 100.0,
                    "income_tax_expense": 50.0,
                    "pretax_income": 200.0,
                },
            },
            {
                "period_end": "2024-12-31",
                "metrics": {
                    "revenue": 1100.0,
                    "operating_income": 230.0,
                    "net_income": 170.0,
                    "operating_cash_flow": 245.0,
                    "capex": 70.0,
                    "rd_expense": 90.0,
                    "buybacks": 60.0,
                    "dividends_paid": 22.0,
                    "sbc": 35.0,
                    "total_debt": 100.0,
                    "cash_and_equivalents": 140.0,
                    "short_term_investments": 0.0,
                    "stockholders_equity": 560.0,
                    "shares_outstanding": 100.5,
                    "income_tax_expense": 60.0,
                    "pretax_income": 230.0,
                },
            },
        ]

    def test_missing_buckets_remain_unknown_not_zero(self):
        result = analyze_capital_allocation({"company_inputs": {"history": [{"period_end": "2025-12-31", "metrics": {"revenue": 100.0, "operating_income": 20.0, "operating_cash_flow": 25.0}}]}})
        self.assertTrue(result["available"])
        self.assertIsNone(result["table"][0]["capex"])
        self.assertIsNone(result["totals"]["buybacks"])
        self.assertFalse(result["available_fields"]["buybacks"])
        self.assertTrue(any("capital expenditure is unavailable" in item for item in result["limitations"]))

    def test_buybacks_masking_compensation_and_incremental_roic(self):
        result = analyze_capital_allocation({"company_inputs": {"history": self._history()}})
        self.assertEqual(result["period_count"], 2)
        self.assertAlmostEqual(result["table"][0]["roic"], 200 * 0.75 / (100 + 500 - 120), places=6)
        self.assertGreater(result["latest_metrics"]["incremental_roic_median"], 0)
        # Shares increased despite buybacks -> flag masking compensation, not distribution.
        self.assertGreater(result["share_evolution"]["net_change_pct"], 0)
        self.assertTrue(any(obs["kind"] == "buyback_masking_compensation" for obs in result["observations"]))
        bridge = capital_redflag_bridge(result)
        self.assertEqual(bridge["buyback_spend"], 100.0)
        self.assertIn("capital_allocation_intelligence", bridge)

    def test_no_historical_evidence_does_not_imply_good_management(self):
        result = analyze_capital_allocation({})
        self.assertFalse(result["available"])
        self.assertEqual(result["observations"][0]["kind"], "unavailable")
        self.assertIn("Insufficient comparable history", result["observations"][0]["statement"])

    def test_acquisition_analysis_requires_structured_facts(self):
        history = self._history()
        facts = {"acquisitions": [{"name": "Target", "period": "2024", "consideration": 50.0, "goodwill": 30.0, "impairment": 5.0}]}
        result = analyze_capital_allocation({"company_inputs": {"history": history, "facts": facts}})
        self.assertIsNotNone(result["acquisition_analysis"])
        self.assertAlmostEqual(result["acquisition_analysis"]["total_impairment"], 5.0)
        self.assertIn("causal attribution", result["acquisition_analysis"]["note"].lower())


if __name__ == "__main__":
    unittest.main()
