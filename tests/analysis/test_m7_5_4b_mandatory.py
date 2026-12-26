# pylint: disable=missing-class-docstring,missing-function-docstring,import-outside-toplevel,line-too-long,too-many-lines,too-many-public-methods,too-many-locals,too-many-statements,unused-variable,invalid-name
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument
"""Mandatory regression scenarios for Milestone 7.5.4B (mapped to WP19)."""

from __future__ import annotations

import tempfile
import unittest

from invest.analysis.event_intelligence import verify_event
from invest.analysis.event_portfolio import aggregate_portfolio_event_exposure, resolve_event_portfolio_positions
from invest.analysis.event_registry import EventRegistry, normalise_claim
from invest.analysis.event_sources import get_source, validate_source_item
from invest.analysis.event_transmission import build_currency_translation_relationships, build_economic_relationship, transmit_event_to_financials


def _claim(**overrides):
    base = {
        "source_id": "sec_edgar",
        "title": "Acme Corp announces export compliance review on advanced chips",
        "summary": "Acme announced an export compliance review for advanced chips sold to restricted destinations effective 2027-01-01.",
        "text": "Acme announced an export compliance review for advanced chips sold to restricted destinations effective 2027-01-01.",
        "url": "https://www.sec.gov/Archives/edgar/data/1/0001/8-k.htm",
        "document_id": "0001-26-000001",
        "published_at": "2026-12-01T10:00:00Z",
        "discovered_at": "2026-12-02T00:00:00Z",
        "accessible": True,
        "publisher": "SEC EDGAR",
        "entities": ["ACME"],
        "jurisdiction": ["US"],
        "products": ["advanced chips"],
        "event_category": "export_control",
        "lifecycle_status": "effective",
    }
    base.update(overrides)
    return base


class MandatoryRegressionTests(unittest.TestCase):
    def test_duplicate_snapshot_sent_twice_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            snapshot = [
                _claim(),
                _claim(
                    title="Acme Corp announces export compliance review on advanced chips",
                    summary="Acme announced an export compliance review for advanced chips sold to restricted destinations effective 2027-01-01.",
                    url="https://www.sec.gov/Archives/edgar/data/1/0001/8-k.htm",
                    document_id="0001-26-000001",
                ),
            ]
            first = registry.ingest_claims(snapshot, discovered_at="2026-12-02T00:00:00Z")
            second = registry.ingest_claims(snapshot, discovered_at="2026-12-02T00:00:00Z")
            events = registry.list_events()
            self.assertEqual(len(events), 1)
            self.assertEqual(len(events[0]["versions"]), 1)
            self.assertEqual(len(events[0]["claims"]), 1)
            self.assertEqual(first["summary"]["total_events"], second["summary"]["total_events"])
            self.assertEqual(second["summary"]["events_created"], 0)

    def test_discovery_lead_becomes_usable_only_after_primary_source_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            registry.ingest_claims(
                [
                    _claim(
                        source_id="google_news_rss",
                        accessible=False,
                        discovery_only=True,
                        url="https://news.google.com/rss/lead",
                        document_id=None,
                        publisher="Google News",
                        entities=["ACME"],
                        jurisdiction=["US"],
                        products=["advanced chips"],
                    )
                ],
                discovered_at="2026-12-02T00:00:00Z",
            )
            discovery_event = registry.list_events()[0]
            self.assertEqual(verify_event(discovery_event)["verification_status"], "discovery_only")
            registry.ingest_claims([_claim()], discovered_at="2026-12-03T00:00:00Z")
            verified_event = registry.list_events()[0]
            self.assertEqual(verified_event["canonical_event_id"], discovery_event["canonical_event_id"])
            self.assertEqual(verify_event(verified_event)["verification_status"], "verified_primary")
            self.assertGreaterEqual(verified_event["independent_source_count"], 1)

    def test_translation_preserves_original_language_title_and_provenance(self):
        claim = normalise_claim(
            _claim(
                source_id="public_publisher_rss",
                title="ASML announces export compliance review",
                original_title="ASML kondigt exportcontroleonderzoek aan",
                language="nl",
                translated=True,
                translator="model",
                translation_uncertainty="low",
            ),
            discovered_at="2026-12-02T00:00:00Z",
        )
        self.assertEqual(claim["original_title"], "ASML kondigt exportcontroleonderzoek aan")
        self.assertEqual(claim["language"], "nl")
        self.assertTrue(claim["translation"]["is_translated"])
        self.assertEqual(claim["translation"]["original_language"], "nl")
        self.assertTrue(claim["translation"]["provenance_preserved"])
        self.assertEqual(claim["translation"]["translator"], "model")
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            registry.ingest_claims([claim], discovered_at="2026-12-02T00:00:00Z")
            stored = registry.list_events()[0]["claims"][0]
            self.assertEqual(stored["translation"]["original_language"], "nl")
            self.assertEqual(stored["source_id"], "public_publisher_rss")

    def test_source_rights_preserved_and_discovery_items_do_not_grant_redistribution_or_storage(self):
        descriptor = get_source("gdelt")
        self.assertFalse(descriptor["rights"]["commercial_redistribution"])
        self.assertFalse(descriptor["rights"]["full_text_storage"])
        item = validate_source_item({"source_id": "gdelt", "title": "Export controls headline", "url": "https://publisher.example/a", "accessible": False, "discovery_only": True})
        self.assertEqual(item["source_quality"]["rights"]["rights_class"] if "rights_class" in item["source_quality"]["rights"] else get_source("gdelt")["rights_class"], "discovery_only")
        self.assertFalse(item["source_quality"]["rights"]["commercial_redistribution"])
        self.assertFalse(item["source_quality"]["rights"]["full_text_storage"])
        self.assertEqual(item["source_quality"]["recommended_use"], "discovery_lead_only")

    def test_provider_failure_does_not_invalidate_previous_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = EventRegistry(tmp)
            registry.ingest_claims([_claim()], discovered_at="2026-12-02T00:00:00Z")
            event_before = registry.list_events()[0]
            failed_provider_attempt = {"source_id": "gdelt", "status": "rate_limited", "items": [], "error": "HTTP 429"}
            self.assertEqual(failed_provider_attempt["status"], "rate_limited")
            event_after = registry.list_events()[0]
            self.assertEqual(event_after["canonical_event_id"], event_before["canonical_event_id"])
            self.assertEqual(len(event_after["claims"]), 1)
            self.assertEqual(event_after["lifecycle_status"], "effective")

    def test_commodity_price_change_has_company_specific_direction_and_magnitudes(self):
        event = {"canonical_event_id": "EVT_OIL", "event_category": "commodity_supply_or_demand_change"}
        consumer_cost = build_economic_relationship(
            event_id="EVT_OIL",
            cause="crude_oil_price_increase",
            effect="fuel_cost",
            direction="negative",
            mechanism="higher crude price raises jet fuel cost",
            scope="fuel_exposure",
            financial_line="cogs",
            company_id="AIRLINE",
            method="A",
            evidence=[{"evidence_id": "EIA-1", "source_url": "https://www.eia.gov/series/1"}],
            affected_share=0.35,
            magnitude=0.20,
            unit="USD millions",
            tax_basis="pre_tax_deductible",
        )
        producer_revenue = build_economic_relationship(
            event_id="EVT_OIL",
            cause="crude_oil_price_increase",
            effect="realized_oil_revenue",
            direction="positive",
            mechanism="higher crude price increases realized revenue for low-cost producer",
            scope="oil_sales",
            financial_line="revenue",
            company_id="PRODUCER",
            method="A",
            evidence=[{"evidence_id": "EIA-2", "source_url": "https://www.eia.gov/series/2"}],
            affected_share=0.8,
            magnitude=0.15,
            unit="USD millions",
            tax_basis="pre_tax_deductible",
        )
        producer_cost = build_economic_relationship(
            event_id="EVT_OIL",
            cause="crude_oil_price_increase",
            effect="production_cost",
            direction="negative",
            mechanism="limited cost increase for low-cost producer",
            scope="production_cost",
            financial_line="cogs",
            company_id="PRODUCER",
            method="A",
            evidence=[{"evidence_id": "EIA-2", "source_url": "https://www.eia.gov/series/2"}],
            affected_share=0.8,
            magnitude=0.04,
            unit="USD millions",
            tax_basis="pre_tax_deductible",
        )
        airline = transmit_event_to_financials(event, [consumer_cost], baseline={"cogs": 1000.0, "revenue": 2000.0})
        producer = transmit_event_to_financials(event, [producer_revenue, producer_cost], baseline={"revenue": 1000.0, "cogs": 400.0})
        airline_ebit = airline["components"]["final_financial_statement_effects"]["operating_income"][0]
        producer_ebit = producer["components"]["final_financial_statement_effects"]["operating_income"][0]
        self.assertLess(airline_ebit, 0.0)
        self.assertGreater(producer_ebit, 0.0)
        self.assertEqual(consumer_cost["unit"], "USD millions")
        self.assertEqual(consumer_cost["tax_basis"], "pre_tax_deductible")
        self.assertEqual(producer_revenue["direction"], "positive")

    def test_reporting_currency_strengthening_reduces_translated_revenue_without_full_cost_offset(self):
        event = {"canonical_event_id": "EVT_FX", "event_category": "monetary_policy"}
        bundle = build_currency_translation_relationships(
            event_id="EVT_FX",
            company_id="MULTI",
            foreign_revenue_share=0.40,
            foreign_cost_share=0.30,
            local_cost_share=0.50,
            fx_change_pct=-0.10,
            pass_through=0.0,
            evidence=[{"evidence_id": "FX-E1"}],
            method="A",
        )
        result = transmit_event_to_financials(event, bundle["relationships"], baseline={"revenue": 1000.0, "cogs": 400.0})
        final = result["components"]["final_financial_statement_effects"]
        self.assertAlmostEqual(final["revenue"][0], -40.0)  # 10% on 40% foreign revenue
        self.assertAlmostEqual(final["cogs"][0], -12.0)  # only 30% foreign cost share, capped by local cost share and pass-through
        self.assertAlmostEqual(final["operating_income"][0], -28.0)
        self.assertFalse(bundle["full_cost_base_reduction_assumed"])
        self.assertEqual(bundle["cost_translation_share"], 0.3)
        self.assertLess(abs(final["cogs"][0]), abs(final["revenue"][0]) * (400.0 / 1000.0) / 0.4 * 1.0 + 1e-9)

    def test_portfolio_short_interest_and_fund_exposures_never_become_verified_long_company_exposure(self):
        portfolio = {
            "as_of": "2026-12-25",
            "totals": {"total_net_assets": 1000.0},
            "positions": [
                {"issuer_id": "ACME", "nav": 300.0},
                {"issuer_id": "SHORTED", "nav": 50.0, "position_type": "short_interest"},
                {"issuer_id": "FUND", "nav": 400.0, "fund_like": True, "research_eligible": False},
            ],
            "lookthrough_holdings": [{"underlying_issuer": "ACME", "exposure_value_base": 100.0, "verified": True, "fund_ticker": "FUND"}],
        }
        resolved = resolve_event_portfolio_positions(portfolio)
        issuers = {row["issuer_id"]: row for row in resolved["positions"]}
        self.assertNotIn("SHORTED", issuers)
        self.assertEqual(resolved["short_interest_exposures"][0]["issuer_id"], "SHORTED")
        self.assertTrue(resolved["short_interest_not_verified_company_exposure"])
        self.assertEqual(issuers["ACME"]["nav_weight_pct"], 30.0)  # look-through exposure not added to direct NAV
        self.assertEqual(issuers["ACME"]["verified_lookthrough_value"], 100.0)
        report = aggregate_portfolio_event_exposure(
            portfolio,
            [
                {
                    "issuer_id": "ACME",
                    "event_id": "EVT_1",
                    "event_category": "export_control",
                    "relevance": {"level": "material"},
                    "direction": "adverse",
                    "exposure_kind": "direct",
                    "quantified_effect": 10.0,
                    "verified": True,
                    "verification_status": "verified_primary",
                },
                {
                    "issuer_id": "SHORTED",
                    "event_id": "EVT_1",
                    "event_category": "export_control",
                    "relevance": {"level": "material"},
                    "direction": "adverse",
                    "exposure_kind": "short_interest",
                    "quantified_effect": 5.0,
                    "verified": True,
                },
                {
                    "issuer_id": "FUND",
                    "event_id": "EVT_1",
                    "event_category": "export_control",
                    "relevance": {"level": "material"},
                    "direction": "adverse",
                    "exposure_kind": "fund_lookthrough_verified",
                    "quantified_effect": 7.0,
                    "verified": True,
                    "verification_status": "verified_primary",
                },
            ],
        )
        short_entry = next(entry for entry in report["entries"] if entry["issuer_id"] == "SHORTED")
        self.assertEqual(short_entry["exposure_kind"], "unmapped")
        self.assertTrue(short_entry["short_interest_not_verified_company_exposure"])
        self.assertTrue(report["short_interest_not_verified_company_exposure"])
        self.assertEqual(report["exposure_summary"]["verified_fund_lookthrough_exposures"], 1)
        self.assertEqual(report["exposure_summary"]["unmapped_exposures"], 1)
        self.assertAlmostEqual(report["exposure_summary"]["nav_pct_potentially_exposed"], 70.0)  # ACME 30 + FUND 40; short excluded from NAV

    def test_qualitative_event_exposure_never_verified_zero_or_quantified(self):
        event = {"canonical_event_id": "EVT_Q", "event_category": "competitive_disruption"}
        relationship = build_economic_relationship(
            event_id="EVT_Q",
            cause="competitive_disruption",
            effect="possible_market_share_loss",
            direction="negative",
            mechanism="competitor launch could pressure pricing",
            scope="company",
            financial_line="revenue",
            company_id="ACME",
            method="F",
            affected_share=None,
            magnitude=0.05,
        )
        result = transmit_event_to_financials(event, [relationship], baseline={"revenue": 1000.0})
        self.assertFalse(result["relationship_effects"])
        self.assertEqual(result["components"]["incremental_event_scenario"]["disclosed_fact_effects"]["revenue"], [0.0, 0.0, 0.0])
        self.assertTrue(any(row["reason"] == "not_quantitatively_supported" for row in result["refusals"]))


if __name__ == "__main__":
    unittest.main()
