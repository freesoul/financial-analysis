"""Milestone 7.4 WP4/WP2 tests: offline cache discovery + research orchestration (offline)."""

# pylint: disable=missing-class-docstring,missing-function-docstring,import-outside-toplevel

from __future__ import annotations

import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from invest.portfolio.research_orchestration import (
    build_research_plan,
    execute_research_plan,
    load_research_state,
)
from invest.redflags.portfolio_service import _acquire_analyses, _analysis_from_cache_root, _AnalysisLibrary, _load_analysis_file, _persist_analysis_atomic

AS_OF = "2026-03-31"
FRESH = "2026-03-01T00:00:00Z"
STALE = "2025-01-01T00:00:00Z"


def _analysis(ticker, name, *, as_of=FRESH, isin=None, cik="111111", company_id=None, depth="standard", **extra):
    document = {
        "ticker": ticker,
        "as_of": as_of,
        "identity": {
            "ticker": ticker,
            "tickers": [ticker],
            "name": name,
            "cik": cik,
            "company_id": company_id or f"{ticker.lower()}_inc",
            "isin": isin,
        },
        "market": {"ticker": ticker, "company_name": name, "isin": isin, "cik": cik},
        "financial_package": {"company_inputs": {"ticker": ticker, "entity_name": name, "facts": {"revenue": 1}}},
        "research": {"red_flags": {"status": "assessed", "items": []}, "management_and_governance": {"present": True}, "management_guidance_and_accuracy": {"present": True}},
        "valuation": {"value": 1},
        "peers": [{"present": True}],
        "dependencies": [{"present": True}],
        "red_flags": {"items": []},
        "research_depth": depth,
    }
    document.update(extra)
    return document


def _write(path: Path, document) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _issuer(issuer_id, ticker, name, weight, **extra):
    row = {
        "issuer_id": issuer_id,
        "ticker": ticker,
        "symbol": ticker,
        "name": name,
        "issuer_name": name,
        "asset_class": "equity",
        "research_eligible": True,
        "nav_weight": weight,
    }
    row.update(extra)
    return row


class _Env:
    """Temp analyses_dir + cache_root with cleanup."""

    def __init__(self, case: unittest.TestCase):
        tmp = TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.analyses = self.root / "analyses"
        self.cache = self.root / "cache" / "analyze"
        self.analyses.mkdir(parents=True)
        self.cache.mkdir(parents=True)

    def library(self):
        return _AnalysisLibrary(self.analyses, cache_root=self.cache)

    def plan(self, issuers, **kwargs):
        kwargs.setdefault("cache_root", self.cache)
        kwargs.setdefault("analyses_dir", self.analyses)
        kwargs.setdefault("as_of", AS_OF)
        kwargs.setdefault("base_currency", "EUR")
        return build_research_plan(issuers, **kwargs)


class CacheDiscoveryTests(unittest.TestCase):
    def test_wrapper_export_unwrapped(self):
        env = _Env(self)
        wrapped = {"results": [_analysis("ADBE", "Adobe Inc.")], "tickers": ["ADBE"], "mode": "multi"}
        _write(env.analyses / "ADBE.json", wrapped)
        loaded = _load_analysis_file(env.analyses / "ADBE.json")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["ticker"], "ADBE")
        result = env.library().lookup({"ticker": "ADBE", "name": "Different Broker Name"})
        self.assertEqual(result["cache_match_basis"], "ticker")
        self.assertEqual(result["schema_status"], "compatible")
        self.assertEqual(result["analysis"]["ticker"], "ADBE")

    def test_cache_root_matching_by_ticker_name_and_isin(self):
        env = _Env(self)
        _write(env.cache / "tsm" / "analysis.json", _analysis("TSM", "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD", isin="TW0002330008", cik="22222"))
        lib = env.library()
        by_ticker = lib.lookup({"ticker": "TSM", "name": "Broker Label"})
        self.assertEqual(by_ticker["cache_match_basis"], "ticker")
        self.assertIsNotNone(by_ticker["analysis"])
        by_name = lib.lookup({"ticker": "TSFA", "name": "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD"})
        self.assertEqual(by_name["cache_match_basis"], "exact_name")
        by_isin = lib.lookup({"ticker": "TSFA.F", "name": "Taiwan Semi DE Listing", "isin": "TW0002330008"})
        self.assertEqual(by_isin["cache_match_basis"], "isin")
        direct, path = _analysis_from_cache_root(env.cache, "TSM")
        self.assertIsNotNone(direct)
        self.assertTrue(str(path).endswith("analysis.json"))
        direct_name, _ = _analysis_from_cache_root(env.cache, "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD")
        self.assertEqual(direct_name["ticker"], "TSM")

    def test_fuzzy_match_requires_strong_unique_candidate(self):
        env = _Env(self)
        _write(env.cache / "nflx" / "analysis.json", _analysis("NFLX", "Netflix Streaming", cik="22222"))
        # Normalized exact names differ ("netflix" vs "netflix streaming") but the
        # distinctive-token overlap is total with a unique strong candidate.
        fuzzy = env.library().lookup({"ticker": "WRONGX", "name": "Netflix"})
        self.assertEqual(fuzzy["cache_match_basis"], "fuzzy_name")
        self.assertIsNotNone(fuzzy["analysis"])

    def test_fuzzy_ambiguous_and_weak_names_rejected(self):
        env = _Env(self)
        _write(env.analyses / "alpha.json", _analysis("ALPH", "Alpha Technologies Inc", cik="1"))
        _write(env.analyses / "beta.json", _analysis("BETA", "Beta Technologies Inc", cik="2"))
        _write(env.analyses / "acme.json", _analysis("ACME", "Acme Corp", cik="3"))
        lib = env.library()
        ambiguous = lib.lookup({"ticker": "WRONGY", "name": "Global Technologies"})
        self.assertIsNone(ambiguous["analysis"])
        self.assertEqual(ambiguous["reason_code"], "ambiguous_name")
        weak = lib.lookup({"ticker": "WRONGZ", "name": "Acme Rocket Science Widgets"})
        self.assertIsNone(weak["analysis"])

    def test_fuzzy_never_matches_funds(self):
        env = _Env(self)
        _write(env.analyses / "spgi.json", _analysis("SPGI", "S&P Global Inc", cik="9"))
        result = env.library().lookup({"ticker": "SPYX", "name": "SPDR S&P 500 ETF Trust", "asset_class": "other", "instrument_type": "ETF"})
        self.assertIsNone(result["analysis"])

    def test_legacy_incompatible_and_superseded_rejected_explicitly(self):
        env = _Env(self)
        legacy = _analysis("LEG", "Legacy Co", schema_version="legacy-1")
        _write(env.analyses / "leg.json", legacy)
        broken = _analysis("BRK", "Broken Co", cik="5")
        del broken["market"]
        del broken["financial_package"]
        _write(env.analyses / "brk.json", broken)
        superseded = _analysis("SUP", "Superseded Co", cik="6", superseded=True)
        _write(env.analyses / "sup.json", superseded)
        lib = env.library()
        self.assertEqual(lib.lookup({"ticker": "LEG"})["reason_code"], "legacy_schema")
        self.assertEqual(lib.lookup({"ticker": "BRK"})["reason_code"], "incompatible_schema")
        self.assertEqual(lib.lookup({"ticker": "SUP"})["reason_code"], "superseded")
        outcomes = _acquire_analyses(
            [{"issuer_id": "LEG", "ticker": "LEG", "name": "Legacy Co", "asset_class": "equity"}],
            analyses_dir=env.analyses,
            cache_root=env.cache,
            as_of_text=AS_OF,
            offline=True,
            ai_client=None,
            budget_eur=0.0,
            skip_governance=True,
            max_workers=1,
        )
        outcome = outcomes["LEG"]
        self.assertIsNone(outcome["analysis"])
        self.assertEqual(outcome["rejection_reason"], "legacy_schema")
        self.assertIn("legacy_schema", outcome["limitation"])

    def test_point_in_time_refusal(self):
        env = _Env(self)
        _write(env.cache / "fut" / "analysis.json", _analysis("FUT", "Future Co", as_of="2026-06-01T00:00:00Z", cik="7"))
        lib = env.library()
        from invest.redflags.portfolio_service import _as_datetime

        result = lib.lookup({"ticker": "FUT"}, as_of_dt=_as_datetime(AS_OF))
        self.assertIsNone(result["analysis"])
        self.assertEqual(result["reason_code"], "point_in_time_refused")
        outcomes = _acquire_analyses(
            [{"issuer_id": "FUT", "ticker": "FUT", "name": "Future Co", "asset_class": "equity"}],
            analyses_dir=env.analyses,
            cache_root=env.cache,
            as_of_text=AS_OF,
            offline=True,
            ai_client=None,
            budget_eur=0.0,
            skip_governance=True,
            max_workers=1,
        )
        self.assertIsNone(outcomes["FUT"]["analysis"])
        self.assertIn("point_in_time_refused", outcomes["FUT"]["limitation"])


class ResearchPlanTests(unittest.TestCase):
    def test_stale_detection_and_planned_refresh(self):
        env = _Env(self)
        _write(env.cache / "old" / "analysis.json", _analysis("OLD", "Old Co", as_of=STALE, cik="8"))
        plan = env.plan([_issuer("OLD", "OLD", "Old Co", 1.0)])
        row = plan["issuers"][0]
        self.assertEqual(row["cache_status"], "available_stale")
        self.assertTrue(row["needs_refresh"])
        self.assertIn(row["planned_depth"], {"quick", "standard", "deep"})

    def test_duplicate_issuers_deduplicated(self):
        env = _Env(self)
        rows = [
            _issuer("ACME", "ACME", "Acme Inc", 0.6),
            _issuer("ACME-ALT", "ACME.US", "Acme Corporation", 0.4),
        ]
        plan = env.plan(rows)
        self.assertEqual(plan["summary"]["unique_issuers"], 1)
        self.assertEqual(len(plan["issuers"]), 1)
        self.assertEqual(plan["issuers"][0]["position_count"], 2)

    def test_small_concentrated_risk_outranks_large_understood_holding(self):
        env = _Env(self)
        _write(env.cache / "big" / "analysis.json", _analysis("BIG", "Big Understood Co", cik="10"))
        issuers = [
            _issuer("BIG", "BIG", "Big Understood Co", 0.40),
            _issuer("SMALL", "SMALL", "Small Risky Co", 0.02),
        ]
        context = {
            "risk_contributions": {"SMALL": 0.9},
            "severity_by_issuer": {"SMALL": "critical"},
            "recent_material_events": ["SMALL"],
            "decision_impact_by_issuer": {"SMALL": 1.0},
        }
        plan = env.plan(issuers, priority_context=context)
        self.assertEqual(plan["issuers"][0]["issuer_id"], "SMALL")
        self.assertGreater(plan["issuers"][0]["priority_score"], plan["issuers"][1]["priority_score"])
        big = plan["issuers"][1]
        self.assertEqual(big["planned_depth"], "cached")
        self.assertIn("high portfolio risk contribution", " ".join(plan["issuers"][0]["priority_reasons"]))
        json.dumps(plan)  # JSON-serializable

    def test_auto_depth_escalation(self):
        env = _Env(self)
        issuers = [
            _issuer("TINY", "TINY", "Tiny Co", 0.005),
            _issuer("MID", "MID", "Mid Co", 0.05),
            _issuer("HUGE", "HUGE", "Huge Co", 0.90),
        ]
        plan = env.plan(issuers, priority_context={"severity_by_issuer": {"HUGE": "critical"}})
        by_id = {row["issuer_id"]: row for row in plan["issuers"]}
        self.assertEqual(by_id["TINY"]["planned_depth"], "quick")
        self.assertEqual(by_id["MID"]["planned_depth"], "standard")
        self.assertEqual(by_id["HUGE"]["planned_depth"], "deep")
        estimates = {row["issuer_id"]: row["estimated"]["cost_eur"] for row in plan["issuers"]}
        self.assertLess(estimates["TINY"], estimates["MID"])
        self.assertLess(estimates["MID"], estimates["HUGE"])
        self.assertGreater(plan["summary"]["expected_nav_coverage_improvement"], 0.9)

    def test_refresh_subset_only_requested_issuer(self):
        env = _Env(self)
        _write(env.cache / "aaa" / "analysis.json", _analysis("AAA", "A Co", cik="11"))
        _write(env.cache / "bbb" / "analysis.json", _analysis("BBB", "B Co", cik="12"))
        plan = env.plan([_issuer("AAA", "AAA", "A Co", 0.5), _issuer("BBB", "BBB", "B Co", 0.5)], refresh_tickers=["AAA"])
        by_id = {row["issuer_id"]: row for row in plan["issuers"]}
        self.assertTrue(by_id["AAA"]["refresh_selected"])
        self.assertIn(by_id["AAA"]["planned_depth"], {"quick", "standard", "deep"})
        self.assertEqual(by_id["BBB"]["planned_depth"], "cached")


class ExecutePlanTests(unittest.TestCase):
    def _missing_plan(self, env, tickers=("ONE", "TWO", "THR"), budget=100.0):
        issuers = [_issuer(t, t, f"{t} Co", 1.0 / len(tickers)) for t in tickers]
        return env.plan(issuers, mode="standard", budget_eur=budget)

    def test_budget_exhaustion_preserves_successes_and_resumes(self):
        env = _Env(self)
        probe = self._missing_plan(env)
        first_cost = probe["issuers"][0]["estimated"]["cost_eur"]
        plan = self._missing_plan(env, budget=first_cost)
        calls: list[str] = []

        def fake_acquire(issuer):
            calls.append(issuer["issuer_id"])
            return {"analysis": _analysis(issuer["ticker"], issuer["name"]), "source": "live_analysis", "auto_analyzed": True, "governance": None, "limitation": None}

        state_path = env.root / "private" / "resume.json"
        result = execute_research_plan(plan, offline=False, acquire_fn=fake_acquire, cache_root=env.cache, analyses_dir=env.analyses, state_path=state_path)
        self.assertEqual(result["status"], "budget_exhausted")
        self.assertEqual(len(calls), 1)
        self.assertEqual(sum(1 for row in result["issuers"] if row["status"] == "researched"), 1)
        self.assertEqual(len(result["remaining_priorities"]), 2)
        self.assertIn(result["issuers"][0]["issuer_id"], result["analyses"])
        saved = load_research_state(state_path)
        self.assertIn(result["issuers"][0]["issuer_id"], saved["completed"])

        calls.clear()
        resumed = execute_research_plan(plan, offline=False, acquire_fn=fake_acquire, cache_root=env.cache, analyses_dir=env.analyses, resume_state=saved)
        # Resume state is a lookup hint only; the fake acquisition did not persist an
        # artifact to the cache, so the missing result is requeued instead of skipped.
        self.assertEqual(resumed["issuers"][0]["status"], "researched")
        self.assertIn(result["issuers"][0]["issuer_id"], calls)

    def test_offline_execution_never_calls_acquisition_or_ai(self):
        env = _Env(self)
        _write(env.cache / "hit" / "analysis.json", _analysis("HIT", "Hit Co", cik="13"))
        plan = env.plan([_issuer("HIT", "HIT", "Hit Co", 0.5), _issuer("MISS", "MISS", "Miss Co", 0.5)])

        def forbidden_acquire(issuer):  # pragma: no cover - must never run offline
            raise AssertionError("offline execution must not acquire research")

        class ExplodingAI:
            def __getattr__(self, name):  # pragma: no cover - must never run offline
                raise AssertionError("offline execution must not call AI")

        result = execute_research_plan(plan, offline=True, acquire_fn=forbidden_acquire, ai_client=ExplodingAI(), cache_root=env.cache, analyses_dir=env.analyses)
        by_id = {row["issuer_id"]: row for row in result["issuers"]}
        self.assertEqual(by_id["HIT"]["status"], "cached")
        self.assertEqual(by_id["MISS"]["status"], "deferred_offline")
        self.assertIn("MISS", result["analyses"] if False else result["remaining_priorities"])

    def test_per_issuer_failure_preserves_other_successes(self):
        env = _Env(self)
        plan = self._missing_plan(env, tickers=("GOOD", "BAD"), budget=100.0)

        def flaky(issuer):
            if issuer["issuer_id"] == "BAD":
                raise RuntimeError("provider unavailable")
            return {"analysis": _analysis(issuer["ticker"], issuer["name"]), "source": "live_analysis", "auto_analyzed": True, "governance": None, "limitation": None}

        result = execute_research_plan(plan, offline=False, acquire_fn=flaky, cache_root=env.cache, analyses_dir=env.analyses)
        by_id = {row["issuer_id"]: row for row in result["issuers"]}
        self.assertEqual(by_id["GOOD"]["status"], "researched")
        self.assertEqual(by_id["BAD"]["status"], "failed")
        self.assertIn("GOOD", result["analyses"])


class DeepResearchWiringTests(unittest.TestCase):
    """Budget-gated live execution must forward ai_client/depth/budget to analyze_ticker and persist."""

    @staticmethod
    def _recording_fake(calls):
        def fake(ticker, **kwargs):
            calls.append({"ticker": ticker, **kwargs})
            return _analysis(ticker, f"{ticker} Co", as_of=FRESH, depth=kwargs.get("research_depth", "standard"))

        return fake

    def test_deep_plan_calls_analyze_ticker_with_sentinel_ai_and_persists(self):
        env = _Env(self)
        sentinel = object()
        plan = env.plan([_issuer("DEEPX", "DEEPX", "Deep Co", 1.0)], mode="deep", budget_eur=100.0)
        self.assertEqual(plan["issuers"][0]["planned_depth"], "deep")
        calls: list[dict] = []
        with patch("invest.analysis.orchestrator.analyze_ticker", side_effect=self._recording_fake(calls)):
            result = execute_research_plan(plan, offline=False, ai_client=sentinel, cache_root=env.cache, analyses_dir=env.analyses)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["ticker"], "DEEPX")
        self.assertEqual(calls[0]["research_depth"], "deep")
        self.assertIs(calls[0]["ai_client"], sentinel)
        self.assertGreater(calls[0]["budget_eur"], 0.0)
        self.assertEqual(calls[0]["budget_eur"], 100.0)
        row = result["issuers"][0]
        self.assertEqual(row["status"], "researched")
        self.assertEqual(row["research_depth"], "deep")
        self.assertEqual(result["outcomes"]["DEEPX"]["research_depth"], "deep")
        persisted = env.cache / "deepx" / "analysis.json"
        self.assertTrue(persisted.exists())
        document = json.loads(persisted.read_text(encoding="utf-8"))
        self.assertEqual(document["ticker"], "DEEPX")
        self.assertEqual(document["as_of"], FRESH)
        self.assertEqual(document["research_depth"], "deep")
        # The next plan must detect the persisted analysis as cached/current.
        next_plan = env.plan([_issuer("DEEPX", "DEEPX", "Deep Co", 1.0)], mode="deep", budget_eur=100.0)
        next_row = next_plan["issuers"][0]
        self.assertEqual(next_row["cache_status"], "available_current")
        self.assertEqual(next_row["planned_depth"], "cached")

    def test_standard_and_quick_rows_forward_their_depth(self):
        # Standard via a normal missing-issuer plan.
        env = _Env(self)
        sentinel = object()
        plan = env.plan([_issuer("STDA", "STDA", "Standard Co", 1.0)], mode="standard", budget_eur=100.0)
        self.assertEqual(plan["issuers"][0]["planned_depth"], "standard")
        calls: list[dict] = []
        with patch("invest.analysis.orchestrator.analyze_ticker", side_effect=self._recording_fake(calls)):
            result = execute_research_plan(plan, offline=False, ai_client=sentinel, cache_root=env.cache, analyses_dir=env.analyses)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["research_depth"], "standard")
        self.assertIs(calls[0]["ai_client"], sentinel)
        self.assertEqual(result["issuers"][0]["status"], "researched")
        self.assertEqual(result["issuers"][0]["research_depth"], "standard")
        self.assertTrue((env.cache / "stda" / "analysis.json").exists())

        # Quick via an explicit per-row planned depth in a hand-built plan.
        env2 = _Env(self)
        calls2: list[dict] = []
        quick_plan = {
            "schema": "portfolio_research_plan_v1",
            "mode": "quick",
            "as_of": AS_OF,
            "budget_eur": 100.0,
            "issuers": [
                {
                    "issuer_id": "QUICKX",
                    "ticker": "QUICKX",
                    "symbol": "QUICKX",
                    "name": "Quick Co",
                    "planned_depth": "quick",
                    "priority_rank": 1,
                    "estimated": {"cost_eur": 0.01},
                }
            ],
        }
        with patch("invest.analysis.orchestrator.analyze_ticker", side_effect=self._recording_fake(calls2)):
            result2 = execute_research_plan(quick_plan, offline=False, ai_client=sentinel, cache_root=env2.cache, analyses_dir=env2.analyses)
        self.assertEqual(len(calls2), 1)
        self.assertEqual(calls2[0]["research_depth"], "quick")
        self.assertIs(calls2[0]["ai_client"], sentinel)
        self.assertEqual(result2["issuers"][0]["status"], "researched")
        self.assertEqual(result2["issuers"][0]["research_depth"], "quick")
        document2 = json.loads((env2.cache / "quickx" / "analysis.json").read_text(encoding="utf-8"))
        self.assertEqual(document2["ticker"], "QUICKX")
        self.assertEqual(document2["research_depth"], "quick")

    def test_cache_disappeared_after_deep_planning_keeps_deep_depth(self):
        env = _Env(self)
        sentinel = object()
        cached_path = _write(env.cache / "fallx" / "analysis.json", _analysis("FALLX", "Fall Co", cik="21"))
        plan = env.plan([_issuer("FALLX", "FALLX", "Fall Co", 1.0)], mode="deep", budget_eur=100.0)
        self.assertEqual(plan["issuers"][0]["planned_depth"], "cached")
        cached_path.unlink()
        calls: list[dict] = []
        with patch("invest.analysis.orchestrator.analyze_ticker", side_effect=self._recording_fake(calls)):
            result = execute_research_plan(plan, offline=False, ai_client=sentinel, cache_root=env.cache, analyses_dir=env.analyses)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["research_depth"], "deep")
        self.assertIs(calls[0]["ai_client"], sentinel)
        row = result["issuers"][0]
        self.assertEqual(row["status"], "researched")
        self.assertEqual(row["planned_depth"], "deep")
        self.assertEqual(row["research_depth"], "deep")
        self.assertTrue((env.cache / "fallx" / "analysis.json").exists())

    def test_needs_refresh_cached_row_runs_deep_research_via_default_path(self):
        env = _Env(self)
        sentinel = object()
        _write(env.cache / "needx" / "analysis.json", _analysis("NEEDX", "Need Co", cik="31"))
        plan = env.plan([_issuer("NEEDX", "NEEDX", "Need Co", 1.0)], mode="deep", budget_eur=100.0)
        row = plan["issuers"][0]
        self.assertEqual(row["planned_depth"], "cached")
        # Planner gap: a material partial cached row is planned for deep research.
        row["planned_depth"] = "deep"
        row["needs_refresh"] = True
        row["estimated"] = {**row["estimated"], "cost_eur": 0.01}
        calls: list[dict] = []
        with patch("invest.analysis.orchestrator.analyze_ticker", side_effect=self._recording_fake(calls)):
            result = execute_research_plan(plan, offline=False, ai_client=sentinel, cache_root=env.cache, analyses_dir=env.analyses)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["research_depth"], "deep")
        self.assertIs(calls[0]["ai_client"], sentinel)
        executed_row = result["issuers"][0]
        self.assertEqual(executed_row["status"], "researched")
        self.assertNotEqual(executed_row["status"], "cached_reused")
        self.assertEqual(executed_row["research_depth"], "deep")
        self.assertEqual(result["outcomes"]["NEEDX"]["research_depth"], "deep")

        # A cached row (planned_depth "cached") must not be force-refreshed even if
        # a stale needs_refresh flag is present on the hand-built plan row.
        env2 = _Env(self)
        _write(env2.cache / "keepc" / "analysis.json", _analysis("KEEPC", "Keep Cached Co", cik="34"))
        cached_plan = env2.plan([_issuer("KEEPC", "KEEPC", "Keep Cached Co", 1.0)], mode="deep", budget_eur=100.0)
        self.assertEqual(cached_plan["issuers"][0]["planned_depth"], "cached")
        cached_plan["issuers"][0]["needs_refresh"] = True
        calls2: list[dict] = []
        with patch("invest.analysis.orchestrator.analyze_ticker", side_effect=self._recording_fake(calls2)):
            cached_result = execute_research_plan(cached_plan, offline=False, ai_client=sentinel, cache_root=env2.cache, analyses_dir=env2.analyses)
        self.assertEqual(calls2, [])
        self.assertEqual(cached_result["issuers"][0]["status"], "cached")

    def test_cache_disappeared_fallback_cost_respects_budget(self):
        env = _Env(self)
        sentinel = object()
        cached_path = _write(env.cache / "gone" / "analysis.json", _analysis("GONE", "Gone Co", cik="35"))
        plan = env.plan([_issuer("GONE", "GONE", "Gone Co", 1.0)], mode="deep", budget_eur=100.0)
        row = plan["issuers"][0]
        self.assertEqual(row["planned_depth"], "cached")
        self.assertEqual(row["estimated"]["cost_eur"], 0.0)
        cached_path.unlink()
        calls: list[dict] = []
        with patch("invest.analysis.orchestrator.analyze_ticker", side_effect=self._recording_fake(calls)):
            result = execute_research_plan(plan, offline=False, ai_client=sentinel, cache_root=env.cache, analyses_dir=env.analyses, budget_eur=0.001)
        self.assertEqual(calls, [])
        executed_row = result["issuers"][0]
        self.assertEqual(executed_row["status"], "deferred_budget")
        self.assertEqual(executed_row["planned_depth"], "deep")
        self.assertGreater(executed_row["estimated_cost_eur"], 0.001)
        self.assertEqual(executed_row["estimated"]["cost_eur"], executed_row["estimated_cost_eur"])
        self.assertEqual(result["status"], "budget_exhausted")

    def test_newer_cached_analysis_preserved_over_older_live_analysis(self):
        env = _Env(self)
        sentinel = object()
        destination = _write(
            env.cache / "presx" / "analysis.json",
            _analysis("PRESX", "Pres Co", as_of="2026-03-20T00:00:00Z", cik="32", depth="deep", marker="newer-original"),
        )
        original_text = destination.read_text(encoding="utf-8")
        plan = env.plan([_issuer("PRESX", "PRESX", "Pres Co", 1.0)], mode="deep", budget_eur=100.0)
        row = plan["issuers"][0]
        row["planned_depth"] = "deep"
        row["needs_refresh"] = True
        row["estimated"] = {**row["estimated"], "cost_eur": 0.01}
        calls: list[dict] = []
        with patch("invest.analysis.orchestrator.analyze_ticker", side_effect=self._recording_fake(calls)):
            result = execute_research_plan(plan, offline=False, ai_client=sentinel, cache_root=env.cache, analyses_dir=env.analyses)
        # The recording fake returns an analysis dated FRESH (2026-03-01), older than the cached one.
        self.assertEqual(len(calls), 1)
        self.assertEqual(destination.read_text(encoding="utf-8"), original_text)
        document = json.loads(destination.read_text(encoding="utf-8"))
        self.assertEqual(document["as_of"], "2026-03-20T00:00:00Z")
        self.assertEqual(document["marker"], "newer-original")
        executed_row = result["issuers"][0]
        self.assertIn("preserved newer cached analysis dated 2026-03-20", executed_row["limitation"] or "")
        self.assertIn("PRESX", result["analyses"])
        self.assertEqual(list((env.cache / "presx").glob("*.tmp")), [])

    def test_statements_only_outcome_does_not_claim_planned_deep_depth(self):
        env = _Env(self)
        sentinel = object()
        plan = env.plan([_issuer("STMTX", "STMTX", "Stmt Co", 1.0)], mode="deep", budget_eur=100.0)
        self.assertEqual(plan["issuers"][0]["planned_depth"], "deep")
        statements_analysis = _analysis("STMTX", "Stmt Co", cik="33")
        statements_analysis["mode"] = "statements_only"
        statements_analysis.pop("research_depth", None)

        class StubResolver:
            def resolve(self, key, *, name=None, symbol=None, isin=None, exchange=None):
                return {"resolved": True, "cik": "123456", "ticker": "STMTX", "name": "Stmt Co", "source": "stub"}

        analyze_calls: list[dict] = []
        with (
            patch(
                "invest.redflags.international_acquisition.acquire_statements_only",
                return_value={"analysis": statements_analysis, "source": "sec_statements", "partial": True},
            ) as acquire_mock,
            patch("invest.redflags.portfolio_service._issuer_http", return_value=object()),
            patch("invest.analysis.orchestrator.analyze_ticker", side_effect=self._recording_fake(analyze_calls)),
        ):
            result = execute_research_plan(
                plan,
                offline=False,
                ai_client=sentinel,
                cache_root=env.cache,
                analyses_dir=env.analyses,
                issuer_resolver=StubResolver(),
            )
        self.assertEqual(acquire_mock.call_count, 1)
        self.assertEqual(analyze_calls, [])
        executed_row = result["issuers"][0]
        self.assertEqual(executed_row["status"], "researched")
        self.assertIsNone(executed_row["research_depth"])
        self.assertEqual(executed_row.get("acquisition_kind"), "statements_only")
        self.assertIsNone(result["outcomes"]["STMTX"]["research_depth"])
        self.assertEqual(result["outcomes"]["STMTX"].get("acquisition_kind"), "statements_only")

    def test_persistence_failure_leaves_no_temp_files(self):
        env = _Env(self)
        sentinel = object()
        (env.cache / "tmpfail" / "analysis.json").mkdir(parents=True)
        plan = env.plan([_issuer("TMPFAIL", "TMPFAIL", "Tmp Fail Co", 1.0)], mode="deep", budget_eur=100.0)
        calls: list[dict] = []
        with patch("invest.analysis.orchestrator.analyze_ticker", side_effect=self._recording_fake(calls)):
            result = execute_research_plan(plan, offline=False, ai_client=sentinel, cache_root=env.cache, analyses_dir=env.analyses)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["issuers"][0]["status"], "researched")
        self.assertIn("failed to persist analysis cache", result["issuers"][0]["limitation"] or "")
        self.assertEqual(list((env.cache / "tmpfail").glob("*.tmp")), [])

    def test_concurrent_persistence_preserves_newer_analysis(self):
        env = _Env(self)
        target = env.cache / "conc"
        target.mkdir(parents=True)
        older = _analysis("CONC", "Conc Co", as_of="2026-03-01T00:00:00Z", cik="36", marker="older")
        newer = _analysis("CONC", "Conc Co", as_of="2026-03-20T00:00:00Z", cik="36", marker="newer")
        entered = threading.Event()
        release = threading.Event()
        newer_started = threading.Event()
        results: dict[str, str | None] = {}

        def fake_report(document):
            if isinstance(document, dict) and document.get("marker") == "older":
                # Older writer is inside the persistence critical section (holding
                # the per-destination lock) before it replaces the destination.
                entered.set()
                release.wait(timeout=5)
            return json.dumps(document)

        def run(name, document):
            if name == "newer":
                newer_started.set()
            results[name] = _persist_analysis_atomic(target, document)

        older_thread = threading.Thread(target=run, args=("older", older), daemon=True)
        newer_thread = threading.Thread(target=run, args=("newer", newer), daemon=True)
        with patch("invest.redflags.portfolio_service.report_to_json", side_effect=fake_report):
            older_thread.start()
            self.assertTrue(entered.wait(timeout=5), "older writer never entered the persistence critical section")
            newer_thread.start()
            self.assertTrue(newer_started.wait(timeout=5))
            release.set()
            older_thread.join(timeout=5)
            newer_thread.join(timeout=5)
        self.assertFalse(older_thread.is_alive())
        self.assertFalse(newer_thread.is_alive())
        self.assertEqual(results, {"older": None, "newer": None})
        document = json.loads((target / "analysis.json").read_text(encoding="utf-8"))
        self.assertEqual(document["marker"], "newer")
        self.assertEqual(document["as_of"], "2026-03-20T00:00:00Z")
        self.assertEqual(list(target.glob("*.tmp")), [])

    def test_resume_preserves_explicit_statements_only_none_depth_from_validated_artifact(self):
        for prior_status in ("researched", "acquired"):
            with self.subTest(prior_status=prior_status):
                env = _Env(self)
                statements = _analysis("STMTX", "Stmt Co", cik="403")
                statements.update(
                    {
                        "mode": "statements_only",
                        "research": {},
                        "valuation": {},
                        "red_flags": {},
                        "peers": {},
                        "dependencies": {},
                    }
                )
                statements.pop("research_depth", None)
                _write(env.cache / "STMTX" / "analysis.json", statements)
                plan = {
                    "schema": "portfolio_research_plan_v1",
                    "mode": "deep",
                    "as_of": AS_OF,
                    "budget_eur": 100.0,
                    "issuers": [
                        {
                            "issuer_id": "STMTX",
                            "ticker": "STMTX",
                            "symbol": "STMTX",
                            "name": "Stmt Co",
                            "planned_depth": "cached",
                            "target_depth": "deep",
                            "priority_rank": 1,
                            "estimated": {"cost_eur": 0.0},
                        }
                    ],
                }
                resume_state = {
                    "schema": "portfolio_research_resume_v1",
                    "completed": {
                        "STMTX": {
                            "status": prior_status,
                            "research_depth": None,
                            "acquisition_kind": "statements_only",
                            "planned_depth": "deep",
                        }
                    },
                }
                result = execute_research_plan(
                    plan,
                    offline=True,
                    cache_root=env.cache,
                    analyses_dir=env.analyses,
                    resume_state=resume_state,
                )
                row = result["issuers"][0]
                self.assertEqual(row["status"], "cached")
                self.assertIn("STMTX", result["analyses"])
                self.assertIsNone(row["research_depth"])
                self.assertEqual(row["research_outcome"], "statements_only")
                self.assertEqual(row["coverage_status"], "uncovered")
                self.assertEqual(result["outcomes"]["STMTX"]["research_outcome"], "statements_only")

    def test_persistence_failure_keeps_analysis_with_limitation(self):
        env = _Env(self)
        sentinel = object()
        # Occupy the destination with a directory so the atomic replace must fail.
        (env.cache / "keepx" / "analysis.json").mkdir(parents=True)
        plan = env.plan([_issuer("KEEPX", "KEEPX", "Keep Co", 1.0)], mode="deep", budget_eur=100.0)
        calls: list[dict] = []
        with patch("invest.analysis.orchestrator.analyze_ticker", side_effect=self._recording_fake(calls)):
            result = execute_research_plan(plan, offline=False, ai_client=sentinel, cache_root=env.cache, analyses_dir=env.analyses)
        self.assertEqual(len(calls), 1)
        row = result["issuers"][0]
        self.assertEqual(row["status"], "researched")
        self.assertIn("KEEPX", result["analyses"])
        self.assertIn("failed to persist analysis cache", row["limitation"] or "")


if __name__ == "__main__":
    unittest.main()
