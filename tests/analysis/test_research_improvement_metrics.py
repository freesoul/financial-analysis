"""Focused tests for period-compatible financial metrics and SIC sector classification."""

import unittest

from invest.analysis.acquisition import _sector_from_sic
from invest.analysis.financial_reconciliation import _derive_tax_rate_anchors
from invest.company.analysis import _financial_metrics


class FinancialMetricPeriodTests(unittest.TestCase):
    def test_operating_margin_is_reported_when_periods_match(self):
        facts = {
            "revenue": 1000.0,
            "operating_income": 300.0,
            "net_income": 220.0,
            "operating_cash_flow": 260.0,
            "capex": 60.0,
            "_metric_periods": {"revenue": "ttm", "operating_income": "ttm", "net_income": "ttm", "operating_cash_flow": "ttm", "capex": "ttm"},
        }
        metrics = _financial_metrics(facts)
        self.assertAlmostEqual(metrics["operating_margin"], 0.30)
        self.assertAlmostEqual(metrics["fcf_margin"], 0.20)

    def test_mixed_period_ratios_are_suppressed_with_reason(self):
        facts = {
            "revenue": 1000.0,
            "operating_income": 300.0,
            "net_income": 220.0,
            "operating_cash_flow": 260.0,
            "capex": 60.0,
            "_metric_periods": {"revenue": "ttm", "operating_income": "annual", "net_income": "annual", "operating_cash_flow": "annual", "capex": "annual"},
        }
        metrics = _financial_metrics(facts)
        self.assertIsNone(metrics["operating_margin"])
        self.assertIn("different periods", metrics["operating_margin_suppressed_reason"])
        self.assertIsNone(metrics["net_margin"])
        self.assertIsNone(metrics["fcf_margin"])
        self.assertIn("different periods", metrics["fcf_margin_suppressed_reason"])

    def test_cash_tax_rate_basis_uses_same_period_cash_taxes(self):
        target = {
            "net_income": 700.0,
            "pretax_income": 900.0,
            "income_tax_expense": 200.0,
            "cash_taxes_paid": 180.0,
        }
        recovery = {}
        _derive_tax_rate_anchors({"actuals": target}, recovery)
        self.assertAlmostEqual(target["cash_tax_rate"], 0.2)
        self.assertEqual(target["cash_tax_rate_basis"], "cash_taxes_paid_over_pretax_income")
        self.assertEqual(target["cash_tax_rate_inputs"]["numerator_field"], "cash_taxes_paid")


class SectorClassificationTests(unittest.TestCase):
    def test_software_sic_code_maps_to_technology(self):
        self.assertEqual(_sector_from_sic("7372", "Services-Prepackaged Software"), "Technology")
        self.assertEqual(_sector_from_sic("7372", ""), "Technology")

    def test_other_divisions_still_map(self):
        self.assertEqual(_sector_from_sic("2834", "Pharmaceutical Preparations"), "Healthcare")
        self.assertEqual(_sector_from_sic("1311", "Crude Petroleum and Natural Gas"), "Energy")
        self.assertEqual(_sector_from_sic("6022", "State Commercial Banks"), "Financial Services")


if __name__ == "__main__":
    unittest.main()
