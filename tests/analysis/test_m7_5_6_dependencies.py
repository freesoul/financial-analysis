"""Milestone 7.5.6 WP11 tests: disclosed-sensitivity dependency proposals.

Covers generic scoping safeguards: only subject-owned, currency-compatible,
registry-resolved sensitivities become quantitative dependency proposals; segment
scope and tax/period basis are preserved on the proposal; non-benchmark or
orphan-evidence sensitivities never fabricate an edge.
"""

from __future__ import annotations

import types
import unittest

from invest.analysis.disclosed_sensitivities import (
    BENCHMARK_KEYS,
    disclosed_proposals_for_company,
    parse_disclosed_sensitivities,
)
from invest.analysis.operating_drivers import _segment_entry_matches


def _sentence(*, benchmark: str = "Brent crude", scope: str = "consolidated", amount: str = "$120 million", per: str = "$10 per barrel", tax: str = "after-tax") -> str:
    return f"For the year 2026, a {per} change in the {benchmark} price would have an approximately {amount} annual {tax} effect on {scope} earnings, excluding the effect of derivatives and hedging."


class FakeRegistry:
    def __init__(self, *factor_keys: dict) -> None:
        self._factors = [types.SimpleNamespace(key=dict(key), factor_id=f"factor.{index}") for index, key in enumerate(factor_keys)]

    def factors(self):
        return list(self._factors)


class DisclosedSensitivityParsingTests(unittest.TestCase):
    def test_consolidated_brent_sensitivity_normalised_per_unit(self):
        results = parse_disclosed_sensitivities(_sentence())
        self.assertEqual(len(results), 1)
        item = results[0]
        self.assertEqual(item["benchmark_factor_key"]["subject"], "Brent crude")
        self.assertAlmostEqual(item["sensitivity_per_unit_m"], 12.0)
        self.assertTrue(item["scope_is_consolidated"])
        self.assertEqual(item["financial_metric"], "after_tax_earnings")
        self.assertEqual(item["period_basis"], "annual")

    def test_segment_scope_is_not_consolidated(self):
        results = parse_disclosed_sensitivities(_sentence(scope="upstream"))
        self.assertEqual(len(results), 1)
        self.assertFalse(results[0]["scope_is_consolidated"])

    def test_non_registered_benchmark_is_refused(self):
        results = parse_disclosed_sensitivities(_sentence(benchmark="West Texas Intermediate"))
        self.assertEqual(results, [])


class DisclosedProposalScopingTests(unittest.TestCase):
    def _sensitivity(self, **kwargs):
        results = parse_disclosed_sensitivities(_sentence(**kwargs))
        self.assertEqual(len(results), 1)
        item = dict(results[0])
        item["evidence_id"] = "EV-SENS-1"
        return item

    def test_currency_mismatch_without_fx_bridge_yields_no_proposal(self):
        item = self._sensitivity(benchmark="European TTF natural gas", per="$1 per MWh", amount="$96 million")
        proposals = disclosed_proposals_for_company(
            "testco",
            "m",
            "USD",
            [item],
            {"EV-SENS-1": {"evidence_id": "EV-SENS-1"}},
            registry=FakeRegistry(BENCHMARK_KEYS["ttf"]),
        )
        self.assertEqual(proposals, [])

    def test_missing_registry_factor_yields_no_proposal(self):
        item = self._sensitivity()
        proposals = disclosed_proposals_for_company("testco", "m", "USD", [item], {"EV-SENS-1": {"evidence_id": "EV-SENS-1"}})
        self.assertEqual(proposals, [])

    def test_orphan_evidence_yields_no_proposal(self):
        item = self._sensitivity()
        proposals = disclosed_proposals_for_company("testco", "m", "USD", [item], {}, registry=FakeRegistry(BENCHMARK_KEYS["brent"]))
        self.assertEqual(proposals, [])

    def test_consolidated_proposal_preserves_scope_tax_and_period_conversion(self):
        item = self._sensitivity()
        proposals = disclosed_proposals_for_company(
            "testco",
            "m",
            "USD",
            [item],
            {"EV-SENS-1": {"evidence_id": "EV-SENS-1"}},
            registry=FakeRegistry(BENCHMARK_KEYS["brent"]),
        )
        self.assertEqual(len(proposals), 1)
        proposal = proposals[0]
        self.assertEqual(proposal["estimation_method"], "A_direct_disclosed_sensitivity")
        self.assertEqual(proposal["financial_line"], "after_tax_income")
        self.assertEqual(proposal["tax_basis"], "after_tax")
        self.assertEqual(proposal["source_period_basis"], "annual")
        self.assertEqual(proposal["period_basis"], "quarterly")
        self.assertAlmostEqual(proposal["period_basis_conversion"]["model_period_sensitivity_per_unit_m"], 3.0)
        self.assertEqual(proposal["evidence_ids"], ["EV-SENS-1"])

    def test_upstream_scope_maps_to_upstream_line_not_consolidated(self):
        item = self._sensitivity(scope="upstream")
        proposals = disclosed_proposals_for_company(
            "testco",
            "m",
            "USD",
            [item],
            {"EV-SENS-1": {"evidence_id": "EV-SENS-1"}},
            registry=FakeRegistry(BENCHMARK_KEYS["brent"]),
        )
        self.assertEqual(len(proposals), 1)
        self.assertEqual(proposals[0]["financial_line"], "upstream_earnings_after_tax")
        self.assertIn("partial/segment-level", " ".join(proposals[0]["limitations"]))


class GuidanceSegmentMatchingTests(unittest.TestCase):
    def test_guidance_segment_labels_match_normalised_company_segments(self):
        self.assertTrue(_segment_entry_matches({"segment": "North America"}, "North America Segment", 3))
        self.assertTrue(_segment_entry_matches({"segment": "EMEA"}, "Europe, Middle East & Africa", 3))
        self.assertFalse(_segment_entry_matches({"segment": "Latin America"}, "North America Segment", 3))
        # Unscoped guidance does not match a named segment of a multi-segment issuer.
        self.assertFalse(_segment_entry_matches({"segment": None}, "North America Segment", 3))
        self.assertTrue(_segment_entry_matches({"segment": None}, None, 1))


if __name__ == "__main__":
    unittest.main()
