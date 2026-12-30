"""Offline coverage of bounded R9 orchestrator wiring."""

import unittest
from copy import deepcopy
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

from invest.analysis.news import assess_news_evidence
from invest.analysis.orchestrator import _acquire_news_rss, _check_adversarial_disclosure, _news_items_from_evidence, _run_r9_research_loop

from .test_bounded_guidance_extraction import _deterministic_guidance, _original_record, _revised_record, _revised_revenue_fact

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

    def test_partial_deterministic_guidance_does_not_hide_primary_revision(self):
        class FakeAI:
            calls = 0

            def chat_json(self, role, _system, _user, **_kwargs):
                self.calls += 1
                if role != "guidance_extraction":
                    raise AssertionError(role)
                return {"candidate_facts": [_revised_revenue_fact()]}

        guidance = _deterministic_guidance()
        state = {"company_id": "ADBE", "guidance": deepcopy(guidance)}
        store = {"evidence": [_original_record(), _revised_record()]}
        client = FakeAI()
        with (
            patch("invest.analysis.orchestrator.build_structured_guidance", return_value=guidance),
            patch("invest.analysis.orchestrator.offline_mode_requested", return_value=False),
        ):
            _run_r9_research_loop(
                depth="standard", state=state, as_of=datetime(2026, 3, 20, tzinfo=UTC),
                acquisition=store, identity={"company_id": "ADBE"},
                financial_package={"reporting_currency": "USD"}, ai_client=client,
            )
        self.assertEqual(client.calls, 1)
        self.assertFalse(state["guidance_extraction"]["forecast_adoption"])
        revenue = next(row for row in state["guidance"]["commitments"] if row["metric"] == "revenue")
        self.assertEqual(revenue["original_low"], 54000.0)
        self.assertEqual(revenue["revisions"][0]["low"], 55500.0)

    def test_forecast_disclosure_revalidates_once_without_changing_assumptions(self):
        existing = {"evidence_id": "old"}
        fresh = {"evidence_id": "new"}
        evidence = [existing]
        evidence_by_id = {"old": existing}
        challenges = [{"evidence_ids": ["old"]}, {"evidence_ids": ["other"]}]
        adversarial = {"ok": True, "material_challenges": challenges, "validation": {}}
        assumptions = [{"metric": "capex_pct_revenue", "values": [0.05]}]
        check = {
            "revalidate_once": True,
            "evidence_disposition": "decisive_contradiction",
            "verified_evidence": [existing, fresh],
            "selected_challenge": {"challenge_index": 0},
        }
        with (
            patch("invest.analysis.orchestrator.run_forecast_challenge_evidence_check", return_value=check),
            patch("invest.analysis.orchestrator.validate_adversarial_review", return_value={"challenges": []}) as validate,
        ):
            _check_adversarial_disclosure(
                adversarial, ai_client=object(), assumptions=assumptions, evidence=evidence,
                evidence_by_id=evidence_by_id, profile={"company_id": "acme"},
                identity={**IDENTITY, "cik": "42"}, economic_validation={}, http=object(), as_of=AS_OF,
            )
        validate.assert_called_once()
        self.assertEqual(validate.call_args.args[0]["material_challenges"], [{"evidence_ids": ["old", "new"]}, challenges[1]])
        self.assertEqual(challenges[0]["evidence_ids"], ["old"])
        self.assertIs(validate.call_args.kwargs["assumptions"], assumptions)
        self.assertEqual(evidence, [existing, fresh])
        self.assertTrue(adversarial["disclosure_check"]["revalidated"])


if __name__ == "__main__":
    unittest.main()
