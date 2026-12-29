"""WP0/WP5 listing-identity safety: ticker-only cross-listing matches (offline).

Regression evidence: a held IBIS/EUR listing carrying only the raw symbol
``NOV`` (no ISIN/issuer id) must not reuse a NYSE/USD analysis of the same
ticker, and a held SBF/EUR ``MC`` listing with no verified issuer must stay
unresolved rather than route paid acquisition through the bare US ``MC``
ticker.  Corroboration (shared ISIN/CIK/company_id, a distinct legal name, or
a venue-backed verified mapping) still allows reuse, and unverified issuers
without mismatch evidence are never blanket-rejected.  No issuer is
special-cased: generic tickers exercise the same rules.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

from invest.portfolio.research_orchestration import build_research_plan, execute_research_plan
from invest.redflags.portfolio_service import _acquire_one, _AnalysisLibrary, resolve_positions

AS_OF = "2026-12-29"
AS_OF_DT = datetime(2026, 12, 29, tzinfo=UTC)


def _analysis(ticker, name, cik, *, exchange="NYSE", currency="USD", isin=None):
    identity = {"ticker": ticker, "name": name, "cik": cik, "exchange": exchange}
    market = {"ticker": ticker, "company_name": name, "price": 10.0, "price_currency": currency, "currency": currency, "exchange": exchange, "cik": cik}
    if isin:
        identity["isin"] = isin
        market["isin"] = isin
    return {
        "ticker": ticker,
        "as_of": AS_OF,
        "research_depth": "standard",
        "identity": identity,
        "market": market,
        "profile": {"ticker": ticker, "name": name, "price_currency": currency},
        "financial_package": {"company_inputs": {"actuals": {"revenue": 10}, "ticker": ticker}},
        "research": {"business": {"summary": "operating company"}},
        "valuation": {"base_value_per_share": 12.0},
        "peers": {"rows": [{"ticker": "P"}]},
        "dependencies": {"dependencies": []},
        "red_flags": {"items": []},
        "eligibility": {"point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": True},
        "publication": {"point_estimate_publishable": True},
    }


def _held(symbol, *, exchange="IBIS", currency="EUR", name=None, isin=None, listings=True, **extra):
    row = {
        "issuer_id": symbol,
        "ticker": symbol,
        "symbol": symbol,
        "name": name if name is not None else symbol,
        "issuer_name": name if name is not None else symbol,
        "exchange": exchange,
        "currency": currency,
        "isin": isin,
        "asset_class": "equity",
        "research_eligible": True,
        "identity_status": "unverified",
        "nav_weight": 1.0,
    }
    if listings:
        row["listings"] = [{"symbol": symbol, "exchange": exchange, "currency": currency, "isin": isin}]
    row.update(extra)
    return row


class _LibraryCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.analyses = self.root / "analyses"
        self.cache = self.root / "cache"
        self.analyses.mkdir()
        self.cache.mkdir()

    def write_cache(self, ticker, document):
        target = self.cache / ticker.casefold() / "analysis.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document), encoding="utf-8")

    def library(self):
        return _AnalysisLibrary(self.analyses, cache_root=self.cache)


class ListingIdentityLookupTests(_LibraryCase):
    def setUp(self):
        super().setUp()
        self.write_cache("NOV", _analysis("NOV", "NOV Inc.", "1021860"))
        self.write_cache("ZZZ", _analysis("ZZZ", "Zebra Technologies Inc", "999001"))
        self.write_cache("GLB", _analysis("GLB", "Global Co", "555001", isin="US555001ISIN"))
        self.library = self.library()

    def test_nov_ticker_only_cross_venue_currency_mismatch_rejected(self):
        lookup = self.library.lookup(_held("NOV"))
        self.assertIsNone(lookup["analysis"])
        self.assertEqual(lookup["reason_code"], "identity_conflict")

    def test_generic_ticker_only_collision_rejected_without_hardcoding(self):
        lookup = self.library.lookup(_held("GLB"))
        self.assertIsNone(lookup["analysis"])
        self.assertEqual(lookup["reason_code"], "identity_conflict")

    def test_currency_only_mismatch_rejected(self):
        held = _held("NOV", exchange=None)
        held["listings"] = [{"symbol": "NOV", "exchange": None, "currency": "EUR", "isin": None}]
        lookup = self.library.lookup(held)
        self.assertIsNone(lookup["analysis"])
        self.assertEqual(lookup["reason_code"], "identity_conflict")

    def test_unverified_same_venue_currency_still_reused(self):
        lookup = self.library.lookup(_held("NOV", exchange="NYSE", currency="USD"))
        self.assertIsNotNone(lookup["analysis"])

    def test_unverified_without_venue_or_currency_evidence_still_reused(self):
        held = _held("NOV", exchange=None, currency=None, listings=False)
        held.pop("exchange")
        held.pop("currency")
        lookup = self.library.lookup(held)
        self.assertIsNotNone(lookup["analysis"])

    def test_shared_isin_corroborates_cross_venue_candidate(self):
        held = _held("GLB", isin="US555001ISIN")
        lookup = self.library.lookup(held)
        self.assertIsNotNone(lookup["analysis"])

    def test_distinct_legal_name_corroborates(self):
        held = _held("ZZZ", name="Zebra Technologies")
        lookup = self.library.lookup(held)
        self.assertIsNotNone(lookup["analysis"])

    def test_bare_verified_name_match_does_not_corroborate_nov(self):
        held = _held(
            "NOV",
            identity_verified=True,
            identity_status="verified",
            canonical_ticker="NOV",
            canonical_cik="1021860",
            resolved_identity={
                "status": "verified",
                "canonical_ticker": "NOV",
                "canonical_cik": "1021860",
                "canonical_name": "NOV Inc.",
                "evidence_validated": True,
                "basis": "sec_name_match",
            },
        )
        lookup = self.library.lookup(held)
        self.assertIsNone(lookup["analysis"])
        self.assertEqual(lookup["reason_code"], "identity_conflict")

    def test_venue_backed_verified_mapping_corroborates(self):
        held = _held(
            "LOC",
            identity_verified=True,
            identity_status="verified",
            canonical_ticker="GLB",
            canonical_cik="555001",
            resolved_identity={
                "status": "verified",
                "canonical_ticker": "GLB",
                "canonical_cik": "555001",
                "canonical_name": "Global Co",
                "mic": "XETR",
                "listing_symbol": "LOC.DE",
                "evidence_validated": True,
                "basis": "finnhub_search->sec_name_match",
            },
        )
        lookup = self.library.lookup(held)
        self.assertIsNotNone(lookup["analysis"])


class ListingIdentityAcquireTests(_LibraryCase):
    def acquire(self, issuer, library=None):
        return _acquire_one(
            issuer,
            library=library or self.library(),
            cache_root=self.cache,
            as_of_dt=AS_OF_DT,
            as_of_text=AS_OF,
            offline=False,
            ai_client=Mock(name="ai_client"),
            budget_eur=1.0,
            skip_governance=True,
        )

    def test_mc_like_unqualified_sec_ticker_not_routed_to_paid_acquisition(self):
        held = _held("MC", exchange="SBF")
        with patch("invest.analysis.orchestrator.analyze_ticker") as analyze:
            result = self.acquire(held)
        analyze.assert_not_called()
        self.assertIsNone(result["analysis"])
        self.assertFalse(result["auto_analyzed"])
        self.assertIn("listing identity unresolved", result["limitation"])

    def test_nov_lookup_conflict_blocks_acquisition_before_paid_route(self):
        self.write_cache("NOV", _analysis("NOV", "NOV Inc.", "1021860"))
        with patch("invest.analysis.orchestrator.analyze_ticker") as analyze:
            result = self.acquire(_held("NOV"))
        analyze.assert_not_called()
        self.assertEqual(result["rejection_reason"], "identity_conflict")
        self.assertIsNone(result["analysis"])

    def test_us_unverified_ticker_still_routes_to_paid_acquisition(self):
        held = _held("UST", exchange="NYSE", currency="USD")
        with patch("invest.analysis.orchestrator.analyze_ticker", return_value=_analysis("UST", "UST Co", "777001")) as analyze:
            result = self.acquire(held)
        analyze.assert_called_once()
        self.assertIsNotNone(result["analysis"])

    def test_foreign_listing_with_isin_still_routes(self):
        held = _held("MC", exchange="SBF", isin="FR0000121014")
        with patch("invest.analysis.orchestrator.analyze_ticker", return_value=_analysis("MC", "Moelis & Co", "1596967")) as analyze:
            result = self.acquire(held)
        analyze.assert_called_once()
        self.assertIsNotNone(result["analysis"])

    def test_foreign_distinct_legal_name_still_routes_with_exchange(self):
        held = _held("MC", exchange="SBF", name="LVMH Moet Hennessy Louis Vuitton SE")
        with patch("invest.analysis.orchestrator.analyze_ticker", return_value=_analysis("MC", "LVMH", "42")) as analyze:
            result = self.acquire(held)
        analyze.assert_called_once()
        self.assertIsNotNone(result["analysis"])


class ListingIdentityPlanTests(_LibraryCase):
    def test_nov_plan_is_quarantined_and_never_planned_as_paid_research(self):
        self.write_cache("NOV", _analysis("NOV", "NOV Inc.", "1021860"))
        plan = build_research_plan(
            [_held("NOV")],
            analyses_dir=self.analyses,
            cache_root=self.cache,
            as_of=AS_OF,
            mode="standard",
            budget_eur=10.0,
        )
        row = plan["issuers"][0]
        self.assertEqual(row["identity_status"], "conflict")
        self.assertTrue(row["identity_quarantined"])
        self.assertEqual(row["cache_status"], "identity_conflict")
        self.assertEqual(row["planned_depth"], "cached")
        self.assertFalse(row["needs_refresh"])
        self.assertEqual(float(row["estimated"]["cost_eur"]), 0.0)

        calls = []

        def forbidden(_stub):
            calls.append("called")
            raise AssertionError("acquisition must not run for a quarantined listing")

        result = execute_research_plan(
            plan,
            offline=False,
            acquire_fn=forbidden,
            cache_root=self.cache,
            analyses_dir=self.analyses,
            as_of=AS_OF,
            budget_eur=10.0,
        )
        self.assertEqual(result["issuers"][0]["status"], "blocked_identity")
        self.assertEqual(calls, [])

    def test_mc_without_candidate_stays_unverified_unresolved(self):
        plan = build_research_plan(
            [_held("MC", exchange="SBF")],
            analyses_dir=self.analyses,
            cache_root=self.cache,
            as_of=AS_OF,
            mode="standard",
            budget_eur=10.0,
        )
        row = plan["issuers"][0]
        self.assertEqual(row["identity_status"], "unverified")
        self.assertFalse(row["identity_quarantined"])
        self.assertEqual(row["cache_status"], "missing")

    def test_resolve_positions_keeps_broker_listings_unverified_and_eligible(self):
        portfolio = {
            "positions": [
                {"symbol": "NOV", "name": "NOV", "exchange": "IBIS", "currency": "EUR", "asset_class": "equity", "market_value_base": 100.0},
                {"symbol": "MC", "name": "MC", "exchange": "SBF", "currency": "EUR", "asset_class": "equity", "market_value_base": 50.0},
            ]
        }
        with patch("invest.redflags.portfolio_service._load_verified_identities", return_value={}):
            resolved = resolve_positions(portfolio)
        self.assertEqual(len(resolved), 2)
        by_symbol = {row["listings"][0]["symbol"]: row for row in resolved}
        for symbol, exchange in (("NOV", "IBIS"), ("MC", "SBF")):
            row = by_symbol[symbol]
            self.assertTrue(row["research_eligible"])
            self.assertEqual(row["identity_status"], "unverified")
            self.assertIsNone(row["isin"])
            self.assertEqual(row["listings"][0]["exchange"], exchange)
            self.assertEqual(row["listings"][0]["currency"], "EUR")


if __name__ == "__main__":
    unittest.main()
