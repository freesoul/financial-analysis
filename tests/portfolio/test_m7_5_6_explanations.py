"""Milestone 7.5.6 WP7 — structured explanations in portfolio action permissions / security assessment."""

from __future__ import annotations

import unittest

from invest.analysis.eligibility import assess_eligibility
from invest.portfolio.eligibility import action_permissions
from invest.portfolio.security_assessment import build_security_assessment, market_baseline_assessment


def _clean_inputs(**overrides):
    base = {
        "evidence_count": 20,
        "research": {"business_model": {"classification": "software"}, "financial_position": {"facts": {"revenue": 100.0}}},
        "financial_data_quality": {
            "annual_filing": {"form": "10-K"},
            "interim_reconciliation": {"available": True, "source": "SEC companyfacts 10-Q bridge"},
            "annual_reconciliation": {"warnings": []},
        },
        "valuation": {"base_value_per_share": 100.0, "methods": [{"template_id": "consolidated_fcff_dcf"}]},
        "claims_bounds": {"point_estimate_refused": False, "claim_bounds_material": False},
        "economic_validation": {"revisions": []},
        "adversarial": {"material_challenges": []},
        "peers": {"baskets": {"core": {"adequate": True}}},
        "confidence": {"category_assessment": {"model_uncertainty": {"label": "medium"}, "financial_data_quality": {"label": "medium"}, "company_business_risk": {"label": "medium"}}},
        "stability": {"material_instability_detected": False, "primary_comparison": {"within_observed_range": True}},
        "provenance": {
            "actuals": {
                "revenue": 100.0,
                "operating_income": 20.0,
                "cash_and_equivalents": 10.0,
                "total_debt": 5.0,
                "diluted_shares": 10.0,
                "claim_statuses": {"cash_and_equivalents": "verified", "total_debt": "verified", "diluted_shares": "verified"},
            },
            "claims": {"bridge_conditional": False},
            "short_window_beta": False,
            "fx_ads_low_confidence": False,
            "newer_interim_filed": False,
        },
    }
    base.update(overrides)
    return base


GENUINE_HIGH = {
    "verdict": "challenged",
    "material_challenges": [
        {
            "assumption_metric": "revenue_growth",
            "severity": "high",
            "challenge": "Revenue rising about 65% from the $471.1 billion base over five years implies 20% year-one growth versus 5% historical growth, requiring $72.4bn incremental revenue without quantified demand or capacity support.",  # noqa: E501
            "mechanism_flaw": "Investment alone does not establish demand; growth and cash conversion would be overstated inconsistent with capacity.",
            "suggested_review": "Reconcile the base period and test demand/capacity scenarios.",
            "evidence_ids": ["E1"],
        }
    ],
}


def _blocked_eligibility() -> dict:
    return assess_eligibility(
        **_clean_inputs(adversarial=GENUINE_HIGH),
        evidence_by_id={"E1": {"evidence_id": "E1"}},
        assumptions={"revenue_cumulative_5y_pct": 0.65},
        actuals={"revenue_m": 471098.0},
    )


class ActionPermissionExplanationTests(unittest.TestCase):
    def test_blocked_actions_carry_structured_reasons_alongside_strings(self):
        eligibility = _blocked_eligibility()
        assessment = {
            "issuer_id": "X",
            "status": "available",
            "components": {"red_flags": {"state": "available", "purchase_eligibility": "eligible", "critical": []}},
            "eligibility": eligibility,
            "expected_return_bounded": {"available": True, "expected_return": 0.12},
        }
        perms = action_permissions(assessment)
        for action in ("increase_existing_position", "open_new_position", "valuation_driven_optimization"):
            perm = perms["actions"][action]
            self.assertTrue(perm["reason"], action)
            self.assertIn("blocker_explanations", perm, action)
            self.assertIn("minimum_additional_evidence", perm, action)
            codes = [b["code"] for b in perm["blocker_explanations"]]
            self.assertTrue(
                any(code.startswith(("adversarial_blocking_high", "adversarial_credible_unresolved", "adversarial_high_challenges")) for code in codes),
                (action, codes),
            )
            self.assertTrue(perm["minimum_additional_evidence"], action)
        self.assertEqual(perms["actions"]["reduce_for_risk_management"]["permission"], "permitted")
        self.assertTrue(perms["blocker_explanations"])
        self.assertTrue(perms["minimum_additional_evidence"])

    def test_security_assessment_carries_explanations(self):
        eligibility = _blocked_eligibility()
        analysis = {
            "ticker": "TEST",
            "eligibility": eligibility,
            "valuation": {"base_value_per_share": 100.0, "methods": [{"template_id": "consolidated_fcff_dcf", "outputs": {"value_per_share": 100.0}}]},
            "market": {"price": 90.0},
            "confidence": eligibility.get("confidence") or {},
        }
        assessment = build_security_assessment({"issuer_id": "X", "ticker": "TEST"}, analysis)
        self.assertTrue(assessment["eligibility"]["blocker_explanations"])
        self.assertIn("decision_dimensions", assessment["eligibility"])
        self.assertTrue(assessment["blocker_explanations"])
        self.assertEqual(
            assessment["eligibility"]["blocker_explanations"][0]["code"],
            assessment["blocker_explanations"][0]["code"],
        )

    def test_market_baseline_assessment_has_structured_blocker(self):
        assessment = market_baseline_assessment({"issuer_id": "Y"}, [], baseline_return=0.05, base_currency="EUR", reason="no analysis")
        blockers = assessment["eligibility"]["blocker_explanations"]
        self.assertEqual(blockers[0]["category"], "evidence_gap")
        self.assertTrue(blockers[0]["minimum_additional_evidence"])
        self.assertIn("allocation_eligibility", assessment["decision_dimensions"])


if __name__ == "__main__":
    unittest.main()
