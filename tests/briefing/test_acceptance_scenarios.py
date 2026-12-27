"""Additional acceptance scenarios for Milestone 7.6 that need dedicated fixtures.

Covers provider credential/quota failures, offline cache misses and a short-lived
event that later resolves, without touching shared caches or the network.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from invest.briefing.changes import deduplicate_developments
from invest.briefing.company import assess_theses
from invest.briefing.contracts import ATTENTION_RANK
from invest.briefing.environment import build_environment
from invest.briefing.orchestrator import run_briefing
from invest.briefing.portfolio_intel import assess_risk_changes
from invest.errors import ProviderError
from invest.redflags.thesis import append_evidence_snapshot, create_thesis
from tests.briefing.test_company import make_analysis
from tests.briefing.test_orchestrator import _portfolio


class ProviderFailure(ProviderError):
    """Named failure used to simulate quota exhaustion."""


class _QuotaHttp:
    def get_json(self, *args, **kwargs):  # pragma: no cover - defensive for alternate client APIs
        raise ProviderFailure("HTTP 429 quota exhausted")

    def get(self, *args, **kwargs):  # pragma: no cover - defensive
        raise ProviderFailure("HTTP 429 quota exhausted")

    def request(self, *args, **kwargs):  # pragma: no cover - defensive
        raise ProviderFailure("HTTP 429 quota exhausted")

    def __getattr__(self, _name):
        raise ProviderFailure("HTTP 429 quota exhausted")


class AcceptanceScenarioTests(unittest.TestCase):
    def test_missing_provider_credentials_is_explicit_unavailable_not_neutral(self) -> None:
        environment = build_environment(
            conditions_report=None,
            conditions_path=None,
            as_of="2026-12-27T08:00:00+00:00",
            offline=False,
            refresh=True,
            http=_QuotaHttp(),
            fred_api_key=None,
        )
        self.assertNotIn(environment.get("status"), {"ok", None})
        self.assertIn(environment.get("status"), {"unavailable", "partial", "ok_with_stale"})
        self.assertTrue(environment.get("missing_evidence") or environment.get("reason"))
        self.assertNotEqual(environment.get("source"), "demo_fixture")
        joined = json.dumps(environment, default=str).lower()
        self.assertTrue(any(token in joined for token in ("unavailable", "credential", "api_key", "quota", "failed")))

    def test_provider_quota_exhaustion_degrades_explicitly(self) -> None:
        environment = build_environment(
            conditions_report=None,
            conditions_path=None,
            as_of="2026-12-27T08:00:00+00:00",
            offline=False,
            refresh=True,
            http=_QuotaHttp(),
            fred_api_key="synthetic-key",
        )
        self.assertNotEqual(environment.get("status"), "ok")
        self.assertTrue(environment.get("missing_evidence") or environment.get("reason") or environment.get("limitations"))
        # Never silently substitutes demonstration fixtures or a neutral zero-risk environment.
        self.assertNotIn("m3_demo", json.dumps(environment, default=str).lower())

    def test_offline_cache_miss_is_reported_without_inventing_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            portfolio_path = root / "portfolio.json"
            portfolio_path.write_text(json.dumps(_portfolio()), encoding="utf-8")
            empty_analyses = root / "analyses"
            empty_analyses.mkdir()
            empty_cache = root / "cache"
            empty_cache.mkdir()
            report = run_briefing(
                as_of="2026-12-27T08:00:00+01:00",
                offline=True,
                brokers=[],
                portfolio_path=str(portfolio_path),
                analyses_dir=str(empty_analyses),
                cache_dir=str(empty_cache),
                conditions_path=str(root / "missing-conditions.json"),
                events_path=str(root / "missing-events.json"),
                market_data_path=str(root / "missing-market-data.json"),
                thesis_file=str(root / "missing-thesis.json"),
                state_dir=str(root / "state"),
                out_dir=str(root / "out"),
                save_outputs=False,
            )
            self.assertEqual(report["environment"].get("status"), "unavailable")
            self.assertEqual(report["opportunities"], [])
            self.assertTrue(any(row.get("area") == "company_research" for row in report["missing_information"]))
            self.assertTrue(any("offline" in row.lower() for row in report["limitations"]))
            self.assertTrue(any("unavailable" in row.lower() or "unavailable" in str(report["environment"]).lower() for row in report["limitations"]))
            # No fabricated authoritative valuation or allocation decision from missing research.
            self.assertFalse(any(row.get("action") == "investigate_increase" for row in report["decisions"].get("items") or []))
            self.assertFalse(report["decisions"].get("trade_submitted", False))

    def test_short_lived_event_then_resolution(self) -> None:
        previous_state = {
            "significant_events": [
                {
                    "development_id": "DEV_1",
                    "event_id": "EVT_FACTORY_HALT",
                    "category": "geopolitical_regulatory",
                    "title": "Temporary factory halt announced",
                    "status": "newly_observed",
                    "priority": "high",
                    "dedup_group": "EVT_FACTORY_HALT",
                }
            ]
        }
        resolved = {
            "development_id": "DEV_1",
            "event_id": "EVT_FACTORY_HALT",
            "category": "geopolitical_regulatory",
            "title": "Temporary factory halt resolved",
            "status": "resolved",
            "priority": "medium",
            "dedup_group": "EVT_FACTORY_HALT",
        }
        rows, _stats = deduplicate_developments([resolved], previous_state=previous_state)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "resolved")
        self.assertLessEqual(ATTENTION_RANK[rows[0]["priority"]], ATTENTION_RANK["medium"])

    def test_unavailable_market_series_kept_stale_not_neutral(self) -> None:
        conditions = {
            "status": "ok_with_stale",
            "source": "synthetic",
            "as_of": "2026-12-26T19:20:00+00:00",
            "regional_conditions": {
                "us": {
                    "macro": {
                        "headline_cpi_yoy": {"value": 3.0, "date": "2026-11-01", "previous_value": 3.2, "previous_date": "2026-10-01"},
                        "core_cpi_yoy": {"value": 2.8, "date": "2026-11-01", "previous_value": 2.9, "previous_date": "2026-10-01"},
                    },
                    "market_risk": None,
                }
            },
            "sector_conditions": {},
        }
        environment = build_environment(conditions_report=conditions, as_of="2026-12-27T08:00:00+00:00", offline=True)
        self.assertIn("unavailable", json.dumps(environment.get("missing_evidence"), default=str).lower() + json.dumps(environment.get("regions"), default=str).lower())
        self.assertNotIn("recession_probability", json.dumps(environment, default=str).lower())

    def test_real_stress_engine_shape_is_separated_not_empty(self) -> None:
        stress = {
            "scenarios": {
                "equity_decline_20": {
                    "label": "Equity decline 20%",
                    "loss_pct_nav": 20.0,
                    "methodology_results": {
                        "A_immediate_mark_to_market": {"loss_base": 200.0},
                        "B_fundamental_intrinsic_value": {"loss_base": 180.0},
                        "C_multi_period_cashflow": {"loss_base": 150.0},
                    },
                }
            }
        }
        risk = assess_risk_changes(
            {"totals": {"total_net_assets": 1000.0}, "positions": []},
            {},
            risk_report={"stress": stress},
            as_of="2026-12-27T08:00:00+00:00",
        )
        buckets = risk["stress"]
        for key in ("immediate_market_price_stress", "fundamental_intrinsic_value_stress", "multi_period_cash_flow_stress"):
            self.assertTrue(buckets.get(key), key)
            self.assertEqual(buckets[key][0]["scenario"], "Equity decline 20%")

    def test_historical_thesis_cutoff_ignores_future_revisions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "thesis.json"
            create_thesis(
                store,
                {
                    "issuer_id": "issuer_msft",
                    "ticker": "MSFT",
                    "origin": "user",
                    "rationale": "Future thesis revision",
                    "as_of": "2026-12-26",
                    "falsifiable_assumptions": ["future assumption"],
                    "invalidation_conditions": ["future invalidation"],
                },
            )
            append_evidence_snapshot(store, "issuer_msft", {"confirmed_assumptions": ["future evidence"]}, as_of="2026-12-26T12:00:00Z")
            analyses = root / "analyses"
            analyses.mkdir()
            (analyses / "MSFT.json").write_text(json.dumps(make_analysis(ticker="MSFT")), encoding="utf-8")
            from invest.briefing.company import build_research_inventory

            inventory = build_research_inventory(
                [{"issuer_id": "issuer_msft", "ticker": "MSFT", "analysis_ticker": "MSFT", "tickers": ["MSFT"]}],
                analyses_dir=str(analyses),
                cache_root=str(root / "cache"),
                as_of="2026-12-27",
            )
            historical = assess_theses(inventory, thesis_store_path=store, as_of="2026-12-20T08:00:00+00:00")
            current = assess_theses(inventory, thesis_store_path=store, as_of="2026-12-27T08:00:00+00:00")
            self.assertEqual(historical[0]["state"], "insufficient_evidence")
            self.assertNotEqual(current[0]["state"], "insufficient_evidence")


if __name__ == "__main__":
    unittest.main()
