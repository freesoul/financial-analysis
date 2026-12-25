"""Milestone 7.4 WP5 — selective invalidation tests."""

from __future__ import annotations

import unittest

from invest.dependencies.cache import DependencyResultCache
from invest.dependencies.factors import EconomicFactorRegistry
from invest.portfolio.selective_inputs import build_selective_invalidation_plan


def _keys(plan, bucket):
    return {entry["consumer_key"] for entry in plan[bucket]}


class SelectiveInvalidationTests(unittest.TestCase):
    def test_price_only_refresh_keeps_company_research_and_irrelevant_ai_roles(self):
        plan = build_selective_invalidation_plan([{"kind": "price_only", "issuer_ids": ["A"]}], issuers=["A", "B"])
        affected = _keys(plan, "affected_consumers")
        unaffected = _keys(plan, "unaffected_consumers")
        self.assertIn("market_price", affected)
        self.assertIn("security_covariance", affected)
        self.assertIn("expected_return_company", affected)
        self.assertNotIn("company_research", affected)
        self.assertIn("company_research", unaffected)
        for role in ("ai_role:management", "ai_role:guidance", "ai_role:red_flags", "ai_role:thesis"):
            self.assertIn(role, unaffected)
            self.assertIn(role, plan["ai_cache"]["reusable_roles"])
            self.assertNotIn(role, plan["ai_cache"]["reanalysis_required_roles"])
        self.assertTrue(plan["unrelated_issuer_research_reusable"])
        self.assertEqual(plan["company_research_reusable_by_issuer"], {"A": True, "B": True})
        self.assertTrue(plan["never_deletes_shared_caches"])

    def test_macro_factor_invalidates_shared_factor_consumers_not_company_research(self):
        plan = build_selective_invalidation_plan([{"kind": "macro_factor", "factor_ids": ["semis"]}], issuers=["A", "B"])
        affected = _keys(plan, "affected_consumers")
        self.assertIn("economic_factor_exposure", affected)
        self.assertIn("integrated_stress", affected)
        self.assertIn("ai_role:dependency", affected)
        self.assertNotIn("company_research", affected)
        self.assertNotIn("ai_role:management", affected)
        self.assertNotIn("ai_role:guidance", affected)
        self.assertEqual(plan["company_research_reusable_by_issuer"], {"A": True, "B": True})
        self.assertTrue(plan["unrelated_issuer_research_reusable"])

    def test_company_evidence_change_isolated_to_affected_issuer(self):
        plan = build_selective_invalidation_plan([{"kind": "company_evidence", "issuer_ids": ["A"]}], issuers=["A", "B"])
        by_issuer = plan["ai_cache"]["by_issuer"]
        self.assertIn("ai_role:management", by_issuer["A"]["reanalysis_required_roles"])
        self.assertNotIn("ai_role:management", by_issuer["B"]["reanalysis_required_roles"])
        self.assertIn("ai_role:management", by_issuer["B"]["reusable_roles"])
        self.assertFalse(plan["company_research_reusable_by_issuer"]["A"])
        self.assertTrue(plan["company_research_reusable_by_issuer"]["B"])
        self.assertFalse(plan["unrelated_issuer_research_reusable"])

    def test_dependency_cache_transitive_invalidation_is_selective(self):
        registry = EconomicFactorRegistry()
        factor_a, _ = registry.propose({"subject": "test factor a", "metric": "price", "geography": "global", "unit": "USD_per_bbl", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"})
        factor_b, _ = registry.propose({"subject": "test factor b", "metric": "price", "geography": "global", "unit": "USD_per_bbl", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"})
        registry.add_observation(factor_a, version="1", available_at="2026-01-01T00:00:00Z", value=1.0)
        registry.add_observation(factor_b, version="1", available_at="2026-01-01T00:00:00Z", value=2.0)
        cache = DependencyResultCache()
        cache.register_consumer("issuer_a", [factor_a], company_id="A")
        cache.register_consumer("issuer_b", [factor_b], company_id="B")
        cache.put_result("issuer_a", {"value": 1}, registry)
        cache.put_result("issuer_b", {"value": 2}, registry)
        plan = build_selective_invalidation_plan(
            [{"kind": "macro_factor", "factor_ids": [factor_a]}],
            dependency_cache=cache,
            issuers=["A", "B"],
        )
        self.assertEqual(plan["dependency_cache_invalidations"][0]["invalidated_consumers"], ["issuer_a"])
        self.assertIsNone(cache.get_result("issuer_a"))
        self.assertIsNotNone(cache.get_result("issuer_b"))
        self.assertIn("issuer_a", _keys(plan, "affected_consumers"))
        self.assertNotIn("issuer_b", _keys(plan, "affected_consumers"))
        affected_by_factor = [entry for entry in plan["affected_consumers"] if entry["consumer_key"] == "ai_role:dependency"]
        self.assertTrue(affected_by_factor)

    def test_corporate_action_scoped_to_issuer_and_asset_mapping(self):
        plan = build_selective_invalidation_plan(
            [{"kind": "corporate_action", "assets": ["issuer:A"], "reason": "2-for-1 split"}],
            issuers=["A", "B"],
        )
        affected = _keys(plan, "affected_consumers")
        self.assertIn("company_research", affected)
        self.assertIn("expected_return_company", affected)
        self.assertFalse(plan["company_research_reusable_by_issuer"]["A"])
        self.assertTrue(plan["company_research_reusable_by_issuer"]["B"])


if __name__ == "__main__":
    unittest.main()
