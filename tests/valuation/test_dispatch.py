"""Tests for applicability-contract dispatch, missing-input refusals and REIT A1/A2 fixes (§5)."""

from __future__ import annotations

import unittest

from invest.valuation.engine import _run_specialized_if_applicable, run_reit_valuation
from invest.valuation.library import build_template_registry


class AssessContractTests(unittest.TestCase):
    def setUp(self):
        self.registry = build_template_registry()

    def test_bank_archetype_selects_bank_template(self):
        result = self.registry.assess(
            {"archetype": "bank"},
            available_inputs={"book_value_common_equity", "shares", "cost_of_equity", "roe_path", "terminal_roe", "terminal_growth"},
        )
        self.assertEqual(result["selected"], "bank_residual_income")

    def test_no_naive_substring_match_on_unrelated_label(self):
        # "bankruptcy-adjacent" contains "bank" as a substring but is not a bank.
        result = self.registry.assess({"archetype": "bankruptcy-adjacent restructuring"}, available_inputs=set())
        ids = {e["template_id"] for e in result["available"]} | {e["template_id"] for e in result["missing_inputs"]}
        self.assertNotIn("bank_residual_income", ids)

    def test_missing_inputs_listed_and_not_incompatible(self):
        result = self.registry.assess({"archetype": "bank"}, available_inputs={"book_value_common_equity"})
        bank = [e for e in result["missing_inputs"] if e["template_id"] == "bank_residual_income"]
        self.assertTrue(bank)
        self.assertIn("roe_path", bank[0]["missing"])

    def test_incompatible_archetype_never_available(self):
        result = self.registry.assess(
            {"archetype": "operating company"},
            available_inputs={"book_value_common_equity", "shares", "cost_of_equity", "roe_path", "terminal_roe", "terminal_growth"},
        )
        self.assertNotIn("bank_residual_income", {e["template_id"] for e in result["available"]})

    def test_explicit_request_does_not_bypass_compatibility(self):
        # A bank template explicitly requested for an operating company must be rejected.
        result = self.registry.assess(
            {"archetype": "operating company"},
            available_inputs={"book_value_common_equity", "shares", "cost_of_equity", "roe_path", "terminal_roe", "terminal_growth"},
            requested=[{"template_id": "bank_residual_income"}],
        )
        self.assertNotIn("bank_residual_income", {e["template_id"] for e in result["available"]})
        self.assertIn("bank_residual_income", {e["template_id"] for e in result["incompatible"]})

    def test_experimental_templates_separated_from_production(self):
        result = self.registry.assess({"archetype": "insurer"}, available_inputs={"book_value_common_equity", "shares", "normalized_roe", "cost_of_equity", "growth"})
        # insurer_valuation is experimental -> not in available, but in not_production_ready
        self.assertIn("insurer_valuation", {e["template_id"] for e in result["not_production_ready"]})

    def test_units_currency_rules_are_complete_rule_strings(self):
        expected = {
            "reverse_dcf_fcff": "target price and forecast per-share values same currency/listing",
            "relative_valuation_historical": "metric and multiple compatible units/currency",
            "forward_relative_valuation": "forward metric and per-share value aligned to currency and share basis",
            "peer_valuation": "peer and subject metrics same currency/period basis",
            "sum_of_the_parts": "all part values and bridge claims same currency basis",
        }
        for template_id, rule in expected.items():
            spec = self.registry.get(template_id).spec
            self.assertEqual(spec.units_currency_rules, (rule,))
            self.assertEqual(spec.to_dict()["units_currency_rules"], [rule])


class ReitFixesTests(unittest.TestCase):
    def _profile(self, reit_inputs: dict) -> dict:
        from invest.valuation.inputs import build_profile

        company = {
            "company_id": "test-reit",
            "ticker": "TEST",
            "reporting_currency": "USD",
            "valuation_currency": "USD",
            "actuals": {
                "net_income": reit_inputs.get("net_income_common", 0.0),
                "cash_and_equivalents": 100.0,
                "total_debt": 500.0,
                "stockholders_equity": 2000.0,
                "diluted_shares": 100.0,
                "claim_statuses": {"cash_and_equivalents": "verified", "total_debt": "verified"},
            },
            "market": {"price": 25.0, "price_currency": "USD", "market_cap": 2500.0},
            "reit_inputs": reit_inputs,
        }
        cap_data = {"damodaran": {"ctryprem": {"mature_market_erp": 0.045, "source": "t", "country_table": {}}}, "risk_free_rates": {"USD": {"value_pct": 4.0}}}
        profile = build_profile(company, {"archetype": "equity REIT"}, cap_data, company_id="test-reit", ticker="TEST")
        profile["reit_inputs"] = reit_inputs
        return profile

    def _fixture(self) -> dict:
        return {"assumptions": {"affo_multiple": [12.0], "noi_cap_rate": [0.07]}}

    def _assumptions_all(self) -> dict:
        return {"scenarios": {"base": {}}}

    def test_reported_affo_does_not_require_recurring_capex(self):
        # With issuer-reported AFFO, recurring capex is not required (no silent default).
        profile = self._profile({"net_income_common": 100.0, "reported_affo": 90.0, "adjusted_ebitda": 120.0, "reported_ffo": 100.0})
        result = run_reit_valuation(profile, self._fixture(), self._assumptions_all(), {})
        self.assertEqual(result["methods"][0]["calculations"]["ffo_affo"]["affo_basis"], "issuer_reported_affo")

    def test_derived_affo_without_capex_refuses(self):
        # No reported AFFO -> AFFO must be derived from FFO less sourced capex; without
        # capex it refuses rather than fabricating a default.
        profile = self._profile({"net_income_common": 100.0, "adjusted_ebitda": 120.0, "reported_ffo": 100.0})
        with self.assertRaises(Exception) as ctx:
            run_reit_valuation(profile, self._fixture(), self._assumptions_all(), {})
        self.assertIn("capex", str(ctx.exception).lower())

    def test_missing_ffo_and_depreciation_refuses_not_ffo_equals_ni(self):
        profile = self._profile({"net_income_common": 100.0, "reported_affo": 90.0, "adjusted_ebitda": 120.0, "recurring_capex": 5.0})
        with self.assertRaises(Exception) as ctx:
            run_reit_valuation(profile, self._fixture(), self._assumptions_all(), {})
        self.assertIn("depreciation", str(ctx.exception).lower())

    def test_reported_ffo_basis_and_sourced_capex_used(self):
        profile = self._profile({"net_income_common": 100.0, "reported_ffo": 130.0, "reported_affo": 120.0, "adjusted_ebitda": 200.0, "recurring_capex": 8.0})
        result = run_reit_valuation(profile, self._fixture(), self._assumptions_all(), {})
        self.assertEqual(result["methods"][0]["calculations"]["ffo_affo"]["ffo_basis"], "issuer_reported_ffo")
        # AFFO reconciled to the reported value, FFO reflects the sourced reported FFO.
        self.assertAlmostEqual(result["methods"][0]["calculations"]["ffo_affo"]["ffo"], 130.0, places=6)


class SpecializedDispatchTests(unittest.TestCase):
    def _profile(self, tags, inputs):
        return {
            "company_id": "x",
            "archetype": tags[0],
            "archetype_tags": tags,
            "shares": 100.0,
            "valuation_currency": "USD",
            "unit": "USD_m",
            "claims": {"total_debt": 100.0, "leases": 0.0, "excess_cash": 50.0},
            "specialized_inputs": inputs,
            "require_specialized": True,
        }

    def test_insurer_without_inputs_refuses_explicitly(self):
        result = _run_specialized_if_applicable(self._profile(["insurer"], {}), {"insurer"}, {"cost_of_equity": 0.09}, {}, {}, {})
        self.assertTrue(result["refused"])
        self.assertIn("template_refused:insurer_valuation", result["refusal_reason"])
        self.assertIn("normalized_roe", result["missing_inputs"])

    def test_commodity_without_inputs_refuses_not_operating_fallback(self):
        result = _run_specialized_if_applicable(self._profile(["commodity producer"], {}), {"commodity producer"}, {"wacc": 0.08}, {}, {}, {})
        self.assertTrue(result["refused"])
        self.assertEqual(result["template_id"], "commodity_normalized_cycle")

    def test_non_specialized_archetype_returns_none(self):
        result = _run_specialized_if_applicable(self._profile(["operating company"], {}), {"operating company"}, {}, {}, {}, {})
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()


class ReviewFixTests(unittest.TestCase):
    def test_archetype_ordering_and_phrase(self):
        from invest.valuation.archetypes import canonical_family

        self.assertEqual(canonical_family("regulated regional bank"), "bank")
        self.assertEqual(canonical_family("real estate investment trust"), "reit")
        self.assertEqual(canonical_family("regulated utility"), "utility")

    def test_commodity_bridge_uses_net_debt(self):
        from invest.valuation.specialized import commodity_normalized_cycle

        common = dict(normalized_volume=100.0, normalized_price=50.0, normalized_unit_cost=20.0, royalty_rate=0.0, sustaining_capex=100.0, tax_rate=0.21, discount_rate=0.10, shares=100.0)
        no_debt = commodity_normalized_cycle(**common, net_debt_claims={"net_debt": 0.0})
        with_debt = commodity_normalized_cycle(**common, net_debt_claims={"net_debt": 500.0})
        self.assertLess(with_debt["equity_value"], no_debt["equity_value"])

    def test_refusal_envelope_has_report_keys(self):
        from invest.valuation.engine import _specialized_refusal

        env = _specialized_refusal("x", "insurer_valuation", ["a"], {"currency": "USD"})
        for key in ("base_value_per_share", "base_upside_downside_pct", "base_equity_value", "methods", "method_combination", "scenarios"):
            self.assertIn(key, env)
        self.assertTrue(env["refused"])

    def test_commodity_not_routed_to_operating_dcf(self):
        from invest.valuation.library import build_template_registry

        res = build_template_registry().assess(
            {"archetype": "commodity producer"},
            available_inputs={
                "normalized_volume",
                "normalized_price",
                "normalized_unit_cost",
                "royalty_rate",
                "sustaining_capex",
                "tax_rate",
                "discount_rate",
            },
        )
        self.assertEqual(res["selected"], "commodity_normalized_cycle")
        self.assertIn("consolidated_fcff_dcf", {e["template_id"] for e in res["incompatible"]})
