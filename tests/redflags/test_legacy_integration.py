"""Offline checks for unified red-flag consequences."""

import json
import unittest
from unittest.mock import patch

from invest.analysis.eligibility import assess_eligibility
from invest.analysis.orchestrator import _integrate_redflags, redflags_integration_summary
from invest.analysis.reliability import _confidence_and_uncertainty
from invest.redflags.context_builder import attach_redflags_to_analysis


def confidence(consequences=None, flags=None):
    """Return the business-risk score for a minimal assessment."""
    return _confidence_and_uncertainty(
        profile={},
        financial_package={},
        research={"red_flags": flags or []},
        peers={},
        dependencies={},
        valuation={},
        economic_validation={},
        adversarial={},
        claims_bounds={},
        stability=None,
        market={},
        redflag_consequences=consequences,
    )["category_assessment"]["company_business_risk"]["score"]


def eligibility(consequences):
    """Assess eligibility with otherwise sufficient financial inputs."""
    return assess_eligibility(
        evidence_count=8,
        research={"business_model": {"name": "x"}, "financial_position": {"facts": {"revenue": 1}}},
        financial_data_quality={"annual_filing": {"form": "10-K"}},
        valuation={"base_value_per_share": 1, "methods": [1]},
        claims_bounds={},
        economic_validation={},
        adversarial={},
        peers={"baskets": {"x": {"adequate": True}}},
        confidence={},
        stability=None,
        provenance={"actuals": {key: 1 for key in ("revenue", "operating_income", "cash_and_equivalents", "total_debt", "diluted_shares")}},
        redflag_consequences=consequences,
    )


class LegacyIntegrationTests(unittest.TestCase):
    """Exercise the shared model without network access."""

    def test_real_adapter_and_unassessed_coverage(self):
        analysis = {
            "ticker": "EMPTY",
            "research": {"red_flags": [{"status": "flagged"}]},
            "financial_package": {"company_inputs": {"annual_filing": {"report_date": "2025-12-31"}}},
            "market": {},
            "profile": {},
            "valuation": {},
            "claims": {},
        }
        _integrate_redflags(analysis)
        json.dumps(analysis)
        self.assertTrue({"red_flags", "redflag_consequences", "redflag_coverage"} <= analysis.keys())
        self.assertTrue(analysis["research"]["red_flags"][0]["superseded_by_advanced_model"])
        self.assertIn("redflag_coverage_insufficient", eligibility(analysis["redflag_consequences"])["conditions"])
        self.assertIn(redflags_integration_summary(analysis)["purchase_eligibility"], {"unassessed", "insufficient_evidence", "partial_coverage"})

    def test_critical_blocks_initiation_not_risk_inventory(self):
        consequences = {"critical_causes": ["accounting"], "manual_review_causes": ["accounting"], "coverage": {"overall": "fully_assessed"}, "valuation_haircut": None}
        result = eligibility(consequences)
        self.assertFalse(result["eligible"])
        self.assertTrue(result["eligible_for_portfolio_risk_analysis"])
        self.assertIn("investment_initiation_blocked", result["restrictions"])
        self.assertTrue(result["manual_review_required"])
        self.assertIsNone(consequences["valuation_haircut"])

    def test_one_penalty_per_cause_and_no_legacy_count(self):
        one = {"reduced_confidence_causes": ["accounting"], "by_cause": {"accounting": {"finding_count": 1}}}
        many = {"reduced_confidence_causes": ["accounting"], "by_cause": {"accounting": {"finding_count": 4}}}
        self.assertEqual(confidence(one), confidence(many, [{"status": "flagged"}] * 8))
        self.assertEqual(confidence(None), confidence(None, [{"status": "flagged"}] * 8))
        self.assertEqual(confidence(one), 95)
        self.assertEqual(confidence({"critical_causes": ["accounting"]}), 90)

    def test_explicit_forecast_link_has_no_haircut(self):
        analysis = {
            "ticker": "EMPTY",
            "research": {},
            "financial_package": {"company_inputs": {"annual_filing": {"report_date": "2025-12-31"}}},
            "valuation_model": {},
            "forecast": {"economic_validation": {"revisions": [{"metric": "ebit_margin", "redflag_rule_id": "ACC_MARGINS", "revised_values": [0.1]}]}},
        }
        advanced = attach_redflags_to_analysis(analysis)
        advanced["findings_dict"].append({"rule_id": "ACC_MARGINS", "status": "warning"})
        with patch("invest.analysis.orchestrator.attach_redflags_to_analysis", return_value=advanced):
            _integrate_redflags(analysis)
        ref = analysis["redflag_consequences"]["forecast_and_scenario_references"][-1]
        self.assertTrue(ref["already_reflected_in_forecasts"])
        self.assertIsNone(analysis["redflag_consequences"]["valuation_haircut"])


if __name__ == "__main__":
    unittest.main()


class EligibilityManualReviewTests(unittest.TestCase):
    def test_serious_finding_blocks_generic_eligible(self):
        consequences = {
            "critical_causes": [],
            "manual_review_causes": ["management_and_governance"],
            "issuer_purchase_eligibility": "manual_review",
            "coverage": {"overall": "fully_assessed"},
        }
        result = eligibility(consequences)
        # a serious finding requires manual review and must NOT read as eligible for initiation
        self.assertTrue(result["manual_review_required"])
        self.assertFalse(result["eligible"])
        # portfolio-risk eligibility remains distinct and allowed
        self.assertTrue(result["eligible_for_portfolio_risk_analysis"])
