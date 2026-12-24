"""Accounting-bridge tests (Milestone 7.2G Package I / review #2).

Industry investment must reach the FCFF base where supported, and where it cannot be reconstructed the
valuation reliability must be explicitly limited (never merely warned, never fabricated).
"""

from __future__ import annotations

import unittest

from invest.analysis.accounting import apply_accounting_bridge_to_actuals, assess_accounting_bridge, verify_accounting_bridge_effect


class AccountingBridgeTests(unittest.TestCase):
    def test_streaming_with_data_adds_incremental_content_to_capex(self):
        profile = {
            "actuals": {"revenue": 40000.0, "depreciation_amortization": 9000.0, "content_production": 17000.0, "content_amortization": 16000.0, "capex": 700.0},
            "industry": "streaming content",
        }
        bridge = assess_accounting_bridge(profile, {"classification": "media and content business", "tags": ["media"]})
        self.assertEqual(bridge["archetype"], "streaming")
        self.assertTrue(bridge["applies_to_forecast"])
        self.assertEqual(bridge["content_investment_m"], 1000.0)  # production - amortization, only incremental
        augmented = apply_accounting_bridge_to_actuals(profile["actuals"], bridge)
        self.assertEqual(augmented["capex"], 1700.0)  # 700 + 1000
        # Amortization is NOT re-added to D&A (no double count).
        self.assertEqual(augmented["depreciation_amortization"], 9000.0)

    def test_streaming_without_data_limits_reliability_not_fabricates(self):
        profile = {"actuals": {"revenue": 40000.0, "depreciation_amortization": 9000.0, "content_production": None, "content_amortization": None}, "industry": "streaming"}
        bridge = assess_accounting_bridge(profile, {"classification": "media and content business", "tags": ["streaming"]})
        self.assertEqual(bridge["archetype"], "streaming")
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIsNone(bridge["content_investment_m"])
        self.assertEqual(bridge["reliability_cap"], "partial")
        self.assertIn("content", bridge["limitation"].lower())
        # actuals unchanged (no fabricated number)
        augmented = apply_accounting_bridge_to_actuals(profile["actuals"], bridge)
        self.assertEqual(augmented, profile["actuals"])

    def test_software_reports_intangible_intensity(self):
        profile = {"actuals": {"revenue": 20000.0, "depreciation_amortization": 800.0, "capex_tangible": 480.0, "capex_intangible": 300.0}, "industry": "software"}
        bridge = assess_accounting_bridge(profile, {"classification": "subscription software", "tags": ["software", "subscription"]})
        self.assertEqual(bridge["archetype"], "software")
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIsNotNone(bridge["detail"]["intangible_intensity"])

    def test_general_business_no_bridge(self):
        profile = {"actuals": {"revenue": 1000.0, "depreciation_amortization": 50.0}, "industry": "container terminals"}
        bridge = assess_accounting_bridge(profile, {"classification": "port logistics", "tags": []})
        self.assertEqual(bridge["archetype"], "general")
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIsNone(bridge["content_investment_m"])


class VerifyAccountingBridgeEffectTests(unittest.TestCase):
    """Counterfactual verification: a forecast-applied bridge must move FCFF."""

    # Minimal valid bundle (cf. tests/risk/test_reliability_repairs.py), deliberately
    # WITHOUT capex_pct_revenue: build_fcff_forecast derives capex_pct from
    # actuals["capex"]/revenue only when that assumption is absent, so a fixed
    # capex_pct_revenue would mask the bridge's capex increment (delta 0).
    @staticmethod
    def _assumptions():
        return [
            {"assumption_id": "g", "metric": "revenue_growth", "values": [0.0], "provenance": "independent_forecast", "rationale": "g"},
            {"assumption_id": "m", "metric": "ebit_margin", "values": [0.2], "provenance": "independent_forecast", "rationale": "m"},
            {"assumption_id": "t", "metric": "cash_tax_rate", "values": [0.24], "provenance": "independent_forecast", "rationale": "t"},
            {"assumption_id": "d", "metric": "dep_amort_pct_revenue", "values": [0.05], "provenance": "independent_forecast", "rationale": "d"},
            {"assumption_id": "n", "metric": "nwc_pct_incremental_revenue", "values": [0.0], "provenance": "independent_forecast", "rationale": "n"},
            {"assumption_id": "s", "metric": "sbc_pct_revenue", "values": [0.0], "provenance": "independent_forecast", "rationale": "s"},
            {"assumption_id": "x", "metric": "share_dilution_pct", "values": [0.0], "provenance": "independent_forecast", "rationale": "x"},
        ]

    def _actuals(self, capex=200.0):
        return {
            "revenue": 10000.0,
            "operating_income": 2000.0,
            "cash_tax_rate": 0.24,
            "depreciation_amortization": 500.0,
            "capex": capex,
        }

    def _verify(self, content_investment_m, horizon=2):
        bridge = {"archetype": "streaming", "applies_to_forecast": True, "content_investment_m": content_investment_m}
        unadjusted = self._actuals()
        adjusted = apply_accounting_bridge_to_actuals(unadjusted, bridge)
        return verify_accounting_bridge_effect(
            unadjusted_actuals=unadjusted,
            adjusted_actuals=adjusted,
            bridge=bridge,
            assumptions=self._assumptions(),
            horizon=horizon,
        )

    def test_streaming_bridge_verified_and_lowers_fcff(self):
        result = self._verify(300.0)
        self.assertEqual(result["status"], "verified")
        self.assertTrue(result["applies_to_forecast"])
        self.assertLess(result["fcff_delta_year1"], 0.0)
        self.assertLess(result["fcff_delta_total"], 0.0)
        # Zero growth: -300 capex per year over a 2-year horizon.
        self.assertAlmostEqual(result["fcff_delta_year1"], -300.0, places=6)
        self.assertAlmostEqual(result["fcff_delta_total"], -600.0, places=6)

    def test_bridge_not_applying_is_not_applicable(self):
        bridge = {"archetype": "general", "applies_to_forecast": False, "content_investment_m": None}
        result = verify_accounting_bridge_effect(
            unadjusted_actuals=self._actuals(),
            adjusted_actuals=self._actuals(),
            bridge=bridge,
            assumptions=self._assumptions(),
            horizon=2,
        )
        self.assertEqual(result["status"], "not_applicable")
        self.assertIsNone(result["fcff_delta_year1"])
        self.assertIsNone(result["fcff_delta_total"])

    def test_unbuildable_forecast_is_not_comparable_not_crash(self):
        bridge = {"archetype": "streaming", "applies_to_forecast": True, "content_investment_m": 300.0}
        # Missing required anchors (revenue/operating_income/cash_tax_rate).
        result = verify_accounting_bridge_effect(
            unadjusted_actuals={"capex": 200.0},
            adjusted_actuals={"capex": 500.0},
            bridge=bridge,
            assumptions=self._assumptions(),
            horizon=2,
        )
        self.assertEqual(result["status"], "not_comparable")
        self.assertIsNone(result["fcff_delta_year1"])
        self.assertIsNone(result["fcff_delta_total"])

    def test_larger_content_investment_monotonically_lowers_fcff(self):
        small = self._verify(100.0)
        large = self._verify(300.0)
        self.assertEqual(small["status"], "verified")
        self.assertEqual(large["status"], "verified")
        self.assertLess(large["fcff_delta_year1"], small["fcff_delta_year1"])


if __name__ == "__main__":
    unittest.main()
