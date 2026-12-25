"""Regression tests for evidence ownership / scope enforcement (Milestone 7.2G.2 item 1).

The production failure: a peer record (``PEER_FACT_IQ``, ``company_id="iq"``, ``kind="peer_financial_metric"``,
text ``"Peer IQ ... operating margin 0.84% ..."``) became a *validated* subject operating margin (0.0084). These
tests prove that foreign-issuer observations can never become subject metrics, regardless of ordering, count or
conflict.
"""

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from invest.analysis.evidence_scope import (
    INDUSTRY_BENCHMARK,
    MACRO,
    PEER,
    SUBJECT,
    classify_evidence_scope,
    subject_evidence,
)
from invest.analysis.operating_drivers import extract_operating_drivers

AS_OF = datetime(2026, 12, 20, tzinfo=UTC)


def _peer_record(ticker: str, *, margin: float, company: str, period: str = "2025-12-31") -> dict:
    return {
        "evidence_id": f"PEER_FACT_{ticker}",
        "company_id": company.lower(),
        "kind": "peer_financial_metric",
        "publisher": f"SEC EDGAR / {company} and FMP profile",
        "locator": f"peer {ticker} annual period {period}",
        "available_at": period,
        "text": (
            f"Peer {ticker} ({company}): annual period {period}, reporting currency USD, accounting standard US_GAAP, "
            f"revenue 3,902.6, operating margin {margin:.2%}, revenue CAGR -5.02%, capex/revenue 0.46%, EV/EBITDA 2.6x."
        ),
        "metadata": {"numeric_use_allowed": True, "peer_ticker": ticker},
    }


def _subject_fact(text: str, *, evidence_id="FACT_NFLX_REVENUE") -> dict:
    return {"evidence_id": evidence_id, "company_id": "nflx", "kind": "sec_company_fact", "text": text, "available_at": "2026-01-23"}


def _driver_kinds_and_values(result: dict) -> list[tuple[str, float | None]]:
    return [(d.get("kind"), d.get("value")) for d in result.get("drivers") or []]


class OwnershipClassifierTests(unittest.TestCase):
    def test_peer_financial_metric_is_peer(self):
        scope = classify_evidence_scope(_peer_record("IQ", margin=0.0084, company="iQIYI, Inc."), subject_id="nflx")
        self.assertEqual(scope.ownership, PEER)
        self.assertFalse(scope.is_subject_consolidated)

    def test_peer_text_prefix_is_peer_even_without_kind(self):
        scope = classify_evidence_scope(
            {"evidence_id": "X", "company_id": None, "kind": "filing_excerpt", "text": "Peer ACME (Acme): operating margin 5%"},
            subject_id="nflx",
        )
        self.assertEqual(scope.ownership, PEER)

    def test_global_and_macro_are_not_subject(self):
        for record in (
            {"evidence_id": "G1", "company_id": "global", "kind": "shared_condition", "text": "DCOILWTICO crude oil"},
            {"evidence_id": "F1", "company_id": None, "kind": "fred_series", "text": "FRED series DCOILBRENTEU"},
        ):
            scope = classify_evidence_scope(record, subject_id="nflx")
            self.assertEqual(scope.ownership, MACRO)

    def test_subject_fact_is_subject_consolidated(self):
        scope = classify_evidence_scope(_subject_fact("NFLX revenue = 49734.633 USD million"), subject_id="nflx")
        self.assertEqual(scope.ownership, SUBJECT)
        self.assertTrue(scope.is_subject_consolidated)

    def test_industry_benchmark_distinct_from_peer(self):
        record = {"evidence_id": "B1", "company_id": "nflx", "kind": "filing_excerpt", "text": "industry median operating margin of 12% for streaming peers"}
        self.assertEqual(classify_evidence_scope(record, subject_id="nflx").ownership, INDUSTRY_BENCHMARK)

    def test_segment_scope_distinguishable(self):
        record = {"evidence_id": "S1", "company_id": "nflx", "kind": "filing_excerpt", "text": "Our UCAN segment revenue grew 12% year over year"}
        scope = classify_evidence_scope(record, subject_id="nflx")
        self.assertEqual(scope.ownership, SUBJECT)
        self.assertEqual(scope.scope, "segment")

    def test_subject_evidence_filters_non_subject(self):
        records = [
            _peer_record("IQ", margin=0.0084, company="iQIYI, Inc."),
            _subject_fact("NFLX revenue = 49734.633 USD million"),
            {"evidence_id": "G", "company_id": "global", "kind": "shared_condition", "text": "macro"},
        ]
        kept = subject_evidence(records, subject_id="nflx")
        self.assertEqual([r["evidence_id"] for r in kept], ["FACT_NFLX_REVENUE"])


class DriverOwnershipIsolationTests(unittest.TestCase):
    CLASSIFICATION = {"archetype": "operating company", "canonical_archetype": "media_streaming", "segment_classifications": []}

    def _extract(self, evidence):
        return extract_operating_drivers(
            classification=self.CLASSIFICATION,
            segment_financials={"consolidated_revenue": 49734.633},
            evidence=evidence,
            as_of=AS_OF,
            subject_id="nflx",
        )

    def test_peer_operating_margin_never_becomes_subject_margin(self):
        evidence = [
            _subject_fact("NFLX operating margin = 0.30 fraction of revenue for FY2025"),
            _peer_record("IQ", margin=0.0084, company="iQIYI, Inc."),
        ]
        result = self._extract(evidence)
        margins = [d for d in result["drivers"] if d["kind"] == "operating_margin"]
        # Every retained operating margin must originate from subject evidence only.
        for driver in margins:
            self.assertNotIn("PEER_FACT_IQ", driver.get("evidence_ids") or [])
            self.assertNotEqual(driver.get("value"), 0.0084)
        self.assertIn("excluded", " ".join(result.get("limitations") or []).lower())

    def test_adding_unrelated_company_cannot_change_subject_metrics(self):
        base = [_subject_fact("NFLX operating margin = 0.30 fraction for FY2025")]
        with_peer = base + [_peer_record("IQ", margin=0.99, company="iQIYI, Inc.")]
        base_result = self._extract(base)
        peer_result = self._extract(with_peer)
        self.assertEqual(
            {(d["kind"], d["value"]) for d in base_result["drivers"]},
            {(d["kind"], d["value"]) for d in peer_result["drivers"]},
        )

    def test_reordering_peers_cannot_change_subject_facts(self):
        peer_a = _peer_record("IQ", margin=0.0084, company="iQIYI, Inc.")
        peer_b = _peer_record("CNVS", margin=0.5, company="Cineverse Corp.")
        subject = _subject_fact("NFLX revenue = 49,734.633 USD million for FY2025")
        r1 = self._extract([subject, peer_a, peer_b])
        r2 = self._extract([peer_b, subject, peer_a])
        self.assertEqual(_driver_kinds_and_values(r1), _driver_kinds_and_values(r2))

    def test_single_peer_observation_is_never_validated_subject_metric(self):
        result = self._extract([_peer_record("IQ", margin=0.84, company="iQIYI, Inc.")])
        validated = [d for d in result["drivers"] if d["status"] == "validated"]
        self.assertEqual(validated, [])
        # No operating margin derived from the peer at all.
        self.assertFalse(any(d["kind"] == "operating_margin" for d in result["drivers"]))

    def test_multiple_conflicting_peer_observations_no_issuer_conflict(self):
        evidence = [
            _peer_record("IQ", margin=0.0084, company="iQIYI, Inc."),
            _peer_record("CNVS", margin=0.50, company="Cineverse Corp."),
            _subject_fact("NFLX revenue = 49,734.633 USD million for FY2025"),
        ]
        result = self._extract(evidence)
        # Peers conflict with each other (0.8% vs 50%) but must not create any subject-level margin conflict.
        self.assertFalse(any(d["kind"] == "operating_margin" for d in result["drivers"]))
        self.assertEqual([r for r in result["refusals"] if r.get("stage") == "conflict"], [])


if __name__ == "__main__":
    unittest.main()
