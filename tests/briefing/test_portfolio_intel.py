"""Offline tests for briefing portfolio intelligence."""

import json
import tempfile
import unittest
from pathlib import Path

from invest.briefing.company import build_company_state_payload, build_research_inventory, extract_company_summary
from invest.briefing.portfolio_intel import (
    assess_decisions,
    assess_risk_changes,
    build_research_priorities,
    identify_opportunities,
    portfolio_state_payload,
    reconcile_portfolio_change,
)
from tests.briefing.test_company import make_analysis


def computed_fixture(*, nav_extra=0.0, positions=None, missing_fx=False, restricted_value=0.0):
    """Build a minimal accounting-shaped computed portfolio."""
    base_positions = (
        positions
        if positions is not None
        else [
            {"issuer_id": "acme", "symbol": "ACME", "issuer_name": "ACME Corp", "market_value_base": 8000.0, "currency": "EUR", "asset_class": "equity"},
            {"issuer_id": "beta", "symbol": "BETA", "issuer_name": "Beta Co", "market_value_base": 2000.0, "currency": "EUR", "asset_class": "equity"},
        ]
    )
    invested = sum(float(p.get("market_value_base") or 0.0) for p in base_positions)
    cash = 9000.0
    nav = invested + cash + nav_extra
    return {
        "portfolio_id": "test-portfolio",
        "base_currency": "EUR",
        "as_of": "2026-12-27",
        "totals": {
            "total_net_assets": nav,
            "invested_value": invested,
            "settled_cash": cash,
            "reserved_cash": 0.0,
            "unsettled_cash": 0.0,
            "available_cash": cash,
            "total_cash": cash,
            "liquid_value": nav,
        },
        "positions": base_positions,
        "cash_positions": [],
        "restricted_assets": {
            "restricted_value_base": restricted_value,
            "investable_nav": nav - restricted_value,
            "conservative_recovery_adjusted_nav": nav - restricted_value,
            "accounting_nav": nav,
        },
        "currency_exposure": {"EUR": {"weight_pct": 100.0}},
        "sector_exposure": {"Technology": {"weight_pct": 80.0}, "Industrials": {"weight_pct": 20.0}},
        "geography_exposure": {"United States": {"weight_pct": 100.0}},
        "issuer_concentration": [],
        "lookthrough_exposure": {"included_in_nav": False, "rows": [], "combined_issuer_exposure": {"acme": 8100.0}},
        "broker_reconciliation": {"status": "pass"},
        "validation": {"status": "ok", "issues": []},
        "data_quality": {"status": "ok", "missing_fx": [{"currency": "USD"}] if missing_fx else []},
    }


def inventory_with(summary):
    """Wrap one summary as a briefing inventory."""
    return {"companies": {"acme": summary}, "summaries": [summary], "issuers": [], "as_of": "2026-12-27", "missing": []}


class ReconciliationTests(unittest.TestCase):
    """Snapshot reconciliation through the authoritative computed model."""

    def test_baseline_no_invented_performance(self):
        computed = computed_fixture()
        result = reconcile_portfolio_change(None, computed, portfolio={}, computed=computed)
        self.assertTrue(result["baseline"])
        self.assertEqual(result["reconciliation"]["performance_status"], "unavailable")
        self.assertIn("no previous", result["reconciliation"]["performance_reason"])

    def test_contribution_and_internal_transfer(self):
        previous_computed = computed_fixture()
        previous_state = portfolio_state_payload(previous_computed, previous_computed)
        current = computed_fixture(nav_extra=2000.0)  # +2000 deposit cash
        transactions = [
            {"type": "deposit", "amount_base": 1500.0},
            {"type": "internal transfer", "amount_base": 500.0},
        ]
        result = reconcile_portfolio_change(previous_state, current, portfolio={}, computed=current, transactions=transactions)
        rec = result["reconciliation"]
        self.assertEqual(rec["contributions"], 1500.0)
        self.assertEqual(rec["internal_transfers"], 500.0)
        # Internal transfer is not an external flow; residual stays unexplained.
        self.assertAlmostEqual(rec["unexplained_residual"], 500.0)

    def test_dividend_payment_flow(self):
        previous_computed = computed_fixture()
        previous_state = portfolio_state_payload(previous_computed, previous_computed)
        current = computed_fixture(nav_extra=300.0)
        result = reconcile_portfolio_change(previous_state, current, portfolio={}, computed=current, transactions=[{"type": "dividend", "amount_base": 300.0}])
        self.assertEqual(result["reconciliation"]["dividends"], 300.0)
        self.assertAlmostEqual(result["reconciliation"]["unexplained_residual"], 0.0)

    def test_new_holding_and_position_reduction(self):
        previous_computed = computed_fixture()
        previous_state = portfolio_state_payload(previous_computed, previous_computed)
        current = computed_fixture(
            positions=[
                {"issuer_id": "acme", "symbol": "ACME", "market_value_base": 4000.0, "currency": "EUR"},
                {"issuer_id": "gamma", "symbol": "GMMA", "market_value_base": 6000.0, "currency": "EUR"},
            ]
        )
        result = reconcile_portfolio_change(previous_state, current, portfolio={}, computed=current, transactions=[])
        kinds = {row["issuer_id"]: row["kind"] for row in result["position_changes"]}
        self.assertEqual(kinds.get("gamma"), "new_holding")
        self.assertEqual(kinds.get("acme"), "position_reduced")

    def test_restricted_assets_reduce_investable_nav(self):
        computed = computed_fixture(restricted_value=2000.0)
        result = reconcile_portfolio_change(None, computed, portfolio={}, computed=computed)
        self.assertLess(result["investable_nav"], result["accounting_nav"])
        self.assertEqual(result["restricted_value"], 2000.0)

    def test_missing_fx_restricts_downstream(self):
        computed = computed_fixture(missing_fx=True)
        result = reconcile_portfolio_change(None, computed, portfolio={}, computed=computed)
        self.assertTrue(result["downstream_restricted"])
        self.assertIn("missing_fx_rates", result["downstream_reasons"])

    def test_synthetic_asset_excluded_and_restricted(self):
        computed = computed_fixture(
            positions=[
                {"issuer_id": "acme", "symbol": "ACME", "market_value_base": 8000.0, "currency": "EUR"},
                {"issuer_id": "fake", "symbol": "FAKE", "market_value_base": 1000.0, "currency": "EUR", "metadata": {"example": True}},
            ]
        )
        result = reconcile_portfolio_change(None, computed, portfolio={}, computed=computed)
        self.assertTrue(result["downstream_restricted"])
        self.assertEqual(len(result["synthetic_assets_excluded"]), 1)
        self.assertAlmostEqual(result["real_accounting_nav"], result["accounting_nav"] - 1000.0)

    def test_lookthrough_not_double_counted(self):
        computed = computed_fixture()
        result = reconcile_portfolio_change(None, computed, portfolio={}, computed=computed)
        self.assertFalse(result["lookthrough"]["included_in_nav"])
        self.assertEqual(result["accounting_nav"], computed["totals"]["total_net_assets"])

    def test_state_payload_compact(self):
        computed = computed_fixture()
        payload = portfolio_state_payload(computed, computed)
        self.assertIn("acme", payload["positions"])
        self.assertAlmostEqual(payload["weights"]["acme"], 8000.0 / computed["totals"]["total_net_assets"], places=6)
        json.dumps(payload)


class RiskDecisionOpportunityTests(unittest.TestCase):
    """Risk reuse, opportunities and decision withholding."""

    def test_risk_missing_market_data_unavailable(self):
        computed = computed_fixture()
        result = assess_risk_changes(computed, {})
        self.assertIn("unavailable", " ".join(result["limitations"]).casefold())
        self.assertTrue(result["top_risk_contributors"])

    def test_risk_stress_buckets_separated_not_summed(self):
        computed = computed_fixture()
        risk_report = {
            "stress": {
                "immediate_market_price": {"loss_pct": -0.10},
                "fundamental_intrinsic": {"loss_pct": -0.20},
                "multi_period_cash_flow": {"loss_pct": -0.05},
            }
        }
        result = assess_risk_changes(computed, {}, risk_report=risk_report)
        stress = result["stress"]
        self.assertIsNotNone(stress["immediate_market_price_stress"])
        self.assertIsNotNone(stress["fundamental_intrinsic_value_stress"])
        self.assertIsNotNone(stress["multi_period_cash_flow_stress"])
        self.assertIn("never summed", stress["note"])

    def test_quiet_day_no_manufactured_opportunities(self):
        summary = extract_company_summary(make_analysis(price=60.0, base_value=120.0, publishable=False))
        opportunities = identify_opportunities(inventory_with(summary), portfolio_exposure={"acme": {"weight": 0.4}})
        self.assertEqual(opportunities, [])

    def test_price_decline_stable_fundamentals_is_opportunity(self):
        with tempfile.TemporaryDirectory() as tmp:
            analyses = Path(tmp) / "analyses"
            analyses.mkdir()
            (analyses / "ACME.json").write_text(json.dumps(make_analysis(price=100.0, base_value=120.0)), encoding="utf-8")
            previous = build_research_inventory([{"issuer_id": "acme", "ticker": "ACME"}], analyses_dir=str(analyses), cache_root=str(Path(tmp) / "c"), as_of="2026-12-27")
            state = build_company_state_payload(previous)
            second = Path(tmp) / "second"
            second.mkdir()
            (second / "ACME.json").write_text(json.dumps(make_analysis(price=70.0, base_value=120.0, as_of="2026-12-26")), encoding="utf-8")
            current = build_research_inventory([{"issuer_id": "acme", "ticker": "ACME"}], analyses_dir=str(second), cache_root=str(Path(tmp) / "c2"), as_of="2026-12-27")
            opportunities = identify_opportunities(current, portfolio_exposure={"acme": {"weight": 0.4}}, previous_state=state)
            self.assertEqual(len(opportunities), 1, opportunities)
            self.assertTrue(opportunities[0]["already_in_portfolio"])
            self.assertFalse(opportunities[0]["trade_submitted"])

    def test_deteriorating_fundamentals_not_opportunity(self):
        with tempfile.TemporaryDirectory() as tmp:
            analyses = Path(tmp) / "analyses"
            analyses.mkdir()
            (analyses / "ACME.json").write_text(json.dumps(make_analysis(price=100.0, base_value=120.0)), encoding="utf-8")
            previous = build_research_inventory([{"issuer_id": "acme", "ticker": "ACME"}], analyses_dir=str(analyses), cache_root=str(Path(tmp) / "c"), as_of="2026-12-27")
            state = build_company_state_payload(previous)
            second = Path(tmp) / "second"
            second.mkdir()
            (second / "ACME.json").write_text(
                json.dumps(make_analysis(price=70.0, base_value=120.0, revenue=700.0, operating_income=80.0, period_end="2026-12-31", as_of="2026-12-26")),
                encoding="utf-8",
            )
            current = build_research_inventory([{"issuer_id": "acme", "ticker": "ACME"}], analyses_dir=str(second), cache_root=str(Path(tmp) / "c2"), as_of="2026-12-27")
            opportunities = identify_opportunities(current, portfolio_exposure={"acme": {"weight": 0.4}}, previous_state=state)
            self.assertEqual(opportunities, [])

    def test_incomplete_research_withholds_recommendations(self):
        summary = extract_company_summary(make_analysis(publishable=False))
        computed = computed_fixture()
        result = assess_decisions(inventory=inventory_with(summary), computed=computed, portfolio={})
        self.assertEqual(result["status"], "inadequate_research")
        self.assertTrue(result["withheld"])
        for item in result["items"]:
            self.assertFalse(item["trade_submitted"])
        self.assertNotEqual(result["items"][0]["state"], "no_change_justified")

    def test_decision_report_projected_without_rerun(self):
        computed = computed_fixture()
        report = {
            "decisions": {
                "decisions": [
                    {"issuer_id": "acme", "ticker": "ACME", "classification": "increase", "reason": "optimiser target"},
                    {"issuer_id": "beta", "ticker": "BETA", "classification": "insufficient evidence", "reason": "no valuation"},
                ]
            }
        }
        result = assess_decisions(inventory={}, computed=computed, portfolio={}, decision_report=report)
        states = {item["issuer_id"]: item["state"] for item in result["items"]}
        self.assertEqual(states["acme"], "investigate_increase")
        self.assertEqual(states["beta"], "inadequate_research")
        self.assertIn("without rerun", result["note"])


class ResearchPriorityTests(unittest.TestCase):
    """Concrete, deduplicated, plan-only research priorities."""

    def test_concrete_priorities_and_plan_only_zero_cost(self):
        summary = extract_company_summary(make_analysis(publishable=False, guidance_rows=[]))
        summary["guidance"] = {"available": False, "rows": [], "fingerprint": "x"}
        inventory = inventory_with(summary)
        priorities = build_research_priorities(
            inventory=inventory,
            portfolio_exposure={"acme": {"weight": 0.3}},
            plan_only=True,
        )
        self.assertTrue(priorities)
        self.assertTrue(all(row["estimated_cost_eur"] == 0.0 for row in priorities))
        self.assertTrue(all(row["question"] for row in priorities))
        self.assertTrue(any("valuation" in row["question"].casefold() for row in priorities))

    def test_failed_attempt_deduplicated(self):
        summary = extract_company_summary(make_analysis(publishable=False))
        inventory = inventory_with(summary)
        first = build_research_priorities(inventory=inventory, portfolio_exposure={"acme": {"weight": 0.3}})
        self.assertTrue(first)
        attempted_key = first[0]["attempt_key"]
        second = build_research_priorities(
            inventory=inventory,
            portfolio_exposure={"acme": {"weight": 0.3}},
            previous_state={"research_attempts": [attempted_key]},
        )
        self.assertNotIn(attempted_key, {row["attempt_key"] for row in second})

    def test_priorities_sorted_and_required_fields(self):
        summary = extract_company_summary(make_analysis(guidance_rows=[], distributions={}))
        priorities = build_research_priorities(
            inventory=inventory_with(summary),
            portfolio_exposure={"acme": {"weight": 0.1}},
            events=[{"issuer_id": "acme", "title": "Export restriction applies to equipment", "lifecycle": "enacted"}],
        )
        for row in priorities:
            for field in ("issuer_id", "question", "why", "decision_sensitivity", "uncertainty", "feasibility", "expected_information_gain", "estimated_cost_eur", "action"):
                self.assertIn(field, row)
        scores = [row["priority_score"] for row in priorities]
        self.assertEqual(scores, sorted(scores, reverse=True))


if __name__ == "__main__":
    unittest.main()
