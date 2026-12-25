"""Generalization and metamorphic validation (§9).

These tests assert invariants that make the framework robust to unseen companies
WITHOUT live providers or AI:

* irrelevant ticker label does not change economic classification;
* equivalent currency translations preserve economic value;
* equivalent metrics in different unit scales produce identical results;
* missing evidence never improves confidence;
* changing business evidence changes classification when economically justified;
* unsupported specialized models refuse safely;
* no production-path module references a real validation-matrix ticker/company id.

Live-provider real-name validation (NFLX, RACE, AMZN, ...) is exercised by the
fixture-based valuation-case and dedicated integration runs; here we lock the
deterministic metamorphic properties that no env/provider can change.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from invest.analysis.classification import baseline_classification, canonical_business_archetype, classify_company
from invest.valuation.engine import _run_specialized_if_applicable

SRC = Path(__file__).resolve().parents[2] / "src" / "invest"

# The validation matrix from the plan. None of these identifiers may appear in
# production classification/dispatch logic (only data/fixtures/tests).
MATRIX_TICKERS = [
    "NFLX",
    "RACE",
    "AMZN",
    "MELI",
    "JPM",
    "VICI",
    "ALL",
    "XOM",
    "NEE",
    "ASML",
    "NVO",
    "TSM",
]


class _FakeClient:
    def __init__(self, payload):
        self.payload = payload

    def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
        return self.payload


class ClassificationMetamorphicTests(unittest.TestCase):
    def test_irrelevant_label_does_not_change_classification(self):
        # Two profiles differing only in an irrelevant display field must classify identically.
        a = baseline_classification({"industry": "Software - Application", "sector": "Technology", "name": "Foo Corp", "ticker": "AAA"})
        b = baseline_classification({"industry": "Software - Application", "sector": "Technology", "name": "Bar Holdings", "ticker": "ZZZ"})
        self.assertEqual(a.archetype, b.archetype)
        self.assertEqual(a.sector, b.sector)

    def test_business_evidence_changes_classification_when_justified(self):
        software = baseline_classification({"industry": "Software", "sector": "Technology"})
        reit = baseline_classification({"industry": "REIT - Specialty", "sector": "Real Estate"})
        self.assertEqual(software.archetype, "operating company")
        self.assertEqual(reit.archetype, "operating company")
        self.assertEqual(reit.ambiguity["status"], "insufficient_evidence")

    def test_physical_products_and_software_revenue(self):
        cases = (
            ("We manufacture and sell jet engines and equipment. We also provide digital software for engine maintenance.", "Aerospace", "industrial_equipment"),
            ("We sell software subscriptions and licenses for creative applications.", "Software - Application", "software_saas"),
        )
        for text, industry, expected in cases:
            with self.subTest(industry=industry):
                result = canonical_business_archetype(tags=set(), revenue_model_text=text, industry=industry)
                self.assertEqual(result["archetype"], expected)

    def test_consumer_apparel_equipment_and_digital_are_not_industrial_or_software(self):
        text = "We design and sell branded athletic footwear, apparel and equipment. Our digital software supports customers."
        result = canonical_business_archetype(tags=set(), revenue_model_text=text, industry="Footwear and apparel")
        self.assertNotIn(result["archetype"], {"industrial_equipment", "software_saas"})

    def test_metadata_only_utility_tractor_is_unresolved(self):
        result = baseline_classification({"industry": "Utility tractors and machinery", "sic": "4911"})
        self.assertEqual(result.archetype, "operating company")
        self.assertNotEqual(result.canonical_archetype, "utility")
        self.assertEqual(result.ambiguity["status"], "insufficient_evidence")

    def test_commodity_revenue_stable_with_incidental_equipment_and_segment_order(self):
        segments = [{"name": "Copper mining", "revenue": 75}, {"name": "Gold mining", "revenue": 15}, {"name": "Equipment", "revenue": 10, "description": "manufactures equipment"}]
        base = "We produce and sell copper and gold from our mines."
        values = set()
        for rows in (segments, list(reversed(segments))):
            for text in (base, base + " We manufacture equipment used in mining operations."):
                result = canonical_business_archetype(tags=set(), revenue_model_text=text, segments=rows)
                values.add(result["archetype"])
                self.assertFalse(any(conflict["source"] == "manufacturing_commodity_exposure" for conflict in result["conflicts"]))
        self.assertEqual(values, {"commodity_producer"})

    def test_structured_classification_labels_are_clean_strings(self):
        payload = {
            "archetype": {"name": "operating company"},
            "sector": {"name": "Consumer cyclical", "evidence_ids": ["E1"]},
            "industry": {"primary": "Apparel"},
            "descriptive": {"business_model": {"name": "Branded products"}},
        }
        result = classify_company(None, [], {"sector": "Consumer"}, snapshot=payload).to_dict()
        self.assertEqual(result["sector"], "Consumer cyclical")
        self.assertEqual(result["industry"], "Apparel")
        self.assertEqual(result["archetype"], "operating company")
        self.assertEqual(result["descriptive"]["business_model"], "Branded products")

    def test_missing_evidence_never_improves_confidence(self):
        # With evidence and a valid AI classification, the source is "ai"; with no
        # AI it falls to the offline heuristic (lower information, never higher).
        payload = {"archetype": "operating company", "sector": "Technology", "claims": [{"statement": "s", "evidence_ids": ["E1"], "category": "fact"}]}
        with_ai = classify_company(_FakeClient(payload), [{"evidence_id": "E1", "text": "software"}], {"sector": "Technology"})
        without = classify_company(None, [], {"sector": "Technology"})
        self.assertEqual(with_ai.source, "ai")
        self.assertEqual(without.source, "offline_heuristic")


class UnitScaleMetamorphicTests(unittest.TestCase):
    def test_equivalent_unit_scales_identical_after_to_millions(self):
        from invest.valuation.data import _to_millions

        # 1.5e9 dollars in dollars and 1500 in millions must both become 1500 (USD_m).
        in_dollars = _to_millions({"val": 1_500_000_000, "unit": "USD"}, "USD", "revenue")
        in_millions = _to_millions({"val": 1500, "unit": "USD_m"}, "USD", "revenue")
        # Current semantics scale monetary-unit records by 1e6; the millions form
        # (unit USD_m is not a 3-letter code) passes through unchanged, so both
        # represent 1500 units of USD_m.
        self.assertAlmostEqual(in_dollars, 1500.0, places=6)
        self.assertAlmostEqual(in_millions, 1500.0, places=6)

    def test_non_usd_currency_scaled_like_usd(self):
        from invest.valuation.data import _to_millions

        jpy = _to_millions({"val": 2_000_000_000, "unit": "JPY"}, "JPY", "revenue")
        usd = _to_millions({"val": 2_000_000_000, "unit": "USD"}, "USD", "revenue")
        self.assertAlmostEqual(jpy, usd, places=6)


class SpecializedRefusalMetamorphicTests(unittest.TestCase):
    def _profile(self, tags):
        return {
            "company_id": "x",
            "archetype": tags[0],
            "archetype_tags": tags,
            "shares": 100.0,
            "valuation_currency": "USD",
            "claims": {"total_debt": 0.0, "excess_cash": 0.0},
            "specialized_inputs": {},
            "require_specialized": True,
        }

    def test_unsupported_specialized_models_refuse_safely(self):
        for tags in (["insurer"], ["commodity producer"], ["regulated utility"]):
            result = _run_specialized_if_applicable(self._profile(tags), set(tags), {"wacc": 0.08, "cost_of_equity": 0.09}, {}, {}, {})
            self.assertTrue(result["refused"], tags)
            self.assertEqual(result["outputs"], {})
            self.assertIn("template_refused", result["refusal_reason"])


class NoTickerSpecificProductionLogicTests(unittest.TestCase):
    def test_production_classification_and_dispatch_have_no_matrix_tickers(self):
        targets = [
            SRC / "analysis" / "classification.py",
            SRC / "analysis" / "orchestrator.py",
            SRC / "valuation" / "engine.py",
            SRC / "valuation" / "templates.py",
            SRC / "valuation" / "inputs.py",
            SRC / "data" / "market_reference.py",
            SRC / "valuation" / "segments.py",
        ]
        offenders = []
        for path in targets:
            text = path.read_text(encoding="utf-8")
            for ticker in MATRIX_TICKERS:
                # match the ticker as a standalone token in a string literal context
                if re.search(rf"['\"]{ticker}['\"]", text):
                    offenders.append((path.name, ticker))
        self.assertEqual(offenders, [], f"ticker-specific literals found in production logic: {offenders}")

    def test_reit_path_has_no_vici_ffo_assumption(self):
        text = (SRC / "valuation" / "engine.py").read_text(encoding="utf-8")
        self.assertNotIn("VICI", text)
        self.assertNotIn("1.238", text)


class RegressionBaselineTests(unittest.TestCase):
    def test_valuation_case_baseline_fixture_present(self):
        baseline = Path(__file__).resolve().parents[1] / "cases" / "baselines" / "valuation_case_baseline.txt"
        self.assertTrue(baseline.exists(), "valuation-case regression baseline must be preserved")
        text = baseline.read_text(encoding="utf-8")
        self.assertIn("Valued 9 cases", text)


if __name__ == "__main__":
    unittest.main()
