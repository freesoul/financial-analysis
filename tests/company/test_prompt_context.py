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


class DedupeEvidenceTests(unittest.TestCase):
    def test_whitespace_and_case_variants_collapse(self):
        rows = [
            {"evidence_id": "A", "text": "Revenue grew 12% to $5.0B in the year."},
            {"evidence_id": "B", "text": "  REVENUE   grew 12% to $5.0B in the year.  "},
            {"evidence_id": "C", "text": "Litigation risk remains in billing practices."},
        ]
        unique = dedupe_evidence(rows)
        self.assertEqual([row["evidence_id"] for row in unique], ["A", "C"])

    def test_near_identical_and_distinct_figure_are_preserved(self):
        # No fuzzy collapse: one-word edits and distinct figures are unique evidence.
        words = " ".join(f"segment{i}detail" for i in range(120))
        base = f"The company reported subscription revenue growth of 12% across customers {words} overall."
        near = base.replace("overall", "aggregate")
        distinct_figure = base.replace("12%", "34%")
        rows = [
            {"evidence_id": "A", "text": base},
            {"evidence_id": "B", "text": near},
            {"evidence_id": "C", "text": distinct_figure},
            {"evidence_id": "D", "text": "Backup manufacturing capacity was added in Asia this year."},
        ]
        self.assertEqual([row["evidence_id"] for row in dedupe_evidence(rows)], ["A", "B", "C", "D"])

    def test_contained_quote_is_preserved(self):
        quote = "Guidance for the next fiscal year was raised by management."
        rows = [
            {"evidence_id": "SHORT", "text": quote},
            {"evidence_id": "LONG", "text": f"Operating results improved. {quote} Backlog also increased."},
        ]
        self.assertEqual([row["evidence_id"] for row in dedupe_evidence(rows)], ["SHORT", "LONG"])

    def test_exact_duplicate_across_independent_provenance_is_preserved(self):
        text = "Revenue grew 12% to $5.0B in the year."
        rows = [
            {"evidence_id": "A", "text": text, "company_id": "acme", "kind": "filing_excerpt", "source_url": "https://a.test/10k", "locator": "10-K chars 1-9"},
            {"evidence_id": "B", "text": text, "company_id": "acme", "kind": "filing_excerpt", "source_url": "https://b.test/press", "locator": "release chars 1-9"},
            {"evidence_id": "C", "text": text, "company_id": "acme", "kind": "earnings_release_excerpt", "source_url": "https://a.test/10k", "locator": "10-K chars 1-9"},
            {"evidence_id": "D", "text": text, "company_id": "acme", "kind": "filing_excerpt", "source_url": "https://a.test/10k", "locator": "10-K chars 1-9", "metadata": {"status": "superseded"}},
            {"evidence_id": "E", "text": "  REVENUE grew 12% to $5.0B in the year. ", "company_id": "acme", "kind": "filing_excerpt", "source_url": "https://a.test/10k", "locator": "10-K chars 1-9"},
            {"evidence_id": "F", "text": text, "company_id": "other", "kind": "filing_excerpt", "source_url": "https://a.test/10k", "locator": "10-K chars 1-9"},
        ]
        # Only E collapses (exact normalized duplicate within identical provenance as A).
        self.assertEqual([row["evidence_id"] for row in dedupe_evidence(rows)], ["A", "B", "C", "D", "F"])

    def test_empty_text_records_are_preserved(self):
        rows = [
            {"evidence_id": "A", "text": ""},
            {"evidence_id": "B", "text": ""},
            {"evidence_id": "C", "text": "Some distinct evidence text here."},
        ]
        self.assertEqual([row["evidence_id"] for row in dedupe_evidence(rows)], ["A", "B", "C"])


if __name__ == "__main__":
    unittest.main()


class CompactRoleIntegrationTests(unittest.TestCase):
    """End-to-end through _run_ai_roles with a real OpenAIClient + stub transport (no network)."""

    def test_role_responses_citing_refs_validate_and_are_resolved_to_canonical_ids(self):
        import json as _json

        from invest.company.ai import OpenAIClient
        from invest.company.analysis import _run_ai_roles
        from invest.data.http import CachedHttpClient
        from invest.data.policies import ProviderPolicy

        class _Transport:
            def request(self, method, url, headers, body, timeout):
                payload = {
                    "role": "business_model",
                    "company_id": "tst",
                    "claims": [{"statement": "Revenue grew 12% to $5.0B", "evidence_ids": ["E1"], "category": "fact"}],
                    "key_findings": ["Revenue grew 12%"],
                    "unknowns": [],
                    "driver_hypotheses": [],
                }
                body = {"choices": [{"message": {"content": _json.dumps(payload)}}], "usage": {"prompt_tokens": 100, "completion_tokens": 50}}
                return 200, "application/json", _json.dumps(body).encode(), {}

        http = CachedHttpClient(transport=_Transport(), policies={"openai": ProviderPolicy(provider="openai", display_name="OpenAI")}, min_interval_seconds=0)
        client = OpenAIClient(api_key="test", provider="openai", model="gpt-6.1-terra", http=http, budget_eur=5.0)
        company = {"company_id": "tst", "name": "Testco", "region": "US", "sector_id": "Technology", "guidance": [], "segments": [], "_peer_candidate_context": []}
        evidence = [
            {"evidence_id": "EV1", "kind": "filing_excerpt", "text": "Revenue grew 12% to $5.0B.", "locator": "10-K filed 2026-01-01 accession 0001 chars 1-50", "source_url": "https://example.test/f"}
        ]
        outputs, status = _run_ai_roles(client, company, evidence, {"revenue": 5000.0}, {"net_margin": 0.25}, {}, {})
        self.assertEqual(status["errors"], [])
        self.assertTrue(outputs)
        for role, payload in outputs.items():
            self.assertEqual(payload["claims"][0]["evidence_ids"], ["EV1"], role)
        # Every call succeeded on the first attempt (no repair calls).
        self.assertFalse(any(call.role.endswith("_repair") for call in client.calls))


class RefGuardAndProvenanceTests(unittest.TestCase):
    def test_already_canonical_id_shaped_like_ref_is_not_remapped(self):
        from invest.company.prompt_context import resolve_evidence_refs

        payload = {"claims": [{"statement": "x", "evidence_ids": ["E1", "E2"]}]}
        resolve_evidence_refs(payload, {"E1": "RES_A", "E2": "RES_B"}, already_canonical={"E2"})
        self.assertEqual(payload["claims"][0]["evidence_ids"], ["RES_A", "E2"])

    def test_compact_conditions_preserve_provenance_uncertainty_and_currency_fields(self):
        conditions = {
            "conditions_source": "fred+market",
            "macro_summary": {
                "inflation": {
                    "cpi": {
                        "series_id": "CPIAUCSL",
                        "title": "Very long title",
                        "value": 3.1,
                        "previous_value": 3.0,
                        "previous_date": "2026-10-01",
                        "change": 0.1,
                        "uncertainty": {"low": 2.9, "high": 3.3, "median": 3.1, "center": 3.1, "basis": "observed_history_range"},
                        "freshness": {"age_days": 20, "stale": False, "rule": "long note"},
                        "percentile": 70,
                        "percentile_sufficient": True,
                        "sample_size": 30,
                        "stale": False,
                        "unit": "% yoy",
                        "status": "available",
                    }
                }
            },
            "market_risk": {
                "proxies": {
                    "SPY.US": {
                        "status": "available",
                        "returns_usd_proxy": {"6m": 0.02},
                        "returns_eur": {"6m": 0.05},
                        "latest_fx_usd_per_eur": 1.07,
                        "history_sufficient_for_3y_percentile": True,
                    }
                },
                "sources": {"provider": "EODHD", "retrieved_at": "2026-12-22T11:54:11Z", "sources": {"SPY.US": {"source_url": "https://example.test/spy", "http_status": 200}}},
            },
        }
        compact = compact_conditions(conditions)
        self.assertEqual(compact["conditions_source"], "fred+market")
        ind = compact["macro_summary"]["inflation"]["cpi"]
        for field in ("value", "previous_value", "previous_date", "change", "uncertainty", "freshness", "percentile_sufficient", "sample_size", "unit", "status"):
            self.assertIn(field, ind)
        self.assertNotIn("series_id", ind)
        proxy = compact["market_risk"]["proxies"]["SPY.US"]
        self.assertIn("returns_eur", proxy)
        self.assertIn("latest_fx_usd_per_eur", proxy)
        self.assertEqual(compact["market_risk"]["sources"]["symbols"], ["SPY.US"])
        self.assertEqual(compact["market_risk"]["sources"]["provider"], "EODHD")
        ind_fresh = compact["macro_summary"]["inflation"]["cpi"]["freshness"]
        self.assertEqual(set(ind_fresh), {"age_days", "stale"})
        self.assertIn("median", compact["macro_summary"]["inflation"]["cpi"]["uncertainty"])

    def test_trim_path_removes_dropped_ref_from_map(self):
        company = {"company_id": "t", "name": "T", "region": "US", "sector_id": "x", "guidance": [], "segments": [], "_peer_candidate_context": []}
        evidence = [
            {
                "evidence_id": f"ID{i}",
                "kind": "filing_excerpt",
                "text": ("Revenue grew. " * 200) + str(i),
                "locator": f"10-K filed 2026-01-01 chars {i}-{i + 1}",
                "source_url": "https://example.test/f",
            }
            for i in range(4)
        ]
        # Tight budget: forces the post-selection trim loop.
        shared = build_shared_context(company, evidence, {"revenue": 1.0}, {}, {}, budget_chars=900)
        refs_in_prompt = {item["ref"] for item in shared["context"]["evidence"]}
        self.assertEqual(set(shared["ref_to_id"]), refs_in_prompt)
        self.assertTrue(set(shared["selected_ids"]).issubset({e["evidence_id"] for e in evidence}))
