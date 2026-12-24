"""Tests for open-vocabulary evidence-grounded classification (§3)."""

from __future__ import annotations

import unittest

from invest.analysis.classification import (
    CANONICAL_CONCEPTS,
    baseline_classification,
    business_scopes_from_facts,
    classify_company,
)


class _FakeClient:
    def __init__(self, payload):
        self.payload = payload
        self.roles = []

    def chat_json(self, role, system, user, *, max_output_tokens=700):
        self.roles.append(role)
        return self.payload


EVIDENCE = [
    {"evidence_id": "E1", "text": "The company operates payment networks and merchant acquiring."},
    {"evidence_id": "E2", "text": "Revenue is earned from transaction processing fees and value-added services."},
]


class ClassificationTests(unittest.TestCase):
    def test_offline_baseline_is_labelled_and_reproduces_keyword_archetype(self):
        result = classify_company(None, EVIDENCE, {"industry": "Oil & Gas Integrated", "sector": "Energy"})
        self.assertEqual(result.archetype, "commodity producer")
        self.assertEqual(result.source, "offline_heuristic")

    def test_offline_baseline_without_evidence(self):
        result = classify_company(object(), [], {"industry": "Banks - Diversified", "sector": "Financial Services"})
        self.assertEqual(result.archetype, "bank")
        self.assertEqual(result.source, "offline_heuristic")

    def test_open_vocabulary_unfamiliar_business_is_not_forced(self):
        payload = {
            "archetype": "payments network",
            "archetype_evidence_ids": ["E1"],
            "sector": "Financial services infrastructure",
            "industry": "Card networks",
            "descriptive": {"business_model": "two-sided network", "revenue_mechanism": "interchange + fees"},
            "canonical_concepts": ["credit", "consumer_demand"],
            "template_candidates": [{"template_id": "consolidated_fcff_dcf", "rationale": "mature cash generator", "evidence_ids": ["E1"]}],
            "claims": [{"statement": "payment network", "evidence_ids": ["E1"], "category": "fact"}],
        }
        result = classify_company(_FakeClient(payload), EVIDENCE, {"sector": "Financials", "industry": "Credit Services"}, available_templates=["consolidated_fcff_dcf"])
        self.assertEqual(result.archetype, "payments network")
        self.assertEqual(result.source, "ai")
        self.assertIn("credit", result.canonical_concepts)
        self.assertEqual(result.template_candidates[0]["template_id"], "consolidated_fcff_dcf")

    def test_uncited_controlled_identifier_falls_back_to_baseline_archetype(self):
        payload = {"archetype": "bank", "sector": "Financials", "descriptive": {}, "canonical_concepts": ["credit"]}
        # No claims at all -> validate_citations does not raise; but let's simulate an invented id.
        payload["claims"] = [{"statement": "x", "evidence_ids": ["NOT_PRESENT"], "category": "fact"}]
        result = classify_company(_FakeClient(payload), EVIDENCE, {"industry": "Software", "sector": "Technology"})
        # Invented citation -> rejected grounding -> baseline archetype kept.
        self.assertEqual(result.archetype, "operating company")
        self.assertEqual(result.source, "ai_ungrounded")

    def test_unknown_template_candidate_is_rejected(self):
        payload = {
            "archetype": "operating company",
            "sector": "Technology",
            "template_candidates": [{"template_id": "invented_template_xyz", "rationale": "n/a", "evidence_ids": ["E1"]}],
            "claims": [{"statement": "software", "evidence_ids": ["E1"], "category": "fact"}],
        }
        result = classify_company(_FakeClient(payload), EVIDENCE, {"sector": "Technology"}, available_templates=["consolidated_fcff_dcf"])
        self.assertEqual(result.template_candidates, [])
        self.assertTrue(any("not_in_registry" in w for w in result.warnings))

    def test_new_concept_is_preserved_not_aliased(self):
        payload = {
            "archetype": "logistics platform",
            "archetype_evidence_ids": ["E1"],
            "sector": "Industrials",
            "canonical_concepts": ["supply_chain", "custom_last_mile_network"],
            "claims": [{"statement": "logistics", "evidence_ids": ["E1"], "category": "fact"}],
        }
        result = classify_company(_FakeClient(payload), EVIDENCE, {"sector": "Industrials"})
        self.assertIn("supply_chain", result.canonical_concepts)
        self.assertIn("custom_last_mile_network", result.new_concepts)
        self.assertNotIn("custom_last_mile_network", result.canonical_concepts)

    def test_uncited_archetype_reverts_to_baseline(self):
        # AI claims a bank but provides no archetype evidence -> revert to baseline.
        payload = {"archetype": "bank", "sector": "Technology", "claims": [{"statement": "s", "evidence_ids": ["E1"], "category": "fact"}]}
        result = classify_company(_FakeClient(payload), EVIDENCE, {"industry": "Software", "sector": "Technology"})
        self.assertEqual(result.archetype, "operating company")
        self.assertTrue(any("archetype_uncited_reverted" in w for w in result.warnings))

    def test_business_scopes_only_from_sourced_facts(self):
        # No facts -> no scopes (rules stay UNKNOWN), narrative text never used.
        self.assertEqual(business_scopes_from_facts("equity REIT", {}), {})
        scopes = business_scopes_from_facts("equity REIT", {"affo_per_share": 1.75})
        self.assertEqual(scopes["reit_affo"]["affo_ps"], 1.75)
        bank = business_scopes_from_facts("bank", {"cet1_ratio": 0.12})
        self.assertEqual(bank["bank_capital"]["cet1_ratio"], 0.12)


if __name__ == "__main__":
    unittest.main()
