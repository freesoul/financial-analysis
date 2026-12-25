"""Milestone 7.4 WP3/WP17 — red-flag purchase eligibility cannot be bypassed."""

from __future__ import annotations

import unittest

from invest.portfolio.eligibility import action_permissions
from invest.portfolio.security_assessment import _redflag_component


class RedFlagEligibilityTests(unittest.TestCase):
    def _assessment(self, red_flags):
        return {
            "issuer_id": "X",
            "status": "available",
            "components": {"red_flags": red_flags, "intrinsic_valuation": {"state": "available"}},
            "eligibility": {"valuation_available": True, "point_estimate_publishable": True, "manual_review_required": False},
            "expected_return_bounded": {"available": True, "expected_return": 0.12},
        }

    def test_blocked_purchase_eligibility_blocks_increase_and_optimization(self):
        perms = action_permissions(self._assessment({"state": "available", "purchase_eligibility": "blocked", "highest_severity": "critical"}))
        self.assertEqual(perms["actions"]["increase_existing_position"]["permission"], "blocked")
        self.assertEqual(perms["actions"]["open_new_position"]["permission"], "blocked")
        self.assertEqual(perms["actions"]["valuation_driven_optimization"]["permission"], "blocked")
        self.assertEqual(perms["actions"]["reduce_for_risk_management"]["permission"], "permitted")

    def test_unassessed_and_partial_red_flags_cannot_permit_purchase(self):
        for eligibility in ("unassessed", "insufficient_evidence", "partial_coverage", "manual_review"):
            perms = action_permissions(self._assessment({"state": "available", "purchase_eligibility": eligibility}))
            self.assertNotEqual(perms["actions"]["increase_existing_position"]["permission"], "permitted", eligibility)
            self.assertNotEqual(perms["actions"]["open_new_position"]["permission"], "permitted", eligibility)
            self.assertEqual(perms["actions"]["valuation_driven_optimization"]["permission"], "blocked", eligibility)

    def test_redflag_component_propagates_critical_findings_and_blocked_gate(self):
        item = {
            "coverage": {"overall": "fully_assessed"},
            "assessment": {"highest_severity": "high", "purchase_eligibility": "blocked", "actionable_count": 1},
            "findings": [{"rule_id": "GOV_1", "severity": "critical", "status": "serious", "statement": "fraud investigation"}],
        }
        component = _redflag_component(item)
        self.assertEqual(component["purchase_eligibility"], "blocked")
        self.assertTrue(component["critical"])
        self.assertEqual(component["critical"][0]["rule_id"], "GOV_1")
        perms = action_permissions(self._assessment(component))
        self.assertEqual(perms["actions"]["increase_existing_position"]["permission"], "blocked")

    def test_blocked_gate_without_findings_still_has_critical_gate(self):
        component = _redflag_component(
            {
                "coverage": {"overall": "fully_assessed"},
                "assessment": {"highest_severity": "critical", "purchase_eligibility": "blocked", "note": "fraud finding"},
                "findings": [],
            }
        )
        self.assertTrue(component["critical"])
        perms = action_permissions(self._assessment(component))
        self.assertEqual(perms["actions"]["open_new_position"]["permission"], "blocked")


if __name__ == "__main__":
    unittest.main()
