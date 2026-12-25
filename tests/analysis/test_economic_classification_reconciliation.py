"""Offline economic classification reconciliation tests (Milestone 7.2G Objective 1).

Unseen-company matrix built from synthetic market metadata and evidence only: no ticker lookups,
network or AI. The tests assert the economic invariants of the reconciler:

* an issuer that SELLS TO an industry is not that industry (machinery -> mining, components ->
  defense, devices -> healthcare, services -> energy, payments -> banks);
* genuine specialized issuers (commodity producer, bank, insurer, REIT) still classify correctly;
* sourced segment revenue decides multi-business archetypes, with secondary businesses and an
  explicit ambiguity state when no segment dominates;
* provider/SIC metadata only corroborates an activity signal and cannot override it;
* customer/supplier/input mentions never become the issuer's archetype;
* confidence is monotone in corroborating sources and stays low for a lone provider token.
"""

from __future__ import annotations

import unittest

from invest.analysis.classification import (
    baseline_classification,
    check_business_archetype_consistency,
    classify_company,
    reconcile_economic_classification,
)
from invest.analysis.orchestrator import _analysis_status, _ensure_valuation_refusal
from invest.valuation.engine import _run_specialized_if_applicable


def _ev(text, eid="EV1"):
    return {"kind": "filing_excerpt", "text": text, "evidence_id": eid}


def _reconcile(market, evidence=None):
    return reconcile_economic_classification(market, evidence=evidence)


GENERIC_PROVIDER = {"industry": "Services-Business Services, NEC"}


class ValuationRefusalTests(unittest.TestCase):
    def test_missing_insurer_inputs_propagate_refusal(self):
        valuation = _run_specialized_if_applicable(
            {"company_id": "synthetic", "shares": 100, "valuation_currency": "USD"},
            {"insurer"},
            {"cost_of_equity": 0.1},
            {},
            {},
            {},
            family="insurer",
        )
        _ensure_valuation_refusal(valuation)
        self.assertIsNone(valuation["base_value_per_share"])
        self.assertTrue(valuation["refused"])
        self.assertIn("book_value_common_equity", valuation["refusal_reason"])
        status = _analysis_status(
            price_available=True,
            valuation_refused=valuation["refused"],
            point_estimate_justified=False,
            research={},
            financial_package={},
            market={},
            valuation_refusal_reason=valuation["refusal_reason"],
        )
        self.assertEqual(status["status"], "partial")
        self.assertEqual(status["reason"], valuation["refusal_reason"])

    def test_empty_valuation_gets_refusal_and_existing_reason_is_preserved(self):
        for valuation, reason in (
            ({"base_value_per_share": None}, "valuation_produced_no_base_value"),
            ({"base_value_per_share": None, "refusal_reasons": ["missing price"]}, "missing price"),
        ):
            with self.subTest(reason=reason):
                _ensure_valuation_refusal(valuation)
                self.assertTrue(valuation["refused"])
                self.assertEqual(valuation["refusal_reason"], reason)
        valuation = {"base_value_per_share": 0}
        _ensure_valuation_refusal(valuation)
        self.assertNotIn("refused", valuation)


class CustomerIndustryDiscriminationTests(unittest.TestCase):
    """An issuer supplying an industry must remain an operating company."""

    def test_machinery_manufacturer_serving_mining_and_oil_customers_is_operating(self):
        evidence = [_ev("We manufacture and sell machinery, engines and equipment to mining and oil and gas customers.")]
        for market in (
            {"industry": "Farm & Heavy Construction Machinery", "sector": "Industrials"},
            {"industry": "Oil & Gas Equipment & Services", "sector": "Energy"},
            {"industry": "Oil & Gas Integrated", "sector": "Energy"},
        ):
            with self.subTest(industry=market["industry"]):
                result = _reconcile(market, evidence)
                self.assertEqual(result["archetype"], "operating company")
                self.assertEqual(result["supporting_evidence"]["primary_activity"]["archetype"], "operating company")

    def test_energy_transportation_segment_with_oil_customers_does_not_force_commodity(self):
        market = {
            "industry": "Farm & Heavy Construction Machinery",
            "sector": "Industrials",
            "segment_financials": [
                {"name": "Machinery", "revenue": 60.0, "description": "manufactures construction and mining machinery"},
                {"name": "Energy & Transportation", "revenue": 25.0, "description": "manufactures engines and turbines sold to oil and gas customers"},
                {"name": "Other", "revenue": 15.0},
            ],
        }
        result = _reconcile(market)
        self.assertEqual(result["archetype"], "operating company")
        self.assertNotEqual(result["archetype"], "commodity producer")

    def test_manufacturer_of_oil_gas_production_equipment_is_operating(self):
        evidence = [_ev("We design, manufacture and sell oil and gas production equipment and valves.")]
        result = _reconcile({"industry": "Oil & Gas Equipment & Services", "sector": "Energy"}, evidence)
        self.assertEqual(result["archetype"], "operating company")

    def test_components_supplier_to_defense_is_operating(self):
        evidence = [_ev("We design and manufacture components and systems for defense customers.")]
        result = _reconcile({"industry": "Aerospace & Defense", "sector": "Industrials"}, evidence)
        self.assertEqual(result["archetype"], "operating company")

    def test_medical_devices_supplier_to_healthcare_is_operating(self):
        evidence = [_ev("The company manufactures medical devices and diagnostic equipment sold to hospitals and healthcare providers.")]
        result = _reconcile({"industry": "Medical Devices", "sector": "Health Care"}, evidence)
        self.assertEqual(result["archetype"], "operating company")

    def test_industrial_services_to_energy_customers_is_operating(self):
        evidence = [_ev("We provide industrial and environmental services to energy customers, including oil and gas producers.")]
        result = _reconcile({"industry": "Industrials", "sector": "Industrials"}, evidence)
        self.assertEqual(result["archetype"], "operating company")

    def test_payments_processor_serving_banks_is_operating_not_bank(self):
        evidence = [_ev("We provide payment processing software and transaction processing services to banks and financial institutions; revenue is earned from transaction fees.")]
        result = _reconcile({"industry": "Software - Infrastructure", "sector": "Technology"}, evidence)
        self.assertEqual(result["archetype"], "operating company")
        self.assertNotEqual(result["archetype"], "bank")


class GenuineSpecializedIssuerTests(unittest.TestCase):
    """Contrast cases: real producers/banks/insurers/REITs still classify correctly."""

    def test_oil_and_gas_producer_selling_crude_and_gas_is_commodity_producer(self):
        evidence = [_ev("Our revenues are derived from the sale of crude oil and natural gas produced from our properties.")]
        result = _reconcile({"industry": "Oil & Gas Integrated", "sector": "Energy"}, evidence)
        self.assertEqual(result["archetype"], "commodity producer")
        self.assertEqual(result["supporting_evidence"]["primary_activity"]["archetype"], "commodity producer")

    def test_provider_only_specialized_archetypes_remain_unresolved(self):
        for industry in (
            "Oil & Gas Integrated",
            "Mining",
            "Banks - Diversified",
            "Insurance - Diversified",
            "REIT - Specialty",
            "Utilities - Regulated Electric",
        ):
            with self.subTest(industry=industry):
                result = _reconcile({"industry": industry, "sector": ""})
                self.assertEqual(result["archetype"], "operating company")
                self.assertEqual(result["ambiguity"]["status"], "insufficient_evidence")
                self.assertLessEqual(result["confidence"], 0.4)

    def test_bank_insurer_and_reit_activity_evidence(self):
        cases = (
            ("We accept deposits and lend to consumers and businesses, earning net interest income.", "bank"),
            ("We underwrite property and casualty insurance and earn premiums from policyholders.", "insurer"),
            ("We own and operate shopping centers and earn rental income from leases.", "equity REIT"),
        )
        for text, expected in cases:
            with self.subTest(expected=expected):
                result = _reconcile({}, [_ev(text)])
                self.assertEqual(result["archetype"], expected)


class StrongSpecializedSignalTests(unittest.TestCase):
    """A strong specialized mechanism survives generic/garbage provider metadata.

    The provider label "Services-Business Services, NEC" is a generic operating-company bucket; it
    must not downgrade an issuer whose own activity states a strong specialized mechanism. The
    disagreement stays visible as material_conflict instead of being silently forced.
    """

    def test_real_bank_with_generic_provider_stays_bank_and_discloses_conflict(self):
        result = _reconcile(GENERIC_PROVIDER, [_ev("The company accepts deposits and makes commercial loans")])
        self.assertEqual(result["archetype"], "bank")
        self.assertNotEqual(result["archetype"], "operating company")
        self.assertEqual(result["archetype_source"], "primary_activity")
        self.assertIsNotNone(result["ambiguity"])
        self.assertEqual(result["ambiguity"]["status"], "material_conflict")
        self.assertIn("bank", result["ambiguity"]["competing_archetypes"])
        self.assertIn("operating company", result["ambiguity"]["competing_archetypes"])
        self.assertGreater(result["confidence"], 0.0)
        self.assertTrue(any(conflict["sources"] == ["primary_activity", "provider"] for conflict in result["conflicts"]))

    def test_real_insurer_with_generic_provider_stays_insurer(self):
        result = _reconcile(GENERIC_PROVIDER, [_ev("We underwrite property and casualty insurance and earn premiums from policyholders.")])
        self.assertEqual(result["archetype"], "insurer")
        self.assertEqual(result["ambiguity"]["status"], "material_conflict")
        self.assertIn("insurer", result["ambiguity"]["competing_archetypes"])
        self.assertIn("operating company", result["ambiguity"]["competing_archetypes"])

    def test_real_reit_with_generic_provider_stays_reit(self):
        result = _reconcile(GENERIC_PROVIDER, [_ev("We own and operate shopping centers and earn rental income from leases.")])
        self.assertEqual(result["archetype"], "equity REIT")
        self.assertEqual(result["ambiguity"]["status"], "material_conflict")
        self.assertIn("equity REIT", result["ambiguity"]["competing_archetypes"])

    def test_real_utility_with_generic_provider_stays_utility(self):
        result = _reconcile(GENERIC_PROVIDER, [_ev("We operate a regulated utility and earn a regulated return on our rate base.")])
        self.assertEqual(result["archetype"], "regulated utility")
        self.assertEqual(result["ambiguity"]["status"], "material_conflict")
        self.assertIn("regulated utility", result["ambiguity"]["competing_archetypes"])

    def test_weak_incidental_insurance_mention_is_downgraded_with_conflict(self):
        # A single weak narrative ("offers insurance products") in an internet retailer is not the
        # issuer's mechanism: it is downgraded, but the competing archetypes are disclosed.
        result = _reconcile({"industry": "Internet Retail"}, [_ev("The company offers insurance products")])
        self.assertEqual(result["archetype"], "operating company")
        self.assertEqual(result["archetype_source"], "primary_activity_downgraded_to_operating")
        self.assertEqual(result["ambiguity"]["status"], "material_conflict")
        self.assertIn("insurer", result["ambiguity"]["competing_archetypes"])
        self.assertIn("operating company", result["ambiguity"]["competing_archetypes"])
        self.assertLessEqual(result["confidence"], 0.4)

    def test_meli_style_risk_sentence_stays_operating_company(self):
        evidence = [_ev("We are exposed to increased insurance premiums and may be adversely affected by rising insurance coverage costs.")]
        result = _reconcile({"industry": "Internet Retail"}, evidence)
        self.assertEqual(result["archetype"], "operating company")
        self.assertIsNone(result["supporting_evidence"]["primary_activity"]["archetype"])


class SegmentCompositionTests(unittest.TestCase):
    """Segment revenue decides the archetype; profitability/shares drive secondary/ambiguity."""

    def test_dominant_oil_segment_with_minority_equipment_exposes_secondary_archetype(self):
        market = {
            "industry": "Energy",
            "sector": "Energy",
            "segment_financials": [
                {"name": "Oil & Gas Exploration & Production", "revenue": 60.0, "ebitda": 30.0},
                {"name": "Equipment Manufacturing", "revenue": 40.0, "ebitda": 2.0, "description": "manufactures pumps and industrial equipment"},
            ],
        }
        result = _reconcile(market)
        self.assertEqual(result["archetype"], "commodity producer")
        self.assertIn("operating company", result["secondary_archetypes"])
        self.assertIsNone(result["ambiguity"])

    def test_software_vendor_digital_media_segment_label_does_not_imply_streaming(self):
        from invest.analysis.classification import canonical_business_archetype
        result = canonical_business_archetype(
            tags=("software", "subscription"),
            revenue_model_text="Subscription revenue from creative and document productivity software and digital experience software.",
            industry="Software - Application",
            provider_description="Application software provider with subscription cloud products.",
            segments=[
                {"name": "Digital Media", "revenue": 74.0},
                {"name": "Digital Experience", "revenue": 25.0},
                {"name": "Publishing and Advertising", "revenue": 1.0},
            ],
        )
        self.assertEqual(result["archetype"], "software_saas")
        self.assertEqual(result["evidence"]["segments"]["dominant"], None)

    def test_non_dominant_split_reports_ambiguity_not_a_forced_archetype(self):
        market = {
            "industry": "Energy",
            "sector": "Energy",
            "segment_financials": [
                {"name": "Oil & Gas Exploration & Production", "revenue": 55.0},
                {"name": "Equipment Manufacturing", "revenue": 45.0, "description": "manufactures pumps and industrial equipment"},
            ],
        }
        result = _reconcile(market)
        self.assertEqual(result["archetype"], "commodity producer")  # largest segment, disclosed
        self.assertIsNotNone(result["ambiguity"])
        self.assertEqual(result["ambiguity"]["status"], "material_conflict")
        self.assertIn("commodity producer", result["ambiguity"]["competing_archetypes"])
        self.assertIn("operating company", result["ambiguity"]["competing_archetypes"])
        self.assertLessEqual(result["confidence"], 0.5)

    def test_segment_profitability_does_not_override_largest_revenue(self):
        # EBITDA is tie-breaking context only; the largest revenue segment still decides.
        market = {
            "segment_financials": [
                {"name": "Equipment Manufacturing", "revenue": 70.0, "ebitda": 5.0, "description": "manufactures machinery"},
                {"name": "Oil & Gas Exploration & Production", "revenue": 30.0, "ebitda": 25.0},
            ]
        }
        result = _reconcile(market)
        self.assertEqual(result["archetype"], "operating company")
        self.assertIn("commodity producer", result["secondary_archetypes"])

    def test_provider_cannot_override_dominant_segment(self):
        market = {
            "industry": "Oil & Gas Integrated",
            "sector": "Energy",
            "segment_financials": [
                {"name": "Equipment Manufacturing", "revenue": 80.0, "description": "manufactures machinery and components"},
                {"name": "Oil & Gas Exploration & Production", "revenue": 20.0},
            ],
        }
        result = _reconcile(market)
        self.assertEqual(result["archetype"], "operating company")
        self.assertTrue(any(conflict["sources"] == ["segment_revenue", "provider"] for conflict in result["conflicts"]))


class ProviderAndConfidenceTests(unittest.TestCase):
    def test_provider_oil_and_gas_equipment_services_with_clear_manufacturing_is_operating(self):
        evidence = [_ev("We design and manufacture pumps, valves and components for industrial customers.")]
        result = _reconcile({"industry": "Oil & Gas Equipment & Services", "sector": "Energy"}, evidence)
        self.assertEqual(result["archetype"], "operating company")
        self.assertEqual(result["supporting_evidence"]["provider"]["archetype"], "operating company")

    def test_confidence_is_monotone_in_corroborating_sources(self):
        evidence = [_ev("We manufacture and sell machinery, engines and equipment to mining and oil and gas customers.")]
        base = {"industry": "Farm & Heavy Construction Machinery", "sector": "Industrials"}
        no_sic = _reconcile(base, evidence)
        with_sic = _reconcile({**base, "sic": "3531", "sic_description": "Construction Machinery"}, evidence)
        with_sic_and_segments = _reconcile(
            {**base, "sic": "3531", "sic_description": "Construction Machinery", "segment_financials": [{"name": "Machinery", "revenue": 100.0}]},
            evidence,
        )
        self.assertEqual(no_sic["archetype"], "operating company")
        self.assertEqual(with_sic["archetype"], "operating company")
        self.assertEqual(with_sic_and_segments["archetype"], "operating company")
        self.assertLessEqual(no_sic["confidence"], with_sic["confidence"])
        self.assertLessEqual(with_sic["confidence"], with_sic_and_segments["confidence"])

    def test_single_lone_provider_token_cannot_produce_high_confidence(self):
        result = _reconcile({"industry": "Oil & Gas Integrated", "sector": "Energy"})
        self.assertLessEqual(result["confidence"], 0.4)
        self.assertEqual(result["ambiguity"]["status"], "insufficient_evidence")

    def test_sic_is_supporting_only(self):
        # SIC says oil & gas extraction, but the issuer's own evidence sells equipment to those customers.
        market = {"sic": "1311", "sic_description": "Crude Petroleum and Natural Gas"}
        evidence = [_ev("We manufacture and sell equipment and components to oil and gas producers.")]
        result = _reconcile(market, evidence)
        self.assertEqual(result["archetype"], "operating company")
        self.assertEqual(result["supporting_evidence"]["sic"]["archetype"], "commodity producer")


class MetamorphicInvariantTests(unittest.TestCase):
    def test_reordering_segments_does_not_change_the_primary_archetype(self):
        segments = [
            {"name": "Oil & Gas Exploration & Production", "revenue": 60.0},
            {"name": "Equipment Manufacturing", "revenue": 40.0, "description": "manufactures pumps and industrial equipment"},
        ]
        forward = _reconcile({"segment_financials": segments})
        reverse = _reconcile({"segment_financials": list(reversed(segments))})
        self.assertEqual(forward["archetype"], reverse["archetype"])
        self.assertEqual(forward["secondary_archetypes"], reverse["secondary_archetypes"])

    def test_provider_field_order_and_customer_industry_strings_do_not_change_archetype(self):
        evidence = [_ev("We manufacture and sell machinery, engines and equipment to mining and oil and gas customers.")]
        base = {"industry": "Farm & Heavy Construction Machinery", "sector": "Industrials"}
        customer_industry = {"sector": "Energy", "industry": "Oil & Gas Equipment & Services"}
        heavily_oil = {"industry": "Oil & Gas Integrated", "sector": "Energy"}
        archetypes = {_reconcile(market, evidence)["archetype"] for market in (base, customer_industry, heavily_oil)}
        self.assertEqual(archetypes, {"operating company"})


class AIAdjudicationTests(unittest.TestCase):
    class _FakeClient:
        def __init__(self, payload):
            self.payload = payload

        def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
            return self.payload

    def _market(self):
        return {
            "industry": "Energy",
            "sector": "Energy",
            "segment_financials": [
                {"name": "Oil & Gas Exploration & Production", "revenue": 55.0},
                {"name": "Equipment Manufacturing", "revenue": 45.0, "description": "manufactures pumps and industrial equipment"},
            ],
        }

    def test_cited_ai_interpretation_may_resolve_a_material_conflict(self):
        payload = {
            "archetype": "operating company",
            "archetype_evidence_ids": ["E1"],
            "sector": "Industrials",
            "claims": [{"statement": "equipment manufacturer", "evidence_ids": ["E1"], "category": "fact"}],
        }
        result = classify_company(self._FakeClient(payload), [_ev("We manufacture pumps and industrial equipment.", "E1")], self._market())
        self.assertEqual(result.archetype, "operating company")
        self.assertIsNone(result.ambiguity)
        self.assertEqual(result.source, "ai")

    def test_uncited_ai_override_still_reverts_to_baseline_and_keeps_ambiguity(self):
        payload = {"archetype": "operating company", "sector": "Industrials", "claims": [{"statement": "equipment", "evidence_ids": ["E1"], "category": "fact"}]}
        result = classify_company(self._FakeClient(payload), [_ev("We manufacture pumps and industrial equipment.", "E1")], self._market())
        self.assertEqual(result.archetype, "commodity producer")
        self.assertEqual(result.ambiguity["status"], "material_conflict")
        self.assertTrue(any("archetype_uncited_reverted" in warning for warning in result.warnings))


class CanonicalArchetypeConsistencyTests(unittest.TestCase):
    """Milestone 7.2G.1 item 2: canonical, open-vocabulary and template labels must agree."""

    def test_streaming_media_is_not_a_consumer_goods_business(self):
        result = check_business_archetype_consistency("media_streaming", open_archetype="consumer goods business")
        self.assertFalse(result["compatible"])
        self.assertTrue(any("business_incompatible" in reason for reason in result["reasons"]))
        self.assertTrue(check_business_archetype_consistency("media_streaming", open_archetype="media and content business")["compatible"])

    def test_software_is_not_media(self):
        self.assertFalse(check_business_archetype_consistency("software_saas", open_archetype="media and content business")["compatible"])
        self.assertTrue(check_business_archetype_consistency("software_saas", open_archetype="subscription enterprise cloud software platform")["compatible"])

    def test_specialized_archetype_labels(self):
        cases = (
            ("bank", "bank", True),
            ("bank", "operating company", False),
            ("insurer", "insurance company", True),
            ("reit", "real estate investment trust", True),
            ("utility", "regulated electric utility", True),
            ("commodity_producer", "oil and gas production, refining or services business", True),
            ("commodity_producer", "operating company", False),
        )
        for canonical, label, expected in cases:
            with self.subTest(canonical=canonical, label=label):
                self.assertEqual(check_business_archetype_consistency(canonical, open_archetype=label)["compatible"], expected)

    def test_operating_archetype_labels(self):
        cases = (
            ("consumer_services_restaurant", "food and beverage business", True),
            ("consumer_services_restaurant", "consumer goods business", False),
            ("pharmaceuticals", "pharmaceutical manufacturer", True),
            ("industrial_equipment", "industrial manufacturer", True),
            ("industrial_equipment", "oil and gas production, refining or services business", False),
            ("consumer_staples", "packaged foods and beverages", True),
        )
        for canonical, label, expected in cases:
            with self.subTest(canonical=canonical, label=label):
                self.assertEqual(check_business_archetype_consistency(canonical, open_archetype=label)["compatible"], expected)

    def test_valuation_template_compatibility(self):
        self.assertTrue(check_business_archetype_consistency("bank", valuation_template="bank_residual_income")["compatible"])
        self.assertFalse(check_business_archetype_consistency("bank", valuation_template="consolidated_fcff_dcf")["compatible"])
        self.assertTrue(check_business_archetype_consistency("media_streaming", valuation_template="consolidated_fcff_dcf")["compatible"])
        self.assertFalse(check_business_archetype_consistency("media_streaming", valuation_template="bank_residual_income")["compatible"])
        self.assertTrue(check_business_archetype_consistency("commodity_producer", valuation_template="commodity_normalized_cycle")["compatible"])

    def test_baseline_exposes_the_canonical_archetype(self):
        bank = baseline_classification({"industry": "Banks - Diversified", "sector": "Financial Services"})
        self.assertEqual(bank.canonical_archetype, "other")
        self.assertEqual(bank.to_dict()["canonical_archetype"], "other")
        media = baseline_classification(
            {"industry": "Entertainment", "sector": "Communication Services"},
            evidence=[_ev("Our revenues are primarily derived from monthly membership fees for streaming content.")],
        )
        self.assertEqual(media.canonical_archetype, "media_streaming")
        self.assertFalse(any("archetype_consistency" in warning for warning in media.warnings))

    def test_ai_cannot_assign_specialized_archetype_without_activity(self):
        class _Client:
            @staticmethod
            def chat_json(role, system, user, *, max_output_tokens=700, **kwargs):
                return {
                    "archetype": "bank",
                    "archetype_evidence_ids": ["E1"],
                    "sector": "Financials",
                    "claims": [{"statement": "bank", "evidence_ids": ["E1"], "category": "fact"}],
                }

        result = classify_company(
            _Client(),
            [_ev("Our revenues are primarily derived from monthly membership fees for streaming content.", "E1")],
            {"industry": "Entertainment", "sector": "Communication Services"},
        )
        self.assertEqual(result.canonical_archetype, "media_streaming")
        self.assertEqual(result.archetype, "operating company")
        self.assertTrue(any("archetype_unsupported_reverted" in warning for warning in result.warnings))


class SerializationTests(unittest.TestCase):
    def test_company_classification_serializes_reconciliation_fields(self):
        result = baseline_classification({"industry": "Banks - Diversified", "sector": "Financial Services"})
        payload = result.to_dict()
        for key in (
            "archetype",
            "sector",
            "industry",
            "segment_hints",
            "source",
            "warnings",
            "confidence",
            "ambiguity",
            "primary_activity",
            "secondary_archetypes",
            "segment_classifications",
            "supporting_evidence",
            "conflicts",
            "canonical_archetype",
            "canonical_evidence",
        ):
            self.assertIn(key, payload)
        self.assertEqual(payload["archetype"], "operating company")
        self.assertEqual(payload["canonical_archetype"], "other")
        self.assertEqual(payload["ambiguity"]["status"], "insufficient_evidence")


if __name__ == "__main__":
    unittest.main()
