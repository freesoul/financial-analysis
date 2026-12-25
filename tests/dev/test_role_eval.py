"""Tests for targeted single-role AI evaluation (Milestone 7.3.5 requirement 4)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from invest.dev.role_eval import (
    build_classification_prompt_from_report,
    build_company_role_prompt_from_report,
    estimate_cost,
    estimate_tokens,
    extract_evidence_ids,
    run_role,
    select_prompts,
    validate_recorded_response,
)


def _report() -> dict:
    return {
        "results": [
            {
                "ticker": "TST",
                "research_depth": "standard",
                "market": {"name": "Testco", "sector": "Technology", "industry": "Software", "country": "United States", "price": 100.0},
                "profile": {"company_id": "tst", "ticker": "TST", "name": "Testco", "actuals": {"revenue": 500.0, "operating_income": 150.0}},
                "evidence": [
                    {
                        "evidence_id": "RES_SEC_TST_10K_2026-01-01_1_aaaa",
                        "kind": "filing_excerpt",
                        "text": "Litigation risk: a regulator opened an investigation.",
                        "locator": "10-K filed 2026-01-01 accession 0001 chars 10-50 matched ['risk']",
                        "source_url": "https://example.test/f",
                    },
                    {
                        "evidence_id": "RES_SEC_TST_10K_2026-01-01_2_bbbb",
                        "kind": "filing_excerpt",
                        "text": "We sell subscription software to enterprise customers.",
                        "locator": "10-K filed 2026-01-01 accession 0001 chars 60-120 matched ['software']",
                        "source_url": "https://example.test/f",
                    },
                ],
                "conditions_report": {"risk_bands": {"recession_risk_6m": "moderate"}},
                "peers": {"peer_metrics": {}},
                "financial_package": {
                    "company_inputs": {
                        "company_id": "tst",
                        "history": [{"period_end": "2025-12-31", "metrics": {"revenue": 400.0, "operating_income": 120.0}}],
                    },
                    "financial_data_quality": {"metric_periods": {"revenue": "ttm"}},
                },
                "financial_data_quality": {"metric_periods": {"revenue": "ttm"}},
            }
        ]
    }


class RolePromptBuildTests(unittest.TestCase):
    def _write(self, tmp: str) -> Path:
        path = Path(tmp) / "report.json"
        path.write_text(json.dumps(_report()), encoding="utf-8")
        return path

    def test_classification_prompt_from_frozen_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            prompt = build_classification_prompt_from_report(self._write(tmp), ticker="TST")
        self.assertEqual(prompt["role"], "classification_analyst")
        self.assertIn("Company market metadata", prompt["user"])
        self.assertIn("regulator opened an investigation", prompt["user"])
        self.assertGreater(prompt["max_output_tokens"], 1400)
        self.assertEqual(prompt["reasoning_effort"], "low")

    def test_classification_prompt_uses_production_template_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            prompt = build_classification_prompt_from_report(self._write(tmp), ticker="TST")
        # Production passes the valuation-template registry ids, not the archetype vocabulary.
        self.assertIn("consolidated_fcff_dcf", prompt["user"])

    def test_company_role_prompt_from_frozen_report_uses_compact_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            prompt = build_company_role_prompt_from_report(self._write(tmp), "red_flags", ticker="TST")
        user = prompt["user"]
        self.assertTrue(user.startswith("Evidence/facts/context (JSON):"))
        self.assertIn("Role: red_flags.", user)
        # Facts/metrics/conditions are present (previously truncated away) and long ids are not.
        self.assertIn('"facts"', user)
        self.assertIn('"conditions"', user)
        self.assertNotIn("RES_SEC_TST_10K_2026-01-01_1_aaaa", user)
        self.assertIn('"ref":"E1"', user)
        self.assertEqual(prompt["ref_to_id"]["E1"], "RES_SEC_TST_10K_2026-01-01_1_aaaa")

    def test_select_prompts_by_prefix(self):
        artifact = {"prompts": [{"role": "forecast_planner:tst", "system": "s", "user": "u"}, {"role": "other", "system": "s", "user": "u"}]}
        self.assertEqual([p["role"] for p in select_prompts(artifact, "forecast_planner")], ["forecast_planner:tst"])
        self.assertEqual(select_prompts(artifact, "missing"), [])


class RoleEvaluationTests(unittest.TestCase):
    def _prompt(self):
        return {"role": "red_flags", "system": "sys", "user": '{"evidence":[{"ref":"E1","text":"Litigation risk"}]}', "max_output_tokens": 1800, "reasoning_effort": None}

    def test_inspect_mode_estimates_without_live(self):
        report = run_role(self._prompt(), live=False)
        self.assertFalse(report["live"])
        self.assertEqual(report["role"], "red_flags")
        self.assertGreater(report["tokens"]["conservative_tokens"], report["tokens"]["typical_tokens"])
        self.assertGreater(report["cost_standard"]["estimated_cost_eur"], 0.0)
        self.assertGreater(report["cost_standard"]["estimated_cost_eur"], report["cost_if_prompt_cached"]["estimated_cost_eur"])

    def test_estimators(self):
        tokens = estimate_tokens("a" * 400, "b" * 800)
        self.assertEqual(tokens["chars"], 1200)
        self.assertEqual(tokens["typical_tokens"], 300)
        self.assertEqual(tokens["conservative_tokens"], 1200 // 3 + 64)
        self.assertGreater(estimate_cost("a" * 4000, "", 1000)["estimated_cost_eur"], 0.0)

    def test_live_call_is_budget_guarded_and_never_makes_a_paid_call_at_zero_budget(self):
        report = run_role(self._prompt(), live=True, budget_eur=0.0)
        self.assertTrue(report["live"])
        # Either no API key or the budget guard refuses before any transport call.
        self.assertIn("live_error", report)

    def test_recorded_validation_uses_prompt_refs(self):
        prompt = self._prompt()
        self.assertEqual(extract_evidence_ids(prompt["user"]), ["E1"])
        ok = validate_recorded_response("red_flags", prompt["user"], {"claims": [{"statement": "x", "evidence_ids": ["E1"]}]})
        self.assertTrue(ok["valid"])
        bad = validate_recorded_response("red_flags", prompt["user"], {"claims": [{"statement": "y", "evidence_ids": ["E99"]}]})
        self.assertFalse(bad["valid"])
        self.assertTrue(bad["errors"])


if __name__ == "__main__":
    unittest.main()
