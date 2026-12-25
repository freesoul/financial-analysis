"""Milestone 7.5 WP1-WP3 — integration correctness, denominators and risk/decision auditability.

Focused offline regression tests for:
- WP1 affirmative valuation publication eligibility (legacy missing fields are not publishable;
  diagnostic valuations are labelled separately and never enter authoritative expected returns
  or allocation).
- WP2 reconciled NAV denominators, non-research assets excluded from company-research gaps,
  eToro cash currency emission/recovery and explicit conditional treatment for unknown currency,
  and authoritative operating-company classification in the investable base.
- WP3 machine-readable per-security weights/risk contributions/covariance coverage and
  expected-return provenance in the integrated report.
"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from invest.brokers.etoro_normalize import _cash_position
from invest.portfolio.accounting import compute_portfolio, new_portfolio
from invest.portfolio.coverage import _build_denominators, coverage_report
from invest.portfolio.decision_engine import _expected_map
from invest.portfolio.eligibility import action_permissions
from invest.portfolio.expected_returns import (
    investment_return_scenarios,
    valuation_publication,
)
from invest.portfolio.integrated import build_integrated_analysis, render_integrated_markdown
from invest.portfolio.optimizer import build_investable_base
from invest.portfolio.security_assessment import build_security_assessment
from tests.portfolio.test_security_optimization import _computed, _dcf_analysis, _redflag_item

ROOT = Path(__file__).resolve().parents[2]


def _issuer(issuer_id: str, *, research_eligible: bool = True) -> dict:
    return {"issuer_id": issuer_id, "ticker": issuer_id, "symbol": issuer_id, "research_eligible": research_eligible}


def _position(symbol: str, value: float = 1000.0) -> dict:
    return {
        "listing_id": f"listing_{symbol}",
        "issuer_id": symbol,
        "symbol": symbol,
        "name": symbol,
        "market_value_base": value,
        "currency": "EUR",
        "price": 100.0,
        "market_price": 100.0,
    }


class PublicationEvidenceTests(unittest.TestCase):
    """WP1: affirmative publication evidence and separation of diagnostic returns."""

    def test_legacy_missing_publication_field_is_not_publishable_and_conditional_diagnostic_is_labelled(self):
        analysis = copy.deepcopy(_dcf_analysis()[0])
        analysis["eligibility"] = {
            "valuation_available": True,
            "conditional_valuation": True,
            "eligible_for_valuation_driven_allocation": False,
        }
        analysis["valuation"]["valuation_status"] = "conditional_on_unresolved_claims"
        publication = valuation_publication(analysis)
        self.assertFalse(publication["publishable"])
        self.assertTrue(publication["withheld"])
        self.assertEqual(publication["status"], "conditional_not_publishable")
        self.assertEqual(publication["reason"], "conditional_on_unresolved_claims")
        self.assertTrue(publication["missing_legacy_field"])

        authoritative = investment_return_scenarios(analysis)
        self.assertEqual(authoritative["status"], "insufficient_evidence")
        self.assertEqual(authoritative["refusal_reason"], "valuation_withheld_not_publishable")
        diagnostic = investment_return_scenarios(analysis, allow_diagnostic=True)
        self.assertEqual(diagnostic["status"], "available")
        self.assertTrue(diagnostic["diagnostic_only"])
        self.assertIsNotNone(diagnostic["expected_return_annual"])

        assessment = build_security_assessment(
            _issuer("X"),
            analysis,
            _redflag_item(),
            [_position("X")],
        )
        self.assertFalse(assessment["expected_return_bounded"]["available"])
        self.assertFalse(assessment["expected_return_bounded"]["company_specific"])
        self.assertTrue(assessment["diagnostic_expected_return"]["diagnostic_only"])
        self.assertTrue(assessment["diagnostic_expected_return"]["available"])
        self.assertFalse(assessment["eligibility"]["point_estimate_publishable"])
        self.assertEqual(assessment["publication_evidence"]["status"], "conditional_not_publishable")
        lifecycle = assessment["return_lifecycle"]
        self.assertTrue(lifecycle["research_observations_available"])
        self.assertTrue(lifecycle["diagnostic_valuation_available"])
        self.assertFalse(lifecycle["publishable_valuation_available"])
        self.assertTrue(lifecycle["company_specific_return_computable"])
        self.assertFalse(lifecycle["company_specific_return_financially_supported"])
        self.assertFalse(lifecycle["return_eligible_for_authoritative_optimization"])
        perms = action_permissions(assessment)
        self.assertEqual(perms["actions"]["open_new_position"]["permission"], "blocked")
        self.assertEqual(perms["actions"]["valuation_driven_optimization"]["permission"], "blocked")

    def test_missing_legacy_publication_field_never_implies_publishable(self):
        analysis = copy.deepcopy(_dcf_analysis()[0])
        analysis["eligibility"] = {
            "valuation_available": True,
            "conditional_valuation": False,
            "eligible_for_valuation_driven_allocation": True,
        }
        analysis["valuation"].pop("valuation_status", None)
        publication = valuation_publication(analysis)
        self.assertTrue(publication["missing_legacy_field"])
        self.assertFalse(publication["publishable"])
        self.assertEqual(publication["status"], "missing_publication_evidence")
        self.assertEqual(publication["reason"], "missing_legacy_publication_field")
        scenarios = investment_return_scenarios(analysis)
        self.assertEqual(scenarios["status"], "insufficient_evidence")
        self.assertTrue(investment_return_scenarios(analysis, allow_diagnostic=True)["diagnostic_only"])

    def test_bounded_immaterial_conditional_bridge_is_affirmatively_publishable(self):
        analysis = copy.deepcopy(_dcf_analysis()[0])
        analysis["valuation"]["valuation_status"] = "conditional_on_unresolved_claims"
        analysis["eligibility"] = {
            "valuation_available": True,
            "point_estimate_publishable": True,
            "conditional_valuation": False,
            "bounded_claim_uncertainty": True,
            "eligible_for_valuation_driven_allocation": False,
        }
        publication = valuation_publication(analysis)
        self.assertTrue(publication["publishable"])
        self.assertFalse(publication["conditional"])
        self.assertEqual(publication["status"], "publishable")
        assessment = build_security_assessment(_issuer("X"), analysis, _redflag_item(), [_position("X")])
        self.assertTrue(assessment["expected_return_bounded"]["company_specific"])

    def test_publishable_but_allocation_ineligible_is_observation_only_not_authoritative(self):
        analysis = copy.deepcopy(_dcf_analysis()[0])
        analysis["eligibility"] = {
            "valuation_available": True,
            "point_estimate_publishable": True,
            "conditional_valuation": False,
            "eligible_for_valuation_driven_allocation": False,
        }
        assessment = build_security_assessment(_issuer("X"), analysis, _redflag_item(), [_position("X")])
        self.assertTrue(assessment["publication_evidence"]["publishable"])
        self.assertTrue(assessment["expected_return_bounded"]["available"])
        self.assertTrue(assessment["expected_return_bounded"]["company_specific"])
        lifecycle = assessment["return_lifecycle"]
        self.assertTrue(lifecycle["company_specific_return_financially_supported"])
        self.assertFalse(lifecycle["return_eligible_for_authoritative_optimization"])
        perms = action_permissions(assessment)
        self.assertEqual(perms["actions"]["valuation_driven_optimization"]["permission"], "blocked")
        row = _expected_map([assessment])["issuer:X"]
        self.assertFalse(row["company_specific"])
        self.assertTrue(row["company_specific_observation"])
        self.assertFalse(row["allocation_eligible"])
        self.assertAlmostEqual(row["expected_return"], 0.05)
        self.assertAlmostEqual(row["observed_expected_return"], assessment["expected_return_bounded"]["expected_return"])

    def test_publishable_and_allocation_eligible_authoritative_return(self):
        analysis = copy.deepcopy(_dcf_analysis()[0])
        analysis["eligibility"] = {
            "valuation_available": True,
            "point_estimate_publishable": True,
            "conditional_valuation": False,
            "eligible_for_valuation_driven_allocation": True,
        }
        assessment = build_security_assessment(_issuer("X"), analysis, _redflag_item(), [_position("X")])
        row = _expected_map([assessment])["issuer:X"]
        self.assertTrue(row["company_specific"])
        self.assertTrue(row["allocation_eligible"])
        self.assertAlmostEqual(row["expected_return"], assessment["expected_return_bounded"]["expected_return"])
        self.assertTrue(action_permissions(assessment)["actions"]["valuation_driven_optimization"]["permission"] == "permitted")


class DenominatorAndAccountingTests(unittest.TestCase):
    """WP2: reconciled denominators, asset classification and cash currency recovery."""

    def _mixed_rows(self):
        return [
            {"symbol": "ASML", "issuer_id": "ASML", "quantity": 10, "price": 100.0, "asset_class": "equity", "sector": "Technology"},
            {"symbol": "Alphabet", "issuer_id": "Alphabet", "quantity": 10, "price": 100.0, "asset_class": "other", "sector": "Communication Services", "instrument_type": "real_asset"},
            {"symbol": "XEON", "issuer_id": "XEON", "quantity": 10, "price": 100.0, "asset_class": "equity", "sector": "Money Market"},
            {"symbol": "GOLD", "issuer_id": "GOLD", "quantity": 5, "price": 100.0, "asset_class": "other", "sector": "Commodities"},
            {"symbol": "BTC", "issuer_id": "BTC", "quantity": 2, "price": 100.0, "asset_class": "crypto", "sector": "Digital Assets"},
            {"symbol": "LOCKED", "issuer_id": "LOCKED", "quantity": 1, "price": 100.0, "asset_class": "equity", "sector": "Money Market", "nontradable": True},
        ]

    def _holding_by_symbol(self, base, symbol):
        for asset_id, holding in base["holdings"].items():
            if holding.get("symbol") == symbol:
                return asset_id, holding
        raise AssertionError(f"no holding for {symbol}")

    def test_investable_base_uses_authoritative_classification(self):
        computed = _computed(self._mixed_rows(), cash=500.0)
        assessments = [
            build_security_assessment(_issuer("ASML"), None, None, []),
            build_security_assessment(_issuer("Alphabet"), None, None, []),
            build_security_assessment(_issuer("XEON", research_eligible=False), None, None, []),
            build_security_assessment(_issuer("GOLD", research_eligible=False), None, None, []),
            build_security_assessment(_issuer("BTC", research_eligible=False), None, None, []),
            build_security_assessment(_issuer("LOCKED", research_eligible=False), None, None, []),
        ]
        base = build_investable_base(computed, assessments)
        investable_ids = set(base["investable_asset_ids"])
        # eToro-style operating company (asset_class=other, real_asset) is an investable equity.
        alphabet_id, alphabet = self._holding_by_symbol(base, "Alphabet")
        self.assertIn(alphabet_id, investable_ids)
        self.assertEqual(alphabet["asset_class"], "equity")
        self.assertEqual(alphabet["research_eligible"], True)
        asml_id, asml = self._holding_by_symbol(base, "ASML")
        self.assertIn(asml_id, investable_ids)
        self.assertEqual(asml["asset_class"], "equity")
        # IBKR equity-tagged money-market ETF is NOT an operating-company security.
        xeon_id, xeon = self._holding_by_symbol(base, "XEON")
        self.assertNotIn(xeon_id, investable_ids)
        self.assertEqual(xeon["asset_class"], "fund")
        self.assertEqual(xeon["research_eligible"], False)
        # Gold ETC and crypto are outside the security optimizer, not classified as equity.
        gold_id, gold = self._holding_by_symbol(base, "GOLD")
        self.assertNotIn(gold_id, investable_ids)
        self.assertEqual(gold["asset_class"], "commodity")
        btc_id, btc = self._holding_by_symbol(base, "BTC")
        self.assertNotIn(btc_id, investable_ids)
        self.assertEqual(btc["asset_class"], "crypto")
        # Restricted instrument stays out of the optimizer universe.
        locked_id, _locked = self._holding_by_symbol(base, "LOCKED")
        self.assertNotIn(locked_id, investable_ids)

    def test_denominators_are_distinct_and_reconcile(self):
        computed = _computed(self._mixed_rows(), cash=500.0)
        base = build_investable_base(computed, [])
        assessments = [
            {
                "issuer_id": "ASML",
                "eligibility": {"point_estimate_publishable": False, "eligible_for_valuation_driven_allocation": False},
                "publication_evidence": {"publishable": False, "status": "conditional_not_publishable"},
            }
        ]
        block, values = _build_denominators(
            base=base,
            denominators=None,
            eligible_nav=2000.0,
            redflags_meta={},
            assessments=assessments,
            issuer_values={"ASML": 1000.0, "Alphabet": 1000.0},
            base_by_issuer={},
            positions=computed["positions"],
        )
        # total = 1000 ASML + 1000 Alphabet + 1000 XEON + 500 GOLD + 200 BTC + 100 LOCKED + 500 cash
        self.assertAlmostEqual(values["total_accounting_nav"], 4300.0)
        self.assertAlmostEqual(values["investable_nav"], 3700.0)  # all non-cash except restricted LOCKED
        self.assertAlmostEqual(values["deployable_cash"], 500.0)
        self.assertAlmostEqual(values["restricted_and_unresolved_capital"], 100.0)
        self.assertAlmostEqual(values["accessible_nav"], 4200.0)
        self.assertAlmostEqual(values["operating_company_equity_nav"], 2000.0)
        self.assertAlmostEqual(values["asset_class_analysis_eligible_nav"], 1700.0)
        self.assertAlmostEqual(values["security_optimization_universe"], 2000.0)
        self.assertAlmostEqual(values["valuation_driven_allocation_universe"], 0.0)
        # Economically different universes are no longer collapsed to one value.
        self.assertNotAlmostEqual(values["investable_nav"], values["operating_company_equity_nav"])
        self.assertNotAlmostEqual(values["investable_nav"], values["asset_class_analysis_eligible_nav"])
        reconciliation = block["reconciliation"]
        self.assertTrue(reconciliation["reconciles"], reconciliation)
        self.assertTrue(all(c["status"] == "pass" for c in reconciliation["checks"]))

    def test_non_research_assets_are_not_missing_company_research(self):
        computed = _computed(self._mixed_rows(), cash=500.0)
        base = build_investable_base(computed, [])
        assessment = build_security_assessment(_issuer("XEON", research_eligible=False), None, None, [_position("XEON")])
        report = coverage_report(
            [assessment],
            base=base,
            eligible_nav=2000.0,
            positions=computed["positions"],
        )
        row = next(r for r in report["per_issuer_funnel"] if r.get("ticker") == "XEON")
        self.assertTrue(row["excluded_from_research_denominator"])
        self.assertIsNone(row["primary_root_cause"])
        self.assertEqual(row["stages"]["research_availability"], "not_applicable")
        self.assertFalse(row["unresolved"])
        root_causes = {r.get("category"): r for r in (report.get("missing_coverage_root_causes") or {}).get("primary") or []}
        self.assertEqual((root_causes.get("missing_company_research") or {}).get("issuers", 0), 0)

    def test_etoro_cash_position_emits_currency(self):
        rows = _cash_position("etoro_acct", 100.0, 0.0, "USD")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["currency"], "USD")

    def test_missing_cash_currency_is_recovered_from_broker_metadata(self):
        portfolio = new_portfolio("EUR")
        portfolio["accounts"] = {"etoro_real": {"account_id": "etoro_real", "broker": "etoro", "base_currency": "USD"}}
        portfolio["fx_rates"] = {"USD": {"rate": 0.9, "as_of": "2026-12-25", "source": "test"}}
        portfolio["cash_positions"] = [
            {
                "account_id": "etoro_real",
                "cash_id": "etoro_abc_usd",
                "settled_amount": 100.0,
                "unsettled_amount": 0.0,
                "unclassified_amount": 0.0,
                "reserved_amount": 0.0,
                "locked_amount": 0.0,
            }
        ]
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 25))
        cash = computed["cash_positions"][0]
        self.assertEqual(cash["currency"], "USD")
        self.assertTrue(cash["currency_verified"])
        self.assertIn("cash_id_suffix", cash["currency_recovered_from"])
        self.assertAlmostEqual(cash["settled_base"], 90.0)
        self.assertAlmostEqual(cash["available_base"], 90.0)
        self.assertFalse(cash["conditional_base_currency_treatment"])

    def test_unrecoverable_cash_currency_is_never_silently_base_currency(self):
        portfolio = new_portfolio("EUR")
        portfolio["accounts"] = {"A": {"account_id": "A", "broker": "ibkr", "base_currency": "EUR"}}
        portfolio["cash_positions"] = [
            {
                "account_id": "A",
                "cash_id": "weird_id",
                "settled_amount": 100.0,
                "unsettled_amount": 0.0,
                "unclassified_amount": 0.0,
                "reserved_amount": 0.0,
                "locked_amount": 0.0,
            }
        ]
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 25))
        cash = computed["cash_positions"][0]
        self.assertIsNone(cash["currency"])
        self.assertFalse(cash["currency_verified"])
        self.assertTrue(cash["conditional_base_currency_treatment"])
        # Conditional nominal base inclusion in NAV, but not deployable.
        self.assertAlmostEqual(cash["settled_base"], 100.0)
        self.assertEqual(cash["available_base"], 0.0)
        self.assertEqual(computed["totals"]["available_cash"], 0.0)
        warnings = [w for w in computed["data_quality"]["warnings"] if w.get("type") == "missing_cash_currency"]
        self.assertEqual(len(warnings), 1)


class ResearchEvidenceRecoveryTests(unittest.TestCase):
    """WP7/WP10: recover statement evidence from statements-only cache and surface peer comparisons."""

    def _statements_only_analysis(self) -> dict:
        return {
            "mode": "statements_only",
            "as_of": "2025-12-31T00:00:00Z",
            "market": {"price": 100.0, "price_currency": "USD"},
            "financial_package": {
                "company_inputs": {
                    "history": [
                        {
                            "period_end": "2023-12-31",
                            "metrics": {
                                "revenue": 90.0,
                                "operating_income": 18.0,
                                "net_income": 13.0,
                                "operating_cash_flow": 16.0,
                                "capex": 4.0,
                                "depreciation_amortization": 3.0,
                                "cash_and_equivalents": 25.0,
                            },
                        },
                        {
                            "period_end": "2024-12-31",
                            "metrics": {
                                "revenue": 100.0,
                                "operating_income": 20.0,
                                "net_income": 15.0,
                                "operating_cash_flow": 18.0,
                                "capex": 5.0,
                                "depreciation_amortization": 4.0,
                                "cash_and_equivalents": 30.0,
                            },
                        },
                    ],
                    "actuals": {
                        "diluted_shares": 10.0,
                        "claim_statuses": {"cash_and_equivalents": "verified", "preferred_stock": "missing_unresolved"},
                    },
                    "facts": {},
                }
            },
            "financial_data_quality": {"claim_statuses": {"cash_and_equivalents": "verified", "preferred_stock": "missing_unresolved"}},
        }

    def test_statements_only_cache_recovers_financial_statement_evidence_without_valuation(self):
        analysis = self._statements_only_analysis()
        assessment = build_security_assessment(_issuer("S"), analysis, None, [_position("S")])
        financial = assessment["components"]["financial_performance"]
        self.assertEqual(financial["state"], "available")
        self.assertEqual(financial["source"], "financial_package.company_inputs.history")
        self.assertEqual(financial["periods_count"], 2)
        self.assertEqual(financial["latest_period_end"], "2024-12-31")
        self.assertAlmostEqual(financial["metrics"]["revenue"], 100.0)
        self.assertAlmostEqual(financial["metrics"]["diluted_shares"], 10.0)
        self.assertEqual(financial["claim_status_buckets"]["verified"], 1)
        self.assertEqual(financial["claim_status_buckets"]["missing_unresolved"], 1)
        # Statement recovery never fabricates a valuation or expected return.
        self.assertFalse(assessment["expected_return_bounded"]["available"])
        self.assertFalse(assessment["eligibility"]["point_estimate_publishable"])
        self.assertIsNone(assessment["diagnostic_expected_return"])

        base = {
            "holdings": {
                "issuer:S": {
                    "issuer_id": "S",
                    "symbol": "S",
                    "asset_class": "equity",
                    "research_eligible": True,
                    "value_base": 1000.0,
                }
            },
            "nav": 1000.0,
            "current_weights": {"issuer:S": 1.0},
            "cash_weight": 0.0,
            "investable_asset_ids": ["issuer:S"],
        }
        report = coverage_report([assessment], base=base, eligible_nav=1000.0, positions=[])
        row = next(r for r in report["per_issuer_funnel"] if r.get("ticker") == "S")
        self.assertEqual(row["stages"]["financial_statement_availability"], "available")
        self.assertEqual(row["stages"]["research_availability"], "partial")
        self.assertEqual(row["stages"]["publishable_valuation"], "unavailable")

    def test_peer_financial_comparison_surfaced_separately_from_relative_valuation_adequacy(self):
        analysis = {
            "peers": {
                "discovery_method": "SIC",
                "candidate_count": 2,
                "baskets": {
                    "business_similarity": {
                        "adequate": False,
                        "refusal_reason": "fewer_than_three_usable_peers",
                        "peers": [
                            {"ticker": "P1", "included": True, "revenue_m": 100.0, "operating_margin": 0.20},
                            {"ticker": "P2", "included": True, "revenue_m": 200.0, "operating_margin": 0.30},
                        ],
                    }
                },
            }
        }
        assessment = build_security_assessment(_issuer("S"), analysis, None, [_position("S")])
        peers = assessment["components"]["peer_availability"]
        self.assertEqual(peers["state"], "available")
        self.assertEqual(peers["comparable_peers"], 2)
        self.assertTrue(peers["economic_financial_comparison_available"])
        self.assertFalse(peers["relative_valuation_adequate"])
        self.assertEqual(peers["adequate_relative_valuation_baskets"], [])
        self.assertEqual(peers["baskets"]["business_similarity"]["useful_financial_comparisons"], 2)

        single_peer = copy.deepcopy(analysis)
        single_peer["peers"]["baskets"]["business_similarity"]["peers"] = [
            {"ticker": "P1", "included": True, "revenue_m": 100.0, "operating_margin": 0.20}
        ]
        partial = build_security_assessment(_issuer("S"), single_peer, None, [_position("S")])["components"]["peer_availability"]
        self.assertEqual(partial["state"], "partial")
        self.assertFalse(partial["economic_financial_comparison_available"])


class RiskDecisionAuditTests(unittest.TestCase):
    """WP3: integrated per-security risk/decision auditability."""

    def test_integrated_report_exposes_per_security_risk_and_decision_audit(self):
        portfolio = json.loads((ROOT / "fixtures" / "synthetic" / "portfolio" / "synthetic_portfolio.json").read_text(encoding="utf-8"))
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 25))
        with tempfile.TemporaryDirectory() as tmp:
            report = build_integrated_analysis(
                portfolio,
                computed,
                analyses_dir=Path(tmp) / "analyses",
                cache=Path(tmp) / "cache",
                as_of="2026-12-25",
                offline=True,
                estimate_only=True,
            )
        audit = report["integrated"]["risk_decision_audit"]
        self.assertEqual(audit["schema"], "m7_5_risk_decision_audit_v1")
        self.assertTrue(audit["per_security"])
        weights = audit["risk_coverage"]["weights"]
        self.assertAlmostEqual(weights["total_accounted_weight_nav"], 1.0, places=3)
        self.assertTrue(weights["reconciles"])
        self.assertGreater(weights["excluded_from_security_covariance_nav"], 0.0)
        self.assertTrue(audit["reconciliation"]["weight_reconciles"])
        self.assertTrue(audit["risk_contributions"]["reconciles"])
        vanguard = next(row for row in audit["per_security"] if row["asset_id"] == "issuer:vanguard")
        self.assertEqual(vanguard["covariance_status"], "excluded_from_security_covariance")
        self.assertTrue(vanguard["excluded_from_covariance_reasons"])
        self.assertIn("component_risk_contribution", vanguard)
        self.assertIn("optimizer_target_weight_nav", vanguard)
        self.assertIn("implementable_target_weight_nav", vanguard)
        provenance = audit["expected_return_provenance_by_holding"]
        self.assertTrue(provenance)
        self.assertTrue(all("publishable" in row and "diagnostic_only_present" in row for row in provenance))
        self.assertIn("optimizer_vs_implementable", audit)
        self.assertIn("Risk and decision auditability", render_integrated_markdown(report))


if __name__ == "__main__":
    unittest.main()
