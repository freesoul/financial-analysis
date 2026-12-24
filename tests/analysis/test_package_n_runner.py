"""Offline tests for the Package N acceptance runner (Milestone 7.2G).

The runner script is imported by path; no live pipeline, provider or AI call is executed here.
The fake analysis result mirrors the landed R9/R3/R4 structure but stays small, and asserts that
only the compact fields are copied out of it.
"""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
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
        "profile": {
            "price": 100.0,
            "classification": {
                "archetype": "operating company",
                "sector": "Technology",
                "confidence": 0.78,
                "ambiguity": None,
                "secondary_archetypes": ["software", "platform"],
                "primary_activity": "software subscriptions " * 20,
            },
        },
        "financial_package": {"raw": "x" * 4096},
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
            "pairs": [{"pair_id": "volume_x_price"}],
            "coverage": {"complete": True, "coverage_fraction": 0.95},
        },
        "geopolitical_exposure": {
            "coverage": {"revenue_geography_known": True, "assets_geography_known": False},
            "exposures": [{"jurisdiction": "US"}, {"jurisdiction": "EU"}],
        },
        "news_evidence_assessment": {"summary": {"verified": 2, "single_source": 0, "conflicting": 0, "discovery_only": 1, "irrelevant": 3, "stale": 0, "unknown": 0}},
        "accounting_bridge": {
            "archetype": "streaming",
            "applies_to_forecast": True,
            "reliability_cap": None,
            "limitation": None,
        },
        "accounting_bridge_verification": {"status": "verified", "fcff_delta_year1": -12.5},
        "redflag_coverage": {"overall": "fully_assessed", "assessed_fraction": 0.82, "per_rule": {"rule": {}}},
        "red_flags": {"coverage": {"overall": "fully_assessed", "assessed_fraction": 0.82}},
        "research_loop": {
            "stopping_reasons": ["all_gaps_resolved"],
            "unresolved_material_blockers": [],
            "final_gaps": [{"gap_id": "g1", "status": "resolved"}, {"gap_id": "g2", "status": "resolved"}],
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
        "valuation": {"raw": "x" * 4096},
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
                "base_value_per_share",
                "base_value_basis",
                "point_estimate_justified",
                "classification",
                "financial_freshness",
                "guidance",
                "operating_drivers",
                "geopolitical",
                "news",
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
        self.assertEqual(record["base_value_per_share"], 123.4)
        self.assertEqual(record["base_value_basis"], "published")
        self.assertEqual(record["classification"]["archetype"], "operating company")
        self.assertEqual(record["classification"]["ambiguity_status"], "none")
        self.assertLessEqual(len(record["classification"]["primary_activity"]), 200)
        self.assertTrue(record["classification"]["primary_activity"].endswith("..."))
        self.assertEqual(record["guidance"]["agree"], 2)
        self.assertEqual(record["guidance"]["differ"], 1)
        self.assertEqual(record["guidance"]["management_quality"], "high")
        self.assertEqual(record["operating_drivers"]["pair_count"], 1)
        self.assertTrue(record["operating_drivers"]["coverage_complete"])
        self.assertTrue(record["geopolitical"]["revenue_geography_known"])
        self.assertEqual(record["geopolitical"]["exposure_count"], 2)
        self.assertEqual(record["news"]["verified"], 2)
        self.assertEqual(record["accounting_bridge"]["verification_status"], "verified")
        self.assertEqual(record["accounting_bridge"]["fcff_delta_year1"], -12.5)
        self.assertEqual(record["redflag_coverage"]["status"], "fully_assessed")
        self.assertEqual(record["redflag_coverage"]["assessed_fraction"], 0.82)
        self.assertEqual(record["research_loop"]["resolved_gap_count"], 2)
        self.assertEqual(record["research_loop"]["unresolved_blocker_count"], 0)
        self.assertEqual(record["dependencies"]["quantified_edges"], 3)
        self.assertEqual(record["dependencies"]["affecting_valuation"], 2)
        self.assertEqual(record["scenarios"]["double_count_status"], {"bear": "resolved", "base": "not_applicable", "bull": "unresolved"})
        self.assertEqual(record["scenarios"]["value_range"], {"low": 70.0, "base": 123.4, "high": 160.0})
        self.assertEqual(record["confidence_overall"], 68.5)
        self.assertEqual(record["eligibility_status"], "portfolio_risk_only")
        self.assertEqual(record["valuation_freshness"]["status"], "quotes_within_requested_cutoff")
        # The multi-MB bodies are never copied.
        for absent in ("profile", "financial_package", "valuation", "evidence", "dependencies_raw"):
            self.assertNotIn(absent, record)

    def test_uses_conditional_value_when_published_missing(self):
        result = fake_result(base_value_per_share_published=None, base_value_per_share_conditional=99.5, point_estimate_justified=False)
        record = runner.extract_run_record(result, "FAKE", "quick")
        self.assertEqual(record["base_value_per_share"], 99.5)
        self.assertEqual(record["base_value_basis"], "conditional")
        self.assertFalse(record["point_estimate_justified"])

    def test_missing_sections_degrade_explicitly(self):
        record = runner.extract_run_record({"ticker": "empty"}, "empty", "deep")
        self.assertEqual(record["status"], "ok")
        self.assertIsNone(record["base_value_per_share"])
        self.assertEqual(record["guidance"]["management_quality"], "unknown")
        self.assertFalse(record["guidance"]["available"])
        self.assertEqual(record["research_loop"]["resolved_gap_count"], 0)
        self.assertEqual(record["eligibility_status"], "unknown")


class DepthBenefitTests(unittest.TestCase):
    def test_standard_and_deep_add_incremental_information(self):
        quick = record_from_fake()
        quick.update({"depth": "quick", "base_value_per_share": 100.0})
        quick["guidance"]["available"] = False
        quick["operating_drivers"]["available"] = False
        quick["geopolitical"]["revenue_geography_known"] = False
        quick["geopolitical"]["exposure_count"] = 0
        quick["research_loop"]["resolved_gap_count"] = 0
        quick["confidence_label"] = "medium"
        quick["confidence_overall"] = 60.0

        standard = record_from_fake()
        standard.update({"depth": "standard", "base_value_per_share": 110.0})
        standard["research_loop"]["resolved_gap_count"] = 2
        standard["geopolitical"]["revenue_geography_known"] = False
        standard["geopolitical"]["exposure_count"] = 0
        standard["confidence_overall"] = 62.0

        deep = record_from_fake()
        deep.update({"depth": "deep", "base_value_per_share": 118.0})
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
        self.assertIn("research_loop:+2 resolved gaps", quick_to_standard["additional_information"])
        self.assertEqual(quick_to_standard["base_value_delta"], 10.0)
        self.assertEqual(standard_to_deep["to_depth"], "deep")
        self.assertIn("research_loop:+2 resolved gaps", standard_to_deep["additional_information"])
        self.assertIn("revenue geography coverage added", standard_to_deep["additional_information"])
        self.assertEqual(standard_to_deep["lower_uncertainty_bearer"], "deep")
        self.assertEqual(standard_to_deep["uncertainty_change"], "improved")
        self.assertEqual(result["lower_uncertainty_depth"], "deep")

    def test_transition_without_changes_reports_empty_additions(self):
        quick = record_from_fake()
        quick.update({"depth": "quick", "base_value_per_share": 100.0})
        standard = copy.deepcopy(quick)
        standard["depth"] = "standard"
        result = runner.depth_benefit([quick, standard])
        self.assertEqual(result["transitions"][0]["additional_information"], [])
        self.assertEqual(result["transitions"][0]["lower_uncertainty_bearer"], "tie")
        self.assertEqual(result["transitions"][0]["uncertainty_change"], "unchanged")

    def test_error_records_are_ignored(self):
        quick = record_from_fake()
        quick.update({"depth": "quick"})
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
            "applies_to_forecast": False,
            "reliability_cap": None,
            "verification_status": "not_applicable",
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
        record["financial_freshness"] = {"status": None, "anchor_may_understate": False, "preliminary_incorporated": False}
        record["guidance"] = {"available": False, "management_quality": "unknown", "agree": 0, "differ": 0, "incomparable": 0}
        record["dependencies"] = {"quantified_edges": 0, "qualitative_count": 0, "affecting_valuation": 0}
        record["news"] = {}
        record["redflag_coverage"] = {"status": "unassessed", "assessed_fraction": 0.0}
        checks = runner.acceptance_checks(record)
        self.assertEqual(checks["financial_freshness"], "refused")
        self.assertEqual(checks["economic_dependencies"], "refused")
        self.assertEqual(checks["quantitative_transmission"], "refused")
        self.assertEqual(checks["source_relevance"], "refused")
        self.assertEqual(checks["valuation_uncertainty"], "refused")
        self.assertEqual(checks["red_flag_coverage"], "refused")
        self.assertEqual(checks["generalization"], "partial")

    def test_failed_run_is_refused_for_generalization(self):
        record = record_from_fake()
        record["status"] = "error"
        checks = runner.acceptance_checks(record)
        self.assertEqual(checks["generalization"], "refused")


class AttributeChangeTests(unittest.TestCase):
    def test_changed_value_lists_observed_causes_only(self):
        record = record_from_fake()
        record["base_value_per_share"] = 112.0
        record["financial_freshness"]["preliminary_incorporated"] = True
        attribution = runner.attribute_change(100.0, record)
        self.assertEqual(attribution["status"], "changed")
        self.assertEqual(attribution["delta"], 12.0)
        self.assertEqual(attribution["delta_pct"], 12.0)
        for cause in (
            "guidance_available",
            "operating_drivers_available",
            "accounting_bridge_applied",
            "preliminary_freshness_incorporated",
            "scenario_double_count:bear=resolved",
            "scenario_double_count:bull=unresolved",
        ):
            self.assertIn(cause, attribution["candidate_causes"])

    def test_no_baseline_returns_marker(self):
        attribution = runner.attribute_change(None, record_from_fake())
        self.assertEqual(attribution["status"], "no_baseline")
        self.assertIsNone(attribution["delta"])
        self.assertEqual(attribution["candidate_causes"], [])

    def test_identical_value_has_zero_delta_and_no_cause(self):
        record = record_from_fake()
        record["base_value_per_share"] = 123.4
        attribution = runner.attribute_change(123.4, record)
        self.assertEqual(attribution["status"], "unchanged")
        self.assertEqual(attribution["delta"], 0.0)
        self.assertEqual(attribution["delta_pct"], 0.0)
        self.assertEqual(attribution["candidate_causes"], [])

    def test_changed_value_without_observed_driver_is_not_attributed(self):
        record = record_from_fake()
        record["base_value_per_share"] = 120.0
        record["guidance"]["available"] = False
        record["operating_drivers"]["available"] = False
        record["accounting_bridge"]["applies_to_forecast"] = False
        record["financial_freshness"] = {"status": "current_within_anchor", "anchor_may_understate": False, "preliminary_incorporated": False}
        record["scenarios"]["double_count_status"] = {"base": "not_applicable"}
        attribution = runner.attribute_change(100.0, record)
        self.assertEqual(attribution["status"], "changed")
        self.assertEqual(attribution["candidate_causes"], [])
        self.assertIn("not fabricated", attribution["note"])

    def test_classification_change_is_a_candidate_when_baseline_records_it(self):
        record = record_from_fake()
        record["base_value_per_share"] = 150.0
        attribution = runner.attribute_change(100.0, record, baseline_classification={"archetype": "equity REIT"})
        self.assertIn("classification_changed:equity REIT->operating company", attribution["candidate_causes"])

    def test_baseline_mapping_with_value_and_classification(self):
        record = record_from_fake()
        record["base_value_per_share"] = 150.0
        attribution = runner.attribute_change({"value": 100.0, "classification": {"archetype": "bank"}}, record)
        self.assertEqual(attribution["status"], "changed")
        self.assertIn("classification_changed:bank->operating company", attribution["candidate_causes"])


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

    def test_assemble_report_renders_all_required_sections(self):
        quick = record_from_fake()
        quick.update({"ticker": "AAA", "depth": "quick", "base_value_per_share": 100.0})
        standard = record_from_fake()
        standard.update({"ticker": "AAA", "depth": "standard", "base_value_per_share": 110.0, "order": 1})
        report = runner.assemble_report(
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
        )
        self.assertEqual(report["run_status"], "complete")
        self.assertEqual(len(report["acceptance"]), 1)
        self.assertEqual(set(report["acceptance"][0]["checks"]), set(runner.CHECK_NAMES))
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
        self.assertIn("guidance_available", markdown)


if __name__ == "__main__":
    unittest.main()
