"""Tests for multi-archetype / segment classification and SOTP reconciliation (§4)."""

from __future__ import annotations

import unittest

from invest.errors import ValidationError
from invest.valuation.segments import (
    Segment,
    SegmentPlan,
    assess_segmentation,
    reconcile_segments_to_consolidated,
)


def _plan(segments, secondary=None, primary="operating company"):
    return SegmentPlan(primary_archetype=primary, secondary_archetypes=secondary or [], segments=segments)


class SegmentReconciliationTests(unittest.TestCase):
    def test_segments_below_consolidated_leave_unallocated_residual(self):
        plan = _plan([Segment("Cloud", revenue=600.0), Segment("Ads", revenue=300.0)])
        report = reconcile_segments_to_consolidated(plan, {"revenue": 1000.0})
        self.assertTrue(report["ok"])
        self.assertAlmostEqual(report["unallocated_revenue"], 100.0, places=6)

    def test_segments_exceeding_consolidated_is_rejected(self):
        plan = _plan([Segment("A", revenue=700.0), Segment("B", revenue=700.0)])
        with self.assertRaises(ValidationError) as ctx:
            reconcile_segments_to_consolidated(plan, {"revenue": 1000.0})
        self.assertIn("segment_revenue_exceeds_consolidated", str(ctx.exception))

    def test_shared_assets_double_count_rejected(self):
        plan = _plan([Segment("A", revenue=100.0, shared_asset_share=0.7), Segment("B", revenue=100.0, shared_asset_share=0.7)])
        with self.assertRaises(ValidationError) as ctx:
            reconcile_segments_to_consolidated(plan, {"revenue": 300.0})
        self.assertIn("shared_assets_double_counted", str(ctx.exception))


class SegmentationDecisionTests(unittest.TestCase):
    def test_single_business_uses_consolidated(self):
        plan = _plan([Segment("Only", revenue=1000.0)])
        decision = assess_segmentation(plan, {"revenue": 1000.0})
        self.assertEqual(decision["approach"], "consolidated")
        self.assertEqual(decision["reason"], "single_business")

    def test_multi_segment_drivers_only_are_placeholders_not_valued_parts(self):
        # WP3: revenue/EBITDA drivers alone never become SOTP part values.
        plan = _plan([Segment("Cloud", revenue=600.0, ebitda=200.0), Segment("Ads", revenue=300.0, ebitda=150.0)], secondary=["advertising"])
        decision = assess_segmentation(plan, {"revenue": 1000.0})
        self.assertEqual(decision["approach"], "sum_of_the_parts")  # legacy reporting decision preserved
        self.assertEqual(decision["valued_parts"], [])
        self.assertFalse(decision["sotp_valuation_ready"])
        self.assertEqual({entry["name"] for entry in decision["missing_parts"]}, {"Cloud", "Ads"})
        self.assertTrue(all(part.get("valued") is False for part in decision["parts"]))
        self.assertTrue(all(part["method"] == "segment_placeholder_requires_multiple" for part in decision["parts"]))

    def test_multi_segment_without_enough_drivers_uses_consolidated_with_limitation(self):
        plan = _plan([Segment("Cloud", revenue=600.0), Segment("Ads")], secondary=["advertising"])
        decision = assess_segmentation(plan, {"revenue": 1000.0})
        self.assertEqual(decision["approach"], "consolidated")
        self.assertEqual(decision["reason"], "insufficient_segment_evidence")
        self.assertTrue(decision["limitation"])

    def test_reconciliation_failure_falls_back_to_consolidated(self):
        plan = _plan([Segment("A", revenue=800.0, ebitda=100.0), Segment("B", revenue=800.0, ebitda=100.0)], secondary=["x"])
        decision = assess_segmentation(plan, {"revenue": 1000.0})
        self.assertEqual(decision["approach"], "consolidated")
        self.assertEqual(decision["reason"], "reconciliation_failed")
        self.assertIn("reconcile", decision["limitation"])


if __name__ == "__main__":
    unittest.main()
