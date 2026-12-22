"""Tests for generic company intelligence, peers, guidance and AI validation."""

import json
import tempfile
import unittest
from pathlib import Path

from invest.company.ai import BudgetExceededError, CitationError, OpenAIClient, validate_citations
from invest.company.analysis import build_company_case_report, replay_company_case_report
from invest.data.http import CachedHttpClient
from invest.data.policies import ProviderPolicy
from invest.errors import AuthenticationError, EvidenceError
from invest.reporting.render import render_company_case_text, report_to_json


class FakeAI:
    """Fake structured AI client returning citations from supplied IDs."""

    def __init__(self, invalid_citation=False):
        self.invalid_citation = invalid_citation
        self.calls = []
        self.spent = 0.0

    def chat_json(self, role, system, user, *, max_output_tokens=700):
        """Return a citation-valid fake structured research response."""
        del max_output_tokens
        self.calls.append((role, system, user))
        evidence_ids = []
        marker = '"evidence_id": "'
        pos = 0
        while True:
            idx = user.find(marker, pos)
            if idx < 0:
                break
            start = idx + len(marker)
            end = user.find('"', start)
            evidence_ids.append(user[start:end])
            pos = end + 1
        citation = "UNKNOWN_ID" if self.invalid_citation else (evidence_ids[0] if evidence_ids else "FER_BUSINESS")
        return {
            "role": role,
            "claims": [{"statement": f"{role} claim", "evidence_ids": [citation], "category": "fact"}],
            "key_findings": [f"{role} finding"],
            "unknowns": ["management intent requires more evidence"],
            "driver_hypotheses": [],
            "selected_peer_ids": ["hermes", "toyota"],
        }

    def usage_summary(self):
        """Return synthetic token usage for the fake client."""
        return {
            "model": "fake",
            "calls": len(self.calls),
            "input_tokens": 100 * len(self.calls),
            "output_tokens": 20 * len(self.calls),
            "total_tokens": 120 * len(self.calls),
            "estimated_cost_usd": 0.0,
            "estimated_cost_eur": 0.0,
            "budget_eur": 3.0,
            "call_records": [],
        }


class CompanyCaseTests(unittest.TestCase):
    """Tests for generic company intelligence and AI validation."""

    @classmethod
    def setUpClass(cls):
        cls.report = build_company_case_report()

    def test_contrasting_business_models_and_real_metrics(self):
        companies = {c["company_id"]: c for c in self.report["companies"]}
        self.assertEqual(set(companies), {"ferrari", "salesforce"})
        ferrari = companies["ferrari"]
        self.assertIn("luxury automotive", ferrari["business_model"]["classification"])
        self.assertAlmostEqual(ferrari["facts"]["revenue"], 7145.768)
        self.assertAlmostEqual(ferrari["financial_metrics"]["net_margin"], 0.223841, places=4)
        self.assertAlmostEqual(ferrari["segments"]["segments"][0]["share"], 0.84, places=3)
        self.assertTrue(ferrari["segments"]["reconciliation"]["passed"])
        salesforce = companies["salesforce"]
        self.assertIn("subscription enterprise cloud software", salesforce["business_model"]["classification"])
        self.assertAlmostEqual(salesforce["facts"]["revenue"], 41525.0)
        self.assertAlmostEqual(salesforce["segments"]["segments"][0]["share"], 0.949, places=3)
        self.assertTrue(salesforce["segments"]["reconciliation"]["passed"])
        self.assertEqual(ferrari["region"], "europe")
        self.assertEqual(salesforce["region"], "us")

    def test_ferrari_peer_discovery_separate_baskets_and_rejections(self):
        ferrari = next(c for c in self.report["companies"] if c["company_id"] == "ferrari")
        peers = ferrari["peer_discovery"]
        accepted = [p["company_id"] for p in peers["accepted_peers"]]
        self.assertIn("hermes", accepted)
        self.assertIn("toyota", accepted)
        self.assertNotIn("ferrari", accepted)
        self.assertIn("luxury", " ".join(peers["separate_baskets"].keys()))
        self.assertIn("automotive", " ".join(peers["separate_baskets"].keys()))
        rejected = [p["company_id"] for p in peers["rejected_peers"]]
        self.assertIn("vici", rejected)
        self.assertTrue(peer for peer in peers["rejected_peers"] if peer["company_id"] == "vici")
        self.assertEqual(peers["valid_financial_sample"], [])

    def test_red_flags_guidance_accuracy_and_evidence_traceability(self):
        companies = {c["company_id"]: c for c in self.report["companies"]}
        sf_flags = {f["name"]: f for f in companies["salesforce"]["red_flags"]}
        self.assertEqual(sf_flags["restructuring"]["status"], "flagged")
        self.assertEqual(sf_flags["segment_concentration"]["status"], "flagged")
        f_flags = {f["name"]: f for f in companies["ferrari"]["red_flags"]}
        self.assertEqual(f_flags["cash_conversion"]["status"], "clear")
        self.assertTrue(self.report["realized_guidance_accuracy"][0]["hit"])
        evidence_ids = {e["evidence_id"] for e in self.report["evidence_register"]}
        for company in self.report["companies"]:
            for flag in company["red_flags"]:
                for eid in flag["evidence_ids"]:
                    self.assertIn(eid, evidence_ids)
        self.assertEqual(len(self.report["structured_next_milestone"]["driver_hypotheses"]), 4)

    def test_shared_conditions_integration_and_currency_geography_distinction(self):
        company = self.report["companies"][0]
        context = company["shared_conditions_integration"]
        self.assertIn("risk_bands", context)
        self.assertIn("event_duration", context)
        self.assertIn("condition_ids", context)
        sector = next(s for s in self.report.get("company_sector_rows", [])) if "company_sector_rows" in self.report else None
        self.assertIsNone(sector)
        self.assertEqual(company["shared_conditions_integration"]["region"], "europe")
        self.assertEqual(self.report["separation"]["ai_mode"], "offline_fallback")

    def test_fake_ai_calls_citation_validation_and_prompt_injection_guard(self):
        fake = FakeAI()
        report = build_company_case_report(company_ids=("ferrari",), ai_client=fake)
        self.assertEqual(report["separation"]["ai_mode"], "live")
        self.assertEqual(len(fake.calls), 7)
        self.assertIn("untrusted data", fake.calls[0][1].lower())
        self.assertIn("business_model", report["companies"][0]["ai_analysis"]["outputs"])
        bad = FakeAI(invalid_citation=True)
        degraded = build_company_case_report(company_ids=("ferrari",), ai_client=bad)
        self.assertTrue(degraded["companies"][0]["ai_analysis"]["status"]["errors"])
        self.assertEqual(degraded["companies"][0]["business_model"]["classification"], "luxury automotive manufacturer with brand-led pricing and controlled volumes")

    def test_citation_validator_budget_guard_and_auth_error(self):
        validate_citations({"claims": [{"evidence_ids": ["A"]}]}, {"A"})
        with self.assertRaises(CitationError):
            validate_citations({"claims": [{"evidence_ids": ["BAD"]}]}, {"A"})

        class AuthTransport:
            """Transport returning an authentication failure."""

            def request(self, *_args):
                """Return a 401 authentication error."""
                return 401, "application/json", b'{"error":"invalid_api_key"}', {}

        client = OpenAIClient(
            api_key="bad-key",
            http=CachedHttpClient(transport=AuthTransport(), policies={"openai": ProviderPolicy(provider="openai", display_name="OpenAI")}, min_interval_seconds=0),
        )
        with self.assertRaises(AuthenticationError):
            client.chat_json("test", "s", "u")
        self.assertEqual(client.usage_summary()["total_tokens"], 0)

        budget_client = OpenAIClient(api_key="x", budget_eur=0.000001)
        with self.assertRaises(BudgetExceededError):
            budget_client.chat_json("test", "system", "x" * 10000)

    def test_report_replay_and_tamper_rejection(self):
        report = build_company_case_report(company_ids=("ferrari", "salesforce"))
        round_trip = json.loads(report_to_json(report))
        replayed = replay_company_case_report(round_trip)
        self.assertEqual(replayed["manifest"]["fingerprint"], report["manifest"]["fingerprint"])
        self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
        text = render_company_case_text(report)
        self.assertIn("Ferrari N.V.", text)
        self.assertIn("peer", text.lower())
        tampered = json.loads(report_to_json(report))
        tampered["manifest"]["input_digests"]["companies.json"] = "0" * 64
        with self.assertRaises(EvidenceError):
            replay_company_case_report(tampered)
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(EvidenceError):
            build_company_case_report(company_ids=("ferrari",), fixtures=Path(tmp))
