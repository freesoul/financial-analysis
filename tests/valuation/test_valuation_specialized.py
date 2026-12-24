"""Hand-calculated tests for Milestone 6 specialised valuation templates."""

# pylint: disable=line-too-long,duplicate-code

import json
import unittest

from invest.config import fixtures_dir
from invest.valuation.library import build_template_registry
from invest.valuation.specialized import reit_ffo_affo

FIXTURE_PATH = fixtures_dir().parent / "synthetic" / "valuation" / "specialized_cases.json"


class SpecializedValuationTests(unittest.TestCase):
    """Every specialised template has a hand-calculated case, controls and explicit refusal/status behavior."""

    @classmethod
    def setUpClass(cls):
        cls.fixtures = json.loads(FIXTURE_PATH.read_text())
        cls.registry = build_template_registry()

    def _run(self, template_id, case):
        inputs = case["inputs"]
        return self.registry.run(
            template_id,
            {"inputs": inputs, "available_inputs": set(inputs.keys()), "as_of": "2026-12-22", "currency": inputs.get("currency", "USD")},
        )

    def test_bank_residual_income_and_refusals(self):
        case = self.fixtures["bank"]
        result = self._run("bank_residual_income", case)
        self.assertTrue(result["applicable"], result["refusal_reasons"])
        expected = case["expected"]
        self.assertAlmostEqual(result["calculations"]["pv_residual_income"], expected["pv_ri"], places=6)
        self.assertAlmostEqual(result["calculations"]["pv_terminal_residual_income"], expected["pv_terminal_ri"], places=6)
        self.assertAlmostEqual(result["calculations"]["equity_value"], expected["equity_value"], places=6)
        self.assertAlmostEqual(result["calculations"]["value_per_share"], expected["value_per_share"], places=6)
        self.assertAlmostEqual(result["calculations"]["justified_pb_multiple"], expected["justified_pb"], places=9)
        self.assertTrue(all(check["passed"] for check in result["checks"]))
        # COE <= growth refuses.
        bad = json.loads(json.dumps(case["inputs"]))
        bad["cost_of_equity"] = 0.03
        refused = self.registry.run("bank_residual_income", {"inputs": bad, "available_inputs": set(bad.keys()), "as_of": "2026-12-22"})
        self.assertFalse(refused["applicable"])
        # Missing required input refused with name.
        missing = self.registry.run("bank_residual_income", {"inputs": {"shares": 100.0}, "available_inputs": {"shares"}, "as_of": "2026-12-22"})
        self.assertFalse(missing["applicable"])
        self.assertIn("book_value_common_equity", " ".join(missing["refusal_reasons"]))
        # Capital ratio below minimum is a failed check.
        low_capital = json.loads(json.dumps(case["inputs"]))
        low_capital["capital_ratio"] = 0.06
        flagged = self.registry.run("bank_residual_income", {"inputs": low_capital, "available_inputs": set(low_capital.keys()), "as_of": "2026-12-22"})
        self.assertTrue(any(check["name"] == "minimum_capital_ratio" and not check["passed"] for check in flagged["checks"]))

    def test_reit_nav_affo_and_cap_rate_refusal(self):
        case = self.fixtures["reit"]
        result = self._run("reit_nav_affo", case)
        self.assertTrue(result["applicable"], result["refusal_reasons"])
        expected = case["expected"]
        self.assertAlmostEqual(result["calculations"]["gross_property_value"], expected["gross_property_value"], places=6)
        self.assertAlmostEqual(result["calculations"]["nav_equity_value"], expected["nav_equity_value"], places=6)
        self.assertAlmostEqual(result["calculations"]["nav_per_share"], expected["nav_per_share"], places=6)
        ffo = result["calculations"]["ffo_affo"]
        self.assertAlmostEqual(ffo["ffo"], expected["ffo"], places=6)
        self.assertAlmostEqual(ffo["affo"], expected["affo"], places=6)
        self.assertAlmostEqual(result["calculations"]["affo_per_share"], expected["affo_per_share"], places=6)
        self.assertAlmostEqual(result["calculations"]["affo_valuation"]["value_per_share"], expected["affo_value_per_share"], places=6)
        # Invalid/zero cap rate refused.
        bad = json.loads(json.dumps(case["inputs"]))
        bad["property_segments"][0]["cap_rate"] = 0.0
        refused = self.registry.run("reit_nav_affo", {"inputs": bad, "available_inputs": set(bad.keys()), "as_of": "2026-12-22"})
        self.assertFalse(refused["applicable"])
        direct = reit_ffo_affo(net_income=200, depreciation_amortization=120, gains_on_real_estate_sales=20, recurring_capex=50)
        self.assertAlmostEqual(direct["ffo"], 300.0)
        self.assertAlmostEqual(direct["affo"], 250.0)

    def test_commodity_normalized_and_finite_resource(self):
        case = self.fixtures["commodity_normalized"]
        result = self._run("commodity_normalized_cycle", case)
        self.assertTrue(result["applicable"], result["refusal_reasons"])
        for key, expected in case["expected"].items():
            self.assertAlmostEqual(result["calculations"][key], expected, places=6, msg=key)
        # Price outside declared history refused.
        bad = json.loads(json.dumps(case["inputs"]))
        bad["normalized_price"] = 200.0
        refused = self.registry.run("commodity_normalized_cycle", {"inputs": bad, "available_inputs": set(bad.keys()), "as_of": "2026-12-22"})
        self.assertFalse(refused["applicable"])
        # Non-positive normalized FCFF refused.
        bad2 = json.loads(json.dumps(case["inputs"]))
        bad2["normalized_price"] = 30.0
        bad2["price_history_range"] = [20.0, 110.0]
        refused2 = self.registry.run("commodity_normalized_cycle", {"inputs": bad2, "available_inputs": set(bad2.keys()), "as_of": "2026-12-22"})
        self.assertFalse(refused2["applicable"])
        finite_case = self.fixtures["finite_resource"]
        finite = self._run("finite_resource_valuation", finite_case)
        self.assertTrue(finite["applicable"], finite["refusal_reasons"])
        for key, expected in finite_case["expected"].items():
            self.assertAlmostEqual(finite["calculations"][key], expected, places=6, msg=key)
        self.assertEqual(finite["status"], "experimental")

    def test_high_growth_funding_dilution_and_refusal(self):
        case = self.fixtures["high_growth"]
        result = self._run("high_growth_valuation", case)
        self.assertTrue(result["applicable"], result["refusal_reasons"])
        expected = case["expected"]
        for key in (
            "funding_need",
            "funding_supplied",
            "final_shares",
            "terminal_fcff",
            "pv_explicit_fcff",
            "terminal_value",
            "pv_terminal_value",
            "enterprise_value",
            "equity_value",
            "value_per_share",
        ):
            self.assertAlmostEqual(result["calculations"][key], expected[key], places=6, msg=key)
        self.assertAlmostEqual(result["calculations"]["new_shares_from_funding"], expected["new_shares"], places=6)
        # No funding rounds when cash burn requires funding -> explicit refusal.
        bad = json.loads(json.dumps(case["inputs"]))
        bad["funding_rounds"] = []
        refused = self.registry.run("high_growth_valuation", {"inputs": bad, "available_inputs": set(bad.keys()), "as_of": "2026-12-22"})
        self.assertFalse(refused["applicable"])
        self.assertTrue(any("funding_gap_unresolved" in reason for reason in refused["refusal_reasons"]))

    def test_insurer_utility_project_and_distressed_models(self):
        insurer_case = self.fixtures["insurer"]
        insurer = self._run("insurer_valuation", insurer_case)
        self.assertTrue(insurer["applicable"], insurer["refusal_reasons"])
        self.assertEqual(insurer["status"], "experimental")
        for key, expected in insurer_case["expected"].items():
            self.assertAlmostEqual(insurer["calculations"][key], expected, places=6, msg=key)
        # Solvency breach flagged.
        bad_solvency = json.loads(json.dumps(insurer_case["inputs"]))
        bad_solvency["solvency_ratio"] = 1.2
        flagged = self.registry.run("insurer_valuation", {"inputs": bad_solvency, "available_inputs": set(bad_solvency.keys()), "as_of": "2026-12-22"})
        self.assertTrue(any(check["name"] == "solvency_ratio" and not check["passed"] for check in flagged["checks"]))

        utility_case = self.fixtures["utility"]
        utility = self._run("regulated_utility_valuation", utility_case)
        self.assertTrue(utility["applicable"], utility["refusal_reasons"])
        self.assertEqual(utility["status"], "experimental")
        for key, expected in utility_case["expected"].items():
            self.assertAlmostEqual(utility["calculations"][key], expected, places=6, msg=key)
        utility_rows = utility["calculations"]["rows"]
        self.assertAlmostEqual(utility_rows[0]["rate_base"], 2000.0)
        self.assertAlmostEqual(utility_rows[1]["rate_base"], 2000.0)
        self.assertAlmostEqual(utility_rows[2]["rate_base"], 2015.0)

        project_case = self.fixtures["project_finance"]
        project = self._run("project_finance_valuation", project_case)
        self.assertTrue(project["applicable"], project["refusal_reasons"])
        for key, expected in project_case["expected"].items():
            self.assertAlmostEqual(project["calculations"][key], expected, places=6, msg=key)
        self.assertTrue(project["calculations"]["rows"][0]["construction_period"])
        # DSCR breach refuses.
        bad_project = json.loads(json.dumps(project_case["inputs"]))
        bad_project["debt_amount"] = 600.0
        bad_project["debt_rate"] = 0.08
        bad_project["debt_repayment"] = [0.0, 200.0, 400.0]
        refused_project = self.registry.run("project_finance_valuation", {"inputs": bad_project, "available_inputs": set(bad_project.keys()), "as_of": "2026-12-22"})
        self.assertFalse(refused_project["applicable"])
        self.assertTrue(any("dscr_below_target" in reason for reason in refused_project["refusal_reasons"]))

        zero_case = self.fixtures["distressed_zero"]
        zero = self._run("distressed_recovery_valuation", zero_case)
        self.assertTrue(zero["calculations"]["equity_impaired_zero_case"])
        self.assertAlmostEqual(zero["calculations"]["equity_recovery"], 0.0)
        unsecured = next(item for item in zero["calculations"]["waterfall"] if item["priority"] == "unsecured")
        self.assertAlmostEqual(unsecured["recovery"], zero_case["expected"]["unsecured_recovery"])
        recovery_case = self.fixtures["distressed_recovery"]
        recovery = self._run("distressed_recovery_valuation", recovery_case)
        self.assertFalse(recovery["calculations"]["equity_impaired_zero_case"])
        self.assertAlmostEqual(recovery["calculations"]["equity_recovery"], 250.0)
        self.assertAlmostEqual(recovery["calculations"]["value_per_share"], 2.5)

    def test_specialized_template_status_and_contracts(self):
        specs = {spec["template_id"]: spec for spec in self.registry.specs()}
        expected_status = {
            "bank_residual_income": "production",
            "reit_nav_affo": "production",
            "commodity_normalized_cycle": "production",
            "finite_resource_valuation": "experimental",
            "high_growth_valuation": "production",
            "insurer_valuation": "experimental",
            "regulated_utility_valuation": "experimental",
            "project_finance_valuation": "production",
            "distressed_recovery_valuation": "production",
        }
        for template_id, status in expected_status.items():
            self.assertIn(template_id, specs)
            self.assertEqual(specs[template_id]["status"], status)
            self.assertTrue(specs[template_id]["equations"] if "equations" in specs[template_id] else specs[template_id]["financial_equations"])
            self.assertTrue(specs[template_id]["refusal_conditions"])
            self.assertTrue(specs[template_id]["test_fixture_reference"])
