"""7.2G.2 review #3: guidance/promise-ledger ownership is enforced at the shared boundary.

A peer's forward guidance must never become the analyzed subject's commitment. These tests
exercise :func:`invest.redflags.promise_ledger.build_ledger_inputs` (the shared ledger-input
boundary used by structured guidance and the red-flag context builder), including the explicit
``disclosures`` path and the context-builder call site.
"""

from __future__ import annotations

import unittest

from invest.redflags.context_builder import _default_guidance, build_payload_from_analysis
from invest.redflags.promise_ledger import build_ledger_inputs


def _evidence(evidence_id: str, company_id: str | None, text: str, kind: str = "filing_excerpt") -> dict:
    record = {
        "evidence_id": evidence_id,
        "kind": kind,
        "text": text,
        "available_at": "2026-02-01",
        "source_url": f"https://sec.gov/{evidence_id}",
    }
    if company_id is not None:
        record["company_id"] = company_id
    return record


def _analysis(evidence: list[dict]) -> dict:
    return {
        "ticker": "ACME",
        "identity": {"company_id": "acme", "ticker": "ACME"},
        "evidence": evidence,
        "financial_package": {
            "company_inputs": {
                "company_id": "acme",
                "reporting_currency": "USD",
                "history": [],
            }
        },
    }


class LedgerOwnershipTests(unittest.TestCase):
    def test_peer_and_unowned_evidence_never_becomes_subject_commitments(self):
        analysis = _analysis(
            [
                _evidence("SUBJ", "acme", "We expect FY2026 revenue growth of 10% to 12%."),
                _evidence("PEER", "peer_co", "We expect FY2026 revenue growth of 90%.", kind="peer_financial_metric"),
                _evidence("UNOWNED", None, "We expect FY2026 revenue growth of 75%.", kind="news_headline"),
            ]
        )
        out = build_ledger_inputs(analysis, as_of="2027-01-01")

        self.assertEqual({item["metric"] for item in out["commitments"]}, {"revenue_growth"})
        self.assertAlmostEqual(out["commitments"][0]["original"]["low"], 0.10)
        self.assertAlmostEqual(out["commitments"][0]["original"]["high"], 0.12)
        self.assertIn("excluded", " ".join(out["limitations"]))
        self.assertEqual(out["subject_id"], "acme")

    def test_explicit_peer_disclosures_are_dropped(self):
        disclosures = [
            {
                "text": "We expect FY2026 revenue growth of 50%.",
                "published": "2026-02-01",
                "kind": "peer_financial_metric",
                "company_id": "peer_co",
                "source_url": "https://peer.example/guidance",
            },
            {
                "text": "We expect FY2026 revenue growth of 10% to 12%.",
                "published": "2026-02-01",
                "kind": "filing_excerpt",
                "company_id": "acme",
                "source_url": "https://sec.gov/acme/guidance",
            },
        ]
        out = build_ledger_inputs(_analysis([]), as_of="2027-01-01", disclosures=disclosures, subject_id="acme")

        self.assertEqual(len(out["commitments"]), 1)
        self.assertAlmostEqual(out["commitments"][0]["original"]["low"], 0.10)
        self.assertIn("excluded", " ".join(out["limitations"]))

    def test_subject_identity_is_required_rather_than_accepting_all_evidence(self):
        analysis = {
            "evidence": [_evidence("SUBJ", "acme", "We expect FY2026 revenue growth of 10% to 12%.")],
            "financial_package": {"company_inputs": {"history": []}},
        }
        out = build_ledger_inputs(analysis, as_of="2027-01-01")

        self.assertEqual(out["commitments"], [])
        self.assertIn("subject issuer identity", " ".join(out["limitations"]))

    def test_context_builder_default_guidance_uses_the_subject_filter(self):
        analysis = _analysis(
            [
                _evidence("SUBJ", "acme", "We expect FY2026 revenue growth of 10% to 12%."),
                _evidence("PEER", "peer_co", "We expect FY2026 revenue growth of 90%.", kind="peer_financial_metric"),
            ]
        )
        block, limitations = _default_guidance(analysis, "2027-01-01", "acme")

        self.assertEqual({item["metric"] for item in block["commitments"]}, {"revenue_growth"})
        self.assertAlmostEqual(block["commitments"][0]["original"]["low"], 0.10)
        self.assertIn("excluded", " ".join(limitations))

    def test_payload_builder_derives_the_subject_id_from_the_financial_package(self):
        analysis = _analysis(
            [
                _evidence("SUBJ", "acme", "We expect FY2026 revenue growth of 10% to 12%."),
                _evidence("PEER", "peer_co", "We expect FY2026 revenue growth of 90%.", kind="peer_financial_metric"),
            ]
        )
        payload = build_payload_from_analysis(analysis, as_of="2027-01-01")
        commitments = payload["guidance"]["commitments"]

        self.assertEqual({item["metric"] for item in commitments}, {"revenue_growth"})
        self.assertAlmostEqual(commitments[0]["original"]["low"], 0.10)


if __name__ == "__main__":
    unittest.main()
