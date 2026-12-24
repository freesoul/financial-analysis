"""Mechanism-level reconciliation tests (Milestone 7.2G review R1 follow-up).

The generic macro overlay and a researched dependency schedule must be reconciled per financial line so
that independent economic mechanisms are preserved and only genuinely overlapping mechanisms are
de-duplicated — never a winner-takes-all choice driven by an aggregate materiality threshold.
"""

from __future__ import annotations

import unittest

from invest.valuation.methods import reconcile_overlay_against_schedule

OVERLAY_REV = {"revenue_growth_shift_y1": -0.03, "revenue_growth_shift_y2": -0.02, "margin_shift_y1": -0.02, "margin_shift_y2": -0.01}


def _schedule(*lines):
    """lines: (name, year1_delta)."""
    return {"lines": {name: {"financial_line": name, "values": [float(delta)] * 5, "evidence_ids": ["E"]} for name, delta in lines}}


class MechanismReconciliationTests(unittest.TestCase):
    def test_oil_cost_plus_demand_are_independent_and_both_retained(self):
        # Overlay carries recession margin+revenue pressure; dependency carries fuel-cost (net_income) shock.
        # Fuel cost affects earnings line while the overlay's revenue shift is independent -> revenue retained,
        # margin overlap only if the dependency touches ebit/income. Here fuel hits net_income -> margin overlap.
        reconciled, meta = reconcile_overlay_against_schedule(OVERLAY_REV, _schedule(("net_income", -50.0)))
        # Net-income line overlaps the overlay margin channel; revenue channel is independent and retained.
        self.assertTrue(meta["overlay_margin_overlap"])
        self.assertFalse(meta["overlay_revenue_overlap"])
        self.assertIn("revenue_growth_shift_y1", reconciled)  # demand/revenue mechanism preserved
        self.assertNotIn("margin_shift_y1", reconciled)  # fuel/earnings overlap de-duplicated

    def test_two_estimates_same_fuel_shock_line_overlap(self):
        # Two estimates of the same shock map to the same line; the line is dependency-authoritative, the
        # overlay's overlapping (margin) channel is suppressed once, not counted twice.
        reconciled, meta = reconcile_overlay_against_schedule({"margin_shift_y1": -0.02}, _schedule(("ebit", -11.0)))
        self.assertTrue(meta["overlay_margin_overlap"])  # overlap detected once
        self.assertNotIn("margin_shift_y1", reconciled)

    def test_partial_overlap_removes_only_supported_component(self):
        reconciled, meta = reconcile_overlay_against_schedule(OVERLAY_REV, _schedule(("revenue", -20.0)))
        self.assertTrue(meta["overlay_revenue_overlap"])
        self.assertFalse(meta["overlay_margin_overlap"])
        self.assertNotIn("revenue_growth_shift_y1", reconciled)  # overlapping revenue removed
        self.assertIn("margin_shift_y1", reconciled)  # independent margin residual preserved

    def test_two_independent_causes_same_revenue_line_kept_together(self):
        # Dependency schedule already aggregates both independent revenue causes on the revenue line; the
        # overlay's generic revenue shift overlaps that line and is removed, but the dependency line itself
        # carries both causes (not split). The result preserves the combined researched revenue effect.
        schedule = _schedule(("revenue", -25.0))
        _reconciled, meta = reconcile_overlay_against_schedule(OVERLAY_REV, schedule)
        self.assertTrue(meta["overlay_revenue_overlap"])
        # The dependency line values are untouched by reconciliation (both causes retained in the schedule).
        self.assertEqual(schedule["lines"]["revenue"]["values"][0], -25.0)

    def test_opposing_effects_disjoint_lines_both_retained(self):
        # Positive margin overlay vs negative revenue dependency: opposite signs on disjoint lines -> both kept.
        reconciled, meta = reconcile_overlay_against_schedule({"margin_shift_y1": 0.01}, _schedule(("revenue", -30.0)))
        self.assertIn("margin_shift_y1", reconciled)  # positive margin retained
        self.assertEqual(meta["dependency_lines"], ["revenue"])  # negative revenue retained in schedule

    def test_material_dependency_plus_independent_negligible_dependency(self):
        # A large revenue dependency and a tiny net_income dependency: both are dependency lines; overlay
        # channels overlapping either are suppressed, but both dependency effects remain (negligible one too).
        schedule = _schedule(("revenue", -100.0), ("net_income", -0.5))
        _reconciled, meta = reconcile_overlay_against_schedule(OVERLAY_REV, schedule)
        self.assertIn("revenue", meta["dependency_lines"])
        self.assertIn("net_income", meta["dependency_lines"])
        # negligible effect is preserved in the schedule (materiality affects presentation, not existence).
        self.assertEqual(schedule["lines"]["net_income"]["values"][0], -0.5)

    def test_large_opposing_gross_effects_near_zero_net_are_preserved(self):
        # Two large opposing effects on the same line: the schedule sums to ~0 but each is preserved in inputs.
        schedule = {
            "lines": {
                "revenue": {
                    "financial_line": "revenue",
                    "values": [500.0, 500.0, 500.0, 500.0, 500.0],
                    "components": [{"cause": "demand_boom", "year1": 500.0}, {"cause": "price_war", "year1": -500.0}],
                }
            }
        }
        _reconciled, meta = reconcile_overlay_against_schedule(OVERLAY_REV, schedule)
        self.assertIn("revenue", meta["dependency_lines"])
        self.assertEqual(len(schedule["lines"]["revenue"]["components"]), 2)  # both gross effects preserved

    def test_no_threshold_discontinuity(self):
        # Behaviour must be continuous around the old 0.5% threshold: whether a dependency is "material"
        # never changes the reconciliation rule (line overlap is line overlap regardless of size).
        small = reconcile_overlay_against_schedule(OVERLAY_REV, _schedule(("revenue", -0.01)))
        large = reconcile_overlay_against_schedule(OVERLAY_REV, _schedule(("revenue", -100.0)))
        self.assertEqual(small[1]["overlay_revenue_overlap"], large[1]["overlay_revenue_overlap"])
        self.assertNotIn("revenue_growth_shift_y1", small[0])
        self.assertNotIn("revenue_growth_shift_y1", large[0])

    def test_disjoint_lines_no_suppression(self):
        # Dependency touches only a line the overlay does not (e.g. capex); nothing suppressed.
        reconciled, meta = reconcile_overlay_against_schedule(OVERLAY_REV, _schedule(("capex", -5.0)))
        self.assertEqual(reconciled, OVERLAY_REV)
        self.assertIn("independent", meta["overlap_resolution"])


if __name__ == "__main__":
    unittest.main()
