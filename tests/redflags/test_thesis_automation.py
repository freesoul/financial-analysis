"""7.2E-G2 tests: automatic thesis creation, user-thesis preservation, chronological update."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from invest.redflags.thesis import create_thesis, thesis_history
from invest.redflags.thesis_automation import auto_create_and_assess, generate_thesis, thesis_evidence_from_payload


def _payload(revenue=1000.0, prior_revenue=900.0, margin=0.20, prior_margin=0.21, net_income=120.0):
    return {
        "issuer_id": "ACME",
        "as_of": "2023-12-31",
        "facts": {"revenue": revenue, "net_income": net_income, "operating_cash_flow": net_income + 20, "total_assets": 2000.0},
        "prior_facts": {"revenue": prior_revenue, "net_income": 100.0, "total_assets": 1900.0},
        "metrics": {"operating_margin": margin, "prior_operating_margin": prior_margin, "net_debt_over_ebitda": 1.5},
        "business": {"industry_template_result": {"template": "software", "flagged": False}},
        "research": {"business_model": {"label": "subscription software", "advantages": ["high switching costs"]}},
        "findings": [],
    }


class GenerateTests(unittest.TestCase):
    def test_generate_has_falsifiable_assumptions_and_thresholds(self):
        thesis = generate_thesis(_payload(), [], as_of="2023-12-31")
        self.assertEqual(thesis["origin"], "ai")
        self.assertTrue(thesis["falsifiable_assumptions"])
        self.assertIsNotNone(thesis["critical_thresholds"]["operating_margin_min"])
        self.assertIn("revenue growth yoy", thesis["monitoring_indicators"])
        self.assertTrue(thesis["rationale"])


class AutoCreateTests(unittest.TestCase):
    def test_creates_once_and_preserves_user_thesis(self):
        with TemporaryDirectory() as d:
            store = Path(d) / "thesis.json"
            create_thesis(store, {"issuer_id": "ACME", "origin": "user", "rationale": "I believe in the moat", "as_of": "2023-01-01"})
            out = auto_create_and_assess(store, _payload(), [], as_of="2023-12-31")
            self.assertTrue(out["created"])
            hist = thesis_history(store, "ACME")
            origins = [r["origin"] for r in hist]
            self.assertIn("user", origins)
            self.assertIn("ai", origins)
            # user thesis untouched
            user = next(r for r in hist if r["origin"] == "user")
            self.assertEqual(user["rationale"], "I believe in the moat")
            # second run does not duplicate the AI thesis
            out2 = auto_create_and_assess(store, _payload(), [], as_of="2024-12-31")
            self.assertFalse(out2["created"])
            self.assertEqual(len(thesis_history(store, "ACME")), 2)

    def test_insufficient_evidence_does_not_create(self):
        with TemporaryDirectory() as d:
            store = Path(d) / "thesis.json"
            out = auto_create_and_assess(store, {"issuer_id": "X", "facts": {}}, [], as_of="2023-12-31")
            self.assertFalse(out["created"])
            self.assertIsNone(out["assessment"])


class ChronologicalTests(unittest.TestCase):
    def test_two_cutoff_thesis_update_detects_deterioration(self):
        with TemporaryDirectory() as d:
            store = Path(d) / "thesis.json"
            first = auto_create_and_assess(store, _payload(margin=0.22, prior_margin=0.23), [], as_of="2022-12-31")
            self.assertTrue(first["created"])
            self.assertIsNotNone(first["assessment"])
            # A later cutoff with deteriorating margins and slower growth.
            later = dict(_payload(revenue=1030.0, prior_revenue=1000.0, margin=0.12, prior_margin=0.20))
            later["as_of"] = "2024-12-31"
            second = auto_create_and_assess(store, later, [], as_of="2024-12-31", previous_evidence=first["evidence"])
            self.assertFalse(second["created"])
            self.assertEqual(second["original_as_of"], "2022-12-31")
            self.assertIn(second["assessment"]["evolution"], ("under_pressure", "partially_invalidated", "invalidated"))
            # history immutable: original rationale preserved
            hist = thesis_history(store, "ACME")
            self.assertEqual(hist[0]["as_of"], "2022-12-31")

    def test_price_move_alone_is_distinguished_from_deterioration(self):
        previous = {"fundamental_snapshot": {"revenue_growth_yoy": 0.10, "operating_margin": 0.20}}
        p = _payload(revenue=990.0, prior_revenue=900.0, margin=0.20, prior_margin=0.20)
        p["findings"] = []
        evidence = thesis_evidence_from_payload(p, previous=previous)
        self.assertEqual(evidence["fundamentals_change"], 0)  # intact fundamentals
        self.assertIsNone(evidence["price_change"])

    def test_structural_decline_falsifies_growth_thesis(self):
        p = _payload()
        p["business"]["decline_signals"] = [{"name": "proprietary architecture replaced by open standard", "structural": True}]
        evidence = thesis_evidence_from_payload(p)
        self.assertTrue(any("structural_decline" in a for a in evidence["falsified_assumptions"]))


if __name__ == "__main__":
    unittest.main()


class PriceVsFundamentalsTests(unittest.TestCase):
    def test_price_down_fundamentals_intact(self):
        from invest.redflags.thesis import assess_thesis

        original = {"origin": "ai", "as_of": "2022-12-31", "rationale": "x"}
        evidence = {"price_change": -0.30, "fundamentals_change": 0, "implied_value_change": 0.02}
        self.assertEqual(assess_thesis(original, evidence)["price_vs_fundamentals"], "price_down_fundamentals_intact")

    def test_price_down_thesis_deteriorated(self):
        from invest.redflags.thesis import assess_thesis

        original = {"origin": "ai", "as_of": "2022-12-31", "rationale": "x"}
        evidence = {"price_change": -0.30, "fundamentals_change": -1}
        self.assertEqual(assess_thesis(original, evidence)["price_vs_fundamentals"], "price_down_thesis_deteriorated")

    def test_price_up_overheated(self):
        from invest.redflags.thesis import assess_thesis

        original = {"origin": "ai", "as_of": "2022-12-31", "rationale": "x"}
        evidence = {"price_change": 0.60, "fundamentals_change": 1, "implied_value_change": 0.10}
        self.assertEqual(assess_thesis(original, evidence)["price_vs_fundamentals"], "price_up_overheated")


class MonitoringBaselineTests(unittest.TestCase):
    def test_repeat_calls_compare_against_previous_snapshot(self):
        with TemporaryDirectory() as d:
            store = Path(d) / "thesis.json"
            auto_create_and_assess(store, _payload(revenue=1000, prior_revenue=900, margin=0.22, prior_margin=0.22), [], as_of="2023-12-31")
            # second run at a later cutoff with deteriorating fundamentals; previous snapshot is
            # read from the store, so the change-since-prior is computed rather than None.
            later = _payload(revenue=1010, prior_revenue=1000, margin=0.10, prior_margin=0.20)
            out = auto_create_and_assess(store, later, [], as_of="2024-12-31")
            breed = out["evidence"]["fundamental_snapshot"]
            self.assertIsNotNone(breed.get("margin_change_since_prior_cutoff"))
            self.assertLess(breed["margin_change_since_prior_cutoff"], 0)

    def test_supplied_findings_invalidate_thesis(self):
        from invest.redflags.models import ClaimCategory, Confidence, EligibilityEffect, Finding, Lifecycle, Materiality, Severity, Status

        finding = Finding(
            finding_id="RF-1",
            issuer_id="ACME",
            rule_id="ACC_RESTATEMENT",
            rule_version="1",
            category="accounting_and_financial_quality",
            subcategory="s",
            segment=None,
            detection="deterministic_rule",
            status=Status.SERIOUS,
            severity=Severity.HIGH,
            confidence=Confidence.MEDIUM,
            materiality=Materiality.HIGH,
            claim_category=ClaimCategory.CONFIRMED_FACT,
            lifecycle=Lifecycle.NEW,
            statement="restatement",
            valuation_impact=EligibilityEffect.NONE,
        )
        with TemporaryDirectory() as d:
            store = Path(d) / "thesis.json"
            auto_create_and_assess(store, _payload(), [], as_of="2023-12-31")
            out = auto_create_and_assess(store, _payload(), [finding], as_of="2024-12-31")
            self.assertIn(out["assessment"]["evolution"], ("partially_invalidated", "invalidated"))


class FirstBaselineTests(unittest.TestCase):
    def test_first_thesis_without_prior_is_insufficient_not_invalidated(self):
        with TemporaryDirectory() as d:
            store = Path(d) / "thesis.json"
            out = auto_create_and_assess(store, _payload(), [], as_of="2023-12-31")
            self.assertTrue(out["created"])
            self.assertTrue(out["assessment"]) if out["assessment"] else self.fail("assessment missing")
            self.assertEqual(out["assessment"]["evolution"], "insufficient_evidence")
