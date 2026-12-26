"""WP1 regression tests: historical peer divergence vs forward forecast challenge (Milestone 7.5.4B)."""
# pylint: disable=missing-class-docstring,missing-function-docstring,import-outside-toplevel,line-too-long,too-many-lines,too-many-public-methods,too-many-locals,too-many-statements,unused-variable,invalid-name
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument

from __future__ import annotations

import unittest

from invest.analysis.peer_comparison import challenge_independent_forecast


def _peers(growths: list[float], **extra) -> dict:
    return {f"P{index}": {"ticker": f"P{index}", "revenue_cagr": growth, "baskets": ["economic_comparables"], **extra} for index, growth in enumerate(growths)}


class HistoricalDivergenceVsForwardChallengeTests(unittest.TestCase):
    """Historical divergence is separated from comparable forward contradiction."""

    def test_one_weak_peer_cannot_produce_strong_challenge(self):
        frozen = {"available": True, "revenue_growth": [0.15], "operating_margin": [0.25]}
        result = challenge_independent_forecast(frozen, subject_metrics={}, peer_metrics_by_ticker=_peers([-0.20]))
        self.assertEqual(result["forecast_challenge_classification"], "insufficient_comparable_evidence")
        self.assertFalse(result["material_challenge"])
        self.assertIn("narrow_peer_sample_cannot_establish_strong_challenge", result["challenge_evidence_sufficiency"])

    def test_several_economically_incompatible_peers_are_incompatible(self):
        frozen = {"available": True, "revenue_growth": [0.15], "operating_margin": [0.25]}
        result = challenge_independent_forecast(
            frozen,
            subject_metrics={},
            peer_metrics_by_ticker=_peers([-0.18, -0.15, -0.12]),
            comparability={"comparability_flags": {"period_compatible": False, "annual_vs_ttm_compatible": False}, "incompatibility_reasons": ["annual_vs_ttm_mixed", "incompatible_period"]},
        )
        self.assertEqual(result["forecast_challenge_classification"], "incompatible_comparison")
        self.assertFalse(result["material_challenge"])
        self.assertIn("incompatible_period", result["comparability"]["incompatibility_reasons"])

    def test_historical_peer_decline_with_market_share_gains_is_hypothesis_not_material_challenge(self):
        frozen = {"available": True, "revenue_growth": [0.1546], "operating_margin": [0.25]}
        result = challenge_independent_forecast(frozen, subject_metrics={}, peer_metrics_by_ticker=_peers([-0.18, -0.16, -0.15]))
        self.assertEqual(result["forecast_challenge_classification"], "historical_peer_divergence")
        self.assertFalse(result["material_challenge"])
        self.assertFalse(result["market_share_analysis"]["inferred_from_relative_growth"])
        self.assertEqual(result["market_share_analysis"]["potential_market_share_gain"], "hypothesis_unverified_no_market_denominator")
        self.assertTrue(any("market-share hypothesis" in q for q in result["investigative_questions"]))

    def test_market_share_requires_independent_denominator(self):
        frozen = {"available": True, "revenue_growth": [0.20], "operating_margin": [0.25]}
        unsupported = challenge_independent_forecast(
            frozen,
            subject_metrics={},
            peer_metrics_by_ticker=_peers([-0.10, -0.08, -0.12]),
            competitive_evidence=[{"type": "market_share_change", "direction": "supports_subject_outperformance", "evidence_id": "E1"}],
        )
        self.assertEqual(unsupported["forecast_challenge_classification"], "historical_peer_divergence")
        self.assertFalse(unsupported["market_share_analysis"]["verified_with_denominator"])
        supported = challenge_independent_forecast(
            frozen,
            subject_metrics={},
            peer_metrics_by_ticker=_peers([-0.10, -0.08, -0.12]),
            competitive_evidence=[
                {
                    "type": "market_share_denominator",
                    "direction": "supports_subject_outperformance",
                    "evidence_id": "E2",
                    "market_denominator": "independent industry revenue series + company share disclosure",
                }
            ],
        )
        self.assertEqual(supported["forecast_challenge_classification"], "potential_market_share_change")
        self.assertTrue(supported["market_share_analysis"]["verified_with_denominator"])
        self.assertFalse(supported["material_challenge"])

    def test_comparable_forward_peer_guidance_contradicting_subject_is_material_challenge(self):
        frozen = {"available": True, "revenue_growth": [0.22], "operating_margin": [0.25]}
        result = challenge_independent_forecast(
            frozen,
            subject_metrics={},
            peer_metrics_by_ticker=_peers([0.04, 0.05, 0.03]),
            forward_peer_growth={"P0": 0.04, "P1": 0.05, "P2": 0.06},
        )
        self.assertEqual(result["forecast_challenge_classification"], "forward_peer_challenge")
        self.assertTrue(result["material_challenge"])
        self.assertEqual(result["forward_peer_evidence"]["n"], 3)

    def test_comparable_forward_peer_guidance_corroborating_subject_is_corroboration(self):
        frozen = {"available": True, "revenue_growth": [0.06], "operating_margin": [0.25]}
        result = challenge_independent_forecast(
            frozen,
            subject_metrics={},
            peer_metrics_by_ticker=_peers([0.01, 0.02, 0.015]),
            forward_peer_growth={"P0": 0.055, "P1": 0.06, "P2": 0.065},
        )
        self.assertEqual(result["forecast_challenge_classification"], "forward_peer_corroboration")
        self.assertFalse(result["material_challenge"])

    def test_reliable_historical_outperformance_supports_structural_difference(self):
        frozen = {"available": True, "revenue_growth": [0.15], "operating_margin": [0.25]}
        result = challenge_independent_forecast(
            frozen,
            subject_metrics={},
            peer_metrics_by_ticker=_peers([0.03, 0.04, 0.05, 0.02]),
            subject_growth_history=[
                {"period": "FY2023", "subject_growth": 0.16, "peer_median_growth": 0.04},
                {"period": "FY2024", "subject_growth": 0.14, "peer_median_growth": 0.03},
                {"period": "FY2025", "subject_growth": 0.15, "peer_median_growth": 0.05},
            ],
        )
        self.assertEqual(result["forecast_challenge_classification"], "structural_competitive_difference")
        self.assertFalse(result["material_challenge"])
        self.assertTrue(result["historical_relative_growth"]["persistent_outperformance"])

    def test_narrow_sample_with_extreme_observations_is_insufficient(self):
        frozen = {"available": True, "revenue_growth": [0.30], "operating_margin": [0.25]}
        result = challenge_independent_forecast(frozen, subject_metrics={}, peer_metrics_by_ticker=_peers([-0.80, 0.55]))
        self.assertEqual(result["forecast_challenge_classification"], "insufficient_comparable_evidence")
        self.assertFalse(result["material_challenge"])

    def test_missing_forward_evidence_never_creates_material_challenge(self):
        frozen = {"available": True, "revenue_growth": [0.15], "operating_margin": [0.25]}
        result = challenge_independent_forecast(frozen, subject_metrics={}, peer_metrics_by_ticker=_peers([0.01, 0.02, 0.03, 0.015]))
        self.assertEqual(result["forecast_challenge_classification"], "historical_peer_divergence")
        self.assertFalse(result["material_challenge"])
        self.assertTrue(result["investigative_questions"])
        self.assertIn("comparable forward peer guidance", " ".join(result["required_evidence_to_resolve"]))

    def test_unsupported_causal_explanations_are_rejected(self):
        frozen = {"available": True, "revenue_growth": [0.20], "operating_margin": [0.25]}
        result = challenge_independent_forecast(
            frozen,
            subject_metrics={},
            peer_metrics_by_ticker=_peers([-0.05, -0.04, -0.06]),
            competitive_evidence=[
                {"type": "competitive_advantage", "direction": "supports_subject_outperformance", "mechanism": "superior product"},
                {"type": "market_share_change", "direction": "supports_subject_outperformance", "evidence_id": "E_WS"},
            ],
        )
        self.assertGreaterEqual(result["competitive_evidence"]["rejected_count"], 1)
        self.assertEqual(result["forecast_challenge_classification"], "historical_peer_divergence")
        self.assertFalse(result["material_challenge"])

    def test_adbe_like_disagreement_remains_unresolved(self):
        frozen = {"available": True, "revenue_growth": [0.1126], "operating_margin": [0.30]}
        result = challenge_independent_forecast(
            frozen,
            subject_metrics={},
            peer_metrics_by_ticker=_peers([0.18, 0.19, 0.17, 0.20, 0.16, 0.21, 0.18]),
            guidance_implied_growth=0.0510,
        )
        self.assertEqual(result["forecast_challenge_classification"], "unresolved_disagreement")
        self.assertFalse(result["material_challenge"])

    def test_asml_and_netflix_like_cases_are_historical_divergence(self):
        asml = challenge_independent_forecast(
            {"available": True, "revenue_growth": [0.2651], "operating_margin": [0.30]},
            subject_metrics={},
            peer_metrics_by_ticker=_peers([0.07, 0.08, 0.09, 0.06, 0.10]),
        )
        netflix = challenge_independent_forecast(
            {"available": True, "revenue_growth": [0.1546], "operating_margin": [0.25]},
            subject_metrics={},
            peer_metrics_by_ticker=_peers([-0.20, -0.16, -0.14]),
        )
        self.assertEqual(asml["forecast_challenge_classification"], "historical_peer_divergence")
        self.assertEqual(netflix["forecast_challenge_classification"], "historical_peer_divergence")
        self.assertFalse(asml["material_challenge"])
        self.assertFalse(netflix["material_challenge"])

    def test_dal_like_consistency_is_corroborated(self):
        result = challenge_independent_forecast(
            {"available": True, "revenue_growth": [0.031], "operating_margin": [0.10]},
            subject_metrics={},
            peer_metrics_by_ticker=_peers([0.014, 0.015, 0.013]),
        )
        self.assertEqual(result["forecast_challenge_classification"], "historical_peer_consistency")
        self.assertFalse(result["material_challenge"])

    def test_frozen_forecast_preserved_and_revision_still_requires_evidence(self):
        frozen = {"available": True, "revenue_growth": [0.11], "operating_margin": [0.30]}
        peers = _peers([0.05, 0.05, 0.055])
        baseline = challenge_independent_forecast(frozen, subject_metrics={}, peer_metrics_by_ticker=peers, guidance_implied_growth=0.05)
        self.assertEqual(baseline["frozen_standalone_forecast"], frozen)
        self.assertEqual(baseline["outcome"], "supports_management_guidance")
        self.assertTrue(baseline["material_challenge"])
        no_evidence = challenge_independent_forecast(frozen, subject_metrics={}, peer_metrics_by_ticker=peers, guidance_implied_growth=0.05, allow_revision=True)
        self.assertFalse(no_evidence["revision"]["applied"])
        with_evidence = challenge_independent_forecast(
            frozen, subject_metrics={}, peer_metrics_by_ticker=peers, guidance_implied_growth=0.05, allow_revision=True, revision_basis_evidence_ids=["E_PEER"]
        )
        self.assertTrue(with_evidence["revision"]["applied"])

    def test_all_documented_classifications_are_reachable(self):
        from invest.analysis.peer_comparison import FORECAST_CHALLENGE_CLASSIFICATIONS

        self.assertEqual(
            set(FORECAST_CHALLENGE_CLASSIFICATIONS),
            {
                "historical_peer_divergence",
                "historical_peer_consistency",
                "forward_peer_corroboration",
                "forward_peer_challenge",
                "structural_competitive_difference",
                "potential_market_share_change",
                "unresolved_disagreement",
                "insufficient_comparable_evidence",
                "incompatible_comparison",
            },
        )


if __name__ == "__main__":
    unittest.main()
