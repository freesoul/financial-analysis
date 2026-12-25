"""Deterministic offline tests for news acquisition and evidence-quality assessment (Milestone 7.2G R9 §H).

All tests use synthetic records and a fake executor: no network, AI, provider or fixture imports.
They cover discovery-versus-verified evidence, source tiers, entity collision safeguards, grouping,
syndication deduplication, conflicting reporting, point-in-time freshness, bounded verification
acquisition and metamorphic invariants (duplicates never corroborate, news never becomes quantitative
evidence, future articles never affect an earlier ``as_of``).
"""

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from invest.analysis.news import (
    acquire_news_verification,
    assess_events_with_evidence,
    assess_news_evidence,
    deduplicate_events,
    filter_material_events,
    rank_material_events,
)

AS_OF = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
IDENTITY = {"company_id": "acme", "name": "Acme Corp", "tickers": ["ACME"], "website": "https://www.acme.com"}
CATALOG = {"companies": {"acme": {"name": "Acme Corp", "tickers": ["ACME"]}}}


def _article(
    title: str,
    *,
    publisher: str = "Reuters",
    url: str = "https://www.reuters.com/business/acme-contract",
    published: str | None = "2026-11-30T10:00:00Z",
    summary: str = "",
    kind: str = "article",
    accessible: bool = True,
    **extra,
) -> dict:
    item = {"title": title, "summary": summary, "publisher": publisher, "url": url, "published": published, "kind": kind, "accessible": accessible}
    item.update(extra)
    return item


def _rss(
    title: str,
    *,
    summary: str = "",
    published: str | None = "2026-11-30T10:00:00Z",
    publisher: str = "Google News",
    url: str = "https://news.google.com/rss/articles/acme-1",
    **extra,
) -> dict:
    item = {
        "title": title,
        "summary": summary,
        "publisher": publisher,
        "url": url,
        "published": published,
        "kind": "news_headline",
        "provider": "Public RSS (Google News)",
        "evidence_id": "RES_NEWS_ACME_1",
    }
    item.update(extra)
    return item


class FakeExecutor:
    """Executor double; records the bounded request and returns/raises a canned response."""

    def __init__(self, response):
        self.response = response
        self.calls: list[dict] = []

    def execute(self, requests, catalog, *, as_of, company_id=None):
        self.calls.append({"requests": requests, "catalog": catalog, "as_of": as_of, "company_id": company_id})
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _fetched_evidence(title: str, publisher: str, url: str, published: str, summary: str = "") -> dict:
    slug = "".join(character if character.isalnum() else "_" for character in url.rsplit("/", 1)[-1]) or "article"
    return {
        "evidence_id": f"RES_NEWS_ACME_{slug}",
        "kind": "article",
        "title": title,
        "text": f"{title}. {summary}".strip(),
        "publisher": publisher,
        "source_url": url,
        "metadata": {"published": published},
    }


class DiscoveryAndTierTests(unittest.TestCase):
    """Discovery snippets never become verified or quantitative evidence."""

    def test_rss_only_snippet_is_discovery_only_and_never_quantitative(self):
        result = assess_news_evidence(items=[_rss("Acme Corp wins major defense contract", summary="Acme Corp said on Monday it had won the contract.")], identity=IDENTITY, as_of=AS_OF)
        self.assertEqual(len(result["events"]), 1)
        event = result["events"][0]
        self.assertEqual(event["verdict"], "discovery_only")
        self.assertEqual(event["corroboration"], "none")
        self.assertEqual(event["independent_source_count"], 0)
        self.assertEqual(event["relevance"], "material")
        self.assertIs(event["numeric_use_allowed"], False)
        self.assertEqual(event["sources"][0]["source_tier"], "discovery")
        self.assertIs(event["sources"][0]["accessible"], False)
        self.assertEqual(result["summary"]["discovery_only"], 1)
        self.assertTrue(any("numeric_use_allowed=false" in note for note in result["limitations"]))

    def test_one_accessible_tier1_article_is_single_source(self):
        result = assess_news_evidence(items=[_article("Acme Corp wins major defense contract", summary="Acme Corp said it won a defense contract.")], identity=IDENTITY, as_of=AS_OF)
        event = result["events"][0]
        self.assertEqual(event["verdict"], "single_source")
        self.assertEqual(event["corroboration"], "single_source")
        self.assertEqual(event["independent_source_count"], 1)
        self.assertEqual(event["sources"][0]["source_tier"], "tier1")
        self.assertIs(event["sources"][0]["accessible"], True)
        self.assertIs(event["sources"][0]["independent"], True)
        self.assertIs(event["numeric_use_allowed"], False)

    def test_one_accessible_primary_source_is_verified(self):
        item = _article(
            "Acme Corp announces major defense contract",
            publisher="Acme Corp Investor Relations",
            url="https://ir.acme.com/news/acme-defense-contract",
            summary="Acme Corp announced a contract award.",
        )
        event = assess_news_evidence(items=[item], identity=IDENTITY, as_of=AS_OF)["events"][0]
        self.assertEqual(event["sources"][0]["source_tier"], "primary")
        self.assertEqual(event["verdict"], "verified_event")
        self.assertIs(event["numeric_use_allowed"], False)

    def test_unknown_publisher_tier_is_not_treated_as_bad(self):
        item = _article(
            "Acme Corp wins major defense contract",
            publisher="Smallville Gazette",
            url="https://smallvillegazette.example/news/acme-contract",
            summary="Acme Corp won a contract.",
        )
        event = assess_news_evidence(items=[item], identity=IDENTITY, as_of=AS_OF)["events"][0]
        self.assertEqual(event["sources"][0]["source_tier"], "unknown")
        self.assertEqual(event["verdict"], "single_source")
        self.assertEqual(event["independent_source_count"], 1)


class GroupingAndCorroborationTests(unittest.TestCase):
    """Only same-entity, same-subject, same-day reporting is grouped; syndication counts once."""

    def test_two_independent_publishers_corroborate_the_event(self):
        items = [
            _article("Acme Corp wins major defense contract", url="https://www.reuters.com/business/acme-1", summary="Acme Corp won a defense contract."),
            _article(
                "Acme Corp secures major defense contract",
                publisher="Bloomberg",
                url="https://www.bloomberg.com/news/acme-1",
                published="2026-11-30T11:00:00Z",
                summary="Acme Corp secured the defense contract.",
            ),
        ]
        result = assess_news_evidence(items=items, identity=IDENTITY, as_of=AS_OF)
        self.assertEqual(len(result["events"]), 1)
        event = result["events"][0]
        self.assertEqual(event["independent_source_count"], 2)
        self.assertEqual(event["corroboration"], "corroborated")
        self.assertEqual(event["verdict"], "verified_event")
        self.assertEqual(result["summary"]["verified"], 1)
        self.assertIs(event["numeric_use_allowed"], False)

    def test_unrelated_stories_are_not_merged(self):
        items = [
            _article("Acme Corp wins major defense contract", url="https://www.reuters.com/business/acme-1", summary="Acme Corp won a contract."),
            _article(
                "Acme Corp launches new software product",
                url="https://www.reuters.com/business/acme-2",
                summary="Acme Corp launched a software product.",
            ),
        ]
        result = assess_news_evidence(items=items, identity=IDENTITY, as_of=AS_OF)
        self.assertEqual(len(result["events"]), 2)
        self.assertEqual(result["summary"]["single_source"], 2)

    def test_same_publisher_multiple_urls_counts_once(self):
        items = [
            _article("Acme Corp wins major defense contract", url="https://www.reuters.com/business/acme-1", summary="Acme Corp won a major defense contract."),
            _article("Acme Corp wins major defense contract", url="https://www.reuters.com/business/acme-2", summary="Acme Corp won a major defense contract."),
        ]
        event = assess_news_evidence(items=items, identity=IDENTITY, as_of=AS_OF)["events"][0]
        self.assertEqual(len(event["sources"]), 2)
        self.assertEqual(event["independent_source_count"], 1)
        self.assertEqual(event["corroboration"], "single_source")
        self.assertEqual(event["verdict"], "single_source")
        self.assertTrue(any("syndicated_or_repeated_sources_counted_once" in note for note in event["limitations"]))

    def test_same_wire_text_across_publishers_counts_once(self):
        wire = "Acme Corp said on Monday it had won a major defense contract."
        items = [
            _article("Acme Corp wins major defense contract", url="https://www.reuters.com/business/acme-1", summary=wire),
            _article(
                "Acme Corp wins major defense contract",
                publisher="CNBC",
                url="https://www.cnbc.com/2026/11/30/acme-contract.html",
                published="2026-11-30T10:30:00Z",
                summary=wire,
            ),
        ]
        event = assess_news_evidence(items=items, identity=IDENTITY, as_of=AS_OF)["events"][0]
        self.assertEqual(event["independent_source_count"], 1)
        self.assertEqual(event["verdict"], "single_source")

    def test_conflicting_sources_are_not_verified(self):
        items = [
            _article("Acme Corp to cut 10% of workforce", url="https://www.reuters.com/business/acme-1", summary="Acme Corp plans to cut 10% of its workforce."),
            _article(
                "Acme Corp denies report of 10% workforce cut",
                publisher="Bloomberg",
                url="https://www.bloomberg.com/news/acme-1",
                published="2026-11-30T11:00:00Z",
                summary="Acme Corp denied a report that it will cut 10% of its workforce.",
            ),
        ]
        result = assess_news_evidence(items=items, identity=IDENTITY, as_of=AS_OF)
        self.assertEqual(len(result["events"]), 1)
        event = result["events"][0]
        self.assertEqual(event["verdict"], "conflicting")
        self.assertEqual(event["corroboration"], "conflicting")
        self.assertIs(event["numeric_use_allowed"], False)
        self.assertEqual(result["summary"]["conflicting"], 1)

    def test_explicit_conflict_marker_is_respected(self):
        items = [
            _article("Acme Corp wins major defense contract", url="https://www.reuters.com/business/acme-1", summary="Acme Corp won a contract."),
            _article(
                "Acme Corp wins major defense contract",
                publisher="Bloomberg",
                url="https://www.bloomberg.com/news/acme-1",
                published="2026-11-30T11:00:00Z",
                summary="Acme Corp won a different contract.",
                conflict=True,
            ),
        ]
        event = assess_news_evidence(items=items, identity=IDENTITY, as_of=AS_OF)["events"][0]
        self.assertEqual(event["verdict"], "conflicting")


class FreshnessAndEntityTests(unittest.TestCase):
    """Point-in-time exclusion, undated freshness and wrong-entity/boilerplate handling."""

    def test_future_dated_article_is_stale_and_excluded(self):
        item = _article("Acme Corp wins major defense contract", published="2026-12-05T10:00:00Z", summary="Acme Corp won a contract.")
        event = assess_news_evidence(items=[item], identity=IDENTITY, as_of=AS_OF)["events"][0]
        self.assertEqual(event["verdict"], "stale")
        self.assertEqual(event["what_when"]["freshness"], "stale")
        self.assertEqual(event["what_when"]["when"], "2026-12-05")
        self.assertIs(event["numeric_use_allowed"], False)

    def test_undated_snippet_has_unknown_freshness(self):
        event = assess_news_evidence(items=[_rss("Acme Corp wins major defense contract", published=None)], identity=IDENTITY, as_of=AS_OF)["events"][0]
        self.assertEqual(event["verdict"], "unknown")
        self.assertIsNone(event["what_when"]["when"])
        self.assertEqual(event["what_when"]["freshness"], "unknown")
        self.assertNotEqual(event["verdict"], "discovery_only")

    def test_undated_accessible_article_stays_unknown(self):
        event = assess_news_evidence(items=[_article("Acme Corp wins major defense contract", published=None)], identity=IDENTITY, as_of=AS_OF)["events"][0]
        self.assertEqual(event["verdict"], "unknown")
        self.assertEqual(event["what_when"]["freshness"], "unknown")

    def test_wrong_entity_is_irrelevant(self):
        item = _article("Beta Dynamics wins major defense contract", summary="Beta Dynamics won a contract.")
        result = assess_news_evidence(items=[item], identity=IDENTITY, as_of=AS_OF)
        self.assertEqual(result["events"][0]["verdict"], "irrelevant")
        self.assertEqual(result["events"][0]["relevance"], "irrelevant")
        self.assertIs(result["events"][0]["issuer_match"], False)
        self.assertEqual(result["summary"]["irrelevant"], 1)

    def test_boilerplate_cover_is_irrelevant(self):
        item = {
            "title": "UNITED STATES SECURITIES AND EXCHANGE COMMISSION",
            "summary": "Washington, D.C. 20549",
            "publisher": "SEC EDGAR",
            "url": "https://www.sec.gov/Archives/edgar/data/1/cover.htm",
            "kind": "filing_excerpt",
            "accessible": True,
            "published": "2026-11-30",
        }
        result = assess_news_evidence(items=[item], identity=IDENTITY, as_of=AS_OF)
        self.assertEqual(result["events"][0]["verdict"], "irrelevant")
        self.assertTrue(any("excluded:boilerplate_or_cover" in note for note in result["events"][0]["limitations"]))

    def test_ambiguous_single_token_entity_requires_context(self):
        identity = {"company_id": "visa", "name": "Visa Inc", "tickers": ["V"]}
        item = _article("Visa application policy update announced", summary="A visa application policy update was announced.")
        result = assess_news_evidence(items=[item], identity=identity, as_of=AS_OF)
        event = result["events"][0]
        self.assertEqual(event["verdict"], "irrelevant")
        self.assertTrue(any("entity_token_collision_guard_applied" in note for note in event["limitations"]))

    def test_ambiguous_single_token_entity_matches_with_financial_context(self):
        identity = {"company_id": "visa", "name": "Visa Inc", "tickers": ["V"]}
        item = _article("Visa stock rises after earnings results", summary="Visa shares rose after the company reported results.")
        event = assess_news_evidence(items=[item], identity=identity, as_of=AS_OF)["events"][0]
        self.assertIs(event["issuer_match"], True)
        self.assertNotEqual(event["verdict"], "irrelevant")


class VerificationAcquisitionTests(unittest.TestCase):
    """Bounded verification fetches via an injected executor; denial never bypasses the rules."""

    def _single_source_event(self) -> dict:
        return assess_news_evidence(
            items=[_article("Acme Corp wins major defense contract", summary="Acme Corp won a major defense contract.")],
            identity=IDENTITY,
            as_of=AS_OF,
        )["events"][0]

    def test_denied_fetch_leaves_verdict_unverified(self):
        event = self._single_source_event()
        executor = FakeExecutor({"evidence": [], "error": "access_denied", "ledger": [{"status": "error", "error": "access_denied"}]})
        result = acquire_news_verification(event=event, executor=executor, catalog=CATALOG, as_of=AS_OF, remaining_budget={"remaining_http_requests": 2})
        self.assertEqual(result["verdict"], "single_source")
        self.assertEqual(result["error"], "access_denied")
        self.assertEqual(result["requests"], 1)
        self.assertIs(result["event"]["numeric_use_allowed"], False)
        self.assertEqual(executor.calls[0]["requests"][0]["source_route"], "public_news_rss")
        self.assertLessEqual(len(executor.calls[0]["requests"]), 1)

    def test_denied_fetch_cannot_bypass_with_co_returned_evidence(self):
        event = self._single_source_event()
        row = _fetched_evidence(
            "Acme Corp secures major defense contract",
            "Bloomberg",
            "https://www.bloomberg.com/news/acme-1",
            "2026-11-30T15:00:00Z",
        )
        executor = FakeExecutor({"evidence": [row], "error": "access_denied", "ledger": [{"status": "error", "error": "access_denied"}]})
        result = acquire_news_verification(event=event, executor=executor, catalog=CATALOG, as_of=AS_OF, remaining_budget={"remaining_http_requests": 2})
        self.assertEqual(result["verdict"], "single_source")
        self.assertEqual(result["error"], "access_denied")
        self.assertEqual(result["event"]["independent_source_count"], 1)

    def test_accessible_independent_source_upgrades_to_corroborated(self):
        event = self._single_source_event()
        row = _fetched_evidence(
            "Acme Corp secures major defense contract",
            "Bloomberg",
            "https://www.bloomberg.com/news/acme-1",
            "2026-11-30T15:00:00Z",
            summary="Acme Corp said it secured the defense contract.",
        )
        executor = FakeExecutor({"evidence": [row], "error": None, "ledger": [{"status": "fulfilled", "evidence_ids": [row["evidence_id"]]}]})
        result = acquire_news_verification(event=event, executor=executor, catalog=CATALOG, as_of=AS_OF, remaining_budget={"remaining_http_requests": 2})
        self.assertIsNone(result["error"])
        self.assertEqual(result["requests"], 1)
        self.assertEqual(result["verdict"], "verified_event")
        self.assertEqual(result["event"]["independent_source_count"], 2)
        self.assertEqual(result["event"]["corroboration"], "corroborated")
        self.assertIs(result["event"]["numeric_use_allowed"], False)

    def test_discovery_snippet_upgrades_only_when_accessible_original_is_fetched(self):
        event = assess_news_evidence(items=[_rss("Acme Corp wins major defense contract")], identity=IDENTITY, as_of=AS_OF)["events"][0]
        row = _fetched_evidence(
            "Acme Corp wins major defense contract",
            "Acme Corp Investor Relations",
            "https://ir.acme.com/news/acme-defense-contract",
            "2026-11-30T10:00:00Z",
        )
        executor = FakeExecutor({"evidence": [row], "error": None, "ledger": [{"status": "fulfilled"}]})
        result = acquire_news_verification(event=event, executor=executor, catalog=CATALOG, as_of=AS_OF, remaining_budget={"remaining_http_requests": 2})
        self.assertEqual(result["verdict"], "verified_event")
        primary = next(source for source in result["event"]["sources"] if source["publisher"] == "Acme Corp Investor Relations")
        self.assertEqual(primary["source_tier"], "primary")

    def test_zero_budget_makes_no_request_and_keeps_verdict(self):
        event = self._single_source_event()
        executor = FakeExecutor({"evidence": [], "error": None})
        result = acquire_news_verification(event=event, executor=executor, catalog=CATALOG, as_of=AS_OF, remaining_budget={"remaining_http_requests": 0})
        self.assertEqual(result["requests"], 0)
        self.assertEqual(result["error"], "budget_exhausted")
        self.assertEqual(result["verdict"], "single_source")
        self.assertEqual(executor.calls, [])

    def test_executor_exception_is_recorded_without_upgrade(self):
        event = self._single_source_event()
        executor = FakeExecutor(RuntimeError("denied"))
        result = acquire_news_verification(event=event, executor=executor, catalog=CATALOG, as_of=AS_OF, remaining_budget={})
        self.assertEqual(result["verdict"], "single_source")
        self.assertIn("denied", result["error"])
        self.assertEqual(result["requests"], 1)


class MetamorphicNewsTests(unittest.TestCase):
    """Metamorphic invariants required by the news-evidence contract."""

    def test_duplicate_syndicated_stories_never_increase_corroboration(self):
        wire = "Acme Corp said it won a major defense contract."
        pair = [
            _article("Acme Corp wins major defense contract", url="https://www.reuters.com/business/acme-1", summary=wire),
            _article(
                "Acme Corp secures major defense contract",
                publisher="Bloomberg",
                url="https://www.bloomberg.com/news/acme-1",
                published="2026-11-30T11:00:00Z",
                summary="Acme Corp secured the defense contract.",
            ),
        ]
        baseline = assess_news_evidence(items=pair, identity=IDENTITY, as_of=AS_OF)["events"][0]
        self.assertEqual(baseline["independent_source_count"], 2)
        duplicate = _article(
            "Acme Corp wins major defense contract",
            publisher="Yahoo Finance",
            url="https://finance.yahoo.com/news/acme-1",
            published="2026-11-30T12:00:00Z",
            summary=wire,
        )
        augmented = assess_news_evidence(items=[*pair, duplicate], identity=IDENTITY, as_of=AS_OF)["events"][0]
        self.assertEqual(augmented["independent_source_count"], 2)
        self.assertEqual(augmented["verdict"], baseline["verdict"])
        self.assertEqual(augmented["corroboration"], "corroborated")

    def test_news_alone_never_sets_numeric_use_allowed_true(self):
        items = [
            _rss("Acme Corp wins major defense contract"),
            _article("Acme Corp wins major defense contract", url="https://www.reuters.com/business/acme-1"),
            _article("Acme Corp to cut 10% of workforce", url="https://www.reuters.com/business/acme-2"),
            _article("Acme Corp denies report of 10% workforce cut", publisher="Bloomberg", url="https://www.bloomberg.com/news/acme-1"),
            _article("Acme Corp future event", published="2026-12-09T10:00:00Z", url="https://www.reuters.com/business/acme-3"),
            _article("Beta Dynamics wins contract", url="https://www.reuters.com/business/beta-1"),
        ]
        result = assess_news_evidence(items=items, identity=IDENTITY, as_of=AS_OF)
        self.assertTrue(result["events"])
        self.assertTrue(all(event["numeric_use_allowed"] is False for event in result["events"]))

    def test_adding_a_future_article_cannot_change_an_earlier_as_of_result(self):
        base_items = [
            _article("Acme Corp wins major defense contract", url="https://www.reuters.com/business/acme-1", summary="Acme Corp won a defense contract."),
            _article(
                "Acme Corp secures major defense contract",
                publisher="Bloomberg",
                url="https://www.bloomberg.com/news/acme-1",
                published="2026-11-30T11:00:00Z",
                summary="Acme Corp secured the defense contract.",
            ),
        ]
        baseline = assess_news_evidence(items=base_items, identity=IDENTITY, as_of=AS_OF)
        future = _article(
            "Acme Corp wins major defense contract",
            url="https://www.reuters.com/business/acme-future",
            published="2026-12-09T10:00:00Z",
            summary="Future article.",
        )
        augmented = assess_news_evidence(items=[*base_items, future], identity=IDENTITY, as_of=AS_OF)
        baseline_event = baseline["events"][0]
        same_event = next(event for event in augmented["events"] if event["event_key"] == baseline_event["event_key"])
        self.assertEqual(same_event["verdict"], baseline_event["verdict"])
        self.assertEqual(same_event["independent_source_count"], baseline_event["independent_source_count"])
        self.assertEqual(augmented["summary"]["verified"], baseline["summary"]["verified"])
        self.assertEqual(augmented["summary"]["stale"], 1)

    def test_assessment_is_order_independent_for_verdicts_and_counts(self):
        items = [
            _article("Acme Corp wins major defense contract", url="https://www.reuters.com/business/acme-1"),
            _article(
                "Acme Corp secures major defense contract",
                publisher="Bloomberg",
                url="https://www.bloomberg.com/news/acme-1",
                published="2026-11-30T11:00:00Z",
            ),
            _rss("Acme Corp wins major defense contract", url="https://news.google.com/rss/articles/acme-1"),
        ]
        first = assess_news_evidence(items=items, identity=IDENTITY, as_of=AS_OF)
        second = assess_news_evidence(items=list(reversed(items)), identity=IDENTITY, as_of=AS_OF)
        self.assertEqual(first["summary"], second["summary"])
        self.assertEqual([event["event_key"] for event in first["events"]], [event["event_key"] for event in second["events"]])
        self.assertEqual([event["verdict"] for event in first["events"]], [event["verdict"] for event in second["events"]])


def _primary_filing(
    title="Acme Corp wins major defense contract",
    *,
    published="2026-11-30T09:00:00Z",
    accessible=True,
    kind="sec_filing",
    publisher="SEC EDGAR",
    url="https://www.sec.gov/Archives/edgar/data/1/acme8k.htm",
    **extra,
):
    item = {
        "evidence_id": "PRIMARY_ACME_1",
        "kind": kind,
        "title": title,
        "text": f"{title}. Acme Corp announced it won a major defense contract.",
        "publisher": publisher,
        "url": url,
        "published": published,
        "accessible": accessible,
    }
    item.update(extra)
    return item


class PrimaryEvidenceVerificationTests(unittest.TestCase):
    def _discovery_event(self):
        return assess_news_evidence(items=[_rss("Acme Corp wins major defense contract")], identity=IDENTITY, as_of=AS_OF)["events"][0]

    def test_accessible_primary_filing_upgrades_discovery_to_verified(self):
        result = assess_news_evidence(
            items=[_rss("Acme Corp wins major defense contract")],
            identity=IDENTITY,
            as_of=AS_OF,
            primary_evidence=[_primary_filing()],
        )
        event = result["events"][0]
        self.assertEqual(event["verdict"], "verified_event")
        self.assertIs(event["numeric_use_allowed"], False)
        self.assertEqual(event["verification"]["status"], "verified_primary")
        self.assertEqual(event["verification"]["primary_evidence_ids"], ["PRIMARY_ACME_1"])
        self.assertEqual(event["materiality_level"], "high")
        self.assertIsNone(event["materiality"]["quantified_effect"])
        self.assertEqual(result["summary"]["verified"], 1)
        self.assertTrue(any(attempt["status"] == "accepted_primary" for attempt in result["verification_attempts"]))

    def test_inaccessible_primary_evidence_stays_discovery_only(self):
        event = assess_events_with_evidence(
            events=[self._discovery_event()],
            identity=IDENTITY,
            as_of=AS_OF,
            primary_evidence=[_primary_filing(accessible=False)],
        )["events"][0]
        self.assertEqual(event["verdict"], "discovery_only")
        self.assertIs(event["numeric_use_allowed"], False)
        self.assertEqual(event["verification"]["status"], "primary_evidence_rejected")
        self.assertEqual(event["verification"]["attempts"][0]["reason"], "inaccessible_or_discovery_only_record")

    def test_primary_evidence_after_as_of_is_rejected(self):
        result = assess_events_with_evidence(
            items=[_rss("Acme Corp wins major defense contract")],
            identity=IDENTITY,
            as_of=AS_OF,
            primary_evidence=[_primary_filing(published="2026-12-05T09:00:00Z")],
        )
        self.assertEqual(result["events"][0]["verdict"], "discovery_only")
        self.assertTrue(any(attempt["reason"] == "published_after_as_of" for attempt in result["verification_attempts"]))

    def test_primary_evidence_for_wrong_issuer_is_rejected(self):
        wrong = _primary_filing(
            title="Beta Dynamics wins major defense contract",
            publisher="SEC EDGAR",
            url="https://www.sec.gov/Archives/edgar/data/2/beta8k.htm",
        )
        wrong["text"] = "Beta Dynamics wins major defense contract. Beta Dynamics announced a contract."
        result = assess_events_with_evidence(
            items=[_rss("Acme Corp wins major defense contract")],
            identity=IDENTITY,
            as_of=AS_OF,
            primary_evidence=[wrong],
        )
        self.assertEqual(result["events"][0]["verdict"], "discovery_only")
        self.assertTrue(any(attempt["status"] == "rejected" for attempt in result["verification_attempts"]))

    def test_accessible_tier1_evidence_corroborates_but_is_not_primary(self):
        tier1 = _primary_filing(
            kind="article",
            publisher="Reuters",
            url="https://www.reuters.com/business/acme-contract-2",
            evidence_id="PRIMARY_ACME_2",
        )
        result = assess_events_with_evidence(
            items=[_rss("Acme Corp wins major defense contract")],
            identity=IDENTITY,
            as_of=AS_OF,
            primary_evidence=[tier1],
        )
        event = result["events"][0]
        self.assertEqual(event["verdict"], "single_source")
        self.assertNotEqual(event["verification"]["status"], "verified_primary")
        self.assertIs(event["numeric_use_allowed"], False)


class EventEnrichmentTests(unittest.TestCase):
    def test_material_event_is_enriched_with_explicit_unknowns(self):
        item = _rss(
            "Acme Corp wins major defense contract",
            summary="Acme Corp said it won a major defense contract.",
            affected_segment="Defense",
            event_date="2026-11-28",
        )
        event = assess_news_evidence(items=[item], identity=IDENTITY, as_of=AS_OF)["events"][0]
        enrichment = event["enrichment"]
        self.assertEqual(enrichment["when_happened"], "2026-11-28")
        self.assertEqual(enrichment["when_became_public"], "2026-11-30")
        self.assertEqual(enrichment["affected_company"], "Acme Corp")
        self.assertEqual(enrichment["affected_segment"], "Defense")
        self.assertTrue(enrichment["transmission_mechanism"])
        self.assertIn("revenue", enrichment["affected_financial_variables"])
        self.assertEqual(enrichment["direction"], "positive")
        self.assertEqual(enrichment["expected_duration"], "unknown")
        self.assertEqual(enrichment["reversibility"], "unknown")
        self.assertEqual(enrichment["counterevidence"], [])
        self.assertEqual(enrichment["counterevidence_status"], "none_found_in_supplied_records")
        self.assertTrue(enrichment["monitoring_indicators"])
        self.assertEqual(enrichment["lifecycle_stage"], "announcement")
        self.assertIsNone(enrichment["estimated_materiality"]["quantified_effect"])
        self.assertNotIn("probability", str(enrichment).lower())
        self.assertTrue(event["shared_event_key"])
        self.assertEqual(event["event_identity"]["shared_event_key"], event["shared_event_key"])

    def test_shared_industry_event_key_is_stable_across_companies(self):
        title = "Tariff increase announced for semiconductor imports"
        first = assess_news_evidence(
            items=[_article(title, summary="The tariff increase affects Acme Corp semiconductor imports.")],
            identity=IDENTITY,
            as_of=AS_OF,
        )["events"][0]
        second_identity = {"company_id": "globex", "name": "Globex Corp", "tickers": ["GLBX"], "website": "https://www.globex.example"}
        second = assess_news_evidence(
            items=[_article(title, summary="The tariff increase affects Globex Corp semiconductor imports.", url="https://www.reuters.com/business/globex-1")],
            identity=second_identity,
            as_of=AS_OF,
        )["events"][0]
        self.assertEqual(first["shared_event_key"], second["shared_event_key"])
        self.assertNotEqual(first["event_key"], second["event_key"])
        deduped = deduplicate_events([first, second])
        self.assertEqual(len(deduped), 1)
        self.assertEqual(deduped[0]["duplicate_count"], 2)
        self.assertEqual(sorted(deduped[0]["company_ids"]), ["acme", "globex"])

    def test_verified_material_events_rank_above_discovery_noise(self):
        verified = assess_news_evidence(items=[_article("Acme Corp wins major defense contract", summary="Acme Corp won a contract.")], identity=IDENTITY, as_of=AS_OF)["events"]
        discovery = assess_news_evidence(items=[_rss("Acme Corp wins major defense contract")], identity=IDENTITY, as_of=AS_OF)["events"]
        # Force a same-subject verified primary via the primary-evidence path.
        upgraded = assess_events_with_evidence(events=discovery, identity=IDENTITY, as_of=AS_OF, primary_evidence=[_primary_filing()])["events"]
        contextual = assess_news_evidence(items=[_rss("Acme Corp opens new office", summary="Acme Corp opened a new office.")], identity=IDENTITY, as_of=AS_OF)["events"]
        ranked = rank_material_events([*contextual, *verified, *upgraded])
        self.assertEqual(ranked[0]["verdict"], "verified_event")
        self.assertEqual(ranked[0]["materiality_level"], "high")
        filtered = filter_material_events([*contextual, *upgraded], min_level="high", verified_only=True)
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["verdict"], "verified_event")

    def test_issuer_owned_earnings_excerpt_is_relevant_without_repeating_company_name(self):
        identity = {"company_id": "acme", "name": "Acme Corp", "tickers": ["ACME"], "website": "https://acme.example"}
        item = {
            "kind": "earnings_release_excerpt",
            "company_id": "acme",
            "publisher": "SEC EDGAR / Acme 8-K exhibit",
            "url": "https://www.sec.gov/Archives/edgar/data/1/ex991.htm",
            "published": "2026-10-20T00:00:00Z",
            "text": "In Q4, we expect revenue of $13.4 billion and operating margin expansion; we also announced a restructuring plan.",
        }
        result = assess_news_evidence(items=[item], identity=identity, as_of="2026-12-20")
        self.assertEqual(result["summary"]["verified"], 1)
        self.assertEqual(result["events"][0]["verdict"], "verified_event")
        # A similarly unbranded snippet from an unrelated company must not become relevant.
        unrelated = {**item, "company_id": "globex", "url": "https://www.sec.gov/Archives/edgar/data/2/ex991.htm"}
        other = assess_news_evidence(items=[unrelated], identity=identity, as_of="2026-12-20")
        self.assertEqual(other["summary"]["verified"], 0)
        self.assertEqual(other["events"][0]["verdict"], "irrelevant")


if __name__ == "__main__":
    unittest.main()
