"""Deterministic tests for the structured geopolitical exposure assessment (7.2G-R9)."""

from __future__ import annotations

import copy
import unittest
from datetime import UTC, datetime

from invest.analysis.geopolitical import investigate_geopolitical_exposure

AS_OF = datetime(2025, 3, 1, tzinfo=UTC)


def _identity(**overrides):
    base = {
        "company_id": "acme",
        "name": "Acme Corporation",
        "ticker": "ACME",
        "cik": "0000000001",
        "country": "United States",
    }
    base.update(overrides)
    return base


def _evidence(evidence_id: str, text: str, *, kind: str = "filing_excerpt", company_id: str = "acme", **overrides):
    record = {"evidence_id": evidence_id, "kind": kind, "company_id": company_id, "text": text}
    record.update(overrides)
    return record


def _conditions_event(**overrides):
    event = {
        "event_id": "FR-2024-001",
        "name": "Tariff on semiconductor manufacturing equipment",
        "jurisdiction": "China",
        "product_scope": "semiconductor manufacturing equipment",
        "event_start_date": "2024-05-01",
        "status": "active",
        "sources": {"sources": {"doc-1": {"url": "https://www.federalregister.gov/documents/2024/05/01/rule"}}},
    }
    event.update(overrides)
    return {"event_duration": event}


def _investigate(evidence, *, segments=None, conditions=None, identity=None, classification=None):
    return investigate_geopolitical_exposure(
        identity=identity or _identity(),
        classification=classification or {"primary_activity": "semiconductor manufacturing equipment"},
        segments=segments or {},
        evidence=evidence,
        conditions=conditions or {},
        as_of=AS_OF,
    )


def _reasons(result: dict) -> set[str]:
    return {row["reason"] for row in result["refusals"]}


class GeopoliticalExposureTests(unittest.TestCase):
    def test_sourced_revenue_split_populates_jurisdictions_and_full_coverage(self):
        evidence = [
            _evidence(
                "E-GEO-2024",
                "Geographic revenue: North America represented 55% of revenue, Europe 25% of revenue, and Asia 20% of revenue for fiscal 2024.",
                published_at="2025-02-15",
                metadata={"period_end": "2024-12-31"},
            )
        ]
        result = _investigate(evidence)

        self.assertTrue(result["available"])
        shares = {row["geography"]: row["value_or_share"] for row in result["jurisdictions"]}
        self.assertEqual(shares, {"North America": 0.55, "Europe": 0.25, "Asia": 0.2})
        for row in result["jurisdictions"]:
            self.assertEqual(row["metric"], "revenue")
            self.assertEqual(row["value_basis"], "share")
            self.assertEqual(row["reporting_period"], "FY2024")
            self.assertEqual(row["denominator"], "consolidated revenue")
            self.assertEqual(row["evidence_ids"], ["E-GEO-2024"])
            self.assertEqual(row["status"], "reported_share")
        self.assertTrue(result["coverage"]["revenue_geography_known"])
        self.assertFalse(result["coverage"]["assets_geography_known"])
        self.assertAlmostEqual(result["coverage"]["disclosed_share_covered"], 1.0)
        self.assertAlmostEqual(result["coverage"]["undisclosed_remainder"], 0.0)
        self.assertNotIn("share_sum_exceeds_100", _reasons(result))

    def test_share_from_geography_with_article_and_us_alias(self):
        result = _investigate([_evidence("E-US", "55% of revenue came from the US for FY2024.")])

        self.assertTrue(result["available"])
        self.assertEqual(len(result["jurisdictions"]), 1)
        self.assertEqual(result["jurisdictions"][0]["geography"], "United States")
        self.assertAlmostEqual(result["jurisdictions"][0]["value_or_share"], 0.55)

    def test_partial_split_records_undisclosed_remainder(self):
        result = _investigate([_evidence("E-PARTIAL", "North America represented 60% of revenue for fiscal 2024.")])

        self.assertTrue(result["available"])
        self.assertEqual(len(result["jurisdictions"]), 1)
        self.assertEqual(result["jurisdictions"][0]["geography"], "North America")
        self.assertAlmostEqual(result["jurisdictions"][0]["value_or_share"], 0.6)
        self.assertTrue(result["coverage"]["revenue_geography_known"])
        self.assertAlmostEqual(result["coverage"]["disclosed_share_covered"], 0.6)
        self.assertAlmostEqual(result["coverage"]["undisclosed_remainder"], 0.4)
        self.assertNotIn("revenue_geography_unknown", _reasons(result))
        self.assertTrue(any(item["issue"] == "Undisclosed revenue geography remainder" for item in result["monitoring_list"]))

    def test_headquarters_only_is_not_a_geography_split(self):
        result = _investigate([_evidence("E-HQ", "Acme Corporation is headquartered in the United States and provides software services globally.")])

        self.assertFalse(result["available"])
        self.assertEqual(result["jurisdictions"], [])
        self.assertFalse(result["coverage"]["revenue_geography_known"])
        self.assertFalse(result["coverage"]["assets_geography_known"])
        self.assertNotIn("United States", {row["geography"] for row in result["jurisdictions"]})
        self.assertIn("revenue_geography_unknown", _reasons(result))
        self.assertIn("assets_geography_unknown", _reasons(result))
        self.assertTrue(any("headquarters" in limitation.lower() or "domicile" in limitation.lower() for limitation in result["limitations"]))

    def test_domicile_near_share_is_not_attributed_to_revenue(self):
        result = _investigate([_evidence("E-HQ-NEAR", "Acme is headquartered in the United States and 55% of revenue came from abroad for fiscal 2024.")])

        self.assertFalse(result["available"])
        self.assertEqual(result["jurisdictions"], [])
        self.assertIn("revenue_geography_unknown", _reasons(result))

    def test_issuer_product_plus_dated_rule_creates_exposure_with_both_evidence_links(self):
        evidence = [
            _evidence(
                "E-RULE-001",
                "Tariff on semiconductor manufacturing equipment jurisdiction=China event_start=2024-05-01; Federal Register final rule.",
                kind="shared_condition_event",
                company_id="global",
                metadata={"event_id": "FR-2024-001"},
            ),
            _evidence("E-ISSUER-CHINA", "We sell semiconductor manufacturing equipment to customers in China and generate revenue there."),
        ]
        result = _investigate(evidence, conditions=_conditions_event())

        self.assertTrue(result["available"])
        self.assertEqual(len(result["exposures"]), 1)
        exposure = result["exposures"][0]
        self.assertEqual(exposure["jurisdiction"], "China")
        self.assertEqual(exposure["risk_type"], "tariff")
        self.assertIn("semiconductor", exposure["product_market_operation"].lower())
        self.assertEqual(exposure["issuer_link_evidence_ids"], ["E-ISSUER-CHINA"])
        self.assertEqual(exposure["external_rule_evidence_ids"], ["E-RULE-001"])
        self.assertEqual(exposure["status"], "identified_quantification_refused")
        self.assertFalse(result["coverage"]["revenue_geography_known"])
        self.assertIn("quantitative_exposure_refused_unknown_jurisdiction_share", _reasons(result))
        self.assertTrue(any(item["issue"] == "Tariff exposure: China" for item in result["monitoring_list"]))

    def test_exposure_with_known_jurisdiction_share_is_weighted_not_refused(self):
        evidence = [
            _evidence(
                "E-GEO-2024",
                "China represented 20% of revenue, North America 50% of revenue and Europe 30% of revenue for fiscal 2024.",
            ),
            _evidence(
                "E-RULE-001",
                "Tariff on semiconductor manufacturing equipment jurisdiction=China event_start=2024-05-01; Federal Register final rule.",
                kind="shared_condition_event",
                company_id="global",
                metadata={"event_id": "FR-2024-001"},
            ),
            _evidence("E-ISSUER-CHINA", "We sell semiconductor manufacturing equipment to customers in China and generate revenue there."),
        ]
        result = _investigate(evidence, conditions=_conditions_event())

        self.assertTrue(result["coverage"]["revenue_geography_known"])
        self.assertEqual(len(result["exposures"]), 1)
        exposure = result["exposures"][0]
        self.assertEqual(exposure["status"], "identified_with_disclosed_share")
        self.assertNotIn("quantitative_exposure_refused_unknown_jurisdiction_share", _reasons(result))
        self.assertTrue(any("20.0%" in limitation for limitation in exposure["limitations"]))

    def test_keyword_only_mention_is_a_lead_not_an_exposure(self):
        keyword = _evidence(
            "E-KEYWORD",
            "Tariffs, sanctions and geopolitical risk in China and Europe could affect the company.",
            kind="news_headline",
            published_at="2024-06-01",
        )
        result = _investigate([keyword])

        self.assertFalse(result["available"])
        self.assertEqual(result["exposures"], [])
        leads = {row["evidence_id"]: row for row in result["narrative_links"]["leads"]}
        self.assertIn("E-KEYWORD", leads)
        self.assertEqual(leads["E-KEYWORD"]["reason"], "keyword_mention_not_converted_to_sourced_exposure")
        self.assertIn("keyword", leads["E-KEYWORD"]["reason"])

    def test_adding_unrelated_country_keywords_does_not_change_exposures(self):
        base_evidence = [
            _evidence(
                "E-RULE-001",
                "Tariff on semiconductor manufacturing equipment jurisdiction=China event_start=2024-05-01; Federal Register final rule.",
                kind="shared_condition_event",
                company_id="global",
                metadata={"event_id": "FR-2024-001"},
            ),
            _evidence("E-ISSUER-CHINA", "We sell semiconductor manufacturing equipment to customers in China and generate revenue there."),
        ]
        base = _investigate(base_evidence, conditions=_conditions_event())
        variant = copy.deepcopy(base_evidence)
        variant.append(
            _evidence(
                "E-UNRELATED",
                "China, Europe, Russia, sanctions and tariffs are geopolitical risk keywords with no issuer product link.",
                kind="news_headline",
                published_at="2024-06-01",
            )
        )
        changed = _investigate(variant, conditions=_conditions_event())

        self.assertEqual(changed["exposures"], base["exposures"])
        self.assertEqual(changed["jurisdictions"], base["jurisdictions"])
        self.assertEqual(changed["coverage"], base["coverage"])
        self.assertIn("E-UNRELATED", {row["evidence_id"] for row in changed["narrative_links"]["leads"]})

    def test_share_sum_above_100_is_rejected(self):
        result = _investigate([_evidence("E-OVER", "North America represented 70% of revenue and Europe represented 40% of revenue for fiscal 2024.")])

        self.assertFalse(result["available"])
        self.assertEqual(result["jurisdictions"], [])
        self.assertIn("share_sum_exceeds_100", _reasons(result))
        refusal = next(row for row in result["refusals"] if row["reason"] == "share_sum_exceeds_100")
        self.assertIn("E-OVER", refusal["evidence_ids"])
        self.assertFalse(result["coverage"]["revenue_geography_known"])

    def test_contradictory_geography_share_is_rejected(self):
        evidence = [
            _evidence("E-CONFLICT-55", "North America represented 55% of revenue for fiscal 2024."),
            _evidence("E-CONFLICT-60", "North America represented 60% of revenue for fiscal 2024."),
        ]
        result = _investigate(evidence)

        self.assertFalse(result["available"])
        self.assertEqual(result["jurisdictions"], [])
        self.assertIn("contradictory_geography_share", _reasons(result))
        refusal = next(row for row in result["refusals"] if row["reason"] == "contradictory_geography_share")
        self.assertEqual(refusal["evidence_ids"], ["E-CONFLICT-55", "E-CONFLICT-60"])

    def test_amount_only_split_keeps_amount_and_refuses_share_weighting(self):
        result = _investigate([_evidence("E-AMOUNT", "China net sales were $5.0 billion for fiscal 2024.")])

        self.assertTrue(result["available"])
        self.assertEqual(len(result["jurisdictions"]), 1)
        row = result["jurisdictions"][0]
        self.assertEqual(row["geography"], "China")
        self.assertEqual(row["metric"], "revenue")
        self.assertEqual(row["value_basis"], "amount")
        self.assertAlmostEqual(row["value_or_share"], 5000.0)
        self.assertEqual(row["unit"], "USD_millions")
        self.assertTrue(result["coverage"]["revenue_geography_known"])
        self.assertIsNone(result["coverage"]["disclosed_share_covered"])
        self.assertIsNone(result["coverage"]["undisclosed_remainder"])
        self.assertIn("revenue_geography_share_undisclosed", _reasons(result))

    def test_amount_with_explicit_share_uses_share(self):
        result = _investigate([_evidence("E-AMOUNT-SHARE", "China net sales of $5.0 billion, or 10% of total revenue, for fiscal 2024.")])

        self.assertTrue(result["available"])
        self.assertEqual(len(result["jurisdictions"]), 1)
        row = result["jurisdictions"][0]
        self.assertEqual(row["geography"], "China")
        self.assertEqual(row["value_basis"], "share")
        self.assertAlmostEqual(row["value_or_share"], 0.1)
        self.assertAlmostEqual(result["coverage"]["disclosed_share_covered"], 0.1)
        self.assertAlmostEqual(result["coverage"]["undisclosed_remainder"], 0.9)

    def test_assets_geography_split_sets_assets_flag(self):
        result = _investigate([_evidence("E-ASSETS", "Total assets in North America were 45% of total assets for fiscal 2024.")])

        self.assertTrue(result["available"])
        self.assertEqual(len(result["jurisdictions"]), 1)
        row = result["jurisdictions"][0]
        self.assertEqual(row["metric"], "assets")
        self.assertEqual(row["geography"], "North America")
        self.assertAlmostEqual(row["value_or_share"], 0.45)
        self.assertTrue(result["coverage"]["assets_geography_known"])
        self.assertFalse(result["coverage"]["revenue_geography_known"])
        self.assertIn("revenue_geography_unknown", _reasons(result))

    def test_segment_geography_disclosure_is_used_and_order_independent(self):
        segments = {
            "period": "FY2024",
            "consolidated_revenue": 1000.0,
            "segments": [
                {"name": "North America", "revenue": 550.0},
                {"name": "Europe", "revenue": 250.0},
                {"name": "Asia", "revenue": 200.0},
            ],
        }
        base = _investigate([], segments=segments)
        reversed_rows = copy.deepcopy(segments)
        reversed_rows["segments"] = list(reversed(reversed_rows["segments"]))
        reordered = _investigate([], segments=reversed_rows)

        self.assertTrue(base["available"])
        self.assertEqual({row["geography"]: row["value_or_share"] for row in base["jurisdictions"]}, {"North America": 0.55, "Europe": 0.25, "Asia": 0.2})
        self.assertAlmostEqual(base["coverage"]["disclosed_share_covered"], 1.0)
        self.assertEqual(base["coverage"], reordered["coverage"])
        self.assertEqual(
            sorted((row["geography"], row["value_or_share"]) for row in base["jurisdictions"]),
            sorted((row["geography"], row["value_or_share"]) for row in reordered["jurisdictions"]),
        )

    def test_missing_reporting_period_is_refused(self):
        result = _investigate([_evidence("E-NO-PERIOD", "North America represented 55% of revenue.")])

        self.assertFalse(result["available"])
        self.assertEqual(result["jurisdictions"], [])
        self.assertIn("missing_reporting_period", _reasons(result))
        refusal = next(row for row in result["refusals"] if row["reason"] == "missing_reporting_period")
        self.assertEqual(refusal["evidence_ids"], ["E-NO-PERIOD"])

    def test_renaming_issuer_does_not_change_economics(self):
        evidence = [
            _evidence(
                "E-GEO-2024",
                "North America represented 55% of revenue, Europe 25% of revenue, and Asia 20% of revenue for fiscal 2024.",
            ),
            _evidence(
                "E-RULE-001",
                "Tariff on semiconductor manufacturing equipment jurisdiction=China event_start=2024-05-01; Federal Register final rule.",
                kind="shared_condition_event",
                company_id="global",
                metadata={"event_id": "FR-2024-001"},
            ),
            _evidence("E-ISSUER-CHINA", "We sell semiconductor manufacturing equipment to customers in China and generate revenue there."),
        ]
        base = _investigate(evidence, conditions=_conditions_event())
        renamed = _investigate(
            evidence,
            conditions=_conditions_event(),
            identity=_identity(name="Renamed Holdings", ticker="RENM", cik="0000000002"),
        )

        self.assertEqual(renamed["jurisdictions"], base["jurisdictions"])
        self.assertEqual(renamed["coverage"], base["coverage"])
        self.assertEqual(renamed["exposures"], base["exposures"])

    def test_rule_after_as_of_is_not_available(self):
        evidence = [
            _evidence(
                "E-RULE-FUTURE",
                "Tariff on semiconductor manufacturing equipment jurisdiction=China event_start=2026-05-01; Federal Register final rule.",
                kind="shared_condition_event",
                company_id="global",
                metadata={"event_id": "FR-2026-001"},
            ),
            _evidence("E-ISSUER-CHINA", "We sell semiconductor manufacturing equipment to customers in China and generate revenue there."),
        ]
        result = _investigate(evidence, conditions=_conditions_event(event_id="FR-2026-001", event_start_date="2026-05-01"))

        self.assertFalse(result["available"])
        self.assertEqual(result["exposures"], [])
        self.assertIn("external_rule_after_as_of", _reasons(result))


if __name__ == "__main__":
    unittest.main()
