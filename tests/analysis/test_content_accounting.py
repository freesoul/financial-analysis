"""Offline annual content and intangible table extraction and bridge tests."""

import unittest

from invest.analysis.accounting import apply_accounting_bridge_to_actuals, assess_accounting_bridge, verify_accounting_bridge_effect
from invest.analysis.financials import _apply_accounting_observations, _extract_accounting_tables
from tests.analysis.test_accounting_bridge import VerifyAccountingBridgeEffectTests


class ContentAccountingTests(unittest.TestCase):
    def extract(self, rows, unit="In thousands", heading="Content assets", da=500.0):
        text = f"""<h2>{heading} ({unit})</h2><table>
        <tr><th>Year ended December 31</th><th>2025</th><th>2024</th></tr>{rows}</table>"""
        result = _extract_accounting_tables(text, "2025-12-31", "USD", "10-K accession")
        actuals = {"revenue": 10000.0, "operating_income": 2000.0, "cash_tax_rate": 0.24, "capex": 200.0, "depreciation_amortization": da}
        _apply_accounting_observations(actuals, result, "2025-12-31")
        return actuals, result

    def bridge(self, actuals):
        return assess_accounting_bridge({"actuals": actuals}, canonical_archetype="media_streaming")

    def test_extracted_additions_without_cash_reconciliation_refuse(self):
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
        self.assertFalse(bridge["reconciled"])
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIsNone(bridge["content_investment_m"])
        self.assertIn("cash payments for content not found", bridge["limitation"])
        self.assertIn("change in content liabilities not found", bridge["limitation"])
        self.assertIn("affirmative overlap evidence", bridge["limitation"])
        self.assertNotIn("content_amortization_included_in_da", actuals)
        self.assertNotIn("content_cash_investment_excluded_from_capex", actuals)
        # No fabricated capex addition.
        self.assertEqual(apply_accounting_bridge_to_actuals(actuals, bridge), actuals)

    def test_same_table_does_not_establish_overlap(self):
        actuals, _ = self.extract(
            "<tr><td>Depreciation and amortization</td><td>6,000,000</td><td>5,800,000</td></tr>"
            "<tr><td>Amortization of content assets</td><td>3,000,000</td><td>2,900,000</td></tr>"
            "<tr><td>Capital expenditures</td><td>200,000</td><td>180,000</td></tr>"
            "<tr><td>Additions to content assets</td><td>4,235,454</td><td>4,002,744</td></tr>"
            "<tr><td>Increase in content liabilities</td><td>1,000,000</td><td>900,000</td></tr>"
            "<tr><td>Cash payments for content</td><td>3,235,454</td><td>3,102,744</td></tr>",
            heading="Consolidated Statements of Cash Flows",
        )
        self.assertAlmostEqual(actuals["content_production"], 4235.454)
        self.assertAlmostEqual(actuals["content_amortization"], 3000)
        self.assertAlmostEqual(actuals["content_liability_change"], 1000)
        self.assertAlmostEqual(actuals["content_cash_payments"], 3235.454)
        self.assertNotIn("content_amortization_included_in_da", actuals)
        self.assertNotIn("content_cash_investment_excluded_from_capex", actuals)
        # Reported D&A already includes content amortization; PP&E capex is far below content spend.
        actuals["depreciation_amortization"] = 6000.0
        bridge = self.bridge(actuals)
        self.assertTrue(bridge["reconciled"])
        self.assertFalse(bridge["applies_to_forecast"])

    def test_extraction_without_overlap_structure_leaves_flags_absent(self):
        actuals, _ = self.extract(
            "<tr><td>Amortization of content assets</td><td>3,000,000</td><td>2,900,000</td></tr>"
            "<tr><td>Cash payments for content</td><td>3,235,454</td><td>3,102,744</td></tr>"
            "<tr><td>Additions to content assets</td><td>4,235,454</td><td>4,002,744</td></tr>"
            "<tr><td>Increase in content liabilities</td><td>1,000,000</td><td>900,000</td></tr>"
        )
        self.assertNotIn("content_amortization_included_in_da", actuals)
        self.assertNotIn("content_cash_investment_excluded_from_capex", actuals)
        actuals["depreciation_amortization"] = 6000.0
        bridge = self.bridge(actuals)
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIn("affirmative overlap evidence", bridge["limitation"])
        self.assertEqual(apply_accounting_bridge_to_actuals(actuals, bridge), actuals)

    def test_extraction_capex_label_including_content_does_not_assert_exclusion(self):
        actuals, _ = self.extract(
            "<tr><td>Depreciation and amortization</td><td>6,000,000</td><td>5,800,000</td></tr>"
            "<tr><td>Amortization of content assets</td><td>3,000,000</td><td>2,900,000</td></tr>"
            "<tr><td>Capital expenditures including content</td><td>3,435,454</td><td>3,282,744</td></tr>"
            "<tr><td>Additions to content assets</td><td>4,235,454</td><td>4,002,744</td></tr>"
            "<tr><td>Increase in content liabilities</td><td>1,000,000</td><td>900,000</td></tr>"
            "<tr><td>Cash payments for content</td><td>3,235,454</td><td>3,102,744</td></tr>",
            heading="Consolidated Statements of Cash Flows",
        )
        self.assertNotIn("content_amortization_included_in_da", actuals)
        self.assertNotIn("content_cash_investment_excluded_from_capex", actuals)
        actuals["depreciation_amortization"] = 6000.0
        bridge = self.bridge(actuals)
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIn("content_cash_investment_excluded_from_capex", bridge["limitation"])

    def test_extraction_recognizes_explicit_content_inclusion_and_exclusion_labels(self):
        actuals, _ = self.extract(
            "<tr><td>Depreciation and amortization including content</td><td>6,000,000</td><td>5,800,000</td></tr>"
            "<tr><td>Amortization of content assets</td><td>3,000,000</td><td>2,900,000</td></tr>"
            "<tr><td>Capital expenditures excluding content</td><td>200,000</td><td>180,000</td></tr>"
            "<tr><td>Additions to content assets</td><td>4,235,454</td><td>4,002,744</td></tr>"
            "<tr><td>Increase in content liabilities</td><td>1,000,000</td><td>900,000</td></tr>"
            "<tr><td>Cash payments for content</td><td>3,235,454</td><td>3,102,744</td></tr>",
            heading="Consolidated Statements of Cash Flows",
            da=6000.0,
        )
        self.assertTrue(actuals["content_amortization_included_in_da"])
        self.assertTrue(actuals["content_cash_investment_excluded_from_capex"])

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

    def test_reconciliation_uses_liability_movement_not_amortization(self):
        actuals = {
            "content_production": 100.0,
            "content_amortization": 60.0,
            "content_liability_change": 10.0,
            "content_cash_payments": 90.0,
            "depreciation_amortization": 200.0,
            "capex": 70.0,
            "content_amortization_included_in_da": True,
            "content_cash_investment_excluded_from_capex": True,
        }
        bridge = self.bridge(actuals)
        self.assertTrue(bridge["reconciled"])
        self.assertTrue(bridge["applies_to_forecast"])
        self.assertEqual(bridge["content_investment_m"], 90.0)
        self.assertEqual(bridge["detail"]["expected_cash_paid_m"], 90.0)
        self.assertEqual(bridge["detail"]["reconciliation_discrepancy_m"], 0.0)

    def test_inconsistent_cash_bridge_is_refused(self):
        actuals = {
            "content_production": 100.0,
            "content_amortization": 60.0,
            "content_liability_change": 10.0,
            "content_cash_payments": 50.0,
            "depreciation_amortization": 200.0,
            "capex": 70.0,
            "content_amortization_included_in_da": True,
            "content_cash_investment_excluded_from_capex": True,
        }
        bridge = self.bridge(actuals)
        self.assertFalse(bridge["reconciled"])
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIn("discrepancy", bridge["limitation"])
        self.assertTrue(any("reconciliation discrepancy" in reason for reason in bridge["missing_observations"]))

    def test_amortization_overlap_with_da_must_be_established(self):
        actuals = {
            "content_production": 100.0,
            "content_amortization": 60.0,
            "content_liability_change": 10.0,
            "content_cash_payments": 90.0,
            "depreciation_amortization": 50.0,
            "capex": 70.0,
            "content_amortization_included_in_da": True,
            "content_cash_investment_excluded_from_capex": True,
        }
        bridge = self.bridge(actuals)
        self.assertTrue(bridge["reconciled"])
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIsNone(bridge["content_investment_m"])
        self.assertIn("exceeds reported depreciation & amortization", bridge["limitation"])

        actuals.pop("depreciation_amortization")
        bridge = self.bridge(actuals)
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIn("depreciation & amortization required", bridge["limitation"])

    def test_identified_cash_adjustments_enter_identity(self):
        actuals = {
            "content_production": 100.0,
            "content_amortization": 60.0,
            "content_liability_change": 10.0,
            "content_cash_payments": 95.0,
            "content_other_cash_adjustments": 5.0,
            "depreciation_amortization": 200.0,
            "capex": 70.0,
            "content_amortization_included_in_da": True,
            "content_cash_investment_excluded_from_capex": True,
        }
        bridge = self.bridge(actuals)
        self.assertTrue(bridge["reconciled"])
        self.assertTrue(bridge["applies_to_forecast"])
        self.assertEqual(bridge["detail"]["expected_cash_paid_m"], 95.0)

    def test_capex_that_may_already_contain_content_refuses(self):
        actuals = {
            "content_production": 100.0,
            "content_amortization": 60.0,
            "content_liability_change": 10.0,
            "content_cash_payments": 90.0,
            "depreciation_amortization": 200.0,
            "capex": 150.0,
            "content_amortization_included_in_da": True,
            "content_cash_investment_excluded_from_capex": True,
        }
        bridge = self.bridge(actuals)
        self.assertTrue(bridge["reconciled"])
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIsNone(bridge["content_investment_m"])
        self.assertIn("may already include content cash investment", bridge["limitation"])

    def test_declared_content_liabilities_in_nwc_refuses(self):
        actuals = {
            "content_production": 100.0,
            "content_amortization": 60.0,
            "content_liability_change": 10.0,
            "content_cash_payments": 90.0,
            "depreciation_amortization": 200.0,
            "capex": 70.0,
            "forecast_nwc_includes_content_liabilities": True,
            "content_amortization_included_in_da": True,
            "content_cash_investment_excluded_from_capex": True,
        }
        bridge = self.bridge(actuals)
        self.assertTrue(bridge["reconciled"])
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIn("already included in forecast working capital", bridge["limitation"])

    def test_applied_bridge_uses_cash_basis_and_moves_fcff(self):
        actuals = {
            "revenue": 1000.0,
            "operating_income": 200.0,
            "cash_tax_rate": 0.24,
            "depreciation_amortization": 200.0,
            "capex": 70.0,
            "content_production": 100.0,
            "content_amortization": 60.0,
            "content_liability_change": 10.0,
            "content_cash_payments": 90.0,
            "content_amortization_included_in_da": True,
            "content_cash_investment_excluded_from_capex": True,
        }
        bridge = self.bridge(actuals)
        self.assertEqual(bridge["content_investment_m"], 90.0)
        self.assertNotEqual(bridge["content_investment_m"], actuals["content_production"] - actuals["content_amortization"])
        adjusted = apply_accounting_bridge_to_actuals(actuals, bridge)
        self.assertAlmostEqual(adjusted["capex"], 160.0)
        self.assertEqual(adjusted["depreciation_amortization"], 200.0)
        assumptions = VerifyAccountingBridgeEffectTests._assumptions()
        for row in assumptions:
            if row["metric"] == "dep_amort_pct_revenue":
                # 20% x 1000 = 200, so forecast D&A includes the 60 of content amortization.
                row["values"] = [0.20]
        verification = verify_accounting_bridge_effect(
            unadjusted_actuals=actuals,
            adjusted_actuals=adjusted,
            bridge=bridge,
            assumptions=assumptions,
            horizon=2,
        )
        self.assertEqual(verification["status"], "verified")
        self.assertTrue(verification["d_and_a_overlap_established"])
        self.assertAlmostEqual(verification["fcff_delta_year1"], -90.0)
        self.assertAlmostEqual(verification["fcff_delta_total"], -180.0)

        # A forecast D&A basis that excludes content amortization (5% x 1000 = 50 < 60) must be refused.
        excluded_da = verify_accounting_bridge_effect(
            unadjusted_actuals=actuals,
            adjusted_actuals=adjusted,
            bridge=bridge,
            assumptions=VerifyAccountingBridgeEffectTests._assumptions(),
            horizon=2,
        )
        self.assertEqual(excluded_da["status"], "verification_failed")
        self.assertFalse(excluded_da["d_and_a_overlap_established"])
        self.assertIn("below content amortization", excluded_da["note"])

    def test_software_is_disclosed_without_double_count(self):
        actuals, _ = self.extract("<tr><td>Capitalized software additions</td><td>300000</td><td>200000</td></tr><tr><td>Amortization of intangible assets</td><td>100000</td><td>90000</td></tr>")
        self.assertEqual(actuals["software_additions"], 300)
        self.assertEqual(actuals["software_amortization"], 100)
        actuals["capex_intangible"] = 300
        bridge = assess_accounting_bridge({"actuals": actuals}, canonical_archetype="software_saas")
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertEqual(apply_accounting_bridge_to_actuals(actuals, bridge)["capex"], 200)
        self.assertEqual(bridge["detail"]["determination"], "no_incremental_adjustment_already_in_capex_intangible")
        self.assertIsNone(bridge["limitation"])

    def test_nflx_like_inline_values_produce_specific_refusal(self):
        """Real NFLX-shape inputs: additions/change/amortization are present, but no independent
        cash-paid concept exists and content amortization sits outside the reported D&A line."""
        actuals = {
            "revenue": 45183.036,
            "operating_income": 6853.2,
            "cash_tax_rate": 0.24,
            "capex": 688.220,
            "depreciation_amortization": 333.389,
            "content_production": 17096.617,
            "content_amortization": 16422.166,
            "content_liability_change": -610.838,
            "content_cash_derived_from_additions": 17707.455,
            "content_amortization_included_in_da": False,
            "content_assets": 32778.392,
            "content_assets_noncurrent": 32778.392,
            "content_liabilities": 5664.330,
            "content_liabilities_current": 4084.854,
            "content_liabilities_noncurrent": 1579.476,
            "content_liability_balance_change": -510.157,
            "content_asset_rollforward_residual": -348.521,
            "purchase_obligations": 24039.228,
            "purchase_obligations_unrecognized": 18400.0,
            "_inline_xbrl_search": {"searched": True, "form": "10-K", "accession": "acc-nflx", "accounting_keys": ["content_production"]},
        }
        bridge = self.bridge(actuals)
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIsNone(bridge["content_investment_m"])
        self.assertIn("cash payments for content not found", bridge["limitation"])
        self.assertIn("no independently tagged cash-paid concept", bridge["limitation"])
        self.assertIn("exceeds reported depreciation & amortization", bridge["limitation"])
        self.assertIn("declared not to be included", bridge["limitation"])
        detail = bridge["detail"]
        self.assertAlmostEqual(detail["content_assets_m"], 32778.392)
        self.assertAlmostEqual(detail["content_liability_balance_change_m"], -510.157)
        self.assertAlmostEqual(detail["purchase_obligations_m"], 24039.228)
        self.assertAlmostEqual(detail["content_cash_derived_from_additions_m"], 17707.455)
        self.assertEqual(apply_accounting_bridge_to_actuals(actuals, bridge), actuals)
