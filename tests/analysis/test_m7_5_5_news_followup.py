"""Milestone 7.5.5 WP1.3/WP1.4: bounded material-lead follow-up and residual event-quality fixes.

Offline and deterministic throughout: synthetic evidence pools and fake HTTP/executor doubles
only. The five-lead reevaluation reads the tracked frozen benchmark (labels are asserted
unchanged) and the cached evidence items embedded in it; nothing is fabricated.
"""

# pylint: disable=too-many-lines,line-too-long,too-many-public-methods,too-many-statements

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from invest.analysis.event_duration import assess_event_duration
from invest.analysis.event_intelligence import company_context
from invest.analysis.event_registry import EventRegistry, event_timeline
from invest.analysis.event_understanding import assess_financial_materiality
from invest.analysis.news import (
    FOLLOWUP_FAILURE_REASONS,
    FOLLOWUP_OUTCOME_STATUSES,
    accessible_evidence_pool_from_cases,
    assess_news_evidence,
    follow_up_material_lead,
    reevaluate_material_leads,
)
from invest.data.http import OfflineViolation

AS_OF = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
IDENTITY = {"company_id": "acme", "name": "Acme Corp", "tickers": ["ACME"], "website": "https://www.acme.com"}
ROOT = Path(__file__).resolve().parents[2]


def _rss(title: str, *, published: str = "2026-11-30T10:00:00Z") -> dict:
    return {
        "title": title,
        "summary": title,
        "publisher": "Google News",
        "url": "https://news.google.com/rss/articles/acme-1",
        "published": published,
        "kind": "news_headline",
        "provider": "Public RSS (Google News)",
        "evidence_id": "RSS_ACME_1",
        "accessible": False,
    }


def _discovery_lead(title: str = "Acme Corp wins major defense contract") -> dict:
    return assess_news_evidence(items=[_rss(title)], identity=IDENTITY, as_of=AS_OF)["events"][0]


def _primary(
    *,
    title: str = "Acme Corp wins major defense contract",
    published: str = "2026-11-30T09:00:00Z",
    accessible: bool = True,
    publisher: str = "SEC EDGAR",
    url: str = "https://www.sec.gov/Archives/edgar/data/1/acme8k.htm",
    kind: str = "sec_filing",
    text: str | None = None,
    evidence_id: str = "PRIMARY_ACME_1",
) -> dict:
    return {
        "evidence_id": evidence_id,
        "kind": kind,
        "title": title,
        "text": text if text is not None else f"{title}. Acme Corp announced it won a major defense contract.",
        "publisher": publisher,
        "url": url,
        "published": published,
        "accessible": accessible,
        "source_id": "sec_edgar" if publisher == "SEC EDGAR" else "finnhub",
    }


class _FakeHttp:
    """Minimal HTTP double returning canned SEC submissions or raising OfflineViolation."""

    def __init__(self, *, offline: bool = False, submissions_empty: bool = False):
        self.offline = offline
        self.submissions_empty = submissions_empty
        self.calls: list[str] = []

    def get(self, url, **_kwargs):
        self.calls.append(url)
        if self.offline:
            raise OfflineViolation(f"offline: external request blocked: GET {url}")
        body = json.dumps({"cik": "0000000001", "name": "Acme Corp", "filings": {"recent": {"form": [], "accessionNumber": []}}})

        class _Response:
            status = 200

            def __init__(self):
                self.body = body.encode("utf-8")

            def json(self):
                return json.loads(self.body)

            def text(self):
                return self.body.decode("utf-8")

        return _Response()


class _FakeExecutor:
    def __init__(self, response):
        self.response = response
        self.calls: list[dict] = []

    def execute(self, requests, catalog, *, as_of, company_id=None):
        self.calls.append({"requests": requests, "catalog": catalog, "as_of": as_of, "company_id": company_id})
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class MaterialLeadFollowupTests(unittest.TestCase):
    def test_outcome_ladder_distinguishes_every_status(self):
        # Headline only: identified, attempted (no routes -> not attempted), insufficient.
        lead = _discovery_lead()
        bare = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, offline=True, max_attempts=0)
        self.assertEqual(bare["outcome_status"], "insufficient_evidence")
        self.assertTrue(bare["ladder"]["lead_identified"])
        self.assertFalse(bare["ladder"]["verification_attempted"])
        self.assertIn("missing_source_routing", bare["failure_reasons"])

        # Validated primary document: retrieved + confirmed for a material lead.
        confirmed = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, primary_evidence=[_primary()], offline=True)
        self.assertEqual(confirmed["outcome_status"], "material_development_confirmed")
        self.assertTrue(confirmed["ladder"]["primary_evidence_retrieved"])
        self.assertTrue(confirmed["ladder"]["verification_attempted"])
        self.assertEqual(confirmed["evidence_ids"], ["PRIMARY_ACME_1"])

        # Primary retrieved for a non-material lead: retrieved, not confirmed.
        routine_lead = {
            "event_key": "EV_ROUTINE",
            "what_when": {"what": "Acme Corp publishes routine update", "when": "2026-11-30"},
            "verdict": "discovery_only",
            "relevance": "contextual",
            "sources": [],
        }
        routine_pool = [_primary(title="Acme Corp publishes routine update", text="Acme Corp publishes routine update. Acme Corp published a routine administrative update.")]
        retrieved = follow_up_material_lead(lead=routine_lead, identity=IDENTITY, as_of=AS_OF, primary_evidence=routine_pool, offline=True)
        self.assertEqual(retrieved["outcome_status"], "primary_evidence_retrieved")
        self.assertFalse(retrieved["ladder"]["material_development_confirmed"])

        # Accessible tier-1 reporting only: corroboration without primary confirmation.
        tier1 = _primary(publisher="Reuters", url="https://www.reuters.com/business/acme-contract", kind="article", evidence_id="TIER1_ACME_1")
        corroborated = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, corroborating_evidence=[tier1], offline=True)
        self.assertEqual(corroborated["outcome_status"], "independent_corroboration_obtained")
        self.assertTrue(corroborated["ladder"]["independent_corroboration_obtained"])
        self.assertFalse(corroborated["ladder"]["primary_evidence_retrieved"])

        # Validated denial: contradicted, never confirmed.
        denial = _primary(text="Acme Corp wins major defense contract. Acme Corp denies the report and states it is false.")
        contradicted = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, primary_evidence=[denial], offline=True)
        self.assertEqual(contradicted["outcome_status"], "claim_contradicted")
        self.assertTrue(contradicted["ladder"]["claim_contradicted"])
        self.assertFalse(contradicted["ladder"]["material_development_confirmed"])

        # Offline cache miss through a primary route: access restricted, not insufficient-by-default.
        offline_http = _FakeHttp(offline=True)
        restricted = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, http=offline_http, cik="0000000001", offline=True)
        self.assertEqual(restricted["outcome_status"], "access_restricted")
        self.assertTrue(restricted["ladder"]["access_restricted"])
        self.assertIn("accessible_but_not_acquired", restricted["failure_reasons"])

        attained = (
            set(bare["statuses_attained"])
            | set(confirmed["statuses_attained"])
            | set(retrieved["statuses_attained"])
            | set(corroborated["statuses_attained"])
            | set(contradicted["statuses_attained"])
            | set(restricted["statuses_attained"])
        )
        self.assertEqual(attained, set(FOLLOWUP_OUTCOME_STATUSES))

    def test_headline_is_never_auto_promoted_and_primary_requires_validation(self):
        lead = _discovery_lead()
        original = copy.deepcopy(lead)
        # No evidence at all.
        result = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, offline=True)
        self.assertEqual(result["outcome_status"], "insufficient_evidence")
        self.assertIsNone(result["upgraded_event"])
        self.assertFalse(result["promoted"])
        self.assertFalse(result["numeric_use_allowed"])
        # Inaccessible primary copy.
        inaccessible = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, primary_evidence=[_primary(accessible=False)], offline=True)
        self.assertEqual(inaccessible["outcome_status"], "insufficient_evidence")
        self.assertFalse(inaccessible["promoted"])
        # Primary published after as_of.
        future = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, primary_evidence=[_primary(published="2026-12-05T09:00:00Z")], offline=True)
        self.assertEqual(future["outcome_status"], "insufficient_evidence")
        self.assertTrue(any(row["reason"] == "published_after_as_of" for row in future["attempts"]))
        # Wrong issuer.
        wrong = _primary(
            title="Beta Dynamics wins major defense contract",
            text="Beta Dynamics wins major defense contract. Beta Dynamics announced a contract.",
            url="https://www.sec.gov/Archives/edgar/data/2/beta.htm",
        )
        wrong_result = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, primary_evidence=[wrong], offline=True)
        self.assertNotEqual(wrong_result["outcome_status"], "material_development_confirmed")
        self.assertFalse(wrong_result["promoted"])
        # Only the validated accessible primary upgrades, and the input lead is not mutated.
        confirmed = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, primary_evidence=[_primary()], offline=True)
        self.assertTrue(confirmed["promoted"])
        self.assertEqual(confirmed["upgraded_event"]["verdict"], "verified_event")
        self.assertEqual(lead, original)

    def test_followup_is_bounded_idempotent_and_executor_once(self):
        lead = _discovery_lead()
        executor = _FakeExecutor(
            {
                "evidence": [
                    {
                        "evidence_id": "EXEC_TIER1_1",
                        "kind": "article",
                        "title": "Acme Corp wins major defense contract",
                        "text": "Acme Corp wins major defense contract. Acme Corp won the contract.",
                        "publisher": "Reuters",
                        "source_url": "https://www.reuters.com/business/acme-contract-exec",
                        "metadata": {"published": "2026-11-30T11:00:00Z"},
                    }
                ]
            }
        )
        first = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, executor=executor, catalog={"companies": {}}, offline=True)
        second = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, executor=_FakeExecutor({"evidence": []}), catalog={"companies": {}}, offline=True)
        self.assertEqual(first["outcome_status"], "independent_corroboration_obtained")
        self.assertEqual(len(executor.calls), 1)
        self.assertEqual(executor.calls[0]["requests"][0]["max_items"], 4)
        self.assertEqual(second["outcome_status"], "insufficient_evidence")
        repeat_a = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, primary_evidence=[_primary()], offline=True)
        repeat_b = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, primary_evidence=[_primary()], offline=True)
        self.assertEqual(repeat_a, repeat_b)

    def test_offline_cache_only_and_failure_reason_distinctions(self):
        lead = _discovery_lead()
        # Cached pool works offline with no HTTP at all.
        cached = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, primary_evidence=[_primary()], offline=True, http=None)
        self.assertEqual(cached["outcome_status"], "material_development_confirmed")
        self.assertTrue(cached["offline"])
        # Cache-backed HTTP raising OfflineViolation is recorded, never retried live.
        offline_http = _FakeHttp(offline=True)
        miss = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, http=offline_http, cik="0000000001", offline=True)
        self.assertEqual(miss["primary_failure_reason"], "accessible_but_not_acquired")
        self.assertEqual(len(offline_http.calls), 1)
        self.assertTrue(any(row["status"] == "offline_cache_miss" for row in miss["attempts"]))
        # Operational SEC search with no filings: genuinely unavailable in the searched route.
        searched = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, http=_FakeHttp(submissions_empty=True), cik="0000000001", offline=True)
        self.assertEqual(searched["outcome_status"], "insufficient_evidence")
        self.assertEqual(searched["primary_failure_reason"], "genuinely_unavailable")
        # Verified issuer-IR URL outside the primary allowlist: publisher access limitation.
        limited = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, http=_FakeHttp(), issuer_ir_url="https://ir.acme.com/news/release", offline=True)
        self.assertEqual(limited["outcome_status"], "access_restricted")
        self.assertIn("publisher_access_limitation", limited["failure_reasons"])
        # Unverified IR URL is refused before any fetch.
        unverified_http = _FakeHttp()
        unverified = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, http=unverified_http, issuer_ir_url="https://evil.example/ir/release", offline=True)
        self.assertTrue(any(row["reason"] == "issuer_ir_url_not_verified_for_issuer" for row in unverified["attempts"]))
        self.assertEqual(unverified_http.calls, [])
        for reason in limited["failure_reasons"] + miss["failure_reasons"]:
            self.assertIn(reason, FOLLOWUP_FAILURE_REASONS)

    def test_executor_wrong_issuer_is_entity_classification_failure(self):
        lead = _discovery_lead()
        executor = _FakeExecutor(
            {
                "evidence": [
                    {
                        "evidence_id": "EXEC_WRONG_1",
                        "kind": "sec_filing",
                        "title": "Beta Dynamics wins major defense contract",
                        "text": "Beta Dynamics wins major defense contract. Beta Dynamics announced a contract.",
                        "publisher": "SEC EDGAR",
                        "source_url": "https://www.sec.gov/Archives/edgar/data/2/beta.htm",
                        "metadata": {"published": "2026-11-30T11:00:00Z"},
                    }
                ]
            }
        )
        result = follow_up_material_lead(lead=lead, identity=IDENTITY, as_of=AS_OF, executor=executor, catalog={"companies": {}}, offline=True)
        self.assertIn("entity_or_relevance_classification_failure", result["failure_reasons"])
        self.assertFalse(result["promoted"])


class BenchmarkReevaluationTests(unittest.TestCase):
    def test_five_leads_reevaluated_without_label_changes(self):
        benchmark_path = ROOT / "docs" / "audit" / "m7_5_4b_1_event_quality_benchmark.json"
        benchmark = json.loads(benchmark_path.read_text(encoding="utf-8"))
        cases_before = copy.deepcopy(benchmark["cases"])
        pool = accessible_evidence_pool_from_cases(benchmark["cases"])
        result = reevaluate_material_leads(
            cases=benchmark["cases"],
            evidence_pool=pool,
            identities_by_ticker={
                "ADBE": {"company_id": "ADBE", "name": "Adobe", "tickers": ["ADBE"]},
                "NFLX": {"company_id": "NFLX", "name": "Netflix", "tickers": ["NFLX"]},
            },
            as_of=benchmark["evaluation_as_of"],
            offline=True,
        )
        self.assertEqual(benchmark["cases"], cases_before)
        self.assertTrue(result["benchmark_labels_unchanged"])
        self.assertEqual(result["case_count"], 5)
        by_id = {row["case_id"]: row for row in result["cases"]}
        # The cached SEC Exhibit 99.1 (FY2027 targets) substantively supports the Adobe leads.
        for case_id in ("ADBE-WEAK-GUIDANCE-RPT-3", "ADBE-WEAK-GUIDANCE-RPT-5"):
            self.assertEqual(by_id[case_id]["outcome_status"], "material_development_confirmed", case_id)
            self.assertTrue(by_id[case_id]["evidence_ids"], case_id)
            self.assertTrue(by_id[case_id]["expected_material"], case_id)
            self.assertFalse(by_id[case_id]["expected_substantive"], case_id)
        # No cached NFLX/FIFA primary document exists offline: insufficient, never fabricated.
        for case_id in ("NFLX-WORLDCUP-RPT-72", "NFLX-WORLDCUP-RPT-89", "NFLX-WORLDCUP-RPT-90"):
            self.assertEqual(by_id[case_id]["outcome_status"], "insufficient_evidence", case_id)
            self.assertEqual(by_id[case_id]["evidence_ids"], [], case_id)
            self.assertTrue(by_id[case_id]["failure_reasons"], case_id)
        self.assertEqual(result["summary_by_outcome"], {"material_development_confirmed": 2, "insufficient_evidence": 3})


class ResidualQualityTests(unittest.TestCase):
    def test_materiality_affected_business_is_structured_phrases_not_token_fragments(self):
        company = {
            "company_id": "ACME",
            "name": "Acme",
            "products": ["lithography equipment"],
            "segments": ["Semiconductor equipment"],
            "geography_sales": ["US", "CN"],
            "description": "Acme systems should grow in 2026 across additional markets with revenue 27.90 and 520 units.",
            "customers": [],
            "suppliers": [],
            "commodities": [],
            "dependencies": [],
        }
        event = {
            "canonical_event_id": "E1",
            "event_kind": "effective_restriction",
            "event_category": "export_control",
            "title": "Final rule restricts lithography equipment exports in 2026",
            "summary": "Licensing requirements apply to lithography equipment effective 2026-12-01; systems guidance notes 27.90.",
            "raw_text": "FINAL RULE. This final rule imposes licensing requirements on exports of lithography equipment. The rule is effective on 2026-12-01.",
            "published_at": "2026-12-01",
            "claims": [
                {
                    "title": "Final rule restricts lithography equipment exports",
                    "summary": "FINAL RULE imposes licensing requirements on lithography equipment exports.",
                    "text_excerpt": "FINAL RULE imposes licensing requirements on lithography equipment exports effective 2026-12-01.",
                    "accessible": True,
                    "discovery_only": False,
                    "source_id": "federal_register",
                }
            ],
            "products": ["lithography equipment"],
        }
        materiality = assess_financial_materiality(event, company, verification={"verification_status": "verified_primary", "claim_count": 1})
        affected = materiality["affected_business_or_dependency"]
        self.assertEqual(affected, ["lithography equipment"])
        for fragment in ("2026", "27.90", "520", "should", "systems", "across", "additional"):
            self.assertNotIn(fragment, affected)

    def test_materiality_numeric_and_generic_overlap_alone_is_not_relevance(self):
        company = {
            "company_id": "ACME",
            "name": "Acme",
            "products": [],
            "segments": [],
            "geography_sales": [],
            "description": "Acme systems should be 2026 across additional software.",
            "customers": [],
            "suppliers": [],
            "commodities": [],
            "dependencies": [],
        }
        event = {
            "canonical_event_id": "E2",
            "event_kind": "effective_restriction",
            "event_category": "export_control",
            "title": "2026 systems guidance 27.90",
            "summary": "Systems should be 2026 across additional software.",
            "raw_text": "Systems should be 2026 across additional software.",
            "published_at": "2026-12-01",
            "claims": [
                {
                    "title": "2026 systems guidance",
                    "summary": "Systems should be 2026.",
                    "text_excerpt": "Systems should be 2026 across additional software.",
                    "accessible": True,
                    "discovery_only": False,
                }
            ],
        }
        materiality = assess_financial_materiality(event, company, verification={"verification_status": "verified_primary", "claim_count": 1})
        self.assertEqual(materiality["affected_business_or_dependency"], [])
        self.assertFalse(materiality["dimensions"]["topical_relevance"])
        self.assertNotEqual(materiality["classification"], "verified_material_event")

    def test_first_version_and_repeated_reporting_are_not_material_changes(self):
        item = {
            "source_id": "sec_edgar",
            "title": "Acme Corp 8-K: announces semiconductor export compliance review",
            "summary": "Acme announced a review of export compliance for advanced chips.",
            "text": "Acme announced a review of export compliance for advanced chips.",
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
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            registry.ingest_claims([item], discovered_at="2026-12-02T00:00:00Z")
            event = registry.list_events()[0]
            self.assertEqual(event["versions"][0]["changed_fields"], [])
            timeline = event_timeline(event)
            first = timeline["timeline"][0]
            self.assertTrue(first["is_initial_version"])
            self.assertFalse(first["is_material_change"])
            self.assertEqual(first["change_kind"], "initial_version")
            self.assertEqual(first["newly_known"], {})
            self.assertTrue(first["initial_facts"])
            # Re-ingesting the identical claim creates no new version or timeline change.
            registry.ingest_claims([copy.deepcopy(item)], discovered_at="2026-12-03T00:00:00Z")
            event_after = registry.list_events()[0]
            self.assertEqual(len(event_after["versions"]), 1)
            self.assertEqual(event_timeline(event_after)["timeline"][0]["newly_known"], {})

    def test_dependency_factor_id_is_never_a_customer(self):
        document = {
            "ticker": "ACME",
            "profile": {"company_id": "ACME"},
            "dependencies": {
                "dependencies": [
                    {
                        "dependency_id": "semi_capex_to_revenue",
                        "cause_id": "semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly",
                        "effect_id": "acme.revenue",
                        "financial_line": "revenue",
                    },
                    {
                        "dependency_id": "named_customer_edge",
                        "relationship_type": "customer",
                        "factor_subject": "Acme customer",
                        "effect_id": "acme.revenue",
                        "financial_line": "revenue",
                    },
                ]
            },
        }
        context = company_context(document)
        self.assertEqual(context["customers"], ["Acme customer"])
        self.assertNotIn("semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly", context["customers"])
        self.assertIn("semiconductor_capex_cycle.capex_change.global.standard.percent.none.change.quarterly", context["dependencies"])

    def test_generic_duration_descriptions_removed_unknown_stays_unknown(self):
        # Reported result: no intrinsic duration, no generic paths/decisions/falsifiers.
        reported = assess_event_duration(
            {
                "canonical_event_id": "R1",
                "event_category": "earnings_revision",
                "event_kind": "reported_financial_result",
                "lifecycle_status": "announced",
                "title": "Acme reports fourth quarter results",
                "summary": "Revenue was $6.25 billion.",
            },
            as_of="2026-12-25",
        )
        self.assertFalse(reported["duration_available"])
        self.assertEqual(reported["conditional_scenario_paths"], [])
        self.assertEqual(reported["upcoming_decisions"], [])
        self.assertEqual(reported["falsifiers"], [])
        self.assertNotIn("formal adoption/implementation/appeal milestone", json.dumps(reported))
        # Applicable event with unsupported duration: unknown median, conditional paths only.
        unknown = assess_event_duration(
            {
                "canonical_event_id": "E1",
                "event_category": "export_control",
                "event_kind": "effective_restriction",
                "lifecycle_status": "announced",
                "title": "New export controls on advanced chips",
                "summary": "Restrictions apply to exports of advanced chips.",
            },
            as_of="2026-12-25",
        )
        self.assertFalse(unknown["duration_available"])
        self.assertIsNone(unknown["duration_model"])
        self.assertEqual(unknown["probability_basis"]["type"], "unsupported_unknown_duration")
        self.assertTrue(unknown["conditional_scenario_paths"])
        self.assertTrue(all(path["indicative_resolution_months"] is None for path in unknown["conditional_scenario_paths"]))
        self.assertEqual(unknown["upcoming_decisions"], [])
        self.assertNotIn("formal adoption/implementation/appeal milestone", json.dumps(unknown))


if __name__ == "__main__":
    unittest.main()
