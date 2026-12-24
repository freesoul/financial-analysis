"""Accounting-bridge tests (Milestone 7.2G Package I / review #2).

Industry investment must reach the FCFF base where supported, and where it cannot be reconstructed the
valuation reliability must be explicitly limited (never merely warned, never fabricated).
"""

from __future__ import annotations

import unittest

from invest.analysis.accounting import apply_accounting_bridge_to_actuals, assess_accounting_bridge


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


if __name__ == "__main__":
    unittest.main()
