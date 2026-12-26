"""Milestone 7.5.6 integration: production cached-document revalidation for claims and labels."""

from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from invest.redflags.portfolio_service import _revalidated_cached_analysis

ROOT = Path(__file__).resolve().parents[2]
CACHE_ROOT = ROOT / ".cache" / "invest" / "analyze"
RESEARCH_DIR = ROOT / ".cache" / "reports" / "research"


def _load(name: str) -> dict:
    path = RESEARCH_DIR / f"{name}.json"
    if not path.exists():
        raise unittest.SkipTest(f"cached research document {path} unavailable")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw.get("results"), list) and raw["results"]:
        return raw["results"][0]
    return raw


@unittest.skipUnless(CACHE_ROOT.exists(), "shared analysis cache unavailable")
class ClaimRecoveryIntegrationTests(unittest.TestCase):
    def test_withheld_issuers_become_publishable_with_resolved_nested_claim_state(self):
        for name in ("asml", "msft", "amzn", "avgo", "meta"):
            document = _load(name)
            before = copy.deepcopy(document)
            revalidated = _revalidated_cached_analysis(document, cache_root=CACHE_ROOT)
            # Original document remains untouched.
            self.assertEqual(document, before, name)
            profile_claims = (revalidated.get("profile") or {}).get("claims") or {}
            self.assertEqual(profile_claims.get("unresolved_claims"), [], name)
            self.assertFalse(profile_claims.get("bridge_conditional"), name)
            valuation = revalidated.get("valuation") or {}
            self.assertEqual(valuation.get("unresolved_claims"), [], name)
            self.assertFalse(valuation.get("claim_bridge_conditional"), name)
            self.assertEqual(valuation.get("valuation_status"), "complete_claims_observed", name)
            nested_claims = valuation.get("claims") or {}
            self.assertEqual(nested_claims.get("unresolved_claims"), [], name)
            self.assertFalse(nested_claims.get("bridge_conditional"), name)
            self.assertEqual(nested_claims.get("valuation_status"), "complete_claims_observed", name)
            statuses = nested_claims.get("claim_statuses") or {}
            for claim in ("preferred_stock", "minority_interest"):
                if claim in statuses:
                    self.assertNotIn(statuses[claim], {"missing_unresolved", "no_disclosure_detected"}, f"{name}:{claim}")
            eligibility = revalidated.get("revalidation") or {}
            self.assertTrue(eligibility.get("point_estimate_publishable"), name)
            self.assertEqual((eligibility.get("publication_blockers") or []), [], name)
            # Revalue-before-unlock (7.5.6 review): the production equity bridge
            # was rebuilt with the recovered claims before unlocking; deltas are
            # exposed per claim and unchanged values explained (already included /
            # corroborated absence / non-EV operating claim per production policy).
            assessment = (revalidated.get("financial_evidence_recovery") or {}).get("claim_recovery_assessment") or {}
            recomputation = assessment.get("claim_bridge_recomputation") or {}
            self.assertTrue(assessment.get("valuation_recomputed"), (name, recomputation.get("blocked_reason")))
            self.assertTrue(recomputation.get("executed"), (name, recomputation.get("blocked_reason")))
            self.assertEqual(valuation.get("base_value_per_share"), recomputation["after"]["base_value_per_share"], name)
            for row in recomputation.get("per_claim") or []:
                self.assertTrue(row.get("reason"), (name, row))
            # Claim evidence provenance preserved on the profile (or recovery package).
            claim_evidence = profile_claims.get("claim_evidence") or {}
            for claim in ("preferred_stock", "minority_interest"):
                if claim in claim_evidence:
                    record = claim_evidence[claim]
                    self.assertTrue(record.get("status"), f"{name}:{claim}")
                    self.assertTrue(record.get("source") or record.get("evidence_basis") or record.get("source_locator"), f"{name}:{claim}")

    def test_resolved_claims_keep_peer_estimates_non_publishable_bound_logic(self):
        asml = _revalidated_cached_analysis(_load("asml"), cache_root=CACHE_ROOT)
        claims = (asml.get("profile") or {}).get("claims") or {}
        for item in ("preferred_stock", "minority_interest"):
            record = (claims.get("claim_evidence") or {}).get(item) or {}
            self.assertNotEqual(str(record.get("source_type") or "").lower(), "peer_statistical_estimate")


if __name__ == "__main__":
    unittest.main()
