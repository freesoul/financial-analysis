"""Deterministic offline tests for economic peer similarity validation.

Industry/SIC/sector labels and size are discovery signals only. A peer passes only
with independent description evidence (``description_token_overlap >= 0.04``).
Consumer eligibility is separated: peer-multiple valuation keeps only ``pass`` peers,
while beta estimation may use ``insufficient_evidence`` peers as a co-movement proxy.
``fail`` peers are excluded from both. All-missing is insufficient evidence, never an
assumed pass.
"""

from __future__ import annotations

import unittest
from datetime import UTC, datetime
from typing import ClassVar
from unittest import mock

from invest.analysis import peers as peers_module
from invest.analysis.peers import _apply_economic_eligibility, assess_economic_similarity, discover_peers, validate_peer_baskets

_SUBJECT = {"ticker": "SUBJ", "sic": "3571", "industry": "Streaming Media", "sector": "Communication Services"}
_AS_OF = datetime(2026, 12, 24, 15, 0, tzinfo=UTC)


def _candidate(ticker="CAND", similarity=None, **extra):
    row = {"ticker": ticker, "similarity": similarity if similarity is not None else {}}
    row.update(extra)
    return row


class AssessEconomicSimilarityTests(unittest.TestCase):
    def test_industry_match_alone_is_insufficient_evidence(self):
        result = assess_economic_similarity(subject=_SUBJECT, candidate=_candidate(similarity={"industry_match": 1.0}))
        self.assertEqual(result["verdict"], "insufficient_evidence")
        self.assertEqual(result["mechanism_signals"], [])
        self.assertEqual(result["reason"], "label_only_signals_without_description_evidence")

    def test_industry_sector_sic_and_size_without_description_is_insufficient_evidence(self):
        result = assess_economic_similarity(
            subject=_SUBJECT,
            candidate=_candidate(similarity={"industry_match": 1.0, "sector_match": 1.0, "sic_exact": 1.0, "size_similarity": 0.95, "description_token_overlap": 0.0}),
        )
        self.assertEqual(result["verdict"], "insufficient_evidence")
        self.assertEqual(result["mechanism_signals"], [])

    def test_sic_exact_alone_is_insufficient_evidence(self):
        result = assess_economic_similarity(subject=_SUBJECT, candidate=_candidate(similarity={"sic_exact": 1.0}))
        self.assertEqual(result["verdict"], "insufficient_evidence")
        self.assertEqual(result["mechanism_signals"], [])

    def test_description_token_overlap_at_floor_passes(self):
        result = assess_economic_similarity(subject=_SUBJECT, candidate=_candidate(similarity={"description_token_overlap": 0.04}))
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["mechanism_signals"], ["description_overlap"])

    def test_description_token_overlap_passes_despite_label_mismatch(self):
        result = assess_economic_similarity(
            subject=_SUBJECT,
            candidate=_candidate(similarity={"industry_match": 0.0, "sector_match": 0.0, "sic_exact": 0.0, "description_token_overlap": 0.20}),
        )
        self.assertEqual(result["verdict"], "pass")

    def test_description_overlap_below_floor_with_label_mismatch_is_insufficient_evidence(self):
        result = assess_economic_similarity(
            subject=_SUBJECT,
            candidate=_candidate(similarity={"industry_match": 0.0, "sic_exact": 0.0, "description_token_overlap": 0.03}),
        )
        self.assertEqual(result["verdict"], "insufficient_evidence")

    def test_size_similarity_alone_is_insufficient_evidence(self):
        result = assess_economic_similarity(subject=_SUBJECT, candidate=_candidate(similarity={"size_similarity": 0.9}))
        self.assertEqual(result["verdict"], "insufficient_evidence")

    def test_all_primary_signals_zero_fails(self):
        result = assess_economic_similarity(
            subject=_SUBJECT,
            candidate=_candidate(similarity={"industry_match": 0.0, "description_token_overlap": 0.0, "sic_exact": 0.0}),
        )
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["reason"], "all_primary_similarity_signals_zero")

    def test_all_missing_similarity_is_insufficient_evidence(self):
        result = assess_economic_similarity(
            subject=_SUBJECT,
            candidate=_candidate(similarity={"industry_match": None, "description_token_overlap": None, "sic_exact": None}),
        )
        self.assertEqual(result["verdict"], "insufficient_evidence")
        self.assertEqual(result["reason"], "missing_independent_similarity_evidence")


class ValidatePeerBasketsTests(unittest.TestCase):
    def _basket(self):
        return {
            "PASSTOK": _candidate("PASSTOK", {"description_token_overlap": 0.10}),
            "INDSIC": _candidate("INDSIC", {"industry_match": 1.0, "sector_match": 1.0, "sic_exact": 1.0, "size_similarity": 0.9, "description_token_overlap": 0.0}),
            "SICONLY": _candidate("SICONLY", {"sic_exact": 1.0}),
            "ZEROS": _candidate("ZEROS", {"industry_match": 0.0, "description_token_overlap": 0.0, "sic_exact": 0.0}),
            "UNKNOWN": _candidate("UNKNOWN", {"industry_match": None, "description_token_overlap": None, "sic_exact": None}),
        }

    def test_counts_and_per_ticker_verdicts(self):
        result = validate_peer_baskets(subject=_SUBJECT, peer_metrics=self._basket())
        self.assertEqual(result["counts"], {"pass": 1, "fail": 1, "insufficient_evidence": 3})
        verdicts = {ticker: row["verdict"] for ticker, row in result["peers"].items()}
        self.assertEqual(
            verdicts,
            {
                "PASSTOK": "pass",
                "INDSIC": "insufficient_evidence",
                "SICONLY": "insufficient_evidence",
                "ZEROS": "fail",
                "UNKNOWN": "insufficient_evidence",
            },
        )

    def test_reordering_peer_metrics_does_not_change_verdicts(self):
        basket = self._basket()
        reordered = dict(reversed(list(basket.items())))
        forward = validate_peer_baskets(subject=_SUBJECT, peer_metrics=basket)
        backward = validate_peer_baskets(subject=_SUBJECT, peer_metrics=reordered)
        self.assertEqual(forward["peers"], backward["peers"])
        self.assertEqual(forward["counts"], backward["counts"])


class EconomicEligibilityFlagTests(unittest.TestCase):
    """Consumer-specific eligibility derived from the economic-similarity verdict."""

    def _peer_metrics(self):
        return {
            "PASSTOK": _candidate("PASSTOK", {"description_token_overlap": 0.10}, included=True, ev_ebitda=8.0),
            "INDONLY": _candidate("INDONLY", {"industry_match": 1.0, "sector_match": 1.0, "sic_exact": 1.0, "size_similarity": 0.9}, included=True, ev_ebitda=4.0),
            "ZEROS": _candidate("ZEROS", {"industry_match": 0.0, "description_token_overlap": 0.0, "sic_exact": 0.0}, included=True, ev_ebitda=30.0),
        }

    def _apply(self, peer_metrics):
        validation = validate_peer_baskets(subject=_SUBJECT, peer_metrics=peer_metrics)
        _apply_economic_eligibility(peer_metrics, validation)
        return validation

    def test_pass_peer_is_eligible_for_multiples_and_beta(self):
        peer_metrics = self._peer_metrics()
        self._apply(peer_metrics)
        row = peer_metrics["PASSTOK"]
        self.assertTrue(row["peer_multiple_eligible"])
        self.assertTrue(row["beta_eligible"])
        self.assertTrue(row["included"])

    def test_insufficient_peer_is_beta_eligible_but_not_multiple_eligible(self):
        peer_metrics = self._peer_metrics()
        validation = self._apply(peer_metrics)
        self.assertEqual(validation["counts"], {"pass": 1, "fail": 1, "insufficient_evidence": 1})
        row = peer_metrics["INDONLY"]
        self.assertFalse(row["peer_multiple_eligible"])
        self.assertTrue(row["beta_eligible"])
        self.assertTrue(row["included"])
        self.assertEqual(row["economic_similarity"]["verdict"], "insufficient_evidence")
        self.assertEqual(row["reason"], "economic_similarity_insufficient")
        self.assertEqual(sorted(ticker for ticker, peer in peer_metrics.items() if peer["peer_multiple_eligible"]), ["PASSTOK"])
        self.assertEqual(sorted(ticker for ticker, peer in peer_metrics.items() if peer["beta_eligible"]), ["INDONLY", "PASSTOK"])

    def test_fail_peer_is_excluded_from_multiples_and_beta(self):
        peer_metrics = self._peer_metrics()
        self._apply(peer_metrics)
        row = peer_metrics["ZEROS"]
        self.assertFalse(row["peer_multiple_eligible"])
        self.assertFalse(row["beta_eligible"])
        self.assertFalse(row["included"])
        self.assertEqual(row["reason"], "economic_similarity_fail")

    def test_included_is_backward_compatible_alias_of_beta_eligible(self):
        peer_metrics = self._peer_metrics()
        self._apply(peer_metrics)
        self.assertEqual(
            {ticker: row["included"] for ticker, row in peer_metrics.items()},
            {ticker: row["beta_eligible"] for ticker, row in peer_metrics.items()},
        )

    def test_flag_derivation_is_reordering_invariant(self):
        forward = self._peer_metrics()
        backward = dict(reversed(list(self._peer_metrics().items())))
        forward_validation = self._apply(forward)
        backward_validation = self._apply(backward)
        self.assertEqual(forward_validation["peers"], backward_validation["peers"])
        self.assertEqual(forward_validation["counts"], backward_validation["counts"])
        for key in ("included", "beta_eligible", "peer_multiple_eligible", "reason"):
            self.assertEqual(
                {ticker: row.get(key) for ticker, row in forward.items()},
                {ticker: row.get(key) for ticker, row in backward.items()},
            )


class _FakeFmpClient:
    profiles: ClassVar[dict[str, dict]] = {}

    def __init__(self, http, api_key):
        self.http = http
        self.api_key = api_key

    def profile(self, symbol):
        return dict(self.profiles[symbol])


_REGISTRY = {
    "SUBJ": {"ticker": "SUBJ", "company_name": "Subject Inc", "cik": "1"},
    "IND": {"ticker": "IND", "company_name": "Industry Only Peer", "cik": "2"},
    "DESC": {"ticker": "DESC", "company_name": "Description Peer", "cik": "3"},
    "UNREL": {"ticker": "UNREL", "company_name": "Unrelated Peer", "cik": "4"},
}

_SIC_ROWS = [
    {"cik": "2", "name": "Industry Only Peer", "sic": "3571"},
    {"cik": "3", "name": "Description Peer", "sic": "9999"},
    {"cik": "4", "name": "Unrelated Peer", "sic": "3312"},
]

_SUBJECT_PROFILE = {
    "company_name": "Subject Inc",
    "industry": "Streaming Media",
    "sector": "Communication Services",
    "description": "streaming video subscription service",
    "price_currency": "USD",
    "fmp_available": True,
}

_PEER_PROFILES = {
    "IND": {
        "provider": "FMP",
        "company_name": "Industry Only Peer",
        "industry": "Streaming Media",
        "sector": "Communication Services",
        "description": "industrial metal fabrication components",
        "price_currency": "USD",
    },
    "DESC": {
        "provider": "FMP",
        "company_name": "Description Peer",
        "industry": "Advertising Agencies",
        "sector": "Communication Services",
        "description": "streaming video advertising platform",
        "price_currency": "USD",
    },
    "UNREL": {
        "provider": "FMP",
        "company_name": "Unrelated Peer",
        "industry": "Steel Fabrication",
        "sector": "Industrials",
        "description": "steel forging foundry operations",
        "price_currency": "USD",
    },
}


def _fake_sic_candidates(http, sic, form, limit=100):
    return [dict(row) for row in _SIC_ROWS]


_FAKE_EV_EBITDA = {"IND": 4.0, "DESC": 10.0, "UNREL": 30.0}


def _fake_support_ratio(company, *, valuation_currency, as_of, http, profile):
    ev_ebitda = _FAKE_EV_EBITDA[company["ticker"]]
    return {
        "ticker": company["ticker"],
        "cik": company["cik"],
        "name": company["name"],
        "included": True,
        "accounting_standard": None,
        "period_end": None,
        "revenue_m": 1000.0,
        "operating_income_m": 100.0,
        "net_income_m": 50.0,
        "ebitda_m": 150.0,
        "capex_m": 20.0,
        "ev_ebitda": ev_ebitda,
        "ev_ebit": ev_ebitda + 2.0,
        "pe": 15.0,
        "revenue_cagr": 0.05,
        "operating_margin": 0.10,
        "ebitda_margin": 0.15,
        "capex_pct_revenue": 0.02,
        "beta": 1.0,
        "debt_to_equity": 0.2,
    }


class DiscoverPeersGateTests(unittest.TestCase):
    """``discover_peers`` with stubbed providers/beta-free metrics (no network)."""

    def _discover(self):
        with (
            mock.patch.object(peers_module, "fetch_sec_ticker_registry", return_value=(_REGISTRY, {"source": "fake"})),
            mock.patch.object(peers_module, "FmpClient", _FakeFmpClient),
            mock.patch.object(peers_module, "_sic_atom_candidates", side_effect=_fake_sic_candidates),
            mock.patch.object(peers_module, "_support_ratio", side_effect=_fake_support_ratio),
            mock.patch.dict(_FakeFmpClient.profiles, _PEER_PROFILES, clear=True),
        ):
            return discover_peers(
                ticker="SUBJ",
                cik="1",
                company_name="Subject Inc",
                submissions={"sic": "3571"},
                subject_market={"market_cap": None, "price_currency": "USD"},
                subject_valuation_currency="USD",
                subject_annual_report_date=None,
                subject_accounting_standard=None,
                subject_profile=_SUBJECT_PROFILE,
                http=object(),
                as_of=_AS_OF,
                max_peers_per_basket=3,
                max_profile_candidates=5,
            )

    def test_insufficient_peer_is_beta_eligible_but_not_multiple_eligible(self):
        result = self._discover()
        peer_metrics = result["peer_metrics"]
        self.assertEqual(set(peer_metrics), {"IND", "DESC", "UNREL"})
        # pass: eligible for peer multiples and beta.
        self.assertTrue(peer_metrics["DESC"]["included"])
        self.assertTrue(peer_metrics["DESC"]["beta_eligible"])
        self.assertTrue(peer_metrics["DESC"]["peer_multiple_eligible"])
        # insufficient: beta co-movement proxy only.
        self.assertTrue(peer_metrics["IND"]["included"])
        self.assertTrue(peer_metrics["IND"]["beta_eligible"])
        self.assertFalse(peer_metrics["IND"]["peer_multiple_eligible"])
        self.assertEqual(peer_metrics["IND"]["economic_similarity"]["verdict"], "insufficient_evidence")
        self.assertEqual(peer_metrics["IND"]["reason"], "economic_similarity_insufficient")
        # fail: excluded from both.
        self.assertFalse(peer_metrics["UNREL"]["included"])
        self.assertFalse(peer_metrics["UNREL"]["beta_eligible"])
        self.assertFalse(peer_metrics["UNREL"]["peer_multiple_eligible"])
        self.assertEqual(peer_metrics["UNREL"]["reason"], "economic_similarity_fail")
        self.assertEqual(result["economic_similarity"]["counts"], {"pass": 1, "fail": 1, "insufficient_evidence": 1})
        for ticker, row in peer_metrics.items():
            self.assertIn("economic_similarity", row, ticker)
            self.assertEqual(row["included"], row["beta_eligible"], ticker)
        self.assertEqual(sorted(ticker for ticker, row in peer_metrics.items() if row["beta_eligible"]), ["DESC", "IND"])
        self.assertEqual(sorted(ticker for ticker, row in peer_metrics.items() if row["peer_multiple_eligible"]), ["DESC"])

    def test_peer_multiple_medians_use_only_pass_peers(self):
        result = self._discover()
        for basket in result["baskets"].values():
            self.assertNotIn("IND", basket["included"])
            self.assertNotIn("UNREL", basket["included"])
            self.assertIn("DESC", basket["included"])
            self.assertEqual(basket["median"]["ev_ebitda"], 10.0)
        self.assertEqual(result["baskets"]["business_similarity"]["members"], ["IND", "DESC"])


if __name__ == "__main__":
    unittest.main()
