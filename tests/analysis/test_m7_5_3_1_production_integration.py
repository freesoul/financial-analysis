import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class ProductionIntegrationTests(unittest.TestCase):
    def test_orchestrator_and_stages_share_production_operating_intelligence(self):
        source = (ROOT / "src/invest/analysis/orchestrator.py").read_text(encoding="utf-8")
        self.assertIn("build_operating_intelligence(", source)
        self.assertIn("acquire_cached_operating_evidence(", source)
        self.assertIn("acquire_governance(", source)
        self.assertIn('"capital_allocation": operating_intelligence.get("capital_allocation")', source)
        self.assertIn('"independent_operating_forecast": independent_operating_forecast', source)
        self.assertIn("select_final_forecast_driver(", source)

    def test_component_stage_parity_on_frozen_fixture(self):
        from invest.dev.stages import run_stage

        payload = run_stage(
            "production_integration_check",
            ticker="ADBE",
            evidence=ROOT / "fixtures/real/research/m7_3_6_1_regression_ADBE.json",
            offline=True,
            mode="recompute",
        )
        self.assertEqual(payload["external_calls"], 0)
        self.assertEqual(payload["ai_calls"], 0)
        self.assertTrue(payload["outputs"]["parity"], payload["outputs"]["mismatches"])
        self.assertEqual(payload["cache"]["network_requests"], 0)
        self.assertGreater(payload["outputs"]["comparisons"]["direct_history_vs_stage_history_observation_count"][0], 0)

    def test_stage_contracts_expose_cutoff_refusal_and_cache_fields(self):
        from invest.dev.stages import stage_historical_operating_kpis, stage_independent_operating_forecast

        document = {
            "ticker": "TST",
            "identity": {"ticker": "TST", "cik": "1"},
            "as_of": None,
            "financial_package": {"company_inputs": {"company_id": "tst", "history": []}, "reporting_currency": "USD"},
            "profile": {},
            "evidence": [],
        }
        history = stage_historical_operating_kpis(document)
        independent = stage_independent_operating_forecast(document)
        for result in (history, independent):
            self.assertFalse(result["outputs"]["available"])
            self.assertEqual(result["outputs"]["refusal"]["code"], "missing_analytical_cutoff")
            self.assertTrue(any(check["check"] == "analytical_cutoff_resolved" for check in result["validation"]["checks"]))


if __name__ == "__main__":
    unittest.main()
