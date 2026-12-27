"""Synthetic exact-case validation matrix for unseen companies and missing data (§9).

Exercises the refusal/limitation paths deterministically so unsupported markets and
missing-data scenarios behave predictably without live providers. Real-name runs
(NFLX, RACE, AMZN, ...) use recorded fixtures in the valuation-case path.
Classification metamorphics for unseen archetypes live in test_generalization.py.
"""

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from invest.data.market_reference import MarketReference
from invest.errors import ValidationError
from invest.valuation.segments import Segment, SegmentPlan, assess_segmentation

AS_OF = datetime(2026, 12, 22, tzinfo=UTC)


class _NoFxHttp:
    def get(self, url, **kwargs):  # pragma: no cover - only used when a series is requested
        raise AssertionError(f"unexpected provider call: {url}")


class UnsupportedMarketCaseTests(unittest.TestCase):
    def test_unsupported_currency_fx_and_risk_free_refuse(self):
        ref = MarketReference(_NoFxHttp(), api_key="k")
        with self.assertRaises(ValidationError):
            ref.fx_rate("XYZ", "USD", AS_OF)
        with self.assertRaises(ValidationError):
            ref.risk_free_rate("XYZ", AS_OF)


class MissingDataCaseTests(unittest.TestCase):
    def test_multi_business_without_segment_revenue_uses_consolidated(self):
        plan = SegmentPlan(primary_archetype="conglomerate", secondary_archetypes=["financial services"], segments=[Segment("Industrial"), Segment("Finance")])
        decision = assess_segmentation(plan, {"revenue": 1000.0})
        self.assertEqual(decision["approach"], "consolidated")
        self.assertTrue(decision["limitation"])
        # Even with no revenue base at all the decision is consolidated, not a crash.
        plan = SegmentPlan(primary_archetype="conglomerate", secondary_archetypes=["x"], segments=[Segment("A"), Segment("B")])
        self.assertEqual(assess_segmentation(plan, {})["approach"], "consolidated")


if __name__ == "__main__":
    unittest.main()
