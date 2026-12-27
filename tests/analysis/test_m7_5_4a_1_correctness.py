"""Milestone 7.5.4A.1 — capital bridge, beta eligibility and contributor invariants."""
# pylint: disable=too-few-public-methods,wrong-import-position,missing-class-docstring,missing-function-docstring

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.analysis.peer_comparison import (  # noqa: E402
    _subject_equity_bridge,
    challenge_independent_forecast,
    compare_peer_performance,
    review_beta_and_cost_of_capital,
    robust_relative_valuation,
)
from invest.analysis.peer_discovery import merge_candidates  # noqa: E402
from invest.analysis.peer_financials import (  # noqa: E402
    acquire_peer_business_description,
    load_existing_analysis_package,
)
from invest.analysis.peer_intelligence import run_peer_intelligence  # noqa: E402


def _subject_metrics(period: str = "2025-12-31") -> dict:
    return {
        "latest_period_end": period,
        "presentation_currency": "USD",
        "revenue_m": 1000.0,
        "ebit_m": 100.0,
        "ebitda_m": 150.0,
        "net_income_m": 80.0,
        "free_cash_flow": 60.0,
        "revenue_cagr": 0.08,
        "operating_margin": 0.10,
        "fcf_margin": 0.06,
        "reported_values": {"diluted_shares": 10.0},
    }


def _bridge(**overrides) -> dict:
    base = {
        "financial_debt": {"value": 200.0, "status": "directly_verified"},
        "cash_and_equivalents": {"value": 50.0, "status": "directly_verified"},
        "short_term_investments": {"value": 10.0, "status": "directly_verified"},
        "minority_interest": {"value": 5.0, "status": "directly_verified"},
        "preferred_equity": {"value": 3.0, "status": "directly_verified"},
        "lease_liabilities": {"value": 7.0, "status": "directly_verified"},
        "non_operating_investments": {"value": 0.0, "status": "explicitly_zero"},
        "diluted_shares": 10.0,
        "share_basis": "ordinary",
        "valuation_currency": "USD",
    }
    base.update(overrides)
    return base


def _verified_ev_peer(ticker: str, multiple: float, *, ebit: float = 100.0, **extra) -> dict:
    row = {
        "ticker": ticker,
        "enterprise_value_verified": True,
        "enterprise_value_m": multiple * ebit,
        "operating_income_m": ebit,
        "ebitda_m": ebit * 1.5,
        "revenue_m": 1000.0,
        "market_cap_m": 1000.0,
        "period_end": "2025-12-31",
        "valuation_currency": "USD",
        "baskets": ["relative_valuation_comparables"],
    }
    row.update(extra)
    return row


def _qualified_beta_peer(ticker: str, beta: float, **extra) -> dict:
    row = {
        "ticker": ticker,
        "beta": beta,
        "cost_of_capital_eligible": True,
        "identity_verified": True,
        "selection_basis": "cost_of_capital_peer_basket",
        "status": "ok",
        "observations": 60,
        "correlation": 0.5,
        "window": "monthly_5y",
        "source": "Yahoo Finance monthly adjusted close vs SPY",
        "debt_to_equity": 0.2,
        "economic_similarity_confidence": "high",
        "baskets": ["cost_of_capital_peers"],
    }
    row.update(extra)
    return row


class CapitalBridgeCorrectnessTests(unittest.TestCase):
    def test_missing_debt_cannot_become_zero(self):
        bridge = _bridge()
        bridge.pop("financial_debt")
        resolved = _subject_equity_bridge(_subject_metrics(), subject_bridge=bridge)
        self.assertFalse(resolved["ready"])
        self.assertIn("financial_debt", resolved["missing_claims"])

    def test_missing_cash_cannot_become_zero(self):
        bridge = _bridge()
        bridge.pop("cash_and_equivalents")
        bridge.pop("short_term_investments")
        resolved = _subject_equity_bridge(_subject_metrics(), subject_bridge=bridge)
        self.assertFalse(resolved["ready"])
        self.assertIn("cash_and_equivalents", resolved["missing_claims"])

    def test_explicit_verified_zero_remains_valid(self):
        bridge = _bridge(
            financial_debt={"value": 0.0, "status": "directly_verified"},
            cash_and_equivalents={"value": 0.0, "status": "explicitly_zero"},
            short_term_investments={"value": 0.0, "status": "explicitly_zero"},
            minority_interest={"value": 0.0, "status": "explicitly_zero"},
            preferred_equity={"value": 0.0, "status": "explicitly_zero"},
            lease_liabilities={"value": 0.0, "status": "explicitly_zero"},
            non_operating_investments={"value": 0.0, "status": "explicitly_zero"},
        )
        resolved = _subject_equity_bridge(_subject_metrics(), subject_bridge=bridge)
        self.assertTrue(resolved["ready"])
        self.assertEqual(resolved["components"]["cash_addition"], 0.0)
        self.assertEqual(resolved["components"]["preferred_equity_deduction"], 0.0)
        self.assertEqual(resolved["claim_statuses"]["preferred_equity"], "explicitly_zero")

    def test_missing_minority_interest_cannot_disappear_from_bridge(self):
        bridge = _bridge()
        bridge.pop("minority_interest")
        resolved = _subject_equity_bridge(_subject_metrics(), subject_bridge=bridge)
        self.assertFalse(resolved["ready"])
        self.assertIn("minority_interest", resolved["missing_claims"])

    def test_missing_preferred_equity_cannot_disappear_from_bridge(self):
        bridge = _bridge()
        bridge["preferred_equity"] = {"value": None, "status": "missing_and_unresolved"}
        resolved = _subject_equity_bridge(_subject_metrics(), subject_bridge=bridge)
        self.assertFalse(resolved["ready"])
        self.assertIn("preferred_equity", resolved["missing_claims"])

    def test_material_unbounded_claims_prevent_authoritative_ev_derived_share_value(self):
        bridge = _bridge(minority_interest={"value": None, "status": "unresolved_material_uncertainty"})
        peers = [_verified_ev_peer(f"P{i}", 10.0 + i) for i in range(3)]
        result = robust_relative_valuation(_subject_metrics(), peers, subject_bridge=bridge, preferred_multiples=["ev_ebit"])
        method = result["methods"]["ev_ebit"]
        self.assertEqual(method["status"], "multiple_available_equity_bridge_incomplete")
        self.assertTrue(method["peer_multiple_available"])
        self.assertEqual(method["sample_size"], 3)
        self.assertTrue(method["enterprise_value_estimate_available"])
        self.assertFalse(method["common_equity_bridge_ready"])
        self.assertFalse(method["per_share_estimate_available"])
        self.assertFalse(method["publication_eligible"])
        self.assertIsNone(method["implied_value_per_share"])
        self.assertIsNotNone(method["implied_enterprise_value_m"])
        self.assertFalse(result["available"])
        self.assertFalse(result["publication_eligible"])

    def test_valid_multiples_remain_available_when_bridge_fails(self):
        bridge = _bridge(financial_debt=None)
        peers = [_verified_ev_peer(f"P{i}", 8.0 + i) for i in range(3)]
        result = robust_relative_valuation(_subject_metrics(), peers, subject_bridge=bridge, preferred_multiples=["ev_ebit", "ev_ebitda"])
        self.assertTrue(result["methods"]["ev_ebit"]["peer_multiple_available"])
        self.assertTrue(result["methods"]["ev_ebitda"]["peer_multiple_available"])
        self.assertEqual(result["methods"]["ev_ebit"]["contributors"], ["P0", "P1", "P2"])
        self.assertEqual(result["methods"]["ev_ebit"]["statistics"]["n"], 3)
        self.assertEqual(result["methods"]["ev_ebit"]["statistics"]["n"], len(result["methods"]["ev_ebit"]["contributors"]))
        self.assertTrue(result["ev_multiples_available_without_equity_bridge"])

    def test_leases_not_double_counted(self):
        # Debt already includes finance leases: explicit bridge must not deduct lease liabilities again.
        bridge = _bridge(lease_liabilities={"value": 70.0, "status": "already_included_elsewhere"}, debt_includes_leases=True)
        resolved = _subject_equity_bridge(_subject_metrics(), subject_bridge=bridge)
        self.assertTrue(resolved["ready"])
        self.assertEqual(resolved["components"]["lease_liability_deduction"], 0.0)
        bridge_double = _bridge(lease_liabilities={"value": 70.0, "status": "directly_verified"}, debt_includes_leases=False)
        peers = [_verified_ev_peer(f"P{i}", 10.0) for i in range(3)]
        first = robust_relative_valuation(_subject_metrics(), peers, subject_bridge=bridge, preferred_multiples=["ev_ebit"])
        second = robust_relative_valuation(_subject_metrics(), peers, subject_bridge=bridge_double, preferred_multiples=["ev_ebit"])
        self.assertGreater(first["methods"]["ev_ebit"]["implied_value_per_share"], second["methods"]["ev_ebit"]["implied_value_per_share"])
        self.assertAlmostEqual(first["methods"]["ev_ebit"]["implied_value_per_share"] - second["methods"]["ev_ebit"]["implied_value_per_share"], 7.0, places=6)

    def test_equity_multiples_remain_independent_of_unnecessary_ev_bridge(self):
        bridge = _bridge(short_term_investments=None, minority_interest=None)
        equity_peers = [
            {
                "ticker": "P1",
                "market_cap_m": 1000.0,
                "net_income_m": 100.0,
                "enterprise_value_verified": True,
                "enterprise_value_m": 900.0,
                "operating_income_m": 90.0,
                "period_end": "2025-12-31",
                "valuation_currency": "USD",
                "baskets": ["relative_valuation_comparables"],
            },
            {
                "ticker": "P2",
                "market_cap_m": 1200.0,
                "net_income_m": 100.0,
                "enterprise_value_verified": True,
                "enterprise_value_m": 1000.0,
                "operating_income_m": 90.0,
                "period_end": "2025-12-31",
                "valuation_currency": "USD",
                "baskets": ["relative_valuation_comparables"],
            },
            {
                "ticker": "P3",
                "market_cap_m": 1100.0,
                "net_income_m": 100.0,
                "enterprise_value_verified": True,
                "enterprise_value_m": 950.0,
                "operating_income_m": 90.0,
                "period_end": "2025-12-31",
                "valuation_currency": "USD",
                "baskets": ["relative_valuation_comparables"],
            },
        ]
        result = robust_relative_valuation(_subject_metrics(), equity_peers, subject_bridge=bridge, preferred_multiples=["ev_ebit", "pe"])
        self.assertEqual(result["methods"]["ev_ebit"]["status"], "multiple_available_equity_bridge_incomplete")
        self.assertFalse(result["methods"]["ev_ebit"]["per_share_estimate_available"])
        pe = result["methods"]["pe"]
        self.assertEqual(pe["status"], "available")
        self.assertTrue(pe["equity_method_independent_of_ev_bridge"])
        self.assertAlmostEqual(pe["implied_value_per_share"], 11.0 * 80.0 / 10.0, places=6)
        self.assertFalse(pe["common_equity_bridge_ready"])

    def test_ads_and_ordinary_share_conversions_reconcile_exactly(self):
        ordinary = robust_relative_valuation(
            _subject_metrics(),
            [_verified_ev_peer(f"P{i}", 10.0) for i in range(3)],
            subject_bridge=_bridge(diluted_shares=500.0, share_basis="ordinary", ads_ratio=5.0),
            preferred_multiples=["ev_ebit"],
        )
        ads = robust_relative_valuation(
            _subject_metrics(),
            [_verified_ev_peer(f"P{i}", 10.0) for i in range(3)],
            subject_bridge=_bridge(ordinary_shares=500.0, share_basis="ads", ads_ratio=5.0),
            preferred_multiples=["ev_ebit"],
        )
        self.assertAlmostEqual(ordinary["methods"]["ev_ebit"]["per_ordinary_share"], ads["methods"]["ev_ebit"]["per_ordinary_share"], places=9)
        self.assertAlmostEqual(ads["methods"]["ev_ebit"]["per_ads_value"], ordinary["methods"]["ev_ebit"]["per_ordinary_share"] * 5.0, places=9)
        self.assertAlmostEqual(ordinary["methods"]["ev_ebit"]["per_ads_value"], ordinary["methods"]["ev_ebit"]["per_ordinary_share"] * 5.0, places=9)

    def test_peer_side_unverified_capital_structure_is_rejected(self):
        peers = [{"ticker": f"P{i}", "ev_ebit": 10.0 + i, "market_cap_m": 1000.0, "debt_m": None, "cash_m": 100.0, "baskets": ["relative_valuation_comparables"]} for i in range(3)]
        result = robust_relative_valuation(_subject_metrics(), peers, subject_bridge=_bridge(), preferred_multiples=["ev_ebit"])
        self.assertEqual(result["methods"]["ev_ebit"]["status"], "insufficient_credible_peers")
        self.assertEqual(result["methods"]["ev_ebit"]["sample_size"], 0)
        self.assertTrue(all("unverified_peer_capital_structure_missing" in item["reason"] for item in result["methods"]["ev_ebit"]["rejected_peers"]))

    def test_production_caller_supplies_authoritative_bridge(self):
        raw = json.loads((ROOT / "fixtures/real/research/m7_3_6_1_regression_ADBE.json").read_text())
        document = raw["results"][0] if isinstance(raw.get("results"), list) and raw["results"] else raw
        result = run_peer_intelligence(document, config={"offline": True, "financial_level": 0})
        bridge = result["relative_valuation"]["subject_equity_bridge"]
        self.assertEqual(bridge["source"], "authoritative_capital_claims")
        self.assertTrue(bridge["ready"])
        self.assertEqual(bridge["missing_claims"], [])
        self.assertIn("subject_equity_bridge", result["relative_valuation"])
        self.assertFalse(result["relative_valuation"]["standalone_intrinsic_valuation_affected"])


class BetaEligibilityTests(unittest.TestCase):
    def test_ineligible_or_unreliable_beta_peer_cannot_influence_result(self):
        good = [_qualified_beta_peer(f"P{i}", 1.0 + 0.05 * i) for i in range(4)]
        baseline = review_beta_and_cost_of_capital(
            own_beta_detail={"selected_own_beta": 1.3, "reliability": "high"},
            peer_betas=good,
            cost_of_capital_inputs={
                "risk_free_rate": 0.04,
                "equity_risk_premium": 0.05,
                "tax_rate": 0.21,
                "equity_weight": 0.8,
                "debt_weight": 0.2,
                "pre_tax_cost_of_debt": 0.05,
                "target_debt_to_equity": 0.2,
            },
        )
        with_rejected = review_beta_and_cost_of_capital(
            own_beta_detail={"selected_own_beta": 1.3, "reliability": "high"},
            peer_betas=[
                *good,
                _qualified_beta_peer("EXTREME", 5.0, cost_of_capital_eligible=False),
                _qualified_beta_peer("VALSE", 0.1, selection_basis="valuation_similarity_only"),
                _qualified_beta_peer("LOWCORR", 0.2, correlation=0.05),
                _qualified_beta_peer("SHORT", 4.0, observations=12),
                _qualified_beta_peer("UNVERIFIED", 4.0, identity_verified=False),
            ],
            cost_of_capital_inputs={
                "risk_free_rate": 0.04,
                "equity_risk_premium": 0.05,
                "tax_rate": 0.21,
                "equity_weight": 0.8,
                "debt_weight": 0.2,
                "pre_tax_cost_of_debt": 0.05,
                "target_debt_to_equity": 0.2,
            },
        )
        self.assertEqual(with_rejected["peer_raw_beta_distribution"]["n"], 9)
        self.assertEqual(with_rejected["eligible_peer_beta_distribution"]["n"], 4)
        self.assertEqual(with_rejected["contributors"], ["P0", "P1", "P2", "P3"])
        self.assertEqual(with_rejected["sample_size"], len(with_rejected["contributors"]))
        self.assertAlmostEqual(with_rejected["proposed_peer_informed_beta"], baseline["proposed_peer_informed_beta"], places=10)
        self.assertAlmostEqual(with_rejected["wacc_change"], baseline["wacc_change"], places=10)
        self.assertEqual(len(with_rejected["rejected_peers"]), 5)

    def test_missing_leverage_is_not_zero_or_hamada_adjusted(self):
        peers = [_qualified_beta_peer(f"P{i}", 0.9 + 0.1 * i, debt_to_equity=None) for i in range(4)]
        result = review_beta_and_cost_of_capital(
            own_beta_detail={"selected_own_beta": 1.2, "reliability": "high"},
            peer_betas=peers,
            cost_of_capital_inputs={
                "risk_free_rate": 0.04,
                "equity_risk_premium": 0.05,
                "tax_rate": 0.21,
                "equity_weight": 0.8,
                "debt_weight": 0.2,
                "pre_tax_cost_of_debt": 0.05,
                "target_debt_to_equity": 0.2,
            },
            existing_reliability_weighted_beta=1.2,
        )
        self.assertFalse(result["peer_leverage_sufficient_for_hamada"])
        self.assertIsNone(result["peer_bottom_up"])
        self.assertFalse(result["peer_influence_applied"])
        self.assertEqual(result["combined_peer_reviewed_beta"], 1.2)
        self.assertIn("peer_leverage_missing_no_hamada_adjustment", result["warnings"])
        self.assertIn("peer_beta_diagnostic_only_not_combined", result["warnings"])

    def test_fewer_than_three_peers_is_diagnostic_only_and_wacc_not_auto_changed(self):
        peers = [_qualified_beta_peer("CNVS", 1.63, correlation=0.26)]
        result = review_beta_and_cost_of_capital(
            own_beta_detail={"selected_own_beta": 1.543, "reliability": "high"},
            peer_betas=peers,
            cost_of_capital_inputs={
                "risk_free_rate": 0.0498,
                "equity_risk_premium": 0.0423,
                "tax_rate": 0.166,
                "equity_weight": 0.9,
                "debt_weight": 0.1,
                "pre_tax_cost_of_debt": 0.05,
                "target_debt_to_equity": 0.1,
            },
            existing_reliability_weighted_beta=1.356,
            archetypes=["streaming"],
        )
        self.assertFalse(result["peer_influence_applied"])
        self.assertEqual(result["adopted_beta"], 1.356)
        self.assertEqual(result["combined_peer_reviewed_beta"], 1.356)
        self.assertEqual(result["own_historical_equity_beta"], 1.543)
        self.assertEqual(result["wacc_adopted"], result["wacc_before_peer_review"])
        self.assertEqual(result["wacc_change"], 0.0)
        self.assertTrue(result["wacc_change_is_diagnostic_not_applied"])
        self.assertIn("fewer_than_three_eligible_beta_peers", result["warnings"])

    def test_netflix_frozen_pipeline_rejects_unreliable_and_ineligible_beta_contributors(self):
        raw = json.loads((ROOT / "fixtures/real/research/m7_2g1_nflx_deep.json").read_text())
        document = raw["results"][0] if isinstance(raw["results"], list) and raw["results"] else raw
        result = run_peer_intelligence(document, config={"offline": True, "financial_level": 0})
        beta = result["beta_review"]
        # Of the old three candidate rows only CNVS has acceptable 5y regression evidence; IQ has
        # correlation 0.083 and MLMC has no regression status/window. One peer is diagnostic only.
        self.assertEqual(beta["contributors"], ["CNVS"])
        self.assertEqual(beta["sample_size"], 1)
        self.assertEqual(beta["eligible_peer_beta_distribution"]["n"], 1)
        self.assertEqual({row["ticker"] for row in beta["rejected_peers"]}, {"IQ", "MLMC"})
        self.assertFalse(beta["peer_influence_applied"])
        self.assertEqual(beta["adopted_beta"], beta["existing_production_beta"])
        self.assertEqual(beta["wacc_adopted"], beta["wacc_before_peer_review"])
        self.assertEqual(beta["proposed_peer_informed_beta"], beta["existing_production_beta"])
        self.assertNotEqual(beta["proposed_peer_informed_beta"], 1.085)
        self.assertEqual(beta["wacc_change"], 0.0)


class PurposeSpecificContributorTests(unittest.TestCase):
    def test_rejected_peer_with_extreme_margin_does_not_change_comparison(self):
        subject = {"operating_margin": 0.20, "revenue_cagr": 0.10}
        eligible = [{"ticker": f"E{i}", "operating_margin": 0.18 + 0.01 * i, "revenue_cagr": 0.08 + 0.01 * i, "baskets": ["economic_comparables"]} for i in range(3)]
        rejected = {"ticker": "REJECT", "operating_margin": 0.95, "revenue_cagr": 5.0, "baskets": ["direct_competitors"]}
        baseline = compare_peer_performance(subject, {row["ticker"]: row for row in eligible})
        with_rejected = compare_peer_performance(subject, {row["ticker"]: row for row in [*eligible, rejected]})
        self.assertEqual(with_rejected["peer_count"], baseline["peer_count"])
        self.assertEqual(with_rejected["comparisons"]["operating_margin"]["peer_statistics"]["median"], baseline["comparisons"]["operating_margin"]["peer_statistics"]["median"])
        self.assertEqual(with_rejected["comparisons"]["operating_margin"]["peer_statistics"]["contributors"], ["E0", "E1", "E2"])
        self.assertEqual(with_rejected["comparisons"]["operating_margin"]["peer_statistics"]["n"], len(with_rejected["comparisons"]["operating_margin"]["peer_statistics"]["contributors"]))

    def test_rejected_peer_with_extreme_multiple_does_not_change_valuation(self):
        subject = _subject_metrics()
        peer_template = {"enterprise_value_verified": True, "operating_income_m": 100.0, "period_end": "2025-12-31", "valuation_currency": "USD", "baskets": ["relative_valuation_comparables"]}
        peers = [{**peer_template, "ticker": f"P{i}", "enterprise_value_m": (10.0 + i) * 100.0} for i in range(3)]
        rejected = {**peer_template, "ticker": "REJECT", "enterprise_value_m": 9999.0, "peer_multiple_eligible": False, "baskets": ["direct_competitors"]}
        baseline = robust_relative_valuation(subject, peers, subject_bridge=_bridge(), preferred_multiples=["ev_ebit"])
        with_rejected = robust_relative_valuation(subject, [*peers, rejected], subject_bridge=_bridge(), preferred_multiples=["ev_ebit"])
        self.assertEqual(with_rejected["methods"]["ev_ebit"]["statistics"]["median"], baseline["methods"]["ev_ebit"]["statistics"]["median"])
        self.assertNotIn("REJECT", with_rejected["methods"]["ev_ebit"]["contributors"])
        self.assertEqual(with_rejected["methods"]["ev_ebit"]["sample_size"], 3)

    def test_metric_specific_rejection_does_not_invalidate_unrelated_metric(self):
        subject = {"operating_margin": 0.2, "revenue_cagr": 0.1}
        peers = {
            "E1": {"ticker": "E1", "operating_margin": 0.21, "revenue_cagr": 0.09, "baskets": ["economic_comparables"], "metric_eligibility": {"operating_margin": False}},
            "E2": {"ticker": "E2", "operating_margin": 0.19, "revenue_cagr": 0.11, "baskets": ["economic_comparables"]},
            "E3": {"ticker": "E3", "operating_margin": 0.18, "revenue_cagr": 0.10, "baskets": ["economic_comparables"]},
        }
        result = compare_peer_performance(subject, peers)
        self.assertEqual(result["comparisons"]["operating_margin"]["peer_statistics"]["contributors"], ["E2", "E3"])
        self.assertEqual(result["comparisons"]["revenue_growth"]["peer_statistics"]["contributors"], ["E1", "E2", "E3"])
        self.assertEqual(result["comparisons"]["operating_margin"]["peer_statistics"]["n"], 2)
        self.assertEqual(result["comparisons"]["revenue_growth"]["peer_statistics"]["n"], 3)

    def test_rejected_peer_with_extreme_beta_does_not_change_beta(self):
        good = [_qualified_beta_peer(f"P{i}", 1.0 + 0.1 * i) for i in range(3)]
        rejected = {
            "ticker": "EXTREME",
            "beta": 9.0,
            "cost_of_capital_eligible": False,
            "identity_verified": True,
            "selection_basis": "valuation_similarity_only",
            "status": "ok",
            "observations": 60,
            "correlation": 0.7,
            "window": "monthly_5y",
            "source": "Yahoo Finance monthly adjusted close vs SPY",
            "debt_to_equity": 0.1,
        }
        baseline = review_beta_and_cost_of_capital(
            own_beta_detail={"selected_own_beta": 1.2, "reliability": "high"},
            peer_betas=good,
            cost_of_capital_inputs={
                "risk_free_rate": 0.04,
                "equity_risk_premium": 0.05,
                "tax_rate": 0.21,
                "equity_weight": 0.8,
                "debt_weight": 0.2,
                "pre_tax_cost_of_debt": 0.05,
                "target_debt_to_equity": 0.2,
            },
        )
        with_rejected = review_beta_and_cost_of_capital(
            own_beta_detail={"selected_own_beta": 1.2, "reliability": "high"},
            peer_betas=[*good, rejected],
            cost_of_capital_inputs={
                "risk_free_rate": 0.04,
                "equity_risk_premium": 0.05,
                "tax_rate": 0.21,
                "equity_weight": 0.8,
                "debt_weight": 0.2,
                "pre_tax_cost_of_debt": 0.05,
                "target_debt_to_equity": 0.2,
            },
        )
        self.assertEqual(with_rejected["contributors"], ["P0", "P1", "P2"])
        self.assertAlmostEqual(with_rejected["proposed_peer_informed_beta"], baseline["proposed_peer_informed_beta"], places=10)
        self.assertEqual(with_rejected["rejected_peers"][0]["ticker"], "EXTREME")

    def test_forecast_challenge_ignores_rejected_peer(self):
        frozen = {"available": True, "revenue_growth": [0.11, 0.10], "operating_margin": [0.3, 0.3]}
        peers = {f"E{i}": {"ticker": f"E{i}", "revenue_cagr": 0.10, "baskets": ["economic_comparables"]} for i in range(3)}
        rejected = {"ticker": "REJECT", "revenue_cagr": 9.0, "baskets": ["direct_competitors"]}
        baseline = challenge_independent_forecast(frozen, subject_metrics={}, peer_metrics_by_ticker=peers, guidance_implied_growth=0.05)
        with_rejected = challenge_independent_forecast(frozen, subject_metrics={}, peer_metrics_by_ticker={**peers, "REJECT": rejected}, guidance_implied_growth=0.05)
        self.assertEqual(with_rejected["peer_statistics"]["revenue_growth"]["median"], baseline["peer_statistics"]["revenue_growth"]["median"])
        self.assertEqual(with_rejected["peer_statistics"]["revenue_growth"]["contributors"], ["E0", "E1", "E2"])

    def test_duplicate_listing_never_changes_sample_statistics(self):
        a = {
            "ticker": "ASML",
            "cik": "937966",
            "name": "ASML Holding",
            "enterprise_value_verified": True,
            "enterprise_value_m": 1000.0,
            "operating_income_m": 100.0,
            "period_end": "2025-12-31",
            "valuation_currency": "USD",
            "baskets": ["relative_valuation_comparables"],
        }
        b = {**a, "ticker": "ASMLF", "exchange": "OTC"}
        merged = merge_candidates([a, b])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["canonical_issuer_key"], "cik:937966")


class AutonomousAcquisitionCorrectnessTests(unittest.TestCase):
    def test_profile_acquisition_rejects_ticker_collision_and_reuses_verified_library_offline(self):

        class FakeFmp:
            def profile(self, symbol):
                if symbol == "MC":
                    return {
                        "provider": "FMP profile",
                        "symbol": "MC",
                        "company_name": "Moelis & Company",
                        "description": "Moelis & Company operates as an investment banking advisory firm in the United States.",
                        "country": "US",
                        "exchange": "NYSE",
                        "source_url": "https://provider.example/MC",
                        "retrieved_at": "2026-12-26T16:00:00Z",
                    }
                if symbol == "LVMHF":
                    return {
                        "provider": "FMP profile",
                        "symbol": "LVMHF",
                        "company_name": "LVMH Moët Hennessy - Louis Vuitton, Société Européenne",
                        "description": "LVMH is a French luxury goods group spanning fashion, leather goods, watches, jewellery, wines and cosmetics.",
                        "country": "FR",
                        "exchange": "OTC",
                        "source_url": "https://provider.example/LVMHF",
                        "retrieved_at": "2026-12-26T16:00:00Z",
                    }
                return None

            def search_symbol(self, query, **_kwargs):
                if query == "LVMH":
                    return {"results": [{"symbol": "LVMHF", "name": "LVMH Moët Hennessy - Louis Vuitton, Société Européenne", "exchange": "OTC", "exchange_short": "OTC"}]}
                return {"results": []}

        class FakeHttp:
            external_calls = 0
            cache_hits = 0

        with tempfile.TemporaryDirectory() as tmp:
            candidate = {"ticker": "MC", "name": "LVMH Moët Hennessy Louis Vuitton SE", "domicile": "France", "exchange": "Euronext Paris"}
            result = acquire_peer_business_description(candidate, as_of="2026-12-26", http=FakeHttp(), offline=False, cache_dir=tmp, fmp_client=FakeFmp())
            self.assertEqual(result["status"], "acquired")
            self.assertEqual(result["ticker"], "LVMHF")
            self.assertIn("LVMH", result["description"])
            self.assertNotIn("Moelis", result["description"])
            self.assertEqual(result["country"], "FR")
            self.assertFalse(result["cache_reused"])
            reused = acquire_peer_business_description(candidate, as_of="2026-12-26", offline=True, cache_dir=tmp)
            self.assertEqual(reused["status"], "reused_profile_library")
            self.assertTrue(reused["cache_reused"])
            self.assertEqual(reused["description"], result["description"])

    def test_existing_analysis_financial_package_reuse_is_point_in_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "bnp"
            folder.mkdir()
            package = {
                "identity": {"ticker": "BNP.PA", "name": "BNP PARIBAS", "country": "FR"},
                "as_of": "2026-12-25T00:00:00+00:00",
                "financial_package": {
                    "reporting_currency": "EUR",
                    "company_inputs": {
                        "history": [
                            {
                                "period_end": "2025-12-31",
                                "metrics": {"revenue": 51223.0, "operating_income": 16296.0, "net_income": 12858.0, "diluted_shares": 1188.0, "total_debt": 208401.0, "cash_and_equivalents": 204833.0},
                            }
                        ]
                    },
                },
            }
            (folder / "analysis.json").write_text(json.dumps(package))
            compatible = load_existing_analysis_package({"ticker": "BNP.PA", "name": "BNP Paribas"}, as_of="2026-12-26", analyze_cache_root=root)
            self.assertIsNotNone(compatible)
            self.assertEqual(compatible["source"], "existing_analysis_cache_reuse")
            self.assertEqual(compatible["source_as_of"], "2026-12-25")
            earlier_cutoff = load_existing_analysis_package({"ticker": "BNP.PA", "name": "BNP Paribas"}, as_of="2026-12-20", analyze_cache_root=root)
            self.assertIsNone(earlier_cutoff)


if __name__ == "__main__":
    unittest.main()
