"""Tests for the compact company-role prompt context (Milestone 7.3.5 B2/B3)."""

from __future__ import annotations

import json
import unittest

from invest.company.prompt_context import (
    build_role_tail,
    build_shared_context,
    compact_conditions,
    compact_facts,
    dedupe_evidence,
    resolve_evidence_refs,
)


def _ev(i: int, text: str, *, doc: str = "10-K filed 2026-01-23 accession 0001 chars 100-900 matched ['x']", kind: str = "filing_excerpt", url: str = "https://example.test/doc") -> dict:
    return {
        "evidence_id": f"RES_SEC_TEST_10K_2026-01-23_{i}_abcdef",
        "kind": kind,
        "text": text,
        "locator": doc,
        "source_url": url,
    }


class CompactFactsTests(unittest.TestCase):
    def test_history_is_columnar_and_scalars_preserved(self):
        facts = {
            "revenue": 100.0,
            "operating_margin": 0.3,
            "prior_revenue": 90.0,
            "_metric_periods": {"revenue": "ttm"},
            "_evidence_ids": {"revenue": "FACT"},
            "benchmark_history": [
                {"period_end": "2023-12-31", "metrics": {"revenue": 80.0, "operating_income": 20.0}},
                {"period_end": "2024-12-31", "metrics": {"revenue": 100.0, "operating_income": 30.0}},
            ],
        }
        compact = compact_facts(facts)
        self.assertEqual(compact["current"]["revenue"], 100.0)
        self.assertNotIn("_evidence_ids", compact["current"])
        self.assertEqual(compact["periods"], {"revenue": "ttm"})
        self.assertEqual(compact["history"]["columns"], ["period_end", "revenue", "operating_income"])
        self.assertEqual(compact["history"]["rows"], [["2023-12-31", 80.0, 20.0], ["2024-12-31", 100.0, 30.0]])
        self.assertLess(len(json.dumps(compact)), len(json.dumps(facts)))

    def test_missing_facts_remain_null(self):
        compact = compact_facts({"revenue": None, "capex": 0.0})
        self.assertIsNone(compact["current"]["revenue"])  # missing != zero
        self.assertEqual(compact["current"]["capex"], 0.0)


class CompactConditionsTests(unittest.TestCase):
    def test_verbose_metadata_is_dropped_but_numbers_kept(self):
        conditions = {
            "as_of": "2026-01-01T00:00:00Z",
            "condition_ids": {"us.inflation.headline_cpi_yoy": 3.1},
            "risk_bands": {"recession_risk_6m": "moderate"},
            "macro_summary": {
                "region": "United States",
                "inflation": {
                    "headline_cpi_yoy": {
                        "series_id": "CPIAUCSL",
                        "title": "Very long human readable title that is repeated for every indicator",
                        "unit": "% yoy",
                        "status": "available",
                        "value": 3.1,
                        "date": "2026-11-01",
                        "percentile": 70,
                        "percentile_note": "long explanation",
                        "last_three": [3.0, 3.05, 3.1],
                    }
                },
            },
            "market_risk": {
                "region": "us",
                "basket_equal_weight_6m_usd_proxy_return": 0.02,
                "sources": [{"url": "https://example.test/long-source-metadata"}],
                "proxies": {"SPY.US": {"status": "available", "returns_usd_proxy": {"6m": 0.02}, "history_sufficient_for_3y_percentile": True}},
            },
            "sector": {"sector": "Information Technology", "operating_cycle_view": {"note": "x"}, "uncertainty_legacy": {"big": "x"}},
        }
        compact = compact_conditions(conditions)
        indicator = compact["macro_summary"]["inflation"]["headline_cpi_yoy"]
        self.assertEqual(indicator["value"], 3.1)
        self.assertEqual(indicator["percentile"], 70)
        self.assertNotIn("series_id", indicator)
        self.assertNotIn("title", indicator)
        self.assertNotIn("percentile_note", indicator)
        self.assertNotIn("sources", compact["market_risk"])
        self.assertIn("basket_equal_weight_6m_usd_proxy_return", compact["market_risk"])
        self.assertNotIn("uncertainty_legacy", compact["sector"])
        self.assertLess(len(json.dumps(compact)), len(json.dumps(conditions)))


class SharedContextTests(unittest.TestCase):
    def _inputs(self):
        company = {"company_id": "tst", "name": "Testco", "region": "US", "sector_id": "Technology", "guidance": [], "segments": [], "_peer_candidate_context": []}
        evidence = [
            _ev(1, "Revenue grew 12% to $5.0B. Operating margin expanded. Guidance for FY2027 raised."),
            _ev(2, "Litigation risk: a regulator opened an investigation into billing practices."),
            _ev(3, "We design and sell subscription software to enterprise customers."),
            _ev(4, "Same text duplicate for dedupe testing."),
            _ev(5, "Same text duplicate for dedupe testing."),
            _ev(
                6,
                "Backup manufacturing capacity was added in Asia.",
                doc="10-Q filed 2026-10-20 accession 0002 chars 10-99 matched ['x']",
                url="https://example.test/doc2",
            ),
        ]
        facts = {
            "revenue": 5000.0,
            "operating_income": 1500.0,
            "operating_margin": 0.3,
            "_metric_periods": {"revenue": "ttm"},
            "benchmark_history": [{"period_end": "2025-12-31", "metrics": {"revenue": 4200.0}}],
        }
        metrics = {"net_margin": 0.25}
        conditions = {"risk_bands": {"recession_risk_6m": "moderate"}, "condition_ids": {"us.inflation.headline_cpi_yoy": 3.1}}
        return company, evidence, facts, metrics, conditions

    def test_structure_refs_sources_and_dedupe(self):
        company, evidence, facts, metrics, conditions = self._inputs()
        shared = build_shared_context(company, evidence, facts, metrics, conditions, budget_chars=12000)
        ctx = shared["context"]
        self.assertEqual(ctx["facts"]["current"]["revenue"], 5000.0)
        self.assertEqual(ctx["metrics"], {"net_margin": 0.25})
        self.assertIn("risk_bands", ctx["conditions"])
        # Duplicate excerpt removed.
        self.assertEqual(len(shared["remaining"]) + len(ctx["evidence"]), 5)
        # Two documents -> deduplicated source table (not repeated per item).
        self.assertEqual(set(ctx["sources"]), {"d1", "d2"})
        self.assertEqual(ctx["sources"]["d1"]["url"], "https://example.test/doc")
        self.assertEqual(ctx["sources"]["d2"]["title"], "10-Q filed 2026-10-20 accession 0002")
        # Long canonical ids are not in the prompt; refs are short and mapped server-side.
        serialized = shared["json"]
        self.assertNotIn("RES_SEC_TEST_10K_2026-01-23_1_abcdef", serialized)
        self.assertIn('"ref":"E1"', serialized)
        self.assertIn('"source":"d1"', serialized)
        self.assertEqual(shared["ref_to_id"]["E1"], "RES_SEC_TEST_10K_2026-01-23_1_abcdef")
        # Deterministic and bounded.
        again = build_shared_context(company, evidence, facts, metrics, conditions, budget_chars=12000)
        self.assertEqual(again["json"], shared["json"])
        self.assertLessEqual(len(shared["json"]), 12000)

    def test_role_tail_picks_relevant_remaining_evidence(self):
        remaining = [
            _ev(1, "We design and sell subscription software to enterprise customers."),
            _ev(2, "Litigation risk: a regulator opened an investigation into billing practices."),
        ]
        tail_json, tail_map, next_index = build_role_tail("red_flags", remaining, start_index=3, budget_chars=5000)
        self.assertIsNotNone(tail_json)
        items = json.loads(tail_json)["role_evidence"]
        # Red-flag relevance ranks the litigation excerpt first; refs continue from the shared prefix.
        self.assertEqual(items[0]["ref"], "E3")
        self.assertIn("Litigation risk", items[0]["text"])
        self.assertEqual(tail_map["E3"], "RES_SEC_TEST_10K_2026-01-23_2_abcdef")
        self.assertEqual(next_index, 3 + len(items))
        # A different role ranks its own relevant excerpt first.
        business_tail, _mapping, _next = build_role_tail("business_model", remaining, start_index=3, budget_chars=5000)
        self.assertIn("subscription software", json.loads(business_tail)["role_evidence"][0]["text"])

    def test_role_tail_returns_none_when_no_remaining(self):
        tail, mapping, next_index = build_role_tail("business_model", [], start_index=5)
        self.assertIsNone(tail)
        self.assertEqual(mapping, {})
        self.assertEqual(next_index, 5)


class ResolveRefsTests(unittest.TestCase):
    def test_nested_evidence_ids_are_mapped_and_other_fields_untouched(self):
        payload = {
            "role": "business_model",
            "claims": [
                {"statement": "Revenue grew", "evidence_ids": ["E1", "E2"]},
                {"statement": "Cites canonical already", "evidence_ids": ["RES_SEC_X", "E1"]},
            ],
            "driver_hypotheses": [{"driver": "pricing", "evidence_ids": ["E2"]}],
            "note": "E1 stays in prose, only evidence_ids fields are resolved",
        }
        resolved = resolve_evidence_refs(payload, {"E1": "RES_1", "E2": "RES_2"})
        self.assertEqual(resolved["claims"][0]["evidence_ids"], ["RES_1", "RES_2"])
        self.assertEqual(resolved["claims"][1]["evidence_ids"], ["RES_SEC_X", "RES_1"])
        self.assertEqual(resolved["driver_hypotheses"][0]["evidence_ids"], ["RES_2"])
        self.assertEqual(resolved["note"], "E1 stays in prose, only evidence_ids fields are resolved")


class DedupeTests(unittest.TestCase):
    def test_exact_duplicates_removed_preserving_order(self):
        ev = [_ev(1, "alpha"), _ev(2, "beta"), _ev(3, "alpha")]
        unique = dedupe_evidence(ev)
        self.assertEqual([e["text"] for e in unique], ["alpha", "beta"])


if __name__ == "__main__":
    unittest.main()
