"""Offline annual content and intangible table extraction and bridge tests."""

import unittest

from invest.analysis.accounting import apply_accounting_bridge_to_actuals, assess_accounting_bridge, verify_accounting_bridge_effect
from invest.analysis.financials import _apply_accounting_observations, _extract_accounting_tables
from tests.analysis.test_accounting_bridge import VerifyAccountingBridgeEffectTests


class ContentAccountingTests(unittest.TestCase):
    def extract(self, rows, unit="In thousands"):
        text = f"""<h2>Content assets ({unit})</h2><table>
        <tr><th>Year ended December 31</th><th>2025</th><th>2024</th></tr>{rows}</table>"""
        result = _extract_accounting_tables(text, "2025-12-31", "USD", "10-K accession")
        actuals = {"revenue": 10000.0, "operating_income": 2000.0, "cash_tax_rate": 0.24, "capex": 200.0, "depreciation_amortization": 500.0}
        _apply_accounting_observations(actuals, result, "2025-12-31")
        return actuals, result

    def bridge(self, actuals):
        return assess_accounting_bridge({"actuals": actuals}, canonical_archetype="media_streaming")

    def test_extract_and_apply_proxy_with_counterfactual(self):
        actuals, result = self.extract(
            "<tr><td>Additions to content assets</td><td>4,235,454</td><td>4,002,744</td></tr><tr><td>Amortization of content assets</td><td>3,000,000</td><td>2,900,000</td></tr>"
        )
        self.assertAlmostEqual(actuals["content_production"], 4235.454)
        self.assertEqual(actuals["content_amortization"], 3000)
        obs = result["observations"][0]
        self.assertEqual(obs["period_end"], "2025-12-31")
        self.assertEqual(obs["columns"][1]["value_m"], 4002.744)
        self.assertIn("table 1 row 2", obs["locator"])
        bridge = self.bridge(actuals)
        self.assertTrue(bridge["applies_to_forecast"])
        self.assertFalse(bridge["reconciled"])
        adjusted = apply_accounting_bridge_to_actuals(actuals, bridge)
        self.assertEqual(adjusted["depreciation_amortization"], 500)
        self.assertAlmostEqual(adjusted["capex"], 1435.454)
        verification = verify_accounting_bridge_effect(unadjusted_actuals=actuals, adjusted_actuals=adjusted, bridge=bridge, assumptions=VerifyAccountingBridgeEffectTests._assumptions(), horizon=2)
        self.assertEqual(verification["status"], "verified")
        self.assertLess(verification["fcff_delta_year1"], 0)

    def test_missing_units_and_additions(self):
        rows = "<tr><td>Additions to content assets</td><td>4000</td><td>3000</td></tr><tr><td>Amortization of content assets</td><td>2000</td><td>1000</td></tr>"
        actuals, _ = self.extract(rows, "")
        self.assertNotIn("content_production", actuals)
        bridge = self.bridge(actuals)
        self.assertIn("units", bridge["limitation"])
        verify = verify_accounting_bridge_effect(unadjusted_actuals=actuals, adjusted_actuals=actuals, bridge=bridge, assumptions=[], horizon=1)
        self.assertEqual(verify["missing_observations"], bridge["missing_observations"])
        actuals, _ = self.extract("<tr><td>Amortization of content assets</td><td>2000</td><td>1000</td></tr>")
        self.assertIn("content additions", self.bridge(actuals)["limitation"])

    def test_liability_change_not_absolute_cash(self):
        actuals, _ = self.extract("<tr><td>Change in content liabilities</td><td>2000</td><td>1000</td></tr>")
        bridge = self.bridge(actuals)
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIn("cash payments for content not found", bridge["missing_observations"])

    def test_reconciliation_and_discrepancy(self):
        actuals = {"content_production": 100, "content_amortization": 60, "content_liability_change": 10, "content_cash_payments": 30, "content_cash_additions": 25}
        bridge = self.bridge(actuals)
        self.assertTrue(bridge["reconciled"])
        self.assertEqual(bridge["content_investment_m"], 25)
        actuals["content_cash_payments"] = 50
        bridge = self.bridge(actuals)
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIn("discrepancy", bridge["limitation"])

    def test_software_is_disclosed_without_double_count(self):
        actuals, _ = self.extract("<tr><td>Capitalized software additions</td><td>300000</td><td>200000</td></tr><tr><td>Amortization of intangible assets</td><td>100000</td><td>90000</td></tr>")
        self.assertEqual(actuals["software_additions"], 300)
        self.assertEqual(actuals["software_amortization"], 100)
        actuals["capex_intangible"] = 300
        bridge = assess_accounting_bridge({"actuals": actuals}, canonical_archetype="software_saas")
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertEqual(apply_accounting_bridge_to_actuals(actuals, bridge)["capex"], 200)
