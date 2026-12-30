# pylint: disable=line-too-long
"""WP0 production reporting/identity tests (portfolio valuation quality plan).

Covers typed publication reasons propagated from company analysis (not a
generic gate), the independent calculation/publication dimensions, the
no-prose-parsing outcome rule, counts+NAV outcome stages, identity
quarantine, DCF-family dispersion, and briefing propagation.  All fixtures
are synthetic dicts; no network or paid calls.
"""

from __future__ import annotations

import unittest

from invest.briefing.company import build_company_state_payload, extract_company_summary
from invest.portfolio.coverage import coverage_report
from invest.portfolio.expected_returns import valuation_publication
from invest.portfolio.integrated import _render_coverage_funnel_section
from invest.portfolio.integrated_html import render_integrated_html
from invest.portfolio.research_outcomes import assessment_outcome, derive_outcome
from invest.portfolio.security_assessment import build_security_assessment, market_baseline_assessment
from tests.portfolio.test_m7_4_coverage import DENOMS, FULL_PERMS, make_base, make_full, row_for, withhold


def _economic_blocker_analysis():
    return {
        "valuation": {"base_value_per_share": 100.0, "valuation_currency": "EUR"},
        "eligibility": {
            "point_estimate_publishable": False,
            "eligible_for_valuation_driven_allocation": False,
            "blocker_explanations": [
                {
                    "code": "economic_validation:net_working_capital",
                    "category": "economic_validation",
                    "summary": "Forecast net working capital path is not economically supported.",
                    "minimum_additional_evidence": ["supported net-working-capital investment path"],
                    "affected_decisions": ["publication", "allocation"],
                },
                {
                    "code": "research_insufficient",
                    "category": "research_sufficiency",
                    "summary": "Secondary research gap.",
                    "minimum_additional_evidence": ["additional filings"],
                    "affected_decisions": ["publication"],
                },
            ],
        },
    }


def _publishable_analysis():
    return {
        "ticker": "SYN",
        "as_of": "2026-12-25",
        "valuation": {
            "base_value_per_share": 125.0,
            "valuation_currency": "USD",
            "valuation_status": "available",
            "methods": [
                {"template_id": "dcf_fcff", "outputs": {"value_per_share": 100.0}},
                {"template_id": "dcf_dividend", "outputs": {"value_per_share": 150.0}},
                {"template_id": "relative_multiples", "outputs": {"value_per_share": 400.0}},
            ],
        },
        "market": {"price": 100.0, "price_currency": "USD"},
        "eligibility": {
            "point_estimate_publishable": True,
            "eligible_for_valuation_driven_allocation": True,
            "valuation_available": True,
            "blocker_explanations": [],
        },
        "confidence": {"confidence_label": "moderate", "overall_score_0_100": 60},
    }


class ValuationPublicationTypedTests(unittest.TestCase):
    def test_economic_blocker_replaces_generic_gate_and_preserves_secondary(self):
        publication = valuation_publication(_economic_blocker_analysis())
        self.assertFalse(publication["publishable"])
        self.assertEqual(publication["reason"], "economic_validation:net_working_capital")
        self.assertEqual(publication["calculation_status"], "diagnostic_calculation")
        self.assertEqual(
            publication["typed_reasons"],
            ["economic_validation:net_working_capital", "research_insufficient"],
        )
        self.assertIn("supported net-working-capital investment path", publication["resolution_evidence"])
        self.assertEqual(publication["publication_blockers"][0]["code"], "economic_validation:net_working_capital")

        outcome = derive_outcome(_economic_blocker_analysis())
        self.assertEqual(outcome["outcome"], "diagnostic")
        self.assertFalse(outcome["allocation_eligible"])
        self.assertEqual(outcome["blockers"][0]["code"], "economic_validation:net_working_capital")
        self.assertIn("research_insufficient", [row["code"] for row in outcome["secondary_blockers"]])
        self.assertEqual(outcome["calculation_status"], "diagnostic_calculation")

    def test_unbounded_claims_blocker_and_unresolved_items(self):
        analysis = {
            "valuation": {
                "base_value_per_share": 200.0,
                "unresolved_claims": ["insurance_reserves"],
            },
            "eligibility": {
                "point_estimate_publishable": False,
                # Allocation flag must not leak through a withheld publication.
                "eligible_for_valuation_driven_allocation": True,
                "blocker_explanations": [
                    {
                        "code": "unbounded_senior_claims_point_estimate_refused",
                        "category": "unbounded_senior_claims",
                        "summary": "Senior claims are unbounded.",
                        "minimum_additional_evidence": ["bounded insurance reserve claims"],
                        "affected_decisions": ["publication", "allocation"],
                    }
                ],
            },
        }
        publication = valuation_publication(analysis)
        self.assertEqual(publication["reason"], "unbounded_senior_claims_point_estimate_refused")
        self.assertEqual(publication["unresolved_claims"], ["insurance_reserves"])
        outcome = derive_outcome(analysis)
        self.assertFalse(outcome["allocation_eligible"])
        self.assertFalse(outcome["publishable"])

    def test_bounded_range_only_when_upstream_validates(self):
        base = {
            "valuation": {"base_value_per_share": 100.0},
            "eligibility": {
                "point_estimate_publishable": False,
                "bounded_claim_uncertainty": True,
                "claim_bounds_validation": {
                    "valid": True,
                    "bounded_range": {"low_value_per_share": 90.0, "high_value_per_share": 110.0, "base_value_per_share": 100.0},
                },
                "blocker_explanations": [],
            },
        }
        publication = valuation_publication(base)
        self.assertEqual(publication["calculation_status"], "defensible_range")
        self.assertTrue(publication["bounded_range_supported"])
        self.assertEqual(publication["bounded_range"]["low_value_per_share"], 90.0)
        self.assertEqual(publication["bounded_range"]["high_value_per_share"], 110.0)

        unvalidated = {
            "valuation": {"base_value_per_share": 100.0, "bounded_range": {"low_value_per_share": 90.0, "high_value_per_share": 110.0}},
            "eligibility": {"point_estimate_publishable": False, "blocker_explanations": []},
        }
        publication = valuation_publication(unvalidated)
        self.assertEqual(publication["calculation_status"], "diagnostic_calculation")
        self.assertFalse(publication["bounded_range_supported"])

    def test_legacy_fallback_reasons_unchanged_without_typed_sources(self):
        conditional = valuation_publication(
            {"valuation": {"base_value_per_share": 10.0, "valuation_status": "conditional_on_claims"}, "eligibility": {}}
        )
        self.assertEqual(conditional["reason"], "conditional_on_unresolved_claims")

        legacy = valuation_publication({"valuation": {"base_value_per_share": 10.0}, "eligibility": {}})
        self.assertEqual(legacy["reason"], "missing_legacy_publication_field")

        empty = valuation_publication({"valuation": {}, "eligibility": {}})
        self.assertEqual(empty["reason"], "no_valuation_calculation")
        self.assertEqual(empty["calculation_status"], "no_calculation")

    def test_allocation_only_blocker_is_not_a_publication_reason(self):
        analysis = _publishable_analysis()
        analysis["eligibility"]["blocker_explanations"] = [
            {
                "code": "inadequate_peer_sample",
                "category": "peer_availability",
                "summary": "Peer sample is thin.",
                "minimum_additional_evidence": ["more peers"],
                "affected_decisions": ["allocation"],
            }
        ]
        publication = valuation_publication(analysis)
        self.assertTrue(publication["publishable"])
        self.assertIsNone(publication["reason"])
        self.assertEqual(publication["typed_reasons"], [])
        self.assertEqual(publication["calculation_status"], "published_point")


class OutcomeNoProseTests(unittest.TestCase):
    def test_limitations_prose_does_not_make_a_refusal(self):
        analysis = {
            "valuation": {},
            "eligibility": {},
            "limitations": ["specialized template_refused wording in prose only"],
        }
        outcome = derive_outcome(analysis)
        self.assertNotEqual(outcome["outcome"], "refused")
        self.assertNotIn("template_refused", [row["code"] for row in outcome["blockers"]])

    def test_structured_refusal_carries_typed_blockers(self):
        analysis = {
            "valuation": {
                "valuation_status": "refused",
                "missing_inputs": ["affo_multiple"],
                "refusal_reason": "template_refused:reit_valuation:missing_inputs:affo_multiple",
            },
            "eligibility": {},
        }
        outcome = derive_outcome(analysis)
        self.assertEqual(outcome["outcome"], "refused")
        codes = [row["code"] for row in outcome["blockers"]]
        self.assertTrue(outcome["blockers"], "every refusal must carry a typed blocker")
        self.assertTrue(any("affo" in str(code) for code in codes), codes)
        self.assertEqual(outcome["publication_reason"], "template_refused:reit_valuation:missing_inputs:affo_multiple")

    def test_assessment_outcome_merges_publication_blockers(self):
        assessment = {
            "research_outcome": "diagnostic",
            "blocker_explanations": [],
            "eligibility": {"eligible_for_valuation_driven_allocation": False},
            "return_lifecycle": {"research_observations_available": True},
            "publication_evidence": {
                "publishable": False,
                "withheld": True,
                "has_valuation_calculation": True,
                "status": "withheld",
                "reason": "economic_validation:net_working_capital",
                "calculation_status": "diagnostic_calculation",
                "typed_reasons": ["economic_validation:net_working_capital"],
                "publication_blockers": [
                    {
                        "code": "economic_validation:net_working_capital",
                        "category": "economic_validation",
                        "summary": "Unsupported NWC path.",
                        "minimum_additional_evidence": ["supported net-working-capital investment path"],
                    }
                ],
                "resolution_evidence": ["supported net-working-capital investment path"],
            },
        }
        outcome = assessment_outcome(assessment)
        self.assertEqual(outcome["outcome"], "diagnostic")
        self.assertEqual(outcome["blockers"][0]["code"], "economic_validation:net_working_capital")
        self.assertEqual(outcome["calculation_status"], "diagnostic_calculation")


class SecurityAssessmentWp0Tests(unittest.TestCase):
    def test_dcf_family_dispersion_reported_separately_same_basis(self):
        issuer = {"issuer_id": "SYN", "ticker": "SYN", "name": "Synthetic Co"}
        assessment = build_security_assessment(issuer, _publishable_analysis(), positions=[], portfolio_id="synthetic")
        dispersion = assessment["components"]["method_dispersion"]
        self.assertEqual(dispersion["state"], "available")
        # All-method: (400-100)/100 = 3.0 (retained); DCF-family: (150-100)/100 = 0.5.
        self.assertAlmostEqual(dispersion["dispersion_pct"], 3.0)
        self.assertAlmostEqual(dispersion["cross_method_dispersion_pct"], 3.0)
        self.assertAlmostEqual(dispersion["dcf_dispersion_pct"], 0.5)
        self.assertEqual(dispersion["dcf_dispersion_basis"], "dcf_family_only")

    def test_explicit_unverified_is_reported_not_blocking_by_itself(self):
        # identity_status="unverified" is the upstream default for records
        # without validated resolved identities; WP0 surfaces it (shared
        # predicate) but only conflicts quarantine position-level reuse.
        from invest.portfolio.research_outcomes import identity_quarantine

        predicate = identity_quarantine({"identity_status": "unverified", "identity_verified": False})
        self.assertTrue(predicate["unverified"])
        self.assertFalse(predicate["quarantined"])
        issuer = {
            "issuer_id": "UNV",
            "ticker": "UNV",
            "name": "Unverified Co",
            "identity_status": "unverified",
            "identity_verified": False,
        }
        assessment = build_security_assessment(issuer, _publishable_analysis(), positions=[], portfolio_id="synthetic")
        self.assertTrue(assessment["identity_unverified"])
        self.assertFalse(assessment["identity_quarantined"])
        self.assertTrue(assessment["eligibility"]["eligible_for_valuation_driven_allocation"])

    def test_identity_quarantine_blocks_allocation_at_assessment_layer(self):
        issuer = {
            "issuer_id": "QUAR",
            "ticker": "QUAR",
            "name": "Quarantined Co",
            "identity_status": "conflict",
            "identity_conflict": {"code": "verified_identity_conflict"},
        }
        assessment = build_security_assessment(issuer, _publishable_analysis(), positions=[], portfolio_id="synthetic")
        self.assertTrue(assessment["identity_quarantined"])
        self.assertEqual(assessment["identity_status"], "conflict")
        self.assertEqual(assessment["research_outcome"], "failed")
        self.assertFalse(assessment["eligibility"]["eligible_for_valuation_driven_allocation"])
        self.assertFalse(assessment["return_lifecycle"]["return_eligible_for_authoritative_optimization"])
        self.assertEqual(assessment["blocker_explanations"][0]["code"], "verified_identity_conflict")


def _stage_assessments():
    full = make_full("FULL", 600.0)
    full.update({"target_depth": "standard", "achieved_depth": "standard", "research_outcome": "allocation_eligible"})

    published_manual = make_full("PUBMAN", 200.0)
    published_manual["eligibility"] = {
        "valuation_available": True,
        "point_estimate_publishable": True,
        "eligible_for_valuation_driven_allocation": False,
        "manual_review_required": True,
    }
    published_manual.update(
        {"target_depth": "standard", "achieved_depth": "standard", "research_outcome": "published"}
    )

    diagnostic = withhold(make_full("DIAG", 100.0), claims=["unbounded_claims"])
    diagnostic.update({"target_depth": "standard", "achieved_depth": "standard", "research_outcome": "diagnostic"})

    statements_only = make_full("STMT", 50.0)
    statements_only["components"]["intrinsic_valuation"] = {"state": "unavailable", "reason": "no_valuation"}
    statements_only["eligibility"] = {
        "valuation_available": False,
        "point_estimate_publishable": False,
        "eligible_for_valuation_driven_allocation": False,
        "manual_review_required": False,
    }
    statements_only["expected_return_bounded"] = {
        "available": False,
        "company_specific": False,
        "expected_return": None,
        "reason": "no_valuation",
    }
    statements_only.update(
        {"target_depth": "standard", "achieved_depth": None, "research_outcome": "statements_only"}
    )

    refused = make_full("REFUSED", 25.0)
    refused["components"]["intrinsic_valuation"] = {"state": "unavailable", "reason": "template_refused:synthetic"}
    refused["eligibility"] = {
        "valuation_available": False,
        "point_estimate_publishable": False,
        "eligible_for_valuation_driven_allocation": False,
        "manual_review_required": False,
    }
    refused["expected_return_bounded"] = {"available": False, "company_specific": False, "expected_return": None}
    refused.update({"target_depth": "standard", "achieved_depth": "standard", "research_outcome": "refused"})

    excluded = market_baseline_assessment(
        {"issuer_id": "FUNDX", "ticker": "FUNDX", "research_eligible": False},
        [{"symbol": "FUNDX", "market_value_base": 75.0, "market_price": 10.0}],
        baseline_return=0.05,
        base_currency="EUR",
        reason="non-operating asset",
    )
    missing = market_baseline_assessment(
        {"issuer_id": "MISS", "ticker": "MISS"},
        [{"symbol": "MISS", "market_value_base": 25.0, "market_price": 10.0}],
        baseline_return=0.05,
        base_currency="EUR",
        reason="no current company analysis",
    )
    return [full, published_manual, diagnostic, statements_only, refused, excluded, missing]


class CoverageStageSummaryTests(unittest.TestCase):
    def test_counts_and_nav_by_stage_reconcile(self):
        report = coverage_report(
            _stage_assessments(),
            base=make_base(nav=1000.0),
            permissions_by_issuer={"FULL": FULL_PERMS},
            denominators=DENOMS,
        )
        summary = report["outcome_stage_summary"]
        stages = summary["stages"]
        self.assertEqual(stages["assessed"]["issuers"], 7)
        self.assertEqual(stages["research_eligible"]["issuers"], 5)
        self.assertEqual(stages["statements_or_better"]["issuers"], 5)
        self.assertEqual(stages["achieved_any_depth"]["issuers"], 4)
        self.assertEqual(stages["achieved_target_depth"]["issuers"], 4)
        self.assertEqual(stages["published_valuation"]["issuers"], 2)
        self.assertEqual(stages["diagnostic_valuation"]["issuers"], 1)
        self.assertEqual(stages["refused_valuation"]["issuers"], 1)
        self.assertEqual(stages["decision_ready"]["issuers"], 1)
        self.assertEqual(stages["published_valuation"]["nav"], 800.0)
        self.assertAlmostEqual(stages["published_valuation"]["nav_fraction_of_total_accounting_nav"], 0.4)
        self.assertAlmostEqual(stages["published_valuation"]["nav_fraction_of_research_eligible_nav"], 0.8)
        # Diagnostic is never a published value; statements-only is never achieved depth.
        self.assertNotIn("DIAG", stages["published_valuation"]["issuer_ids"])
        self.assertNotIn("STMT", stages["achieved_target_depth"]["issuer_ids"])
        self.assertEqual(summary["by_research_outcome"]["diagnostic"]["issuers"], 1)
        self.assertEqual(summary["by_research_outcome"]["statements_only"]["issuers"], 1)
        # Excluded/missing are outside the eligible denominator.
        self.assertNotIn("FUNDX", stages["research_eligible"]["issuer_ids"])
        self.assertNotIn("MISS", stages["research_eligible"]["issuer_ids"])

    def test_identity_quarantine_excluded_from_position_level_published_counts(self):
        quarantined = make_full("QUAR", 300.0)
        quarantined.update(
            {
                "identity_status": "conflict",
                "identity_conflict": {"code": "verified_identity_conflict"},
                "target_depth": "standard",
                "achieved_depth": "standard",
            }
        )
        report = coverage_report(
            [quarantined, make_full("FULL", 600.0)],
            base=make_base(nav=1000.0),
            permissions_by_issuer={"FULL": FULL_PERMS},
            denominators=DENOMS,
        )
        row = row_for(report, "QUAR")
        self.assertTrue(row["identity_quarantined"])
        self.assertEqual(row["stages"]["issuer_identity_resolution"], "unavailable")
        self.assertEqual(row["stages"]["publishable_valuation"], "unavailable")
        self.assertEqual(row["stages"]["allocation_eligibility"], "unavailable")
        self.assertFalse(row["publishable_valuation"])
        self.assertIn("identity_conflict", [str(item) for item in row["root_cause_candidates"]])
        stages = report["outcome_stage_summary"]["stages"]
        self.assertEqual(stages["published_valuation"]["issuers"], 1)
        self.assertEqual(report["outcome_stage_summary"]["identity_quarantined"]["issuers"], 1)

    def test_markdown_and_html_agree_on_stage_counts(self):
        report = coverage_report(
            _stage_assessments(),
            base=make_base(nav=1000.0),
            permissions_by_issuer={"FULL": FULL_PERMS},
            denominators=DENOMS,
        )
        coverage_view = dict(report)
        coverage_view["outcome_stage_summary"] = report["outcome_stage_summary"]
        lines: list[str] = []
        _render_coverage_funnel_section(lines, coverage_view)
        markdown = "\n".join(lines)
        self.assertIn("| published_valuation | 2 |", markdown)
        self.assertIn("| diagnostic_valuation | 1 |", markdown)
        self.assertIn("| decision_ready | 1 |", markdown)

        html = render_integrated_html(
            {
                "as_of": "2026-12-25",
                "status": "complete",
                "base_currency": "EUR",
                "integrated": {
                    "coverage": coverage_view,
                },
            }
        )
        investor, appendix = html.split('id="section-technical-appendix"', 1)
        self.assertNotIn("published_valuation</td>", investor)
        self.assertIn("published_valuation</td>", appendix)
        self.assertIn("decision_ready</td>", appendix)
        self.assertRegex(appendix, r"published_valuation</td><td(?: [^>]*)?>2</td>")
        self.assertRegex(appendix, r"decision_ready</td><td(?: [^>]*)?>1</td>")


class BriefingPropagationTests(unittest.TestCase):
    def test_summary_and_state_payload_carry_typed_publication_blockers(self):
        analysis = {
            "ticker": "SYN",
            "as_of": "2026-12-25",
            "identity": {"name": "Synthetic Co", "issuer_id": "SYN"},
            "valuation": {
                "base_value_per_share": 100.0,
                "valuation_status": "withheld",
                "unresolved_claims": ["insurance_reserves"],
                "missing_information": ["claims_bridge"],
            },
            "eligibility": {
                "point_estimate_publishable": False,
                "eligible_for_valuation_driven_allocation": False,
                "blocker_explanations": [
                    {
                        "code": "economic_validation:net_working_capital",
                        "category": "economic_validation",
                        "summary": "Unsupported NWC path.",
                        "minimum_additional_evidence": ["supported net-working-capital investment path"],
                        "affected_decisions": ["publication", "allocation"],
                    }
                ],
            },
            "market": {"price": 50.0, "price_currency": "USD"},
        }
        summary = extract_company_summary(analysis)
        valuation = summary["valuation"]
        self.assertIsNone(valuation["base_value_per_share"])
        self.assertTrue(valuation["diagnostic_only"])
        self.assertEqual(valuation["publication"]["calculation_status"], "diagnostic_calculation")
        self.assertIn("economic_validation:net_working_capital", valuation["publication"]["typed_reasons"])
        self.assertEqual(
            valuation["publication"]["publication_blockers"][0]["code"],
            "economic_validation:net_working_capital",
        )
        self.assertIn(
            "economic_validation:net_working_capital",
            summary["eligibility"]["publication_typed_reasons"],
        )

        payload = build_company_state_payload({"companies": {"SYN": summary}})
        company = payload["companies"]["SYN"]
        self.assertEqual(company["valuation"]["calculation_status"], "diagnostic_calculation")
        self.assertIn(
            "economic_validation:net_working_capital",
            company["valuation"]["publication_typed_reasons"],
        )


if __name__ == "__main__":
    unittest.main()
