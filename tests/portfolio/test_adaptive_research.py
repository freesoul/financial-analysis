"""Offline acceptance tests for adaptive research policy, signals and queue contracts."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from invest.portfolio.research_orchestration import build_research_plan, execute_research_plan
from invest.portfolio.research_outcomes import achieved_depth
from invest.portfolio.research_policy import POLICY_VERSION, select_target_depth
from invest.portfolio.research_signals import collect_priority_context, news_signal_from_assessment, volume_signal

AS_OF = "2026-12-29"


def _issuer(identifier, ticker, name, weight):
    return {"issuer_id": identifier, "ticker": ticker, "symbol": ticker, "name": name, "issuer_name": name, "asset_class": "equity", "research_eligible": True, "nav_weight": weight}


def _quick_doc(ticker="TST", *, as_of=AS_OF, with_broader=False, deep_review=False, news_events=None):
    document = {
        "ticker": ticker,
        "as_of": as_of,
        "research_depth": "deep" if deep_review else ("standard" if with_broader else "quick"),
        "identity": {"ticker": ticker, "name": ticker + " Company", "cik": "123"},
        "market": {"ticker": ticker, "price": 10.0, "price_currency": "USD"},
        "financial_package": {"company_inputs": {"actuals": {"revenue": 10}, "ticker": ticker}},
        "research": {"business": {"summary": "operating company"}, "red_flags": {}},
        "valuation": {"base_value_per_share": 12.0},
        "red_flags": {"items": []},
        "peers": {"rows": []} if with_broader else {},
        "dependencies": {"dependencies": [], **({"deep_review": {"performed": True, "stopping_reasons": ["deep_scope_completed"], "unresolved_branches": []}} if deep_review else {})},
        "eligibility": {"point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": False},
    }
    if with_broader:
        document["research"].update({"management_and_governance": {"ok": True}, "management_guidance_and_accuracy": {"ok": True}})
        document["peers"] = {"rows": [{"ticker": "PEER"}]}
    if news_events is not None:
        document["news_evidence_assessment"] = {"events": news_events}
    return document


def _event(key="EV1", when="2026-12-20", verdict="verified_event", level="high", **extra):
    return {
        "event_key": key,
        "shared_event_key": extra.pop("shared_event_key", key),
        "relevance": "material",
        "verdict": verdict,
        "materiality_level": level,
        "what_when": {"when": when},
        "sources": [{"published": when + "T08:00:00Z"}],
        "evidence_ids": extra.pop("evidence_ids", ["E1"]),
        **extra,
    }


class PolicyTests(unittest.TestCase):
    def test_policy_is_versioned_and_uses_exposure_risk_components(self):
        early = select_target_depth(nav_weight=0.005, risk_scaled=0.0, highest_severity="none")
        mid = select_target_depth(nav_weight=0.05, risk_scaled=0.0, highest_severity="none")
        huge = select_target_depth(nav_weight=0.90, risk_scaled=0.0, highest_severity="critical")
        self.assertEqual(early["policy_version"], POLICY_VERSION)
        self.assertEqual(early["target_depth"], "quick")
        self.assertEqual(mid["target_depth"], "standard")
        self.assertEqual(huge["target_depth"], "deep")
        self.assertIn("exposure_signal", early["components"])
        self.assertLess(early["importance_score"], mid["importance_score"])
        self.assertLess(mid["importance_score"], huge["importance_score"])
        json.dumps(huge)

    def test_verified_news_raises_one_tier_and_exposure_bands_follow_policy_table(self):
        self.assertEqual(select_target_depth(nav_weight=0.005)["target_depth"], "quick")
        self.assertEqual(select_target_depth(nav_weight=0.01)["target_depth"], "standard")
        self.assertEqual(select_target_depth(nav_weight=0.10)["target_depth"], "deep")
        self.assertEqual(select_target_depth(nav_weight=None)["target_depth"], "standard")
        small = select_target_depth(nav_weight=0.005, news={"verified_material": True})
        self.assertEqual(small["target_depth"], "standard")
        mid = select_target_depth(nav_weight=0.05, news={"verified_material": True})
        self.assertEqual(mid["target_depth"], "deep")
        self.assertTrue(mid["adjustments"])
        # Quiet 0.5% stock + volume -> standard; adding verified news -> deep (documented example).
        self.assertEqual(select_target_depth(nav_weight=0.005, volume={"available": True, "volume_spike": True})["target_depth"], "standard")
        self.assertEqual(
            select_target_depth(nav_weight=0.005, volume={"available": True, "volume_spike": True}, news={"verified_material": True})["target_depth"],
            "deep",
        )

    def test_unresolved_material_sets_standard_floor_and_thesis_changing_authorises_deep(self):
        unresolved = select_target_depth(nav_weight=0.001, news={"unresolved_material": True})
        self.assertEqual(unresolved["target_depth"], "standard")
        thesis = select_target_depth(nav_weight=0.001, news={"verified_material": True, "thesis_changing": True})
        self.assertEqual(thesis["target_depth"], "deep")

    def test_volume_spike_is_screening_signal_never_deep(self):
        volume = select_target_depth(nav_weight=0.001, volume={"available": True, "volume_spike": True, "relative_volume": 3.1})
        self.assertEqual(volume["target_depth"], "standard")
        self.assertIn("extreme relative volume", " ".join(volume["adjustments"]))
        standard_volume = select_target_depth(nav_weight=0.05, volume={"available": True, "volume_spike": True})
        self.assertEqual(standard_volume["target_depth"], "standard")

    def test_high_severity_risk_and_missing_critical_retain_deep_overrides(self):
        self.assertEqual(select_target_depth(nav_weight=0.001, highest_severity="high")["target_depth"], "deep")
        self.assertEqual(select_target_depth(nav_weight=0.001, risk_scaled=0.5)["target_depth"], "deep")
        self.assertEqual(select_target_depth(nav_weight=0.001, decision_impact=0.7, missing_critical=True)["target_depth"], "deep")


class NewsSignalTests(unittest.TestCase):
    def test_verified_and_unresolved_material_events_are_distinct_and_deduplicated(self):
        assessment = {
            "events": [
                _event("E1", verdict="verified_event", level="high"),
                _event("E1", verdict="verified_event", level="high"),
                _event("E2", verdict="discovery_only", level="high"),
                _event("E3", when="2026-11-20", verdict="verified_event", level="high"),
                _event("E4", when="2026-12-30", verdict="verified_event", level="high"),
                _event("E5", verdict="single_source", level="medium", shared_event_key="STORY"),
                _event("E6", verdict="conflicting", level="medium", shared_event_key="STORY"),
            ]
        }
        signal = news_signal_from_assessment(assessment, as_of=AS_OF)
        self.assertTrue(signal["available"])
        self.assertTrue(signal["verified_material"])
        self.assertTrue(signal["unresolved_material"])
        self.assertTrue(signal["recently_material_7d"] is False)
        keys = [row["event_key"] for row in signal["material_events"]]
        self.assertEqual(keys.count("E1"), 1)
        self.assertNotIn("E2", keys)
        self.assertNotIn("E3", keys)
        self.assertNotIn("E4", keys)
        self.assertEqual(sum(1 for row in signal["material_events"] if row["shared_event_key"] == "STORY"), 1)

    def test_absence_is_not_absence_of_risk_and_provider_provenance_is_reported(self):
        missing = news_signal_from_assessment(None, as_of=AS_OF)
        self.assertFalse(missing["available"])
        self.assertEqual(missing["missing_reason"], "no_news_evidence_assessment")
        empty = news_signal_from_assessment({"events": []}, as_of=AS_OF)
        self.assertTrue(empty["available"])
        self.assertTrue(empty["provider_queried"])
        self.assertFalse(empty["verified_material"])
        self.assertFalse(empty["unresolved_material"])

    def test_cached_events_bundle_is_not_discarded_when_acquisition_cache_is_empty(self):
        events = [{"canonical_event_id": "EV-CACHE", "announcement_date": "2026-12-20", "claims": []}]
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "events"
            cache.mkdir(parents=True)
            (cache / "tst_events.json").write_text(json.dumps({"as_of": AS_OF, "events": events}), encoding="utf-8")
            issuer = {"issuer_id": "TST", "ticker": "TST", "canonical_ticker": "TST", "name": "Test Co", "canonical_cik": "0000123"}
            with (
                patch("invest.analysis.event_intelligence.verify_event", return_value={"verification_status": "verified_primary"}),
                patch("invest.analysis.event_intelligence.assess_event_relevance", return_value={"level": "material"}),
            ):
                context, _ = collect_priority_context(
                    [issuer],
                    market_data=None,
                    as_of=AS_OF,
                    cache_root=Path(tmp) / "cache",
                    analyses_dir=Path(tmp) / "analyses",
                    offline=True,
                    depth_mode="cached_only",
                    event_cache_dir=cache,
                )
            signal = context["news_by_issuer"]["TST"]
            self.assertTrue(signal["available"])
            self.assertTrue(signal["verified_material"])
            self.assertEqual([row["event_key"] for row in signal["material_events"]], ["EV-CACHE"])


class PlannerContractTests(unittest.TestCase):
    def setUp(self):
        # Budget/deferral thresholds below are calibrated to Terra pricing; pin the planning
        # inputs to Terra so a locally configured provider (e.g. OpenRouter via dotenv) cannot
        # change estimated costs and silently flip deferral expectations.
        provider_env = patch.dict(os.environ, {"INVEST_AI_PROVIDER": "openai", "INVEST_AI_MODEL": "gpt-6.1-terra"})
        provider_env.start()
        self.addCleanup(provider_env.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cache = self.root / "cache"
        self.analyses = self.root / "analyses"
        self.analyses.mkdir()

    def write(self, ticker, document):
        target = self.cache / ticker.casefold() / "analysis.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document), encoding="utf-8")

    def plan(self, issuers, **kwargs):
        kwargs.setdefault("model", "gpt-6.1-terra")
        return build_research_plan(issuers, analyses_dir=self.analyses, cache_root=self.cache, as_of=AS_OF, **kwargs)

    def test_target_is_independent_of_cache_presence_and_artifacts_prove_achieved_depth(self):
        deep_evidence = _quick_doc("DEEPD", with_broader=True, deep_review=True)
        self.write("DEEPD", deep_evidence)
        achieved = achieved_depth(deep_evidence)["achieved_depth"]
        self.assertEqual(achieved, "deep")
        # Explicit lower target can reuse this deeper artifact; requested tier is not claimed as achieved elsewhere.
        plan = self.plan([_issuer("DEEPD", "DEEPD", "Deep Evidence Co", 1.0)], mode="quick", budget_eur=3.0)
        row = plan["issuers"][0]
        self.assertEqual(row["target_depth"], "quick")
        self.assertEqual(row["achieved_depth"], "deep")
        self.assertEqual(row["coverage_status"], "target_met")
        self.assertEqual(row["planned_depth"], "cached")
        # A shallow artifact labelled deep in metadata does not satisfy deep target.
        shallow = _quick_doc("SHALLOW")
        shallow["research_depth"] = "deep"
        self.write("SHALLOW", shallow)
        self.assertEqual(achieved_depth(shallow)["achieved_depth"], "quick")
        deep_plan = self.plan([_issuer("SHALLOW", "SHALLOW", "Shallow Co", 1.0)], mode="deep", budget_eur=3.0)
        shallow_row = deep_plan["issuers"][0]
        self.assertEqual(shallow_row["achieved_depth"], "quick")
        self.assertEqual(shallow_row["target_depth"], "deep")
        self.assertEqual(shallow_row["planned_depth"], "deep")
        self.assertEqual(shallow_row["coverage_action"], "upgrade")

    def test_bare_container_placeholders_do_not_prove_quick_baseline(self):
        placeholder = _quick_doc("PLACE")
        placeholder["dependencies"] = {"reviewed": True}
        placeholder["red_flags"] = {"present": True}
        self.assertIsNone(achieved_depth(placeholder)["achieved_depth"])

    def test_current_quick_baseline_is_reopened_for_upgrade_under_auto_policy(self):
        self.write("BIG", _quick_doc("BIG"))
        plan = self.plan([_issuer("BIG", "BIG", "Big Co", 0.9)], mode="auto", budget_eur=3.0, priority_context={"severity_by_issuer": {"BIG": "critical"}})
        row = plan["issuers"][0]
        self.assertEqual(row["target_depth"], "deep")
        self.assertEqual(row["achieved_depth"], "quick")
        self.assertEqual(row["planned_depth"], "deep")
        self.assertEqual(row["coverage_status"], "baseline_complete_upgrade_pending")
        self.assertEqual(row["coverage_action"], "upgrade")

    def test_failed_or_offline_execution_preserves_achieved_baseline_and_pending_coverage(self):
        self.write("BASE", _quick_doc("BASE"))
        plan = self.plan([_issuer("BASE", "BASE", "Base Co", 0.9)], mode="auto", budget_eur=3.0, priority_context={"severity_by_issuer": {"BASE": "critical"}})
        result = execute_research_plan(plan, offline=True, cache_root=self.cache, analyses_dir=self.analyses, as_of=AS_OF)
        row = result["issuers"][0]
        self.assertEqual(row["status"], "deferred_offline")
        self.assertEqual(row["achieved_depth"], "quick")
        self.assertEqual(row["target_depth"], "deep")
        self.assertEqual(row["coverage_status"], "baseline_complete_upgrade_pending")
        self.assertEqual(row["coverage_action"], "defer")
        self.assertEqual(result["summary"]["target_met"], 0)

    def test_verified_material_news_raises_priority_target_and_unaddressed_event_reopens_cache(self):
        base_doc = _quick_doc("NEWSY", with_broader=True)
        self.write("NEWSY", base_doc)
        news = {"NEWSY": {"verified_material": True, "recent_material_event": True, "recently_material_7d": True, "material_events": [{"event_key": "NEW1", "shared_event_key": "NEW1", "when": "2026-12-20", "verdict": "verified_event"}]}}
        issuers = [_issuer("NEWSY", "NEWSY", "News Co", 0.005), _issuer("OTHER", "OTHER", "Other Co", 0.995)]
        plan = self.plan(issuers, mode="auto", budget_eur=3.0, priority_context={"news_by_issuer": news})
        row = next(item for item in plan["issuers"] if item["issuer_id"] == "NEWSY")
        self.assertEqual(row["target_depth"], "standard")
        self.assertEqual(row["achieved_depth"], "standard")
        self.assertTrue(row["event_gap"])
        self.assertEqual(row["planned_depth"], "standard")
        self.assertEqual(row["coverage_action"], "refresh")
        # The same event already evidenced in the cached news assessment no longer reopens it.
        base_doc["news_evidence_assessment"] = {"events": [_event("NEW1", when="2026-12-20")]}
        self.write("NEWSY", base_doc)
        cached_plan = self.plan(issuers, mode="auto", budget_eur=3.0, priority_context={"news_by_issuer": news})
        cached_row = next(item for item in cached_plan["issuers"] if item["issuer_id"] == "NEWSY")
        self.assertFalse(cached_row["event_gap"])
        self.assertEqual(cached_row["planned_depth"], "cached")

    def test_volume_spike_changes_priority_but_not_to_deep(self):
        issuers = [_issuer("VOL", "VOL", "Volume Co", 0.005), _issuer("OTHER", "OTHER", "Other Co", 0.995)]
        plan = self.plan(
            issuers,
            mode="auto",
            budget_eur=3.0,
            priority_context={"volume_by_issuer": {"VOL": {"available": True, "volume_spike": True, "relative_volume": 2.8, "listing_id": "VOL"}}},
        )
        row = next(item for item in plan["issuers"] if item["issuer_id"] == "VOL")
        self.assertEqual(row["target_depth"], "standard")
        self.assertEqual(row["volume_signal"]["listing_id"], "VOL")
        self.assertTrue(row["volume_signal"]["volume_spike"])

    def test_quick_baseline_reserved_for_all_uncovered_before_upgrades(self):
        issuers = [_issuer("A", "A", "A Co", 0.87), _issuer("B", "B", "B Co", 0.05), _issuer("C", "C", "C Co", 0.08)]
        full_plan = self.plan(issuers, mode="auto", budget_eur=100.0, priority_context={"severity_by_issuer": {"A": "critical"}})
        quick_total = sum(float((row.get("quick_estimated") or {}).get("cost_eur") or 0.0) for row in full_plan["issuers"])
        constrained = self.plan(issuers, mode="auto", budget_eur=quick_total + 0.0001, priority_context={"severity_by_issuer": {"A": "critical"}})
        for row in constrained["issuers"]:
            self.assertEqual(row["planned_depth"], "quick")
            self.assertTrue(row["within_budget"])
            self.assertEqual(row["quick_estimated"]["cost_eur"], row["estimated"]["cost_eur"])
            self.assertIn(row["target_depth"], {"standard", "deep"})
            self.assertTrue(row["upgrade_deferred"])
        self.assertEqual(constrained["summary"]["quick_nav_coverage_after_budget"], 1.0)

    def test_preview_never_writes_or_consumes_queue_state_and_queue_rotates(self):
        issuers = [_issuer("A", "A", "A Co", 0.5), _issuer("B", "B", "B Co", 0.5)]
        state_path = self.root / "state.json"
        preview = self.plan(issuers, mode="standard", budget_eur=0.05, state_path=state_path, preview=True)
        self.assertFalse(state_path.exists())
        self.assertEqual(preview["summary"]["budget_deferred_count"], 2)
        self.assertTrue(preview["summary"]["queue_sequence"] >= 1)
        first = self.plan(issuers, mode="standard", budget_eur=0.05, state_path=state_path)
        saved = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(len(saved["queue"]), 2)
        queue_before = {key: dict(value) for key, value in saved["queue"].items()}
        second = build_research_plan(issuers, analyses_dir=self.analyses, cache_root=self.cache, as_of=AS_OF, mode="standard", budget_eur=0.05, model="gpt-6.1-terra", resume_state=saved)
        rows = {row["issuer_id"]: row for row in second["issuers"]}
        for issuer_id, entry in queue_before.items():
            self.assertEqual(rows[issuer_id]["first_deferred_seq"], entry["first_deferred_seq"])
            self.assertGreater(rows[issuer_id]["deferral_count"], entry["deferral_count"])
        self.assertGreater(first["summary"]["queue_sequence"], 0)

    def test_successful_target_met_execution_removes_queue_entry(self):
        issuers = [_issuer("A", "A", "A Co", 0.5)]
        state_path = self.root / "state.json"
        state_path.write_text(json.dumps({"schema": "portfolio_research_resume_v1", "queue": {"A": {"first_deferred_seq": 1, "first_deferred_at": "2026-12-20", "deferral_count": 2}}, "queue_sequence": 1}), encoding="utf-8")
        plan = self.plan(issuers, mode="standard", budget_eur=3.0, state_path=state_path)

        def acquire(_stub):
            return {"analysis": _quick_doc("A", with_broader=True), "source": "live_analysis", "auto_analyzed": True, "limitation": None}

        result = execute_research_plan(plan, offline=False, acquire_fn=acquire, cache_root=self.cache, analyses_dir=self.analyses, as_of=AS_OF, budget_eur=3.0, state_path=state_path, resume_state=json.loads(state_path.read_text(encoding="utf-8")))
        self.assertEqual(result["issuers"][0]["coverage_status"], "target_met")
        saved = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertNotIn("A", saved["queue"])


    def test_non_eligible_positions_are_reported_and_stale_queue_entries_pruned(self):
        issuers = [
            _issuer("EQ", "EQ", "Equity Co", 0.8),
            {"issuer_id": "CASH", "ticker": "EUR", "symbol": "EUR", "name": "Cash", "asset_class": "cash", "research_eligible": False, "nav_weight": 0.2, "non_research_reason": "cash"},
        ]
        state = {"schema": "portfolio_research_resume_v1", "queue": {"STALE": {"first_deferred_seq": 1, "first_deferred_at": "2026-12-01", "deferral_count": 1}}, "queue_sequence": 1}
        plan = self.plan(issuers, mode="standard", budget_eur=0.0001, resume_state=state)
        self.assertEqual([row["issuer_id"] for row in plan["non_eligible"]], ["CASH"])
        self.assertEqual(plan["non_eligible"][0]["reason"], "cash")
        self.assertNotIn("STALE", plan["queue"])
        self.assertNotIn("STALE", plan["resume_state"]["queue"])

    def test_cached_only_deferred_row_keeps_coverage_action(self):
        plan = self.plan([_issuer("A", "A", "A Co", 1.0)], mode="cached_only", budget_eur=0.0)
        result = execute_research_plan(plan, offline=True, cache_root=self.cache, analyses_dir=self.analyses, as_of=AS_OF)
        row = result["issuers"][0]
        self.assertEqual(row["status"], "deferred_cached_only")
        self.assertEqual(row["coverage_action"], "first_analysis")
        self.assertEqual(row["next_action"], "resolve_acquisition_failure")


class VolumeSignalTests(unittest.TestCase):
    def issuer(self):
        return {"issuer_id": "TST", "ticker": "TST", "canonical_ticker": "TST", "listings": [{"listing_id": "LST1", "symbol": "TST", "exchange": "XPAR"}]}

    def test_latest_volume_uses_one_listing_and_prior_20_session_median(self):
        from datetime import date, timedelta

        start = date(2026, 12, 8)
        rows = []
        for index in range(21):
            day = (start + timedelta(days=index)).isoformat()
            rows.append({"date": day, "close": 10.0 + index * 0.01, "volume": 100.0 if index < 20 else 250.0, "source": "yahoo"})
        market = {"prices": {"LST1": rows}}
        signal = volume_signal(market, self.issuer(), as_of=AS_OF)
        self.assertTrue(signal["available"])
        self.assertTrue(signal["volume_spike"])
        self.assertEqual(signal["listing_id"], "LST1")
        self.assertAlmostEqual(signal["relative_volume"], 2.5)
        self.assertEqual(signal["observations"], 20)

    def test_volume_is_not_available_when_history_is_stale_or_unidentified(self):
        rows = [{"date": f"2026-10-{day:02d}", "close": 10.0, "volume": 100.0} for day in range(1, 22)]
        stale = volume_signal({"prices": {"TST": rows}}, self.issuer(), as_of=AS_OF)
        self.assertFalse(stale["available"])
        self.assertIn("stale_or_partial", stale["missing_reason"])
        missing = volume_signal(None, self.issuer(), as_of=AS_OF)
        self.assertFalse(missing["available"])
        self.assertEqual(missing["missing_reason"], "no_market_data")


class MarketVolumeRetentionTests(unittest.TestCase):
    def test_chart_parser_preserves_volume_and_price_only_series(self):
        from invest.brokers.market_data_acquire import parse_chart

        payload = {
            "chart": {
                "result": [
                    {
                        "meta": {"currency": "USD", "longName": "Test Co", "shortName": "Test", "instrumentType": "EQUITY", "exchangeName": "NMS"},
                        "timestamp": [1764547200, 1764633600],
                        "indicators": {
                            "quote": [{"close": [10.0, 10.5], "volume": [1000, 2500]}],
                            "adjclose": [{"adjclose": [10.0, 10.5]}],
                        },
                    }
                ]
            }
        }
        parsed = parse_chart(json.dumps(payload).encode("utf-8"))
        self.assertEqual(parsed["volume"], [1000.0, 2500.0])
        price_only = {"chart": {"result": [{**payload["chart"]["result"][0], "indicators": {"quote": [{"close": [10.0, 10.5]}], "adjclose": [{"adjclose": [10.0, 10.5]}]}}]}}
        self.assertNotIn("volume", parse_chart(json.dumps(price_only).encode("utf-8")))

    def test_normalizer_preserves_volume_without_synthesizing_missing(self):
        from invest.portfolio.risk_market import normalize_market_data

        normalized = normalize_market_data(
            {"prices": {"TST": [{"date": "2026-12-28", "close": 10.5, "volume": 2500}, {"date": "2026-12-29", "close": 10.6}]}}
        )
        rows = normalized["prices"]["TST"]
        self.assertEqual(rows[0]["volume"], 2500.0)
        self.assertNotIn("volume", rows[1])


class DeepDependencyHelperTests(unittest.TestCase):
    def test_root_analysis_traces_distinct_roots_convergence_and_cumulative_lag(self):
        from types import SimpleNamespace

        from invest.analysis.dependencies import _dependency_root_analysis

        edges = [
            SimpleNamespace(edge_id="e1", cause_id="ROOT_A", effect_id="FACTOR_X", lag_periods=1, overlap_group="energy"),
            SimpleNamespace(edge_id="e2", cause_id="ROOT_B", effect_id="FACTOR_X", lag_periods=2, overlap_group="energy"),
            SimpleNamespace(edge_id="e3", cause_id="FACTOR_X", effect_id="COMPANY", lag_periods=1, overlap_group=None),
        ]
        analysis = _dependency_root_analysis(edges)
        self.assertEqual(analysis["e3"]["originating_cause_ids"], ["ROOT_A", "ROOT_B"])
        self.assertEqual(analysis["e3"]["convergence_roots"], ["ROOT_A", "ROOT_B"])
        self.assertEqual(analysis["e3"]["max_cumulative_lag_periods"], 3)
        self.assertIn("ROOT_A -> FACTOR_X -> COMPANY", analysis["e3"]["root_paths"])

    def test_cycle_guard_rejects_closing_edge(self):
        from types import SimpleNamespace

        from invest.dependencies.graph import would_create_cycle

        existing = [
            SimpleNamespace(cause_id="A", effect_id="B"),
            SimpleNamespace(cause_id="B", effect_id="C"),
        ]
        self.assertTrue(would_create_cycle(existing, "C", "A"))
        self.assertFalse(would_create_cycle(existing, "D", "C"))


class CachedSignalCollectionTests(unittest.TestCase):
    def test_cached_event_bundle_is_reused_without_duplicate_online_prescan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / "cache"
            analyses = root / "analyses"
            events = root / "events"
            analyses.mkdir()
            events.mkdir()
            (events / "newv_news_acquisition.json").write_text(
                json.dumps(
                    {
                        "schema": "m7_5_4b_news_acquisition_command_v1",
                        "as_of": AS_OF,
                        "source_acquisition": {
                            "as_of": AS_OF,
                            "items": [{"title": "Material verified event", "published": "2026-12-28", "publisher": "Issuer", "url": "https://example.invalid/news"}],
                            "summary": {"acquisition_performed": True},
                        },
                    }
                ),
                encoding="utf-8",
            )
            issuer = {"issuer_id": "NEWV", "ticker": "NEWV", "canonical_ticker": "NEWV", "name": "News Volume Co", "research_eligible": True}
            with patch("invest.analysis.news.assess_news_evidence", return_value={"events": [_event("EV10", when="2026-12-28")]}), patch("invest.portfolio.research_signals.prescan_news_signal", side_effect=AssertionError("cached event bundle must prevent a duplicate scan")):
                context, _cursor = collect_priority_context(
                    [issuer],
                    market_data={},
                    as_of=AS_OF,
                    cache_root=cache,
                    analyses_dir=analyses,
                    event_cache_dir=events,
                    http=object(),
                    offline=False,
                    depth_mode="auto",
                    max_event_scan=5,
                )
        signal = context["news_by_issuer"]["NEWV"]
        self.assertEqual(signal["source"], "cached_event_bundle")
        self.assertTrue(signal["verified_material"])

    def test_collector_reads_cached_news_and_volume_before_planning(self):
        from datetime import date, timedelta

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / "cache"
            analyses = root / "analyses"
            analyses.mkdir()
            doc = _quick_doc("NEWV", with_broader=True, news_events=[_event("EV9", when="2026-12-28")])
            target = cache / "newv" / "analysis.json"
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps(doc), encoding="utf-8")
            start = date(2026, 12, 8)
            rows = [{"date": (start + timedelta(days=index)).isoformat(), "close": 10.0 + index * 0.01, "volume": 100.0 if index < 20 else 300.0} for index in range(21)]
            issuer = {
                "issuer_id": "NEWV",
                "ticker": "NEWV",
                "canonical_ticker": "NEWV",
                "name": "News Volume Co",
                "research_eligible": True,
                "listings": [{"listing_id": "NEWV", "symbol": "NEWV", "exchange": "XNYS"}],
            }
            context, cursor = collect_priority_context(
                [issuer],
                market_data={"prices": {"NEWV": rows}},
                as_of=AS_OF,
                cache_root=cache,
                analyses_dir=analyses,
                offline=True,
            )
        self.assertEqual(cursor, 0)
        self.assertTrue(context["news_by_issuer"]["NEWV"]["verified_material"])
        self.assertTrue(context["volume_by_issuer"]["NEWV"]["volume_spike"])
        self.assertEqual(context["volume_by_issuer"]["NEWV"]["relative_volume"], 3.0)


class DeepDependencyExpansionTests(unittest.TestCase):
    def test_deep_expansion_uses_discovery_then_deterministic_estimator_and_records_stop_reason(self):
        from types import SimpleNamespace

        from invest.analysis.dependencies import _expand_deep_dependency_chain

        class FakeClient:
            budget_eur = 1.0

            def usage_summary(self):
                return {"estimated_cost_eur": 0.1}

        class FakeRegistry:
            def factor_ids(self):
                return ["F1"]

            def latest(self, _factor_id):
                return SimpleNamespace(kind="forecast", value=5.0)

            def factor(self, factor_id):
                return SimpleNamespace(name=factor_id, unit="index")

        class FakeEstimator:
            def __init__(self):
                self.calls = 0

            def estimate_many(self, _company, proposals):
                self.calls += len(proposals)
                edge = SimpleNamespace(
                    edge_id="deep_discovered",
                    cause_id="F2",
                    effect_id="F1",
                    financial_line="operating_profit",
                    estimation_method="E_explicit_assumption_range",
                    evidence_class="assumption_range",
                    basis_label="deep_discovery_assumption_range",
                    source="ai_discovery",
                    supporting_evidence_ids=["E1"],
                    estimation_limitations=["bounded range"],
                    lag_periods=1,
                    overlap_group=None,
                )
                return {"accepted": [SimpleNamespace(edge=edge)], "rejected": []}

        legacy_edge = SimpleNamespace(
            edge_id="base_edge",
            cause_id="F1",
            effect_id="testco.revenue",
            financial_line="revenue",
            sensitivity={"base": 10.0},
            lag_periods=0,
        )
        company = SimpleNamespace(company_id="testco", name="Test Co", unit="USD_m", evidence=[{"evidence_id": "E1", "text": "Higher demand raises sales."}], financial_estimates={})
        discovered_edge = SimpleNamespace(
            status="validated_ai",
            edge_id="disc_1",
            cause_id="F2",
            effect_id="F1",
            supporting_evidence_ids=["E1"],
            sensitivity={"base": 2.0, "low": 1.0, "high": 3.0, "unit": "index"},
            effect_unit="index",
            factor_unit="index",
            financial_line="operating_profit",
            mechanism="Higher upstream price increases operating cost.",
            direction=-1,
            confidence="medium",
        )
        discovery = SimpleNamespace(
            graph=SimpleNamespace(edges=[discovered_edge]),
            stop_reasons=[{"reason": "depth_limit", "node_id": "F2"}],
            unresolved=[],
            ai_mode="live",
            ai_calls=2,
            usage={"calls": 2},
            factor_proposals=[],
        )
        fake_engine = SimpleNamespace(discover_company=lambda _company, _seeds: discovery)
        accepted_result = {"accepted": [SimpleNamespace(edge=legacy_edge)]}
        estimator = FakeEstimator()
        with patch("invest.analysis.dependencies.DependencyDiscoveryEngine", return_value=fake_engine) as engine_cls:
            review = _expand_deep_dependency_chain(
                company=company,
                company_id="testco",
                registry=FakeRegistry(),
                estimator=estimator,
                accepted_result=accepted_result,
                ai_client=FakeClient(),
                evidence_by_id={"E1": {"evidence_id": "E1"}},
                depth="deep",
            )
        self.assertTrue(review["performed"])
        self.assertEqual(review["seeds"], ["F1"])
        self.assertEqual(review["discovered_edges"], 1)
        self.assertEqual(review["validated_live_edges"], 1)
        self.assertEqual(review["stopping_reasons"], [{"reason": "depth_limit", "node_id": "F2"}])
        self.assertEqual(estimator.calls, 1)
        self.assertEqual(len(accepted_result["accepted"]), 2)
        config = engine_cls.call_args.kwargs["config"]
        self.assertEqual(config.max_depth, 2)
        self.assertLessEqual(config.max_cost_eur, 0.5)
        not_deep = _expand_deep_dependency_chain(
            company=company,
            company_id="testco",
            registry=FakeRegistry(),
            estimator=estimator,
            accepted_result={"accepted": []},
            ai_client=FakeClient(),
            evidence_by_id={"E1": {"evidence_id": "E1"}},
            depth="standard",
        )
        self.assertFalse(not_deep["performed"])


class PrescanRotationTests(unittest.TestCase):
    def test_bounded_prescan_rotates_incomplete_candidates_without_repeating_finished_issuers(self):
        issuers = [_issuer(f"I{index}", f"I{index}", f"Issuer {index} Co", 0.1) for index in range(5)]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "analyses").mkdir()
            calls: list[str] = []

            def fake_scan(issuer, **kwargs):
                calls.append(issuer["issuer_id"])
                return {"available": True, "provider_queried": True, "verified_material": False, "unresolved_material": False, "material_events": [], "missing_reason": None}

            with patch("invest.portfolio.research_signals.prescan_news_signal", side_effect=fake_scan):
                context_one, cursor_one = collect_priority_context(
                    issuers,
                    market_data={},
                    as_of=AS_OF,
                    cache_root=root / "cache",
                    analyses_dir=root / "analyses",
                    http=object(),
                    offline=False,
                    depth_mode="auto",
                    max_event_scan=2,
                    scan_cursor=0,
                )
                first_calls = list(calls)
                calls.clear()
                context_two, cursor_two = collect_priority_context(
                    issuers,
                    market_data={},
                    as_of=AS_OF,
                    cache_root=root / "cache",
                    analyses_dir=root / "analyses",
                    existing_context={"news_by_issuer": context_one["news_by_issuer"]},
                    http=object(),
                    offline=False,
                    depth_mode="auto",
                    max_event_scan=2,
                    scan_cursor=cursor_one,
                )
            self.assertEqual(len(first_calls), 2)
            self.assertEqual(len(calls), 2)
            self.assertFalse(set(first_calls) & set(calls))
            self.assertGreater(cursor_one, 0)
            self.assertGreaterEqual(cursor_two, 0)
            self.assertEqual(len(context_two["news_by_issuer"]), 4)


if __name__ == "__main__":
    unittest.main()
