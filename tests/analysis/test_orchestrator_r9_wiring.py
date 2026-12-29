"""Offline coverage of bounded R9 orchestrator wiring."""

import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

from invest.analysis.news import assess_news_evidence
from invest.analysis.orchestrator import _acquire_news_rss, _news_items_from_evidence, _run_r9_research_loop

AS_OF = datetime(2026, 6, 1, tzinfo=UTC)
IDENTITY = {"name": "Acme Corporation", "ticker": "ACME", "company_id": "acme"}
BUDGET = {"remaining_http_requests": 1, "remaining_document_bytes": 100000}
RSS = (
    b"<rss><channel><item><title>Acme Corporation reports earnings</title><link>https://example.com/a</link>"
    b"<pubDate>Mon, 25 May 2026 12:00:00 GMT</pubDate><description>Results announced</description>"
    b"<source>Example</source></item><item><title>Acme Corporation future news</title>"
    b"<link>https://example.com/b</link><pubDate>Tue, 02 Jun 2026 12:00:00 GMT</pubDate></item></channel></rss>"
)


class FakeHttp:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0

    def get(self, url, *, provider):
        self.calls += 1
        assert provider == "news_rss"
        if self.fail:
            raise OSError("offline")
        return SimpleNamespace(status=200, body=RSS, url=url)


class WiringTests(unittest.TestCase):
    def test_news_point_in_time_and_loop(self):
        http = FakeHttp()
        result = _acquire_news_rss(http=http, identity=IDENTITY, market={}, evidence=[], as_of=AS_OF, depth="standard", budget=BUDGET)
        self.assertEqual(len(result["evidence"]), 1)
        self.assertFalse(result["evidence"][0]["numeric_use_allowed"])
        assessment = assess_news_evidence(items=_news_items_from_evidence(result["evidence"], "acme"), identity=IDENTITY, as_of=AS_OF)
        self.assertTrue(assessment["events"])
        store = {"evidence": []}
        state = {"company_id": "acme", "news": {"items": []}}
        artifact = _run_r9_research_loop(depth="standard", state=state, as_of=AS_OF, acquisition=store, http=http, identity=IDENTITY)
        self.assertEqual(artifact["attempted"][0]["stage"], "news")
        self.assertTrue(artifact["attempted"][0]["resolved"])
        self.assertEqual(len(store["evidence"]), 1)

    def test_error_recorded_and_limited(self):
        state = {"news": {"items": []}}
        artifact = _run_r9_research_loop(depth="standard", state=state, as_of=AS_OF, acquisition={"evidence": []}, http=FakeHttp(True), identity=IDENTITY)
        self.assertIn("offline", artifact["attempted"][0]["error"])
        self.assertTrue(any("offline" in note for note in state["news"]["limitations"]))

    def test_deterministic_adapters_and_dependency_no_ai(self):
        state = {"guidance": {"available": False}, "classification": {"ambiguity": {"status": "material_conflict"}}, "dependencies": {}}
        guidance = {"available": True, "by_metric": {}}
        with patch("invest.analysis.orchestrator.build_structured_guidance", return_value=guidance):
            first = _run_r9_research_loop(depth="standard", state=state, as_of=AS_OF, acquisition={"evidence": []}, identity=IDENTITY)
            second = _run_r9_research_loop(
                depth="standard",
                state={"guidance": {"available": False}, "classification": {"ambiguity": {"status": "material_conflict"}}, "dependencies": {}},
                as_of=AS_OF,
                acquisition={"evidence": []},
                identity=IDENTITY,
            )
        self.assertEqual(first, second)
        attempts = {row["stage"]: row for row in first["attempted"]}
        self.assertTrue(attempts["guidance"]["resolved"])
        self.assertFalse(attempts["classification"]["resolved"])
        # WP5: deterministic dependencies callback (no AI) yields a typed refusal when no
        # quantitative evidence row matches an unquantified edge.
        self.assertFalse(attempts["dependencies"]["resolved"])
        self.assertIn("deterministic_dependencies_no_quantitative_evidence", attempts["dependencies"]["error"])


if __name__ == "__main__":
    unittest.main()
