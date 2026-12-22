"""Tests for graph, evidence and identity basics."""

import unittest
from datetime import UTC, datetime

from invest.cases.offline_fixture import (
    DUTY_RATE_KEY,
    fixture_companies,
    fixture_evidence,
)
from invest.data.evidence import EvidenceRecord, EvidenceStore
from invest.errors import CycleError, EvidenceError, UnitMismatchError
from invest.market.identity import validate_listings
from invest.units import Quantity
from invest.valuation.graph import CalculationGraph


def _record(evidence_id, value, available_at, retrieved_at=None, version=1, supersedes=None):
    return EvidenceRecord(
        evidence_id=evidence_id,
        factor_key="factor.test",
        metric="metric",
        entity="entity",
        value=value,
        unit="fraction",
        currency=None,
        available_at=available_at,
        retrieved_at=retrieved_at or available_at,
        source_document_id=evidence_id,
        source_url=f"fixture://{evidence_id}",
        locator="row 1",
        publisher="fixture",
        content_digest="digest",
        version=version,
        supersedes=supersedes,
    )


class GraphTests(unittest.TestCase):
    """Tests for calculation graph validation."""

    def test_same_period_cycle_is_rejected_with_exact_path(self):
        graph = CalculationGraph()
        graph.add_node("a", "fraction", ("b",), lambda deps: Quantity(1.0, "fraction"))
        graph.add_node("b", "fraction", ("a",), lambda deps: Quantity(1.0, "fraction"))
        with self.assertRaises(CycleError) as context:
            graph.evaluate()
        self.assertEqual(context.exception.path, ("a", "b", "a"))
        self.assertIn("same-period cycle rejected", str(context.exception))

    def test_acyclic_graph_evaluates_and_checks_units(self):
        graph = CalculationGraph()
        graph.add_input("duty", Quantity(0.05, "fraction"))
        graph.add_input("customs", Quantity(1000.0, "EUR_m"))
        graph.add_node(
            "loss",
            "EUR_m",
            ("duty", "customs"),
            lambda deps: Quantity(deps["duty"].value * deps["customs"].value, "EUR_m"),
        )
        values = graph.evaluate()
        self.assertAlmostEqual(values["loss"].value, 50.0)
        self.assertEqual(values["loss"].unit, "EUR_m")

    def test_graph_rejects_inconsistent_input_and_output_units(self):
        graph = CalculationGraph()
        with self.assertRaises(UnitMismatchError):
            graph.add_input("rate", Quantity(5.0, "percent"), expected_unit="EUR_m")
        graph.add_input("rate", Quantity(0.05, "fraction"))
        graph.add_node(
            "bad",
            "EUR_m",
            ("rate",),
            lambda deps: Quantity(deps["rate"].value, "fraction"),
        )
        with self.assertRaises(UnitMismatchError):
            graph.evaluate()


class EvidenceTests(unittest.TestCase):
    """Tests for evidence versioning and strict selection."""

    def test_point_in_time_selection_and_versions(self):
        t1 = datetime(2026, 1, 15, tzinfo=UTC)
        t2 = datetime(2026, 6, 12, tzinfo=UTC)
        store = EvidenceStore(
            [
                _record("v1", 0.05, t1, version=1),
                _record("v2", 0.07, t2, version=2, supersedes="v1"),
            ]
        )
        self.assertEqual(store.select("factor.test", datetime(2026, 5, 1, tzinfo=UTC)).evidence_id, "v1")
        self.assertEqual(store.select("factor.test", datetime(2026, 7, 1, tzinfo=UTC)).evidence_id, "v2")
        self.assertEqual([r.evidence_id for r in store.versions("factor.test")], ["v1", "v2"])
        with self.assertRaises(EvidenceError):
            store.select("factor.test", datetime(2025, 1, 1, tzinfo=UTC))

    def test_strict_replay_rejects_later_retrieval(self):
        published = datetime(2026, 1, 1, tzinfo=UTC)
        retrieved = datetime(2026, 2, 1, tzinfo=UTC)
        store = EvidenceStore([_record("late-fetch", 1.0, published, retrieved_at=retrieved)])
        cutoff = datetime(2026, 1, 15, tzinfo=UTC)
        with self.assertRaises(EvidenceError):
            store.select("factor.test", cutoff, strict=True)
        self.assertEqual(store.select("factor.test", cutoff, strict=False).evidence_id, "late-fetch")

    def test_fixture_has_two_dated_versions(self):
        store = EvidenceStore(fixture_evidence())
        versions = store.versions(DUTY_RATE_KEY)
        self.assertEqual([version.version for version in versions], [1, 2])
        self.assertEqual(versions[1].supersedes, versions[0].evidence_id)
        self.assertGreater(versions[1].available_at, versions[0].available_at)


class IdentityTests(unittest.TestCase):
    """Tests for listing and security identity validation."""

    def test_two_listings_of_same_issuer(self):
        company = fixture_companies()[0]
        listings = validate_listings(company.issuer, list(company.securities), list(company.listings))
        self.assertEqual(len(listings), 2)
        self.assertEqual(len({item.listing.mic for item in listings}), 2)
        self.assertEqual({item.listing.currency for item in listings}, {"EUR", "USD"})
        self.assertEqual({item.security.issuer_id for item in listings}, {company.issuer.issuer_id})

    def test_ordinary_equivalents_do_not_double_count_listings(self):
        company = fixture_companies()[0]
        listings = {
            item.listing.ticker: item
            for item in validate_listings(company.issuer, list(company.securities), list(company.listings))
        }
        ordinary_units = listings["AURA"].ordinary_equivalents(2.0)
        adr_units = listings["AURAY"].ordinary_equivalents(1.0)
        self.assertAlmostEqual(ordinary_units + adr_units, 4.0)


if __name__ == "__main__":
    unittest.main()
