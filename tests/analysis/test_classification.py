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
    business_descriptive_evidence,
    classify_business,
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
