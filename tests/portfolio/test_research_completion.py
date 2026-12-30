"""Offline regression coverage for outcome-aware portfolio research completion."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from invest.portfolio.research_orchestration import build_research_plan, execute_research_plan, load_research_state
from invest.portfolio.research_outcomes import derive_outcome
from invest.redflags.portfolio_service import _AnalysisLibrary, _recover_specialized_valuation_inputs, resolve_positions

AS_OF = "2026-12-29"


def _issuer(identifier, ticker, name, weight):
    return {"issuer_id": identifier, "ticker": ticker, "symbol": ticker, "name": name, "issuer_name": name, "asset_class": "equity", "research_eligible": True, "nav_weight": weight}


def _publishable(ticker="TST", *, allocation=True, depth="standard"):
    return {
        "ticker": ticker,
        "as_of": AS_OF,
        "research_depth": depth,
        "identity": {"ticker": ticker, "name": "Test Co", "cik": "123"},
        "market": {"ticker": ticker, "price": 10.0, "price_currency": "USD"},
        "financial_package": {"company_inputs": {"actuals": {"revenue": 10}, "ticker": ticker}},
        "research": {"business": {"summary": "operating company"}, "management_and_governance": {"ok": True}, "management_guidance_and_accuracy": {"ok": True}},
        "valuation": {"base_value_per_share": 12.0},
        "peers": {"rows": [{"ticker": "P"}]},
        "dependencies": {"dependencies": []},
        "red_flags": {"items": []},
        "eligibility": {"point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": allocation},
        "publication": {"point_estimate_publishable": True},
    }


def _statements(ticker="TST"):
    return {
        "ticker": ticker,
        "as_of": AS_OF,
        "mode": "statements_only",
        "identity": {"ticker": ticker, "cik": "123"},
        "market": {"ticker": ticker, "price": None},
        "financial_package": {"company_inputs": {"actuals": {"revenue": 10}}},
        "research": {},
        "limitations": ["statements-only acquisition"],
    }


class OutcomeModelTests(unittest.TestCase):
    def test_statements_published_diagnostic_and_refused_are_distinct(self):
        statements = derive_outcome(_statements())
        self.assertEqual(statements["outcome"], "statements_only")
        self.assertFalse(statements["publishable"])
        self.assertIn("valuation", statements["missing_stages"])
        self.assertTrue(statements["paid_research_useful"])
        self.assertEqual(derive_outcome(_publishable())["outcome"], "allocation_eligible")
        published = derive_outcome(_publishable(allocation=False))
        self.assertEqual(published["outcome"], "published")
        self.assertTrue(published["triage_required"])
        diagnostic_doc = _publishable(allocation=False)
        diagnostic_doc["eligibility"]["point_estimate_publishable"] = False
        diagnostic_doc["publication"]["point_estimate_publishable"] = False
        diagnostic = derive_outcome(diagnostic_doc)
        self.assertEqual(diagnostic["outcome"], "diagnostic")
        self.assertTrue(diagnostic["withheld"])
        refused_doc = _statements()
        refused_doc["mode"] = "full"
        refused_doc["research"] = {"business": {"summary": "reit"}}
        refused_doc["valuation"] = {"missing_inputs": ["affo_multiple"], "valuation_status": "refused"}
        refused = derive_outcome(refused_doc)
        self.assertEqual(refused["outcome"], "refused")
        self.assertTrue(any("affo_multiple" in str(row.get("code")) for row in refused["blockers"]))


class OutcomeAwarePlanTests(unittest.TestCase):
    def setUp(self):
        # Budget/deferral expectations are calibrated to Terra estimate pricing; pin the
        # planning provider/model so the built-in OpenRouter default cannot reprice them.
        terra_env = patch.dict(os.environ, {"INVEST_AI_PROVIDER": "openai", "INVEST_AI_MODEL": "gpt-6.1-terra"})
        terra_env.start()
        self.addCleanup(terra_env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.analyses = self.root / "analyses"
        self.cache = self.root / "cache"
        self.analyses.mkdir()

    def write_cache(self, ticker, document):
        target = self.cache / ticker.casefold() / "analysis.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document), encoding="utf-8")

    def plan(self, issuers, **kwargs):
        kwargs.setdefault("model", "gpt-6.1-terra")
        return build_research_plan(issuers, analyses_dir=self.analyses, cache_root=self.cache, as_of=AS_OF, **kwargs)

    def test_refresh_missing_selects_statements_and_depth_gap_but_only_triages_refusals(self):
        self.write_cache("PART", _statements("PART"))
        quick_doc = _publishable("QUICK", depth="quick")
        quick_doc["peers"] = {}
        quick_doc["research"] = {"business": {"summary": "operating company"}}
        quick_doc["dependencies"] = {"dependencies": []}
        self.write_cache("QUICK", quick_doc)
        refused = _statements("HOLD")
        refused["mode"] = "full"
        refused["research"] = {"business": {"summary": "reit"}}
        refused["valuation"] = {"missing_inputs": ["affo_multiple"], "valuation_status": "refused"}
        self.write_cache("HOLD", refused)
        issuers = [_issuer("PART", "PART", "Partial Co", 0.4), _issuer("QUICK", "QUICK", "Quick Co", 0.3), _issuer("HOLD", "HOLD", "Hold Co", 0.3)]
        baseline = self.plan(issuers, mode="standard", budget_eur=3.0)
        by_id = {row["issuer_id"]: row for row in baseline["issuers"]}
        # The coverage contract requires an achieved quick baseline, not just a current file.
        self.assertEqual(by_id["PART"]["planned_depth"], "standard")
        self.assertEqual(by_id["PART"]["coverage_status"], "uncovered")
        self.assertEqual(by_id["HOLD"]["research_outcome"], "refused")
        self.assertTrue(by_id["HOLD"]["triage_required"])
        refreshed = self.plan(issuers, mode="standard", budget_eur=3.0, refresh_missing=True)
        rows = {row["issuer_id"]: row for row in refreshed["issuers"]}
        self.assertEqual(rows["PART"]["planned_depth"], "standard")
        self.assertTrue(rows["PART"]["needs_refresh"])
        self.assertEqual(rows["PART"]["research_outcome"], "statements_only")
        self.assertEqual(rows["QUICK"]["planned_depth"], "standard")
        self.assertTrue(rows["QUICK"]["needs_refresh"])
        self.assertEqual(rows["HOLD"]["planned_depth"], "cached")
        self.assertFalse(rows["HOLD"]["needs_refresh"])
        self.assertIn("HOLD", refreshed["triage_priorities"])
        self.assertEqual(refreshed["summary"]["refresh_missing"], True)
        self.assertEqual(refreshed["summary"]["outcome_counts"]["statements_only"], 1)

    def test_expensive_upgrade_does_not_starve_cheaper_quick_baseline(self):
        issuers = [_issuer("HUGE", "HUGE", "Huge Co", 0.9), _issuer("TINY", "TINY", "Tiny Co", 0.005)]
        plan = self.plan(issuers, mode="auto", budget_eur=0.20, priority_context={"severity_by_issuer": {"HUGE": "critical"}})
        rows = {row["issuer_id"]: row for row in plan["issuers"]}
        self.assertEqual(rows["TINY"]["planned_depth"], "quick")
        self.assertEqual(rows["TINY"]["budget_status"], "planned_within_budget")
        self.assertTrue(rows["TINY"]["within_budget"])
        self.assertEqual(rows["HUGE"]["target_depth"], "deep")
        self.assertEqual(rows["HUGE"]["planned_depth"], "quick")
        self.assertTrue(rows["HUGE"]["upgrade_deferred"])

    def test_identity_conflict_is_not_acquired_or_reused(self):
        self.write_cache("SAME", _publishable("SAME"))
        conflicting = _issuer("SAME", "SAME", "Same Co", 1.0)
        conflicting.update(
            {
                "identity_status": "conflict",
                "identity_verified": True,
                "canonical_cik": "123",
                "identity_conflict": {"code": "verified_identity_conflict", "canonical_ciks": ["123", "456"]},
            }
        )
        plan = self.plan([conflicting], mode="standard", budget_eur=3.0, refresh_missing=True)
        row = plan["issuers"][0]
        self.assertEqual(row["cache_status"], "identity_conflict")
        self.assertEqual(row["planned_depth"], "cached")
        self.assertFalse(row["needs_refresh"])
        calls = []

        def forbidden(_stub):
            calls.append("called")
            raise AssertionError("acquisition must not run for a conflicting issuer")

        result = execute_research_plan(plan, offline=False, acquire_fn=forbidden, cache_root=self.cache, analyses_dir=self.analyses, as_of=AS_OF, budget_eur=3.0)
        self.assertEqual(result["issuers"][0]["status"], "blocked_identity")
        self.assertEqual(calls, [])
        self.assertIn("SAME", result["remaining_priorities"])


class ActualBudgetAndStopTests(unittest.TestCase):
    class UsageClient:
        def __init__(self, spent=0.0):
            self.spent = spent
            self.auth_failed = False

        def usage_summary(self):
            return {"estimated_cost_eur": self.spent}

    def setUp(self):
        terra_env = patch.dict(os.environ, {"INVEST_AI_PROVIDER": "openai", "INVEST_AI_MODEL": "gpt-6.1-terra"})
        terra_env.start()
        self.addCleanup(terra_env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.analyses = self.root / "analyses"
        self.cache = self.root / "cache"
        self.analyses.mkdir()
        self.plan = build_research_plan(
            [_issuer("A", "A", "A Co", 0.5), _issuer("B", "B", "B Co", 0.5)],
            analyses_dir=self.analyses,
            cache_root=self.cache,
            as_of=AS_OF,
            mode="standard",
            budget_eur=0.18,
            model="gpt-6.1-terra",
        )

    def test_pre_ai_failure_consumes_no_ai_budget_and_does_not_block_next(self):
        client = self.UsageClient()

        def acquire(stub):
            if stub["issuer_id"] == "A":
                return {"analysis": None, "limitation": "ticker not in SEC registry; resolved before AI", "source": None}
            return {"analysis": _publishable("B"), "limitation": None, "source": "live", "auto_analyzed": True}

        result = execute_research_plan(self.plan, offline=False, ai_client=client, acquire_fn=acquire, cache_root=self.cache, analyses_dir=self.analyses, as_of=AS_OF, budget_eur=0.18)
        rows = {row["issuer_id"]: row for row in result["issuers"]}
        self.assertEqual(rows["A"]["status"], "failed")
        self.assertEqual(rows["A"]["actual_cost_eur"], 0.0)
        self.assertEqual(rows["B"]["status"], "researched")
        self.assertEqual(result["actual_spent_eur"], 0.0)
        self.assertTrue(result["actual_spent_complete"])
        self.assertGreater(result["estimated_spent_eur"], 0.0)

    def test_charged_failure_is_settled_at_actual_cost_not_estimate(self):
        client = self.UsageClient()

        def acquire(stub):
            client.spent += 0.07
            raise RuntimeError("provider failed after a charged AI call")

        result = execute_research_plan(self.plan, offline=False, ai_client=client, acquire_fn=acquire, cache_root=self.cache, analyses_dir=self.analyses, as_of=AS_OF, budget_eur=1.0)
        first = result["issuers"][0]
        self.assertEqual(first["actual_cost_eur"], 0.07)
        self.assertEqual(first["cost_basis"], "actual_ai_settled")
        self.assertAlmostEqual(result["actual_spent_eur"], 0.14, places=6)
        self.assertAlmostEqual(result["estimated_spent_eur"], 0.267114, places=5)

    def test_authentication_failure_stops_remaining_paid_attempts(self):
        client = self.UsageClient()
        calls = []

        def acquire(stub):
            calls.append(stub["issuer_id"])
            client.auth_failed = True
            return {"analysis": None, "limitation": "auth_failed: invalid API key", "source": None}

        result = execute_research_plan(self.plan, offline=False, ai_client=client, acquire_fn=acquire, cache_root=self.cache, analyses_dir=self.analyses, as_of=AS_OF, budget_eur=3.0)
        self.assertEqual(calls, ["A"])
        self.assertEqual(result["issuers"][1]["status"], "deferred_auth")
        self.assertEqual(result["stop_reason"], "authentication_failure")

    def test_identical_failed_attempt_is_skipped_until_identity_or_cutoff_changes(self):
        state_path = self.root / "state.json"
        calls = []

        def failing(_stub):
            calls.append("called")
            raise RuntimeError("permanent registry miss")

        first = execute_research_plan(self.plan, offline=False, acquire_fn=failing, cache_root=self.cache, analyses_dir=self.analyses, as_of=AS_OF, budget_eur=3.0, state_path=state_path)
        self.assertEqual(len(calls), 2)
        loaded = load_research_state(state_path)
        self.assertEqual(len(loaded["attempts"]), 2)
        second_plan = build_research_plan(
            [_issuer("A", "A", "A Co", 0.5), _issuer("B", "B", "B Co", 0.5)],
            analyses_dir=self.analyses,
            cache_root=self.cache,
            as_of=AS_OF,
            mode="standard",
            budget_eur=3.0,
            model="gpt-6.1-terra",
        )
        second = execute_research_plan(second_plan, offline=False, acquire_fn=failing, cache_root=self.cache, analyses_dir=self.analyses, as_of=AS_OF, budget_eur=3.0, resume_state=loaded, state_path=state_path)
        self.assertEqual(len(calls), 2)
        self.assertEqual([row["status"] for row in second["issuers"]], ["skipped_repeat_failure", "skipped_repeat_failure"])
        changed = execute_research_plan(second_plan, offline=False, acquire_fn=failing, cache_root=self.cache, analyses_dir=self.analyses, as_of="2026-12-30", budget_eur=3.0, resume_state=loaded)
        self.assertEqual(len(calls), 4)
        self.assertEqual(first["status"], "partial")


class IdentityGuardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        target = self.root / "TGT" / "analysis.json"
        target.parent.mkdir(parents=True)
        document = _publishable("TGT")
        document["identity"]["cik"] = "999"
        target.write_text(json.dumps(document), encoding="utf-8")
        self.library = _AnalysisLibrary(self.root / "exports", cache_root=self.root)

    def test_verified_cik_mismatch_refuses_cached_candidate(self):
        issuer = {
            "issuer_id": "TGT",
            "ticker": "TGT",
            "name": "Target Co",
            "identity_verified": True,
            "identity_status": "verified",
            "resolved_identity": {"canonical_ticker": "TGT", "canonical_cik": "123", "evidence_validated": True},
            "canonical_ticker": "TGT",
            "canonical_cik": "123",
        }
        lookup = self.library.lookup(issuer, as_of_dt=None)
        self.assertIsNone(lookup["analysis"])
        self.assertEqual(lookup["reason_code"], "identity_conflict")

    def test_conflicting_verified_listings_for_same_name_merge_into_blocked_group(self):
        identities = {
            "aaa": {"status": "verified", "canonical_ticker": "AAA", "canonical_cik": "111", "canonical_name": "One Corp", "evidence_validated": True, "basis": "verified"},
            "bbb": {"status": "verified", "canonical_ticker": "BBB", "canonical_cik": "222", "canonical_name": "Two Corp", "evidence_validated": True, "basis": "verified"},
            "sym:aaa": {"status": "verified", "canonical_ticker": "AAA", "canonical_cik": "111", "canonical_name": "One Corp", "evidence_validated": True, "basis": "verified"},
            "sym:bbb": {"status": "verified", "canonical_ticker": "BBB", "canonical_cik": "222", "canonical_name": "Two Corp", "evidence_validated": True, "basis": "verified"},
        }
        portfolio = {
            "positions": [
                {"issuer_id": "ONE", "ticker": "AAA", "symbol": "AAA", "name": "Shared Company", "asset_class": "equity", "market_value_base": 10.0},
                {"issuer_id": "TWO", "ticker": "BBB", "symbol": "BBB", "name": "Shared Company", "asset_class": "equity", "market_value_base": 10.0},
            ]
        }
        with patch("invest.redflags.portfolio_service._load_verified_identities", return_value=identities):
            resolved = resolve_positions(portfolio)
        self.assertEqual(len(resolved), 1)
        self.assertEqual(resolved[0]["identity_status"], "conflict")
        self.assertEqual(resolved[0]["identity_conflict"]["canonical_ciks"], ["111", "222"])
        self.assertEqual(len(resolved[0]["listings"]), 2)


class OutcomeReportingTests(unittest.TestCase):
    def test_valuation_summary_uses_publication_evidence_not_bounded_return_flag(self):
        from invest.portfolio.integrated import _valuation_summary

        assessment = {
            "issuer_id": "HOLD",
            "ticker": "HOLD",
            "research_outcome": "refused",
            "publication_evidence": {"publishable": False, "withheld": False, "status": "no_valuation", "reason": "no_valuation_calculation"},
            "eligibility": {"eligible_for_valuation_driven_allocation": False},
            "components": {"intrinsic_valuation": {"state": "unavailable", "reason": "missing_inputs"}, "listing_price": {"state": "available", "price": 10.0}},
            "expected_return_bounded": {"point_estimate_publishable": True},
            "listings": [{"market_price": 10.0, "market_value_base": 100.0}],
        }
        rows = _valuation_summary([assessment])["rows"]
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["publishable"])
        self.assertFalse(rows[0]["withheld"])
        self.assertEqual(rows[0]["research_outcome"], "refused")
        self.assertEqual(rows[0]["publication_evidence"]["status"], "no_valuation")


class EvidenceRecoveryTests(unittest.TestCase):
    def test_primary_report_statements_are_normalized_with_exact_gap(self):
        from invest.redflags.international_acquisition import acquire_financial_statements

        package = {
            "reporting_currency": "EUR",
            "company_inputs": {"actuals": {"revenue": 100, "operating_income": 12}, "history": []},
            "financial_data_quality": {},
        }
        acquired = {"identity": {"canonical_ticker": "RHM", "canonical_name": "Rheinmetall AG", "route": "non_sec_primary", "canonical_cik": None, "exchange": "XETRA"}, "package": package}
        result = {
            "status": "partial_statements",
            "identity": acquired["identity"],
            "package": package,
            "completeness": {"usable_for_fundamental_analysis": False, "missing_observations": ["cash_flow_statement"]},
            "root_cause": "statement_extraction_incomplete:cash_flow_statement",
            "failure_classification": "extraction_incomplete",
            "source_evidence": [{"provider": "issuer_hosted_primary_report", "url": "https://example.invalid/report.pdf", "retrieved_at": "2026-12-20T00:00:00Z"}],
        }
        with tempfile.TemporaryDirectory() as tmp, patch("invest.analysis.financial_acquisition.acquire_financials", return_value=result) as mocked:
            out = acquire_financial_statements({"issuer_id": "RHM", "isin": "DE0007030009"}, ticker="RHM", http=object(), as_of=AS_OF, cache_root=Path(tmp) / "RHM")
            call = mocked.call_args
            self.assertEqual(call.kwargs["mode"], "statements")
            self.assertEqual(call.kwargs["as_of"].date().isoformat(), AS_OF)
            analysis = out["analysis"]
            self.assertEqual(analysis["mode"], "statements_only")
            self.assertEqual(analysis["ticker"], "RHM")
            self.assertNotIn("valuation", analysis)
            self.assertIn("cash_flow_statement", " ".join(analysis["limitations"]))
            self.assertEqual(analysis["identity"]["acquisition_route"], "non_sec_primary")
            self.assertTrue((Path(tmp) / "RHM" / "analysis.json").is_file())
            self.assertEqual(out["partial"], True)

    def test_verified_primary_report_fallback_reports_statements_and_preserves_gap(self):
        from datetime import UTC, datetime

        from invest.redflags.portfolio_service import _acquire_one

        issuer = {"issuer_id": "RHM", "ticker": "RHM", "name": "Rheinmetall AG", "canonical_ticker": "RHM", "canonical_cik": "123", "identity_verified": True, "asset_class": "equity", "research_eligible": True}
        fallback = {"analysis": _statements("RHM"), "source": "statements_acquire:non_sec_primary", "partial": True, "ticker": "RHM", "limitation": "statements-only acquisition (non_sec_primary); cash flow missing"}
        with tempfile.TemporaryDirectory() as tmp, patch("invest.analysis.orchestrator.analyze_ticker", side_effect=RuntimeError("ticker not in SEC registry")), patch("invest.redflags.international_acquisition.acquire_financial_statements", return_value=fallback):
            root = Path(tmp)
            result = _acquire_one(
                issuer,
                library=_AnalysisLibrary(root / "exports", cache_root=root / "cache"),
                cache_root=root / "cache",
                as_of_dt=datetime(2026, 12, 29, tzinfo=UTC),
                as_of_text=AS_OF,
                offline=False,
                ai_client=object(),
                budget_eur=0.0,
                skip_governance=True,
                force_refresh=True,
            )
        self.assertEqual(result["acquisition_kind"], "statements_only")
        self.assertEqual(result["source"], "statements_acquire:non_sec_primary")
        self.assertIn("cash flow missing", result["limitation"])

    def test_unavailable_statements_return_named_root_cause_not_fake_analysis(self):
        from invest.redflags.international_acquisition import acquire_financial_statements

        failure = {"status": "acquisition_failed", "identity": {"canonical_ticker": None, "status": "unresolved_identity"}, "package": None, "root_cause": "unsupported_format: no machine-readable statements", "failure_classification": "unsupported_format", "source_evidence": []}
        with tempfile.TemporaryDirectory() as tmp, patch("invest.analysis.financial_acquisition.acquire_financials", return_value=failure):
            out = acquire_financial_statements({"ticker": "NA"}, ticker="NA", http=object(), as_of=AS_OF, cache_root=Path(tmp))
        self.assertIsNone(out["analysis"])
        self.assertIn("unsupported_format", out["error"])

    def test_specialized_inputs_assemble_from_existing_statements_without_inventing_valuation(self):
        analysis = {
            "profile": {
                "require_specialized": True,
                "specialized_archetype": "reit",
                "actuals": {"net_income": 50.0, "operating_income": 70.0, "depreciation_amortization": 30.0},
                "claims": {"total_debt": 200.0, "excess_cash": 20.0},
            },
            "financial_package": {"company_inputs": {"history": []}, "fx_translation": {"reporting_per_valuation": 1.0}},
            "peers": {},
            "valuation": {"base_value_per_share": None, "missing_inputs": ["affo_multiple"]},
        }
        recovered = _recover_specialized_valuation_inputs(analysis)
        reit = recovered["profile"]["reit_inputs"]
        self.assertEqual(reit["adjusted_ebitda"], 100.0)
        self.assertEqual(reit["adjusted_ebitda_basis"], "operating_income_plus_depreciation_amortization_proxy")
        self.assertIsNone(recovered["valuation"].get("base_value_per_share"))
        self.assertIn("specialized_input_recovery", recovered)
        self.assertFalse(recovered["specialized_input_recovery"]["performed"])

    def test_specialized_revaluation_uses_existing_engine_and_keeps_provenance(self):
        analysis = {
            "profile": {
                "require_specialized": True,
                "specialized_archetype": "reit",
                "actuals": {"net_income": 50.0, "operating_income": 70.0, "depreciation_amortization": 30.0},
                "claims": {"total_debt": 200.0, "excess_cash": 20.0},
            },
            "financial_package": {"company_inputs": {"history": []}, "fx_translation": {"reporting_per_valuation": 1.0}},
            "peers": {},
            "valuation": {"base_value_per_share": None, "missing_inputs": ["affo_multiple"]},
        }
        with patch("invest.valuation.revaluation.recompute_analysis_valuation", return_value={"base_value_per_share_before": None, "base_value_per_share_after": 15.0, "valuation": {"base_value_per_share": 15.0}}):
            recovered = _recover_specialized_valuation_inputs(analysis)
        self.assertEqual(recovered["valuation"]["base_value_per_share"], 15.0)
        self.assertTrue(recovered["valuation"]["automatic_recovery"]["performed"])
        self.assertEqual(recovered["valuation"]["automatic_recovery"]["archetype"], "reit")


if __name__ == "__main__":
    unittest.main()
