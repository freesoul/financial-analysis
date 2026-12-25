"""Milestone 7.3.6 orchestrator wiring tests: sourced segments, geography, and guidance evidence."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from invest.analysis.orchestrator import (
    _inline_geography_rows,
    _inline_segment_financials,
    _segment_decision,
    _select_inline_group,
)


class InlineSegmentWiringTests(unittest.TestCase):
    def _financial_package(self) -> dict:
        return {
            "fx_translation": {"reporting_per_valuation": 2.0},
            "company_inputs": {"annual_filing": {"report_date": "2025-11-28"}},
            "segment_financials": [
                {
                    "kind": "segment",
                    "axis": "srt:ProductOrServiceAxis",
                    "concept": "RevenueFromContractWithCustomerExcludingAssessedTax",
                    "period_end": "2025-11-28",
                    "reconciliation": {"status": "reconciled", "difference_m": 0.0},
                    "members": [
                        {"member_name": "Subscription", "value_m": 18000.0, "possible_subtotal": False},
                        {"member_name": "Product", "value_m": 3000.0, "possible_subtotal": False},
                    ],
                },
                {
                    "kind": "segment",
                    "axis": "us-gaap:StatementBusinessSegmentsAxis",
                    "concept": "RevenueFromContractWithCustomerExcludingAssessedTax",
                    "period_end": "2025-11-28",
                    "reconciliation": {"status": "reconciled", "difference_m": 0.0},
                    "members": [
                        {"member_name": "Digital Media", "value_m": 16000.0, "possible_subtotal": False},
                        {"member_name": "Digital Experience", "value_m": 5000.0, "possible_subtotal": False},
                    ],
                },
                {
                    "kind": "geography",
                    "axis": "srt:StatementGeographicalAxis",
                    "concept": "RevenueFromContractWithCustomerExcludingAssessedTax",
                    "period_end": "2025-11-28",
                    "reconciliation": {"status": "reconciled", "difference_m": 0.0},
                    "members": [
                        {"member_name": "United States", "value_m": 700.0, "possible_subtotal": False},
                        {"member_name": "Other Americas", "value_m": 100.0, "possible_subtotal": False},
                        {"member_name": "EMEA", "value_m": 200.0, "possible_subtotal": False},
                    ],
                },
            ],
            "geography_revenue": [
                {
                    "kind": "geography",
                    "axis": "srt:StatementGeographicalAxis",
                    "period_end": "2025-11-28",
                    "reconciliation": {"status": "reconciled", "difference_m": 0.0},
                    "members": [
                        {"member_name": "United States", "value_m": 700.0, "possible_subtotal": False},
                        {"member_name": "Other Americas", "value_m": 100.0, "possible_subtotal": False},
                        {"member_name": "EMEA", "value_m": 200.0, "possible_subtotal": False},
                    ],
                }
            ],
        }

    def test_business_segment_axis_preferred_over_product_mix(self):
        fp = self._financial_package()
        chosen = _select_inline_group(fp["segment_financials"], "segment")
        self.assertIn("businesssegment", chosen["group"]["axis"].lower())
        segments = _inline_segment_financials(fp)
        self.assertEqual(set(segments), {"Digital Media", "Digital Experience"})
        # Reporting currency millions converted to valuation currency using FX translation.
        self.assertAlmostEqual(segments["Digital Media"]["revenue"], 8000.0)
        self.assertEqual(segments["Digital Media"]["source"], "inline_xbrl_10k")

    def test_geography_rows_preserve_other_americas_and_period(self):
        rows = _inline_geography_rows(self._financial_package())
        by_name = {row["name"]: row for row in rows}
        self.assertEqual(set(by_name), {"United States", "Other Americas", "EMEA"})
        self.assertEqual(by_name["Other Americas"]["period"], "FY2025")
        self.assertEqual(sum(row["revenue"] for row in rows), 1000.0)

    def test_segment_decision_uses_normalized_names_and_period_aligned_revenue(self):
        classification = SimpleNamespace(
            segment_hints=[
                {"name": "cloud services", "business_model": "cloud"},
                {"name": "Devices", "business_model": "hardware"},
            ]
        )
        profile = {
            "archetype": "operating company",
            "actuals": {"revenue": 200.0},  # TTM, a different period from the annual segment split
            "segment_financials": {"cloud-services": {"revenue": 100.0}, "devices": {"revenue": 50.0}},
            "segment_consolidated_revenue": 150.0,
        }
        decision = _segment_decision(classification, profile)
        self.assertEqual(decision["approach"], "sum_of_the_parts")
        self.assertEqual(decision["reason"], "multi_segment_reconciled")
        self.assertEqual(decision["reconciliation"]["consolidated_revenue"], 150.0)
        self.assertEqual(decision["reconciliation"]["unallocated_revenue"], 0.0)


if __name__ == "__main__":
    unittest.main()
