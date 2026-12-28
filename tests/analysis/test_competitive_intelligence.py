"""Focused offline tests for evidence-grounded competitive intelligence."""

from __future__ import annotations

import copy
import json
import unittest

from invest.analysis.competitive_intelligence import build_competitive_intelligence


def _ev(evidence_id, text, *, kind="filing_excerpt", provider="SEC EDGAR filing", **extra):
    record = {"evidence_id": evidence_id, "text": text, "kind": kind, "provider": provider, "source_url": f"https://example.test/{evidence_id}"}
    record.update(extra)
    return record


class CompetitiveIntelligenceTests(unittest.TestCase):
    def test_competitor_and_substitute_extraction_with_peer_rows(self):
        evidence = [
            _ev(
                "E1",
                "Our principal competitors include Acme Corp (NASDAQ: ACME) and Beta Systems (NYSE: BETA). "
                "Customers could use substitute spreadsheets from Gamma Tools instead of our product.",
            )
        ]
        peers = {
            "peer_metrics": {
                "ACME": {"name": "Acme Corp", "ticker": "ACME", "included": True, "cik": "123"},
                "SUBJ": {"name": "Subject Co", "ticker": "SUBJ", "included": True, "cik": "999"},
                "ECON": {"name": "Econ Peer Ltd", "ticker": "ECON", "included": True, "cik": "456"},
            },
            "baskets": {"direct_competitors": ["ACME"], "economic_comparables": ["ECON"]},
        }
        result = build_competitive_intelligence(evidence, ticker="SUBJ", name="Subject Co", peers=peers)

        direct = result["competitive_landscape"]["direct_competitors"]
        self.assertIn("Beta Systems", [row["name"] for row in direct])
        acme = next(row for row in direct if row["ticker"] == "ACME")
        self.assertEqual(acme["source_type"], "peer_data")
        self.assertEqual(acme["verification_status"], "verified")
        substitutes = result["competitive_landscape"]["substitutes"]
        self.assertTrue(any("Gamma Tools" in row["name"] for row in substitutes))
        self.assertNotIn("SUBJ", [row.get("ticker") for row in direct])
        econ = result["competitive_landscape"]["economic_comparables"]
        self.assertIn("ECON", [row.get("ticker") for row in econ])

    def test_emerging_and_open_source_alternatives(self):
        evidence = [
            _ev(
                "E1",
                "Emerging competitors include Delta Robotics Ltd. Open-source alternatives such as Epsilon Tools and internally developed tools could substitute for our software.",
            )
        ]
        result = build_competitive_intelligence(evidence)
        self.assertIn("Delta Robotics Ltd", [row["name"] for row in result["competitive_landscape"]["emerging_competitors"]])
        open_rows = result["competitive_landscape"]["open_source_internal_alternatives"]
        self.assertTrue(any("Epsilon Tools" in row["name"] for row in open_rows))

    def test_management_assertion_distinguished_from_evidenced_moat(self):
        evidence = [
            _ev("E1", "Management said our strong brand and pricing power drive customer loyalty.", kind="earnings_release_excerpt", provider="Company release"),
            _ev(
                "E2",
                "Independent analysts noted high switching costs, with 94% of enterprise customers renewing in 2025.",
                kind="news_headline",
                provider="Reuters",
            ),
        ]
        result = build_competitive_intelligence(evidence)
        by_mechanism = {(row["mechanism"], row["status"]) for row in result["moat"]["advantages"]}
        self.assertIn(("brand_and_pricing_power", "management_assertion"), by_mechanism)
        self.assertIn(("switching_costs", "evidenced"), by_mechanism)

    def test_longitudinal_retention_decline_from_operating_drivers(self):
        drivers = {
            "drivers": [
                {"kind": "net_retention", "value": 1.20, "period_end": "2023-12-31", "status": "validated", "evidence_ids": ["D1"], "unit": "ratio"},
                {"kind": "net_retention", "value": 1.15, "period_end": "2024-12-31", "status": "validated", "evidence_ids": ["D2"], "unit": "ratio"},
                {"kind": "net_retention", "value": 1.09, "period_end": "2025-12-31", "status": "validated", "evidence_ids": ["D3"], "unit": "ratio"},
            ]
        }
        result = build_competitive_intelligence([], operating_drivers=drivers)
        retention = next(row for row in result["moat"]["deterioration_indicators"] if row["indicator"] == "retention_churn_decline")
        self.assertEqual(retention["status"], "observed")
        self.assertEqual([point["value"] for point in retention["values"]], [1.20, 1.15, 1.09])
        link = next(row for row in result["assumption_links"] if row["assumption"] == "revenue_growth" and row["status"] == "evidenced")
        self.assertEqual(link["direction"], "risk")
        self.assertIn("D1", link["evidence_ids"])

    def test_longitudinal_retention_from_dated_evidence(self):
        evidence = [
            _ev("E1", "Net retention was 120% for the year ended December 31, 2024."),
            _ev("E2", "Net retention declined to 108% for the year ended December 31, 2025."),
        ]
        result = build_competitive_intelligence(evidence)
        retention = next(row for row in result["moat"]["deterioration_indicators"] if row["indicator"] == "retention_churn_decline")
        self.assertEqual(retention["status"], "observed")

    def test_measurable_ai_revenue_with_definition_caveat(self):
        evidence = [
            _ev(
                "E1",
                "Reportable AI revenue was over $4.5 billion in fiscal 2025. "
                "The definition includes bundled cloud services and existing licences, and the company did not disclose whether this revenue cannibalised existing licence revenue. "
                "Management called the AI platform revolutionary and world-class.",
            )
        ]
        result = build_competitive_intelligence(evidence)
        disruption = next(row for row in result["disruptions"] if row["topic"] == "artificial_intelligence")
        self.assertEqual(len(disruption["measurable_revenue"]), 1)
        row = disruption["measurable_revenue"][0]
        self.assertEqual(row["value"], 4.5)
        self.assertEqual(row["currency"], "USD")
        self.assertEqual(row["scale"], "billion")
        self.assertEqual(row["qualifier"], "over")
        self.assertIn("2025", row["period"])
        self.assertEqual(row["evidence_id"], "E1")
        self.assertEqual(row["incremental_vs_cannibalized"], "not_disclosed")
        self.assertIn("bundled", (row["definition_scope"] or "").lower())
        self.assertIn("bundled", row["definition_caveat"])
        self.assertTrue(any("revolutionary" in item["excerpt"] for item in disruption["marketing_assertions"]))
        self.assertEqual(disruption["dimensions"]["cannibalization"]["status"], "evidenced")

    def test_infrastructure_expensed_capitalised_and_unknown(self):
        expensed = build_competitive_intelligence([_ev("E1", "AI infrastructure costs of $800 million in 2025 were expensed as incurred.")])
        expensed_row = next(row for row in expensed["disruptions"] if row["topic"] == "artificial_intelligence")
        self.assertEqual(expensed_row["infrastructure_costs"]["treatment"], "expensed")
        self.assertEqual(expensed_row["infrastructure_costs"]["costs"][0]["value"], 800.0)

        capitalised = build_competitive_intelligence([_ev("E1", "AI data centre capital expenditure of $1.2 billion in 2025 was capitalized as construction in progress.")])
        capitalised_row = next(row for row in capitalised["disruptions"] if row["topic"] == "artificial_intelligence")
        self.assertEqual(capitalised_row["infrastructure_costs"]["treatment"], "capitalised")

        unknown = build_competitive_intelligence([_ev("E1", "AI infrastructure costs rose in 2025 as the company expanded capacity.")])
        unknown_row = next(row for row in unknown["disruptions"] if row["topic"] == "artificial_intelligence")
        self.assertEqual(unknown_row["infrastructure_costs"]["treatment"], "unknown")

    def test_no_fabricated_claims_from_empty_evidence(self):
        result = build_competitive_intelligence([])
        self.assertFalse(result["available"])
        self.assertEqual(result["competitive_landscape"]["direct_competitors"], [])
        self.assertTrue(result["competitive_landscape"]["gaps"])
        self.assertEqual(result["moat"]["advantages"], [])
        self.assertTrue(all(row["status"] == "insufficient_evidence" for row in result["moat"]["deterioration_indicators"]))
        self.assertEqual(result["disruptions"], [])
        self.assertEqual(result["assumption_links"], [])
        self.assertTrue(all(row["status"] == "unavailable" for row in result["market_structure"]["findings"]))

    def test_generic_risk_language_is_not_an_observed_threat(self):
        evidence = [_ev("E1", "Risk factors: competition could intensify and pricing pressure may increase if we are unable to differentiate. We believe we have a strong brand.")]
        result = build_competitive_intelligence(evidence)
        pricing = next(row for row in result["moat"]["deterioration_indicators"] if row["indicator"] == "pricing_pressure")
        self.assertEqual(pricing["status"], "insufficient_evidence")
        self.assertEqual(pricing["basis"], "generic_risk_language_only")
        self.assertFalse(any(row["status"] == "evidenced" for row in result["moat"]["advantages"]))
        self.assertEqual(result["competitive_landscape"]["direct_competitors"], [])

    def test_market_structure_evidenced_or_unavailable(self):
        evidence = [
            _ev(
                "E1",
                "The total addressable market was $80 billion in 2025 and is expected to grow 12% annually. The top five suppliers account for 70% of the market.",
            )
        ]
        result = build_competitive_intelligence(evidence)
        by_topic = {row["topic"]: row for row in result["market_structure"]["findings"]}
        self.assertEqual(by_topic["addressable_market_size"]["value"], 80.0)
        self.assertEqual(by_topic["addressable_market_size"]["scale"], "billion")
        self.assertEqual(by_topic["market_growth"]["percent"], 12.0)
        self.assertEqual(by_topic["concentration"]["status"], "evidenced")
        self.assertEqual(by_topic["barriers_to_entry"]["status"], "unavailable")

    def test_deterministic_ordering(self):
        evidence = [
            _ev("E2", "Reportable AI revenue was $2 billion in 2025. Net retention was 115% in 2024."),
            _ev("E1", "Our principal competitors include Acme Corp (NASDAQ: ACME). Net retention was 120% in 2023."),
            _ev("E3", "Independent analysts noted high switching costs, with 94% of customers renewing in 2025.", kind="news_headline", provider="Reuters"),
        ]
        peers_a = {"peer_metrics": {"ACME": {"name": "Acme Corp", "ticker": "ACME", "included": True, "cik": "1"}}, "baskets": {"direct_competitors": ["ACME"]}}
        peers_b = {"baskets": {"direct_competitors": ["ACME"]}, "peer_metrics": {"ACME": {"cik": "1", "included": True, "ticker": "ACME", "name": "Acme Corp"}}}
        first = build_competitive_intelligence(evidence, peers=peers_a)
        second = build_competitive_intelligence(list(reversed(copy.deepcopy(evidence))), peers=peers_b)
        self.assertEqual(first, second)

    def test_excluded_peer_row_is_not_a_competitor(self):
        peers = {"peer_metrics": {"BAD": {"name": "Excluded Peer", "ticker": "BAD", "included": False, "reason": "economic_similarity_fail"}}}
        result = build_competitive_intelligence([], peers=peers)
        self.assertEqual(result["competitive_landscape"]["direct_competitors"], [])

    def test_abbreviated_money_scale(self):
        result = build_competitive_intelligence([_ev("E1", "AI revenue of $400m in 2025.")])
        row = result["disruptions"][0]["measurable_revenue"][0]
        self.assertEqual(row["value"], 400.0)
        self.assertEqual(row["scale"], "million")

    def test_json_serializable(self):
        result = build_competitive_intelligence([_ev("E1", "AI revenue of $3 billion in 2025 included support services.")], ticker="ACME")
        encoded = json.dumps(result, sort_keys=True)
        self.assertIn("competitive_intelligence_v1", encoded)
        self.assertIn("artificial_intelligence", encoded)


if __name__ == "__main__":
    unittest.main()
