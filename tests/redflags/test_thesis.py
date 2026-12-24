"""7.2E-G investment thesis monitoring tests: persistence, origin, evolution, price vs fundamentals."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import tempfile
import unittest
from pathlib import Path

from invest.redflags.thesis import assess_thesis, create_thesis, latest_thesis, thesis_history


def _thesis(**kw):
    base = {
        "issuer_id": "ACME",
        "origin": "user",
        "rationale": "Durable moat + pricing power",
        "as_of": "2024-01-01",
        "invalidation_conditions": ["market share falls below 20%"],
        "falsifiable_assumptions": ["gross margin stays >60%"],
    }
    base.update(kw)
    return base


class ThesisStoreTests(unittest.TestCase):
    def test_origin_preserved_and_history_append_only(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "thesis.json"
            create_thesis(p, _thesis(origin="user"))
            create_thesis(p, _thesis(origin="ai", as_of="2024-03-01", rationale="AI: margin + moat"))
            hist = thesis_history(p, "ACME")
            self.assertEqual([r["origin"] for r in hist], ["user", "ai"])
            # latest user thesis preserved; not overwritten by AI
            self.assertIn("moat", latest_thesis(p, "ACME", origin="user")["rationale"])
            self.assertIn("AI", latest_thesis(p, "ACME", origin="ai")["rationale"])

    def test_requires_origin(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(ValueError):
            create_thesis(Path(d) / "t.json", {**_thesis(), "origin": "robot"})


class EvolutionTests(unittest.TestCase):
    def _orig(self):
        return {"origin": "user", "rationale": "x"}

    def test_invalidated(self):
        a = assess_thesis(self._orig(), {"invalidated_conditions_met": ["share<20%"], "critical_threshold_breaches": ["margin<50%", "revenue down"], "fundamentals_change": -1})
        self.assertEqual(a["evolution"], "invalidated")

    def test_strengthened(self):
        a = assess_thesis(self._orig(), {"confirmed_assumptions": ["margin>60%"], "fundamentals_change": 1})
        self.assertEqual(a["evolution"], "strengthened")

    def test_under_pressure(self):
        a = assess_thesis(self._orig(), {"fundamentals_change": -1})
        self.assertEqual(a["evolution"], "under_pressure")

    def test_insufficient_evidence(self):
        a = assess_thesis(self._orig(), {})
        self.assertEqual(a["evolution"], "insufficient_evidence")

    def test_price_down_fundamentals_intact_vs_deteriorated(self):
        intact = assess_thesis(self._orig(), {"price_change": -0.2, "fundamentals_change": 0})
        det = assess_thesis(self._orig(), {"price_change": -0.2, "fundamentals_change": -1})
        self.assertEqual(intact["price_vs_fundamentals"], "price_down_fundamentals_intact")
        self.assertEqual(det["price_vs_fundamentals"], "price_down_thesis_deteriorated")

    def test_price_up_overheated_vs_improved(self):
        over = assess_thesis(self._orig(), {"price_change": 0.5, "implied_value_change": 0.1, "fundamentals_change": 1})
        improved = assess_thesis(self._orig(), {"price_change": 0.15, "implied_value_change": 0.15, "fundamentals_change": 1})
        self.assertEqual(over["price_vs_fundamentals"], "price_up_overheated")
        self.assertEqual(improved["price_vs_fundamentals"], "improved_fundamentals_justify_higher_value")

    def test_discount_rate_driven(self):
        a = assess_thesis(self._orig(), {"price_change": 0.2, "implied_value_change": 0.2, "discount_rate_change": -0.01})
        self.assertEqual(a["price_vs_fundamentals"], "discount_rate_driven")


if __name__ == "__main__":
    unittest.main()
