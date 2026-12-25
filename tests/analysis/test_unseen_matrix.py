"""Synthetic exact-case validation matrix for unseen companies and missing data (§9).

Exercises the refusal/limitation paths deterministically so unsupported markets and
missing-data scenarios behave predictably without live providers. Real-name runs
(NFLX, RACE, AMZN, ...) use recorded fixtures in the valuation-case path.
"""

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from invest.analysis.classification import baseline_classification, classify_company
from invest.data.market_reference import MarketReference
from invest.errors import ValidationError
from invest.valuation.segments import Segment, SegmentPlan, assess_segmentation

AS_OF = datetime(2026, 12, 22, tzinfo=UTC)


class _FakeClient:
    def __init__(self, payload):
        self.payload = payload

    def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
        return self.payload


class _NoFxHttp:
    def get(self, url, **kwargs):  # pragma: no cover - only used when a series is requested
        raise AssertionError(f"unexpected provider call: {url}")


class UnseenIssuerCaseTests(unittest.TestCase):
    def test_unseen_archetype_is_named_not_forced(self):
        payload = {
            "archetype": "quantum computing platform",
            "archetype_evidence_ids": ["E1"],
            "sector": "Technology",
            "claims": [{"statement": "quantum", "evidence_ids": ["E1"], "category": "fact"}],
        }
        result = classify_company(_FakeClient(payload), [{"evidence_id": "E1", "text": "quantum computing hardware"}], {"sector": "Technology"})
        self.assertEqual(result.archetype, "quantum computing platform")
        self.assertEqual(result.source, "ai")

    def test_offline_unseen_falls_to_operating_with_warning(self):
        result = baseline_classification({"industry": "Space Launch Services", "sector": "Industrials"})
        self.assertEqual(result.archetype, "operating company")
        self.assertTrue(any("offline_heuristic" in w for w in result.warnings))


class UnsupportedMarketCaseTests(unittest.TestCase):
    def test_unsupported_currency_fx_refuses(self):
        ref = MarketReference(_NoFxHttp(), api_key="k")
        with self.assertRaises(ValidationError):
            ref.fx_rate("XYZ", "USD", AS_OF)

    def test_unsupported_currency_risk_free_refuses(self):
        ref = MarketReference(_NoFxHttp(), api_key="k")
        with self.assertRaises(ValidationError):
            ref.risk_free_rate("XYZ", AS_OF)


class MissingDataCaseTests(unittest.TestCase):
    def test_multi_business_without_segment_revenue_uses_consolidated(self):
        plan = SegmentPlan(primary_archetype="conglomerate", secondary_archetypes=["financial services"], segments=[Segment("Industrial"), Segment("Finance")])
        decision = assess_segmentation(plan, {"revenue": 1000.0})
        self.assertEqual(decision["approach"], "consolidated")
        self.assertTrue(decision["limitation"])

    def test_missing_revenue_base_still_returns_decision(self):
        plan = SegmentPlan(primary_archetype="conglomerate", secondary_archetypes=["x"], segments=[Segment("A"), Segment("B")])
        decision = assess_segmentation(plan, {})
        # no drivers -> consolidated, no crash
        self.assertEqual(decision["approach"], "consolidated")


if __name__ == "__main__":
    unittest.main()
