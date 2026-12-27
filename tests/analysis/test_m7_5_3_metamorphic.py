import copy
import json
import unittest
from pathlib import Path

from invest.analysis.capital_allocation import analyze_capital_allocation
from invest.analysis.operating_drivers import apply_driver_forecast, extract_operating_drivers, propose_driver_forecast
from invest.redflags.ledger import evaluate_commitments

ROOT = Path(__file__).resolve().parents[2]


def _ev(eid, text):
    return {"evidence_id": eid, "kind": "earnings_release_excerpt", "text": text, "published_at": "2026-02-01"}


def _subscriber_drivers():
    evidence = [
        _ev("S1", "The Streaming segment reported ending paid subscribers of 42.0 million as of December 31, 2025."),
        _ev("S2", "Average revenue per user was $12.50 for the year ended December 31, 2025 in the Streaming segment."),
    ]
    return extract_operating_drivers(
        classification={},
        segment_financials={"segments": [{"name": "Streaming", "revenue": 525.0, "currency": "USD"}], "consolidated_revenue": 525.0, "currency": "USD"},
        evidence=evidence,
        as_of="2026-12-31",
    )


def _forecast(subscribers, arpu, horizon=2):
    guidance = {
        "subscribers": {"status": "validated", "source": "FY2026 outlook", "values": subscribers},
        "arpu": {"status": "validated", "source": "FY2026 outlook", "values": arpu, "currency": "USD"},
    }
    return propose_driver_forecast(
        drivers=_subscriber_drivers(),
        history=[{"period_end": "2025-12-31", "metrics": {"revenue": 525.0}}],
        horizon=horizon,
        forward_guidance=guidance,
    )


class OperatingForecastMetamorphicTests(unittest.TestCase):
    def test_higher_volume_and_price_increase_forecast_revenue(self):
        base = _forecast([44.0e6, 46.0e6], [13.0, 13.5])
        higher_volume = _forecast([45.0e6, 47.0e6], [13.0, 13.5])
        higher_price = _forecast([44.0e6, 46.0e6], [13.5, 14.0])
        self.assertTrue(base["available"])
        # basis rows expose volume x price formation
        self.assertGreater(base["revenue_growth"][0], 0)
        self.assertGreater(higher_volume["revenue_growth"][0], base["revenue_growth"][0])
        self.assertGreater(higher_price["revenue_growth"][0], base["revenue_growth"][0])

    def test_single_period_guidance_does_not_become_constant_multiyear_growth(self):
        guidance = {"by_metric": {"revenue_growth": {"period": "FY2026", "midpoint": 0.10, "unit": "pct", "status": "validated", "source": "FY2026 guidance", "evidence_ids": ["G1"]}}}
        forecast = propose_driver_forecast(
            drivers={"drivers": []},
            history=[{"period_end": "2025-12-31", "metrics": {"revenue": 1000.0}}],
            horizon=5,
            structured_guidance=guidance,
        )
        self.assertTrue(forecast["available"])
        rates = forecast["revenue_growth"]
        self.assertAlmostEqual(rates[0], 0.10, places=6)
        self.assertLess(abs(rates[1]), abs(rates[0]))
        self.assertFalse(all(abs(rate - 0.10) < 1e-9 for rate in rates))

    def test_stale_realized_period_guidance_not_reused_for_next_year(self):
        guidance = {"by_metric": {"revenue_growth": {"period": "FY2025", "midpoint": 0.10, "unit": "pct", "status": "validated", "source": "FY2025 guidance", "evidence_ids": ["G1"]}}}
        forecast = propose_driver_forecast(
            drivers={"drivers": []},
            history=[{"period_end": "2025-12-31", "metrics": {"revenue": 1000.0}}],
            horizon=2,
            structured_guidance=guidance,
        )
        self.assertFalse(forecast["available"])
        self.assertEqual(forecast["revenue_growth"], [])

    def test_apply_once_prevents_double_counting_same_driver_or_backlog_path(self):
        assumptions = [
            {"metric": "revenue_growth", "values": [0.05, 0.04], "provenance": "analyst", "evidence_ids": []},
            {"metric": "ebit_margin", "values": [0.2, 0.2], "provenance": "analyst", "evidence_ids": []},
        ]
        driver_forecast = {"available": True, "basis_kind": "structured_guidance", "revenue_growth": [0.1, 0.08], "operating_margin": [0.22, 0.22], "margin_basis_kind": "structured_guidance"}
        once, meta = apply_driver_forecast(assumptions=assumptions, driver_forecast=driver_forecast)
        self.assertTrue(meta["applied"])
        twice, meta2 = apply_driver_forecast(assumptions=once, driver_forecast=driver_forecast)
        self.assertTrue(meta2["already_applied"])
        self.assertEqual(twice[0]["values"], once[0]["values"])
        self.assertAlmostEqual(twice[0]["values"][0], 0.1)

    def test_higher_reinvestment_lowers_immediate_free_cash_flow(self):
        doc = json.loads((ROOT / "fixtures/real/research/m7_3_6_1_regression_ADBE.json").read_text())
        doc = doc["results"][0]
        from invest.valuation.forecasting import build_fcff_forecast

        assumptions = copy.deepcopy((doc.get("forecast") or {}).get("assumptions"))
        evidence_by_id = {str(r["evidence_id"]): r for r in doc.get("evidence") or [] if isinstance(r, dict) and r.get("evidence_id")}
        horizon = len(assumptions[0]["values"])
        base = build_fcff_forecast(doc["profile"]["actuals"], assumptions, horizon=horizon, scenario="base", evidence_by_id=evidence_by_id)
        higher = copy.deepcopy(assumptions)
        for row in higher:
            if row.get("metric", "").startswith("capex_pct_revenue"):
                row["values"] = [value + 0.02 for value in row["values"]]
        changed = build_fcff_forecast(doc["profile"]["actuals"], higher, horizon=horizon, scenario="base", evidence_by_id=evidence_by_id)
        self.assertLess(changed["rows"][0]["fcff"], base["rows"][0]["fcff"])

    def test_missing_observations_remain_unknown_and_deterministic(self):
        doc = json.loads((ROOT / "fixtures/real/research/m7_2g1_nflx_deep.json").read_text())
        doc = doc["results"][0]
        a = analyze_capital_allocation(doc.get("financial_package"))
        b = analyze_capital_allocation(doc.get("financial_package"))
        self.assertEqual(a, b)
        self.assertIsNone(a["table"][0].get("acquisitions"))
        self.assertIsNone(a["totals"].get("dividends_paid"))

    def test_ledger_incompatible_and_temporary_shock_rules(self):
        commitment = {
            "commitment_id": "c1",
            "metric": "revenue",
            "period": "FY2026",
            "change_type": "level",
            "currency": "USD",
            "accounting_basis": "gaap",
            "original": {
                "low": 100.0,
                "high": 110.0,
                "unit": "m",
                "currency": "USD",
                "definition": {"unit": "m", "currency": "USD", "basis": "reported", "accounting_basis": "gaap", "period": "FY2026"},
            },
            "revisions": [],
            "actual": 90.0,
            "actual_period": "FY2026",
            "actual_definition": {"unit": "m", "currency": "USD", "basis": "reported", "accounting_basis": "gaap", "period": "FY2026"},
            "external_shock": True,
        }
        ledger = evaluate_commitments([commitment])
        self.assertEqual(ledger["counts"]["evaluated"], 1)
        self.assertEqual(ledger["commitments"][0]["status"] if "status" in ledger["commitments"][0] else ledger["commitments"][0]["hit"], False)
        self.assertFalse(ledger["commitments"][0]["execution_failure"])
        wrong_period = copy.deepcopy(commitment)
        wrong_period["actual_period"] = "Q12026"
        self.assertEqual(evaluate_commitments([wrong_period])["counts"]["evaluated"], 0)
        wrong_basis = copy.deepcopy(commitment)
        wrong_basis["accounting_basis"] = "non_gaap"
        wrong_basis["actual_definition"]["accounting_basis"] = "gaap"
        self.assertEqual(evaluate_commitments([wrong_basis])["counts"]["evaluated"], 0)


if __name__ == "__main__":
    unittest.main()
