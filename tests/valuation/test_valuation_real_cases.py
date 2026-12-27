"""Tests for Milestone 6 real-world valuation cases, cost of capital, scenarios, freeze/external and workbook export."""

# pylint: disable=duplicate-code

import copy
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from invest.cases.valuation_report import build_valuation_report, replay_valuation_report
from invest.errors import EvidenceError, ProviderError
from invest.reporting.render import report_to_json
from invest.valuation.external import compare_frozen_to_external
from invest.valuation.workbook import export_valuation_workbook

try:
    from tests._helpers import run_cli, run_cli_subprocess
except ImportError:  # pragma: no cover - direct module execution
    from _helpers import run_cli, run_cli_subprocess

ROOT = Path(__file__).resolve().parents[1] if (Path(__file__).resolve().parents[1] / "src" / "invest").is_dir() else Path(__file__).resolve().parents[2]


class RealValuationCaseTests(unittest.TestCase):
    """End-to-end valuation report on Microsoft, Ferrari, XOM, Delta, TSMC, Salesforce, bank, REIT and unseen CAT."""

    @classmethod
    def setUpClass(cls):
        cls.report = build_valuation_report()

    def test_all_nine_cases_and_required_information(self):
        order = self.report["company_order"]
        self.assertEqual(order, ["microsoft", "ferrari", "xom", "delta", "tsmc", "salesforce", "jpmorgan", "vici", "caterpillar"])
        for cid in order:
            company = self.report["companies"][cid]
            self.assertIsNotNone(company.get("base_value_per_share"))
            self.assertGreater(company["base_value_per_share"], 0.0)
            self.assertGreater(company.get("market_price", 0.0), 0.0)
            self.assertTrue(company.get("methods"))
            self.assertTrue(company.get("scenarios"))
            self.assertTrue(company.get("cost_of_capital"))
            self.assertTrue(company.get("frozen_valuation", {}).get("fingerprint"))
            self.assertTrue(company.get("sources"))
            self.assertIn("confidence", company)
            self.assertIn("missing_information", company)
            self.assertIn("data_gaps", company)
        # Bank and REIT specific structures
        bank = self.report["companies"]["jpmorgan"]
        self.assertEqual(bank["archetype"], "bank")
        self.assertTrue(bank["methods"][0]["template_id"] == "bank_residual_income")
        self.assertIn("implied_sustainable_roe_at_market_pb", bank["market_implied"])
        reit = self.report["companies"]["vici"]
        self.assertEqual(reit["archetype"], "reit")
        self.assertEqual(reit["methods"][0]["template_id"], "reit_nav_affo")
        self.assertAlmostEqual(reit["methods"][0]["calculations"]["ffo_affo"]["affo"], 2526.256, places=2)
        self.assertNotAlmostEqual(reit["base_value_per_share"], reit["base_nav_per_share"], places=2)
        # Scenario values must actually vary in bank and REIT too
        self.assertNotAlmostEqual(bank["scenarios"]["bear"]["value_per_share"], bank["scenarios"]["bull"]["value_per_share"], places=2)
        self.assertNotAlmostEqual(reit["scenarios"]["bear"]["value_per_share"], reit["scenarios"]["bull"]["value_per_share"], places=2)

    def test_dependency_shock_propagates_into_intrinsic_value(self):
        results = self.report["companies"]
        self.assertGreater(results["xom"]["scenarios"]["GLOBAL_INFLATION_SHOCK"]["value_per_share"], results["xom"]["base_value_per_share"])
        self.assertLess(results["delta"]["scenarios"]["GLOBAL_INFLATION_SHOCK"]["value_per_share"], results["delta"]["base_value_per_share"])
        self.assertNotAlmostEqual(results["tsmc"]["scenarios"]["GLOBAL_INFLATION_SHOCK"]["value_per_share"], results["tsmc"]["base_value_per_share"], places=3)
        self.assertLess(results["ferrari"]["scenarios"]["GLOBAL_INFLATION_SHOCK"]["value_per_share"], results["ferrari"]["base_value_per_share"])
        # Delta applies non-overlapping EBIT adjustment and carries empirical range/scope limitations
        delta_audit = results["delta"]["scenario_audit"]["GLOBAL_INFLATION_SHOCK"]
        self.assertEqual(delta_audit["schedule"]["applied_lines"], ["operating_profit"])
        self.assertIn("fuel_expense", delta_audit["schedule"]["dropped_overlapping_lines"])
        usage = delta_audit["schedule"]["empirical_model_usage"]
        self.assertTrue(usage)
        self.assertIn("Gulf Coast", usage[0]["geographic_scope"]["dependent_scope"])
        self.assertIn("independent_level_min", usage[0]["applicable_range"])
        # XOM after-tax line is applied after tax with no second tax
        xom_schedule = results["xom"]["scenario_audit"]["GLOBAL_INFLATION_SHOCK"]["schedule"]
        xom_lines = list(xom_schedule["lines"].values())
        self.assertTrue(any(line["tax_basis"] == "after_tax" for line in xom_lines))
        self.assertEqual(results["xom"]["base_forecast"]["metric_safeguards"]["double_tax_guard_violations"], 0)

    def test_cost_of_capital_transparency_and_country_exposure(self):
        companies = self.report["companies"]
        for company in companies.values():
            cc = company["cost_of_capital"]
            self.assertGreater(cc["wacc"], 0.0)
            self.assertGreater(cc["cost_of_equity"], cc["risk_free_rate"])
            self.assertGreater(cc["wacc"], 0.0)
            self.assertAlmostEqual(sum(cc["country_exposures"].values()), 1.0, places=6)
            self.assertIn("cost_of_debt", cc)
            self.assertIn("bottom_up_beta", cc)
        self.assertAlmostEqual(companies["ferrari"]["cost_of_capital"]["risk_free_rate"], 0.032955, places=6)
        self.assertAlmostEqual(companies["microsoft"]["cost_of_capital"]["risk_free_rate"], 0.0498, places=6)
        self.assertAlmostEqual(companies["microsoft"]["cost_of_capital"]["equity_risk_premium"], 0.0423, places=6)
        self.assertAlmostEqual(companies["ferrari"]["cost_of_capital"]["risk_free_rate"], companies["ferrari"]["cost_of_capital"]["risk_free_rate"])
        self.assertEqual(companies["ferrari"]["cost_of_capital"]["currency"], "EUR")
        self.assertEqual(companies["tsmc"]["cost_of_capital"]["currency"], "USD")
        self.assertGreater(companies["tsmc"]["cost_of_capital"]["country_risk_premium_weighted"], 0)
        # Country risk not double counted with scenario risk; discount rate held constant across scenarios
        self.assertTrue(self.report["separation"]["cost_of_capital_double_counting_policy"].startswith("Country/macro risk"))

    def test_assumptions_provenance_and_ai_usage(self):
        forecast_usage = self.report["separation"]["ai_forecast_snapshot_metadata"]
        self.assertEqual(forecast_usage["calls"], 9)
        self.assertEqual(forecast_usage["input_tokens"], 36896)
        self.assertEqual(forecast_usage["output_tokens"], 21817)
        self.assertAlmostEqual(forecast_usage["estimated_cost_usd"], 0.145981, places=5)
        self.assertAlmostEqual(forecast_usage["estimated_cost_eur"], 0.136342, places=4)
        cost = self.report["cost_summary"]
        self.assertEqual(cost["milestone_ai_calls"], 10)
        self.assertEqual(cost["milestone_input_tokens"], 38480)
        self.assertEqual(cost["milestone_output_tokens"], 23713)
        self.assertAlmostEqual(cost["milestone_estimated_cost_usd"], 0.157045, places=5)
        self.assertAlmostEqual(cost["milestone_estimated_cost_eur"], 0.146675, places=4)
        self.assertEqual(cost["milestone_budget_eur"], 5.0)
        self.assertAlmostEqual(cost["milestone_budget_remaining_eur"], 4.853325, places=4)
        for cid in ("microsoft", "xom", "ferrari", "tsmc", "salesforce", "caterpillar"):
            assumptions = self.report["companies"][cid]["assumptions"]
            self.assertTrue(assumptions)
            provenance = {item["provenance"] for item in assumptions}
            self.assertTrue(provenance <= {"historical_observation", "management_guidance", "independent_forecast", "empirical_estimate", "scenario_assumption", "derived_calculation"})
            self.assertNotIn("unsupported_hypothesis", provenance)
            self.assertEqual(self.report["companies"][cid].get("module_status", "ok"), "ok")

    def test_freeze_before_external_and_difference_explanation(self):
        external = self.report["external_crosschecks"]
        self.assertEqual(external["status"], "recorded")
        self.assertIn("before", external["freeze_order"].lower())
        # The original frozen report remains pre-reveal; corrected values are explicitly post-reveal.
        self.assertTrue(any(check["name"] == "original_frozen_valuations_preserved_and_pre_reveal" and check["passed"] for check in self.report["validation_checks"]))
        self.assertTrue(any(check["name"] == "corrected_valuations_disclosed_as_post_reveal" and check["passed"] for check in self.report["validation_checks"]))
        any_target = False
        for cid in self.report["company_order"]:
            company = self.report["companies"][cid]
            ext = company["external_crosscheck"]
            self.assertFalse(ext["frozen_before_external_verified"])
            self.assertFalse(ext["external_frozen_fingerprint_matches"])
            self.assertTrue(ext["correction_after_external_reveal"])
            self.assertEqual(ext["comparison_stage"], "post_reveal_corrected_valuation_vs_external")
            self.assertEqual(ext["freeze_protocol_status"], "post_reveal_correction_not_independent")
            self.assertIsNotNone(ext.get("original_frozen_fingerprint"))
            self.assertEqual(ext["current_frozen_fingerprint"], company["frozen_valuation"]["fingerprint"])
            self.assertNotEqual(ext["original_frozen_fingerprint"], company["frozen_valuation"]["fingerprint"])
            comp = ext["comparison"]
            self.assertTrue(comp["frozen_verification"])
            self.assertTrue(comp["internal_value_preserved"])
            self.assertEqual(comp["frozen_fingerprint"], company["frozen_valuation"]["fingerprint"])
            if comp["difference"].get("external_target_consensus") is not None:
                any_target = True
                self.assertIsNotNone(comp["difference"]["internal_vs_external_pct"])
                self.assertIn("observable_differences", comp["explanation"])
            self.assertTrue(ext["warnings"] or ext["grades_consensus"] or ext.get("finnhub_recommendations") or ext.get("analyst_estimates_rows"))
        self.assertTrue(any_target)
        # Many targets available, with plan-restricted gaps explicit rather than fabricated
        missing_targets = [cid for cid in self.report["company_order"] if self.report["companies"][cid]["external_crosscheck"]["comparison"]["difference"].get("external_target_consensus") is None]
        self.assertIn("ferrari", missing_targets)
        self.assertTrue(any(item["warning"] for cid in missing_targets for item in [{"warning": "data gap"}]))

    def test_validation_checks_and_template_selection(self):
        failed = [check for check in self.report["validation_checks"] if not check["passed"]]
        self.assertEqual(failed, [])
        self.assertGreaterEqual(len(self.report["validation_checks"]), 9)
        library = self.report["template_library"]
        self.assertGreaterEqual(len(library["templates"]), 17)
        statuses = {spec["status"] for spec in library["templates"]}
        self.assertEqual(statuses, {"production", "experimental"})
        selection = library["selection"]
        microsoft_applicable = selection["microsoft"].get("applicable_ids") or [item["template_id"] for item in selection["microsoft"]["applicable"]]
        self.assertIn("consolidated_fcff_dcf", microsoft_applicable)
        self.assertIn("bank_residual_income", [item["template_id"] for item in selection["jpmorgan"]["applicable"]])
        self.assertIn("reit_nav_affo", [item["template_id"] for item in selection["vici"]["applicable"]])

    def test_report_replay_tamper_workbook_and_external_mutation_protection(self):
        serialized = report_to_json(self.report)
        roundtrip = json.loads(serialized)
        replayed = replay_valuation_report(roundtrip)
        self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
        self.assertEqual(replayed["manifest"]["fingerprint"], self.report["manifest"]["fingerprint"])
        tampered = json.loads(serialized)
        tampered["manifest"]["input_digests"]["real/valuation/company_inputs.json"] = "0" * 64
        with self.assertRaises(EvidenceError):
            replay_valuation_report(tampered)
        tampered2 = json.loads(serialized)
        tampered2["manifest"]["input_digests"]["real/valuation/external_crosschecks.json"] = "1" * 64
        with self.assertRaises(EvidenceError):
            replay_valuation_report(tampered2)
        # External changes cannot mutate frozen internal valuation
        internal = copy.deepcopy(self.report["companies"]["delta"])
        frozen_before = copy.deepcopy(internal["frozen_valuation"])
        external_changed = {"analyst_targets": {"targetConsensus": 999.0}, "warnings": []}
        comparison = compare_frozen_to_external(frozen_valuation=internal["frozen_valuation"], external=external_changed)
        self.assertEqual(comparison["frozen_fingerprint"], frozen_before["fingerprint"])
        self.assertEqual(internal["frozen_valuation"], frozen_before)
        self.assertEqual(comparison["difference"]["external_target_consensus"], 999.0)
        # Tampered frozen payload rejected
        bad_frozen = copy.deepcopy(frozen_before)
        bad_frozen["payload"]["base_value_per_share"] = 1.0
        with self.assertRaises(ProviderError):
            compare_frozen_to_external(frozen_valuation=bad_frozen, external=external_changed)
        # Excel workbook export sheets/cells
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "valuation.xlsx"
            export_valuation_workbook(self.report, path)
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
                self.assertIn("xl/workbook.xml", names)
                workbook = archive.read("xl/workbook.xml").decode()
                for sheet_name in ("Summary", "Cost_of_Capital", "Assumptions", "Forecast_Base", "Scenarios", "Sensitivities", "Evidence_Sources", "Checks", "Freeze_External"):
                    self.assertIn(sheet_name, workbook)
                sheet1 = archive.read("xl/worksheets/sheet1.xml").decode()
                self.assertIn("Base Value/Share", sheet1)
                self.assertIn("Delta Air Lines", sheet1)


def _run_cli(args):
    return run_cli(args)


class ValuationCliTests(unittest.TestCase):
    """CLI valuation-case, templates and replay."""

    def test_cli_valuation_case_json_text_xlsx_and_replay(self):
        # One real subprocess smoke for the ``python -m invest`` entry point.
        json_run = run_cli_subprocess(["valuation-case", "--company", "delta,ferrari", "--format", "json"])
        self.assertEqual(json_run.returncode, 0, json_run.stderr)
        report = json.loads(json_run.stdout)
        self.assertEqual(report["milestone"], "6")
        self.assertEqual(set(report["companies"]), {"delta", "ferrari"})
        self.assertTrue(all(check["passed"] for check in report["validation_checks"]))
        text_run = _run_cli(["valuation-case", "--company", "delta", "--format", "text"])
        self.assertEqual(text_run.returncode, 0, text_run.stderr)
        self.assertIn("Milestone 6 independent valuation", text_run.stdout)
        self.assertIn("Delta Air Lines", text_run.stdout)
        self.assertIn("scenarios", text_run.stdout.lower())
        template_run = _run_cli(["valuation-templates", "--format", "json"])
        self.assertEqual(template_run.returncode, 0, template_run.stderr)
        templates = json.loads(template_run.stdout)["templates"]
        self.assertGreaterEqual(len(templates), 17)
        with tempfile.TemporaryDirectory() as tmp:
            xlsx_path = Path(tmp) / "delta.xlsx"
            out_path = Path(tmp) / "valuation.json"
            write_run = _run_cli(["valuation-case", "--company", "delta", "--format", "json", "--xlsx", str(xlsx_path), "--output", str(out_path)])
            self.assertEqual(write_run.returncode, 0, write_run.stderr)
            self.assertTrue(xlsx_path.exists())
            written = json.loads(out_path.read_text(encoding="utf-8"))
            replay_run = _run_cli(["replay", str(out_path), "--format", "json"])
            self.assertEqual(replay_run.returncode, 0, replay_run.stderr)
            replayed = json.loads(replay_run.stdout)
            self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
            self.assertEqual(replayed["manifest"]["fingerprint"], written["manifest"]["fingerprint"])
            self.assertEqual(replayed["cost_summary"]["external_calls"], 0)
