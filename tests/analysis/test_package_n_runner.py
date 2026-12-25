"""Offline tests for the Package N acceptance runner (Milestone 7.2G).

The runner script is imported by path; no live pipeline, provider or AI call is executed here.
The fake analysis result mirrors the landed R9/R3/R4 structure but stays small, and asserts that
only the compact fields are copied out of it.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = ROOT / "scripts" / "run_package_n.py"
_SPEC = importlib.util.spec_from_file_location("run_package_n", SCRIPT_PATH)
runner = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(runner)


def fake_result(**overrides) -> dict:
    """Return a small analyze_ticker-shaped result with every field the extractor reads."""
    result = {
        "ticker": "fake",
        "research_depth": "standard",
        "as_of": "2026-12-20T00:00:00Z",
        "analysis_status": {"status": "complete"},
        "identity": {"ticker": "FAKE", "name": "Fake Corp", "cik": "0000000001", "company_id": "fake_corp"},
        "profile": {
            "price": 100.0,
            "classification": {
                "archetype": "operating company",
                "canonical_archetype": "media_streaming",
                "sector": "Technology",
                "confidence": 0.78,
                "ambiguity": None,
                "secondary_archetypes": ["software", "platform"],
                "primary_activity": "software subscriptions " * 20,
            },
        },
        "financial_package": {
            "company_inputs": {
                "actuals": {"revenue": 100.0, "operating_income": 20.0},
                "history": [{"period_end": "2024-12-31", "revenue": 100.0}],
            },
            "raw": "x" * 4096,
        },
        "financial_data_quality": {
            "financial_freshness": {
                "status": "current_within_anchor",
                "anchor_may_understate_most_recent_period": False,
                "preliminary_incorporated": False,
            }
        },
        "management_guidance": {
            "available": True,
            "credibility": 0.7,
            "management_quality": "high",
            "comparison_summary": {"agree": 2, "differ": 1, "incomparable": 1, "total": 4},
        },
        "operating_drivers": {
            "available": True,
            "driver_count": 1,
            "counts": {
                "financial_observations": 2,
                "operating_kpis": 1,
                "drivers": 1,
                "economic_drivers": 1,
                "reconciled_identities": 1,
                "quantified_dependencies": 0,
                "drivers_affecting_forecasts": 0,
            },
            "discovered_kinds": ["subscribers"],
            "pairs": [{"pair_id": "volume_x_price"}],
            "coverage": {"complete": True, "coverage_fraction": 0.95},
            "refusals": [],
        },
        "forecast": {
            "ai_validation": {
                "operating_driver_forecast": {
                    "available": True,
                    "applied": True,
                    "refused": False,
                    "basis_kind": "two_factor",
                    "pair_ids": ["volume_x_price"],
                }
            }
        },
        "geopolitical_exposure": {
            "coverage": {"revenue_geography_known": True, "assets_geography_known": False},
            "exposures": [{"jurisdiction": "US"}, {"jurisdiction": "EU"}],
        },
        "news_evidence_assessment": {"summary": {"verified": 2, "single_source": 0, "conflicting": 0, "discovery_only": 1, "irrelevant": 3, "stale": 0, "unknown": 0}},
        "evidence_summary": {"total_records": 3, "unique_source_urls": 2},
        "accounting_bridge": {
            "archetype": "streaming",
            "canonical_archetype": "media_streaming",
            "applies_to_forecast": True,
            "reliability_cap": None,
            "limitation": None,
        },
        "accounting_bridge_verification": {"status": "verified", "fcff_delta_year1": -12.5, "note": "incremental cash investment reduces forecast FCFF as expected"},
        "redflag_coverage": {"overall": "fully_assessed", "assessed_fraction": 0.82, "per_rule": {"rule": {}}},
        "red_flags": {"coverage": {"overall": "fully_assessed", "assessed_fraction": 0.82}},
        "research_loop": {
            "stopping_reasons": ["all_gaps_resolved"],
            "unresolved_material_blockers": [],
            "initial_gaps": [{"gap_id": "g1"}, {"gap_id": "g2"}],
            "final_gaps": [{"gap_id": "g1", "status": "resolved"}, {"gap_id": "g2", "status": "resolved"}],
            "resolved_questions": [{"gap_id": "g1"}, {"gap_id": "g2"}],
            "remaining_questions": [],
            "actions": [{"action_id": "a1"}],
        },
        "dependencies": {"coverage": {"quantitative_edges": 3, "qualitative_edges": 1, "dependencies_affecting_valuation": 2}},
        "valuation_model": {
            "scenarios": {
                "bear": {"value_per_share": 70.0, "channel_reconciliation": {"double_count_status": "resolved"}},
                "base": {"value_per_share": 123.4, "channel_reconciliation": None},
                "bull": {"value_per_share": 160.0, "channel_reconciliation": {"double_count_status": "unresolved"}},
            },
            "valuation_range": {"low": 70.0, "base": 123.4, "high": 160.0},
        },
        "valuation": {"refused": False, "refusal_reasons": [], "raw": "x" * 4096},
        "valuation_reliability": {"central_estimate_refused": False, "refusal_reasons": []},
        "point_estimate_refusal_reasons": [],
        "confidence": {"overall_score_0_100": 68.5, "confidence_label": "medium"},
        "eligibility": {"eligible": False, "eligible_for_portfolio_risk_analysis": True, "manual_review_required": True},
        "base_value_per_share_published": 123.4,
        "base_value_per_share_conditional": 123.4,
        "point_estimate_justified": True,
        "point_in_time": {
            "status": "quotes_within_requested_cutoff",
            "requested_as_of": "2026-12-20T00:00:00Z",
            "market_retrieved_at": "2026-12-19T21:00:00Z",
        },
        "evidence": [{"evidence_id": "E1", "text": "x" * 4096}],
        "interventions": [],
    }
    result.update(overrides)
    return result


def record_from_fake(**overrides) -> dict:
    """Extract a compact record from the fake result, applying compact-field overrides."""
    record = runner.extract_run_record(fake_result(), "FAKE", "standard")
    for path, value in overrides.items():
        target = record
        parts = path.split("__")
        for part in parts[:-1]:
            target = target[part]
        target[parts[-1]] = value
    return record


def record_for(ticker: str, depth: str, value: float | None, **overrides) -> dict:
    """Build a compact record for a ticker/depth, keeping identity fields consistent."""
    record = record_from_fake(**overrides)
    record.update({"ticker": ticker, "depth": depth, "base_value_per_share": value})
    record["identity"] = {**record["identity"], "ticker": ticker, "name": f"{ticker} Inc"}
    return record


class ExtractRunRecordTests(unittest.TestCase):
    def test_extracts_compact_fields_without_full_result(self):
        record = runner.extract_run_record(fake_result(), "FAKE", "standard", cost_eur=0.1234, order=2)
        self.assertEqual(
            set(record),
            {
                "ticker",
                "depth",
                "as_of",
                "status",
                "cost_eur",
                "order",
                "analysis_status",
                "identity",
                "base_value_per_share",
                "base_value_basis",
                "point_estimate_justified",
                "valuation_refusal",
                "classification",
                "financials",
                "financial_freshness",
                "guidance",
                "operating_drivers",
                "driver_forecast",
                "geopolitical",
                "news",
                "evidence",
                "accounting_bridge",
                "redflag_coverage",
                "research_loop",
                "dependencies",
                "scenarios",
                "confidence_overall",
                "confidence_label",
                "eligibility_status",
                "valuation_freshness",
            },
        )
        self.assertEqual(record["ticker"], "FAKE")
        self.assertEqual(record["depth"], "standard")
        self.assertEqual(record["cost_eur"], 0.1234)
        self.assertEqual(record["order"], 2)
        self.assertEqual(record["identity"], {"ticker": "FAKE", "name": "Fake Corp", "cik": "0000000001"})
        self.assertEqual(record["base_value_per_share"], 123.4)
        self.assertEqual(record["base_value_basis"], "published")
        self.assertEqual(record["valuation_refusal"], {"refused": False, "reasons": []})
        self.assertEqual(record["classification"]["archetype"], "operating company")
        self.assertEqual(record["classification"]["canonical_archetype"], "media_streaming")
        self.assertEqual(record["classification"]["ambiguity_status"], "none")
        self.assertLessEqual(len(record["classification"]["primary_activity"]), 200)
        self.assertTrue(record["classification"]["primary_activity"].endswith("..."))
        self.assertEqual(record["financials"], {"statement_metric_count": 2, "history_periods": 1, "has_statement_data": True})
        self.assertEqual(record["guidance"]["agree"], 2)
        self.assertEqual(record["guidance"]["differ"], 1)
        self.assertEqual(record["guidance"]["management_quality"], "high")
        self.assertEqual(record["operating_drivers"]["driver_count"], 1)
        self.assertEqual(record["operating_drivers"]["operating_kpis"], 1)
        self.assertEqual(record["operating_drivers"]["financial_observations"], 2)
        self.assertEqual(record["operating_drivers"]["counts"]["financial_observations"], 2)
        self.assertEqual(record["operating_drivers"]["counts"]["reconciled_identities"], 1)
        self.assertEqual(record["operating_drivers"]["discovered_kinds"], ["subscribers"])
        self.assertEqual(record["operating_drivers"]["pair_count"], 1)
        self.assertTrue(record["operating_drivers"]["coverage_complete"])
        self.assertEqual(record["operating_drivers"]["refusal_count"], 0)
        self.assertTrue(record["driver_forecast"]["applied"])
        self.assertEqual(record["driver_forecast"]["basis_kind"], "two_factor")
        self.assertTrue(record["geopolitical"]["revenue_geography_known"])
        self.assertEqual(record["geopolitical"]["exposure_count"], 2)
        self.assertEqual(record["news"]["verified"], 2)
        self.assertEqual(record["evidence"], {"total_records": 3, "unique_source_urls": 2})
        self.assertEqual(record["accounting_bridge"]["verification_status"], "verified")
        self.assertEqual(record["accounting_bridge"]["fcff_delta_year1"], -12.5)
        self.assertEqual(record["accounting_bridge"]["canonical_archetype"], "media_streaming")
        self.assertEqual(record["redflag_coverage"]["status"], "fully_assessed")
        self.assertEqual(record["redflag_coverage"]["assessed_fraction"], 0.82)
        self.assertEqual(record["research_loop"]["initial_gap_count"], 2)
        self.assertEqual(record["research_loop"]["resolved_gap_count"], 2)
        self.assertEqual(record["research_loop"]["remaining_gap_count"], 0)
        self.assertEqual(record["research_loop"]["unresolved_blocker_count"], 0)
        self.assertEqual(record["dependencies"]["quantified_edges"], 3)
        self.assertEqual(record["dependencies"]["affecting_valuation"], 2)
        self.assertEqual(record["scenarios"]["double_count_status"], {"bear": "resolved", "base": "not_applicable", "bull": "unresolved"})
        self.assertEqual(record["scenarios"]["value_range"], {"low": 70.0, "base": 123.4, "high": 160.0})
        self.assertEqual(record["confidence_overall"], 68.5)
        self.assertEqual(record["eligibility_status"], "portfolio_risk_only")
        self.assertEqual(record["valuation_freshness"]["status"], "quotes_within_requested_cutoff")
        # The multi-MB bodies are never copied.
        for absent in ("profile", "financial_package", "valuation", "dependencies_raw", "interventions"):
            self.assertNotIn(absent, record)

    def test_driver_count_and_kinds_surface_non_pair_drivers(self):
        result = fake_result()
        result["operating_drivers"] = {
            "available": True,
            "driver_count": 3,
            "discovered_kinds": ["arr", "margin", "revenue_growth"],
            "pairs": [],
            "coverage": {"complete": False},
            "refusals": [{"reason": "no_reconciled_pair"}],
        }
        record = runner.extract_run_record(result, "FAKE", "standard")
        self.assertEqual(record["operating_drivers"]["driver_count"], 3)
        self.assertEqual(record["operating_drivers"]["operating_kpis"], 3)
        self.assertEqual(record["operating_drivers"]["financial_observations"], 0)
        self.assertEqual(record["operating_drivers"]["counts"]["drivers"], 3)
        self.assertEqual(record["operating_drivers"]["discovered_kinds"], ["arr", "margin", "revenue_growth"])
        self.assertEqual(record["operating_drivers"]["pair_count"], 0)
        self.assertEqual(record["operating_drivers"]["refusal_count"], 1)

    def test_financial_observations_alone_do_not_surface_as_operating_drivers(self):
        result = fake_result()
        result["operating_drivers"] = {
            "available": False,
            "driver_count": 0,
            "counts": {
                "financial_observations": 1,
                "operating_kpis": 0,
                "drivers": 0,
                "economic_drivers": 0,
                "reconciled_identities": 0,
                "quantified_dependencies": 0,
                "drivers_affecting_forecasts": 0,
            },
            "discovered_kinds": ["revenue"],
            "pairs": [],
            "coverage": {"complete": False},
            "refusals": [{"stage": "extraction", "reason": "no_numeric_operating_driver", "detail": "no operating KPI"}],
        }
        record = runner.extract_run_record(result, "FAKE", "standard")
        drivers = record["operating_drivers"]
        self.assertEqual(drivers["driver_count"], 0)
        self.assertEqual(drivers["operating_kpis"], 0)
        self.assertEqual(drivers["financial_observations"], 1)
        self.assertEqual(drivers["counts"]["financial_observations"], 1)
        self.assertEqual(drivers["counts"]["operating_kpis"], 0)
        self.assertFalse(drivers["available"])

        checks = runner.acceptance_checks(record)
        self.assertNotEqual(checks["generalization"], "pass")
        verdict = runner.assess_generalization(record)
        self.assertEqual(verdict["subchecks"]["operating_driver_discovery"]["status"], "refused")
        self.assertIn("financial observation", verdict["subchecks"]["operating_driver_discovery"]["note"])

    def test_uses_conditional_value_when_published_missing(self):
        result = fake_result(base_value_per_share_published=None, base_value_per_share_conditional=99.5, point_estimate_justified=False)
        record = runner.extract_run_record(result, "FAKE", "quick")
        self.assertEqual(record["base_value_per_share"], 99.5)
        self.assertEqual(record["base_value_basis"], "conditional")
        self.assertFalse(record["point_estimate_justified"])

    def test_valuation_refusal_reasons_are_captured(self):
        result = fake_result(
            base_value_per_share_published=None,
            base_value_per_share_conditional=None,
            market={"price": None},
        )
        result["valuation"] = {"refused": True, "refusal_reasons": ["valuation_refused_missing_market_price: no price"]}
        result["valuation_reliability"] = {"central_estimate_refused": True, "refusal_reasons": ["valuation_refused_missing_market_price: no price"]}
        record = runner.extract_run_record(result, "FAKE", "deep")
        self.assertIsNone(record["base_value_per_share"])
        self.assertTrue(record["valuation_refusal"]["refused"])
        self.assertEqual(record["valuation_refusal"]["reasons"], ["valuation_refused_missing_market_price: no price"])

    def test_missing_sections_degrade_explicitly(self):
        record = runner.extract_run_record({"ticker": "empty"}, "empty", "deep")
        self.assertEqual(record["status"], "ok")
        self.assertIsNone(record["base_value_per_share"])
        self.assertEqual(record["guidance"]["management_quality"], "unknown")
        self.assertFalse(record["guidance"]["available"])
        self.assertEqual(record["research_loop"]["resolved_gap_count"], 0)
        self.assertEqual(record["operating_drivers"]["driver_count"], 0)
        self.assertEqual(record["eligibility_status"], "unknown")


class DepthBenefitTests(unittest.TestCase):
    def test_standard_and_deep_add_incremental_information(self):
        quick = record_for("FAKE", "quick", 100.0)
        quick["guidance"]["available"] = False
        quick["operating_drivers"].update({"available": False, "driver_count": 0})
        quick["geopolitical"]["revenue_geography_known"] = False
        quick["geopolitical"]["exposure_count"] = 0
        quick["research_loop"]["resolved_gap_count"] = 0
        quick["confidence_label"] = "medium"
        quick["confidence_overall"] = 60.0

        standard = record_for("FAKE", "standard", 110.0)
        standard["research_loop"]["resolved_gap_count"] = 2
        standard["geopolitical"]["revenue_geography_known"] = False
        standard["geopolitical"]["exposure_count"] = 0
        standard["confidence_overall"] = 62.0

        deep = record_for("FAKE", "deep", 118.0)
        deep["research_loop"]["resolved_gap_count"] = 4
        deep["geopolitical"]["exposure_count"] = 3
        deep["confidence_label"] = "high"
        deep["confidence_overall"] = 78.0

        result = runner.depth_benefit([deep, quick, standard])  # input order must not matter

        self.assertEqual(result["depths"], ["quick", "standard", "deep"])
        self.assertEqual(result["base_values"], {"quick": 100.0, "standard": 110.0, "deep": 118.0})
        self.assertEqual(len(result["transitions"]), 2)
        quick_to_standard, standard_to_deep = result["transitions"]
        self.assertEqual(quick_to_standard["from_depth"], "quick")
        self.assertEqual(quick_to_standard["to_depth"], "standard")
        self.assertIn("guidance became available", quick_to_standard["additional_information"])
        self.assertIn("operating drivers became available", quick_to_standard["additional_information"])
        self.assertIn("operating_drivers:+1", quick_to_standard["additional_information"])
        self.assertIn("research_loop:+2 resolved gaps", quick_to_standard["additional_information"])
        self.assertEqual(quick_to_standard["base_value_delta"], 10.0)
        self.assertEqual(standard_to_deep["to_depth"], "deep")
        self.assertIn("research_loop:+2 resolved gaps", standard_to_deep["additional_information"])
        self.assertIn("revenue geography coverage added", standard_to_deep["additional_information"])
        self.assertEqual(standard_to_deep["lower_uncertainty_bearer"], "deep")
        self.assertEqual(standard_to_deep["uncertainty_change"], "improved")
        self.assertEqual(result["lower_uncertainty_depth"], "deep")

    def test_transition_without_changes_reports_empty_additions(self):
        quick = record_for("FAKE", "quick", 100.0)
        standard = copy.deepcopy(quick)
        standard["depth"] = "standard"
        result = runner.depth_benefit([quick, standard])
        self.assertEqual(result["transitions"][0]["additional_information"], [])
        self.assertEqual(result["transitions"][0]["lower_uncertainty_bearer"], "tie")
        self.assertEqual(result["transitions"][0]["uncertainty_change"], "unchanged")

    def test_error_records_are_ignored(self):
        quick = record_for("FAKE", "quick", 100.0)
        failed = {"ticker": "FAKE", "depth": "standard", "status": "error", "error": "boom"}
        result = runner.depth_benefit([quick, failed])
        self.assertEqual(result["depths"], ["quick"])


class AcceptanceChecksTests(unittest.TestCase):
    def test_all_checks_pass_for_clean_record(self):
        checks = runner.acceptance_checks(record_from_fake())
        self.assertEqual(checks, {name: "pass" for name in runner.CHECK_NAMES})

    def test_missing_guidance_refuses_utilization_and_quality(self):
        record = record_from_fake()
        record["guidance"].update({"available": False, "management_quality": "unknown", "agree": 0, "differ": 0, "incomparable": 0})
        checks = runner.acceptance_checks(record)
        self.assertEqual(checks["guidance_utilization"], "refused")
        self.assertEqual(checks["management_quality"], "refused")

    def test_medium_management_quality_is_partial(self):
        checks = runner.acceptance_checks(record_from_fake(guidance__management_quality="medium"))
        self.assertEqual(checks["management_quality"], "partial")

    def test_accounting_bridge_not_applicable_is_na(self):
        record = record_from_fake()
        record["accounting_bridge"] = {
            "archetype": "general",
            "canonical_archetype": "other",
            "applies_to_forecast": False,
            "limitation": None,
            "reliability_cap": None,
            "verification_status": "not_applicable",
            "verification_note": "bridge does not adjust forecast cash flows",
            "fcff_delta_year1": None,
        }
        checks = runner.acceptance_checks(record)
        self.assertEqual(checks["industry_specific_accounting"], "n/a")

    def test_accounting_bridge_verification_failure_is_refused(self):
        record = record_from_fake()
        record["accounting_bridge"]["verification_status"] = "verification_failed"
        checks = runner.acceptance_checks(record)
        self.assertEqual(checks["industry_specific_accounting"], "refused")

    def test_specialized_bridge_not_applied_is_partial(self):
        record = record_from_fake()
        record["accounting_bridge"]["applies_to_forecast"] = False
        checks = runner.acceptance_checks(record)
        self.assertEqual(checks["industry_specific_accounting"], "partial")

    def test_refusal_record_fails_evidence_checks(self):
        record = record_from_fake()
        record.update({"base_value_per_share": None, "point_estimate_justified": False})
        record["valuation_refusal"] = {"refused": True, "reasons": ["market price unavailable"]}
        record["financial_freshness"] = {"status": None, "anchor_may_understate": False, "preliminary_incorporated": False}
        record["guidance"] = {"available": False, "management_quality": "unknown", "agree": 0, "differ": 0, "incomparable": 0}
        record["dependencies"] = {"quantified_edges": 0, "qualitative_count": 0, "affecting_valuation": 0}
        record["news"] = {}
        record["evidence"] = {"total_records": 0, "unique_source_urls": 0}
        record["operating_drivers"] = {"available": False, "driver_count": 0, "discovered_kinds": [], "pair_count": 0, "coverage_complete": False, "refusal_count": 1}
        record["redflag_coverage"] = {"status": "unassessed", "assessed_fraction": 0.0}
        checks = runner.acceptance_checks(record)
        self.assertEqual(checks["financial_freshness"], "refused")
        self.assertEqual(checks["economic_dependencies"], "refused")
        self.assertEqual(checks["quantitative_transmission"], "refused")
        self.assertEqual(checks["source_relevance"], "refused")
        self.assertEqual(checks["valuation_uncertainty"], "refused")
        self.assertEqual(checks["red_flag_coverage"], "refused")
        # The evidence-grounding core sub-check has no records here, so the multidimensional
        # generalization refuses even though the valuation refusal itself is honest.
        self.assertEqual(checks["generalization"], "refused")

    def test_failed_run_is_refused_for_generalization(self):
        record = record_from_fake()
        record["status"] = "error"
        checks = runner.acceptance_checks(record)
        self.assertEqual(checks["generalization"], "refused")


class GeneralizationTests(unittest.TestCase):
    def test_clean_record_passes_all_subchecks(self):
        verdict = runner.assess_generalization(record_from_fake())
        self.assertEqual(verdict["overall"], "pass")
        self.assertEqual(set(verdict["subchecks"]), set(runner.GENERALIZATION_SUBCHECK_NAMES))
        self.assertEqual(verdict["subchecks"]["no_ticker_specific_logic"]["status"], "verified_by_guard")
        self.assertEqual(verdict["subchecks"]["valuation_template_applicable"]["status"], "pass")
        for name in runner.GENERALIZATION_CORE_CHECKS:
            self.assertEqual(verdict["subchecks"][name]["status"], "pass", name)

    def test_value_alone_with_zero_drivers_and_no_resolution_is_partial_not_pass(self):
        record = record_from_fake()
        record["operating_drivers"] = {"available": True, "driver_count": 0, "discovered_kinds": [], "pair_count": 0, "coverage_complete": False, "refusal_count": 0}
        record["research_loop"].update(
            {
                "initial_gap_count": 2,
                "resolved_gap_count": 0,
                "remaining_gap_count": 2,
                "remaining_reasons": ["route_available", "route_available"],
            }
        )
        verdict = runner.assess_generalization(record)
        self.assertIsNotNone(record["base_value_per_share"])  # a numeric value exists
        self.assertEqual(verdict["subchecks"]["operating_driver_discovery"]["status"], "partial")
        self.assertEqual(verdict["subchecks"]["research_completeness"]["status"], "refused")
        self.assertEqual(verdict["overall"], "partial")
        self.assertNotEqual(verdict["overall"], "pass")

    def test_value_with_drivers_guidance_and_resolved_research_passes(self):
        record = record_from_fake()
        verdict = runner.assess_generalization(record)
        self.assertEqual(verdict["subchecks"]["operating_driver_discovery"]["status"], "pass")
        self.assertEqual(verdict["subchecks"]["research_completeness"]["status"], "pass")
        self.assertEqual(verdict["overall"], "pass")

    def test_reasoned_refusal_is_applicable_template_and_honest(self):
        record = record_from_fake()
        record.update({"base_value_per_share": None, "base_value_basis": None, "point_estimate_justified": False})
        record["valuation_refusal"] = {"refused": True, "reasons": ["valuation_refused_missing_market_price: no price"]}
        verdict = runner.assess_generalization(record)
        self.assertEqual(verdict["subchecks"]["valuation_template_applicable"]["status"], "pass")
        self.assertEqual(verdict["subchecks"]["honest_refusal"]["status"], "pass")
        self.assertEqual(verdict["overall"], "pass")

    def test_silent_valuation_failure_is_refused(self):
        record = record_from_fake()
        record.update({"base_value_per_share": None, "base_value_basis": None})
        record["valuation_refusal"] = {"refused": False, "reasons": []}
        verdict = runner.assess_generalization(record)
        self.assertEqual(verdict["subchecks"]["valuation_template_applicable"]["status"], "refused")
        self.assertEqual(verdict["subchecks"]["honest_refusal"]["status"], "refused")
        self.assertEqual(verdict["overall"], "refused")

    def test_malformed_records_are_refused(self):
        self.assertEqual(runner.assess_generalization({})["overall"], "refused")
        self.assertEqual(runner.assess_generalization({"ticker": "X", "status": "error"})["overall"], "refused")

    def test_default_fallback_classification_without_evidence_is_partial(self):
        record = record_from_fake()
        record["classification"].update({"archetype": "operating company", "canonical_archetype": "other", "ambiguity_status": "insufficient_evidence", "confidence": 0.2})
        verdict = runner.assess_generalization(record)
        self.assertEqual(verdict["subchecks"]["classification_appropriate"]["status"], "partial")
        self.assertEqual(verdict["overall"], "partial")

    def test_contradictory_freshness_flags_are_refused(self):
        record = record_from_fake()
        record["financial_freshness"] = {"status": "current_within_anchor", "anchor_may_understate": False, "preliminary_incorporated": True}
        verdict = runner.assess_generalization(record)
        self.assertEqual(verdict["subchecks"]["financial_statements_consistent"]["status"], "refused")
        self.assertEqual(verdict["overall"], "partial")

    def test_identity_missing_from_legacy_record_is_na(self):
        record = record_from_fake()
        record["identity"] = {"ticker": "", "name": "", "cik": ""}
        verdict = runner.assess_generalization(record)
        self.assertEqual(verdict["subchecks"]["issuer_identity_correct"]["status"], "na")
        self.assertEqual(verdict["overall"], "pass")


class AttributeChangeTests(unittest.TestCase):
    def test_changed_value_lists_only_applied_causes(self):
        record = record_from_fake()
        record["base_value_per_share"] = 112.0
        record["financial_freshness"]["preliminary_incorporated"] = True
        attribution = runner.attribute_change(100.0, record)
        self.assertEqual(attribution["status"], "changed")
        self.assertEqual(attribution["delta"], 12.0)
        self.assertEqual(attribution["delta_pct"], 12.0)
        self.assertFalse(attribution["unexplained"])
        causes = {cause["cause"] for cause in attribution["attributed_causes"]}
        self.assertEqual(causes, {"guidance_available_and_compared", "driver_forecast_applied", "accounting_bridge_applied", "preliminary_freshness_incorporated"})
        for cause in attribution["attributed_causes"]:
            self.assertTrue(cause["applied"])
            self.assertTrue(cause["evidence_field"])

    def test_accounting_bridge_never_listed_when_not_applied(self):
        record = record_from_fake()
        record["base_value_per_share"] = 112.0
        record["accounting_bridge"].update({"archetype": "software", "applies_to_forecast": False, "verification_status": "not_applicable"})
        attribution = runner.attribute_change(100.0, record)
        causes = [cause["cause"] for cause in attribution["attributed_causes"]]
        self.assertNotIn("accounting_bridge_applied", causes)
        self.assertNotIn("accounting", " ".join(causes))

    def test_accounting_bridge_listed_only_when_applied_and_verified(self):
        record = record_from_fake()
        record["base_value_per_share"] = 112.0
        listed = runner.attribute_change(100.0, record)
        self.assertIn("accounting_bridge_applied", [cause["cause"] for cause in listed["attributed_causes"]])
        record["accounting_bridge"]["verification_status"] = "verification_failed"
        unverified = runner.attribute_change(100.0, record)
        self.assertNotIn("accounting_bridge_applied", [cause["cause"] for cause in unverified["attributed_causes"]])

    def test_available_but_unapplied_driver_forecast_is_not_a_cause(self):
        record = record_from_fake()
        record["base_value_per_share"] = 112.0
        record["driver_forecast"]["applied"] = False
        attribution = runner.attribute_change(100.0, record)
        self.assertNotIn("driver_forecast_applied", [cause["cause"] for cause in attribution["attributed_causes"]])

    def test_guidance_available_without_comparison_is_not_a_cause(self):
        record = record_from_fake()
        record["base_value_per_share"] = 112.0
        record["guidance"].update({"agree": 0, "differ": 0, "incomparable": 2})
        attribution = runner.attribute_change(100.0, record)
        self.assertNotIn("guidance_available_and_compared", [cause["cause"] for cause in attribution["attributed_causes"]])

    def test_changed_value_without_applied_cause_is_unexplained(self):
        record = record_from_fake()
        record["base_value_per_share"] = 120.0
        record["guidance"]["available"] = False
        record["driver_forecast"]["applied"] = False
        record["accounting_bridge"]["applies_to_forecast"] = False
        record["accounting_bridge"]["verification_status"] = "not_applicable"
        record["research_loop"].update({"remaining_gap_count": 0, "remaining_reasons": []})
        attribution = runner.attribute_change(100.0, record)
        self.assertEqual(attribution["status"], "changed")
        self.assertEqual(attribution["attributed_causes"], [])
        self.assertTrue(attribution["unexplained"])
        self.assertIn("not fabricated", attribution["note"])

    def test_scenario_double_count_cause_requires_a_baseline_change(self):
        record = record_from_fake()
        record["base_value_per_share"] = 112.0
        unchanged = runner.attribute_change({"value": 100.0, "scenarios": {"double_count_status": {"bear": "resolved"}}}, record)
        self.assertNotIn("scenario_double_count_changed:bear=resolved->resolved", [cause["cause"] for cause in unchanged["attributed_causes"]])
        changed = runner.attribute_change({"value": 100.0, "scenarios": {"double_count_status": {"bear": "unresolved", "bull": "not_applicable"}}}, record)
        causes = [cause["cause"] for cause in changed["attributed_causes"]]
        self.assertIn("scenario_double_count_changed:bear=unresolved->resolved", causes)
        self.assertIn("scenario_double_count_changed:bull=not_applicable->unresolved", causes)

    def test_classification_canonical_change_is_a_cause(self):
        record = record_from_fake()
        record["base_value_per_share"] = 150.0
        attribution = runner.attribute_change(100.0, record, baseline_classification={"canonical_archetype": "software_saas"})
        self.assertIn("classification_changed:software_saas->media_streaming", [cause["cause"] for cause in attribution["attributed_causes"]])

    def test_no_baseline_returns_marker(self):
        attribution = runner.attribute_change(None, record_from_fake())
        self.assertEqual(attribution["status"], "no_baseline")
        self.assertIsNone(attribution["delta"])
        self.assertEqual(attribution["attributed_causes"], [])
        self.assertFalse(attribution["unexplained"])

    def test_identical_value_has_zero_delta_and_no_cause(self):
        record = record_from_fake()
        record["base_value_per_share"] = 123.4
        attribution = runner.attribute_change(123.4, record)
        self.assertEqual(attribution["status"], "unchanged")
        self.assertEqual(attribution["delta"], 0.0)
        self.assertEqual(attribution["delta_pct"], 0.0)
        self.assertEqual(attribution["attributed_causes"], [])


class FingerprintTests(unittest.TestCase):
    def test_fingerprint_is_deterministic_over_fixed_file_bytes(self):
        with tempfile.TemporaryDirectory() as tmpdirname:
            root = Path(tmpdirname)
            (root / "a.py").write_bytes(b"alpha source")
            (root / "b.py").write_bytes(b"beta source")
            first = runner.implementation_fingerprint(root, files=("a.py", "b.py"), git_head="deadbeef")
            second = runner.implementation_fingerprint(root, files=("a.py", "b.py"), git_head="deadbeef")
            self.assertEqual(first["sha256"], second["sha256"])
            self.assertEqual(first["git_head"], "deadbeef")
            self.assertEqual(first["files"]["a.py"], hashlib.sha256(b"alpha source").hexdigest())
            (root / "b.py").write_bytes(b"beta source changed")
            third = runner.implementation_fingerprint(root, files=("a.py", "b.py"), git_head="deadbeef")
            self.assertNotEqual(first["sha256"], third["sha256"])

    def test_missing_fingerprint_file_is_recorded_not_raised(self):
        with tempfile.TemporaryDirectory() as tmpdirname:
            fingerprint = runner.implementation_fingerprint(Path(tmpdirname), files=("missing.py",), git_head="x")
        self.assertEqual(fingerprint["files"]["missing.py"], "missing")

    def test_fingerprint_is_recorded_in_report_and_markdown_header(self):
        fingerprint = {"algorithm": "sha256", "sha256": "abc123", "git_head": "deadbeef", "files": {}}
        report = _report(fingerprint=fingerprint)
        self.assertEqual(report["implementation_fingerprint"], fingerprint)
        markdown = runner.render_markdown(report)
        self.assertIn("Implementation fingerprint: `abc123` (git `deadbeef`)", markdown)


class ReportConsistencyTests(unittest.TestCase):
    def test_consistent_report_passes(self):
        report = _report()
        self.assertEqual(runner.assert_report_consistency(report)["status"], "passed")

    def test_planted_markdown_mismatch_raises(self):
        report = _report()
        original = runner.render_markdown

        def tampered(render_report):
            lines = original(render_report).splitlines()
            for index, line in enumerate(lines):
                if line.startswith("| AAA (standard) |"):
                    cells = runner._split_markdown_row(line)
                    cells[-1] = "refused"
                    lines[index] = "| " + " | ".join(cells) + " |"
                    break
            return "\n".join(lines)

        with mock.patch.object(runner, "render_markdown", side_effect=tampered), self.assertRaises(runner.ReportConsistencyError):
            runner.assert_report_consistency(report)

    def test_planted_base_value_mismatch_raises(self):
        report = _report()
        original = runner.render_markdown

        def tampered(render_report):
            lines = original(render_report).splitlines()
            for index, line in enumerate(lines):
                if line.startswith("| 1 | AAA | standard |"):
                    cells = runner._split_markdown_row(line)
                    cells[4] = "999.00"
                    lines[index] = "| " + " | ".join(cells) + " |"
                    break
            return "\n".join(lines)

        with mock.patch.object(runner, "render_markdown", side_effect=tampered), self.assertRaises(runner.ReportConsistencyError):
            runner.assert_report_consistency(report)

    def test_failure_writes_artifacts_with_failed_marker(self):
        report = _report()
        original = runner.render_markdown

        def tampered(render_report):
            lines = original(render_report).splitlines()
            for index, line in enumerate(lines):
                if line.startswith("| AAA (standard) |"):
                    cells = runner._split_markdown_row(line)
                    cells[-1] = "refused"
                    lines[index] = "| " + " | ".join(cells) + " |"
                    break
            return "\n".join(lines)

        with tempfile.TemporaryDirectory() as tmpdirname:
            tmp = Path(tmpdirname)
            with mock.patch.object(runner, "render_markdown", side_effect=tampered), self.assertRaises(runner.ReportConsistencyError):
                runner._finalize_artifacts(tmp / "package_n.json", tmp / "package_n.md", report)
            payload = json.loads((tmp / "package_n.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["consistency_check"], "failed")
            self.assertIn("Markdown/JSON disagreement", payload["consistency_error"])
            self.assertIn("Consistency check: **failed**", (tmp / "package_n.md").read_text(encoding="utf-8"))


def _report(*, fingerprint: dict | None = None) -> dict:
    quick = record_for("AAA", "quick", 100.0, order=0)
    standard = record_for("AAA", "standard", 110.0, order=1)
    return runner.assemble_report(
        tickers=["AAA"],
        depths=["quick", "standard"],
        as_of=datetime(2026, 12, 20, tzinfo=UTC),
        cache_dir=Path(".cache/invest/analyze"),
        runs=[quick, standard],
        unattempted=[],
        baselines={"AAA": {"value": 100.0}},
        known_tickers={"AAA"},
        total_budget_eur=4.0,
        budget_per_run_eur=0.6,
        prior_spend_eur=0.4,
        spent_eur=0.2,
        generated_at=datetime(2026, 12, 24, tzinfo=UTC),
        fingerprint=fingerprint,
    )


class SummarizeCostsTests(unittest.TestCase):
    def test_sums_run_costs_and_prior_spend(self):
        runs = [
            {"status": "ok", "cost_eur": 0.1},
            {"status": "ok", "cost_eur": 0.2},
            {"status": "error", "cost_eur": 0.05},
        ]
        summary = runner.summarize_costs(runs, 0.4, total_budget_eur=1.0)
        self.assertEqual(summary["run_count"], 3)
        self.assertEqual(summary["ok_runs"], 2)
        self.assertEqual(summary["error_runs"], 1)
        self.assertAlmostEqual(summary["run_costs_eur"], 0.35)
        self.assertAlmostEqual(summary["prior_spend_eur"], 0.4)
        self.assertAlmostEqual(summary["cumulative_spend_eur"], 0.75)
        self.assertAlmostEqual(summary["remaining_budget_eur"], 0.65)
        self.assertTrue(summary["within_budget"])
        self.assertFalse(summary["budget_exhausted"])

    def test_budget_exhausted_marker(self):
        runs = [{"status": "ok", "cost_eur": 0.9}, {"status": "budget_exhausted", "cost_eur": 0.0}]
        summary = runner.summarize_costs(runs, 0.4, total_budget_eur=1.0)
        self.assertTrue(summary["budget_exhausted"])
        self.assertEqual(summary["budget_exhausted_runs"], 1)
        self.assertTrue(summary["within_budget"])  # batch spend 0.9 is within the cap; the marker records the pre-run stop
        self.assertAlmostEqual(summary["cumulative_spend_eur"], 1.3)

    def test_ceiling_marker_absent_without_total_budget(self):
        summary = runner.summarize_costs([{"status": "ok", "cost_eur": 0.1}], 0.4)
        self.assertNotIn("within_budget", summary)
        self.assertAlmostEqual(summary["cumulative_spend_eur"], 0.5)


class ParseAndScopeTests(unittest.TestCase):
    def test_parse_as_of_requires_timezone(self):
        self.assertEqual(runner.parse_as_of("2026-12-20T00:00:00Z").isoformat(), "2026-12-20T00:00:00+00:00")
        with self.assertRaises(ValueError):
            runner.parse_as_of("2026-12-20T00:00:00")

    def test_split_csv(self):
        self.assertEqual(runner.split_csv("NFLX, adbe ,,KO"), ["NFLX", "adbe", "KO"])
        self.assertEqual(runner.split_csv(None), [])


class _FakeHttpClient:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class _FakeClient:
    def __init__(self, *, api_key, budget_eur, http=None, cache_dir=None):
        self.api_key = api_key
        self.budget_eur = float(budget_eur)
        self.http = http
        self.cache_dir = cache_dir
        self.spent_eur = 0.0


class _BudgetExceeded(Exception):
    pass


def _fake_pipeline(*, cost_per_run: float = 0.0, fail_after_runs: int | None = None):
    state = {"calls": 0}

    def analyze_ticker(ticker, *, as_of=None, research_depth="standard", budget_eur=None, refresh=False, cache_dir=None, ai_client=None, **kwargs):
        state["calls"] += 1
        if fail_after_runs is not None and state["calls"] > fail_after_runs:
            ai_client.spent_eur += cost_per_run
            raise _BudgetExceeded("simulated hard cap")
        ai_client.spent_eur += cost_per_run
        result = fake_result()
        result["ticker"] = ticker
        result["research_depth"] = research_depth
        result["identity"] = {**result["identity"], "ticker": ticker, "name": f"{ticker} Inc"}
        result["as_of"] = as_of.isoformat().replace("+00:00", "Z")
        return result

    return {
        "analyze_ticker": analyze_ticker,
        "BudgetExceededError": _BudgetExceeded,
        "OpenAIClient": _FakeClient,
        "env": lambda name, default=None: "test-key",
        "sec_user_agent": lambda: "test-agent",
        "CachedHttpClient": _FakeHttpClient,
    }


class BatchOrchestrationTests(unittest.TestCase):
    def _args(self, tmp: Path, **overrides):
        argv = [
            "--tickers",
            "AAA,BBB",
            "--depths",
            "quick,standard",
            "--as-of",
            "2026-12-20T00:00:00Z",
            "--cache-dir",
            str(tmp / "cache"),
            "--total-budget",
            "1.0",
            "--budget-per-run",
            "0.4",
            "--out-json",
            str(tmp / "package_n.json"),
            "--out-md",
            str(tmp / "package_n.md"),
        ]
        argv.extend(overrides.pop("extra", []))
        return runner.build_parser().parse_args(argv)

    def test_pre_run_gate_stops_with_budget_exhausted_record(self):
        with tempfile.TemporaryDirectory() as tmpdirname:
            tmp = Path(tmpdirname)
            args = self._args(tmp)
            with mock.patch.object(runner, "_load_pipeline", return_value=_fake_pipeline(cost_per_run=0.3)), contextlib.redirect_stdout(io.StringIO()):
                report = runner.run_batch(args)
            statuses = [(run["ticker"], run["depth"], run["status"]) for run in report["runs"]]
            self.assertEqual(
                statuses,
                [
                    ("AAA", "quick", "ok"),
                    ("AAA", "standard", "ok"),
                    ("BBB", "quick", "ok"),
                    ("BBB", "standard", "budget_exhausted"),
                ],
            )
            self.assertEqual(report["unattempted_runs"], [])
            self.assertEqual(report["run_status"], "partial")
            self.assertEqual(report["consistency_check"], "passed")
            self.assertAlmostEqual(report["budget"]["spent_eur"], 0.9)
            self.assertAlmostEqual(report["cost_summary"]["cumulative_spend_eur"], 1.3)
            self.assertTrue(report["cost_summary"]["within_budget"])
            self.assertTrue((tmp / "package_n.json").is_file())
            self.assertTrue((tmp / "package_n.md").is_file())

    def test_hard_budget_error_stops_batch_and_records_cost(self):
        with tempfile.TemporaryDirectory() as tmpdirname:
            tmp = Path(tmpdirname)
            args = self._args(tmp)
            with mock.patch.object(runner, "_load_pipeline", return_value=_fake_pipeline(cost_per_run=0.1, fail_after_runs=1)), contextlib.redirect_stdout(io.StringIO()):
                report = runner.run_batch(args)
            statuses = [run["status"] for run in report["runs"]]
            self.assertEqual(statuses, ["ok", "budget_exhausted"])
            self.assertEqual(len(report["unattempted_runs"]), 2)
            self.assertAlmostEqual(report["runs"][-1]["cost_eur"], 0.1)
            self.assertIn("budget_exhausted", report["runs"][-1]["error"])

    def test_fingerprint_is_included_and_written_out(self):
        with tempfile.TemporaryDirectory() as tmpdirname:
            tmp = Path(tmpdirname)
            fingerprint_path = tmp / "fingerprint.json"
            args = self._args(tmp, extra=["--fingerprint-out", str(fingerprint_path)])
            with mock.patch.object(runner, "_load_pipeline", return_value=_fake_pipeline()), contextlib.redirect_stdout(io.StringIO()):
                report = runner.run_batch(args)
            fingerprint = report["implementation_fingerprint"]
            self.assertEqual(fingerprint, json.loads(fingerprint_path.read_text(encoding="utf-8")))
            self.assertEqual(len(fingerprint["sha256"]), 64)
            self.assertEqual(set(fingerprint["files"]), set(runner.FINGERPRINT_FILES))
            self.assertIn(f"Implementation fingerprint: `{fingerprint['sha256']}`", (tmp / "package_n.md").read_text(encoding="utf-8"))

    def test_assemble_report_renders_all_required_sections(self):
        report = _report()
        self.assertEqual(report["run_status"], "complete")
        self.assertEqual(len(report["acceptance"]), 1)
        self.assertEqual(set(report["acceptance"][0]["checks"]), set(runner.CHECK_NAMES))
        self.assertEqual(report["acceptance"][0]["generalization"]["overall"], report["acceptance"][0]["checks"]["generalization"])
        self.assertEqual(report["classification_scope"], [{"ticker": "AAA", "scope": "known"}])
        markdown = runner.render_markdown(report)
        for heading in (
            "## 1. Run matrix and costs",
            "## 2. Depth benefit",
            "## 3. Valuation attribution",
            "## 4. Acceptance checks",
            "## 5. Known vs unseen tickers",
            "## 6. Budget accounting",
        ):
            self.assertIn(heading, markdown)
        self.assertIn("AAA", markdown)
        self.assertIn("guidance_available_and_compared", markdown)
        self.assertIn("`issuer_identity_correct`", markdown)


if __name__ == "__main__":
    unittest.main()
