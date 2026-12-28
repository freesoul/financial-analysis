"""Focused rendering tests for new competitive, driver, scenario and counter-thesis sections."""

import unittest

from invest.analysis.reporting import (
    _render_business_driver_assessment_section,
    _render_competitive_intelligence_section,
    _render_market_counterthesis_section,
)


class NewSectionRenderingTests(unittest.TestCase):
    def test_competitive_intelligence_section_distinguishes_evidenced_and_asserted(self):
        lines = []
        result = {
            "competitive_intelligence": {
                "available": True,
                "competitive_landscape": {
                    "direct_competitors": [
                        {"name": "Peerdocs Inc", "ticker": "PRD", "basis": "named in filing", "verification_status": "verified_peer", "evidence_ids": ["E-COMP"]}
                    ],
                    "emerging_competitors": [],
                    "substitutes": [],
                    "open_source_or_internal": [],
                },
                "market_structure": {"findings": [], "gaps": ["market size not disclosed"]},
                "moat": {
                    "assessment": "asserted",
                    "advantages": [
                        {"mechanism": "switching costs", "status": "management_assertion", "note": "management says high", "evidence_ids": ["E-MGMT"]},
                        {"mechanism": "workflow integration", "status": "evidenced", "note": "verified in survey", "evidence_ids": ["E-IND"]},
                    ],
                    "deterioration_indicators": [
                        {"indicator": "retention", "status": "observed", "evidence_ids": ["E-RET"]}
                    ],
                },
                "disruptions": [
                    {
                        "topic": "ai",
                        "label": "Artificial intelligence",
                        "dimensions": {"adoption": {"status": "insufficient_evidence", "summary": "no adoption metric", "evidence_ids": []}},
                        "measurable_revenue": [
                            {
                                "value": 450.0,
                                "currency": "USD",
                                "scale": "million",
                                "period": "FY2025",
                                "definition_scope": "AI-first products only",
                                "incremental_vs_cannibalized": "not_disclosed",
                                "evidence_ids": ["E-AI"],
                            }
                        ],
                        "infrastructure_cost": {"expensed_disclosure": "unknown", "capitalised_disclosure": "unknown", "evidence_ids": []},
                    }
                ],
                "assumption_links": [
                    {"assumption": "revenue_growth", "direction": "risk", "status": "evidenced", "mechanism": "retention pressure", "evidence_ids": ["E-RET"]}
                ],
                "limitations": ["evidence-limited"],
            }
        }
        _render_competitive_intelligence_section(lines, result)
        text = "\n".join(lines)
        self.assertIn("Direct competitors: Peerdocs Inc (PRD)", text)
        self.assertIn("evidenced advantages 1, management/unverified assertions 1", text)
        self.assertIn("Measurable disruption revenue", text)
        self.assertIn("incremental vs cannibalized: not_disclosed", text)
        self.assertIn("Infrastructure/disruption cost: treatment unknown", text)
        self.assertIn("revenue_growth: direction risk", text)

    def test_competitive_section_unavailable_is_not_asserted(self):
        lines = []
        _render_competitive_intelligence_section(lines, {"competitive_intelligence": {"available": False, "limitations": ["no evidence"]}})
        self.assertIn("unavailable", "\n".join(lines))

    def test_business_driver_section_renders_unknown_explicitly(self):
        lines = []
        result = {
            "business_driver_assessment": {
                "available": True,
                "rows": [
                    {
                        "driver": "customer_growth",
                        "status": "evidence_based",
                        "current_direction": "improving",
                        "forecast_relevance": "revenue_volume",
                        "confidence": "evidence_based",
                        "historical_evidence": "customers rose 10% to 110",
                        "evidence_ids": ["E1"],
                    },
                    {
                        "driver": "retention",
                        "status": "unknown",
                        "current_direction": "unknown",
                        "forecast_relevance": "recurring_revenue_durability",
                        "confidence": "explicit_unknown",
                        "historical_evidence": "not disclosed",
                        "evidence_ids": [],
                    },
                ],
            }
        }
        _render_business_driver_assessment_section(lines, result)
        text = "\n".join(lines)
        self.assertIn("customer_growth", text)
        self.assertIn("status unknown", text)
        self.assertIn("not disclosed", text)

    def test_market_counterthesis_section_reports_ranges_and_evidence(self):
        lines = []
        result = {
            "company_scenarios": {
                "scenarios": {
                    "company_adverse": {
                        "label": "Company adverse",
                        "description": "joint stress",
                        "evidence_basis": "history",
                        "assumption_overrides": {"revenue_growth": {"values": [0.06, 0.05], "basis": "stress"}},
                        "terminal_assumption_overrides": {"terminal_growth": 0.015},
                        "supporting_evidence_ids": ["E-S"],
                        "opposing_evidence_ids": ["E-O"],
                        "stress_assumptions": ["explicit stress"],
                        "observable_indicators": ["retention"],
                    },
                    "company_favorable": {
                        "label": "Company favorable",
                        "description": "supported",
                        "assumption_overrides": {"ebit_margin": {"values": [0.38, 0.38], "basis": "leverage"}},
                    },
                }
            },
            "market_counterthesis": {
                "conclusion": "market_price_requires_assumptions_outside_evidence_grounded_range",
                "evidence_for": ["E-O"],
                "evidence_against": ["E-S"],
                "break_even_assessment": {
                    "growth_shift": {
                        "status": "outside_evidence_range",
                        "solved": True,
                        "implied_parameter": -0.07,
                        "implied_first_year_growth": 0.005,
                        "evidence_range": {"low": 0.06, "high": 0.11, "basis": "scenario range"},
                    }
                },
                "unresolved_questions": ["Is growth decelerating?"],
            },
        }
        _render_market_counterthesis_section(lines, result)
        text = "\n".join(lines)
        self.assertIn("Company adverse", text)
        self.assertIn("Supporting evidence", text)
        self.assertIn("Opposing evidence", text)
        self.assertIn("Company favorable", text)
        self.assertIn("growth_shift: status outside_evidence_range", text)
        self.assertIn("Is growth decelerating?", text)


if __name__ == "__main__":
    unittest.main()
