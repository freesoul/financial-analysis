"""Tests for event source routing, entitlements, rights and claim-dependent quality (7.5.4B)."""
# pylint: disable=missing-class-docstring,missing-function-docstring,import-outside-toplevel,line-too-long,too-many-lines,too-many-public-methods,too-many-locals,too-many-statements,unused-variable,invalid-name
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from invest.analysis.event_sources import (
    CLAIM_CLASSES,
    ENTITLEMENT_STATUSES,
    SOURCE_CATALOG,
    acquire_ecb_releases,
    acquire_federal_register_documents,
    acquire_federal_reserve_releases,
    acquire_finnhub_company_news,
    acquire_fred_series_points,
    acquire_gdelt_documents,
    acquire_google_news_rss,
    acquire_sec_company_events,
    acquire_source_bundle,
    assess_claim,
    classify_claim,
    get_source,
    probe_source_entitlements,
    redact_url_secrets,
    route_sources,
    upgrade_evidence_status,
    validate_source_item,
)
from invest.data.http import CachedHttpClient, OfflineViolation


class StubTransport:
    """Deterministic HTTP stub keyed by URL substring."""

    def __init__(self, routes: dict[str, tuple[int, bytes, str]]):
        self.routes = routes
        self.calls: list[str] = []

    def request(self, method, url, headers, body, timeout):  # pylint: disable=unused-argument
        self.calls.append(url)
        for fragment, (status, payload, content_type) in self.routes.items():
            if fragment in url:
                return status, content_type, payload
        return 404, "application/json", b"{}"


def _client(transport, cache_dir=None):
    # Stub transport: no real backoff/rate-limit waiting is needed for retry-count semantics.
    return CachedHttpClient(transport=transport, cache_dir=Path(cache_dir) if cache_dir else None, min_interval_seconds=0, sleep=lambda _seconds: None)


class SourceCatalogTests(unittest.TestCase):
    def test_catalog_has_required_families_and_rights(self):
        families = {entry["family"] for entry in SOURCE_CATALOG.values()}
        for expected in (
            "official_corporate",
            "official_government",
            "monetary_macro",
            "commodities_energy",
            "global_news_discovery",
            "financial_news_provider",
            "geopolitical_datasets",
        ):
            self.assertIn(expected, families)
        for source_id in SOURCE_CATALOG:
            descriptor = get_source(source_id)
            self.assertTrue(descriptor["rights"]["personal_research"])
            self.assertFalse(descriptor["rights"]["commercial_redistribution"])
            self.assertTrue(descriptor["rights"]["attribution_required"])
            self.assertTrue(descriptor["limitations"])

    def test_global_discovery_sources_are_not_primary_evidence(self):
        for source_id in ("gdelt", "google_news_rss"):
            descriptor = get_source(source_id)
            self.assertEqual(descriptor["tier"], "D")
            self.assertIn("verification", descriptor["not_authoritative_for"])
            assessment = assess_claim(source_id=source_id, claim={"claim_type": "verified_fact", "numeric": True}, text="Company revenue grew 25%", accessible=True)
            self.assertEqual(assessment["evidence_status"], "event_reported")
            self.assertFalse(assessment["quantitative_use_allowed"])
            self.assertTrue(assessment["material_quantitative_claim_rejected"])
        # Even a tier-A source cannot support a headline-only material numeric claim.
        headline = assess_claim(source_id="sec_edgar", claim={"claim_type": "verified_fact", "numeric": True}, text="Company revenue grew 25%", accessible=False)
        self.assertFalse(headline["quantitative_use_allowed"])
        self.assertTrue(headline["material_quantitative_claim_rejected"])
        self.assertEqual(headline["recommended_use"], "discovery_lead_only")

    def test_primary_sources_keep_claim_specific_authority(self):
        sec = assess_claim(
            source_id="sec_edgar",
            claim={"claim_type": "official_statement", "locator": "https://www.sec.gov/Archives/edgar/data/1/0001/8-k.htm"},
            text="Company announced an acquisition.",
            source_url="https://www.sec.gov/Archives/edgar/data/1/0001/8-k.htm",
            accessible=True,
        )
        self.assertEqual(sec["source_tier"], "A")
        self.assertEqual(sec["evidence_status"], "announcement_verified")
        self.assertTrue(sec["quantitative_use_allowed"])
        self.assertIn("not_independent_competitive_assessment", sec["reason"])
        self_assertion = assess_claim(
            source_id="issuer_ir",
            claim={"claim_type": "management_expectation", "statement_kind": "future_competitive_self_assessment", "locator": "https://example.com/ir/release"},
            text="We expect to gain significant market share.",
            accessible=True,
        )
        self.assertNotEqual(self_assertion["source_tier"], "A")

    def test_rumor_allegation_and_management_expectation_classification(self):
        self.assertEqual(classify_claim("public_publisher_rss", text="Reportedly the company may acquire a rival"), "rumor")
        self.assertEqual(classify_claim("federal_register", claim={"official_document": True}, text="Final rule enacted"), "verified_fact")
        self.assertEqual(classify_claim("sec_edgar", text="We expect full-year revenue growth of 5%"), "management_expectation")
        self.assertEqual(classify_claim("finnhub", text="Analyst upgrades stock and raises price target"), "analyst_interpretation")
        self.assertIn(classify_claim("google_news_rss", text="Something happened"), CLAIM_CLASSES)
        # The evidence-status ladder only advances with explicit evidence.
        self.assertEqual(upgrade_evidence_status("event_reported", {}), "event_reported")
        self.assertEqual(upgrade_evidence_status("event_reported", {"announcement_verified": True}), "announcement_verified")
        self.assertEqual(upgrade_evidence_status("announcement_verified", {"consequence_hypothesized": True}), "economic_consequence_hypothesized")
        self.assertEqual(upgrade_evidence_status("economic_consequence_supported", {"announcement_verified": True}), "economic_consequence_supported")
        self.assertEqual(upgrade_evidence_status("announcement_verified", {"quantitative_impact_verified": True}), "quantitative_impact_verified")

    def test_routes_prefer_company_primary_then_discovery(self):
        routes = route_sources(company_specific=True, regions=["US"], limit=40)
        ids = [route["source_id"] for route in routes]
        self.assertLess(ids.index("sec_edgar"), ids.index("gdelt"))
        self.assertLess(ids.index("federal_register"), ids.index("finnhub"))
        self.assertTrue(all(route["rights_class"] != "discovery_only" for route in routes[:3]))


class SourceAcquisitionTests(unittest.TestCase):
    def test_gdelt_429_is_rate_limited_and_isolated(self):
        transport = StubTransport({"api.gdeltproject.org": (429, b"", "text/plain"), "www.federalregister.gov": (200, json.dumps({"count": 0, "results": []}).encode(), "application/json")})
        http = _client(transport)
        bundle = acquire_source_bundle(http=http, requests=[{"source_id": "gdelt", "query": "test"}, {"source_id": "federal_register", "query": "test"}], as_of="2026-12-25")
        statuses = {row["source_id"]: row["status"] for row in bundle["results"]}
        self.assertEqual(statuses["gdelt"], "rate_limited")
        self.assertEqual(statuses["federal_register"], "insufficient_coverage")
        self.assertEqual(bundle["summary"]["providers_attempted"], 2)

    def test_google_news_rss_parsing_is_discovery_only(self):
        rss = (
            b"<rss><channel><item><title>Acme announces plant</title><link>https://publisher.example/acme</link>"
            b"<description>Acme said it will build a plant.</description><source>Publisher</source>"
            b"<pubDate>Mon, 01 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>"
        )
        transport = StubTransport({"news.google.com": (200, rss, "application/rss+xml")})
        result = acquire_google_news_rss(http=_client(transport), query="Acme", as_of="2026-12-25")
        self.assertEqual(result["status"], "operational")
        self.assertEqual(len(result["items"]), 1)
        item = result["items"][0]
        self.assertTrue(item["discovery_only"])
        self.assertEqual(item["quality"]["source_quality"]["recommended_use"], "discovery_lead_only")

    def test_federal_register_parses_stage_and_effective_date(self):
        payload = {
            "count": 1,
            "results": [
                {
                    "title": "Semiconductor Export Controls",
                    "type": "Proposed Rule",
                    "publication_date": "2026-12-01",
                    "effective_on": None,
                    "document_number": "2026-12345",
                    "html_url": "https://www.federalregister.gov/d/2026-12345",
                    "abstract": "Proposed amendments to export controls.",
                    "agencies": [{"name": "Bureau of Industry and Security"}],
                    "citation": "91 FR 1234",
                }
            ],
        }
        transport = StubTransport({"www.federalregister.gov": (200, json.dumps(payload).encode(), "application/json")})
        result = acquire_federal_register_documents(http=_client(transport), query="semiconductors", as_of="2026-12-25")
        self.assertEqual(result["status"], "operational")
        item = result["items"][0]
        self.assertEqual(item["metadata"]["lifecycle_stage"], "proposed")
        self.assertEqual(item["source_id"], "federal_register")
        self.assertFalse(item["discovery_only"])
        self.assertEqual(item["quality"]["evidence_status"], "announcement_verified")

    def test_sec_submissions_parses_recent_filings(self):
        payload = {
            "name": "Acme Corp",
            "filings": {
                "recent": {
                    "form": ["8-K", "10-Q"],
                    "accessionNumber": ["0000000001-26-000001", "0000000001-26-000002"],
                    "filingDate": ["2026-12-01", "2026-11-01"],
                    "reportDate": ["2026-12-01", None],
                    "acceptanceDateTime": ["2026-12-01T10:00:00.000Z", "2026-11-01T09:00:00.000Z"],
                    "primaryDocument": ["acme-8k.htm", "acme-10q.htm"],
                    "items": ["2.01", ""],
                    "isXBRL": [0, 1],
                }
            },
        }
        transport = StubTransport({"data.sec.gov/submissions": (200, json.dumps(payload).encode(), "application/json")})
        result = acquire_sec_company_events(http=_client(transport), cik="1", as_of="2026-12-25", days=60)
        self.assertEqual(result["status"], "operational")
        self.assertEqual(result["items"][0]["document_id"], "0000000001-26-000001")
        self.assertEqual(result["items"][0]["metadata"]["form"], "8-K")
        self.assertFalse(result["items"][0]["accessible"])
        self.assertTrue(result["items"][0]["metadata"]["metadata_only"])

    def test_credentials_are_redacted_from_acquisition_provenance(self):
        payload = [{"headline": "Test", "url": "https://publisher.example/a", "datetime": 1798134912, "source": "Yahoo", "summary": "s", "id": 1}]
        transport = StubTransport({"finnhub.io": (200, json.dumps(payload).encode(), "application/json")})
        result = acquire_finnhub_company_news(http=_client(transport), symbol="AAPL", from_date="2026-12-01", to_date="2026-12-25", token="sk-secret-token-value")
        self.assertEqual(result["status"], "operational")
        self.assertNotIn("sk-secret-token-value", json.dumps(result))
        import urllib.parse

        self.assertIn("[REDACTED]", urllib.parse.unquote(result.get("request_url") or ""))
        self.assertEqual(redact_url_secrets("https://x.test/a?api_key=secret&q=1"), "https://x.test/a?api_key=%5BREDACTED%5D&q=1")

    def test_finnhub_requires_credentials_and_records_entitlement_failure(self):
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("FINNHUB_API_KEY", None)
            without = acquire_finnhub_company_news(http=_client(StubTransport({})), symbol="AAPL", from_date="2026-12-01", to_date="2026-12-25", token=None)
        self.assertEqual(without["status"], "unavailable_credentials")
        transport = StubTransport({"finnhub.io": (403, b'{"error":"forbidden"}', "application/json")})
        denied = acquire_finnhub_company_news(http=_client(transport), symbol="AAPL", from_date="2026-12-01", to_date="2026-12-25", token="test")
        self.assertEqual(denied["status"], "missing_entitlement")

    def test_fred_points_include_vintage_metadata(self):
        payload = {"observations": [{"date": "2026-12-01", "value": "78.5", "realtime_start": "2026-12-02", "realtime_end": "2026-12-25"}]}
        transport = StubTransport({"api.stlouisfed.org": (200, json.dumps(payload).encode(), "application/json")})
        result = acquire_fred_series_points(http=_client(transport), series_id="DCOILBRENTEU", api_key="test")
        self.assertEqual(result["status"], "operational")
        self.assertEqual(result["observations"][0]["realtime_start"], "2026-12-02")

    def test_federal_reserve_feed_parses(self):
        feed = (
            b"<rss><channel><item><title>Federal Reserve issues FOMC statement</title>"
            b"<link>https://www.federalreserve.gov/newsevents/pressreleases/monetary20261201a.htm</link>"
            b"<description>Decision.</description><pubDate>Tue, 01 Dec 2026 19:00:00 GMT</pubDate></item></channel></rss>"
        )
        transport = StubTransport({"www.federalreserve.gov": (200, feed, "application/rss+xml"), "www.ecb.europa.eu": (200, feed, "application/rss+xml")})
        fed = acquire_federal_reserve_releases(http=_client(transport), as_of="2026-12-25")
        ecb = acquire_ecb_releases(http=_client(transport), as_of="2026-12-25")
        self.assertEqual(fed["status"], "operational")
        self.assertEqual(ecb["status"], "operational")
        self.assertEqual(fed["items"][0]["source_id"], "federal_reserve")

    def test_entitlement_probe_classifies_statuses_without_invalidating_others(self):
        transport = StubTransport(
            {
                "data.sec.gov/submissions": (200, b'{"name":"Acme"}', "application/json"),
                "www.federalregister.gov": (403, b"{}", "application/json"),
                "www.federalreserve.gov": (500, b"", "text/plain"),
                "api.gdeltproject.org": (429, b"", "text/plain"),
            }
        )
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {"SEC_USER_AGENT_CONTACT": "research@example.com"}):
            result = probe_source_entitlements(http=_client(transport), source_ids=["sec_edgar", "federal_register", "federal_reserve", "gdelt", "eia", "acmedoesnotexist"])
        self.assertEqual(result["sources"]["sec_edgar"]["status"], "operational")
        self.assertEqual(result["sources"]["federal_register"]["status"], "missing_entitlement")
        self.assertEqual(result["sources"]["federal_reserve"]["status"], "temporary_provider_failure")
        self.assertEqual(result["sources"]["gdelt"]["status"], "rate_limited")
        for status in result["sources"].values():
            self.assertIn(status["status"], ENTITLEMENT_STATUSES)
        self.assertTrue(result["provider_failure_isolated"])

    def test_offline_http_cache_miss_raises_explicitly(self):
        with tempfile.TemporaryDirectory() as tmp:
            from invest.data.http import OfflineTransport

            offline = CachedHttpClient(transport=OfflineTransport(), cache_dir=Path(tmp), min_interval_seconds=0)
            with self.assertRaises(OfflineViolation):
                acquire_gdelt_documents(http=offline, query="test", as_of="2026-12-25")
            with self.assertRaises(OfflineViolation):
                acquire_source_bundle(http=offline, requests=[{"source_id": "gdelt", "query": "test"}], as_of="2026-12-25")

    def test_validate_source_item_requires_locator_and_cannot_promote_rumor(self):
        validated = validate_source_item(
            {
                "source_id": "public_publisher_rss",
                "title": "Reportedly company may cut jobs",
                "summary": "Sources say layoffs are possible.",
                "url": "https://publisher.example/story",
                "accessible": False,
            }
        )
        self.assertEqual(validated["claim_type"], "rumor")
        self.assertNotEqual(validated["numeric_use_allowed"], True)
        self.assertEqual(validated["source_quality"]["source_tier"], "D")


if __name__ == "__main__":
    unittest.main()
