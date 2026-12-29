"""WP5 tests: shared cache/refresh decision, realistic predicted vs actual spend (offline)."""

# pylint: disable=missing-class-docstring,missing-function-docstring,import-outside-toplevel

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from invest.portfolio.research_orchestration import build_research_plan, execute_research_plan

AS_OF = "2026-03-31"
FRESH = "2026-03-01T00:00:00Z"
STALE = "2025-01-01T00:00:00Z"


def _analysis(ticker, name, *, as_of=FRESH, cik="111111", depth="standard", **extra):
    document = {
        "ticker": ticker,
        "as_of": as_of,
        "identity": {"ticker": ticker, "tickers": [ticker], "name": name, "cik": cik, "company_id": f"{ticker.lower()}_inc"},
        "market": {"ticker": ticker, "company_name": name, "cik": cik},
        "financial_package": {"company_inputs": {"ticker": ticker, "entity_name": name, "actuals": {"revenue": 1}}},
        "research": {
            "business": {"summary": "operating company"},
            "red_flags": {"status": "assessed", "items": []},
            "management_and_governance": {"present": True},
            "management_guidance_and_accuracy": {"present": True},
        },
        "valuation": {"value": 1, "base_value_per_share": 1.0},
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
    row = {"issuer_id": issuer_id, "ticker": ticker, "symbol": ticker, "name": name, "issuer_name": name, "asset_class": "equity", "research_eligible": True, "nav_weight": weight}
    row.update(extra)
    return row


class _Env:
    def __init__(self, case: unittest.TestCase):
        tmp = TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.analyses = self.root / "analyses"
        self.cache = self.root / "cache" / "analyze"
        self.analyses.mkdir(parents=True)
        self.cache.mkdir(parents=True)

    def plan(self, issuers, **kwargs):
        kwargs.setdefault("cache_root", self.cache)
        kwargs.setdefault("analyses_dir", self.analyses)
        kwargs.setdefault("as_of", AS_OF)
        kwargs.setdefault("base_currency", "EUR")
        return build_research_plan(issuers, **kwargs)

    def full_standard_cost(self, env):
        plan = env.plan([_issuer("MISS", "MISS", "Miss Co", 1.0)], mode="standard", budget_eur=100.0)
        return float(plan["issuers"][0]["estimated"]["cost_eur"])


class SharedCacheDecisionPlanTests(unittest.TestCase):
    def test_selected_refresh_is_forced_and_never_discounted(self):
        env = _Env(self)
        _write(env.cache / "aaa" / "analysis.json", _analysis("AAA", "A Co", cik="11"))
        _write(env.cache / "bbb" / "analysis.json", _analysis("BBB", "B Co", cik="12"))
        plan = env.plan([_issuer("AAA", "AAA", "A Co", 0.5), _issuer("BBB", "BBB", "B Co", 0.5)], mode="standard", budget_eur=100.0, refresh_tickers=["AAA"])
        by_id = {row["issuer_id"]: row for row in plan["issuers"]}
        full = env.full_standard_cost(env)
        self.assertEqual(by_id["AAA"]["cache_decision"]["action"], "forced_refresh")
        self.assertTrue(by_id["AAA"]["forced_refresh"])
        self.assertFalse(by_id["AAA"]["cache_decision"]["reuse_discount_eligible"])
        self.assertEqual(by_id["AAA"]["estimated"]["reuse_discount"], 0.0)
        self.assertEqual(by_id["AAA"]["estimated"]["cost_eur"], full)
        self.assertEqual(by_id["AAA"]["predicted_cost_eur"], full)
        self.assertEqual(by_id["AAA"]["spend_type"], "predicted")
        self.assertEqual(by_id["BBB"]["cache_decision"]["action"], "reuse_cached")
        self.assertEqual(by_id["BBB"]["estimated"]["cost_eur"], 0.0)
        self.assertEqual(plan["summary"]["forced_refresh_count"], 1)

    def test_stale_refresh_is_forced_and_never_discounted(self):
        env = _Env(self)
        _write(env.cache / "old" / "analysis.json", _analysis("OLD", "Old Co", as_of=STALE, cik="8"))
        plan = env.plan([_issuer("OLD", "OLD", "Old Co", 1.0)], mode="standard", budget_eur=100.0)
        row = plan["issuers"][0]
        self.assertEqual(row["cache_status"], "available_stale")
        self.assertEqual(row["cache_decision"]["action"], "forced_refresh")
        self.assertEqual(row["estimated"]["reuse_discount"], 0.0)
        self.assertEqual(row["estimated"]["cost_eur"], env.full_standard_cost(env))

    def test_event_gap_refresh_is_forced_and_never_discounted(self):
        env = _Env(self)
        _write(env.cache / "ev" / "analysis.json", _analysis("EV", "Event Co", cik="14"))
        context = {"news_by_issuer": {"EV": {"material_events": [{"event_key": "ev-1", "when": "2026-03-15"}]}}}
        plan = env.plan([_issuer("EV", "EV", "Event Co", 1.0)], mode="standard", budget_eur=100.0, priority_context=context)
        row = plan["issuers"][0]
        self.assertTrue(row["event_gap"])
        self.assertEqual(row["cache_decision"]["action"], "forced_refresh")
        self.assertEqual(row["estimated"]["reuse_discount"], 0.0)
        self.assertEqual(row["estimated"]["cost_eur"], env.full_standard_cost(env))

    def test_incremental_upgrade_is_the_only_discount_eligible_action(self):
        env = _Env(self)
        _write(
            env.cache / "up" / "analysis.json",
            _analysis(
                "UP",
                "Upgrade Co",
                cik="15",
                depth="quick",
                peers=[],
                eligibility={"point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": True},
                publication={"point_estimate_publishable": True},
            ),
        )
        plan = env.plan([_issuer("UP", "UP", "Upgrade Co", 1.0)], mode="deep", budget_eur=100.0)
        row = plan["issuers"][0]
        self.assertEqual(row["achieved_depth"], "quick")
        self.assertEqual(row["cache_decision"]["action"], "incremental_upgrade")
        self.assertTrue(row["cache_decision"]["reuse_discount_eligible"])
        self.assertFalse(row["forced_refresh"])
        self.assertEqual(row["estimated"]["reuse_discount"], 0.5)
        full_deep = env.plan([_issuer("MISS", "MISS", "Miss Co", 1.0)], mode="deep", budget_eur=100.0)["issuers"][0]["estimated"]["cost_eur"]
        self.assertLess(row["estimated"]["cost_eur"], full_deep)

    def test_settled_cost_calibration_labels_predicted_spend(self):
        env = _Env(self)
        plan = env.plan([_issuer("MISS", "MISS", "Miss Co", 1.0)], mode="standard", budget_eur=100.0, settled_costs={"standard": 0.16})
        row = plan["issuers"][0]
        self.assertEqual(row["estimated"]["cost_eur"], 0.16)
        self.assertEqual(row["estimated"]["predicted_cost_eur"], 0.16)
        self.assertEqual(row["estimated"]["basis"], "settled_cost_calibration")
        self.assertEqual(row["estimated"]["spend_type"], "predicted")
        self.assertIn("standard:full", plan["summary"]["cost_calibration"])

    def test_resume_settled_records_calibrate_forced_refresh(self):
        env = _Env(self)
        _write(env.cache / "aaa" / "analysis.json", _analysis("AAA", "A Co", cik="11"))
        resume = {
            "attempts": {
                "AAA": {
                    "status": "failed",
                    "planned_depth": "standard",
                    "research_depth": "standard",
                    "actual_cost_eur": 0.2,
                    "cost_basis": "actual_ai_settled",
                    "cache_decision": {"action": "forced_refresh", "bucket": "forced_refresh"},
                }
            }
        }
        plan = env.plan([_issuer("AAA", "AAA", "A Co", 1.0)], mode="standard", budget_eur=100.0, refresh_tickers=["AAA"], resume_state=resume)
        row = plan["issuers"][0]
        self.assertEqual(row["estimated"]["cost_eur"], 0.2)
        self.assertEqual(row["estimated"]["basis"], "settled_cost_calibration")
        self.assertEqual(row["estimated"]["calibration_key"], "standard:forced_refresh")


class SharedCacheDecisionExecutionTests(unittest.TestCase):
    def test_forced_refresh_budget_denied_at_full_cost_without_spend(self):
        env = _Env(self)
        _write(env.cache / "aaa" / "analysis.json", _analysis("AAA", "A Co", cik="11"))
        full = env.full_standard_cost(env)
        plan = env.plan([_issuer("AAA", "AAA", "A Co", 1.0)], mode="standard", budget_eur=100.0, refresh_tickers=["AAA"])
        self.assertEqual(plan["issuers"][0]["estimated"]["cost_eur"], full)
        calls = []

        def forbidden(issuer):
            calls.append(issuer["issuer_id"])
            raise AssertionError("budget-denied refresh must not acquire")

        # Budget above the old discounted half-cost but below the full cost: if the
        # planner had discounted this forced refresh, execution would have spent.
        result = execute_research_plan(plan, offline=False, acquire_fn=forbidden, cache_root=env.cache, analyses_dir=env.analyses, budget_eur=full * 0.75)
        row = result["issuers"][0]
        self.assertEqual(calls, [])
        self.assertEqual(row["status"], "deferred_budget")
        self.assertEqual(row["limitation_kind"], "budget_deferred")
        self.assertEqual(row["actual_cost_eur"], 0.0)
        self.assertEqual(row["cost_basis"], "budget_denied_no_spend")
        self.assertEqual(row["spend_type"], "no_spend")
        self.assertEqual(row["predicted_cost_eur"], full)
        self.assertEqual(result["summary"]["no_spend"]["budget_denied"], 1)
        self.assertEqual(result["summary"]["by_limitation_kind"], {"budget_deferred": 1})

    def test_local_cache_hit_predicts_and_spends_zero(self):
        env = _Env(self)
        _write(env.cache / "hit" / "analysis.json", _analysis("HIT", "Hit Co", cik="13"))
        plan = env.plan([_issuer("HIT", "HIT", "Hit Co", 1.0)], mode="standard", budget_eur=100.0)
        self.assertEqual(plan["issuers"][0]["planned_depth"], "cached")
        self.assertEqual(plan["issuers"][0]["predicted_cost_eur"], 0.0)

        def forbidden(issuer):
            raise AssertionError("cache hit must not acquire")

        result = execute_research_plan(plan, offline=True, acquire_fn=forbidden, cache_root=env.cache, analyses_dir=env.analyses)
        row = result["issuers"][0]
        self.assertEqual(row["status"], "cached")
        self.assertEqual(row["actual_cost_eur"], 0.0)
        self.assertEqual(row["cost_basis"], "cache_hit_no_spend")
        self.assertEqual(result["summary"]["no_spend"]["cache_hits"], 1)
        self.assertEqual(result["summary"]["by_role"]["cached"]["predicted_cost_eur"], 0.0)

    def test_execution_shares_planner_decision_and_labels_actual_spend(self):
        env = _Env(self)
        _write(env.cache / "aaa" / "analysis.json", _analysis("AAA", "A Co", cik="11"))
        plan = env.plan([_issuer("AAA", "AAA", "A Co", 1.0)], mode="standard", budget_eur=100.0, refresh_tickers=["AAA"])
        planned = plan["issuers"][0]

        def acquire(issuer):
            return {"analysis": _analysis(issuer["ticker"], issuer["name"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.05}

        result = execute_research_plan(plan, offline=False, acquire_fn=acquire, cache_root=env.cache, analyses_dir=env.analyses)
        row = result["issuers"][0]
        self.assertEqual(row["cache_decision"]["action"], planned["cache_decision"]["action"])
        self.assertEqual(row["forced_refresh"], planned["forced_refresh"])
        self.assertEqual(row["predicted_cost_eur"], planned["estimated"]["cost_eur"])
        self.assertEqual(row["actual_cost_eur"], 0.05)
        self.assertEqual(row["cost_basis"], "actual_reported")
        self.assertEqual(row["spend_type"], "actual")
        self.assertEqual(result["actual_spent_eur"], 0.05)
        self.assertEqual(result["predicted_spent_eur"], planned["estimated"]["cost_eur"])
        self.assertEqual(result["summary"]["by_cache_decision"], {"forced_refresh": 1})
        # Settled actual spend now calibrates the next forced-refresh plan.
        replay = env.plan([_issuer("AAA", "AAA", "A Co", 1.0)], mode="standard", budget_eur=100.0, refresh_tickers=["AAA"], resume_state=result["resume_state"])
        self.assertEqual(replay["issuers"][0]["estimated"]["cost_eur"], 0.05)
        self.assertEqual(replay["issuers"][0]["estimated"]["basis"], "settled_cost_calibration")

    def test_provider_quota_is_typed_and_spends_zero_when_reported(self):
        env = _Env(self)
        plan = env.plan([_issuer("MISS", "MISS", "Miss Co", 1.0)], mode="standard", budget_eur=100.0)

        def quota(issuer):
            return {"analysis": None, "limitation": "provider_quota: rate limit exceeded", "actual_cost_eur": 0.0, "source": None}

        result = execute_research_plan(plan, offline=False, acquire_fn=quota, cache_root=env.cache, analyses_dir=env.analyses)
        row = result["issuers"][0]
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["limitation_kind"], "provider_quota")
        self.assertEqual(row["actual_cost_eur"], 0.0)
        self.assertEqual(result["summary"]["by_limitation_kind"], {"provider_quota": 1})
        self.assertEqual(result["summary"]["no_spend"]["provider_quota_zero_spend"], 1)
        self.assertEqual(result["summary"]["by_role"]["standard"]["provider_quota"], 1)

    def test_identity_quarantine_flag_blocks_paid_research_generically(self):
        env = _Env(self)
        _write(env.cache / "aaa" / "analysis.json", _analysis("AAA", "A Co", cik="11"))
        plan = env.plan([_issuer("AAA", "AAA", "A Co", 1.0, identity_quarantined=True)], mode="standard", budget_eur=100.0)
        row = plan["issuers"][0]
        self.assertEqual(row["identity_status"], "conflict")
        self.assertTrue(row["identity_quarantined"])
        self.assertEqual(row["planned_depth"], "cached")

        def forbidden(issuer):
            raise AssertionError("quarantined identity must not acquire")

        result = execute_research_plan(plan, offline=False, acquire_fn=forbidden, cache_root=env.cache, analyses_dir=env.analyses)
        executed = result["issuers"][0]
        self.assertEqual(executed["status"], "blocked_identity")
        self.assertEqual(executed["actual_cost_eur"], 0.0)
        self.assertEqual(executed["cost_basis"], "blocked_before_research_no_spend")


if __name__ == "__main__":
    unittest.main()
