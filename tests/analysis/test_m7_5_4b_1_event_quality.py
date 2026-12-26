"""Regression tests for Milestone 7.5.4B.1 event-intelligence quality corrections.

Covers event ontology/substantiveness, substantive primary acquisition, recovered business context,
explicit financial materiality, bounded AI validation, duration evidence hierarchy, dependency
activation, authoritative valuation-engine recomputation, double-counting and beneficiaries.
"""
# pylint: disable=missing-class-docstring,missing-function-docstring,line-too-long,too-many-public-methods,protected-access

from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from invest.analysis.event_ai_research import (
    build_analyst_prompt,
    build_scout_prompt,
    run_event_ai_investigation,
    validate_evidence_payload,
    validate_research_queries,
)
from invest.analysis.event_duration import assess_event_duration
from invest.analysis.event_financial_integration import activate_company_dependencies, revalue_event_scenario_via_engine
from invest.analysis.event_intelligence import (
    _company_context_from_document,
    assess_event_geopolitical_exposure,
    assess_event_relevance,
    verify_event,
)
from invest.analysis.event_pipeline import _items_from_document, summarize_company_event_intelligence
from invest.analysis.event_registry import classify_event_category, normalise_claim
from invest.analysis.event_sources import acquire_federal_register_documents, acquire_sec_filing_substance, classify_claim
from invest.analysis.event_transmission import (
    assess_beneficiary_candidates,
    build_economic_relationship,
    transmit_event_to_financials,
)
from invest.analysis.event_understanding import (
    assess_financial_materiality,
    assess_substantive_evidence,
    classify_event_kind,
    company_name_matches_text,
    compose_substantive_excerpt,
)
from invest.valuation.forecasting import build_fcff_forecast
from invest.valuation.general import consolidated_fcff_dcf
from invest.valuation.methods import normalized_terminal_fcff

ROOT = Path(__file__).resolve().parents[2]

COVER_PAGE = """
UNITED STATES SECURITIES AND EXCHANGE COMMISSION
Washington, D.C. 20549
FORM 6-K
REPORT OF FOREIGN PRIVATE ISSUER PURSUANT TO RULE 13a-16 OR 15d-16 UNDER THE SECURITIES EXCHANGE ACT OF 1934
For the month of December 2026
Commission File Number: 001-33492
ASML HOLDING NV
(Translation of registrant's name into English)
De Zaale 1, 5502 BH Veldhoven, The Netherlands
Indicate by check mark whether the registrant files annual reports under cover of Form 20-F or Form 40-F.
Indicate by check mark whether the registrant by furnishing the information contained in this Form is also thereby furnishing the information to the Commission pursuant to Rule 12g3-2(b).
SIGNATURES
Pursuant to the requirements of the Securities Exchange Act of 1934, the registrant has duly caused this report to be signed on its behalf by the undersigned.
By: /s/ Secretary
"""

EARNINGS_EXHIBIT = """
FOR IMMEDIATE RELEASE
Adobe reports fourth quarter and fiscal year 2026 financial results
SAN JOSE, Calif. — December 10, 2026 — Adobe today reported revenue of $6.25 billion for the fourth quarter, an increase of 11 percent year over year.
Digital Media revenue was $4.60 billion and Digital Experience revenue was $1.55 billion.
GAAP net income was $1.4 billion and diluted earnings per share was $3.10.
The company issued guidance for fiscal 2027 with total revenue of $26.0 billion to $26.4 billion.
Management said subscription revenue growth reflects AI monetization and enterprise demand.
"""


def _item(**overrides):
    base = {
        "source_id": "sec_edgar",
        "title": "Acme Corp 8-K: announces semiconductor export compliance review",
        "summary": "Acme announced a review of export compliance for advanced chips sold to restricted destinations.",
        "text": "Acme announced a review of export compliance for advanced chips sold to restricted destinations.",
        "url": "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/acme-8k.htm",
        "document_id": "0000000001-26-000001",
        "published_at": "2026-12-01T10:00:00Z",
        "discovered_at": "2026-12-02T00:00:00Z",
        "accessible": True,
        "publisher": "SEC EDGAR",
        "entities": ["ACME"],
        "jurisdiction": ["US"],
    }
    base.update(overrides)
    return base


class _FakeHttp:
    def __init__(self, responses: dict, calls: list | None = None):
        self.responses = responses
        self.calls = calls if calls is not None else []

    def get(self, url, **_kwargs):
        self.calls.append(url)
        body, status = self.responses.get(url, (None, 404))

        class _Response:
            def __init__(self):
                self.status = status
                self.body = body.encode("utf-8") if isinstance(body, str) else (body or b"")

            def json(self):
                return json.loads(self.body)

            def text(self):
                return self.body.decode("utf-8")

        return _Response()


class EventOntologyAndSubstantivenessTests(unittest.TestCase):
    def test_sec_cover_page_is_publication_not_material_regulatory_change(self):
        claim = normalise_claim(
            _item(
                title="ASML HOLDING NV 6-K filed 2026-12-10 — primary document excerpt",
                summary="Form 6-K filing with items n/a",
                text=COVER_PAGE,
                event_category="regulatory_change",
                lifecycle_status="effective",
                entities=["ASML"],
            ),
            as_of="2026-12-25",
        )
        self.assertEqual(claim["event_kind"], "document_publication")
        self.assertEqual(claim["event_category"], "document_publication")
        self.assertNotEqual(claim["lifecycle_status"], "effective")
        self.assertTrue(claim["substance"]["boilerplate_detected"])
        self.assertFalse(claim["supports_event_claim"])
        verification = verify_event({"canonical_event_id": "E1", "claims": [claim]})
        self.assertNotEqual(verification["verification_status"], "verified_primary")
        self.assertEqual(verification["verification_status"], "header_only_or_boilerplate_only")
        self.assertFalse(verification["supports_material_event_claim"])
        # The filing publication itself is not a material regulatory event.
        event = {"canonical_event_id": "E1", "event_category": claim["event_category"], "event_kind": "document_publication", "title": claim["title"], "summary": claim["summary"], "claims": [claim]}
        context = {"company_id": "ASML", "name": "ASML Holding", "products": ["EUV lithography"], "geography_sales": ["US", "CN"], "segments": ["Semiconductors"]}
        relevance = assess_event_relevance(event, context)
        self.assertNotEqual(relevance["level"], "material")
        self.assertEqual(relevance["materiality_assessment"]["classification"], "background_or_commentary")

    def test_filing_boilerplate_keywords_do_not_classify_regulatory_or_lifecycle(self):
        title = "ASML HOLDING NV 6-K filed 2026-12-10"
        self.assertEqual(classify_event_category(title=title, text=COVER_PAGE), "unclassified")

    def test_commodity_observation_is_not_supply_demand_event(self):
        claim = normalise_claim(
            {
                "source_id": "fred",
                "title": "Brent crude oil (DCOILBRENTEU) observed value 2026-12-22",
                "summary": "Statistical observation for FRED series DCOILBRENTEU: value 93.05.",
                "text": "FRED series DCOILBRENTEU observation 2026-12-22: 93.05 USD per barrel.",
                "url": "https://fred.stlouisfed.org/series/DCOILBRENTEU",
                "document_id": "fred:DCOILBRENTEU:2026-12-22",
                "published_at": "2026-12-22T00:00:00Z",
                "accessible": True,
                "metadata": {"series_id": "DCOILBRENTEU", "observation_value": 93.05},
                "event_category": "commodity_supply_or_demand_change",
                "lifecycle_status": "effective",
            },
            as_of="2026-12-25",
        )
        self.assertEqual(claim["event_kind"], "commodity_price_movement")
        self.assertEqual(claim["event_category"], "commodity_price_movement")
        self.assertNotEqual(claim["lifecycle_status"], "effective")
        duration = assess_event_duration({**claim, "event_date": "2026-12-22"}, as_of="2026-12-25")
        self.assertFalse(duration["duration_available"])
        self.assertIsNone(duration["duration_model"])
        self.assertEqual(duration["probability_basis"]["type"], "not_applicable_for_market_observation")
        self.assertFalse(duration["probability_basis"]["generic_category_default_used"])

    def test_analyst_commentary_and_politician_trade_are_not_material_events(self):
        commentary = normalise_claim(
            _item(
                source_id="google_news_rss",
                title="Adobe vs Salesforce: which software stock holds up better in an AI slowdown?",
                summary="Both trade at different multiples; the analyst preference depends on margin execution.",
                text="Both trade at different multiples; the analyst preference depends on margin execution.",
                accessible=True,
                discovery_only=False,
                publisher="Market Commentary",
                event_category="earnings_revision",
            ),
            as_of="2026-12-25",
        )
        self.assertEqual(commentary["event_kind"], "market_commentary")
        self.assertEqual(commentary["event_category"], "market_commentary")
        trade = normalise_claim(
            _item(
                source_id="google_news_rss",
                title="Rep. Jane Doe trims Adobe position and sells shares disclosed in filing",
                summary="The lawmaker sold stock in a personal account.",
                text="The lawmaker sold stock in a personal account.",
                accessible=True,
                discovery_only=False,
                publisher="Trade Tracker",
                event_category="management_change",
            ),
            as_of="2026-12-25",
        )
        self.assertEqual(trade["event_kind"], "unverified_claim")
        self.assertEqual(trade["event_category"], "unverified_claim")
        context = {"company_id": "ADBE", "name": "Adobe Inc", "products": ["Creative Cloud"], "geography_sales": ["US"], "segments": ["Digital Media"]}
        for claim in (commentary, trade):
            event = {"canonical_event_id": "E", "event_category": claim["event_category"], "event_kind": claim["event_kind"], "title": claim["title"], "summary": claim["summary"], "claims": [claim]}
            relevance = assess_event_relevance(event, context)
            self.assertNotEqual(relevance["level"], "material")
            self.assertNotIn(relevance["materiality_assessment"]["classification"], {"verified_material_event", "potential_important_lead"})
            duration = assess_event_duration(event, as_of="2026-12-25")
            self.assertFalse(duration["duration_available"])
            self.assertIn(duration["probability_basis"]["type"], {"not_applicable_for_non_event", "not_applicable_for_market_observation"})

    def test_regulatory_proposal_enacted_effective_and_open_ended_are_distinguished(self):
        company = {"company_id": "ACME", "name": "Acme", "products": ["advanced chips"], "geography_sales": ["CN", "US"], "segments": ["Semiconductors"], "commodities": []}
        proposal = normalise_claim(
            _item(
                source_id="federal_register",
                title="BIS proposes export compliance rule for advanced chips",
                summary="Notice of proposed rulemaking seeks public comment on licensing requirements.",
                text="The Bureau proposes licensing requirements for exports of advanced chips; the public comment period is open.",
                metadata={"document_number": "2026-99999", "type": "Proposed Rule", "lifecycle_stage": "proposed", "effective_on": "2027-06-01"},
                event_category=None,
                lifecycle_status=None,
            ),
            as_of="2026-12-25",
        )
        self.assertEqual(proposal["event_kind"], "regulatory_proposal")
        self.assertEqual(proposal["lifecycle_status"], "proposed")
        enacted = normalise_claim(
            _item(
                source_id="federal_register",
                title="BIS issues final export control rule for advanced chips",
                summary="The final rule imposes licensing requirements on exports of advanced chips effective 2027-03-01.",
                text=(
                    "FINAL RULE. The Bureau adopts a final rule imposing licensing requirements for exports of advanced chips. The rule takes effect on 2027-03-01 and applies to listed destinations."
                ),
                metadata={"document_number": "2026-99998", "type": "Rule", "lifecycle_stage": "enacted", "effective_on": "2027-03-01"},
                event_category=None,
                lifecycle_status=None,
            ),
            as_of="2026-12-25",
        )
        self.assertEqual(enacted["event_kind"], "enacted_regulation")
        effective = normalise_claim(
            _item(
                source_id="federal_register",
                title="Final export control rule for advanced chips effective December 2026",
                summary="Final rule imposes licensing requirements on exports of advanced chips effective 2026-12-01.",
                text="FINAL RULE. The Bureau adopts a final rule imposing licensing requirements for exports of advanced chips. The rule is effective on 2026-12-01.",
                metadata={"document_number": "2026-99997", "type": "Rule", "lifecycle_stage": "enacted", "effective_on": "2026-12-01"},
                event_category=None,
                lifecycle_status=None,
            ),
            as_of="2026-12-25",
        )
        self.assertEqual(effective["event_kind"], "effective_restriction")
        proposal_event = {
            "canonical_event_id": "P",
            "event_category": proposal["event_category"],
            "event_kind": proposal["event_kind"],
            "title": proposal["title"],
            "summary": proposal["summary"],
            "claims": [proposal],
            "products": ["advanced chips"],
            "jurisdictions": ["US"],
            "entities": ["ACME"],
        }
        relevance = assess_event_relevance(proposal_event, company)
        self.assertNotEqual(relevance["level"], "material")
        self.assertEqual(relevance["materiality_assessment"]["classification"], "potential_important_lead")
        effective_event = {
            "canonical_event_id": "E",
            "event_category": effective["event_category"],
            "event_kind": effective["event_kind"],
            "title": effective["title"],
            "summary": effective["summary"],
            "claims": [effective],
            "products": ["advanced chips"],
            "jurisdictions": ["US"],
            "entities": ["ACME"],
        }
        self.assertEqual(assess_event_relevance(effective_event, company)["level"], "material")
        open_ended = assess_event_duration(effective_event, as_of="2026-12-25")
        self.assertTrue(open_ended["dimensions"]["formal_effective_duration"]["open_ended"])
        self.assertFalse(open_ended["duration_available"])
        self.assertIsNone(open_ended["duration_model"])
        self.assertEqual(open_ended["probability_basis"]["type"], "open_ended_or_no_explicit_expiration")

    def test_historical_reference_is_commentary_not_new_event(self):
        claim = normalise_claim(
            _item(
                title="Delta 2021 fuel crisis: one year later, what happened when oil spiked",
                summary="A look back at how fuel prices hit airline costs last year.",
                text="A look back at how fuel prices hit airline costs last year.",
                accessible=True,
                source_id="google_news_rss",
                event_category="supply_disruption",
            ),
            as_of="2026-12-25",
        )
        self.assertEqual(claim["event_kind"], "market_commentary")

    def test_substantive_evidence_excerpt_and_claim_specific_verification(self):
        excerpt = compose_substantive_excerpt(COVER_PAGE + "\n" + EARNINGS_EXHIBIT)
        self.assertTrue(excerpt["substantive"])
        self.assertIn("revenue of $6.25 billion", excerpt["excerpt"])
        self.assertNotIn("UNITED STATES SECURITIES AND EXCHANGE COMMISSION", excerpt["excerpt"])
        substantive = assess_substantive_evidence(
            _item(
                title="Adobe reports fourth quarter fiscal 2026 financial results",
                summary="Adobe reported revenue of $6.25 billion and issued fiscal 2027 guidance.",
                text=EARNINGS_EXHIBIT,
            )
        )
        self.assertTrue(substantive["substantive"])
        self.assertTrue(substantive["supports_event_claim"])
        self.assertEqual(
            classify_event_kind(
                _item(title="Adobe reports fourth quarter fiscal 2026 financial results", summary="Adobe reported revenue of $6.25 billion and issued fiscal 2027 guidance.", text=EARNINGS_EXHIBIT),
                substance=substantive,
            ),
            "reported_financial_result",
        )
        header_only = assess_substantive_evidence(_item(title="ASML HOLDING NV 6-K filed 2026-12-10", summary="Form 6-K filing with items n/a", text=COVER_PAGE))
        self.assertFalse(header_only["substantive"])
        self.assertEqual(header_only["evidence_status_class"], "header_or_boilerplate_only")


class SubstantiveAcquisitionTests(unittest.TestCase):
    def test_sec_filing_index_prefers_substantive_exhibit_over_cover_page(self):
        base = "https://www.sec.gov/Archives/edgar/data/796343/000079634326000001"
        index = {"directory": {"item": [{"name": "adbe-8k.htm"}, {"name": "ex991.htm"}, {"name": "adbe-8k_htm.xml"}]}}
        calls: list[str] = []
        http = _FakeHttp(
            {
                f"{base}/index.json": (json.dumps(index), 200),
                f"{base}/ex991.htm": (f"<html><body><h1>FOR IMMEDIATE RELEASE</h1><p>{EARNINGS_EXHIBIT}</p></body></html>", 200),
                f"{base}/adbe-8k.htm": (f"<html><body>{COVER_PAGE}</body></html>", 200),
            },
            calls,
        )
        result = acquire_sec_filing_substance(http=http, cik="796343", accession="0000796343-26-000001", primary_document="adbe-8k.htm", forms="8-K")
        self.assertEqual(result["status"], "operational")
        self.assertTrue(result["substantive"])
        self.assertIn("ex991.htm", result["exhibits_found"])
        self.assertEqual(result["documents_fetched"][0]["role"], "exhibit")
        self.assertIn("revenue of $6.25 billion", result["substantive_excerpt"])
        self.assertNotIn("SECURITIES AND EXCHANGE COMMISSION", result["substantive_excerpt"])
        self.assertTrue(any("index.json" in url for url in calls))

    def test_federal_register_full_text_acquisition_returns_rule_not_just_abstract(self):
        raw_url = "https://www.federalregister.gov/documents/full_text/text/2026/12/01/2026-25447.txt"
        payload = {
            "results": [
                {
                    "document_number": "2026-25447",
                    "title": "Export Compliance Rule for Advanced Chips",
                    "abstract": "BIS issues a final rule.",
                    "type": "Rule",
                    "publication_date": "2026-12-01",
                    "effective_on": "2027-01-15",
                    "html_url": "https://www.federalregister.gov/documents/2026/12/01/2026-25447/export-compliance-rule",
                    "raw_text_url": raw_url,
                    "agencies": [{"name": "Industry and Security Bureau"}],
                    "citation": "91 FR 12345",
                }
            ],
            "count": 1,
        }
        full_text = (
            "DEPARTMENT OF COMMERCE\nBUREAU OF INDUSTRY AND SECURITY\nFINAL RULE\n"
            "This final rule imposes licensing requirements on exports of semiconductor manufacturing equipment and advanced chips to listed destinations. "
            "Unless a license exception applies, exporters must obtain authorization. The rule takes effect on 2027-01-15."
        )
        calls: list[str] = []
        _FakeHttp(
            {
                "https://www.federalregister.gov/api/v1/documents.json?conditions%5Bterm%5D=advanced+chips&per_page=5&order=newest&conditions%5Bpublication_date%5D%5Bgte%5D=2026-11-01": (
                    json.dumps(payload),
                    200,
                ),
                raw_url: (full_text, 200),
            },
            calls,
        )

        # Direct adapter call uses query parameters; stub response by path-insensitive fake.
        class _RoutingHttp:
            def get(self, url, **_kwargs):
                if "documents.json" in url:
                    return _FakeHttp({url: (json.dumps(payload), 200)}).get(url)
                return _FakeHttp({raw_url: (full_text, 200)}).get(url)

        result = acquire_federal_register_documents(http=_RoutingHttp(), query="advanced chips", days=30, per_page=5, fetch_full_text=True, as_of="2026-12-25")
        self.assertEqual(result["status"], "operational")
        item = result["items"][0]
        self.assertTrue(item["metadata"]["substantive_sections_acquired"])
        self.assertTrue(item["accessible"])
        self.assertIn("licensing requirements", item["text"])
        self.assertIn("2027-01-15", item["text"])
        self.assertGreater(item["metadata"]["substantive_chars"], 100)


class BusinessContextAndMaterialityTests(unittest.TestCase):
    def _document(self):
        return {
            "ticker": "ACME",
            "as_of": "2026-12-25",
            "identity": {"company_id": "ACME", "name": "Acme Semiconductor Equipment", "ticker": "ACME"},
            "profile": {
                "shares": 100.0,
                "valuation_currency": "USD",
                "classification": {"industry": "Semiconductor equipment", "segment_classifications": ["EUV Systems"]},
                "segment_financials_detail": [
                    {
                        "period_end": "2025-12-31",
                        "currency": "USD",
                        "consolidated_revenue_m": 1000.0,
                        "other_dimensions": [{"axis": "StatementBusinessSegmentsAxis", "member": "EUV", "member_name": "EUV Systems"}],
                        "members": [
                            {"member": "ProductOrServiceAxis:EUV", "member_name": "EUV Systems", "value_m": 700.0, "dimensions": [{"axis": "ProductOrServiceAxis"}]},
                            {"member": "ProductOrServiceAxis:DUV", "member_name": "DUV Systems", "value_m": 300.0, "dimensions": [{"axis": "ProductOrServiceAxis"}]},
                        ],
                    }
                ],
                "geography_revenue": [
                    {
                        "period_end": "2025-12-31",
                        "currency": "USD",
                        "consolidated_revenue_m": 1000.0,
                        "members": [
                            {"member": "CountryOrRegionAxis:CN", "member_name": "China", "value_m": 350.0, "dimensions": [{"axis": "CountryOrRegionAxis"}]},
                            {"member": "CountryOrRegionAxis:US", "member_name": "United States", "value_m": 250.0, "dimensions": [{"axis": "CountryOrRegionAxis"}]},
                            {"member": "CountryOrRegionAxis:Other", "member_name": "Eliminations", "value_m": -50.0, "dimensions": [{"axis": "CountryOrRegionAxis"}]},
                        ],
                    }
                ],
                "operating_drivers": {"drivers": [{"driver_id": "d1", "kind": "backlog", "segment": "EUV Systems", "value": 12.3, "unit": "USD_b", "period_end": "2025-12-31", "status": "reported"}]},
                "description": "Acme manufactures lithography systems for semiconductor fabs.",
            },
            "research": {
                "business_model": {
                    "summary": "Acme sells EUV and DUV lithography systems with service contracts.",
                    "claims": [{"statement": "EUV Systems represented 70% of revenue in 2025."}],
                },
                "management_guidance_and_accuracy": {
                    "claims": [{"statement": "Management expects 2026 revenue growth of roughly 15%."}],
                    "forward_guidance": [{"guidance": "2026 revenue growth about 15%"}],
                },
            },
            "dependencies": {
                "dependencies": [
                    {
                        "dependency_id": "edge1",
                        "cause_id": "brent_crude.price",
                        "effect_id": "operating_expense",
                        "direction": "negative",
                        "estimation_method": "disclosed_sensitivity",
                        "mechanism": "fuel cost",
                    }
                ],
                "disclosed_sensitivities": {
                    "sensitivities": [
                        {
                            "benchmark": "Brent crude oil",
                            "factor_unit": "USD_per_bbl",
                            "sensitivity_per_unit_m": 700.0,
                            "sensitivity_units": "USD_m per USD/bbl",
                            "tax_basis": "after_tax",
                            "financial_metric": "after_tax_earnings",
                            "scope": "upstream earnings",
                            "evidence_id": "EV_10K",
                        }
                    ]
                },
            },
            "thesis": {"invalidation_conditions": ["Export controls materially reduce China revenue"]},
        }

    def test_business_context_recovers_structured_segments_products_geography_guidance_and_limitations(self):
        context = _company_context_from_document(self._document())
        self.assertEqual(context["company_id"], "ACME")
        self.assertIn("EUV Systems", context["segments"])
        self.assertIn("EUV Systems", context["products"])
        self.assertIn("DUV Systems", context["products"])
        self.assertEqual(context["geography_sales"], ["China", "United States"])
        self.assertIn("China", context["geography_sales"])
        self.assertIn("United States", context["geography_sales"])
        self.assertEqual(context["operating_kpis"][0]["kind"], "backlog")
        self.assertTrue(context["guidance"])
        self.assertIn("Brent crude oil", context["commodities"])
        self.assertEqual(context["disclosed_sensitivities"][0]["sensitivity_per_unit_m"], 700.0)
        self.assertIn("products", context["business_context_provenance"])
        self.assertIn("thesis_conditions", context)
        empty_context = _company_context_from_document({"ticker": "EMPTY", "profile": {}})
        self.assertTrue(empty_context["business_context_limitations"])

    def test_geopolitical_exposure_distinguishes_geography_legal_indirect_supply_chain_and_contextual(self):
        company = {
            "company_id": "ACME",
            "name": "Acme",
            "products": ["lithography equipment"],
            "segments": ["Semiconductor equipment"],
            "geography_sales": ["CN", "US"],
            "geography_production": ["NL"],
            "customers": [],
            "suppliers": [],
            "commodities": [],
        }
        direct_event = {
            "canonical_event_id": "E",
            "event_category": "export_control",
            "title": "US export controls restrict lithography equipment sales to China",
            "summary": "Effective restrictions apply to lithography equipment.",
            "jurisdictions": ["US"],
            "products": ["lithography equipment"],
        }
        direct = assess_event_geopolitical_exposure(direct_event, company)
        self.assertEqual(direct["applicability_status"], "direct_legal_applicability_likely")
        self.assertTrue(direct["distinctions"]["direct_legal_applicability"])
        geography_only = assess_event_geopolitical_exposure({**direct_event, "products": ["advanced chips"]}, company)
        self.assertEqual(geography_only["applicability_status"], "geographic_exposure_without_direct_scope_match")
        self.assertFalse(geography_only["distinctions"]["direct_legal_applicability"])
        indirect = assess_event_geopolitical_exposure(
            {**direct_event, "products": ["advanced chips"], "title": "US export controls affect Acme customer", "summary": "Restrictions hit Acme customer in China."},
            {**company, "customers": ["Acme customer"]},
        )
        self.assertEqual(indirect["applicability_status"], "indirect_customer_exposure")
        self.assertFalse(indirect["distinctions"]["direct_legal_applicability"])
        supply = assess_event_geopolitical_exposure(
            {"canonical_event_id": "S", "event_category": "supply_disruption", "title": "Rare gases shortage", "summary": "A rare gases shortage hits chipmakers.", "jurisdictions": ["CN"]},
            {**company, "commodities": ["rare gases"]},
        )
        self.assertEqual(supply["applicability_status"], "supply_chain_exposure")
        unresolved = assess_event_geopolitical_exposure(
            {"canonical_event_id": "U", "event_category": "export_control", "title": "New US export controls", "summary": "Export controls announced.", "jurisdictions": ["US"]}, company
        )
        self.assertEqual(unresolved["applicability_status"], "unresolved_applicability")
        no_supported = assess_event_geopolitical_exposure({**direct_event, "jurisdictions": ["XX"], "products": ["unrelated item"]}, company)
        self.assertEqual(no_supported["applicability_status"], "no_supported_applicability")

    def test_explicit_financial_materiality_dimensions_and_required_elements(self):
        company = {
            "company_id": "ACME",
            "name": "Acme",
            "products": ["lithography equipment"],
            "segments": ["Semiconductor equipment"],
            "geography_sales": ["US", "CN"],
            "commodities": [],
            "customers": [],
            "suppliers": [],
            "dependencies": [],
            "thesis_conditions": ["China export restrictions"],
        }
        claim = normalise_claim(
            _item(
                source_id="federal_register",
                title="Final export control rule restricts lithography equipment sales to China",
                summary="BIS final rule imposes licensing requirements on lithography equipment exports to China effective 2026-12-01.",
                text="FINAL RULE. This final rule imposes licensing requirements on exports of lithography equipment to China. The rule is effective on 2026-12-01.",
                metadata={"type": "Rule", "lifecycle_stage": "enacted", "effective_on": "2026-12-01"},
                entities=["ACME"],
                jurisdiction=["US"],
                products=["lithography equipment"],
                event_category=None,
            ),
            as_of="2026-12-25",
        )
        event = {
            "canonical_event_id": "E",
            "event_category": claim["event_category"],
            "event_kind": claim["event_kind"],
            "title": claim["title"],
            "summary": claim["summary"],
            "claims": [claim],
            "products": ["lithography equipment"],
            "jurisdictions": ["US"],
            "entities": ["ACME"],
        }
        materiality = assess_financial_materiality(
            event, company, verification={"verification_status": "verified_primary", "claim_count": 1}, geopolitical=assess_event_geopolitical_exposure(event, company)
        )
        self.assertEqual(materiality["classification"], "verified_material_event")
        self.assertTrue(materiality["dimensions"]["financial_materiality"])
        self.assertTrue(materiality["required_elements"]["specific_affected_business_or_dependency"])
        self.assertTrue(materiality["required_elements"]["causal_mechanism"])
        self.assertTrue(materiality["required_elements"]["timing"])
        self.assertTrue(materiality["required_elements"]["reason_magnitude_could_matter"])
        self.assertTrue(materiality["counterarguments_or_mitigating_factors"])
        # Keyword mention alone does not make commentary material.
        commentary = {**event, "event_kind": "market_commentary", "event_category": "market_commentary", "summary": "Acme could be affected by China export controls."}
        commentary_materiality = assess_financial_materiality(commentary, company, verification={"verification_status": "single_source", "claim_count": 1})
        self.assertEqual(commentary_materiality["classification"], "background_or_commentary")
        self.assertFalse(commentary_materiality["dimensions"]["financial_materiality"])


class AiResearchValidationTests(unittest.TestCase):
    class _Client:
        def __init__(self, payloads):
            self.payloads = payloads
            self.calls = 0
            self.spent_eur = 0.0

        def usage_summary(self):
            return {
                "calls": self.calls,
                "input_tokens": 100 * self.calls,
                "output_tokens": 50 * self.calls,
                "estimated_cost_eur": 0.001 * self.calls,
                "estimated_cost_usd": 0.001 * self.calls,
                "local_cache_calls": 0,
            }

        def chat_json(self, role, system, user, **_kwargs):
            assert "portfolio" not in user.lower() or "no private portfolio data" in user.lower()
            self.calls += 1
            return copy.deepcopy(self.payloads[self.calls - 1])

    def test_queries_private_data_numeric_fabrication_and_citations_are_validated(self):
        accepted, rejected = validate_research_queries(
            [
                {"source_id": "federal_register", "query": "BIS export controls advanced chips 2026", "purpose": "official rule", "max_items": 5},
                {"source_id": "unknown_source", "query": "export controls", "purpose": "x", "max_items": 5},
                {"source_id": "google_news_rss", "query": "my portfolio holdings and brokerage account", "purpose": "x", "max_items": 5},
                {"source_id": "sec_edgar", "query": "my holdings ADBE", "purpose": "x", "max_items": 500},
            ],
            allowed_tickers=["ADBE"],
        )
        self.assertEqual(len(accepted), 1)
        self.assertEqual(len(rejected), 3)
        evidence = [
            {
                "evidence_id": "EV1",
                "title": "Final rule",
                "excerpt": "The final rule requires licenses for advanced chip exports effective 2027-01-15.",
                "source_id": "federal_register",
                "substantive": True,
            }
        ]
        payload = {
            "developments": [
                {"title": "Final export rule", "event_kind": "enacted_regulation", "why_it_matters": "Creates licensing requirement", "evidence_ids": ["EV1"]},
                {"title": "Invented revenue figure", "event_kind": "enacted_regulation", "why_it_matters": "Will reduce revenue by 45%", "evidence_ids": ["EV1"]},
                {"title": "No citation", "event_kind": "enacted_regulation", "why_it_matters": "x", "evidence_ids": ["EV_MISSING"]},
            ],
            "applicability": {"status": "direct_legal_applicability_likely", "reasons": ["geography"], "evidence_ids": ["EV1"]},
            "financial_mechanisms": [
                {
                    "channel": "revenue",
                    "financial_line": "revenue",
                    "direction": "negative",
                    "mechanism": "licensing",
                    "evidence_ids": ["EV1"],
                    "quantification_status": "scenario_assumption_required",
                    "magnitude": 500.0,
                }
            ],
            "beneficiaries": [{"company": "Peerto", "why_it_could_benefit": "Its stock fell 50%, so it is cheap", "evidence_ids": ["EV1"]}],
            "thesis_impact": {"classification": "strengthens_thesis", "reason": "x", "evidence_ids": ["EV1"]},
            "valuation_multiplier": 3.0,
        }
        validation = validate_evidence_payload(payload, evidence)
        self.assertEqual(len(validation["validated"]["developments"]), 1)
        self.assertTrue(any(row.get("reason") == "unsupported_numeric_claim" for row in validation["rejections"]))
        self.assertTrue(any(row.get("reason") == "development_without_valid_evidence_id" for row in validation["rejections"]))
        self.assertIsNone(validation["validated"]["financial_mechanisms"][0]["magnitude"])
        self.assertEqual(validation["validated"]["beneficiaries"], [])
        self.assertEqual(validation["forbidden_fields_rejected"], ["valuation_multiplier"])

    def test_bounded_ai_investigation_excludes_private_portfolio_context_and_measures_improvement(self):
        evidence = [{"evidence_id": "EV1", "title": "Filing cover", "excerpt": "FORM 8-K current report cover page.", "source_id": "sec_edgar", "substantive": False, "discovery_only": True}]
        scout = {
            "developments": [{"title": "Routine cover", "event_kind": "document_publication", "why_it_matters": "None", "evidence_ids": ["EV1"]}],
            "routine_or_non_event_items": [{"evidence_id": "EV1", "reason": "cover page"}],
            "research_queries": [
                {"source_id": "sec_edgar", "query": "ADBE 8-K exhibit earnings release", "purpose": "substantive exhibit", "max_items": 3},
                {"source_id": "google_news_rss", "query": "my portfolio ADBE holdings", "purpose": "private", "max_items": 3},
            ],
        }
        analyst = {
            "developments": [{"title": "Adobe reports fourth quarter results", "event_kind": "reported_financial_result", "summary": "Revenue was $6.25 billion.", "evidence_ids": ["EV2"]}],
            "applicability": {"status": "contextual_relevance", "reasons": ["reported results"], "evidence_ids": ["EV2"]},
            "financial_mechanisms": [
                {
                    "channel": "revenue",
                    "financial_line": "revenue",
                    "direction": "mixed",
                    "mechanism": "reported revenue comparison",
                    "evidence_ids": ["EV2"],
                    "quantification_status": "qualitative_only",
                }
            ],
            "beneficiaries": [],
            "thesis_impact": {"classification": "requires_additional_research", "reason": "one quarter insufficient", "evidence_ids": ["EV2"], "affected_assumption": None},
            "counterarguments": ["one quarter"],
            "missing_evidence": ["segment detail"],
            "numeric_support": [],
        }
        client = self._Client([scout, analyst])
        company = {"company_id": "ADBE", "name": "Adobe", "products": ["Creative Cloud"], "geography_sales": ["US"], "segments": ["Digital Media"]}
        acquired = {
            "executed": [],
            "evidence": [
                {
                    "evidence_id": "EV2",
                    "title": "Adobe reports fourth quarter results",
                    "excerpt": "Adobe reported revenue of $6.25 billion for the fourth quarter and issued guidance.",
                    "source_id": "sec_edgar",
                    "url": "https://www.sec.gov/ex991.htm",
                    "substantive": True,
                }
            ],
        }
        result = run_event_ai_investigation(
            {"canonical_event_id": "E1", "title": "ADBE 8-K filed 2026-12-10", "summary": "Form 8-K filing with items n/a"},
            company,
            evidence,
            ai_client=client,
            acquisition_callback=lambda _queries: acquired,
            allowed_tickers=["ADBE"],
            max_queries=2,
        )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["metrics"]["ai_calls"], 2)
        self.assertEqual(result["queries"]["rejected"][0]["reason"], "query_references_private_portfolio_or_account_data")
        self.assertEqual(result["metrics"]["new_primary_evidence_items"], 1)
        self.assertGreaterEqual(result["metrics"]["validated_developments"], 1)
        self.assertEqual(result["metrics"]["queries_executed"], 1)
        self.assertFalse(result["private_portfolio_data_supplied"])
        # Prompt builders never include private keys from a wider context.
        private_context = {**company, "portfolio": {"positions": [{"ticker": "ADBE", "shares": 1000, "cost_basis": 300}]}, "account_number": "12345678"}
        scout_system, scout_user = build_scout_prompt({"title": "x"}, private_context, evidence)
        analyst_system, analyst_user = build_analyst_prompt({"title": "x"}, private_context, evidence)
        self.assertNotIn("cost_basis", scout_user + analyst_user)
        self.assertNotIn("12345678", scout_user + analyst_user)
        self.assertNotIn("portfolio holdings", scout_system + analyst_system)


class DurationAndFinancialIntegrationTests(unittest.TestCase):
    def test_unsupported_event_duration_is_unknown_with_conditional_paths_only(self):
        event = {
            "canonical_event_id": "E1",
            "event_category": "export_control",
            "event_kind": "effective_restriction",
            "lifecycle_status": "effective",
            "title": "US export controls on advanced chips",
            "summary": "Restrictions apply to exports of advanced chips.",
            "claims": [{"title": "US export controls on advanced chips", "summary": "Restrictions apply to exports of advanced chips.", "accessible": True, "discovery_only": False}],
        }
        duration = assess_event_duration(event, as_of="2026-12-25", persistence_factors=["national security rationale remains"], reversal_factors=["negotiated settlement"])
        self.assertFalse(duration["duration_available"])
        self.assertIsNone(duration["duration_model"])
        self.assertEqual(duration["probability_basis"]["type"], "unsupported_unknown_duration")
        self.assertFalse(duration["probability_basis"]["calibrated_empirical_probability"])
        self.assertFalse(duration["probability_basis"]["generic_category_default_used"])
        self.assertTrue(duration["conditional_scenario_paths"])
        self.assertTrue(all(path["condition"] and path["observable_indicators"] for path in duration["conditional_scenario_paths"]))
        self.assertTrue(all(path["indicative_resolution_months"] is None for path in duration["conditional_scenario_paths"]))
        self.assertIn("national security rationale remains", duration["persistence_conditions"])
        self.assertIn("negotiated settlement", duration["reversal_conditions"])
        self.assertTrue(duration["observable_indicators"])
        self.assertTrue(duration["limitations"])

    def test_published_financial_result_has_no_intrinsic_duration_model(self):
        event = {
            "canonical_event_id": "R1",
            "event_category": "earnings_revision",
            "event_kind": "reported_financial_result",
            "lifecycle_status": "announced",
            "title": "Adobe reports fourth quarter results",
            "summary": "Revenue was $6.25 billion.",
        }
        duration = assess_event_duration(event, as_of="2026-12-25")
        self.assertFalse(duration["duration_available"])
        self.assertEqual(duration["probability_basis"]["type"], "not_applicable_for_disclosed_result")
        self.assertIsNone((duration["duration_model"] or {}).get("median_duration_months"))
        self.assertEqual(duration["status_assessment"]["duration_applicability"], "not_applicable_for_disclosed_result")

    def test_xom_disclosed_sensitivity_activation_is_after_tax_with_explicit_bridge(self):
        document = {
            "ticker": "XOM",
            "profile": {"company_id": "XOM", "valuation_currency": "USD", "unit": "USD_m"},
            "dependencies": {
                "dependencies": [
                    {
                        "dependency_id": "free_cash_flow_sensitivity_to_brent",
                        "cause_id": "brent_crude.price",
                        "effect_id": "net_income",
                        "financial_line": "net_income",
                        "sensitivity": {"base": 700.0},
                        "factor_unit": "USD_per_bbl",
                        "mechanism": "upstream earnings traded at Brent prices",
                    }
                ],
                "disclosed_sensitivities": {
                    "sensitivities": [
                        {
                            "benchmark": "Brent crude oil",
                            "factor_unit": "USD_per_bbl",
                            "sensitivity_per_unit_m": 700.0,
                            "sensitivity_units": "million_usd_per_usd_bbl_after_tax",
                            "tax_basis": "after_tax",
                            "financial_metric": "after_tax_earnings",
                            "scope": "Upstream consolidated and equity company earnings",
                            "exclusions": ["Excludes specific timing effects", "Approximate only"],
                            "evidence_id": "EV_XOM_10K",
                            "approximate_language": True,
                        }
                    ]
                },
            },
        }
        event = {
            "canonical_event_id": "OIL1",
            "title": "Oil supply disruption raises Brent crude prices",
            "summary": "Supply-side disruption cuts crude production.",
            "event_category": "supply_disruption",
        }
        activation = activate_company_dependencies(
            event, document, shock={"commodity": "brent_crude", "factor_unit": "USD_per_bbl", "factor_delta": 5.0, "scenario_name": "brent_up_5", "duration_months": 12}
        )
        self.assertEqual(len(activation["activations"]), 1)
        row = activation["activations"][0]
        self.assertEqual(row["kind"], "disclosed_sensitivity")
        self.assertEqual(row["financial_line"], "after_tax_income")
        self.assertAlmostEqual(row["annual_effect_m"], 3500.0)
        self.assertEqual(row["path_m"], [3500.0, 0.0, 0.0, 0.0, 0.0])
        self.assertIn("without second tax", row["bridge_to_fcff"]["assumption"])
        self.assertFalse(row["bridge_to_fcff"]["not_automatic_operating_profit"] is False)
        self.assertEqual(activation["currency"], "USD")
        self.assertEqual(activation["unit_scale"], "USD_m")

    def test_dal_fuel_dependency_requires_verified_translation_and_never_assumes_barrel_one_to_one(self):
        document = {
            "ticker": "DAL",
            "profile": {"company_id": "DAL", "valuation_currency": "USD", "unit": "USD_m"},
            "dependencies": {
                "dependencies": [
                    {
                        "dependency_id": "effective_fuel_price_expense",
                        "cause_id": "effective_aircraft_fuel_price.price.global.standard.usd_per_gallon.usd.all_in.quarterly",
                        "effect_id": "operating_expense",
                        "financial_line": "operating_expense",
                        "sensitivity": {"base": 1067.25, "low": 1067.25, "high": 1067.25},
                        "factor_unit": "USD_per_gallon",
                        "mechanism": "4,269 million gallons consumed per year; per-quarter sensitivity 1,067.25 USDm per USD/gallon",
                        "source": "10-K fuel consumption and market price risk",
                        "supporting_evidence_ids": ["EV_DAL_FUEL"],
                    }
                ],
                "disclosed_sensitivities": {"sensitivities": []},
            },
        }
        event = {"canonical_event_id": "OIL2", "title": "Brent crude supply disruption", "summary": "Crude oil prices rise after supply disruption.", "event_category": "supply_disruption"}
        without_translation = activate_company_dependencies(event, document, shock={"commodity": "brent_crude", "factor_unit": "USD_per_bbl", "factor_delta": 10.0})
        self.assertEqual(without_translation["activations"], [])
        self.assertTrue(without_translation["missing_bridges"])
        self.assertIn("verified_relationship_between_brent_shock_and_effective_jet_fuel_price", without_translation["missing_bridges"][0]["missing"])
        with_translation = activate_company_dependencies(
            event,
            document,
            shock={
                "commodity": "brent_crude",
                "factor_unit": "USD_per_bbl",
                "factor_delta": 10.0,
                "fuel_price_translation": {
                    "delta_fuel_usd_per_gallon_per_brent_usd_per_bbl": 0.012,
                    "estimation_method": "C_regression_derived_relationship",
                    "evidence_ids": ["EV_FRED_REGRESSION"],
                    "regression": {"r_squared": 0.7, "observations": 120},
                },
            },
        )
        self.assertEqual(len(with_translation["activations"]), 1)
        row = with_translation["activations"][0]
        self.assertEqual(row["financial_line"], "operating_expense")
        self.assertAlmostEqual(row["fuel_delta_usd_per_gallon"], 0.12)
        self.assertAlmostEqual(row["annual_effect_m"], 0.12 * 1067.25 * 4.0)
        self.assertIn("observational fuel-price relationship", " ".join(row["limitations"]))

    def _frozen_result(self):
        fixtures = json.loads((ROOT / "fixtures/synthetic/valuation/general_cases.json").read_text())
        fc = fixtures["forecast_case"]
        base_forecast = build_fcff_forecast(fc["actuals"], fc["assumptions"], horizon=2, evidence_by_id=fc["evidence"])
        profile = {
            "actuals": fc["actuals"],
            "valuation_currency": "USD",
            "unit": "USD_m",
            "shares": 200.0,
            "claims": {"excess_cash": 0.0, "nonoperating_assets": 0.0, "total_debt": 200.0, "leases": 0.0, "minority_interest": 0.0, "other_claims": 0.0, "diluted_shares": 200.0},
        }
        terminal = normalized_terminal_fcff(base_forecast["rows"], 0.03, terminal_margin=0.20, terminal_roi=0.15, tax_rate=0.25)
        dcf = consolidated_fcff_dcf(base_forecast, wacc=0.09, terminal_growth=0.03, claims=profile["claims"], currency="USD", terminal_fcff_override=terminal)
        valuation = {
            "evidence_by_id": dict(fc["evidence"]),
            "profile": profile,
            "assumptions": fc["assumptions"],
            "base_forecast": base_forecast,
            "cost_of_capital": {"wacc": 0.09},
            "base_value_per_share": dcf["outputs"]["value_per_share"],
            "base_enterprise_value": dcf["outputs"]["enterprise_value"],
            "base_equity_value": dcf["outputs"]["equity_value"],
            "valuation_currency": "USD",
            "unit": "USD_m",
            "market_price": 10.0,
            "valuation_date": "2026-12-22",
        }
        return {"valuation": valuation, "forecast": {"assumptions_fixture": {"terminal_growth": 0.03, "terminal_roi": 0.15, "terminal_margin": 0.20}}}

    def test_authoritative_engine_revaluation_reproduces_frozen_value_and_holds_terminal(self):
        frozen = self._frozen_result()
        base_ps = frozen["valuation"]["base_value_per_share"]
        result = revalue_event_scenario_via_engine(
            frozen,
            event_id="E1",
            scenario_name="cost_shock",
            adjustments_by_line={"operating_expense": [50.0, 0.0]},
            duration={"months": 12},
        )
        self.assertEqual(result["status"], "completed")
        self.assertAlmostEqual(result["original_intrinsic_value"]["value_per_share"], base_ps, places=9)
        self.assertLess(result["adjusted_intrinsic_value"]["value_per_share"], base_ps)
        self.assertEqual(result["terminal_value_treatment"]["basis"], "frozen_base_terminal_held_constant")
        self.assertTrue(result["terminal_value_treatment"]["temporary_event_does_not_alter_terminal_value"])
        self.assertFalse(result["applied_market_price_change"])
        self.assertEqual(result["original_intrinsic_value"]["market_price"], 10.0)
        self.assertEqual(result["adjusted_intrinsic_value"]["currency"], "USD")
        # Pre-tax cost is taxed once: value change smaller than a permanent after-tax FCFF change and not a market-price move.
        after_tax = revalue_event_scenario_via_engine(frozen, event_id="E2", adjustments_by_line={"after_tax_income": [50.0, 0.0]})
        self.assertGreater(after_tax["intrinsic_value_change"]["value_per_share"], result["intrinsic_value_change"]["value_per_share"])

    def test_arbitrary_valuation_multiplier_is_rejected_and_double_count_flags_are_enforced(self):
        relationship = build_economic_relationship(
            event_id="E1",
            cause="supply_disruption",
            effect="input cost",
            direction="negative",
            mechanism="cost pass-through",
            scope="company",
            financial_line="opex",
            company_id="ACME",
            affected_share=1.0,
            magnitude=0.1,
            method="A",
            evidence=["EV1"],
            valuation_sensitivity=30.0,
        )
        result = transmit_event_to_financials(
            {"canonical_event_id": "E1", "title": "x", "summary": "y"},
            [relationship],
            baseline={"revenue": 1000.0, "opex": 400.0, "valuation_multiplier": 1.2},
            tax_rate=0.2,
        )
        self.assertIsNone(result["valuation_impact"])
        self.assertTrue(result["valuation_refusal"]["refused"])
        self.assertEqual(result["valuation_refusal"]["reason"], "valuation_sensitivity_missing_derivation_units_domain_or_reconciliation")
        self.assertFalse(result["valuation_refusal"]["arbitrary_multiplier_not_used"] is False)
        # Double counting guard covers each explicit already-reflected flag.
        for flag in (
            "recognized_in_baseline_forecast",
            "existing_valuation_reflects_effect",
            "prior_disclosed_sensitivity_already_applied",
            "event_factor_move_embedded_in_actuals",
        ):
            guarded = transmit_event_to_financials(
                {"canonical_event_id": "E1", "title": "x", "summary": "y"},
                [relationship],
                baseline={"revenue": 1000.0, "opex": 400.0},
                tax_rate=0.2,
                already_reflected_in={flag: True},
            )
            self.assertFalse(guarded["double_counting_guard"]["applied"])
            self.assertTrue(guarded["double_counting_guard"]["guards"])
            self.assertEqual(guarded["components"]["final_financial_statement_effects"]["fcff"][0], 0.0)

    def test_beneficiary_requires_mechanism_capacity_evidence_and_rejects_cheap_stock(self):
        candidates = [
            {
                "company_id": "CHEAP",
                "why_it_could_benefit": "Its stock price fell 50% so it is cheap",
                "evidence": [{"source_id": "finnhub", "url": "https://example.test/cheap", "text": "price fell"}],
            },
            {
                "company_id": "GOOD",
                "why_it_could_benefit": "Competitor capacity is exhausted and customers face high switching costs; GoodCo has available capacity",
                "available_capacity": "reported expansion",
                "customer_switching_costs": "validated contracts",
                "evidence": [{"source_id": "sec_edgar", "url": "https://www.sec.gov/Archives/edgar/data/1/good.htm", "text": "capacity expansion and customer qualification"}],
            },
        ]
        assessment = assess_beneficiary_candidates({"canonical_event_id": "E1", "title": "Export restrictions limit competitor supply", "summary": "Customers seek alternate suppliers."}, candidates)
        by_name = {row["company_id"]: row for row in assessment["candidates"]}
        self.assertEqual(by_name["CHEAP"]["status"], "rejected_no_supported_mechanism")
        self.assertTrue(by_name["CHEAP"]["not_automatically_classified_as_opportunity"])
        self.assertEqual(by_name["GOOD"]["status"], "supported_potential_beneficiary")
        self.assertTrue(by_name["GOOD"]["can_capture_opportunity"])


class FilingShellAndSourceClassificationRegressionTests(unittest.TestCase):
    def test_official_rule_wording_guidance_systems_is_not_management_expectation(self):
        self.assertEqual(
            classify_claim(
                "federal_register",
                claim={"official_document": True},
                text="Final rule: implementation of controls on guidance and control systems for critical technologies, effective 2026-12-15.",
            ),
            "verified_fact",
        )
        self.assertEqual(classify_claim("sec_edgar", text="We expect full-year revenue growth of 5%"), "management_expectation")

    def test_filing_shell_is_header_only_while_full_8k_agreement_is_substantive_primary(self):
        shell = {
            "item_id": "COVER",
            "source_id": "sec_edgar",
            "title": "ADOBE INC. 8-K filed 2026-12-09",
            "summary": "Form 8-K filing with items 2.02,9.01",
            "text": (
                "UNITED STATES SECURITIES AND EXCHANGE COMMISSION FORM 8-K CURRENT REPORT. "
                "Item 2.02 Results of Operations and Financial Condition. On December 9, 2026, Adobe Inc. issued a press release "
                "announcing financial results for its fourth quarter and fiscal year 2026. A copy of this press release is furnished "
                "and attached hereto as Exhibit 99.1 and is incorporated herein by reference. The attached press release includes "
                "non-GAAP adjusted revenue growth rates, non-GAAP operating income and non-GAAP diluted net income per share. "
                "These non-GAAP measures are not in accordance with, or an alternative for, generally accepted accounting principles. "
                "Item 9.01 Financial Statements and Exhibits. Exhibit 99.1 Press release issued on December 9, 2026."
            ),
            "url": "https://www.sec.gov/Archives/edgar/data/796343/000079634326000177/adbe-20261209.htm",
            "document_id": "0000796343-26-000177",
            "published_at": "2026-12-09T21:05:50Z",
            "accessible": True,
            "discovery_only": False,
            "publisher": "SEC EDGAR",
            "entities": [],
            "jurisdiction": ["US"],
        }
        cover_claim = normalise_claim(shell, as_of="2026-12-26")
        self.assertEqual(cover_claim["event_kind"], "document_publication")
        self.assertFalse(cover_claim["substantive"])
        self.assertFalse(cover_claim["supports_event_claim"])
        self.assertEqual(cover_claim["evidence_status_class"], "header_or_boilerplate_only")
        cover_verification = verify_event({"title": shell["title"], "claims": [cover_claim]})
        self.assertEqual(cover_verification["verification_status"], "header_only_or_boilerplate_only")

        notes = {
            **shell,
            "item_id": "NOTES",
            "title": "DELTA AIR LINES, INC. 8-K filed 2026-11-06",
            "summary": "Form 8-K filing with items 1.01,8.01,9.01",
            "text": (
                "UNITED STATES SECURITIES AND EXCHANGE COMMISSION FORM 8-K CURRENT REPORT. "
                "Item 1.01 Entry into a Material Definitive Agreement. On November 6, 2026, Delta Air Lines, Inc. completed a public "
                "offering of $500,000,000 aggregate principal amount of 5.500% Senior Notes due 2029. The company intends to use the "
                "net proceeds to repay its $391 million Payroll Support Program loan and approximately $70 million of equipment notes "
                "and $39 million of certificates. Item 9.01 Financial Statements and Exhibits."
            ),
            "url": "https://www.sec.gov/Archives/edgar/data/27904/000119312526451940/d164939d8k.htm",
            "document_id": "0001193125-26-451940",
            "published_at": "2026-11-06T21:32:08Z",
        }
        notes_claim = normalise_claim(notes, as_of="2026-12-26")
        self.assertEqual(notes_claim["event_kind"], "corporate_announcement")
        self.assertEqual(notes_claim["event_category"], "debt_refinancing")
        self.assertTrue(notes_claim["substantive"])
        self.assertTrue(notes_claim["supports_event_claim"])
        notes_verification = verify_event({"title": notes["title"], "claims": [notes_claim]})
        self.assertIn(notes_verification["verification_status"], {"verified_primary", "verified_primary_and_corroborated"})

    def test_eia_supply_event_is_not_reduced_to_price_observation_and_fred_stays_observation(self):
        eia = {
            "item_id": "EIA_STEO",
            "source_id": "eia",
            "title": "Short-Term Energy Outlook: Middle East conflict-related oil supply disruption",
            "summary": "Middle East conflict-related production shut-ins and constrained flows through the Strait of Hormuz reduced global oil supply in November.",
            "text": (
                "Middle East conflict-related production shut-ins averaged 3.2 million b/d in November, with attacks on oil "
                "infrastructure and constrained flows through the Strait of Hormuz. Brent averaged $96 per barrel in November."
            ),
            "url": "https://www.eia.gov/outlooks/steo/",
            "document_id": "STEO-2026-12",
            "published_at": "2026-12-08T00:00:00Z",
            "accessible": True,
            "discovery_only": False,
            "publisher": "U.S. Energy Information Administration",
            "entities": [],
            "jurisdiction": ["US"],
        }
        eia_claim = normalise_claim(eia, as_of="2026-12-26")
        self.assertEqual(eia_claim["event_kind"], "underlying_supply_demand_event")
        self.assertTrue(eia_claim["substantive"])
        self.assertIn(eia_claim["claim_type"], {"official_statement", "verified_fact"})
        eia_verification = verify_event({"title": eia["title"], "claims": [eia_claim]})
        self.assertIn(eia_verification["verification_status"], {"verified_primary", "verified_primary_and_corroborated"})
        fr = normalise_claim(
            {
                "item_id": "FRED_BRENT",
                "source_id": "fred",
                "title": "Brent Crude Oil Price Observation (DCOILBRENTEU)",
                "summary": "Daily Brent crude oil spot price observations; latest value 93.05 USD per barrel on 2026-12-22.",
                "text": "Brent crude oil spot price observation for 2026-12-22 was 93.05 USD per barrel.",
                "url": "https://api.stlouisfed.org/fred/series/observations?series_id=DCOILBRENTEU",
                "document_id": "DCOILBRENTEU",
                "published_at": "2026-12-22T00:00:00Z",
                "accessible": True,
                "discovery_only": False,
                "entities": [],
                "metadata": {"series_id": "DCOILBRENTEU", "value": 93.05, "observation_date": "2026-12-22", "unit": "USD_per_barrel"},
            },
            as_of="2026-12-26",
        )
        self.assertEqual(fr["event_kind"], "commodity_price_movement")
        self.assertNotEqual(fr["event_kind"], "underlying_supply_demand_event")

    def test_easing_final_rule_is_enacted_regulation_not_effective_restriction(self):
        claim = normalise_claim(
            {
                "item_id": "FR_SYRIA",
                "source_id": "federal_register",
                "title": "Revisions to Syria's Country Group Status Under the Export Administration Regulations",
                "summary": "BIS final rule eases certain export-control restrictions for Syria effective December 8, 2026.",
                "text": "This final rule removes the Syria country group restrictions and eases license requirements for exports to Syria, effective December 8, 2026.",
                "url": "https://www.federalregister.gov/documents/2026/12/10/2026-25027/example",
                "document_id": "2026-25027",
                "published_at": "2026-12-10T00:00:00Z",
                "accessible": True,
                "discovery_only": False,
                "entities": [],
                "jurisdiction": ["US"],
                "metadata": {"type": "Rule", "lifecycle_stage": "enacted", "effective_on": "2026-12-08"},
            },
            as_of="2026-12-26",
        )
        self.assertEqual(claim["event_kind"], "enacted_regulation")

    def test_unrelated_semiconductor_rule_is_verified_event_but_not_material_for_asml(self):
        rule_text = (
            "The Bureau of Industry and Security is implementing a worldwide licensing requirement on certain critical quantum "
            "and semiconductor commodities, software, and technologies, including large-scale helium refrigeration systems, "
            "cryogenic electronic computer design automation software, ultra-stable resonator cavities, and backside power "
            "delivery software and technology. This final rule is effective December 15, 2026."
        )
        item = {
            "item_id": "FR_RULE",
            "source_id": "federal_register",
            "title": "Implementation of Certain Controls on Critical Quantum and Semiconductor Technologies",
            "summary": "BIS is implementing worldwide licensing requirements on specified quantum and semiconductor items, effective 2026-12-15.",
            "text": rule_text,
            "url": "https://www.federalregister.gov/documents/2026/12/15/2026-25447/example",
            "document_id": "2026-25447",
            "published_at": "2026-12-15T00:00:00Z",
            "accessible": True,
            "discovery_only": False,
            "publisher": "Federal Register",
            "entities": [],
            "jurisdiction": ["US"],
            "products": [
                "large-scale helium refrigeration systems",
                "cryogenic electronic computer design automation software",
                "ultra-stable resonator cavities",
                "backside power delivery software and technology",
            ],
            "metadata": {"type": "Rule", "lifecycle_stage": "enacted", "effective_on": "2026-12-15"},
        }
        document = {
            "ticker": "ASML",
            "as_of": "2026-12-26",
            "identity": {"ticker": "ASML", "company_id": "ASML", "name": "ASML Holding N.V.", "tickers": ["ASML"]},
            "profile": {
                "company_name": "ASML Holding N.V.",
                "industry": "Semiconductor Equipment & Materials",
                "description": "ASML supplies lithography, metrology and inspection systems to semiconductor manufacturers.",
                "segments": ["Lithography", "Metrology and Inspection", "Software"],
                "products": ["lithography systems", "metrology systems", "inspection systems", "computational lithography software"],
                "geography_revenue": [{"country": "US"}, {"country": "Taiwan"}, {"country": "South Korea"}],
            },
        }
        summary = summarize_company_event_intelligence(
            document,
            depth="quick",
            online=False,
            event_bundle={"as_of": "2026-12-26", "documents": [item], "events": []},
        )
        row = summary["events"][0]
        self.assertEqual(row["event_kind"], "effective_restriction")
        self.assertIn(row["verified_status"], {"verified_primary", "verified_primary_and_corroborated"})
        self.assertNotEqual(row["materiality_classification"], "verified_material_event")
        self.assertEqual(row["relevance_level"], "contextual")
        self.assertEqual(row["geopolitical_applicability"]["status"], "geographic_exposure_without_direct_scope_match")
        self.assertFalse(row["geopolitical_applicability"]["distinctions"]["direct_legal_applicability"])

    def test_substantive_issuer_factual_release_verifies_primary_but_header_release_does_not(self):
        factual = {
            "item_id": "ISSUER_CONTRACT",
            "source_id": "issuer_ir",
            "title": "Rheinmetall awarded major artillery ammunition order worth over one billion euros",
            "summary": (
                "The Bundeswehr has awarded Rheinmetall a call-off order for artillery ammunition worth over one billion euros "
                "under a framework agreement signed on 20 June 2024, with delivery by end 2029."
            ),
            "text": (
                "The Bundeswehr has awarded Rheinmetall a major contract to supply artillery ammunition. The order is worth over "
                "one billion euros and delivery is scheduled by the end of 2029. The order will keep the Unterlüss and Aschau "
                "plants operating at full capacity."
            ),
            "url": "https://www.rheinmetall.com/en/media/news-watch/news/2026/12/example",
            "document_id": "RHM-2026-12-17",
            "published_at": "2026-12-17T08:00:00Z",
            "accessible": True,
            "discovery_only": False,
            "publisher": "Rheinmetall",
            "entities": [],
            "jurisdiction": ["DE"],
        }
        claim = normalise_claim(factual, as_of="2026-12-26")
        self.assertEqual(claim["event_kind"], "corporate_announcement")
        self.assertTrue(claim["substantive"])
        verified = verify_event({"title": factual["title"], "claims": [claim]})
        self.assertIn(verified["verification_status"], {"verified_primary", "verified_primary_and_corroborated"})
        header = {
            **factual,
            "item_id": "ISSUER_HEADER",
            "title": "Rheinmetall press release",
            "summary": "Press release from Rheinmetall. Please read the full document on our website.",
            "text": "Rheinmetall Press Release. Contact Investor Relations. Read more on our website.",
        }
        header_claim = normalise_claim(header, as_of="2026-12-26")
        header_verified = verify_event({"title": header["title"], "claims": [header_claim]})
        self.assertNotIn(header_verified["verification_status"], {"verified_primary", "verified_primary_and_corroborated"})

    def test_company_name_stem_matches_headlines_without_matching_unrelated_text(self):
        self.assertTrue(company_name_matches_text({"name": "Adobe Inc.", "company_id": "ADBE", "tickers": ["ADBE"]}, "Adobe reports fourth quarter results"))
        self.assertTrue(company_name_matches_text({"name": "Rheinmetall AG", "company_id": "RHM", "tickers": ["RHM"]}, "Rheinmetall wins a major order"))
        self.assertFalse(company_name_matches_text({"name": "ASML Holding N.V.", "company_id": "ASML", "tickers": ["ASML"]}, "Implementation of controls on quantum technologies"))

    def test_sec_filing_excerpt_news_rows_infer_primary_source(self):
        document = {
            "ticker": "ADBE",
            "research": {
                "news_and_material_developments": {
                    "items": [
                        {
                            "kind": "filing_excerpt",
                            "title": "Adobe reports fourth quarter results",
                            "locator": "8-K filed 2026-12-09",
                            "source_url": "https://www.sec.gov/Archives/edgar/data/796343/000079634326000177/adbe-20261209.htm",
                            "published_at": "2026-12-09T21:05:50Z",
                            "excerpt": "Adobe reported revenue of $6.25 billion.",
                        }
                    ]
                }
            },
        }
        items = _items_from_document(document)
        self.assertEqual(items[0]["source_id"], "sec_edgar")
        self.assertTrue(items[0]["accessible"])


if __name__ == "__main__":
    unittest.main()
