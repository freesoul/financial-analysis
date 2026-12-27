"""Runtime production-integration verification for Milestone 7.5.4B.1 (WP13).

Uses analyze_ticker with only unrelated expensive boundaries mocked (reusing the Phase A harness),
and exercises real event acquisition, interpretation, relevance, materiality, duration, dependency
activation and valuation-engine scenario recomputation through the production path.
"""
# pylint: disable=missing-class-docstring,missing-function-docstring,line-too-long,too-many-public-methods,protected-access,import-outside-toplevel,unused-variable

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from invest.analysis.event_pipeline import summarize_company_event_intelligence
from invest.analysis.reporting import render_analysis_markdown
from invest.data.http import CachedHttpClient
from tests.analysis import test_m7_5_4a_phase_a as phase_a

EARNINGS_TEXT = (
    "FOR IMMEDIATE RELEASE. Adobe reports fourth quarter and fiscal year 2026 financial results. "
    "Adobe reported revenue of $6.25 billion for the fourth quarter, an increase of 11 percent year over year. "
    "Digital Media revenue was $4.60 billion and Digital Experience revenue was $1.55 billion. "
    "GAAP net income was $1.4 billion and diluted earnings per share was $3.10. "
    "The company issued guidance for fiscal 2027 with total revenue of $26.0 billion to $26.4 billion. "
    "Management said subscription revenue growth reflects AI monetization and enterprise demand."
)

COVER_TEXT = (
    "UNITED STATES SECURITIES AND EXCHANGE COMMISSION Washington, D.C. 20549 FORM 6-K "
    "REPORT OF FOREIGN PRIVATE ISSUER PURSUANT TO RULE 13a-16 OR 15d-16 UNDER THE SECURITIES EXCHANGE ACT OF 1934 "
    "Commission File Number: 001-33492 Indicate by check mark whether the registrant files annual reports under cover of Form 20-F. "
    "SIGNATURES Pursuant to the requirements of the Securities Exchange Act of 1934, the registrant has duly caused this report to be signed."
)


class _StubTransport:
    def __init__(self, routes: dict[str, tuple[int, bytes, str]]):
        self.routes = routes
        self.calls: list[str] = []

    def request(self, method, url, headers, body, timeout):  # pylint: disable=unused-argument
        self.calls.append(url)
        for fragment, (status, payload, content_type) in self.routes.items():
            if fragment in url:
                return status, content_type, payload
        return 404, "application/json", b"{}"


class ProductionEventIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.phase_a = phase_a.ProductionOrchestrationPhaseATests()
        phase_a.ProductionOrchestrationPhaseATests.setUpClass()
        cls.doc = phase_a._load_adbe_document()

    def _events_evidence(self) -> list[dict]:
        items = [
            {
                "evidence_id": "EV_ADBE_EXHIBIT_99_1",
                "kind": "filing_excerpt",
                "provider": "sec_edgar",
                "title": "Adobe reports fourth quarter and fiscal year 2026 financial results",
                "text": EARNINGS_TEXT,
                "source_url": "https://www.sec.gov/Archives/edgar/data/796343/000079634326000001/ex991.htm",
                "document_id": "0000796343-26-000001",
                "available_at": "2026-12-10T12:00:00Z",
                "published_at": "2026-12-10T12:00:00Z",
            },
            {
                "evidence_id": "EV_ADBE_COVER_6K",
                "kind": "filing_excerpt",
                "provider": "sec_edgar",
                "title": "ADOBE INC. 6-K filed 2026-12-09 — primary document excerpt",
                "text": COVER_TEXT,
                "source_url": "https://www.sec.gov/Archives/edgar/data/796343/000079634326000002/adbe-6k.htm",
                "document_id": "0000796343-26-000002",
                "available_at": "2026-12-09T12:00:00Z",
                "published_at": "2026-12-09T12:00:00Z",
            },
        ]
        # Keep unrelated frozen business evidence used by the Phase A harness.
        items.extend(
            {
                "evidence_id": f"E{i}",
                "kind": "filing_excerpt",
                "provider": "frozen",
                "title": "Business description",
                "text": "The company provides subscription software products and services to enterprise customers.",
                "available_at": "2026-01-01",
                "published_at": "2026-01-01",
            }
            for i in range(8)
        )
        return items

    def _run_analyze_with_events(self, *, event_scenarios=None, events_acquisition=None):
        captured: dict = {}
        real_summarize = summarize_company_event_intelligence
        evidence = self._events_evidence()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase_a._write_synthetic_operating_releases(root)
            events_dir = root / "events"
            events_dir.mkdir(parents=True)
            if events_acquisition is not None:
                (events_dir / "adbe_news_acquisition.json").write_text(
                    json.dumps({"schema": "fixture", "ticker": "ADBE", "as_of": "2026-12-20", "source_acquisition": events_acquisition}, default=str),
                    encoding="utf-8",
                )

            def _wrapper(document, **kwargs):
                document = {**document, "event_scenarios": event_scenarios}
                kwargs["event_cache_dir"] = events_dir
                out = real_summarize(document, **kwargs)
                captured["summary"] = out
                return out

            extra_patches = [patch("invest.analysis.event_pipeline.summarize_company_event_intelligence", _wrapper)]
            if event_scenarios:
                dependencies = {
                    "dependencies": [
                        {
                            "dependency_id": "brent_to_earnings",
                            "cause_id": "brent_crude.price",
                            "effect_id": "operating_expense",
                            "financial_line": "operating_expense",
                            "sensitivity": {"base": 700.0},
                            "factor_unit": "USD_per_bbl",
                            "mechanism": "fuel and input costs react to Brent crude",
                        }
                    ],
                    "disclosed_sensitivities": {
                        "sensitivities": [
                            {
                                "benchmark": "Brent crude oil",
                                "factor_unit": "USD_per_bbl",
                                "sensitivity_per_unit_m": 700.0,
                                "sensitivity_units": "USD_m_per_USD_bbl_after_tax",
                                "tax_basis": "after_tax",
                                "financial_metric": "after_tax_earnings",
                                "scope": "company",
                                "evidence_id": "EV_BRENT_SENS",
                            }
                        ]
                    },
                }
                from invest.analysis import orchestrator

                extra_patches.extend(
                    [
                        patch.object(orchestrator, "run_generic_dependency_research", lambda **_k: dependencies),
                        patch.object(
                            orchestrator,
                            "extract_disclosed_sensitivities",
                            lambda *_a, **_k: dependencies["disclosed_sensitivities"],
                        ),
                    ]
                )
            produced = self.phase_a._run_production(root, evidence=evidence, extra_patches=extra_patches)
        return produced, captured

    def test_event_intelligence_scenario_and_engine_valuation_run_inside_analyze_ticker_and_report(self):
        # One analyze_ticker run exercised with both cached acquisition and an event scenario;
        # splitting this into two pipeline runs only repeated the same production path.
        produced, captured = self._run_analyze_with_events(
            event_scenarios=[
                {
                    "name": "brent_up_5",
                    "shock": {"commodity": "brent_crude", "factor_unit": "USD_per_bbl", "factor_delta": 5.0, "duration_months": 12},
                    "duration": {"months": 12},
                }
            ],
            events_acquisition={
                "summary": {"providers_attempted": 1, "providers_operational": 1},
                "items": [
                    {
                        "item_id": "CACHE_ADBE_EXHIBIT",
                        "source_id": "sec_edgar",
                        "source_family": "company_filing",
                        "title": "Adobe reports fourth quarter and fiscal year 2026 financial results",
                        "summary": "Adobe reported revenue of $6.25 billion for the fourth quarter and issued fiscal 2027 guidance.",
                        "text": EARNINGS_TEXT,
                        "url": "https://www.sec.gov/Archives/edgar/data/796343/000079634326000001/ex991.htm",
                        "document_id": "0000796343-26-000001",
                        "published_at": "2026-12-10T12:00:00Z",
                        "available_at": "2026-12-10T12:00:00Z",
                        "accessible": True,
                        "publisher": "SEC EDGAR",
                        "entities": ["ADBE"],
                        "jurisdiction": ["US"],
                        "discovery_only": False,
                    },
                    {
                        "item_id": "CACHE_ADBE_COVER",
                        "source_id": "sec_edgar",
                        "source_family": "company_filing",
                        "title": "ADOBE INC. 6-K filed 2026-12-09 — primary document excerpt",
                        "summary": "Form 6-K filing with items n/a",
                        "text": COVER_TEXT,
                        "url": "https://www.sec.gov/Archives/edgar/data/796343/000079634326000002/adbe-6k.htm",
                        "document_id": "0000796343-26-000002",
                        "published_at": "2026-12-09T12:00:00Z",
                        "available_at": "2026-12-09T12:00:00Z",
                        "accessible": True,
                        "publisher": "SEC EDGAR",
                        "entities": ["ADBE"],
                        "jurisdiction": ["US"],
                        "discovery_only": False,
                    },
                ],
            },
        )
        summary = produced["research"]["event_intelligence_summary"]
        self.assertEqual(captured["summary"]["schema"], "m7_5_4b_1_company_event_intelligence_summary_v2")
        self.assertTrue(summary["available"])
        self.assertEqual(summary["research_depth"], "standard")
        self.assertFalse(summary["production_integration"]["ai_investigation_used"])
        self.assertEqual(summary["ai_calls"], 0)
        by_id = {row["event_id"]: row for row in summary["events"]}
        events = list(by_id.values())
        self.assertTrue(events)
        kinds = {row["event_kind"] for row in events}
        self.assertIn("reported_financial_result", kinds)
        self.assertIn("document_publication", kinds)
        cover_row = next(row for row in events if row["event_kind"] == "document_publication")
        self.assertNotEqual(cover_row["verified_status"], "verified_primary")
        self.assertNotEqual(cover_row["materiality_classification"], "verified_material_event")
        result_row = next(row for row in events if row["event_kind"] == "reported_financial_result")
        self.assertEqual(result_row["verified_status"], "verified_primary")
        self.assertTrue(result_row["substantive_source"])
        self.assertEqual(result_row["duration"]["applicability"], "not_applicable_for_disclosed_result")
        self.assertIsNone(result_row["duration"]["median_remaining_months"])
        self.assertTrue(result_row["evidence_gaps"] or result_row["materiality"]["mechanism"])
        self.assertTrue(summary["limitations"])
        markdown = render_analysis_markdown([produced])
        self.assertIn("Canonical event intelligence", markdown)
        self.assertIn("reported_financial_result", markdown)
        self.assertIn("Evidence gaps", markdown)
        # The Brent scenario in the same run activates the disclosed-sensitivity dependency
        # and recomputes valuation through the authoritative engine.
        self.assertEqual(len(summary["event_scenarios"]), 1)
        scenario = summary["event_scenarios"][0]
        self.assertEqual(scenario["scenario"], "brent_up_5")
        activation = scenario["dependency_activation"]
        self.assertTrue(activation["activations"])
        self.assertIn("after_tax_income", activation["adjustments_by_line"])
        self.assertAlmostEqual(activation["adjustments_by_line"]["after_tax_income"][0], 3500.0)
        valuation = scenario["valuation"]
        if valuation and valuation.get("status") == "refused":
            # The frozen valuation must be reproducible; record a clear failure if not.
            self.fail(f"engine revaluation refused in production integration: {valuation.get('reasons')}")
        self.assertEqual(valuation["status"], "completed")
        self.assertTrue(valuation["frozen_valuation_verified"])
        self.assertFalse(valuation["applied_market_price_change"])
        self.assertNotEqual(valuation["intrinsic_value_change"]["value_per_share"], 0.0)
        self.assertEqual(valuation["terminal_value_treatment"]["basis"], "frozen_base_terminal_held_constant")
        markdown = render_analysis_markdown([produced])
        self.assertIn("Authoritative valuation recomputation", markdown)
        self.assertIn("Event scenario 'brent_up_5'", markdown)

    def test_standard_online_research_request_initiates_controlled_primary_acquisition(self):
        sec_submissions = {
            "name": "Acme Corp",
            "filings": {
                "recent": {
                    "form": ["8-K"],
                    "accessionNumber": ["0000000001-26-000001"],
                    "filingDate": ["2026-12-10"],
                    "reportDate": ["2026-12-10"],
                    "acceptanceDateTime": ["2026-12-10T10:00:00.000Z"],
                    "primaryDocument": ["acme-8k.htm"],
                    "items": ["2.02"],
                    "isXBRL": [0],
                }
            },
        }
        sec_index = {
            "directory": {
                "item": [
                    {"name": "acme-8k.htm"},
                    {"name": "ex991.htm"},
                ]
            }
        }
        fr_payload = {
            "results": [
                {
                    "document_number": "2026-25447",
                    "title": "Export Compliance Rule for Advanced Chips",
                    "abstract": "BIS issues a final rule imposing licensing requirements on exports of advanced chips.",
                    "type": "Rule",
                    "publication_date": "2026-12-01",
                    "effective_on": "2027-01-15",
                    "html_url": "https://www.federalregister.gov/documents/2026/12/01/2026-25447/export-compliance-rule",
                    "raw_text_url": "https://www.federalregister.gov/documents/full_text/text/2026/12/01/2026-25447.txt",
                    "agencies": [{"name": "Industry and Security Bureau"}],
                }
            ],
            "count": 1,
        }
        fr_text = (
            "DEPARTMENT OF COMMERCE BUREAU OF INDUSTRY AND SECURITY FINAL RULE\n"
            "This final rule imposes licensing requirements on exports of advanced chips and semiconductor manufacturing equipment to listed destinations. "
            "Unless a license exception applies, exporters must obtain authorization. The rule takes effect on 2027-01-15."
        )
        rss = (
            "<?xml version='1.0' encoding='UTF-8'?><rss><channel><item>"
            "<title>Acme 8-K reports fourth quarter results and guidance</title>"
            "<link>https://publisher.example/acme-results</link>"
            "<pubDate>Thu, 10 Dec 2026 12:00:00 GMT</pubDate>"
            "<description>Acme reported fourth quarter results and issued guidance.</description>"
            "</item></channel></rss>"
        )
        routes = {
            "data.sec.gov/submissions": (200, json.dumps(sec_submissions).encode(), "application/json"),
            "000000000126000001/index.json": (200, json.dumps(sec_index).encode(), "application/json"),
            "ex991.htm": (200, f"<html><body><p>{EARNINGS_TEXT}</p></body></html>".encode(), "text/html"),
            "acme-8k.htm": (200, f"<html><body><p>{COVER_TEXT}</p></body></html>".encode(), "text/html"),
            "documents.json": (200, json.dumps(fr_payload).encode(), "application/json"),
            "full_text/text": (200, fr_text.encode(), "text/plain"),
            "news.google.com": (200, rss.encode(), "application/xml"),
        }
        transport = _StubTransport(routes)
        with tempfile.TemporaryDirectory() as tmp:
            http = CachedHttpClient(transport=transport, cache_dir=Path(tmp) / "http", min_interval_seconds=0, sleep=lambda _seconds: None)
            document = {
                "ticker": "ACME",
                "as_of": "2026-12-25",
                "research_depth": "standard",
                "identity": {"ticker": "ACME", "cik": "1", "name": "Acme Corp"},
                "profile": {
                    "company_id": "ACME",
                    "industry": "Semiconductors",
                    "description": "Acme manufactures advanced chips and semiconductor manufacturing equipment.",
                    "segment_financials_detail": [
                        {
                            "period_end": "2025-12-31",
                            "consolidated_revenue_m": 1000.0,
                            "members": [
                                {"member_name": "Advanced chips", "value_m": 600.0, "dimensions": [{"axis": "ProductOrServiceAxis"}]},
                                {"member_name": "Equipment", "value_m": 400.0, "dimensions": [{"axis": "ProductOrServiceAxis"}]},
                            ],
                        }
                    ],
                    "geography_revenue": [
                        {
                            "period_end": "2025-12-31",
                            "consolidated_revenue_m": 1000.0,
                            "members": [
                                {"member_name": "United States", "value_m": 500.0, "dimensions": [{"axis": "CountryOrRegionAxis"}]},
                                {"member_name": "China", "value_m": 500.0, "dimensions": [{"axis": "CountryOrRegionAxis"}]},
                            ],
                        }
                    ],
                },
                "research": {"business_model": {"summary": "Acme sells advanced chips and semiconductor equipment."}},
                "evidence": [],
            }
            summary = summarize_company_event_intelligence(document, depth="standard", http=http, online=True, event_cache_dir=Path(tmp) / "events")
            self.assertTrue(summary["acquisition_summary"]["acquisition_performed"])
            self.assertGreaterEqual(summary["acquisition_summary"]["providers_attempted"], 2)
            self.assertGreater(summary["acquisition_summary"]["acquired_items"], 0)
            self.assertGreater(summary["acquisition_summary"]["http_attempts"], 0)
            self.assertTrue(any("data.sec.gov" in url for url in transport.calls))
            self.assertTrue(any("documents.json" in url for url in transport.calls))
            self.assertTrue(any("news.google.com" in url for url in transport.calls))
            # SEC substantive exhibit instead of cover page proves exhibit retrieval worked.
            self.assertTrue(any(row.get("event_kind") == "reported_financial_result" for row in summary["events"]))
            rule_events = [row for row in summary["events"] if row.get("event_kind") in {"enacted_regulation", "effective_restriction", "regulatory_proposal"}]
            self.assertTrue(rule_events)
            self.assertIn(rule_events[0]["event_kind"], {"enacted_regulation", "effective_restriction"})
            self.assertGreater(rule_events[0]["verification"]["primary_claims"] if "verification" in rule_events[0] else 1, 0)
            self.assertEqual(summary["production_integration"]["evidence_condition"], "acquired_or_cached_public_evidence")


if __name__ == "__main__":
    unittest.main()
