# pylint: disable=missing-class-docstring,missing-function-docstring,import-outside-toplevel,line-too-long,too-many-lines,too-many-public-methods,too-many-locals,too-many-statements,unused-variable,invalid-name
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument
"""Canonical event registry, deduplication, lifecycle, point-in-time, agenda, relevance, duration and reuse tests."""

from __future__ import annotations

import tempfile
import unittest

from invest.analysis.event_duration import SCENARIO_PATHS, assess_event_duration
from invest.analysis.event_intelligence import (
    EventIntelligenceService,
    assess_event_geopolitical_exposure,
    assess_event_relevance,
    build_research_agenda,
    company_context,
    verify_event,
)
from invest.analysis.event_pipeline import (
    event_cache_reuse_stage,
    event_duration_stage,
    event_verification_stage,
)
from invest.analysis.event_registry import (
    EVENT_CATEGORIES,
    EventRegistry,
    detect_substantive_change,
    event_timeline,
    freshness_action,
    normalise_claim,
    point_in_time_event,
)


def _item(**overrides):
    base = {
        "source_id": "sec_edgar",
        "title": "Acme Corp 8-K: announces semiconductor export compliance review",
        "summary": "Acme announced a review of export compliance for advanced chips sold to restricted destinations.",
        "text": "Acme announced a review of export compliance for advanced chips sold to restricted destinations.",
        "url": "https://www.sec.gov/Archives/edgar/data/1/0001/8-k.htm",
        "document_id": "0001-26-000001",
        "published_at": "2026-12-01T10:00:00Z",
        "discovered_at": "2026-12-01T10:05:00Z",
        "accessible": True,
        "publisher": "SEC EDGAR",
        "entities": ["ACME"],
        "jurisdiction": ["US"],
        "products": ["advanced chips"],
        "event_category": "export_control",
    }
    base.update(overrides)
    return base


class RegistryDeduplicationTests(unittest.TestCase):
    def test_exact_duplicate_and_syndication_not_corroboration(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            result = registry.ingest_claims(
                [
                    _item(),
                    _item(
                        source_id="finnhub",
                        title="Acme Corp 8-K: announces semiconductor export compliance review",
                        text="Acme announced a review of export compliance for advanced chips sold to restricted destinations.",
                        url="https://news.example/syndicated",
                        document_id=None,
                        accessible=False,
                        publisher="Wire",
                        discovery_only=True,
                    ),
                    _item(source_id="finnhub", url="https://news2.example/copy", document_id=None, accessible=False, publisher="Syndicate 2"),
                ],
                discovered_at="2026-12-02T00:00:00Z",
            )
            events = registry.list_events()
            self.assertEqual(len(events), 1)
            self.assertEqual(result["summary"]["syndicated_or_duplicate_claims_absorbed"] >= 1, True)
            event = events[0]
            relationships = [row["relationship"] for row in event["reporting_history"]]
            self.assertEqual(relationships[0], "created")
            self.assertIn("syndicated_reporting", relationships)
            self.assertEqual(event["independent_source_count"], 1)
            self.assertTrue(all(not row["independent_corroboration"] for row in event["reporting_history"] if row["relationship"] == "syndicated_reporting"))

    def test_independent_corroboration_requires_distinct_accessible_publisher(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            registry.ingest_claims([_item()], discovered_at="2026-12-02T00:00:00Z")
            registry.ingest_claims(
                [
                    _item(
                        source_id="federal_register",
                        url="https://www.federalregister.gov/d/2026-9999",
                        document_id="2026-9999",
                        publisher="US Federal Register",
                        title="Semiconductor export compliance review announced by Acme",
                        summary="Acme announced an export compliance review covering advanced chips restricted destinations.",
                        published_at="2026-12-03T10:00:00Z",
                    )
                ],
                discovered_at="2026-12-04T00:00:00Z",
            )
            event = registry.list_events()[0]
            self.assertEqual(event["independent_source_count"], 2)
            self.assertIn("independent_corroboration", [row["relationship"] for row in event["reporting_history"]])

    def test_distinct_company_events_are_not_merged_by_entity(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            registry.ingest_claims(
                [
                    _item(
                        title="Acme Corp announces acquisition of Beta",
                        summary="Acme agreed to acquire Beta Corp.",
                        products=["services"],
                        event_category="mergers_acquisitions",
                        url="https://www.sec.gov/a",
                        document_id="A1",
                    ),
                    _item(
                        title="Acme Corp chief executive resigns",
                        summary="Acme announced its chief executive will step down.",
                        products=["services"],
                        event_category="management_change",
                        url="https://www.sec.gov/b",
                        document_id="B1",
                    ),
                ],
                discovered_at="2026-12-02T00:00:00Z",
            )
            self.assertEqual(len(registry.list_events()), 2)

    def test_distinct_regulations_similar_wording_are_not_merged(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            registry.ingest_claims(
                [
                    _item(
                        title="US export controls on advanced chips",
                        summary="United States imposes export controls on advanced chips.",
                        url="https://www.federalregister.gov/us-rule",
                        document_id="US-1",
                        jurisdiction=["US"],
                        entities=["US"],
                        event_category="export_control",
                    ),
                    _item(
                        title="Netherlands export licensing rules for DUV equipment",
                        summary="Netherlands export licensing rules affect DUV equipment.",
                        url="https://eur-lex.europa.eu/nl-rule",
                        document_id="NL-1",
                        jurisdiction=["NL"],
                        entities=["NL"],
                        products=["DUV equipment"],
                        event_category="export_control",
                        source_id="eurlex",
                        publisher="EUR-Lex",
                    ),
                ],
                discovered_at="2026-12-02T00:00:00Z",
            )
            self.assertEqual(len(registry.list_events()), 2)

    def test_material_update_amendment_and_timeline_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            registry.ingest_claims(
                [_item(lifecycle_status="proposed", title="Proposed export compliance rule for advanced chips", summary="Proposed rule would take effect 2027-01-01")],
                discovered_at="2026-12-02T00:00:00Z",
            )
            amendment = _item(
                title="Final export rule for advanced chips effective 2027-02-01",
                summary="Final rule takes effect 2027-02-01 and amends the earlier proposal.",
                lifecycle_status="effective",
                url="https://www.federalregister.gov/final",
                document_id="FINAL-1",
                source_id="federal_register",
                publisher="US Federal Register",
                published_at="2026-12-10T10:00:00Z",
            )
            registry.ingest_claims([amendment], discovered_at="2026-12-11T00:00:00Z")
            event = registry.list_events()[0]
            self.assertEqual(len(event["versions"]), 2)
            self.assertGreaterEqual(len(event["claims"]), 2)
            self.assertEqual(event["lifecycle_status"], "effective")
            self.assertEqual(event["effective_date"], "2027-02-01")
            self.assertEqual(event["current_version"], f"{event['canonical_event_id']}:v2")
            timeline = event_timeline(event)
            self.assertEqual(len(timeline["timeline"]), 2)
            self.assertIn("initial_assessment", timeline["timeline"][0]["conclusions_requiring_update"])
            self.assertIn("newly_known", timeline["timeline"][1])
            self.assertIn(detect_substantive_change(event["versions"][0]["facts"], event["versions"][1]["facts"])["substantive_change"], {True})

    def test_correction_reversal_and_lifecycle_taxonomy(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            registry.ingest_claims(
                [_item(event_category="regulatory_change", title="Acme export review effective 2027-01-01", summary="Acme export review is effective 2027-01-01.", lifecycle_status="effective")],
                discovered_at="2026-12-02T00:00:00Z",
            )
            registry.ingest_claims(
                [
                    _item(
                        title="Correction: Acme export review reversed",
                        summary="Acme export review was rescinded after court ruling.",
                        text="Acme export review was rescinded after court ruling.",
                        event_category="regulatory_change",
                        lifecycle_status="reversed",
                        url="https://www.sec.gov/correction",
                        document_id="CORR-1",
                        published_at="2026-12-15T10:00:00Z",
                        discovered_at="2026-12-16T00:00:00Z",
                    )
                ],
                discovered_at="2026-12-16T00:00:00Z",
            )
            event = registry.list_events()[0]
            self.assertEqual(event["lifecycle_status"], "reversed")
            self.assertTrue(event["conflicting_evidence"])
            self.assertGreaterEqual(len(event["material_amendments"]), 1)

    def test_append_only_survives_reload(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            registry.ingest_claims([_item()], discovered_at="2026-12-02T00:00:00Z")
            event_id = registry.list_events()[0]["canonical_event_id"]
            reloaded = EventRegistry(tmp)
            event = reloaded.get(event_id)
            self.assertIsNotNone(event)
            self.assertEqual(event["versions"][0]["version"], 1)
            self.assertEqual(len(event["claims"]), 1)

    def test_point_in_time_reconstruction_prevents_later_interpretation_leakage(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            registry.ingest_claims(
                [_item(lifecycle_status="announced", title="Acme export compliance review announced", summary="Acme announced an export compliance review.")], discovered_at="2026-12-02T00:00:00Z"
            )
            registry.ingest_claims(
                [
                    _item(
                        lifecycle_status="effective",
                        title="Acme export compliance review now effective",
                        summary="Acme export compliance review took effect 2027-01-01.",
                        text="Acme export compliance review took effect 2027-01-01.",
                        url="https://www.federalregister.gov/effective",
                        document_id="EFF-1",
                        source_id="federal_register",
                        publisher="US Federal Register",
                        published_at="2026-12-20T10:00:00Z",
                        discovered_at="2026-12-21T00:00:00Z",
                    )
                ],
                discovered_at="2026-12-21T00:00:00Z",
            )
            event = registry.list_events()[0]
            past = point_in_time_event(event, as_of="2026-12-10T00:00:00Z")
            self.assertIsNotNone(past)
            self.assertEqual(past["lifecycle_status"], "announced")
            self.assertEqual(len(past["versions"]), 1)
            self.assertEqual(len(past["claims"]), 1)
            self.assertNotIn("effective", [claim.get("lifecycle_status") for claim in past["claims"]])
            future_before_known = point_in_time_event(event, as_of="2026-12-01T00:00:00Z")
            self.assertIsNone(future_before_known)

    def test_unknown_category_stays_representable(self):
        claim = normalise_claim(
            _item(
                event_category="novel_unlisted_event_type", title="Acme announces entirely novel condition", summary="Unprecedented development.", entities=["ACME"], jurisdiction=["US"], products=[]
            )
        )
        self.assertEqual(claim["event_category"], "novel_unlisted_event_type")  # open taxonomy preserves unfamiliar future categories
        inferred = normalise_claim(_item(event_category=None, title="Acme announces quarterly dividend", summary="Dividend update.", entities=["ACME"], jurisdiction=["US"]))
        self.assertIn(inferred["event_category"], EVENT_CATEGORIES)


class FreshnessAndReuseTests(unittest.TestCase):
    def test_freshness_action_reuses_cache_without_full_reanalysis(self):
        event = {"event_category": "regulatory_change", "updated_at": "2026-12-20T00:00:00Z", "lifecycle_status": "effective", "facts_fingerprint": "abc"}
        fresh = freshness_action(event, now="2026-12-20T06:00:00Z")
        stale = freshness_action(event, now="2026-12-30T06:00:00Z")
        self.assertEqual(fresh["action"], "reuse_cached")
        self.assertFalse(fresh["ai_reanalysis_required"])
        self.assertEqual(stale["action"], "refresh_source")
        self.assertFalse(stale["ai_reanalysis_required"])
        self.assertEqual(set(fresh["dimensions"]), {"source_refresh", "event_state", "economic_assessment", "dependency_estimation", "company_impact"})

    def test_historical_evidence_is_immutable(self):
        action = freshness_action({"event_category": "guidance_change", "updated_at": "2020-01-01T00:00:00Z"}, source_class="historical_event_evidence")
        self.assertEqual(action["action"], "reuse_immutable")
        self.assertFalse(action["ai_reanalysis_required"])

    def test_substantive_change_invalidates_only_affected_consumers(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            registry.ingest_claims(
                [_item(lifecycle_status="proposed", title="Proposed export compliance review for advanced chips", summary="Proposed rule would take effect 2027-01-01")],
                discovered_at="2026-12-02T00:00:00Z",
            )
            event_id = registry.list_events()[0]["canonical_event_id"]
            registry.register_consumer(company_id="ACME", event_id=event_id, assessment={"view": "exposed"}, dependencies=["lifecycle_status", "effective_date"])
            registry.register_consumer(company_id="UNRELATED", event_id=event_id, assessment={"view": "no product exposure"}, dependencies=["products"])
            registry.ingest_claims(
                [
                    _item(
                        title="Final export rule for advanced chips effective 2027-02-01",
                        summary="Final rule takes effect 2027-02-01.",
                        lifecycle_status="effective",
                        url="https://www.federalregister.gov/final",
                        document_id="FINAL-X",
                        source_id="federal_register",
                        publisher="US Federal Register",
                    )
                ],
                discovered_at="2026-12-11T00:00:00Z",
            )
            updated = registry.list_events()[0]
            change = detect_substantive_change({"lifecycle_status": "proposed", "effective_date": None, "products": ["advanced chips"]}, updated)
            invalidation = registry.selective_invalidation(event_id, changed_fields=change["downstream_invalidation_required"])
            invalidated_ids = [row["consumer_id"] for row in invalidation["invalidated_consumers"]]
            preserved_ids = [row["consumer_id"] for row in invalidation["preserved_consumers"]]
            self.assertIn(f"ACME:{event_id}", invalidated_ids)
            self.assertNotIn(f"UNRELATED:{event_id}", invalidated_ids)
            self.assertIn(f"UNRELATED:{event_id}", preserved_ids)
            self.assertTrue(invalidation["summary"]["preserved"] >= 1)

    def test_cross_company_reuse_with_different_consequences(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = EventIntelligenceService(tmp)
            service.ingest_source_items(
                [
                    _item(
                        title="US export controls on advanced chips affect advanced chip sales",
                        summary="United States export controls restrict advanced chips to restricted destinations effective 2027-01-01.",
                        products=["advanced chips"],
                        entities=["ACME"],
                        jurisdiction=["US"],
                        lifecycle_status="effective",
                    )
                ],
                discovered_at="2026-12-02T00:00:00Z",
            )
            event_id = service.registry.list_events()[0]["canonical_event_id"]
            company_a = {"company_id": "ACME", "name": "Acme Corp", "products": ["advanced chips"], "geography_sales": ["US"], "geography_production": ["US"]}
            company_b = {"company_id": "SAFE", "name": "Safe Corp", "products": ["consumer software"], "geography_sales": ["EU"], "geography_production": ["EU"]}
            demo = service.demo_cache_reuse(event_id, company_a, company_b, baseline_a={"revenue": 100.0}, baseline_b={"revenue": 100.0})
            self.assertTrue(demo["repeat_company_a_cache_hit"])
            self.assertTrue(demo["shared_event_reused_across_companies"])
            self.assertTrue(demo["different_company_specific_consequences"])
            self.assertEqual(service.registry.list_events()[0]["independent_source_count"], 1)

    def test_pipeline_stages_run_offline_from_frozen_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            registry.ingest_claims([_item()], discovered_at="2026-12-02T00:00:00Z")
            event = registry.list_events()[0]
            document = {
                "ticker": "ACME",
                "as_of": "2026-12-25",
                "profile": {"company_name": "Acme", "products": ["advanced chips"], "geography_revenue": [{"country": "US"}]},
                "event_bundle": {"as_of": "2026-12-25", "events": [event]},
            }
            verification = event_verification_stage(document)
            duration = event_duration_stage(document)
            reuse = event_cache_reuse_stage(document)
            self.assertIn(verification["outputs"]["verifications"][0]["verification_status"], {"verified_primary", "verified_primary_and_corroborated", "single_source"})
            self.assertEqual(len(duration["outputs"]["duration_assessments"]), 1)
            self.assertTrue(reuse["outputs"]["cross_company_reuse"]["repeat_company_a_cache_hit"])


class AgendaRelevanceVerificationTests(unittest.TestCase):
    def test_research_agenda_grounded_in_actual_company_evidence(self):
        document = {
            "ticker": "XYZ",
            "identity": {"company_id": "XYZ", "name": "Northwind Brewing", "tickers": ["XYZ"]},
            "profile": {
                "description": "Regional brewer",
                "segments": [{"name": "Craft beer"}],
                "products": ["craft beer", "barley malt"],
                "commodities": ["barley", "aluminium"],
                "geography_revenue": [{"country": "DE"}, {"country": "US"}],
                "countries_of_production": ["DE"],
                "unresolved_research_questions": ["barley contract coverage"],
            },
            "dependencies": {"dependencies": [{"type": "supplier", "factor_subject_label": "malt supplier"}]},
            "thesis": {"invalidation_conditions": ["gross margin below 30%"]},
            "peers": {"peer_metrics": {"PEER1": {}}},
        }
        context = company_context(document)
        agenda = build_research_agenda(context, depth="deep", max_questions=30)
        dimensions = {question["dimension"] for question in agenda["questions"]}
        self.assertIn("geography_sales", dimensions)
        self.assertIn("commodities_inputs", dimensions)
        self.assertIn("thesis_conditions", dimensions)
        self.assertTrue(all(question["grounded"] for question in agenda["questions"]))
        all_queries = " ".join(question["query"] for question in agenda["questions"])
        self.assertIn("barley", all_queries)
        self.assertNotIn("ASML", all_queries)  # no ticker-specific hardcoding
        quick = build_research_agenda(context, depth="quick", max_questions=30)
        self.assertTrue(all(question["priority"] == "high" for question in quick["questions"]))

    def test_ai_agenda_proposals_are_untrusted_hypotheses(self):
        context = {"company_id": "XYZ", "name": "Northwind", "segments": ["craft beer"], "products": ["craft beer"]}
        agenda = build_research_agenda(context, depth="standard", ai_proposals={"search_terms": ["unverified term"], "primary_sources": ["https://some-blog.example/post"]})
        self.assertTrue(any(proposal["origin"] == "ai_proposed" for proposal in agenda["ai_proposals"]))
        self.assertTrue(all(proposal["requires_identity_verification"] for proposal in agenda["ai_proposals"]))
        self.assertFalse(any("some-blog.example" in question["query"] for question in agenda["questions"]))

    def test_relevance_material_contextual_irrelevant(self):
        company = {
            "company_id": "ACME",
            "name": "Acme Corp",
            "segments": ["semiconductor equipment"],
            "products": ["lithography equipment"],
            "geography_sales": ["US", "CN"],
            "commodities": ["rare gases"],
        }
        material = assess_event_relevance(
            {
                "title": "Acme Corp faces export controls on lithography equipment",
                "summary": "US restrictions affect Acme's China sales.",
                "event_category": "export_control",
                "entities": ["ACME"],
                "jurisdictions": ["US"],
                "products": ["lithography equipment"],
            },
            company,
        )
        irrelevant = assess_event_relevance(
            {"title": "Regional bakery wins award", "summary": "A bakery won a local prize.", "event_category": "unclassified", "entities": [], "jurisdictions": ["FR"], "products": []}, company
        )
        context = assess_event_relevance(
            {
                "title": "Rare gases supply disruption",
                "summary": "Rare gases shortage hits chipmakers.",
                "event_category": "supply_disruption",
                "entities": [],
                "jurisdictions": ["CN"],
                "products": [],
            },
            company,
        )
        self.assertEqual(material["level"], "material")
        self.assertEqual(irrelevant["level"], "irrelevant")
        self.assertIn(context["level"], {"material", "contextual"})
        self.assertTrue(irrelevant["irrelevant_headline_cannot_create_exposure"])

    def test_verification_levels_preserve_discovery_only_and_conflicts(self):
        discovery = {"claims": [normalise_claim(_item(source_id="google_news_rss", accessible=False, discovery_only=True, title="Acme export review", summary="Reported review."))]}
        self.assertEqual(verify_event(discovery)["verification_status"], "discovery_only")
        primary = {"claims": [normalise_claim(_item())]}
        self.assertEqual(verify_event(primary)["verification_status"], "verified_primary")
        conflicting = {"claims": [normalise_claim(_item())], "independent_source_count": 1, "conflicting_evidence": [{"type": "correction"}]}
        self.assertEqual(verify_event(conflicting)["verification_status"], "conflicting_or_contested")

    def test_geopolitical_exposure_distinguishes_geography_from_legal_restriction(self):
        company = {"company_id": "ACME", "products": ["consumer software"], "geography_sales": ["US", "CN"], "geography_production": ["US"], "customers": []}
        event = {
            "raw_text": "US export controls",
            "title": "US export controls on advanced chips",
            "summary": "New restrictions affect advanced chips.",
            "jurisdictions": ["US"],
            "products": ["advanced chips"],
            "event_category": "export_control",
        }
        exposure = assess_event_geopolitical_exposure(event, company)
        self.assertEqual(exposure["applicability_status"], "geographic_exposure_without_direct_scope_match")
        self.assertFalse(exposure["distinctions"]["direct_legal_applicability"])
        unknown_scope = assess_event_geopolitical_exposure(
            {"title": "New US export controls", "summary": "Export controls announced.", "jurisdictions": ["US"], "event_category": "export_control"}, company
        )
        self.assertEqual(unknown_scope["applicability_status"], "unresolved_applicability")
        self.assertIsNone(unknown_scope["distinctions"]["direct_legal_applicability"])
        indirect = assess_event_geopolitical_exposure(
            {
                "title": "Export controls affect Acme customer",
                "summary": "Restrictions affect Acme customer.",
                "jurisdictions": ["US"],
                "products": ["advanced chips"],
                "event_category": "export_control",
            },
            {**company, "customers": ["Acme customer"]},
        )
        self.assertEqual(indirect["applicability_status"], "indirect_customer_exposure")


class EventDurationTests(unittest.TestCase):
    def test_duration_separates_formal_event_from_economic_impact_duration(self):
        event = {
            "canonical_event_id": "EVT_1",
            "event_category": "export_control",
            "lifecycle_status": "effective",
            "effective_date": "2026-06-01",
            "expiration_date": "2028-06-01",
            "announcement_date": "2026-01-01",
        }
        result = assess_event_duration(event, as_of="2026-12-01", economic_duration_inputs={"economic_impact_duration_months": 36, "inventory_absorption": "6 months"})
        self.assertEqual(result["dimensions"]["legal_expiration"], "2028-06-01")
        self.assertEqual(result["dimensions"]["formal_effective_duration"]["months"], 24.0)
        self.assertGreater(result["event_age_months"], 5)
        self.assertEqual(result["economic_duration"]["economic_impact_duration_months"], 36)
        self.assertEqual(result["probability_basis"]["type"], "unweighted_scenario_paths")
        self.assertFalse(result["probability_basis"]["calibrated_empirical_probability"])
        self.assertEqual(set(result["status_assessment"]["current_legal_and_factual_status"] for _ in [0]), {"effective"})
        self.assertIn("qualitative_likelihood", result["status_assessment"])
        self.assertTrue(result["falsifiers"])

    def test_comparable_durations_use_empirical_basis_not_invented_probability(self):
        event = {"canonical_event_id": "EVT_2", "event_category": "tariff", "lifecycle_status": "effective", "effective_date": "2026-01-01", "announcement_date": "2025-12-01"}
        empirical = assess_event_duration(event, as_of="2026-12-01", comparable_durations_months=[12, 18, 24, 36])
        self.assertEqual(empirical["probability_basis"]["type"], "empirical_duration_distribution_from_comparable_events")
        self.assertFalse(empirical["probability_basis"]["calibrated_empirical_probability"])
        self.assertIsNotNone(empirical["duration_model"].get("median_duration_months"))
        external = assess_event_duration(
            event,
            as_of="2026-12-01",
            external_probabilities=[
                {"scenario": "short", "resolution_month": 6, "weight": 0.5, "source": "external_survey"},
                {"scenario": "long", "resolution_month": 24, "weight": 0.5, "source": "external_survey"},
            ],
        )
        self.assertEqual(external["probability_basis"]["type"], "externally_sourced_probabilities")
        self.assertTrue(external["probability_basis"]["calibrated_empirical_probability"])
        analyst = assess_event_duration(event, as_of="2026-12-01", analyst_branches=[{"scenario": "base", "resolution_month": 12}])
        self.assertEqual(analyst["probability_basis"]["type"], "analyst_assumption_branches")
        self.assertFalse(analyst["probability_basis"]["calibrated_empirical_probability"])

    def test_ended_status_and_scenario_paths(self):
        ended = assess_event_duration({"event_id": "EVT_3", "event_category": "regulatory_change", "lifecycle_status": "reversed", "effective_date": "2025-01-01"}, as_of="2026-12-01")
        self.assertEqual(ended["status_assessment"]["qualitative_likelihood"], "ended")
        self.assertEqual(set(SCENARIO_PATHS), {"rapid_normalization", "temporary_disruption", "persistent_baseline", "partial_escalation", "severe_escalation", "structural_regime_change"})


if __name__ == "__main__":
    unittest.main()
