# pylint: disable=missing-class-docstring,missing-function-docstring,import-outside-toplevel,line-too-long,too-many-lines,too-many-public-methods,too-many-locals,too-many-statements,unused-variable,invalid-name
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument
"""Economic transmission, quantification hierarchy, beneficiaries, thesis changes and graph safeguard tests."""

from __future__ import annotations

import unittest

from invest.analysis.event_transmission import (
    assess_beneficiary_candidates,
    assess_event_thesis_change,
    build_economic_relationship,
    compile_event_transmission_graph,
    deduplicate_event_red_flags,
    duration_sensitivity,
    independent_reconstruct_financial_effect,
    transmit_event_to_financials,
)

EVENT = {"canonical_event_id": "EVT_TEST", "event_category": "export_control"}


def _rel(**overrides):
    base = {
        "event_id": "EVT_TEST",
        "cause": "export_control",
        "effect": "affected_product_geography_revenue",
        "direction": "negative",
        "mechanism": "export licensing restricts covered sales",
        "scope": "company",
        "financial_line": "revenue",
        "company_id": "ACME",
        "method": "A",
        "evidence": [{"evidence_id": "SEC-8K", "source_url": "https://www.sec.gov/Archives/8k.htm"}],
        "affected_share": 0.5,
        "magnitude": 0.1,
        "magnitude_kind": "fractional",
        "estimation_methodology": "disclosed geographic revenue share times announced affected scope",
    }
    base.update(overrides)
    return base


class RelationshipValidationTests(unittest.TestCase):
    def test_required_fields_and_valid_methods(self):
        relationship = build_economic_relationship(**_rel(method="A"))
        for field in (
            "event_id",
            "cause",
            "effect",
            "direction",
            "mechanism",
            "scope",
            "affected_share",
            "exposure_geography",
            "lag_months",
            "nonlinearity",
            "mitigating_factors",
            "hedging",
            "pass_through",
            "substitution",
            "evidence",
            "estimation_method",
            "estimation_methodology",
            "confidence",
            "unresolved_inputs",
        ):
            self.assertIn(field, relationship)
        self.assertTrue(relationship["required_fields_present"])
        self.assertTrue(relationship["quantitative_allowed"])
        self.assertTrue(relationship["disclosed_fact"])
        self.assertEqual(relationship["estimation_method"], "A")

    def test_method_f_qualitative_never_numeric(self):
        relationship = build_economic_relationship(**_rel(method="F", magnitude=0.15))
        self.assertFalse(relationship["quantitative_allowed"])
        self.assertIsNone(relationship["magnitude"])
        self.assertEqual(relationship["proposed_magnitude"], 0.15)
        self.assertIn("qualitative_relationship_cannot_be_numeric", relationship["refusals"])
        result = transmit_event_to_financials(EVENT, [relationship], baseline={"revenue": 1000.0})
        self.assertFalse(result["relationship_effects"])
        self.assertTrue(any(row["reason"] == "not_quantitatively_supported" for row in result["refusals"]))
        self.assertFalse(result["disclosure"]["qualitative_promoted_to_numeric"])

    def test_ai_generated_coefficient_without_evidence_rejected(self):
        relationship = build_economic_relationship(**_rel(method="C", evidence=[], magnitude=0.25))
        self.assertFalse(relationship["quantitative_allowed"])
        self.assertIsNone(relationship["magnitude"])
        self.assertIn("numeric_effect_requires_traceable_evidence", relationship["refusals"])
        self.assertEqual(relationship["proposed_magnitude"], 0.25)
        result = transmit_event_to_financials(EVENT, [relationship], baseline={"revenue": 1000.0})
        self.assertEqual(
            result["final_financial_statement_effects"]["revenue"] if "final_financial_statement_effects" in result else result["components"]["final_financial_statement_effects"]["revenue"],
            [0.0, 0.0, 0.0],
        )

    def test_method_e_requires_explicit_scenario_assumption_range(self):
        missing = build_economic_relationship(**_rel(method="E", magnitude=0.05))
        self.assertFalse(missing["quantitative_allowed"])
        self.assertIn("method_e_requires_explicit_assumption_range", missing["refusals"])
        valid = build_economic_relationship(**_rel(method="E", magnitude=0.05, assumption_range=[0.02, 0.08]))
        self.assertTrue(valid["quantitative_allowed"])
        self.assertTrue(valid["scenario_only"])
        self.assertFalse(valid["disclosed_fact"])
        self.assertFalse(valid["promoted_to_disclosed_fact"])
        result = transmit_event_to_financials(EVENT, [valid], baseline={"revenue": 1000.0})
        self.assertTrue(result["components"]["incremental_event_scenario"]["any_scenario_only"])
        self.assertFalse(result["disclosure"]["method_e_promoted_to_disclosed_fact"])

    def test_missing_exposure_share_is_unresolved_not_zero(self):
        relationship = build_economic_relationship(**_rel(affected_share=None))
        self.assertTrue(any("unresolved" in reason for reason in relationship["unresolved_inputs"]))
        self.assertIsNone(relationship["affected_share"])
        self.assertFalse(relationship["missing_exposure_is_verified_zero"])
        result = transmit_event_to_financials(EVENT, [relationship], baseline={"revenue": 1000.0})
        self.assertFalse(result["relationship_effects"])
        self.assertTrue(any("unresolved_exposure" in row["reason"] for row in result["refusals"]))
        graph = compile_event_transmission_graph(EVENT, [relationship])
        self.assertTrue(graph["unresolved_edges"])
        self.assertFalse(graph["quantitative_execution_graph"]["edges"])

    def test_invalid_affected_share_and_pass_through_rejected(self):
        relationship = build_economic_relationship(**_rel(affected_share=1.5, pass_through=2.0))
        self.assertIsNone(relationship["affected_share"])
        self.assertIsNone(relationship["pass_through"])
        self.assertIn("affected_share_must_be_between_0_and_1", relationship["refusals"])
        self.assertIn("pass_through_must_be_between_0_and_1", relationship["refusals"])

    def test_absolute_magnitude_requires_unit_and_tax_basis(self):
        rejected = build_economic_relationship(**_rel(magnitude=100.0, magnitude_kind="absolute", financial_line="cogs"))
        self.assertFalse(rejected["quantitative_allowed"])
        self.assertIn("absolute_numeric_effect_requires_unit_and_tax_basis", rejected["refusals"])
        accepted = build_economic_relationship(**_rel(magnitude=100.0, magnitude_kind="absolute", financial_line="cogs", unit="USD millions", tax_basis="pre_tax_deductible"))
        self.assertTrue(accepted["quantitative_allowed"])
        self.assertEqual(accepted["unit"], "USD millions")
        self.assertEqual(accepted["tax_basis"], "pre_tax_deductible")


class FinancialTransmissionTests(unittest.TestCase):
    def test_hedging_and_contract_locks_affect_only_covered_exposure(self):
        relationship = build_economic_relationship(**_rel(affected_share=0.5, magnitude=0.1, hedging={"hedged_share": 0.4, "contract_lock_share": 0.5}))
        self.assertEqual(relationship["hedging"]["uncovered_share"], 0.15)
        result = transmit_event_to_financials(EVENT, [relationship], baseline={"revenue": 1000.0})
        effect = result["relationship_effects"][0]
        self.assertAlmostEqual(effect["annual_effect_year1"], 15.0)
        reconstructed = independent_reconstruct_financial_effect(relationship, baseline={"revenue": 1000.0})
        self.assertTrue(reconstructed["reconstructable"])
        self.assertAlmostEqual(reconstructed["annual_effect_year1"], effect["annual_effect_year1"])

    def test_pass_through_applies_only_to_revenue_and_cogs(self):
        revenue = build_economic_relationship(**_rel(affected_share=1.0, magnitude=0.1, pass_through=0.5))
        result = transmit_event_to_financials(EVENT, [revenue], baseline={"revenue": 1000.0})
        self.assertAlmostEqual(result["relationship_effects"][0]["annual_effect_year1"], 50.0)
        opex = build_economic_relationship(**_rel(affected_share=1.0, magnitude=0.1, pass_through=0.5, financial_line="opex", mechanism="compliance cost"))
        result_opex = transmit_event_to_financials(EVENT, [opex], baseline={"opex": 200.0})
        self.assertAlmostEqual(result_opex["relationship_effects"][0]["annual_effect_year1"], 20.0)

    def test_duration_and_lag_cumulative_effects(self):
        relationship = build_economic_relationship(**_rel(affected_share=1.0, magnitude=0.1, lag_months=12.0, duration_months=24.0))
        result = transmit_event_to_financials(EVENT, [relationship], baseline={"revenue": 1000.0}, horizon_years=4)
        self.assertEqual(result["relationship_effects"][0]["annual_effect_year1"], 0.0)
        self.assertAlmostEqual(result["relationship_effects"][0]["cumulative_effect_horizon"], 200.0)
        yearly = result["components"]["final_financial_statement_effects"]["revenue"]
        self.assertEqual(yearly, [0.0, 100.0, 100.0, 0.0])
        sensitivity = duration_sensitivity(100.0, [6.0, 12.0, 24.0, 36.0], horizon_years=4)
        self.assertTrue(sensitivity["monotonic_in_duration"])
        self.assertEqual([row["cumulative_effect"] for row in sensitivity["sensitivity"]], [50.0, 100.0, 200.0, 300.0])

    def test_tax_and_fcff_line_propagation(self):
        relationship = build_economic_relationship(**_rel(affected_share=1.0, magnitude=0.1, financial_line="revenue"))
        result = transmit_event_to_financials(EVENT, [relationship], baseline={"revenue": 1000.0}, tax_rate=0.2)
        final = result["components"]["final_financial_statement_effects"]
        self.assertEqual(final["revenue"], [100.0, 100.0, 100.0])
        self.assertEqual(final["operating_income"], [100.0, 100.0, 100.0])
        self.assertEqual(final["taxes"], [-20.0, -20.0, -20.0])
        self.assertEqual(final["fcff"], [80.0, 80.0, 80.0])
        self.assertEqual(final["net_income"], [80.0, 80.0, 80.0])

    def test_double_counting_guards_guidance_current_actuals_existing_commodity_and_prior_mechanism(self):
        relationship = build_economic_relationship(**_rel(affected_share=1.0, magnitude=0.1))
        for flag in ("management_guidance_includes_effect", "current_actuals_include_effect", "existing_commodity_price_move_recognized"):
            result = transmit_event_to_financials(EVENT, [relationship], baseline={"revenue": 1000.0}, already_reflected_in={flag: True})
            self.assertFalse(result["relationship_effects"])
            self.assertFalse(result["double_counting_guard"]["applied"])
            self.assertEqual(result["components"]["final_financial_statement_effects"]["revenue"], [0.0, 0.0, 0.0])
        prior = {"event_id": "EVT_PRIOR", "mechanism": relationship["mechanism"], "financial_line": "revenue", "company_id": "ACME"}
        duplicate = transmit_event_to_financials(EVENT, [relationship], baseline={"revenue": 1000.0}, prior_event_effects=[prior])
        self.assertFalse(duplicate["relationship_effects"])
        self.assertTrue(any(guard["guard"] == "duplicate_mechanism_line_rejected" for guard in duplicate["double_counting_guard"]["guards"]))

    def test_distinct_mechanisms_on_same_line_are_preserved(self):
        volume = build_economic_relationship(**_rel(mechanism="volume restriction", factor_id="volume", affected_share=1.0))
        price = build_economic_relationship(**_rel(mechanism="price pass-through", factor_id="price", direction="positive", magnitude=0.05, affected_share=1.0))
        result = transmit_event_to_financials(EVENT, [volume, price], baseline={"revenue": 1000.0})
        self.assertEqual(len(result["relationship_effects"]), 2)
        self.assertAlmostEqual(result["components"]["final_financial_statement_effects"]["revenue"][0], 150.0)

    def test_wacc_not_mechanically_increased_and_evidence_supported_systematic_risk(self):
        negative = build_economic_relationship(**_rel(affected_share=1.0, magnitude=-0.2))
        result = transmit_event_to_financials(EVENT, [negative], baseline={"revenue": 1000.0})
        self.assertFalse(result["systematic_risk"]["wacc_change_supported"])
        self.assertEqual(result["systematic_risk"]["wacc_adjustment_basis_points"], 0)
        supported = build_economic_relationship(**_rel(affected_share=1.0, magnitude=-0.2, systematic_risk_evidence="peer beta re-estimation from observed regime shift"))
        result_supported = transmit_event_to_financials(EVENT, [supported], baseline={"revenue": 1000.0})
        self.assertTrue(result_supported["systematic_risk"]["wacc_change_supported"])
        self.assertEqual(result_supported["systematic_risk"]["basis"], "explicit_systematic_risk_evidence")

    def test_intrinsic_value_change_requires_supported_coefficient_and_is_not_market_loss(self):
        relationship = build_economic_relationship(**_rel(affected_share=1.0, magnitude=0.1))
        refused = transmit_event_to_financials(EVENT, [relationship], baseline={"revenue": 1000.0}, tax_rate=0.2)
        self.assertIsNone(refused["valuation_impact"])
        self.assertTrue(refused["valuation_refusal"]["refused"])
        supported = build_economic_relationship(
            **_rel(
                affected_share=1.0,
                magnitude=0.1,
                valuation_sensitivity=30.0,
                valuation_sensitivity_basis={
                    "derivation": "dV/dFCFF from authoritative consolidated DCF at frozen assumptions",
                    "units": "equity_value_per_share_per_annual_fcff_million",
                    "domain": "near-current assumptions around frozen base case",
                    "reconciliation_to_authoritative_model": "reproduces engine base value when applied to base FCFF",
                },
            )
        )
        supported_result = transmit_event_to_financials(EVENT, [supported], baseline={"revenue": 1000.0}, tax_rate=0.2)
        self.assertIsNotNone(supported_result["valuation_impact"])
        self.assertAlmostEqual(supported_result["valuation_impact"]["year1_annual_fcff_value_effect"], 80.0 * 30.0)
        self.assertTrue(supported_result["valuation_impact"]["intrinsic_value_change_is_not_immediate_market_loss"])

    def test_valuation_stage_outputs_refusals_and_separation(self):
        from invest.analysis.event_pipeline import event_valuation_impact_stage

        relationship = build_economic_relationship(**_rel(affected_share=1.0, magnitude=0.1))
        document = {"ticker": "ACME", "profile": {"actuals": {"revenue": 1000.0}}, "event_bundle": {"events": [EVENT], "relationships": [relationship]}}
        payload = event_valuation_impact_stage(document)
        self.assertTrue(payload["validation"]["checks"][-1]["status"] == "pass")
        row = payload["outputs"]["valuation_impacts"][0]
        self.assertTrue(row["valuation_transmission"]["refused"])
        self.assertTrue(row["intrinsic_value_change_is_not_immediate_market_loss"])


class TransmissionGraphTests(unittest.TestCase):
    def test_exploratory_vs_quantitative_graph_and_materiality_dedup(self):
        material = build_economic_relationship(**_rel(affected_share=1.0, magnitude=0.1))
        immaterial = build_economic_relationship(**_rel(affected_share=0.0001, magnitude=0.0001, factor_id="tiny"))
        qualitative = build_economic_relationship(**_rel(method="F", factor_id="hypothesis"))
        duplicate = dict(material)
        graph = compile_event_transmission_graph(EVENT, [material, immaterial, qualitative, duplicate], materiality_threshold=0.01)
        self.assertEqual(len(graph["quantitative_execution_graph"]["edges"]), 1)
        self.assertTrue(graph["quantitative_execution_graph"]["cycle_free"])
        self.assertEqual(len(graph["below_materiality_edges"]), 1)
        self.assertEqual(len(graph["qualitative_edges"]), 1)
        self.assertEqual(len(graph["duplicate_edges_removed"]), 1)
        self.assertNotIn("duplicate", [node["kind"] for node in graph["exploratory_graph"]["nodes"]])
        self.assertEqual(graph["quantitative_execution_graph"]["edges"][0]["time_indexed_window"], [0.0, None])

    def test_cycle_integrated_with_existing_dependency_graph_removed_from_quantitative_graph(self):
        relationship = build_economic_relationship(**_rel(affected_share=1.0, magnitude=0.1, factor_id="capex_factor", financial_line="revenue", company_id="ACME"))
        existing_cycle = [{"source": "line:ACME:revenue", "target": "factor:capex_factor", "mechanism": "existing feedback loop in company dependency graph"}]
        graph = compile_event_transmission_graph(EVENT, [relationship], existing_dependency_edges=existing_cycle)
        self.assertTrue(graph["safeguards"]["cycle_detected"])
        self.assertTrue(graph["safeguards"]["existing_dependency_graph_integrated"])
        self.assertEqual(graph["quantitative_execution_graph"]["edges"], [])
        self.assertTrue(graph["exploratory_graph"]["edges"])


class BeneficiaryThesisTests(unittest.TestCase):
    def test_price_decline_and_competitor_weakness_are_not_opportunity_mechanisms(self):
        candidates = [
            {"company_id": "PRICEDROP", "why_it_could_benefit": "Share price fell 30% and looks cheap", "evidence": [{"evidence_id": "E1"}], "available_capacity": "idle"},
            {"company_id": "WEAKRIVAL", "why_it_could_benefit": "Competitor lost share", "evidence": [{"evidence_id": "E2"}], "competitor_weakness_only": True},
            {
                "company_id": "CAPABLE",
                "why_it_could_benefit": "Competitor export restriction diverts orders to its qualified alternative product",
                "evidence": [{"evidence_id": "E3", "source_url": "https://www.sec.gov/capable"}],
                "available_capacity": "idle capacity disclosed",
                "customer_switching_costs": "qualification completed",
                "regulatory_constraints": [],
                "execution_risks": ["ramp timing"],
                "timing": "6-12 months",
                "margin_impact": "positive",
            },
            {"company_id": "NOMECH", "why_it_could_benefit": "", "evidence": [{"evidence_id": "E4"}]},
        ]
        result = assess_beneficiary_candidates(EVENT, candidates)
        statuses = {row["company_id"]: row["status"] for row in result["candidates"]}
        self.assertEqual(statuses["PRICEDROP"], "rejected_no_supported_mechanism")
        self.assertEqual(statuses["WEAKRIVAL"], "unverified_capture_capability")
        self.assertEqual(statuses["CAPABLE"], "supported_potential_beneficiary")
        self.assertEqual(statuses["NOMECH"], "rejected_no_supported_mechanism")
        for row in result["candidates"]:
            self.assertTrue(row["research_candidate_only"])
            self.assertTrue(row["not_automatically_classified_as_opportunity"])
            for field in (
                "why_it_could_benefit",
                "available_capacity",
                "customer_switching_costs",
                "regulatory_constraints",
                "execution_risks",
                "timing",
                "margin_impact",
                "counterarguments",
                "evidence_required",
            ):
                self.assertIn(field, row)

    def test_thesis_change_preserves_origin_and_requires_reassessment_evidence(self):
        thesis = {"origin": "user_authored", "statement": "Margin expansion from premium pricing will continue.", "issuer_id": "ACME"}
        change = assess_event_thesis_change(
            EVENT,
            thesis=thesis,
            company_assessment={
                "company_id": "ACME",
                "direction": "negative",
                "mechanism": "export controls restrict premium product sales",
                "evidence": [{"evidence_id": "SEC-8K"}],
                "evidence_ids": ["SEC-8K"],
                "affected_assumption": "premium product demand is unrestricted",
                "reason": "export licensing removes a material geography",
                "confidence": "moderate",
                "remaining_uncertainty": ["license denial rate"],
            },
        )
        self.assertTrue(change["origin_preserved"])
        self.assertTrue(change["original_thesis_unchanged"])
        self.assertEqual(change["origin"], "user_authored")
        self.assertFalse(change["trade_or_order_triggered"])
        self.assertIn(change["classification"], {"weakens_thesis", "introduces_new_risk", "invalidates_material_assumption"})
        self.assertIn("previous_belief", change)
        self.assertIn("new_evidence", change)
        self.assertIn("next_event_or_evidence_to_monitor", change)
        unsupported = assess_event_thesis_change(EVENT, thesis=thesis, company_assessment={"company_id": "ACME", "direction": "negative"})
        self.assertEqual(unsupported["classification"], "requires_additional_research")
        self.assertIsNone(unsupported["quantitative_impact"])
        invalidating = assess_event_thesis_change(
            EVENT,
            thesis=thesis,
            company_assessment={"direction": "negative", "mechanism": "pricing power lost", "evidence_ids": ["E"], "thesis_impact": "invalidates", "falsified_assumptions": ["premium pricing"]},
        )
        self.assertEqual(invalidating["classification"], "invalidates_material_assumption")
        self.assertTrue(invalidating["red_flag_consequence"]["single_underlying_event_penalized_once"])

    def test_duplicate_red_flags_for_same_underlying_event_collapsed(self):
        flags = [
            {"finding_id": "F1", "underlying_event_id": "EVT_1", "event_dedup_key": "EVT_1:channel", "category": "margin"},
            {"finding_id": "F2", "underlying_event_id": "EVT_1", "event_dedup_key": "EVT_1:channel", "category": "margin"},
            {"finding_id": "F3", "underlying_event_id": "EVT_2", "event_dedup_key": "EVT_2:channel"},
        ]
        deduped = deduplicate_event_red_flags(flags)
        self.assertEqual(len(deduped["unique_flags"]), 2)
        self.assertEqual(deduped["duplicate_flag_ids_removed"], ["F2"])


if __name__ == "__main__":
    unittest.main()
