"""7.2E-H2 tests: bounded, source-grounded AI investigation wiring (offline)."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest

from invest.redflags.ai_investigation import (
    plan_followups,
    run_controlled_investigation,
    verify_quantitative_claims,
)
from invest.redflags.models import ClaimCategory, Confidence, EligibilityEffect, Finding, Lifecycle, Materiality, Severity, Status


def _finding(rule_id, statement, severity=Severity.HIGH, status=Status.SERIOUS, category="accounting_and_financial_quality"):
    return Finding(
        finding_id=f"RF-{rule_id}",
        issuer_id="ACME",
        rule_id=rule_id,
        rule_version="1",
        category=category,
        subcategory="s",
        segment=None,
        detection="deterministic_rule",
        status=status,
        severity=severity,
        confidence=Confidence.MEDIUM,
        materiality=Materiality.MEDIUM,
        claim_category=ClaimCategory.CONFIRMED_FACT,
        lifecycle=Lifecycle.NEW,
        statement=statement,
        valuation_impact=EligibilityEffect.NONE,
    )


class FollowupTests(unittest.TestCase):
    def test_material_anomaly_produces_bounded_followups(self):
        findings = [
            _finding("ACC_RECEIVABLES", "Receivables grew 30% vs revenue 5%."),
            _finding("GOV_RELATED_PARTY", "material related party", category="management_and_governance"),
            _finding("ACC_LEVERAGE", "leverage warning", severity=Severity.MEDIUM, status=Status.WARNING),
        ]
        followups = plan_followups(findings, max_followups=2)
        self.assertEqual(len(followups), 2)
        self.assertEqual(followups[0]["rule_id"], "ACC_RECEIVABLES")
        self.assertTrue(any("payment-term" in c for c in followups[0]["candidate_causes"]))
        self.assertIn("role", followups[0])

    def test_no_anomaly_no_followup(self):
        self.assertEqual(plan_followups([_finding("ACC_LEVERAGE", "clear", severity=Severity.NONE, status=Status.CLEAR)]), [])


class ControlledInvestigationTests(unittest.TestCase):
    def _payload(self):
        return {
            "issuer_id": "ACME",
            "evidence": {
                "E1": {"evidence_id": "E1", "quote": "Receivables increased 30% to $1,300 million on revenue growth of 5%."},
                "E2": {"evidence_id": "E2", "quote": "The allowance for credit losses was unchanged at $50 million."},
            },
        }

    def test_offline_proposal_without_client(self):
        findings = [_finding("ACC_RECEIVABLES", "Receivables grew 30% vs revenue 5%.")]
        out = run_controlled_investigation(self._payload(), findings, client=None)
        self.assertEqual(out["mode"], "offline_proposal")
        self.assertTrue(out["followups"])
        for result in out["results"]:
            self.assertIn(result["status"], ("offline_proposal", "no_evidence"))

    def test_quantitative_claims_verified_and_flagged(self):
        evidence = [{"evidence_id": "E1", "text": "Receivables increased 30% to $1,300 million on revenue growth of 5%."}]
        claims = [
            {"statement": "Receivables grew 30% while revenue grew 5%.", "evidence_ids": ["E1"]},
            {"statement": "Receivables grew 40% while revenue grew 2%.", "evidence_ids": ["E1"]},
        ]
        verified = verify_quantitative_claims(claims, evidence)
        self.assertTrue(verified[0]["quantitative_verified"])
        self.assertFalse(verified[1]["quantitative_verified"])
        self.assertIn("40", verified[1]["unverified_numbers"])

    def test_privacy_statement_no_portfolio_data(self):
        out = run_controlled_investigation(self._payload(), [], client=None)
        self.assertIn("no portfolio", out["privacy"].lower())


if __name__ == "__main__":
    unittest.main()


class QuarantineTests(unittest.TestCase):
    def test_qualitative_claims_without_numbers_are_kept(self):
        from invest.redflags.ai_investigation import quarantine_unverified, verify_quantitative_claims

        evidence = [{"evidence_id": "E1", "text": "Receivables grew 30% on revenue growth of 5%."}]
        claims = [
            {"statement": "Board turnover is unknown from the supplied evidence.", "evidence_ids": ["E1"]},
            {"statement": "Receivables grew 30% while revenue grew 5%.", "evidence_ids": ["E1"]},
            {"statement": "Receivables grew 45% while revenue fell 3%.", "evidence_ids": ["E1"]},
        ]
        verified = verify_quantitative_claims(claims, evidence)
        kept = quarantine_unverified(verified)
        statements = [c["statement"] for c in kept]
        self.assertIn("Board turnover is unknown from the supplied evidence.", statements)  # no numbers -> kept
        self.assertIn("Receivables grew 30% while revenue grew 5%.", statements)  # grounded numbers -> kept
        self.assertNotIn("Receivables grew 45% while revenue fell 3%.", statements)  # bad numbers -> dropped

    def test_non_strict_grounding_keeps_supported_claims(self):
        from invest.company.ai import validate_claim_grounding

        evidence = {"E1": {"text": "The company uses indirect distribution channels including carriers and resellers."}}
        payload = {
            "claims": [
                {"statement": "The company uses indirect distribution channels including carriers.", "category": "fact", "evidence_ids": ["E1"]},
                {"statement": "A totally unrelated claim about martian weather patterns.", "category": "fact", "evidence_ids": ["E1"]},
            ]
        }
        stats = validate_claim_grounding(payload, evidence, strict=False)
        self.assertEqual(len(stats["unsupported"]), 1)
        self.assertGreaterEqual(stats["supported"], 1)
