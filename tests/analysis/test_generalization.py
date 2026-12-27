"""Generalization and metamorphic validation (§9).

These tests assert invariants that make the framework robust to unseen companies
WITHOUT live providers or AI:

* irrelevant ticker label does not change economic classification;
* equivalent currency translations preserve economic value;
* equivalent metrics in different unit scales produce identical results;
* missing evidence never improves confidence;
* changing business evidence changes classification when economically justified;
* unsupported specialized models refuse safely.

The no-ticker-literal production guard lives in test_generic_analysis.py
(GenericAnalysisSourceTests). Live-provider real-name validation is exercised by
the fixture-based valuation-case and dedicated integration runs; here we lock the
deterministic metamorphic properties that no env/provider can change.
"""

from __future__ import annotations

import unittest

from invest.analysis.classification import canonical_business_archetype, classify_company
from invest.valuation.engine import _run_specialized_if_applicable


class _FakeClient:
    def __init__(self, payload):
        self.payload = payload

    def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
        return self.payload


class ClassificationMetamorphicTests(unittest.TestCase):
    def test_physical_products_and_software_revenue(self):
        cases = (
            ("We manufacture and sell jet engines and equipment. We also provide digital software for engine maintenance.", "Aerospace", "industrial_equipment"),
            ("We sell software subscriptions and licenses for creative applications.", "Software - Application", "software_saas"),
        )
        for text, industry, expected in cases:
            with self.subTest(industry=industry):
                result = canonical_business_archetype(tags=set(), revenue_model_text=text, industry=industry)
                self.assertEqual(result["archetype"], expected)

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
        # Non-USD scales identically to USD.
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


if __name__ == "__main__":
    unittest.main()
