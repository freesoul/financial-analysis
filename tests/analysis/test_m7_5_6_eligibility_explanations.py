"""Milestone 7.5.6 WP7 — structured eligibility explanations and distinct decision dimensions."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from invest.analysis.eligibility import assess_eligibility
from invest.portfolio.expected_returns import valuation_publication
from invest.valuation.methods import build_frozen_valuation_payload

ALLOWED_CATEGORIES = {
    "evidence_gap",
    "claim_uncertainty",
    "model_uncertainty",
    "intrinsic_valuation",
    "expected_return",
    "risk_governance",
    "manual_review",
    "peer_coverage",
    "redflag_coverage",
    "forecast_disagreement",
    "other",
}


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


class StructuredExplanationTests(unittest.TestCase):
    def _assert_well_formed(self, result):
        for blocker in result["blocker_explanations"]:
            self.assertIn(blocker["category"], ALLOWED_CATEGORIES, blocker)
            self.assertTrue(blocker["code"])
            self.assertTrue(blocker["summary"])
            self.assertTrue(blocker["why_it_blocks"])
            self.assertTrue(blocker["minimum_additional_evidence"], blocker)
            self.assertTrue(blocker["affected_decisions"], blocker)
        dims = result["decision_dimensions"]
        for key in ("publication_decision", "risk_and_manual_review", "expected_return_availability", "allocation_eligibility"):
            self.assertIn(key, dims)
        # Existing keys remain intact.
        for key in ("flags", "basis", "definitions", "analytical_blockers", "eligible_for_valuation_driven_allocation"):
            self.assertIn(key, result)

    def test_clean_base_has_no_blockers_and_distinct_dimensions(self):
        result = assess_eligibility(**_clean_inputs())
        self._assert_well_formed(result)
        self.assertEqual(result["blocker_explanations"], [])
        self.assertTrue(result["eligible_for_valuation_driven_allocation"])
        self.assertEqual(result["decision_dimensions"]["publication_decision"]["status"], "publishable")
        self.assertEqual(result["decision_dimensions"]["expected_return_availability"]["status"], "publishable_valuation_available")
        self.assertFalse(result["decision_dimensions"]["risk_and_manual_review"]["manual_review_required"])

    def test_domain_signoff_blocks_publication_without_hiding_calculation(self):
        inputs = _clean_inputs()
        inputs["valuation"]["domain_signoff_outstanding"] = True
        result = assess_eligibility(**inputs)
        self._assert_well_formed(result)
        self.assertTrue(result["diagnostic_value_available"])
        self.assertFalse(result["point_estimate_publishable"])
        self.assertFalse(result["eligible_for_valuation_driven_allocation"])
        self.assertIn("domain_signoff_outstanding", {row["code"] for row in result["blocker_explanations"]})

    def test_domain_signoff_blocks_freeze_and_cached_affirmative_flag(self):
        profile = {"ticker": "EXAMPLE", "name": "Example", "valuation_currency": "USD", "price": 90.0}
        valuation = {
            "base_value_per_share": 100.0,
            "base_equity_value": 500.0,
            "domain_signoff_outstanding": True,
            "scenarios": {"base": {"value_per_share": 100.0}},
            "methods": [{"template_id": "reit_nav_affo", "outputs": {"value_per_share": 100.0}}],
        }
        frozen = build_frozen_valuation_payload(profile, valuation, datetime(2026, 12, 1, tzinfo=UTC))
        self.assertIsNone(frozen["base_value_per_share"])
        self.assertIsNone(frozen["base_equity_value"])
        self.assertEqual(frozen["scenario_values"], {})
        self.assertEqual(frozen["method_values"], [])
        self.assertEqual(frozen["withhold_reasons"], ["domain_signoff_outstanding"])
        publication = valuation_publication({"valuation": valuation, "eligibility": {"point_estimate_publishable": True}})
        self.assertFalse(publication["publishable"])
        self.assertEqual(publication["calculation_status"], "diagnostic_calculation")
        self.assertIn("domain_signoff_outstanding", publication["typed_reasons"])

    def test_adversarial_blocker_is_structured_and_publication_stays_distinct(self):
        # Genuine blocking high = excerpt-backed material conflict (plan volume above certified
        # capacity), not a quantified sensitivity alone.
        adversarial = {
            "verdict": "challenged",
            "material_challenges": [
                {
                    "assumption_metric": "revenue_growth",
                    "severity": "high",
                    "challenge": "The plan sells 120,000 units against 70,000 units of funded certified capacity.",
                    "mechanism_flaw": "A second line has no funding and cannot clear mandatory validation; orders cannot be outsourced under qualification terms.",
                    "suggested_review": "Reconcile shipments to certified capacity.",
                    "evidence_ids": ["EV_CAP", "EV_PLAN"],
                }
            ],
        }
        result = assess_eligibility(
            **_clean_inputs(adversarial=adversarial),
            evidence_by_id={
                "EV_CAP": {"evidence_id": "EV_CAP", "excerpt": "Certified output is limited to 70,000 saleable units. No contract manufacturing is permitted."},
                "EV_PLAN": {"evidence_id": "EV_PLAN", "excerpt": "Plan shipments are 120,000 units; no alternate source is funded."},
            },
            assumptions={"shipments_units": 120000, "revenue_m": 480.0},
            actuals={"certified_capacity_units": 70000},
        )
        self._assert_well_formed(result)
        blockers = [b for b in result["blocker_explanations"] if b["code"].startswith("adversarial_blocking_high")]
        self.assertEqual(len(blockers), 1)
        self.assertEqual(blockers[0]["category"], "model_uncertainty")
        minimum = blockers[0]["minimum_additional_evidence"]
        self.assertEqual(len(minimum), 1)
        self.assertEqual(minimum[0]["assumption_metric"], "revenue_growth")
        self.assertEqual(minimum[0]["effective_severity"], "high")
        self.assertEqual(minimum[0]["suggested_review"], "Reconcile shipments to certified capacity.")
        self.assertIn("basis_summary", minimum[0])
        # Publication and allocation are distinct: the valuation stays publishable while allocation is blocked.
        self.assertEqual(result["decision_dimensions"]["publication_decision"]["status"], "publishable")
        self.assertFalse(result["decision_dimensions"]["allocation_eligibility"]["eligible_for_valuation_driven_allocation"])
        self.assertTrue(result["decision_dimensions"]["risk_and_manual_review"]["manual_review_required"])
        self.assertIn(blockers[0]["code"], result["decision_dimensions"]["allocation_eligibility"]["blocking_codes"])

    def test_claim_blocker_names_exact_unresolved_items(self):
        result = assess_eligibility(**_clean_inputs(claims_bounds={"point_estimate_refused": True, "claim_bounds_material": False, "unresolved_items": ["minority_interest", "preferred_stock"]}))
        self._assert_well_formed(result)
        blockers = [b for b in result["blocker_explanations"] if b["category"] == "claim_uncertainty"]
        self.assertTrue(blockers)
        joined = " ".join(str(item) for item in blockers[0]["minimum_additional_evidence"])
        self.assertIn("minority_interest", joined)
        self.assertIn("preferred_stock", joined)
        self.assertEqual(result["decision_dimensions"]["publication_decision"]["status"], "withheld")
        self.assertEqual(result["decision_dimensions"]["expected_return_availability"]["status"], "diagnostic_only")

    def test_peer_blocker_reports_actual_vs_required(self):
        result = assess_eligibility(**_clean_inputs(peers={"baskets": {"core": {"adequate": False, "peers": [{"ticker": "AAA", "included": True}, {"ticker": "BBB", "included": False}]}}}))
        self._assert_well_formed(result)
        blockers = [b for b in result["blocker_explanations"] if b["category"] == "peer_coverage"]
        self.assertEqual(len(blockers), 1)
        joined = " ".join(str(item) for item in blockers[0]["minimum_additional_evidence"])
        self.assertIn("adequate peer basket", joined)
        self.assertIn("core", joined)

    def test_redflag_and_forecast_and_evidence_categories(self):
        result = assess_eligibility(
            **_clean_inputs(
                evidence_count=2,
                redflag_consequences={
                    "critical_causes": ["governance_fraud_risk"],
                    "manual_review_causes": ["capital_allocation_concern"],
                    "coverage": {"overall": "insufficient_evidence", "assessed_fraction": 0.3},
                    "issuer_purchase_eligibility": "blocked",
                },
                forecast_reconciliation={"material_unresolved_disagreement": True, "outcomes": ["unresolved_disagreement"]},
            )
        )
        self._assert_well_formed(result)
        categories = {b["category"] for b in result["blocker_explanations"]}
        self.assertIn("evidence_gap", categories)
        self.assertIn("risk_governance", categories)
        self.assertIn("manual_review", categories)
        self.assertIn("redflag_coverage", categories)
        self.assertIn("forecast_disagreement", categories)
        redflag_blocker = next(b for b in result["blocker_explanations"] if b["category"] == "redflag_coverage")
        self.assertIn("insufficient_evidence", " ".join(str(i) for i in redflag_blocker["minimum_additional_evidence"]))


if __name__ == "__main__":
    unittest.main()
