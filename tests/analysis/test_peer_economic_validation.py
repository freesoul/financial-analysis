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
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import ClassVar
from unittest import mock

from invest.analysis import peers as peers_module
from invest.analysis.peers import (
    _apply_economic_eligibility,
    _resolve_ads_ratio,
    _sec_revenue_frame_with_year,
    _support_ratio,
    assess_economic_similarity,
    classify_peer_baskets,
    discover_peers,
    validate_peer_baskets,
)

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
        # Every other label-only combination is likewise insufficient without description evidence.
        for similarity in (
            {"industry_match": 1.0, "sector_match": 1.0, "sic_exact": 1.0, "size_similarity": 0.95, "description_token_overlap": 0.0},
            {"sic_exact": 1.0},
            {"size_similarity": 0.9},
            {"industry_match": 1.0, "segment_match": 1.0, "archetype_match": 1.0, "description_token_overlap": 0.0},
        ):
            result = assess_economic_similarity(subject=_SUBJECT, candidate=_candidate(similarity=similarity))
            self.assertEqual(result["verdict"], "insufficient_evidence", similarity)
            self.assertEqual(result["mechanism_signals"], [], similarity)
        seg = assess_economic_similarity(
            subject=_SUBJECT,
            candidate=_candidate(similarity={"industry_match": 1.0, "segment_match": 1.0, "archetype_match": 1.0, "description_token_overlap": 0.0}),
        )
        self.assertEqual(seg["components"]["segment_match"], 1.0)

    def test_description_token_overlap_at_floor_passes(self):
        result = assess_economic_similarity(subject=_SUBJECT, candidate=_candidate(similarity={"description_token_overlap": 0.04}))
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["mechanism_signals"], ["description_overlap"])
        # Overlap passes despite label mismatch; below the floor it does not.
        despite = assess_economic_similarity(
            subject=_SUBJECT,
            candidate=_candidate(similarity={"industry_match": 0.0, "sector_match": 0.0, "sic_exact": 0.0, "description_token_overlap": 0.20}),
        )
        self.assertEqual(despite["verdict"], "pass")
        below = assess_economic_similarity(
            subject=_SUBJECT,
            candidate=_candidate(similarity={"industry_match": 0.0, "sic_exact": 0.0, "description_token_overlap": 0.03}),
        )
        self.assertEqual(below["verdict"], "insufficient_evidence")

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
        validation = self._apply(peer_metrics)
        row = peer_metrics["PASSTOK"]
        self.assertTrue(row["peer_multiple_eligible"])
        self.assertTrue(row["beta_eligible"])
        self.assertTrue(row["included"])
        # Insufficient evidence: beta proxy only, never peer multiples.
        self.assertEqual(validation["counts"], {"pass": 1, "fail": 1, "insufficient_evidence": 1})
        ind = peer_metrics["INDONLY"]
        self.assertFalse(ind["peer_multiple_eligible"])
        self.assertTrue(ind["beta_eligible"])
        self.assertTrue(ind["included"])
        self.assertEqual(ind["economic_similarity"]["verdict"], "insufficient_evidence")
        self.assertEqual(ind["reason"], "economic_similarity_insufficient")
        self.assertEqual(sorted(t for t, p in peer_metrics.items() if p["peer_multiple_eligible"]), ["PASSTOK"])
        self.assertEqual(sorted(t for t, p in peer_metrics.items() if p["beta_eligible"]), ["INDONLY", "PASSTOK"])
        # Fail: excluded from both, and `included` remains an alias of `beta_eligible`.
        zeros = peer_metrics["ZEROS"]
        self.assertFalse(zeros["peer_multiple_eligible"])
        self.assertFalse(zeros["beta_eligible"])
        self.assertFalse(zeros["included"])
        self.assertEqual(zeros["reason"], "economic_similarity_fail")
        self.assertEqual(
            {t: r["included"] for t, r in peer_metrics.items()},
            {t: r["beta_eligible"] for t, r in peer_metrics.items()},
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


_DISCOVER_CACHE: dict | None = None


def _discover_cached() -> dict:
    """One shared (read-only) mocked discover_peers result for the gate/competitive tests."""
    global _DISCOVER_CACHE
    if _DISCOVER_CACHE is None:
        _DISCOVER_CACHE = DiscoverPeersGateTests()._discover()
    return _DISCOVER_CACHE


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
        result = _discover_cached()
        peer_metrics = result["peer_metrics"]
        self.assertEqual(set(peer_metrics), {"IND", "DESC", "UNREL"})
        self.assertTrue(peer_metrics["DESC"]["included"])
        self.assertTrue(peer_metrics["DESC"]["beta_eligible"])
        self.assertTrue(peer_metrics["DESC"]["peer_multiple_eligible"])
        self.assertTrue(peer_metrics["IND"]["included"])
        self.assertTrue(peer_metrics["IND"]["beta_eligible"])
        self.assertFalse(peer_metrics["IND"]["peer_multiple_eligible"])
        self.assertEqual(peer_metrics["IND"]["economic_similarity"]["verdict"], "insufficient_evidence")
        self.assertEqual(peer_metrics["IND"]["reason"], "economic_similarity_insufficient")
        self.assertFalse(peer_metrics["UNREL"]["included"])
        self.assertFalse(peer_metrics["UNREL"]["beta_eligible"])
        self.assertFalse(peer_metrics["UNREL"]["peer_multiple_eligible"])
        self.assertEqual(peer_metrics["UNREL"]["reason"], "economic_similarity_fail")
        self.assertEqual(result["economic_similarity"]["counts"], {"pass": 1, "fail": 1, "insufficient_evidence": 1})
        for ticker, row in peer_metrics.items():
            self.assertIn("economic_similarity", row, ticker)
            self.assertEqual(row["included"], row["beta_eligible"], ticker)
        self.assertEqual(sorted(t for t, row in peer_metrics.items() if row["beta_eligible"]), ["DESC", "IND"])
        self.assertEqual(sorted(t for t, row in peer_metrics.items() if row["peer_multiple_eligible"]), ["DESC"])

    def test_peer_multiple_medians_use_only_pass_peers(self):
        result = _discover_cached()
        for basket in result["baskets"].values():
            self.assertNotIn("IND", basket["included"])
            self.assertNotIn("UNREL", basket["included"])
            self.assertIn("DESC", basket["included"])
            self.assertEqual(basket["median"]["ev_ebitda"], 10.0)
        self.assertEqual(result["baskets"]["business_similarity"]["members"], ["IND", "DESC"])


class _FakeFrameHttp:
    def __init__(self, available_years):
        self.available_years = set(available_years)
        self.requested_urls: list[str] = []

    def get(self, url, headers=None):
        self.requested_urls.append(url)
        year = int(url.rsplit("/CY", 1)[-1].removesuffix(".json"))
        if year not in self.available_years:
            return SimpleNamespace(status=404, json=lambda: {})
        return SimpleNamespace(status=200, json=lambda: {"data": [{"cik": 42, "val": 123_000_000}]})


class RevenueFrameYearTests(unittest.TestCase):
    def test_frame_fetch_uses_derived_year_and_falls_back(self):
        http = _FakeFrameHttp(available_years={2023})
        frame, year = _sec_revenue_frame_with_year(http, as_of=datetime(2025, 5, 1, tzinfo=UTC))
        self.assertEqual(year, 2023)
        self.assertEqual(frame, {42: 123.0})
        self.assertTrue(any("/CY2024.json" in url for url in http.requested_urls))
        self.assertTrue(any("/CY2023.json" in url for url in http.requested_urls))
        self.assertFalse(any("CY2025" in url for url in http.requested_urls))


class BasketClassificationTests(unittest.TestCase):
    def test_purpose_separated_baskets_and_rationales(self):
        subject = {
            "ticker": "SUBJ",
            "sic": "3571",
            "industry": "Streaming Media",
            "segments": ["Streaming"],
            "operating_margin": 0.20,
            "revenue_cagr": 0.06,
            "capex_pct_revenue": 0.05,
        }
        metrics = {
            "DIRECT": _candidate(
                "DIRECT",
                {"description_token_overlap": 0.20, "segment_match": 1.0},
                operating_margin=0.22,
                revenue_cagr=0.05,
                capex_pct_revenue=0.04,
            ),
            "LABEL": _candidate(
                "LABEL",
                {"industry_match": 1.0, "sic_exact": 1.0, "description_token_overlap": 0.0},
                operating_margin=0.50,
                revenue_cagr=0.40,
                capex_pct_revenue=0.40,
            ),
            "FAIL": _candidate(
                "FAIL",
                {"industry_match": 0.0, "description_token_overlap": 0.0, "sic_exact": 0.0},
                operating_margin=0.20,
            ),
        }
        result = classify_peer_baskets(subject=subject, peer_metrics=metrics)
        baskets = result["baskets"]
        self.assertEqual(baskets["direct_operating_competitors"], ["DIRECT"])
        self.assertEqual(baskets["valuation_comparables"], ["DIRECT"])
        self.assertEqual(baskets["cost_of_capital_comparables"], ["DIRECT", "LABEL"])
        self.assertEqual(baskets["economic_analogues"], ["DIRECT"])
        self.assertEqual(baskets["segment_specific"], ["DIRECT"])
        rationales = result["candidate_rationales"]
        self.assertIn("independent business-description overlap", rationales["DIRECT"]["inclusion_rationale"])
        self.assertIsNone(rationales["DIRECT"]["exclusion_rationale"])
        self.assertIn("excluded from peer-multiple valuation", rationales["LABEL"]["exclusion_rationale"])
        self.assertIn("economic_analogues", rationales["LABEL"]["excluded_from_baskets"])
        self.assertEqual(rationales["FAIL"]["verdict"], "fail")
        self.assertEqual(rationales["FAIL"]["baskets"], [])
        for explanation in result["basket_explanations"].values():
            self.assertTrue(explanation)


class DiscoverCompetitiveAnalysisTests(unittest.TestCase):
    def test_competitive_analysis_available_when_valuation_refused(self):
        result = _discover_cached()
        competitive = result["competitive_analysis"]
        self.assertTrue(competitive["available"])
        self.assertEqual(competitive["direct_operating_competitors"], ["DESC"])
        self.assertIsNotNone(competitive["peer_valuation_refusal_reason"])
        self.assertIn("fewer_than_3_credible_peers", competitive["peer_valuation_refusal_reason"])
        self.assertEqual(competitive["operating_medians_direct"]["operating_margin"], 0.10)
        self.assertIn("valuation_comparables", result["baskets"])
        self.assertIn("cost_of_capital_comparables", result["baskets"])
        self.assertNotIn("segment_specific", result["baskets"])  # no segment evidence supplied
        self.assertIn("DESC", result["candidate_rationales"])
        self.assertTrue(result["candidate_rationales"]["DESC"]["baskets"])


class AdsRatioTests(unittest.TestCase):
    def test_resolve_ads_ratio_from_explicit_evidence_only(self):
        self.assertEqual(_resolve_ads_ratio({"ads_ratio": 8}), (8.0, "explicit_ads_ratio_from_evidence"))
        self.assertEqual(_resolve_ads_ratio({"ads_per_ordinary_share": 0.25}), (4.0, "explicit_ads_per_ordinary_share_from_evidence"))
        self.assertEqual(_resolve_ads_ratio({}, {"ordinary_shares_per_ads": 10}), (10.0, "explicit_ordinary_shares_per_ads_from_evidence"))
        self.assertEqual(_resolve_ads_ratio({}, {}), (None, None))

    def _support(self, profile):
        annual = SimpleNamespace(report_date=date(2025, 12, 31))
        actuals = {
            "revenue": 1000.0,
            "operating_income": 100.0,
            "net_income": 50.0,
            "depreciation_amortization": 50.0,
            "capex": 20.0,
            "operating_cash_flow": 120.0,
            "cash_and_investments": 30.0,
            "total_debt": 40.0,
            "shares_outstanding": 100.0,
        }
        fake_snapshot = mock.Mock()
        fake_snapshot.latest_filing.return_value = annual
        fake_sec = mock.Mock()
        fake_sec.fetch_companyfacts.return_value = ({}, None)
        fake_sec.fetch_submissions.return_value = ({}, None)
        with (
            mock.patch.object(peers_module, "SecEdgarClient", return_value=fake_sec),
            mock.patch.object(peers_module, "SecCompanySnapshot", return_value=fake_snapshot),
            mock.patch.object(
                peers_module,
                "extract_sec_company_inputs",
                return_value={"actuals": actuals, "annual_filing": None, "missing_metrics": [], "stale_metrics": {}},
            ),
            mock.patch.object(peers_module, "extract_annual_history", return_value=[]),
            mock.patch.object(peers_module, "_resolve_fx", return_value={"reporting_per_valuation": 1.0}),
            mock.patch.object(peers_module, "fetch_listing_price", return_value={"price": 10.0, "provider": "Fake"}),
        ):
            return _support_ratio(
                {"ticker": "FOREIGN", "cik": "99", "name": "Foreign Co"},
                valuation_currency="USD",
                as_of=_AS_OF,
                http=object(),
                profile=profile,
            )

    def test_fallback_market_cap_refused_without_ads_ratio_evidence(self):
        row = self._support({"company_name": "Foreign Co"})
        self.assertIsNone(row["market_cap_m"])
        self.assertIsNone(row["enterprise_value_m"])
        self.assertEqual(row["ads_ratio_status"], "unknown_refused_for_fallback_market_cap")
        self.assertTrue(any("ads_ratio_unknown" in note for note in row["limitations"]))
        self.assertNotIn("assumed 1:1", str(row.get("market_cap_source")))
        # Contrast: with explicit ADS evidence the fallback market cap resolves.
        resolved = self._support({"company_name": "Foreign Co", "ads_ratio": 10})
        self.assertEqual(resolved["market_cap_m"], 100.0)
        self.assertEqual(resolved["ads_ratio_status"], "resolved_from_evidence")
        self.assertEqual(resolved["fcf_m"], 100.0)
        self.assertEqual(resolved["fcf_margin"], 0.10)


if __name__ == "__main__":
    unittest.main()
