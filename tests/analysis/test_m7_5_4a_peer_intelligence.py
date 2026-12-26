"""Milestone 7.5.4A peer intelligence, normalization and robustness tests."""
# pylint: disable=wrong-import-position

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.analysis.economic_profile import build_economic_profile  # noqa: E402
from invest.analysis.peer_comparison import (  # noqa: E402
    challenge_independent_forecast,
    compare_peer_performance,
    review_beta_and_cost_of_capital,
    robust_relative_valuation,
    robust_statistics,
)
from invest.analysis.peer_discovery import (  # noqa: E402
    assess_peer_similarity,
    classify_peer_baskets_full,
    discover_peer_candidates,
    merge_candidates,
    resolve_peer_identity,
)
from invest.analysis.peer_financials import (  # noqa: E402
    PeerFinancialCache,
    acquire_peer_financials,
    compute_peer_metrics,
    normalize_peer_financials,
)
from invest.analysis.peer_intelligence import run_peer_intelligence, subject_metrics_from_document  # noqa: E402
from invest.dev.stages import run_stage  # noqa: E402


def _subject_profile(**overrides):
    base = {
        "archetypes": ["luxury"],
        "description": "High-end luxury leather goods and fashion with strong brand pricing power.",
        "segments": ["Luxury goods"],
        "characteristics": {
            "brand_pricing_power": {"value": ["brand", "pricing power"], "provenance": "disclosed_fact_or_evidence_excerpt", "evidence_ids": ["E1"]},
            "capital_intensity": {"value": ["manufacturing"], "provenance": "disclosed_fact_or_evidence_excerpt", "evidence_ids": ["E2"]},
        },
        "deterministic_metrics": {"gross_margin": 0.68, "operating_margin": 0.32, "capex_pct_revenue": 0.06, "revenue_cagr": 0.10},
        "revenue_model_signals": ["product_sales"],
    }
    base.update(overrides)
    return base


def _candidate(ticker: str, *, description: str = "Public company operating in its industry with disclosed business operations.", cik: str | None = None, segments=None, **extra):
    row = {
        "ticker": ticker,
        "name": f"{ticker} Holdings",
        "cik": cik or str(abs(hash(ticker)) % 10_000_000),
        "description": description,
        "segments": segments or [],
        "business_status": "verified",
        "business_verified": True,
        "identity_status": "verified",
        "identity_verified": True,
        "financial_statements_available": True,
        "operating_metrics_available": True,
        "metrics_available": True,
        "price_ready": True,
        "beta_ready": True,
        "beta": 1.1,
        "revenue_m": 1000.0,
        "revenue_cagr": 0.10,
        "operating_margin": 0.25,
        "gross_margin": 0.60,
        "capex_pct_revenue": 0.05,
        "ev_ebit": 15.0,
        "ev_ebitda": 10.0,
        "ev_revenue": 2.0,
        "pe": 20.0,
        "price_fcf": 22.0,
        "market_cap": 10000.0,
        "accounting_comparability": "directly_comparable",
        "period_compatible": True,
    }
    row.update(extra)
    return resolve_peer_identity(row)


def _package(rows, *, standard="US_GAAP", currency="USD", identity=None):
    return {
        "identity": identity or {"ticker": "PEER", "cik": "123", "reporting_currency": currency, "accounting_standard": standard},
        "package": {"reporting_currency": currency, "company_inputs": {"actuals": rows[-1]["metrics"] if rows else {}, "history": rows}},
    }


def _row(period, **metrics):
    defaults = {
        "revenue": 1000.0,
        "operating_income": 200.0,
        "net_income": 140.0,
        "depreciation_amortization": 50.0,
        "operating_cash_flow": 220.0,
        "capex": 60.0,
        "stock_based_compensation": 30.0,
        "diluted_shares": 100.0,
        "total_debt": 300.0,
        "cash_and_equivalents": 150.0,
        "stockholders_equity": 600.0,
        "research_and_development": 80.0,
    }
    defaults.update(metrics)
    return {"period_end": period, "metrics": defaults}


class PeerDiscoveryAndBasketTests(unittest.TestCase):
    """Candidate discovery, identity, similarity and purpose-separated basket tests."""

    def test_luxury_manufacturer_can_have_distinct_luxury_and_manufacturing_peers(self):
        subject = _subject_profile()
        luxury = _candidate(
            "RMS",
            description="High-end luxury leather goods, fashion and accessories with heritage brand pricing power.",
            gross_margin=0.67,
            operating_margin=0.31,
            capex_pct_revenue=0.06,
            revenue_cagr=0.11,
            segments=["Luxury goods"],
        )
        auto = _candidate(
            "RACE",
            description="Manufactures high-performance sports cars and luxury automobiles with engineering and racing operations.",
            gross_margin=0.50,
            operating_margin=0.24,
            capex_pct_revenue=0.18,
            revenue_cagr=0.09,
            segments=["Automotive manufacturing"],
            adjacent_or_substitute=True,
        )
        result = classify_peer_baskets_full(subject, [luxury, auto])
        lux = result["candidate_rationales"][luxury["canonical_issuer_key"]]
        aut = result["candidate_rationales"][auto["canonical_issuer_key"]]
        self.assertIn("economic_comparables", lux["accepted_baskets"])
        self.assertIn("cost_of_capital_peers", aut["accepted_baskets"])
        self.assertTrue(set(lux["accepted_baskets"]) != set(aut["accepted_baskets"]))

    def test_direct_competitor_can_be_unsuitable_for_relative_valuation(self):
        subject = _subject_profile()
        direct = _candidate(
            "LUX1",
            description="High-end luxury leather goods and fashion accessories with strong brand pricing power.",
            financial_statements_available=False,
            operating_metrics_available=False,
            metrics_available=False,
            price_ready=False,
            revenue_m=None,
            ev_ebit=None,
            ev_ebitda=None,
            ev_revenue=None,
            pe=None,
            price_fcf=None,
            market_cap=None,
        )
        result = classify_peer_baskets_full(subject, [direct])
        rationale = result["candidate_rationales"][direct["canonical_issuer_key"]]
        self.assertIn("direct_competitors", rationale["accepted_baskets"])
        self.assertIn("relative_valuation_comparables", rationale["rejected_baskets"])
        self.assertIn("requires verified identity/business", rationale["rejected_baskets"]["relative_valuation_comparables"])

    def test_diversified_company_can_be_comparable_at_segment_level_only(self):
        subject = _subject_profile(archetypes=["diversified"], description="Diversified industrial and media conglomerate.", segments=["Aerospace", "Broadcast media"])
        segment_only = _candidate(
            "SEG",
            description="Operates an airline and a separate aerospace components division.",
            segments=["Aerospace"],
            segment_matches_subject=True,
            product_overlap=None,
        )
        result = classify_peer_baskets_full(subject, [segment_only])
        rationale = result["candidate_rationales"][segment_only["canonical_issuer_key"]]
        self.assertIn("segment_peers", rationale["accepted_baskets"])
        self.assertNotIn("economic_comparables", rationale["accepted_baskets"])

    def test_cross_listing_does_not_duplicate_economic_issuer(self):
        primary = _candidate("ASML", cik="937966", description="Semiconductor lithography equipment supplier.", exchange="NASDAQ")
        adr = _candidate("ASMLF", cik="937966", description="Semiconductor lithography equipment supplier.", exchange="OTC")
        merged = merge_candidates([primary, adr])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["canonical_issuer_key"], "cik:937966")
        self.assertEqual(len(merged[0]["listings"]), 2)
        self.assertIn("ASMLF", merged[0].get("aliases") or [])

    def test_peer_financial_facts_never_become_subject_facts(self):
        document = {
            "ticker": "SUBJ",
            "identity": {"ticker": "SUBJ", "reporting_currency": "USD"},
            "financial_package": {
                "reporting_currency": "USD",
                "company_inputs": {
                    "actuals": {"revenue": 100.0, "operating_income": 20.0, "net_income": 15.0},
                    "history": [{"period_end": "2025-12-31", "metrics": {"revenue": 100.0, "operating_income": 20.0, "net_income": 15.0}}],
                },
            },
            "profile": {"actuals": {"revenue": 100.0, "operating_income": 20.0, "net_income": 15.0, "diluted_shares": 10.0}, "shares": 10.0, "valuation_currency": "USD"},
            "market": {"market_cap": 1000.0, "price_currency": "USD"},
            "peers": {"peer_metrics": {"PEER": {"ticker": "PEER", "revenue_m": 999999.0, "operating_margin": 0.99, "cik": "999"}}},
        }
        metrics = subject_metrics_from_document(document, economic_profile=build_economic_profile(document))
        self.assertEqual(metrics["revenue_m"], 100.0)
        self.assertAlmostEqual(metrics["operating_margin"], 0.20, places=6)
        self.assertNotEqual(metrics["revenue_m"], 999999.0)

    def test_listing_exchange_does_not_determine_issuer_domicile(self):
        identity = resolve_peer_identity({"ticker": "RACE", "name": "Ferrari N.V.", "cik": "1648416", "exchange": "NYSE", "domicile": "Netherlands", "security_type": "ordinary_share"})
        self.assertEqual(identity["domicile"], "Netherlands")
        self.assertEqual(identity["listing"]["exchange"], "NYSE")
        self.assertTrue(identity["listing_exchange_is_not_domicile"])

    def test_missing_evidence_does_not_improve_similarity(self):
        subject = _subject_profile()
        sparse = _candidate("SPARSE", description="High-end luxury leather goods and fashion with heritage brand pricing power.")
        # Remove all non-core observed dimensions so only the matching description remains.
        for field in ("revenue_cagr", "operating_margin", "gross_margin", "capex_pct_revenue", "revenue_m", "market_cap", "beta", "segments"):
            sparse.pop(field, None)
        rich = _candidate(
            "RICH",
            description="High-end luxury leather goods and fashion with heritage brand pricing power and global retail distribution.",
            gross_margin=0.67,
            operating_margin=0.31,
            capex_pct_revenue=0.06,
            revenue_cagr=0.11,
            segments=["Luxury goods"],
        )
        sparse_sim = assess_peer_similarity(subject, sparse)
        rich_sim = assess_peer_similarity(subject, rich)
        self.assertGreater(sparse_sim["missing_weight_share"], 0.5)
        self.assertGreater(rich_sim["coverage"], sparse_sim["coverage"])
        self.assertGreater(rich_sim["score"], sparse_sim["score"])
        self.assertTrue(sparse_sim["missing_evidence_penalised"])

    def test_unsupported_ai_suggestions_remain_unverified_candidates(self):
        document = {"ticker": "SUBJ", "identity": {"ticker": "SUBJ"}, "evidence": [{"evidence_id": "E1", "text": "Public business description."}], "profile": {"archetype": "software"}}
        snapshot = {
            "candidates": [
                {
                    "ticker": "GHOST",
                    "name": "Ghost Software",
                    "exchange": "NASDAQ",
                    "domicile": "United States",
                    "discovery_reason": "looks similar",
                    "discovery_evidence_ids": ["E1"],
                    "similarities": ["software"],
                }
            ]
        }
        result = discover_peer_candidates(document, ai_snapshot=snapshot)
        ghost = next(row for row in result["candidates"] if row.get("ticker") == "GHOST")
        self.assertEqual(ghost["discovery_source"], "ai_proposed_candidate_hypothesis")
        self.assertEqual(ghost["identity_status"], "unverified_candidate")
        self.assertNotEqual(ghost["business_status"], "verified")
        self.assertTrue(ghost["requires_independent_verification"])
        baskets = classify_peer_baskets_full(_subject_profile(archetypes=["software"]), [ghost])
        self.assertEqual(baskets["basket_counts"]["direct_competitors"], 0)
        self.assertEqual(baskets["basket_counts"]["relative_valuation_comparables"], 0)

    def test_missing_peer_prices_do_not_prevent_operating_comparisons(self):
        subject = {"revenue_cagr": 0.10, "operating_margin": 0.20}
        peers = {
            "P1": {"ticker": "P1", "revenue_cagr": 0.12, "operating_margin": 0.18},
            "P2": {"ticker": "P2", "revenue_cagr": 0.08, "operating_margin": 0.22},
            "P3": {"ticker": "P3", "revenue_cagr": 0.09, "operating_margin": 0.19},
        }
        comparison = compare_peer_performance(subject, peers)
        self.assertTrue(comparison["available"])
        self.assertEqual(comparison["comparisons"]["revenue_growth"]["status"], "observed_similar")
        self.assertTrue(comparison["operating_comparison_available_without_market_prices"])
        valuation = robust_relative_valuation(subject, [{**row, "peer_multiple_eligible": True} for row in peers.values()])
        self.assertFalse(valuation["available"])
        self.assertIn(valuation["refusal_reason"], {"insufficient_credible_peers", "no_valid_multiples_for_subject_archetype"})

    def test_duplicate_peer_does_not_change_basket_statistics(self):
        candidate = _candidate("UNIQ", cik="555", description="High-end luxury leather goods and fashion with brand pricing power.")
        merged = merge_candidates([candidate, copy.deepcopy(candidate)])
        self.assertEqual(len(merged), 1)
        stats_single = robust_statistics([10.0])
        stats_duplicate_raw = robust_statistics([10.0, 10.0])
        self.assertEqual(stats_single["median"], stats_duplicate_raw["median"])
        # The pipeline deduplicates before statistics; merged peer count is one, not two.
        subject = _subject_profile()
        baskets = classify_peer_baskets_full(subject, merged)
        self.assertEqual(baskets["basket_counts"]["economic_comparables"], 1)


class PeerFinancialNormalizationAndMetricsTests(unittest.TestCase):
    """Peer financial normalization, comparability and metric tests."""

    def test_negative_earnings_invalidate_pe_only(self):
        package = _package([_row("2024-12-31", net_income=80.0), _row("2025-12-31", net_income=-20.0)])
        normalized = normalize_peer_financials(package, subject_currency="USD")
        metrics = compute_peer_metrics(normalized, market_data={"market_cap": 1000.0, "enterprise_value": 1150.0})
        self.assertIsNone(metrics["pe"])
        self.assertIsNone(metrics["metrics"]["pe"]["value"])
        self.assertEqual(metrics["metrics"]["pe"]["reason"], "negative_or_missing_earnings_or_market_cap")
        self.assertIsNotNone(metrics["ev_ebit"])
        self.assertIsNotNone(metrics["ev_revenue"])

    def test_incompatible_accounting_periods_prevent_affected_comparison(self):
        package = _package([_row("2022-12-31"), _row("2023-12-31")])
        normalized = normalize_peer_financials(package, subject_currency="USD", subject_period_end="2026-09-30")
        self.assertEqual(normalized["period_compatibility"], "incompatible")
        self.assertEqual(normalized["comparability_by_metric_group"]["income_statement"], "incompatible")
        metrics = compute_peer_metrics(normalized)
        self.assertFalse(metrics["available"])
        self.assertEqual(metrics["metrics"]["revenue"]["comparability"], "incompatible")

    def test_bank_not_assessed_with_industrial_hamada_or_ev_ebitda(self):
        beta_review = review_beta_and_cost_of_capital(
            own_beta_detail={"selected_own_beta": 1.1, "reliability": "high"},
            peer_betas=[
                {"ticker": "P1", "beta": 1.0, "debt_to_equity": 2.0, "tax_rate": 0.21},
                {"ticker": "P2", "beta": 1.2, "debt_to_equity": 1.5, "tax_rate": 0.21},
                {"ticker": "P3", "beta": 0.9, "debt_to_equity": 2.5, "tax_rate": 0.21},
            ],
            archetypes=["bank"],
            cost_of_capital_inputs={"tax_rate": 0.21},
        )
        self.assertTrue(beta_review["financial_issuer"])
        self.assertIsNone(beta_review["peer_bottom_up"])
        self.assertIn("industrial_hamada_not_applied_to_financial_issuer", beta_review["warnings"])
        bank_profile = {"archetypes": ["bank"]}
        bank_metrics = compute_peer_metrics(
            normalize_peer_financials(_package([_row("2024-12-31"), _row("2025-12-31")]), subject_currency="USD"), economic_profile=bank_profile, market_data={"market_cap": 1000.0}
        )
        valuation = robust_relative_valuation(bank_metrics, [{**_candidate("B1"), "pe": 10.0}, {**_candidate("B2"), "pe": 12.0}, {**_candidate("B3"), "pe": 11.0}], economic_profile=bank_profile)
        self.assertEqual(valuation["preferred_multiples"], ["pe"])
        self.assertNotIn("ev_ebitda", valuation["preferred_multiples"])

    def test_reit_template_does_not_require_industrial_capex_assumptions(self):
        document = {
            "ticker": "REITX",
            "profile": {"archetype": "REIT", "description": "A real estate investment trust focused on net lease properties.", "segments": ["Commercial real estate"]},
            "evidence": [{"evidence_id": "E1", "text": "The REIT generates rent from long-term leases; occupancy and FFO are key metrics."}],
        }
        profile = build_economic_profile(document)
        self.assertIn("reit", profile["archetypes"])
        self.assertIn("price_affo", profile["archetype_templates"]["reit"]["valuation_metrics"])
        self.assertIn("ffo_per_share", profile["archetype_templates"]["reit"]["operating_metrics"])
        package = _package([_row("2024-12-31", capex=None), _row("2025-12-31", capex=None)])
        metrics = compute_peer_metrics(normalize_peer_financials(package, subject_currency="USD"), economic_profile=profile)
        self.assertTrue(metrics["available"])
        self.assertNotIn("reit_requires_industrial_capex", " ".join(metrics["limitations"]))

    def test_material_different_peer_accounting_treatment_is_surfaced(self):
        package = _package([_row("2024-12-31"), _row("2025-12-31")], standard="IFRS")
        normalized = normalize_peer_financials(package, subject_currency="USD", subject_accounting_standard="US_GAAP")
        self.assertEqual(normalized["standard_compatibility"], "partially_comparable")
        self.assertEqual(normalized["treatments"]["accounting_standard"]["compatibility"], "partially_comparable")
        self.assertIn("accounting_standard_mismatch:US_GAAP_vs_IFRS", " ".join(normalized["limitations"]))
        metrics = compute_peer_metrics(normalized)
        self.assertEqual(metrics["metrics"]["revenue"]["comparability"], "partially_comparable")

    def test_future_filings_cannot_enter_historical_analysis(self):
        rows = [_row("2025-12-31"), _row("2026-12-31", revenue=5000.0)]
        rows[-1]["filing_date"] = "2027-02-15"
        normalized = normalize_peer_financials(_package(rows), as_of="2026-06-30", subject_currency="USD")
        self.assertEqual(normalized["latest_period_end"], "2025-12-31")
        self.assertEqual(len(normalized["rows"]), 1)
        self.assertNotEqual(normalized["rows"][-1]["metrics"]["revenue"], 5000.0)

    def test_peer_restatement_invalidates_dependent_comparisons_only_and_preserves_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = PeerFinancialCache(tmp)
            v1 = cache.put({"revenue": 100.0, "dependent_tags": ["comparison"]}, issuer_key="cik:123", as_of="2026-06-30", source_fingerprint="hash1")
            v2 = cache.put({"revenue": 90.0, "dependent_tags": ["comparison"]}, issuer_key="cik:123", as_of="2026-06-30", source_fingerprint="hash2")
            other = cache.put({"beta": 1.1, "dependent_tags": ["beta"]}, issuer_key="cik:123", as_of="2026-06-30", data_version="beta_v1", freshness_policy="beta", source_fingerprint="hashb")
            self.assertEqual(v1["version"], 1)
            self.assertEqual(v2["version"], 2)
            self.assertTrue((Path(tmp) / f"{v1['cache_key']}_v1.json").exists())
            invalidation = cache.invalidate_dependents(issuer_key="cik:123", as_of="2026-06-30", changed_source_hash="hash2", dependent_tags=["comparison"])
            self.assertIn(v1["cache_key"], invalidation["invalidated_keys"])
            self.assertTrue(invalidation["history_preserved"])
            latest = cache.get(issuer_key="cik:123", as_of="2026-06-30")
            self.assertEqual(latest["status"], "invalidated_selective")
            self.assertIsNotNone(other)
            self.assertTrue((Path(tmp) / f"{v1['cache_key']}_v1.json").exists())

    def test_cross_company_financial_package_reuse_avoids_redundant_acquisition(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = PeerFinancialCache(tmp)
            calls = {"n": 0}

            def acquire(*_args, **_kwargs):
                calls["n"] += 1
                return {
                    "identity": {"ticker": "MSFT", "cik": "789019", "reporting_currency": "USD", "accounting_standard": "US_GAAP"},
                    "package": {"reporting_currency": "USD", "company_inputs": {"actuals": {"revenue": 200.0}, "history": [_row("2025-12-31", revenue=200.0)]}},
                }

            first = acquire_peer_financials({"ticker": "MSFT", "cik": "789019", "name": "Microsoft"}, as_of="2026-06-30", level=2, cache=cache, acquire_fn=acquire)
            second = acquire_peer_financials({"ticker": "MSFT", "cik": "789019", "name": "Microsoft Corporation"}, as_of="2026-06-30", level=2, cache=cache, acquire_fn=acquire)
            self.assertEqual(calls["n"], 1)
            self.assertEqual(first["cache_status"], "written_new_version")
            self.assertEqual(second["cache_status"], "reused_existing_version")
            self.assertIsNotNone(second["reused_from"])
            self.assertEqual(first["canonical_issuer_key"], second["canonical_issuer_key"])

    def test_quota_exhaustion_preserves_successful_peer_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = PeerFinancialCache(tmp)
            payload = {
                "identity": {"ticker": "X", "cik": "42", "reporting_currency": "USD"},
                "package": {"reporting_currency": "USD", "company_inputs": {"actuals": {"revenue": 100.0}, "history": [_row("2025-12-31", revenue=100.0)]}},
            }
            first = acquire_peer_financials({"ticker": "X", "cik": "42", "name": "X", "financial_package": payload}, as_of="2026-06-30", cache=cache)
            self.assertEqual(first["status"], "normalized")

            def quota_failure(*_args, **_kwargs):
                raise RuntimeError("HTTP 429 quota exhausted")

            second = acquire_peer_financials({"ticker": "X2", "cik": "42", "name": "X"}, as_of="2026-06-30", cache=cache, acquire_fn=quota_failure)
            self.assertEqual(second["status"], "reused")
            self.assertEqual(second["cache_status"], "reused_existing_version")


class RobustRelativeValuationAndBetaTests(unittest.TestCase):
    """Robust relative valuation, beta review and contributor-integrity tests."""

    def test_removing_most_influential_peer_exposes_sensitivity_and_leave_one_out(self):
        stats = robust_statistics([10.0, 11.0, 100.0])
        self.assertIsNotNone(stats["leave_one_out_median_range"])
        self.assertGreater(stats["leave_one_out_sensitivity"], 0.25)
        self.assertTrue(stats["small_sample"])
        self.assertGreaterEqual(stats["leave_one_out_median_range"][1], 50.0)
        self.assertLessEqual(stats["leave_one_out_median_range"][0], 11.0)

    def test_insufficient_credible_peers_causes_relative_valuation_refusal(self):
        subject = {"revenue_m": 100.0, "ebit_m": 20.0, "ebitda_m": 25.0, "net_income_m": 15.0, "free_cash_flow": 12.0, "reported_values": {"diluted_shares": 10.0}}
        peers = [
            {"ticker": "P1", "peer_multiple_eligible": True, "ev_ebit": 12.0, "ev_ebitda": 8.0},
            {"ticker": "P2", "peer_multiple_eligible": True, "ev_ebit": 13.0, "ev_ebitda": 9.0},
        ]
        result = robust_relative_valuation(subject, peers, minimum_peers=3)
        self.assertTrue(result["refused"])
        self.assertFalse(result["available"])
        self.assertIn(result["refusal_reason"], {"insufficient_credible_peers", "no_valid_multiples_for_subject_archetype"})
        self.assertIsNone(result["indicative_value_range"])

    def test_irrelevant_peer_does_not_influence_valuation(self):
        subject = {"revenue_m": 100.0, "ebit_m": 20.0, "ebitda_m": 25.0, "net_income_m": 15.0, "reported_values": {"diluted_shares": 10.0}}
        peers = [{"ticker": f"P{i}", "peer_multiple_eligible": True, "ev_ebit": 10.0 + i, "ev_ebitda": 8.0 + i} for i in range(3)]
        baseline = robust_relative_valuation(subject, peers)
        with_irrelevant = robust_relative_valuation(subject, [*peers, {"ticker": "UNRELATED", "peer_multiple_eligible": False, "ev_ebit": 999.0, "ev_ebitda": 999.0, "valuation_ineligible": True}])
        self.assertEqual(baseline["methods"]["ev_ebit"]["statistics"]["median"], with_irrelevant["methods"]["ev_ebit"]["statistics"]["median"])
        self.assertNotIn("UNRELATED", with_irrelevant["credible_peer_tickers"])

    def test_peer_prices_do_not_change_frozen_standalone_forecast(self):
        frozen = {"available": True, "revenue_growth": [0.11, 0.10], "operating_margin": [0.30, 0.30]}
        peers_low = {
            "P1": {"revenue_cagr": 0.08, "operating_margin": 0.25, "ev_ebit": 10.0},
            "P2": {"revenue_cagr": 0.09, "operating_margin": 0.24, "ev_ebit": 11.0},
            "P3": {"revenue_cagr": 0.07, "operating_margin": 0.26, "ev_ebit": 12.0},
        }
        peers_high = copy.deepcopy(peers_low)
        for row in peers_high.values():
            row["ev_ebit"] *= 2.0
        first = challenge_independent_forecast(frozen, subject_metrics={"capex_pct_revenue": 0.05}, peer_metrics_by_ticker=peers_low, guidance_implied_growth=0.05)
        second = challenge_independent_forecast(frozen, subject_metrics={"capex_pct_revenue": 0.05}, peer_metrics_by_ticker=peers_high, guidance_implied_growth=0.05)
        self.assertEqual(first["frozen_standalone_forecast_hash"], second["frozen_standalone_forecast_hash"])
        self.assertEqual(first["frozen_standalone_forecast"], frozen)
        self.assertFalse(first["peer_market_multiples_used_for_intrinsic_revision"])
        relative = robust_relative_valuation(
            {"revenue_m": 100.0, "ebit_m": 20.0, "ebitda_m": 25.0, "reported_values": {"diluted_shares": 10.0}},
            [
                {"ticker": "P1", "peer_multiple_eligible": True, "ev_ebit": 10.0},
                {"ticker": "P2", "peer_multiple_eligible": True, "ev_ebit": 12.0},
                {"ticker": "P3", "peer_multiple_eligible": True, "ev_ebit": 14.0},
            ],
        )
        self.assertFalse(relative["standalone_intrinsic_valuation_affected"])
        self.assertFalse(relative["peer_market_estimates_used_as_claim_bounds"])

    def test_changing_peer_operating_evidence_can_change_supported_forecast_challenge(self):
        frozen = {"available": True, "revenue_growth": [0.11, 0.10], "operating_margin": [0.30, 0.30]}
        low_peers = {"P1": {"revenue_cagr": 0.05}, "P2": {"revenue_cagr": 0.05}, "P3": {"revenue_cagr": 0.055}}
        high_peers = {"P1": {"revenue_cagr": 0.12}, "P2": {"revenue_cagr": 0.13}, "P3": {"revenue_cagr": 0.115}}
        low = challenge_independent_forecast(frozen, subject_metrics={}, peer_metrics_by_ticker=low_peers, guidance_implied_growth=0.05)
        high = challenge_independent_forecast(frozen, subject_metrics={}, peer_metrics_by_ticker=high_peers, guidance_implied_growth=0.05)
        self.assertEqual(low["outcome"], "supports_management_guidance")
        self.assertEqual(high["outcome"], "supports_independent_forecast")
        self.assertEqual(low["frozen_standalone_forecast"], high["frozen_standalone_forecast"])
        # An explicit revision requires evidence IDs and a deterministic calculation.
        no_evidence = challenge_independent_forecast(frozen, subject_metrics={}, peer_metrics_by_ticker=low_peers, guidance_implied_growth=0.05, allow_revision=True)
        with_evidence = challenge_independent_forecast(
            frozen, subject_metrics={}, peer_metrics_by_ticker=low_peers, guidance_implied_growth=0.05, allow_revision=True, revision_basis_evidence_ids=["E_PEER"]
        )
        self.assertFalse(no_evidence["revision"]["applied"])
        self.assertTrue(with_evidence["revision"]["applied"])
        self.assertIn("calculation", with_evidence["revision"])
        self.assertNotEqual(with_evidence["revised_forecast"]["revenue_growth"][0], frozen["revenue_growth"][0])

    def test_incompatible_peer_operating_evidence_and_concentration_are_disclosed(self):
        subject = {"revenue_m": 100.0, "ebit_m": 20.0, "ebitda_m": 25.0, "reported_values": {"diluted_shares": 10.0}, "latest_period_end": "2025-12-31", "presentation_currency": "USD"}
        peers = [
            {
                "ticker": "P1",
                "peer_multiple_eligible": True,
                "enterprise_value_verified": True,
                "enterprise_value_m": 200.0,
                "operating_income_m": 20.0,
                "period_end": "2025-12-31",
                "valuation_currency": "USD",
                "accounting_comparability": "partially_comparable",
            },
            {
                "ticker": "P2",
                "peer_multiple_eligible": True,
                "enterprise_value_verified": True,
                "enterprise_value_m": 240.0,
                "operating_income_m": 20.0,
                "period_end": "2025-12-31",
                "valuation_currency": "USD",
                "accounting_comparability": "partially_comparable",
            },
            {
                "ticker": "P3",
                "peer_multiple_eligible": True,
                "enterprise_value_verified": True,
                "enterprise_value_m": 2000.0,
                "operating_income_m": 20.0,
                "period_end": "2025-12-31",
                "valuation_currency": "USD",
                "accounting_comparability": "partially_comparable",
            },
        ]
        bridge = {
            "financial_debt": 0.0,
            "cash_and_equivalents": 0.0,
            "short_term_investments": 0.0,
            "minority_interest": 0.0,
            "preferred_equity": 0.0,
            "lease_liabilities": 0.0,
            "non_operating_investments": 0.0,
            "diluted_shares": 10.0,
            "valuation_currency": "USD",
        }
        result = robust_relative_valuation(subject, peers, subject_bridge=bridge)
        self.assertTrue(result["available"])
        comparison = compare_peer_performance({"operating_margin": 0.2}, {row["ticker"]: row for row in peers})
        self.assertTrue(comparison["available"])
        self.assertTrue(result["concentration_disclosure"]["method_leave_one_out_sensitivity"]["ev_ebit"] > 0.25)
        self.assertTrue(result["small_sample_warning"])
        self.assertIn("peer relative valuation is kept separate", " ".join(result["limitations"]))


class EconomicProfileAndOfflineTests(unittest.TestCase):
    """Economic profile provenance, offline isolation and pipeline consistency tests."""

    def test_profile_separates_facts_calculations_ai_hypotheses_and_unknowns(self):
        document = {
            "ticker": "TEST",
            "profile": {
                "archetype": "software",
                "description": "Cloud software with subscription revenue.",
                "actuals": {"revenue": 100.0, "operating_income": 20.0, "capex": 5.0, "stock_based_compensation": 10.0},
            },
            "evidence": [{"evidence_id": "E1", "text": "The company sells cloud software subscriptions with recurring revenue."}],
        }
        profile = build_economic_profile(document)
        self.assertEqual(profile["primary_archetype"], "software")
        self.assertEqual(profile["characteristics"]["recurring_revenue"]["provenance"], "disclosed_fact_or_evidence_excerpt")
        self.assertEqual(profile["characteristics"]["commodity_exposure"]["provenance"], "unknown")
        self.assertIn("capex_pct_revenue", profile["deterministic_metrics"])
        self.assertGreater(profile["provenance_summary"]["unknown"], 0)
        self.assertEqual(profile["ai_assistance"]["used"], False)

    def test_offline_stage_isolation_and_consistency_with_direct_pipeline(self):
        document = {
            "ticker": "TEST",
            "as_of": "2026-06-30T00:00:00+00:00",
            "identity": {"ticker": "TEST", "cik": "1", "reporting_currency": "USD"},
            "financial_package": {
                "reporting_currency": "USD",
                "company_inputs": {
                    "actuals": {"revenue": 100.0, "operating_income": 20.0, "net_income": 15.0, "diluted_shares": 10.0},
                    "history": [{"period_end": "2026-01-31", "metrics": {"revenue": 100.0, "operating_income": 20.0, "net_income": 15.0}}],
                },
            },
            "profile": {
                "archetype": "software",
                "actuals": {"revenue": 100.0, "operating_income": 20.0, "net_income": 15.0, "diluted_shares": 10.0},
                "shares": 10.0,
                "valuation_currency": "USD",
                "market_cap": 1000.0,
            },
            "market": {"description": "Cloud software subscription platform.", "market_cap": 1000.0, "price_currency": "USD"},
            "peers": {
                "peer_metrics": {
                    "P1": {
                        "ticker": "P1",
                        "cik": "2",
                        "description": "Cloud software subscription platform serving enterprises.",
                        "revenue_m": 200.0,
                        "operating_margin": 0.22,
                        "revenue_cagr": 0.12,
                        "beta": 1.0,
                        "ev_ebit": 15.0,
                        "peer_multiple_eligible": True,
                        "similarity": {"description_token_overlap": 0.10, "industry_match": 1.0, "sic_exact": 1.0},
                    },
                    "P2": {
                        "ticker": "P2",
                        "cik": "3",
                        "description": "Enterprise cloud software subscription provider.",
                        "revenue_m": 300.0,
                        "operating_margin": 0.24,
                        "revenue_cagr": 0.11,
                        "beta": 1.1,
                        "ev_ebit": 16.0,
                        "peer_multiple_eligible": True,
                        "similarity": {"description_token_overlap": 0.09, "industry_match": 1.0, "sic_exact": 1.0},
                    },
                    "P3": {
                        "ticker": "P3",
                        "cik": "4",
                        "description": "Subscription software platform for business workflows.",
                        "revenue_m": 400.0,
                        "operating_margin": 0.26,
                        "revenue_cagr": 0.10,
                        "beta": 1.0,
                        "ev_ebit": 14.0,
                        "peer_multiple_eligible": True,
                        "similarity": {"description_token_overlap": 0.08, "industry_match": 1.0, "sic_exact": 1.0},
                    },
                }
            },
            "evidence": [],
        }
        # Direct function vs stage wrapper path share the same production pipeline.
        direct = run_peer_intelligence(document, config={"offline": True})
        self.assertEqual(direct["summary"]["external_calls"], 0)
        self.assertEqual(direct["summary"]["ai_calls"], 0)
        self.assertTrue(direct["available"])
        self.assertTrue(direct["forecast_challenge"]["frozen_standalone_forecast_preserved"])
        # run-stage consumes the same production result for a frozen evidence file.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test_frozen.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            stage = run_stage("peer_integration", ticker="TEST", evidence=path, offline=True, mode="recompute")
        self.assertEqual(stage["external_calls"], 0)
        self.assertEqual(stage["ai_calls"], 0)
        self.assertEqual(stage["outputs"]["summary"]["candidate_count"], direct["summary"]["candidate_count"])
        self.assertEqual(stage["outputs"]["similarity_and_baskets"]["basket_counts"], direct["similarity_and_baskets"]["basket_counts"])
        self.assertEqual(stage["outputs"]["forecast_challenge"]["outcome"], direct["forecast_challenge"]["outcome"])


if __name__ == "__main__":
    unittest.main()
