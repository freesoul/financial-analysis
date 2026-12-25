"""Regression tests for evidence-scoped business classification and sector resolution.

Defects addressed (Milestone 7.2G §D/H):
- Netflix and Adobe were both classified "subscription enterprise cloud software platform" and
  carried junk tags (aerospace_defense, banking, retail ...) because tags were extracted from the
  concatenated body of *all* evidence (risk factors, suppliers, comparators).
- A sector label that did not match a monitored sector silently fell back to the first sector in the
  list (Materials / XLB).
"""

from __future__ import annotations

import unittest

from invest.analysis.classification import (
    CANONICAL_BUSINESS_ARCHETYPES,
    business_descriptive_evidence,
    business_scopes_from_facts,
    canonical_business_archetype,
    classify_business,
    classify_company,
    revenue_model_text,
)
from invest.analysis.research import _canonical_sector_id, _conditions_summary


def _ev(kind, text, eid="EV1"):
    return {"kind": kind, "text": text, "evidence_id": eid}


NETFLX_EVIDENCE = [
    _ev(
        "filing_excerpt",
        "BUSINESS SEGMENTS We operate as one operating segment. Our revenues are primarily derived from monthly membership fees for services related to streaming content to our members.",
        "NFLX_BIZ",
    ),
    _ev(
        "filing_excerpt",
        "We have agreements with various cable, satellite and telecommunications operators and consumer electronics manufacturers to distribute our service.",
        "NFLX_DIST",
    ),
    _ev(
        "filing_excerpt",
        "Risk Factors: intense competition from other streaming services; we may be adversely affected by changes in defence and aerospace regulation, banking rules and retail conditions.",
        "NFLX_RISK",
    ),
]

ADBE_EVIDENCE = [
    _ev(
        "filing_excerpt",
        "OPERATIONS We license our products to end-user customers through app stores and our own website. Subscription revenue represented approximately ninety-seven percent of total revenue.",
        "ADBE_BIZ",
    ),
    _ev(
        "earnings_release_excerpt",
        "In FY27 we will invest behind our highest-priority AI and growth initiatives while targeting operating cash flow.",
        "ADBE_ER",
    ),
]


class ClassificationScopingTests(unittest.TestCase):
    """Classification must reflect the issuer's own revenue model, not contaminated evidence."""

    def test_risk_and_comparator_mentions_do_not_create_tags(self):
        result = classify_business(NETFLX_EVIDENCE)
        for junk in ("aerospace_defense", "banking", "retail", "financial_services"):
            self.assertNotIn(junk, result.tags, f"junk tag {junk} leaked into classification")
        self.assertIn("media", result.tags)
        self.assertIn("subscription", result.tags)
        self.assertEqual(result.source, "revenue_model_deterministic")
        self.assertTrue(result.scoping_enabled)

    def test_netflix_and_adobe_are_classified_differently(self):
        nflx = classify_business(NETFLX_EVIDENCE)
        adbe = classify_business(ADBE_EVIDENCE)
        self.assertNotEqual(nflx.classification, adbe.classification)
        self.assertIn("media", nflx.classification)
        # Adobe is subscription software, not media.
        self.assertNotIn("media", adbe.classification)
        self.assertIn("subscription", adbe.classification)
        self.assertEqual(nflx.canonical_archetype, "media_streaming")
        self.assertEqual(adbe.canonical_archetype, "software_saas")

    def test_generic_strategy_tags_do_not_drive_the_model(self):
        # "AI" appears in Adobe's strategy statement; it must not become the business model.
        adbe = classify_business(ADBE_EVIDENCE)
        self.assertNotIn("artificial intelligence", adbe.classification)
        self.assertNotIn("ai products", adbe.classification)

    def test_revenue_model_text_excludes_cost_and_table_fragments(self):
        ev = [
            _ev("filing_excerpt", "Cost of subscription revenue consists primarily of third-party hosting costs.", "C1"),
            _ev("filing_excerpt", "Our revenues are primarily derived from monthly membership fees for streaming.", "R1"),
            _ev("filing_excerpt", "Revenue $ 6,582 $ 5,791 $ 19,196 $ 16,915", "T1"),
        ]
        text = revenue_model_text(ev)
        self.assertIn("membership fees", text)
        self.assertNotIn("Cost of subscription revenue", text)

    def test_unfamiliar_business_not_forced_into_known_model(self):
        ev = [_ev("filing_excerpt", "We operate container terminals and provide port logistics services revenue from handling fees.")]
        result = classify_business(ev)
        # Must produce something but must not be forced into media or software.
        self.assertNotIn("media", result.tags)
        self.assertNotIn("software", result.tags)

    def test_business_descriptive_evidence_drops_non_business_kinds(self):
        ev = [
            _ev("shared_condition", "Macro condition europe.hicp_selected = 3.6", "M1"),
            _ev("sec_company_fact", "NFLX revenue = 49,734 USD million", "F1"),
            _ev("filing_excerpt", "Our revenues are derived from subscriptions to our platform.", "B1"),
        ]
        kept = business_descriptive_evidence(ev)
        ids = {r["evidence_id"] for r in kept}
        self.assertIn("B1", ids)
        self.assertNotIn("M1", ids)
        self.assertNotIn("F1", ids)


class SectorResolutionTests(unittest.TestCase):
    """Sector labels must resolve to a monitored sector or stay explicitly unresolved."""

    def _report(self, sectors):
        return {"sector_conditions": {"sectors": sectors}, "regional_conditions": {}, "event_duration": {}, "structured_inputs": {}}

    def test_unknown_sector_does_not_become_materials(self):
        sectors = [
            {"sector_id": "materials", "name": "Materials"},
            {"sector_id": "information_technology", "name": "Information Technology"},
        ]
        summary = _conditions_summary(self._report(sectors), {"sector": "Quantum Basket", "country": "United States"})
        self.assertIsNone(summary["sector"])
        self.assertEqual(summary["sector_resolution"], "unresolved_no_sector_match")

    def test_technology_label_matches_information_technology(self):
        sectors = [
            {"sector_id": "materials", "name": "Materials"},
            {"sector_id": "information_technology", "name": "Information Technology"},
        ]
        summary = _conditions_summary(self._report(sectors), {"sector": "Technology", "country": "United States"})
        self.assertIsNotNone(summary["sector"])
        self.assertEqual(summary["sector"]["sector_id"], "information_technology")

    def test_communication_services_resolves(self):
        sectors = [
            {"sector_id": "materials", "name": "Materials"},
            {"sector_id": "communication_services", "name": "Communication Services"},
        ]
        summary = _conditions_summary(self._report(sectors), {"sector": "Communication Services", "country": "United States"})
        self.assertEqual(summary["sector"]["sector_id"], "communication_services")

    def test_canonical_sector_id_synonyms(self):
        self.assertEqual(_canonical_sector_id("Services-Prepackaged Software"), "information_technology")
        self.assertEqual(_canonical_sector_id("Services-Video Tape Rental"), None)  # not silently materials
        self.assertEqual(_canonical_sector_id("Banks"), "financials")
        self.assertEqual(_canonical_sector_id(""), None)


if __name__ == "__main__":
    unittest.main()


class BoilerplateFilterTests(unittest.TestCase):
    """Cover pages, addresses and tables must not be classified as news (7.2G #17)."""

    def test_addresses_and_cover_pages_are_boilerplate(self):
        from invest.analysis.classification import is_boilerplate_or_cover

        for text in (
            "100 Winchester Circle, Los Gatos, CA 95032",
            "(408) 540-3700",
            "UNITED STATES SECURITIES AND EXCHANGE COMMISSION Washington, D.C. 20549",
            "Indicate by check mark whether the registrant files annual reports",
            "This Quarterly Report on Form 10-Q for the quarterly period ended August 28, 2026",
        ):
            self.assertTrue(is_boilerplate_or_cover(text), text)

    def test_real_developments_are_not_boilerplate(self):
        from invest.analysis.classification import is_boilerplate_or_cover

        for text in (
            "We reported record Q4 revenue of $5.9 billion and raised full-year guidance.",
            "Our updated 2026 margin guidance includes ~30 basis points negative impact due to headcount reductions.",
        ):
            self.assertFalse(is_boilerplate_or_cover(text), text)


# ==== Open-vocabulary / archetype classification tests (§3) ====
class _FakeClient:
    def __init__(self, payload):
        self.payload = payload
        self.roles = []

    def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
        self.roles.append(role)
        return self.payload


EVIDENCE = [
    {"evidence_id": "E1", "text": "The company operates payment networks and merchant acquiring."},
    {"evidence_id": "E2", "text": "Revenue is earned from transaction processing fees and value-added services."},
]


class ClassificationTests(unittest.TestCase):
    def test_offline_baseline_is_labelled_and_metadata_only_is_unresolved(self):
        result = classify_company(None, [], {"industry": "Oil & Gas Integrated", "sector": "Energy"})
        self.assertEqual(result.archetype, "operating company")
        self.assertEqual(result.ambiguity["status"], "insufficient_evidence")
        self.assertEqual(result.source, "offline_heuristic")

    def test_offline_provider_metadata_cannot_override_primary_activity(self):
        # Provider industry says oil & gas, but the issuer's own revenue mechanism is payments.
        result = classify_company(None, EVIDENCE, {"industry": "Oil & Gas Integrated", "sector": "Energy"})
        self.assertEqual(result.archetype, "operating company")

    def test_offline_baseline_without_evidence(self):
        result = classify_company(object(), [], {"industry": "Banks - Diversified", "sector": "Financial Services"})
        self.assertEqual(result.archetype, "operating company")
        self.assertEqual(result.ambiguity["status"], "insufficient_evidence")
        self.assertEqual(result.source, "offline_heuristic")

    def test_open_vocabulary_unfamiliar_business_is_not_forced(self):
        payload = {
            "archetype": "payments network",
            "archetype_evidence_ids": ["E1"],
            "sector": "Financial services infrastructure",
            "industry": "Card networks",
            "descriptive": {"business_model": "two-sided network", "revenue_mechanism": "interchange + fees"},
            "canonical_concepts": ["credit", "consumer_demand"],
            "template_candidates": [{"template_id": "consolidated_fcff_dcf", "rationale": "mature cash generator", "evidence_ids": ["E1"]}],
            "claims": [{"statement": "payment network", "evidence_ids": ["E1"], "category": "fact"}],
        }
        result = classify_company(_FakeClient(payload), EVIDENCE, {"sector": "Financials", "industry": "Credit Services"}, available_templates=["consolidated_fcff_dcf"])
        self.assertEqual(result.archetype, "payments network")
        self.assertEqual(result.source, "ai")
        self.assertIn("credit", result.canonical_concepts)
        self.assertEqual(result.template_candidates[0]["template_id"], "consolidated_fcff_dcf")

    def test_uncited_controlled_identifier_falls_back_to_baseline_archetype(self):
        payload = {"archetype": "bank", "sector": "Financials", "descriptive": {}, "canonical_concepts": ["credit"]}
        # No claims at all -> validate_citations does not raise; but let's simulate an invented id.
        payload["claims"] = [{"statement": "x", "evidence_ids": ["NOT_PRESENT"], "category": "fact"}]
        result = classify_company(_FakeClient(payload), EVIDENCE, {"industry": "Software", "sector": "Technology"})
        # Invented citation -> rejected grounding -> baseline archetype kept.
        self.assertEqual(result.archetype, "operating company")
        self.assertEqual(result.source, "ai_ungrounded")

    def test_unknown_template_candidate_is_rejected(self):
        payload = {
            "archetype": "operating company",
            "sector": "Technology",
            "template_candidates": [{"template_id": "invented_template_xyz", "rationale": "n/a", "evidence_ids": ["E1"]}],
            "claims": [{"statement": "software", "evidence_ids": ["E1"], "category": "fact"}],
        }
        result = classify_company(_FakeClient(payload), EVIDENCE, {"sector": "Technology"}, available_templates=["consolidated_fcff_dcf"])
        self.assertEqual(result.template_candidates, [])
        self.assertTrue(any("not_in_registry" in w for w in result.warnings))

    def test_new_concept_is_preserved_not_aliased(self):
        payload = {
            "archetype": "logistics platform",
            "archetype_evidence_ids": ["E1"],
            "sector": "Industrials",
            "canonical_concepts": ["supply_chain", "custom_last_mile_network"],
            "claims": [{"statement": "logistics", "evidence_ids": ["E1"], "category": "fact"}],
        }
        result = classify_company(_FakeClient(payload), EVIDENCE, {"sector": "Industrials"})
        self.assertIn("supply_chain", result.canonical_concepts)
        self.assertIn("custom_last_mile_network", result.new_concepts)
        self.assertNotIn("custom_last_mile_network", result.canonical_concepts)

    def test_uncited_archetype_reverts_to_baseline(self):
        # AI claims a bank but provides no archetype evidence -> revert to baseline.
        payload = {"archetype": "bank", "sector": "Technology", "claims": [{"statement": "s", "evidence_ids": ["E1"], "category": "fact"}]}
        result = classify_company(_FakeClient(payload), EVIDENCE, {"industry": "Software", "sector": "Technology"})
        self.assertEqual(result.archetype, "operating company")
        self.assertTrue(any("archetype_uncited_reverted" in w for w in result.warnings))

    def test_business_scopes_only_from_sourced_facts(self):
        # No facts -> no scopes (rules stay UNKNOWN), narrative text never used.
        self.assertEqual(business_scopes_from_facts("equity REIT", {}), {})
        scopes = business_scopes_from_facts("equity REIT", {"affo_per_share": 1.75})
        self.assertEqual(scopes["reit_affo"]["affo_ps"], 1.75)
        bank = business_scopes_from_facts("bank", {"cet1_ratio": 0.12})
        self.assertEqual(bank["bank_capital"]["cet1_ratio"], 0.12)


class CanonicalArchetypeTests(unittest.TestCase):
    """Milestone 7.2G.1 item 2: one canonical, depth-stable business archetype."""

    def test_streaming_subscription_rejects_ai_consumer_goods_override(self):
        evidence = [
            _ev(
                "filing_excerpt",
                "BUSINESS SEGMENTS Our revenues are primarily derived from monthly membership fees for services related to streaming content to our members.",
                "NFLX_BIZ",
            )
        ]
        ai_payload = {"claims": [{"statement": "The company is a consumer goods business.", "evidence_ids": ["NFLX_BIZ"]}]}
        without_ai = classify_business(evidence)
        with_ai = classify_business(evidence, ai_business_payload=ai_payload)
        self.assertEqual(without_ai.canonical_archetype, "media_streaming")
        self.assertEqual(with_ai.canonical_archetype, "media_streaming")
        self.assertIn("media", with_ai.classification)
        self.assertNotIn("consumer goods", with_ai.classification)
        self.assertNotIn("consumer_goods", with_ai.tags)
        conflicts = with_ai.canonical_evidence["conflicts"]
        self.assertTrue(any(c["source"] == "ai_payload" and c["rejected_archetype"] == "consumer_staples" for c in conflicts))
        self.assertEqual(without_ai.canonical_evidence["conflicts"], [])

    def test_subscription_software_is_software_saas(self):
        result = canonical_business_archetype(
            tags={"software", "subscription"},
            revenue_model_text="Software subscription licenses generate annual recurring revenue (ARR).",
            industry="Software - Application",
        )
        self.assertEqual(result["archetype"], "software_saas")

    def test_equipment_sold_to_commodity_producers_is_industrial_equipment(self):
        result = canonical_business_archetype(
            tags={"manufacturing", "oil_gas"},
            revenue_model_text="We manufacture and sell machinery and equipment to oil and gas companies and mining customers.",
            industry="Farm & Heavy Construction Machinery",
        )
        self.assertEqual(result["archetype"], "industrial_equipment")
        self.assertNotEqual(result["archetype"], "commodity_producer")

    def test_manufacturer_with_strong_commodity_exposure_is_industrial(self):
        result = canonical_business_archetype(
            tags={"manufacturing", "oil_gas"},
            revenue_model_text="We manufacture aerospace systems and building equipment, including refining and natural gas processing technology.",
            provider_description="Our revenues are derived from the sale of crude oil and natural gas produced from our properties.",
            segments=[
                {"name": "Aerospace", "revenue": 40, "description": "manufactures aircraft engines and systems"},
                {"name": "Building technology", "revenue": 30, "description": "manufactures industrial equipment"},
                {"name": "Energy", "revenue": 30, "description": "sale of crude oil and natural gas produced from our properties"},
            ],
        )
        self.assertEqual(result["archetype"], "industrial_equipment")
        self.assertIn("commodity_producer", result["secondary_archetypes"])
        self.assertTrue(any(c["source"] == "manufacturing_commodity_exposure" for c in result["conflicts"]))

    def test_dominant_commodity_segment_overrides_manufacturing(self):
        result = canonical_business_archetype(
            tags=set(),
            revenue_model_text="We manufacture industrial equipment and software.",
            segments=[
                {"name": "Production", "revenue": 80, "description": "sale of crude oil and natural gas produced from our properties"},
                {"name": "Equipment", "revenue": 20, "description": "manufactures industrial equipment"},
            ],
        )
        self.assertEqual(result["archetype"], "commodity_producer")
        self.assertNotIn("industrial_equipment", result["secondary_archetypes"])

    def test_pure_producers_and_pure_equipment_manufacturer(self):
        for text, expected in (
            ("Our revenues are derived from the sale of crude oil and natural gas produced from our properties.", "commodity_producer"),
            ("We produce and sell crude oil and natural gas from our properties.", "commodity_producer"),
            ("We manufacture and sell industrial machinery and equipment.", "industrial_equipment"),
        ):
            with self.subTest(text=text):
                self.assertEqual(canonical_business_archetype(tags=set(), revenue_model_text=text)["archetype"], expected)

    def test_pharmaceutical_bank_and_commodity_cases(self):
        cases = (
            ({"tags": {"pharmaceuticals"}, "revenue_model_text": "We develop drug products and a clinical pipeline of candidates."}, "pharmaceuticals"),
            ({"tags": {"banking"}, "revenue_model_text": "We accept deposits and earn net interest income on loans."}, "bank"),
            ({"tags": {"oil_gas"}, "revenue_model_text": "Revenues are derived from the sale of crude oil and natural gas produced from our properties."}, "commodity_producer"),
        )
        for kwargs, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(canonical_business_archetype(**kwargs)["archetype"], expected)

    def test_restaurant_chain_is_consumer_services_restaurant(self):
        result = canonical_business_archetype(
            tags={"hospitality", "food_beverage"},
            revenue_model_text="We franchise and operate restaurants and earn sales from company-operated restaurants.",
            industry="Restaurants",
        )
        self.assertEqual(result["archetype"], "consumer_services_restaurant")

    def test_multi_segment_records_dominant_and_material_secondary(self):
        result = canonical_business_archetype(
            tags=set(),
            segments=[
                {"name": "Streaming", "revenue": 700.0, "revenue_share": 0.7},
                {"name": "Software", "revenue": 300.0, "revenue_share": 0.3},
            ],
        )
        self.assertEqual(result["archetype"], "media_streaming")
        self.assertEqual(result["secondary_archetypes"], ["software_saas"])

    def test_identical_evidence_is_depth_and_ai_payload_invariant(self):
        kwargs = {
            "tags": {"media", "subscription"},
            "revenue_model_text": "Monthly membership fees for streaming content.",
            "industry": "Entertainment",
        }
        baseline = canonical_business_archetype(**kwargs)
        incompatible = canonical_business_archetype(
            **kwargs,
            ai_payload={"claims": [{"statement": "The company is a consumer goods business.", "evidence_ids": ["E"]}]},
        )
        repeated = canonical_business_archetype(**kwargs)
        self.assertEqual({baseline["archetype"], incompatible["archetype"], repeated["archetype"]}, {"media_streaming"})

    def test_ai_cannot_fabricate_an_archetype_without_deterministic_support(self):
        result = canonical_business_archetype(
            tags=set(),
            ai_payload={"claims": [{"statement": "The company is a software business.", "evidence_ids": ["E"]}]},
        )
        self.assertEqual(result["archetype"], "other")

    def test_compatible_ai_confirmation_is_recorded_without_conflict(self):
        kwargs = {"tags": {"software", "subscription"}, "revenue_model_text": "Subscription software licenses and annual recurring revenue."}
        baseline = canonical_business_archetype(**kwargs)
        confirmed = canonical_business_archetype(
            **kwargs,
            ai_payload={"claims": [{"statement": "The company is a software business.", "evidence_ids": ["E"]}]},
        )
        self.assertEqual(confirmed["archetype"], "software_saas")
        self.assertEqual(confirmed["conflicts"], [])
        self.assertGreater(confirmed["confidence"], baseline["confidence"])

    def test_canonical_taxonomy_is_closed(self):
        result = canonical_business_archetype(tags=set())
        self.assertIn(result["archetype"], CANONICAL_BUSINESS_ARCHETYPES)


if __name__ == "__main__":
    unittest.main()
