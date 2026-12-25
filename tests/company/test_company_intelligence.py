"""Tests for generic company intelligence, peers, guidance and AI validation."""

import json
import tempfile
import unittest
from pathlib import Path

from invest.company.ai import (
    BudgetExceededError,
    CitationError,
    GroundingError,
    OpenAIClient,
    validate_citations,
    validate_claim_grounding,
)
from invest.company.analysis import (
    TAG_KEYWORDS,
    _classify_business_model,
    _infer_region,
    _name_keys,
    _tag_text,
    build_company_case_report,
    replay_company_case_report,
)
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

    def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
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
        statement = "Overview Ferrari luxury brand racing sports cars" if not self.invalid_citation else f"{role} claim"
        return {
            "role": role,
            "claims": [{"statement": statement, "evidence_ids": [citation], "category": "fact"}],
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

    def test_expanded_taxonomy_preserves_company_fixture_results(self):
        companies = {c["company_id"]: c for c in self.report["companies"]}
        ferrari_tags = set(companies["ferrari"]["business_model"]["tags"])
        salesforce_tags = set(companies["salesforce"]["business_model"]["tags"])
        self.assertTrue({"automotive", "luxury", "brand", "manufacturing"} <= ferrari_tags)
        self.assertTrue({"software", "subscription"} <= salesforce_tags)
        self.assertNotIn("brand", salesforce_tags)
        self.assertNotIn("real_estate", salesforce_tags)
        self.assertEqual(
            companies["ferrari"]["business_model"]["classification"],
            "luxury automotive manufacturer with brand-led pricing and controlled volumes",
        )
        self.assertEqual(
            companies["salesforce"]["business_model"]["classification"],
            "subscription enterprise cloud software platform",
        )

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
        # Independent discovery must find economically relevant companies outside the predefined candidate list.
        outside = peers["independent_discovery"]["accepted_outside_predefined_list"]
        self.assertIn("porsche", outside)
        self.assertIn("moncler", outside)
        self.assertTrue(all(peer["origin"] == "independent_catalog" for peer in peers["accepted_peers"] if peer["company_id"] in outside))
        self.assertTrue(all(peer["identity_verification"] for peer in peers["accepted_peers"] if peer["company_id"] in outside))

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
        self.assertGreaterEqual(len(self.report["structured_next_milestone"]["driver_hypotheses"]), 4)
        for hypothesis in self.report["structured_next_milestone"]["driver_hypotheses"]:
            self.assertTrue(hypothesis["evidence_ids"])
            for eid in hypothesis["evidence_ids"]:
                self.assertIn(eid, evidence_ids)

    def test_segment_basis_coverage_estimates_and_clean_tags(self):
        companies = {c["company_id"]: c for c in self.report["companies"]}
        ferrari = companies["ferrari"]
        coverage = ferrari["segments"]["coverage"]
        self.assertIn("Not presented as reportable operating segments", coverage["basis"])
        self.assertTrue(coverage["revenue_complete"])
        self.assertFalse(coverage["sufficient_for_dependency_analysis"]["profit_or_asset_level_exposure"])
        self.assertFalse(coverage["sufficient_for_dependency_analysis"]["geographic_exposure"])
        self.assertTrue(coverage["missing"])
        self.assertTrue(all(not row["values_available"] for row in ferrari["segments"]["geographic_composition"]))
        salesforce = companies["salesforce"]
        estimates = salesforce["segments"]["estimates"]
        self.assertEqual({item["segment_id"] for item in estimates}, {"subscription_support", "professional_services"})
        self.assertTrue(all(item["category"] == "estimate" for item in estimates))
        self.assertEqual(salesforce["segments"]["coverage"]["guidance_by_segment"], "not_disclosed")
        # Boilerplate "other brands featured herein" must not create a brand/real-estate tag.
        self.assertNotIn("brand", salesforce["business_model"]["tags"])
        self.assertNotIn("real_estate", salesforce["business_model"]["tags"])
        self.assertTrue(all("pricing power" not in claim["statement"].lower() for claim in salesforce["competitive_position"]["advantages"]))
        self.assertIn("third-party news feed is not integrated", " ".join(self.report["limitations"]).lower())
        self.assertIn("peer financial metrics are largely unavailable", " ".join(self.report["limitations"]).lower())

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

    def test_ai_grounding_rejects_valid_id_with_unsupported_claim(self):
        class GroundingFake(FakeAI):
            """Fake AI returning a valid evidence ID but an unsupported numeric/topical claim."""

            def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
                del role, system, user, max_output_tokens
                return {
                    "role": "business_model",
                    "claims": [{"statement": "Ferrari revenue rose 50% due to oil demand", "evidence_ids": ["FER_BUSINESS"], "category": "fact"}],
                    "key_findings": [],
                    "unknowns": [],
                    "driver_hypotheses": [],
                }

        report = build_company_case_report(company_ids=("ferrari",), ai_client=GroundingFake())
        status = report["companies"][0]["ai_analysis"]["status"]
        self.assertFalse(report["companies"][0]["ai_analysis"]["outputs"])
        self.assertTrue(any("grounding" in error for error in status["errors"]))
        evidence_by_id = {e["evidence_id"]: e for e in report["evidence_register"]}
        with self.assertRaises(GroundingError):
            validate_claim_grounding(
                {"claims": [{"statement": "Revenue rose 50% due to oil", "evidence_ids": ["FER_BUSINESS"], "category": "fact"}]},
                evidence_by_id,
            )
        with self.assertRaises(GroundingError):
            validate_claim_grounding(
                {"claims": [{"statement": "Demand from Mars expanded", "evidence_ids": ["SF_BUSINESS"], "category": "fact"}]},
                evidence_by_id,
            )
        # A derived numeric claim supported by cited facts is accepted.
        stats = validate_claim_grounding(
            {"claims": [{"statement": "Cars and spare parts were approximately 84% of revenue", "evidence_ids": ["FER_SEGMENTS"], "category": "estimate"}]},
            evidence_by_id,
        )
        self.assertEqual(stats["supported"], 1)

    def test_independent_ai_peer_proposal_resolution(self):
        class PeerFake(FakeAI):
            """Fake AI proposing a peer outside the predefined candidate list."""

            def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
                payload = super().chat_json(role, system, user, max_output_tokens=max_output_tokens)
                if role == "peer_discovery":
                    payload["selected_peer_ids"] = ["Porsche AG", "Not A Listed Company"]
                return payload

        report = build_company_case_report(company_ids=("ferrari",), ai_client=PeerFake())
        discovery = report["companies"][0]["peer_discovery"]["independent_discovery"]
        self.assertIn("porsche", discovery["ai_proposals_resolved"])
        self.assertTrue(discovery["ai_proposals_rejected"])
        porsche = next(p for p in report["companies"][0]["peer_discovery"]["accepted_peers"] if p["company_id"] == "porsche")
        self.assertTrue(porsche["ai_proposed"])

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


class TaxonomyHelpersTests(unittest.TestCase):
    """Focused tests for the expanded deterministic taxonomy helpers."""

    def test_tag_keywords_taxonomy_covers_required_business_models(self):
        required = {
            "luxury",
            "brand",
            "fashion",
            "retail",
            "consumer_goods",
            "food_beverage",
            "automotive",
            "manufacturing",
            "aerospace_defense",
            "chemicals",
            "materials",
            "construction",
            "software",
            "cloud",
            "subscription",
            "semiconductor",
            "electronics",
            "technology",
            "internet",
            "ai",
            "media",
            "gaming",
            "telecom",
            "healthcare",
            "pharmaceuticals",
            "biotechnology",
            "medical_devices",
            "financial_services",
            "banking",
            "insurance",
            "asset_management",
            "payments",
            "real_estate",
            "reit",
            "oil_gas",
            "utilities",
            "renewable_energy",
            "mining",
            "hospitality",
            "transportation",
            "airlines",
            "professional_services",
            "education",
            "agriculture",
            "conglomerate",
        }
        self.assertTrue(required <= set(TAG_KEYWORDS))
        self.assertGreaterEqual(len(TAG_KEYWORDS), 35)
        self.assertTrue(all(keywords for keywords in TAG_KEYWORDS.values()))

    def test_tag_text_classifies_diverse_business_descriptions(self):
        cases = {
            "A commercial bank providing retail banking, lending and deposit services.": {"banking"},
            "An integrated oil & gas producer with upstream exploration, refining and natural gas operations.": {"oil_gas"},
            "A biotechnology company developing pharmaceuticals, biologics and gene therapy treatments through clinical trials.": {"biotechnology", "pharmaceuticals"},
            "A real estate investment trust that invests in gaming, hospitality, and entertainment properties.": {"real_estate", "reit", "gaming", "hospitality"},
            "An Italian luxury fashion brand designing ready-to-wear apparel and leather goods.": {"luxury", "fashion", "brand"},
            "A cloud software company offering subscription-based enterprise cloud computing and SaaS applications.": {"software", "cloud", "subscription"},
            "A semiconductor manufacturer producing photolithography equipment and wafers for chipmakers.": {"semiconductor"},
        }
        for text, expected in cases.items():
            tags = _tag_text(text)
            self.assertTrue(expected <= tags, msg=f"{text!r} -> {sorted(tags)}")

    def test_tag_text_phrase_matching_and_false_positive_guards(self):
        self.assertIn("fashion", _tag_text("ready-to-wear and ready to wear clothing"))
        self.assertIn("real_estate", _tag_text("real-estate investment trusts"))
        self.assertIn("banking", _tag_text("commercial banks and banking groups"))
        self.assertNotIn("banking", _tag_text("The company emerged from bankruptcy protection."))
        self.assertNotIn("automotive", _tag_text("The company manufactures carpets."))
        boilerplate = "Acme and its logo are registered trademarks of Acme Corp. Other brands featured herein may be trademarks of their respective owners. All rights reserved. Copyright 2026 Acme."
        self.assertEqual(_tag_text(boilerplate), set())
        self.assertEqual(_tag_text("Sales and marketing expenses increased."), set())
        self.assertEqual(_tag_text("Financial statements and financial condition are discussed."), set())

    def test_infer_region_covers_new_countries_cities_and_boundaries(self):
        cases = {
            "Headquartered in Toronto, Canada.": "us",
            "A manufacturer in Detroit, Michigan.": "us",
            "A company based in Indiana.": "us",
            "Based in Munich, Germany.": "europe",
            "A UK-based bank listed in London.": "europe",
            "A company in Zurich, Switzerland.": "europe",
            "A company in Tokyo, Japan.": "asia",
            "A listed company in Shanghai, China.": "asia",
            "A biotech company in Mumbai, India.": "asia",
            "A start-up in Singapore.": "asia",
            "A company headquartered in Sydney, Australia.": "asia",
            "A company operating in Taiwan and South Korea.": "asia",
            "A company registered in Auckland, New Zealand.": "asia",
            "A company with no disclosed headquarters.": "unknown",
        }
        for text, expected in cases.items():
            self.assertEqual(_infer_region(text), expected, msg=text)
        self.assertEqual(_infer_region("Indiana"), "us")
        self.assertEqual(_infer_region("India"), "asia")

    def test_name_keys_strip_expanded_international_suffixes(self):
        cases = {
            "Porsche AG": "porsche",
            "Ferrari N.V.": "ferrari",
            "ASML Holding N.V.": "asml",
            "Foo S.A.": "foo",
            "Bar B.V.": "bar",
            "Baz S.p.A.": "baz",
            "Qux S.r.l.": "qux",
            "Acme GmbH": "acme",
            "Widget Pte. Ltd.": "widget",
            "Example Berhad": "example",
            "Parent Holdings": "parent",
            "Sub Group": "sub",
            "Nordic ASA": "nordic",
            "Helsinki Oyj": "helsinki",
            "Danmark A/S": "danmark",
            "Example S.C.A.": "example",
        }
        for raw, expected in cases.items():
            keys = _name_keys(raw)
            self.assertIn(expected, keys, msg=f"{raw!r} -> {sorted(keys)}")
        self.assertIn("ferrari n v", _name_keys("Ferrari N.V."))
        self.assertEqual(_name_keys(""), set())

    def test_classify_business_model_preserves_exact_and_new_rules(self):
        self.assertEqual(
            _classify_business_model({"luxury", "automotive", "brand", "manufacturing"}),
            "luxury automotive manufacturer with brand-led pricing and controlled volumes",
        )
        self.assertEqual(
            _classify_business_model({"software", "subscription", "cloud"}),
            "subscription enterprise cloud software platform",
        )
        self.assertEqual(_classify_business_model({"luxury", "fashion"}), "luxury brand and retail business")
        self.assertEqual(_classify_business_model({"automotive", "manufacturing"}), "automotive manufacturer")
        self.assertEqual(_classify_business_model(set()), "unclassified business model (insufficient evidence)")
        self.assertEqual(_classify_business_model({"semiconductor"}), "semiconductor and chip technology business")
        self.assertEqual(
            _classify_business_model({"real_estate", "reit", "gaming", "hospitality"}),
            "gaming and hospitality real estate investment trust",
        )
        self.assertEqual(_classify_business_model({"banking"}), "banking and lending institution")
        self.assertEqual(_classify_business_model({"insurance"}), "insurance and risk underwriting business")
        self.assertEqual(_classify_business_model({"oil_gas"}), "oil and gas production, refining or services business")
        self.assertEqual(_classify_business_model({"utilities"}), "regulated utility and power distribution business")
        self.assertEqual(
            _classify_business_model({"pharmaceuticals", "biotechnology"}),
            "biopharmaceutical research and development company",
        )
        self.assertEqual(_classify_business_model({"healthcare"}), "healthcare services or provider business")
        fallback = _classify_business_model({"zeta_tag", "alpha_tag"})
        self.assertEqual(fallback, _classify_business_model({"alpha_tag", "zeta_tag"}))
        self.assertIn("alpha_tag", fallback)
        self.assertIn("zeta_tag", fallback)


class PeriodConsistencyTests(unittest.TestCase):
    """Ratios must not mix TTM income with annual cash flows (7.2G #7)."""

    def _facts(self, periods):
        return {
            "revenue": 49_734.6,
            "operating_income": 15_564.9,
            "net_income": 14_766.7,
            "operating_cash_flow": 10_149.3,
            "capex": 688.2,
            "assets": 55_597.0,
            "total_debt": 14_463.0,
            "equity": 26_615.0,
            "cash_and_equivalents": 9_033.0,
            "_metric_periods": periods,
        }

    def test_mixed_period_fcf_margin_is_suppressed(self):
        from invest.company.analysis import _financial_metrics

        metrics = _financial_metrics(self._facts({"revenue": "ttm", "net_income": "ttm", "operating_cash_flow": "ttm", "capex": "annual"}))
        self.assertIsNone(metrics.get("fcf_margin"))
        self.assertIn("different periods", metrics.get("fcf_margin_suppressed_reason", ""))

    def test_mixed_period_cash_conversion_flag_is_unknown_not_misleading(self):
        from invest.company.analysis import _financial_metrics, _red_flags

        facts = self._facts({"revenue": "ttm", "net_income": "ttm", "operating_cash_flow": "annual", "capex": "annual"})
        metrics = _financial_metrics(facts)
        self.assertIsNone(metrics.get("cash_conversion"))
        flags = {f["name"]: f for f in _red_flags({"company_id": "x", "name": "X"}, facts, metrics, [])}
        self.assertEqual(flags["cash_conversion"]["status"], "unknown")
        self.assertIn("different periods", flags["cash_conversion"]["statement"])

    def test_same_period_cash_conversion_is_computed(self):
        from invest.company.analysis import _financial_metrics

        metrics = _financial_metrics(self._facts({"revenue": "ttm", "net_income": "ttm", "operating_cash_flow": "ttm", "capex": "ttm"}))
        self.assertAlmostEqual(metrics["cash_conversion"], 10_149.3 / 14_766.7, places=4)
        self.assertIsNotNone(metrics.get("fcf_margin"))
