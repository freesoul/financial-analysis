"""WP3 specialized-method contracts: canonical routing, typed missing inputs,
REIT actual AFFO/NOI legs, managed care (never P&C P/B), mixed-holding SOTP.

All fixtures are synthetic/offline. WP3 outputs for managed care and mixed
holdings are diagnostic pending independent domain sign-off and must never be
authoritative.
"""

from __future__ import annotations

import unittest

from invest.errors import ModelValidationError, ValidationError
from invest.resources import data_json
from invest.valuation.archetypes import canonical_family, family_for_canonical, resolve_valuation_family
from invest.valuation.engine import run_reit_valuation, value_company
from invest.valuation.forecast_ai import propose_forecast_assumptions
from invest.valuation.general import sum_of_the_parts
from invest.valuation.segments import Segment, SegmentPlan, assess_segmentation
from invest.valuation.specialized import reit_leg_contract


def _reit_profile(reit_inputs, *, claims=None, shares=100.0):
    return {
        "company_id": "wp3-reit",
        "ticker": "WP3R",
        "archetype": "equity REIT",
        "canonical_archetype": "reit",
        "valuation_currency": "USD",
        "unit": "USD_m",
        "price": 20.0,
        "price_currency": "USD",
        "shares": shares,
        "market_cap": 20.0 * shares,
        "market_cap_provider": None,
        "actuals": {"net_income": reit_inputs.get("net_income_common", 100.0), "revenue": 1000.0},
        "claims": claims
        or {"excess_cash": 100.0, "total_debt": 500.0, "leases": 50.0, "minority_interest": 0.0, "warnings": []},
        "reit_inputs": reit_inputs,
        "derived_notes": [],
        "notes": "",
        "fx_notes": [],
    }


FULL_FIXTURE = {"assumptions": {"affo_multiple": [12.0], "noi_cap_rate": [0.07]}}
BASE_ONLY = {"scenarios": {"base": {}}}


class CanonicalRoutingTests(unittest.TestCase):
    def test_managed_care_canonical_wins_over_insurer_description(self):
        for description in ("health insurer", "managed care organization", "health benefits administrator"):
            profile = {"canonical_archetype": "managed_care", "archetype": description}
            self.assertEqual(resolve_valuation_family(profile), "managed_care", description)

    def test_diversified_canonical_wins_over_insurer_description(self):
        profile = {"canonical_archetype": "diversified", "archetype": "diversified insurance company"}
        self.assertEqual(resolve_valuation_family(profile), "mixed_holding")
        nested = {"classification": {"canonical_archetype": "diversified"}, "archetype": "insurer"}
        self.assertEqual(resolve_valuation_family(nested), "mixed_holding")

    def test_free_text_fallback_recognizes_managed_care_and_diversified(self):
        self.assertEqual(canonical_family("health insurer"), "managed_care")
        self.assertEqual(canonical_family("diversified insurer"), "mixed_holding")
        self.assertEqual(canonical_family("regional bank"), "bank")
        self.assertEqual(canonical_family("property/casualty insurer"), "insurer")

    def test_unknown_canonical_falls_back_to_description(self):
        profile = {"canonical_archetype": "not-a-taxonomy-value", "archetype": "regional bank"}
        self.assertEqual(resolve_valuation_family(profile), "bank")

    def test_taxonomy_family_mapping_matches_code(self):
        taxonomy = data_json("analysis/business_classification_taxonomy.json")
        self.assertEqual(taxonomy["canonical_valuation_family"]["managed_care"], "managed_care")
        self.assertEqual(taxonomy["canonical_valuation_family"]["diversified"], "mixed_holding")
        self.assertEqual(family_for_canonical("managed_care"), "managed_care")
        self.assertEqual(family_for_canonical("diversified"), "mixed_holding")
        self.assertEqual(family_for_canonical("reit"), "reit")


def _managed_profile(archetype, inputs):
    return {
        "company_id": "wp3-mc",
        "archetype": archetype,
        "canonical_archetype": "managed_care",
        "valuation_currency": "USD",
        "unit": "USD_m",
        "shares": 100.0,
        "actuals": {},
        "claims": {},
        "specialized_inputs": inputs,
    }


MC_SEGMENTS = [
    {"name": "Health Benefits", "kind": "underwriting", "scope": "health_benefits_underwriting", "book_value": 600.0},
    {"name": "Services", "kind": "services", "scope": "healthcare_services", "book_value": 400.0},
]
MC_INPUTS = {
    "segments": MC_SEGMENTS,
    "consolidated_book_value_common_equity": 1000.0,
    "eliminations": {"book_amount": 0.0, "equity_amount": 0.0},
    "regulated_capital": {"available": 150.0, "required": 100.0},
}


def _mc_inputs(**overrides):
    import copy

    merged = copy.deepcopy(MC_INPUTS)
    merged.update(overrides)
    return merged


class ManagedCareRoutingTests(unittest.TestCase):
    def test_identical_canonical_inputs_dispatch_identically_regardless_of_description(self):
        results = [
            value_company(_managed_profile(desc, _mc_inputs()), {}, assumptions_fixture={}, valuation_assumptions_all={}, ai_validation={})
            for desc in ("health insurer", "managed care organization")
        ]
        self.assertEqual([r["template_id"] for r in results], ["managed_care_valuation", "managed_care_valuation"])
        for result in results:
            self.assertNotEqual(result["template_id"], "insurer_valuation")
            self.assertEqual(result["methodology_audit"]["selected_methodology"], "managed_care_valuation")
            self.assertEqual(result["methodology_audit"]["canonical_family"], "managed_care")
            # Reconciliation-only diagnostic: no standalone book/ROE point value.
            self.assertIsNone(result["base_value_per_share"])
            self.assertTrue(result["reconciliation_only"])

    def test_valued_segments_diagnostic_value_after_local_bridge(self):
        segments = [
            {**MC_SEGMENTS[0], "value": 900.0, "basis": "equity_value", "ownership": 1.0, "subsidiary_debt_reflected": True, "method": "segment diagnostic"},
            {
                **MC_SEGMENTS[1],
                "value": 500.0,
                "basis": "enterprise_value",
                "ownership": 1.0,
                "method": "segment diagnostic",
                "local_net_claims": {"excess_cash": 20.0, "total_debt": 120.0, "leases": 0.0, "minority_interest": 0.0},
            },
        ]
        result = value_company(_managed_profile("health insurer", _mc_inputs(segments=segments)), {}, assumptions_fixture={}, valuation_assumptions_all={}, ai_validation={})
        # Underwriting equity 900 + services EV 500 less local net debt 100 = 400; eliminations 0.
        self.assertAlmostEqual(result["base_value_per_share"], 13.0, places=6)
        self.assertEqual(result["status"], "diagnostic_pending_domain_signoff")
        self.assertFalse(result["authoritative"])
        self.assertTrue(result["domain_signoff_outstanding"])
        self.assertNotIn("combined_ratio", result["calculations"])
        self.assertTrue(result["calculations"]["segment_reconciliation"]["passed"])
        self.assertTrue(result["calculations"]["regulated_capital"]["passed"])
        self.assertIn("medical_loss_ratio", result["missing_inputs"])

    def test_managed_care_missing_inputs_typed_refusal(self):
        result = value_company(_managed_profile("managed care", {}), {}, assumptions_fixture={}, valuation_assumptions_all={}, ai_validation={})
        self.assertTrue(result["refused"])
        self.assertEqual(result["template_id"], "managed_care_valuation")
        for field in ("segments", "consolidated_book_value_common_equity", "eliminations", "regulated_capital"):
            self.assertIn(field, result["missing_inputs"])
        self.assertIn("medical_loss_ratio", result["exposed_optional_inputs"])

    def test_managed_care_segment_reconciliation_failure_refuses(self):
        segments = [dict(MC_SEGMENTS[0]), {**MC_SEGMENTS[1], "book_value": 300.0}]
        result = value_company(_managed_profile("health insurer", _mc_inputs(segments=segments)), {}, assumptions_fixture={}, valuation_assumptions_all={}, ai_validation={})
        self.assertTrue(result["refused"])
        self.assertIn("segment_reconciliation_to_consolidated_book_equity", result["missing_inputs"])
        self.assertIn("segment_reconciliation_failed", result["refusal_detail"])

    def test_managed_care_missing_services_scope_refuses(self):
        result = value_company(_managed_profile("health insurer", _mc_inputs(segments=[dict(MC_SEGMENTS[0])])), {}, assumptions_fixture={}, valuation_assumptions_all={}, ai_validation={})
        self.assertTrue(result["refused"])
        self.assertIn("segments.services", result["missing_inputs"])

class ReitLegContractTests(unittest.TestCase):
    def test_reconciled_actual_affo_produces_affo_leg(self):
        # Adjusted-EBITDA proxy alone is not validated NOI: AFFO-only result.
        profile = _reit_profile({"net_income_common": 100.0, "reported_ffo": 130.0, "reported_affo": 120.0, "adjusted_ebitda": 200.0, "recurring_capex": 8.0})
        result = run_reit_valuation(profile, FULL_FIXTURE, BASE_ONLY, {})
        self.assertAlmostEqual(result["base_value_per_share"], 120.0 * 12.0 / 100.0, places=6)
        self.assertIsNone(result["base_nav_per_share"])
        ffo_affo = result["methods"][0]["calculations"]["ffo_affo"]
        self.assertEqual(ffo_affo["affo_basis"], "issuer_reported_affo")
        self.assertTrue(result["reit_leg_contract"]["affo_leg"]["applicable"])
        self.assertIn("actual_noi", result["reit_leg_contract"]["nav_leg"]["missing_inputs"])

    def test_affo_only_when_nav_cap_missing(self):
        profile = _reit_profile({"net_income_common": 100.0, "reported_ffo": 130.0, "reported_affo": 120.0, "adjusted_ebitda": 200.0, "recurring_capex": 8.0})
        result = run_reit_valuation(profile, {"assumptions": {"affo_multiple": [12.0]}}, BASE_ONLY, {})
        self.assertAlmostEqual(result["base_value_per_share"], 14.4, places=6)
        self.assertIsNone(result["base_nav_per_share"])
        self.assertIn("noi_cap_rate", result["reit_leg_contract"]["nav_leg"]["missing_inputs"])

    def test_defensible_nav_only_produces_range_only(self):
        profile = _reit_profile({"actual_noi": 200.0})
        profile["actuals"] = {}
        fixture = {"assumptions": {"affo_multiple": [12.0], "noi_cap_rate_range": [0.06, 0.08]}}
        result = run_reit_valuation(profile, fixture, BASE_ONLY, {})
        self.assertIsNone(result["base_value_per_share"])
        self.assertTrue(result["nav_only_range"])
        expected_low = (200.0 / 0.08 + 100.0 - 500.0 - 50.0) / 100.0
        expected_high = (200.0 / 0.06 + 100.0 - 500.0 - 50.0) / 100.0
        self.assertAlmostEqual(result["value_range_per_share"][0], expected_low, places=6)
        self.assertAlmostEqual(result["value_range_per_share"][1], expected_high, places=6)

    def test_guidance_affo_is_not_actual_and_derivation_from_actual_ffo_is_used(self):
        reit = {
            "net_income_common": 100.0,
            "reported_ffo": 130.0,
            "reported_affo": {"value": 999.0, "basis": "guidance"},
            "adjusted_ebitda": 200.0,
            "recurring_capex": 10.0,
        }
        contract = reit_leg_contract(reit, {}, affo_multiple=12.0, cap_rate=0.07, claims={"excess_cash": 0.0, "total_debt": 0.0, "leases": 0.0, "minority_interest": 0.0})
        self.assertTrue(contract["affo_leg"]["applicable"])
        self.assertIn("actual_affo", contract["guidance_only_inputs"])
        profile = _reit_profile(reit)
        result = run_reit_valuation(profile, FULL_FIXTURE, BASE_ONLY, {})
        # Derived AFFO = actual FFO 130 - sourced capex 10 = 120 (guidance 999 ignored).
        self.assertAlmostEqual(result["base_value_per_share"], 120.0 * 12.0 / 100.0, places=6)

    def test_guidance_noi_never_defensible_and_engine_names_actual_noi(self):
        profile = _reit_profile(
            {"net_income_common": 100.0, "actual_noi": {"value": 200.0, "basis": "forecast"}},
        )
        profile["canonical_archetype"] = "reit"
        profile["archetype"] = "property company"
        result = value_company(profile, {}, assumptions_fixture=FULL_FIXTURE, valuation_assumptions_all=BASE_ONLY, ai_validation={})
        self.assertTrue(result["refused"])
        self.assertEqual(result["template_id"], "reit_nav_affo")
        self.assertIn("actual_noi", result["missing_inputs"])
        self.assertIn("actual_noi", result["guidance_only_inputs"])

    def test_engine_typed_refusal_when_no_leg_supportable(self):
        profile = _reit_profile({})
        profile["archetype"] = "rental property business"
        result = value_company(profile, {}, assumptions_fixture={"assumptions": {}}, valuation_assumptions_all=BASE_ONLY, ai_validation={})
        self.assertTrue(result["refused"])
        self.assertIn("affo_multiple", result["missing_inputs"])
        self.assertIn("noi_cap_rate", result["missing_inputs"])
        self.assertEqual(result["methodology_audit"]["selected_methodology"], "reit_nav_affo")
        self.assertTrue(result["methodology_audit"]["selected_equals_executed"])

    def test_full_path_uses_validated_actual_noi_not_adjusted_ebitda(self):
        # Precise review regression: actual NOI 200 at 7% cap with 450 net claims
        # (debt 500 + leases 50 - cash 100) over 100 shares = 24.0714/share NAV.
        # The Adjusted EBITDA proxy (999) must be ignored by the full path.
        profile = _reit_profile(
            {
                "net_income_common": 100.0,
                "reported_ffo": 130.0,
                "reported_affo": 120.0,
                "adjusted_ebitda": 999.0,
                "recurring_capex": 8.0,
                "actual_noi": {"value": 200.0, "basis": "actual"},
            }
        )
        result = run_reit_valuation(profile, FULL_FIXTURE, BASE_ONLY, {})
        expected_nav_ps = (200.0 / 0.07 + 100.0 - 500.0 - 50.0) / 100.0
        self.assertAlmostEqual(expected_nav_ps, 24.071428571428573, places=6)
        self.assertAlmostEqual(result["base_nav_per_share"], expected_nav_ps, places=6)
        self.assertAlmostEqual(result["base_value_per_share"], 14.4, places=6)
        segments = result["methods"][0]["calculations"]["segments"]
        self.assertEqual(segments[0]["noi"], 200.0)
        self.assertEqual(result["assumptions"]["noi_basis"], "issuer_reconciled_actual_noi")
        self.assertTrue(result["reit_leg_contract"]["nav_leg"]["applicable"])
        self.assertTrue(result["reit_leg_contract"]["cross_leg_compatible"])

    def test_guidance_recurring_capex_rejected_in_both_input_forms(self):
        for capex_inputs in (
            {"recurring_capex": {"value": 10.0, "basis": "guidance"}},
            {"recurring_capex": 10.0, "recurring_capex_basis": "forecast"},
        ):
            with self.subTest(capex_inputs=capex_inputs):
                reit = {"net_income_common": 100.0, "reported_ffo": 130.0, "adjusted_ebitda": 200.0, **capex_inputs}
                contract = reit_leg_contract(
                    reit,
                    {},
                    affo_multiple=12.0,
                    cap_rate=0.07,
                    claims={"excess_cash": 0.0, "total_debt": 0.0, "leases": 0.0, "minority_interest": 0.0},
                )
                self.assertFalse(contract["affo_leg"]["applicable"])
                self.assertIn("actual_recurring_capex", contract["affo_leg"]["missing_inputs"])
                self.assertIn("actual_recurring_capex", contract["guidance_only_inputs"])
                profile = _reit_profile(reit)
                refused = value_company(profile, {}, assumptions_fixture=FULL_FIXTURE, valuation_assumptions_all=BASE_ONLY, ai_validation={})
                self.assertTrue(refused["refused"])
                self.assertIn("actual_recurring_capex", refused["missing_inputs"])
                with self.assertRaises(ValidationError) as ctx:
                    run_reit_valuation(_reit_profile(reit), FULL_FIXTURE, BASE_ONLY, {})
                self.assertIn("requires sourced recurring/maintenance capex", str(ctx.exception))

    def test_recurring_capex_period_mismatch_rejected(self):
        reit = {
            "net_income_common": 100.0,
            "reported_ffo": {"value": 130.0, "basis": "actual", "period_end": "2026-09-30"},
            "recurring_capex": {"value": 10.0, "basis": "actual", "period_end": "2025-12-31"},
        }
        contract = reit_leg_contract(reit, {}, affo_multiple=12.0, cap_rate=0.07, claims={"excess_cash": 0.0, "total_debt": 0.0, "leases": 0.0, "minority_interest": 0.0})
        self.assertFalse(contract["affo_leg"]["applicable"])
        self.assertIn("recurring_capex_period_scope_mismatch", contract["affo_leg"]["missing_inputs"])

    def test_noi_period_or_scope_mismatch_prevents_full_path(self):
        base_reit = {
            "net_income_common": 100.0,
            "reported_ffo": {"value": 130.0, "basis": "actual", "period_end": "2026-09-30", "scope": "consolidated"},
            "reported_affo": {"value": 120.0, "basis": "actual", "period_end": "2026-09-30", "scope": "consolidated"},
            "recurring_capex": 8.0,
        }
        for noi in (
            {"value": 200.0, "basis": "actual", "period_end": "2025-12-31", "scope": "consolidated"},
            {"value": 200.0, "basis": "actual", "period_end": "2026-09-30", "scope": "property_portfolio_only"},
        ):
            with self.subTest(noi=noi):
                profile = _reit_profile({**base_reit, "actual_noi": noi})
                result = run_reit_valuation(profile, FULL_FIXTURE, BASE_ONLY, {})
                self.assertFalse(result["reit_leg_contract"]["cross_leg_compatible"])
                self.assertIn("affo_noi_period_scope_mismatch", result["reit_leg_contract"]["cross_leg_mismatch_inputs"])
                # AFFO leg alone remains usable; no combined full-path NAV point.
                self.assertAlmostEqual(result["base_value_per_share"], 14.4, places=6)
                self.assertIsNone(result["base_nav_per_share"])

    def test_claims_period_mismatch_blocks_nav_leg(self):
        profile = _reit_profile(
            {
                "net_income_common": 100.0,
                "reported_ffo": 130.0,
                "reported_affo": 120.0,
                "recurring_capex": 8.0,
                "actual_noi": {"value": 200.0, "basis": "actual", "period_end": "2026-09-30"},
            },
            claims={"excess_cash": 100.0, "total_debt": 500.0, "leases": 50.0, "minority_interest": 0.0, "period_end": "2025-12-31", "warnings": []},
        )
        result = run_reit_valuation(profile, FULL_FIXTURE, BASE_ONLY, {})
        self.assertIn("claims_period_scope_mismatch", result["reit_leg_contract"]["nav_leg"]["missing_inputs"])
        self.assertIsNone(result["base_nav_per_share"])

    def test_derived_affo_without_capex_still_refuses_directly(self):
        profile = _reit_profile({"net_income_common": 100.0, "reported_ffo": 130.0, "adjusted_ebitda": 200.0})
        with self.assertRaises(ValidationError) as ctx:
            run_reit_valuation(profile, FULL_FIXTURE, BASE_ONLY, {})
        self.assertIn("requires sourced recurring/maintenance capex", str(ctx.exception))


def _holding_profile(specialized_inputs, *, segmentation=None):
    profile = {
        "company_id": "wp3-hold",
        "archetype": "diversified insurance company",
        "canonical_archetype": "diversified",
        "valuation_currency": "USD",
        "unit": "USD_m",
        "shares": 100.0,
        "actuals": {},
        "claims": {},
        "specialized_inputs": specialized_inputs,
    }
    if segmentation is not None:
        profile["segmentation"] = segmentation
    return profile


BRIDGE = {
    "parent_debt": 200.0,
    "leases": 0.0,
    "minority_claims": 0.0,
    "other_claims": 0.0,
    "corporate_cost_capitalized": 100.0,
    "tax_leakage": 0.0,
    "excess_cash": 50.0,
    "nonoperating_assets": 0.0,
    "parent_debt_basis": "parent_only",
}
INSURANCE_PART = {"name": "Insurance", "basis": "equity_value", "value": 800.0, "ownership": 1.0, "method": "residual income", "source": "synthetic", "subsidiary_debt_reflected": True}
INDUSTRIAL_PART = {
    "name": "Industrial",
    "basis": "enterprise_value",
    "value": 600.0,
    "ownership": 0.5,
    "method": "dcf",
    "source": "synthetic",
    "local_net_claims": {"excess_cash": 20.0, "total_debt": 120.0, "leases": 0.0, "minority_interest": 0.0},
}


class MixedHoldingTests(unittest.TestCase):
    def test_valued_parts_sotp_deducts_parent_bridge_once_without_subsidiary_debt_double_count(self):
        inputs = {"parts": [dict(INSURANCE_PART), dict(INDUSTRIAL_PART)], "parent_bridge": dict(BRIDGE)}
        result = value_company(_holding_profile(inputs), {}, assumptions_fixture={}, valuation_assumptions_all={}, ai_validation={})
        # 800 (equity part, subsidiary debt already reflected)
        # + 0.5 * (EV 600 + local cash 20 - local debt 120) = 250 (EV part after local bridge)
        # + 50 cash - 200 parent-only debt - 100 corporate costs = 800.
        self.assertAlmostEqual(result["base_equity_value"], 800.0, places=6)
        self.assertAlmostEqual(result["base_value_per_share"], 8.0, places=6)
        self.assertEqual(result["template_id"], "sum_of_the_parts")
        self.assertEqual(result["status"], "diagnostic_pending_domain_signoff")
        self.assertFalse(result["authoritative"])

    def test_incomplete_parts_refuse_instead_of_insurer_or_generic_fallback(self):
        segmentation = {
            "valued_parts": [],
            "missing_parts": [
                {"name": "Insurance", "missing": ["value", "basis", "ownership", "method"]},
                {"name": "Railroad", "missing": ["value", "basis", "ownership", "method"]},
            ],
        }
        result = value_company(_holding_profile({}, segmentation=segmentation), {}, assumptions_fixture={}, valuation_assumptions_all={}, ai_validation={})
        self.assertTrue(result["refused"])
        self.assertEqual(result["template_id"], "sum_of_the_parts")
        self.assertIn("valued_parts", result["missing_inputs"])
        self.assertEqual({e["name"] for e in result["missing_parts"]}, {"Insurance", "Railroad"})

    def test_equity_part_without_debt_reflection_declaration_refuses(self):
        part = {k: v for k, v in INSURANCE_PART.items() if k != "subsidiary_debt_reflected"}
        inputs = {"parts": [part, dict(INDUSTRIAL_PART)], "parent_bridge": dict(BRIDGE)}
        result = value_company(_holding_profile(inputs), {}, assumptions_fixture={}, valuation_assumptions_all={}, ai_validation={})
        self.assertTrue(result["refused"])
        self.assertIn("parts.Insurance.subsidiary_debt_reflected", result["missing_inputs"])

    def test_consolidated_parent_debt_basis_refuses_double_count(self):
        bridge = {**BRIDGE, "parent_debt_basis": "consolidated"}
        inputs = {"parts": [dict(INSURANCE_PART), dict(INDUSTRIAL_PART)], "parent_bridge": bridge}
        result = value_company(_holding_profile(inputs), {}, assumptions_fixture={}, valuation_assumptions_all={}, ai_validation={})
        self.assertTrue(result["refused"])
        self.assertIn("parent_bridge.parent_debt_basis_parent_only_required", result["missing_inputs"])
        self.assertTrue(result["double_count_risks"])

    def test_enterprise_part_without_local_bridge_refuses(self):
        part = {k: v for k, v in INDUSTRIAL_PART.items() if k != "local_net_claims"}
        inputs = {"parts": [dict(INSURANCE_PART), part], "parent_bridge": dict(BRIDGE)}
        result = value_company(_holding_profile(inputs), {}, assumptions_fixture={}, valuation_assumptions_all={}, ai_validation={})
        self.assertTrue(result["refused"])
        self.assertIn("parts.Industrial.local_net_claims", result["missing_inputs"])

    def test_placeholder_part_refused_by_sotp_calculator(self):
        with self.assertRaises(ModelValidationError):
            sum_of_the_parts(
                parts=[{"name": "Cloud", "basis": "enterprise_value", "value": 600.0, "method": "segment_placeholder_requires_multiple"}],
                shares_or_units=100.0,
            )

    def test_valued_segments_produce_valued_parts(self):
        plan = SegmentPlan(
            primary_archetype="conglomerate",
            secondary_archetypes=["insurer"],
            segments=[
                Segment("Insurance", revenue=500.0, value=800.0, basis="equity_value", ownership=1.0, method="residual income", subsidiary_debt_reflected=True),
                Segment(
                    "Industrial",
                    revenue=500.0,
                    value=600.0,
                    basis="enterprise_value",
                    ownership=1.0,
                    method="dcf",
                    local_net_claims={"excess_cash": 20.0, "total_debt": 120.0, "leases": 0.0, "minority_interest": 0.0},
                ),
            ],
        )
        decision = assess_segmentation(plan, {"revenue": 1000.0})
        self.assertTrue(decision["sotp_valuation_ready"])
        self.assertEqual(len(decision["valued_parts"]), 2)
        self.assertTrue(all(p["valued"] for p in decision["parts"]))


class BankTypedRefusalTests(unittest.TestCase):
    def test_bank_missing_inputs_typed_refusal_not_raise(self):
        profile = {"company_id": "wp3-bank", "archetype": "regional bank", "valuation_currency": "USD", "unit": "USD_m", "actuals": {}, "claims": {}, "shares": 100.0, "price": 10.0}
        result = value_company(profile, {"cost_of_equity": 0.09}, assumptions_fixture={"assumptions": {}}, valuation_assumptions_all={})
        self.assertTrue(result["refused"])
        self.assertEqual(result["template_id"], "bank_residual_income")
        self.assertIn("book_value_common_equity", result["missing_inputs"])
        self.assertIn("roe_path", result["missing_inputs"])


class _CapturingAI:
    def __init__(self):
        self.user = ""

    def usage_summary(self):
        return {"input_tokens": 0, "output_tokens": 0, "estimated_cost_usd": 0.0, "estimated_cost_eur": 0.0}

    def chat_json(self, role, system, user, max_output_tokens=0):
        self.user = user
        return {"assumptions": [], "forecasting_requirements": [], "missing_information": []}


class ForecastAiCanonicalContextTests(unittest.TestCase):
    def test_prompt_carries_canonical_family_and_managed_care_constraint(self):
        client = _CapturingAI()
        profile = {"name": "Example Health", "ticker": "EXH", "canonical_archetype": "managed_care", "archetype": "health insurer", "actuals": {}}
        propose_forecast_assumptions(client, company_id="exh", profile=profile, evidence=[], horizon=5)
        self.assertIn("managed_care", client.user)
        self.assertIn("do NOT propose P&C insurer parameters", client.user)


if __name__ == "__main__":
    unittest.main()
