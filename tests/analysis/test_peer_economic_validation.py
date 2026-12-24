"""Deterministic offline tests for economic peer similarity validation.

SIC/industry/size are discovery signals only: a peer passes only with an
independent business-mechanism signal (industry_match >= 1.0 or
description_token_overlap >= 0.04). SIC alone fails; all-missing is
insufficient evidence, never an assumed pass.
"""

from __future__ import annotations

import unittest

from invest.analysis.peers import assess_economic_similarity, validate_peer_baskets

_SUBJECT = {"ticker": "SUBJ", "sic": "3571", "industry": "Streaming Media", "sector": "Communication Services"}


def _candidate(similarity):
    return {"ticker": "CAND", "similarity": similarity}


class AssessEconomicSimilarityTests(unittest.TestCase):
    def test_industry_match_passes(self):
        result = assess_economic_similarity(subject=_SUBJECT, candidate=_candidate({"industry_match": 1.0}))
        self.assertEqual(result["verdict"], "pass")
        self.assertIn("industry_match", result["mechanism_signals"])

    def test_sic_exact_alone_fails(self):
        result = assess_economic_similarity(subject=_SUBJECT, candidate=_candidate({"sic_exact": 1.0}))
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["mechanism_signals"], [])

    def test_description_token_overlap_at_floor_passes(self):
        result = assess_economic_similarity(subject=_SUBJECT, candidate=_candidate({"description_token_overlap": 0.04}))
        self.assertEqual(result["verdict"], "pass")
        self.assertIn("description_overlap", result["mechanism_signals"])

    def test_all_missing_similarity_is_insufficient_evidence(self):
        result = assess_economic_similarity(
            subject=_SUBJECT,
            candidate=_candidate({"industry_match": None, "description_token_overlap": None, "sic_exact": None}),
        )
        self.assertEqual(result["verdict"], "insufficient_evidence")

    def test_all_zero_similarity_fails(self):
        result = assess_economic_similarity(
            subject=_SUBJECT,
            candidate=_candidate({"industry_match": 0.0, "description_token_overlap": 0.0, "sic_exact": 0.0}),
        )
        self.assertEqual(result["verdict"], "fail")


class ValidatePeerBasketsTests(unittest.TestCase):
    def _basket(self):
        return {
            "PASSIND": _candidate({"industry_match": 1.0}),
            "PASSTOK": _candidate({"description_token_overlap": 0.10}),
            "SICONLY": _candidate({"sic_exact": 1.0}),
            "ZEROS": _candidate({"industry_match": 0.0, "description_token_overlap": 0.0, "sic_exact": 0.0}),
            "UNKNOWN": _candidate({"industry_match": None, "description_token_overlap": None, "sic_exact": None}),
        }

    def test_counts_and_per_ticker_verdicts(self):
        result = validate_peer_baskets(subject=_SUBJECT, peer_metrics=self._basket())
        self.assertEqual(result["counts"], {"pass": 2, "fail": 2, "insufficient_evidence": 1})
        verdicts = {ticker: row["verdict"] for ticker, row in result["peers"].items()}
        self.assertEqual(
            verdicts,
            {
                "PASSIND": "pass",
                "PASSTOK": "pass",
                "SICONLY": "fail",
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


if __name__ == "__main__":
    unittest.main()
