# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,too-many-lines
"""Milestone 7.4 WP7/WP13: canonical return bases, horizons, share-count audit,
counterfactual alternatives and do-nothing semantics.

Executable invariants (WP3/WP7/WP13):
* eligible_for_valuation_driven_allocation implies a publishable point estimate;
* withheld/diagnostic valuations never become actionable expected returns;
* missing price/return never becomes zero;
* generic baseline never masquerades as company-specific research;
* material price-only vs total-return mixes withhold the active recommendation
  while numerical alternatives remain visible;
* unknown tax remains flagged with ordered conditional bounds;
* do-nothing outcomes distinguish why no action is selected.
"""

from __future__ import annotations

import unittest

from invest.portfolio.counterfactuals import (
    ALTERNATIVES,
    DEFAULT_POLICY,
    _portfolio_moments,
    _recommend,
    compare_alternatives,
)
from invest.portfolio.decision_engine import _effective_plan, _expected_map, _research_block, _summary_block
from invest.portfolio.eligibility import action_permissions
from invest.portfolio.expected_returns import (
    bounded_expected_return,
    canonical_return_basis,
    extract_valuation_inputs,
    investment_return_scenarios,
    market_baseline_fallback,
)
from invest.portfolio.multiaccount import compute_trades
from invest.portfolio.optimizer import build_investable_base
from invest.portfolio.security_assessment import build_security_assessment


def _shareholder_analysis(*, fcff, wacc, terminal_growth, shares, net_debt=0.0, dividend_yield=None, allow_implied_payout=False, cost_of_equity=None, eligibility_extra=None):
    n = len(fcff)
    df = [(1 + wacc) ** (k + 1) for k in range(n)]
    tv = fcff[-1] * (1 + terminal_growth) / (wacc - terminal_growth)
    ev = sum(fcff[k] / df[k] for k in range(n)) + tv / df[-1]
    equity = ev - net_debt
    value_ps = equity / shares
    rows = [{"year": k + 1, "fcff": fcff[k], "nopat": fcff[k] * 0.8, "depreciation_amortization": fcff[k] * 0.2, "revenue": 100.0 * (1.02**k), "share_dilution_pct": 0.0} for k in range(n)]
    bridge = {"enterprise_value": ev, "equity_value": equity, "total_debt": net_debt, "diluted_shares": shares, "value_per_share": value_ps}
    # Milestone 7.5 WP1: publication is affirmative; synthetic publishable fixtures must state it.
    eligibility = {
        "valuation_available": True,
        "point_estimate_publishable": True,
        "eligible_for_valuation_driven_allocation": True,
    }
    eligibility.update(eligibility_extra or {})
    analysis = {
        "valuation": {
            "price": value_ps,
            "base_value_per_share": value_ps,
            "forecast": {"rows": rows},
            "methods": [{"template_id": "consolidated_fcff_dcf", "calculations": {"equity_bridge": bridge, "discounting": {"discount_factors": df, "terminal_value": tv}}}],
            "cost_of_capital": {"wacc": wacc, "terminal_growth": terminal_growth},
            "valuation_currency": "EUR",
        },
        "confidence": {"confidence_label": "high"},
        "eligibility": eligibility,
    }
    if dividend_yield is not None:
        analysis["dividend_yield"] = dividend_yield
    if cost_of_equity is not None:
        analysis["cost_of_equity"] = cost_of_equity
    if allow_implied_payout:
        analysis["allow_implied_payout"] = True
    return analysis


def _verified(rate, downside):
    return {
        "expected_return": rate,
        "downside": downside,
        "upside": rate + 0.1,
        "available": True,
        "company_specific": True,
        "basis": "company_valuation",
        "return_basis": "price_return_plus_reported_dividends",
        "distribution_available": True,
        "total_return_conditional": False,
        "confidence": "high",
    }


def _price_only(rate, downside):
    return {
        "expected_return": rate,
        "downside": downside,
        "upside": rate + 0.1,
        "available": True,
        "company_specific": True,
        "basis": "company_valuation",
        "return_basis": "price_return_only_distributions_unavailable",
        "distribution_available": False,
        "total_return_conditional": True,
        "confidence": "high",
    }


def _legacy_company(rate, downside):
    return {"expected_return": rate, "downside": downside, "available": True, "company_specific": True}


def _generic(rate=0.05):
    return {
        "expected_return": rate,
        "available": True,
        "company_specific": False,
        "basis": "market_baseline_fallback",
        "return_basis": "generic_market_baseline",
        "canonical_return_basis": "generic_market_baseline",
    }


def _computed(holdings, *, cash=0.0):
    positions = []
    for row in holdings:
        positions.append(
            {
                "lot_id": f"lot_{row['symbol']}",
                "listing_id": f"listing_{row['symbol']}",
                "instrument_id": f"inst_{row['symbol']}",
                "issuer_id": row.get("issuer_id", row["symbol"]),
                "issuer_name": row["symbol"],
                "symbol": row["symbol"],
                "name": row["symbol"],
                "asset_class": row.get("asset_class", "equity"),
                "currency": "EUR",
                "quantity": row["quantity"],
                "market_price": row["price"],
                "market_value_local": row["quantity"] * row["price"],
                "market_value_base": row["quantity"] * row["price"],
                "cost_basis_base": row["quantity"] * row["price"],
                "nontradable": False,
                "restricted": False,
                "external_asset": False,
                "account_id": "A",
                "price_date": "2026-01-01",
                "sector": "Tech",
                "country": "US",
            }
        )
    nav = sum(p["market_value_base"] for p in positions) + cash
    return {
        "portfolio_id": "test",
        "as_of": "2026-01-01",
        "base_currency": "EUR",
        "positions": positions,
        "cash_positions": [{"account_id": "A", "currency": "EUR", "available_base": cash, "settled_base": cash, "reserved_base": 0.0, "unsettled_base": 0.0, "unclassified_base": 0.0}],
        "accounts": {"A": {"account_id": "A", "broker": "ibkr", "available_cash": cash}},
        "pending_orders": [],
        "totals": {"total_net_assets": nav, "available_cash": cash, "illiquid_or_restricted_value": 0.0, "invested_value": nav - cash},
        "restricted_assets": {"restricted_positions": []},
    }


def _actionable():
    computed = _computed(
        [{"symbol": "A", "quantity": 10, "price": 100.0, "asset_class": "equity"}, {"symbol": "B", "quantity": 30, "price": 100.0, "asset_class": "equity"}],
        cash=0.0,
    )
    base = build_investable_base(computed, [{"issuer_id": sym, "ticker": sym} for sym in ("A", "B")])
    cur = {aid: base["current_investable_weights"].get(aid, 0.0) for aid in base["holdings"]}
    return base, computed, cur


def _compare(base, computed, cur, target, er, *, base_extra=None, apply_tax=None, policy=None):
    base2 = dict(base, **(base_extra or {}))

    def bp(weights):
        return compute_trades(base2, weights, computed)

    kwargs = {}
    if apply_tax is not None:
        kwargs["apply_tax"] = apply_tax
    if policy is not None:
        kwargs["policy"] = policy
    return compare_alternatives(base2, current_weights=cur, target_weights=target, cash_weight=base.get("cash_weight") or 0.0, expected_returns=er, build_plan=bp, nav=base["nav"], **kwargs)


class CanonicalBasisTests(unittest.TestCase):
    def test_production_price_only_and_verified(self):
        self.assertEqual(canonical_return_basis(_price_only(0.1, 0.0)), "price_only_return")
        self.assertEqual(canonical_return_basis(_verified(0.1, 0.0)), "verified_total_return")

    def test_conditional_implied_payout_is_conditional_total(self):
        row = {
            "expected_return": 0.1,
            "company_specific": True,
            "distribution_basis": "conditional_implied_payout_gordon_cost_of_equity",
            "distribution_available": True,
            "total_return_conditional": False,
        }
        self.assertEqual(canonical_return_basis(row), "conditional_total_return")
        row2 = {"expected_return": 0.1, "company_specific": True, "distribution_available": True, "total_return_conditional": True}
        self.assertEqual(canonical_return_basis(row2), "conditional_total_return")

    def test_generic_strategic_cash_missing(self):
        self.assertEqual(canonical_return_basis(market_baseline_fallback(0.05)), "generic_market_baseline")
        self.assertFalse(market_baseline_fallback(0.05)["company_specific"])
        self.assertEqual(canonical_return_basis({"expected_return": 0.04, "basis": "strategic_asset_class_baseline"}), "strategic_asset_class_baseline")
        self.assertEqual(canonical_return_basis({"expected_return": 0.04, "return_basis": "asset_class_baseline"}), "strategic_asset_class_baseline")
        self.assertEqual(canonical_return_basis({"basis": "cash"}), "cash")
        self.assertEqual(canonical_return_basis({"expected_return": None, "company_specific": True}), "missing")
        self.assertEqual(canonical_return_basis({}), "missing")
        self.assertEqual(canonical_return_basis(None), "missing")

    def test_legacy_rows(self):
        self.assertEqual(canonical_return_basis({"expected_return": 0.1, "company_specific": True}), "price_only_return")
        self.assertEqual(canonical_return_basis({"expected_return": 0.05, "available": True}), "generic_market_baseline")
        self.assertEqual(
            canonical_return_basis({"expected_return": 0.1, "company_specific": True, "total_return_conditional": True, "distribution_available": False}),
            "price_only_return",
        )

    def test_explicit_canonical_names_pass_through(self):
        self.assertEqual(canonical_return_basis({"expected_return": 0.1, "canonical_return_basis": "conditional_total_return"}), "conditional_total_return")
        self.assertEqual(canonical_return_basis({"expected_return": 0.1, "return_basis": "verified_total_return"}), "verified_total_return")

    def test_bounded_paths_carry_canonical(self):
        price_only = bounded_expected_return(investment_return_scenarios(_shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0)))
        self.assertEqual(price_only["canonical_return_basis"], "price_only_return")
        verified = bounded_expected_return(investment_return_scenarios(_shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0, dividend_yield=0.03)))
        self.assertEqual(verified["canonical_return_basis"], "verified_total_return")
        conditional = bounded_expected_return(
            investment_return_scenarios(_shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.02, shares=100.0, cost_of_equity=0.09, allow_implied_payout=True))
        )
        self.assertEqual(conditional["canonical_return_basis"], "conditional_total_return")
        refused = bounded_expected_return({"status": "insufficient_evidence"})
        self.assertEqual(refused["canonical_return_basis"], "missing")
        self.assertIsNone(refused["expected_return"])


class HorizonTests(unittest.TestCase):
    def test_all_horizons_annualized_and_cumulative_with_uncertainty(self):
        scenarios = investment_return_scenarios(_shareholder_analysis(fcff=[8.0, 8.4, 8.8, 9.2, 9.6], wacc=0.08, terminal_growth=0.02, shares=100.0, dividend_yield=0.03))
        self.assertEqual(scenarios["horizons_supported"], [1, 3, 5, 10])
        self.assertEqual(scenarios["canonical_return_basis"], "verified_total_return")
        for horizon in (1, 3, 5, 10):
            row = scenarios["horizons"][str(horizon)]
            self.assertTrue(row["available"], horizon)
            self.assertEqual(row["cumulative_return_central"], row["total_return_central"])
            self.assertEqual(row["annualized_return_central"], row["cagr_central"])
            self.assertLessEqual(row["cumulative_return_bear"], row["cumulative_return_central"])
            self.assertLessEqual(row["cumulative_return_central"], row["cumulative_return_bull"])
            self.assertLessEqual(row["annualized_return_bear"], row["annualized_return_central"])
            self.assertLessEqual(row["annualized_return_central"], row["annualized_return_bull"])
            self.assertGreater(row["uncertainty_band"], 0)
            self.assertEqual(row["canonical_return_basis"], "verified_total_return")
            self.assertEqual(row["source_provenance"]["distribution_basis"], "reported_distribution")
        self.assertEqual(scenarios["expected_return_cumulative"], scenarios["horizons"]["5"]["total_return_central"])

    def test_price_only_horizons_labelled(self):
        scenarios = investment_return_scenarios(_shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0))
        self.assertEqual(scenarios["canonical_return_basis"], "price_only_return")
        for row in scenarios["horizons"].values():
            self.assertEqual(row["canonical_return_basis"], "price_only_return")
            self.assertIn("price_return_only", row["return_basis"])


class PublicationInvariantTests(unittest.TestCase):
    def test_eligible_implies_publishable_enforced(self):
        analysis = _shareholder_analysis(
            fcff=[8.0] * 5,
            wacc=0.08,
            terminal_growth=0.0,
            shares=100.0,
            eligibility_extra={"point_estimate_publishable": False, "eligible_for_valuation_driven_allocation": True},
        )
        scenarios = investment_return_scenarios(analysis)
        self.assertEqual(scenarios["status"], "insufficient_evidence")
        self.assertEqual(scenarios["refusal_reason"], "valuation_withheld_not_publishable")
        bounded = bounded_expected_return(scenarios)
        self.assertFalse(bounded["available"])
        self.assertIsNone(bounded["expected_return"])
        self.assertEqual(bounded["canonical_return_basis"], "missing")

    def test_diagnostic_valuation_never_used(self):
        analysis = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0, eligibility_extra={"point_estimate_publishable": False})
        analysis["valuation"]["base_value_per_share"] = None
        analysis["diagnostic_valuation"] = {"base_value_per_share": 999.0}
        analysis["base_value_per_share_published"] = None
        scenarios = investment_return_scenarios(analysis)
        self.assertEqual(scenarios["status"], "insufficient_evidence")
        self.assertIsNone(scenarios["base_value_per_share"])
        self.assertFalse(bounded_expected_return(scenarios)["available"])

    def test_publishable_true_is_available(self):
        analysis = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0, eligibility_extra={"point_estimate_publishable": True})
        bounded = bounded_expected_return(investment_return_scenarios(analysis))
        self.assertTrue(bounded["available"])
        self.assertTrue(bounded["company_specific"])

    def test_missing_price_never_zero(self):
        analysis = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0)
        analysis["valuation"]["price"] = None
        scenarios = investment_return_scenarios(analysis)
        self.assertEqual(scenarios["refusal_reason"], "missing_market_price")
        bounded = bounded_expected_return(scenarios)
        self.assertIsNone(bounded["expected_return"])
        self.assertFalse(bounded["available"])

    def test_action_permissions_block_withheld_point_estimate(self):
        assessment = {
            "issuer_id": "X",
            "components": {
                "red_flags": {"state": "available", "purchase_eligibility": "allowed", "highest_severity": "none"},
                "intrinsic_valuation": {"state": "available"},
            },
            "eligibility": {
                "valuation_available": True,
                "manual_review_required": False,
                "point_estimate_publishable": False,
                "eligible_for_valuation_driven_allocation": True,
            },
            "expected_return_bounded": {"available": True, "expected_return": 0.08, "company_specific": True},
        }
        perms = action_permissions(assessment)
        self.assertEqual(perms["actions"]["valuation_driven_optimization"]["permission"], "blocked")
        self.assertEqual(perms["actions"]["increase_existing_position"]["permission"], "blocked")
        assessment["eligibility"]["point_estimate_publishable"] = True
        perms = action_permissions(assessment)
        self.assertEqual(perms["actions"]["valuation_driven_optimization"]["permission"], "permitted")


class ShareCountAuditTests(unittest.TestCase):
    def _inputs(self, analysis):
        return extract_valuation_inputs(analysis)

    def test_denominator_distinct_from_current_outstanding(self):
        bridge = {
            "valuation_denominator_shares": 399.0,
            "denominator_basis": "diluted_weighted_average_from_earnings_release",
            "shares_outstanding_period_end": 410.5,
            "prior_diluted_shares": 427.0,
        }
        analysis = {
            "valuation": {
                "claims": {"diluted_shares": 399.0},
                "base_value_per_share": 10.0,
                "price": 9.0,
                "forecast": {"rows": [{"share_dilution_pct": -0.02}]},
            },
            "profile": {"shares": 399.0, "actuals": {"diluted_shares": 399.0, "shares_outstanding": 410.5}, "share_count_bridge": bridge},
            "share_count_bridge": bridge,
            "claims": {"diluted_shares": 399.0},
            "market": {"price": 9.0},
        }
        inputs = self._inputs(analysis)
        audit = inputs["share_count_audit"]
        self.assertEqual(inputs["shares"], 399.0)
        self.assertEqual(audit["valuation_denominator_shares"], 399.0)
        self.assertEqual(audit["weighted_average_diluted_shares"], 399.0)
        self.assertEqual(audit["current_shares_outstanding"], 410.5)
        self.assertEqual(inputs["shares_outstanding_current"], 410.5)
        self.assertEqual(audit["prior_diluted_shares"], 427.0)
        self.assertEqual(audit["forecast_label"], "buyback")
        self.assertAlmostEqual(audit["forecast_diluted_shares"]["5"], 399.0 * 0.98**5, places=6)
        self.assertIsNone(audit["substitution_warning"])

    def test_outstanding_fallback_is_labelled_not_weighted_average(self):
        bridge = {"valuation_denominator_shares": 4166.763453, "denominator_basis": "shares_outstanding_fallback", "shares_outstanding_period_end": 4166.763453}
        analysis = {
            "valuation": {"claims": {"diluted_shares": 4166.763453}, "base_value_per_share": 10.0, "price": 9.0, "forecast": {"rows": []}},
            "profile": {"actuals": {"diluted_shares": 4166.763453, "shares_outstanding": 4166.763453, "share_basis": "shares_outstanding_fallback"}, "share_count_bridge": bridge},
            "market": {"price": 9.0},
        }
        audit = self._inputs(analysis)["share_count_audit"]
        self.assertEqual(audit["denominator_basis"], "shares_outstanding_fallback")
        self.assertIsNone(audit["weighted_average_diluted_shares"])
        self.assertIsNotNone(audit["substitution_warning"])
        self.assertAlmostEqual(audit["current_shares_outstanding"], 4166.763453, places=6)

    def test_adr_ratio_preserved_without_double_division(self):
        analysis = {
            "valuation": {"claims": {"diluted_shares": 50.0}, "base_value_per_share": 10.0, "price": 9.0, "forecast": {"rows": []}},
            "profile": {"shares": 50.0},
            "ads_ratio_estimate": {"ratio": 2.0},
            "market": {"price": 9.0},
        }
        inputs = self._inputs(analysis)
        self.assertEqual(inputs["shares"], 50.0)
        self.assertEqual(inputs["share_count_audit"]["adr_ratio_ordinary_shares_per_unit"], 2.0)
        self.assertEqual(inputs["share_count_audit"]["denominator_source"], "valuation.claims.diluted_shares")

    def test_legacy_unknown_share_concepts_stay_unknown(self):
        analysis = {"valuation": {"claims": {"diluted_shares": 10.0}, "base_value_per_share": 10.0, "price": 9.0}, "market": {"price": 9.0}}
        audit = self._inputs(analysis)["share_count_audit"]
        self.assertIsNone(audit["current_shares_outstanding"])
        self.assertIsNone(audit["weighted_average_diluted_shares"])
        self.assertIsNone(audit["denominator_basis"])
        self.assertEqual(audit["forecast_label"], "unknown")


class BasisCompatibilityTests(unittest.TestCase):
    def test_verified_plus_conditional_compatible_price_only_not(self):
        conditional = {
            "expected_return": 0.08,
            "company_specific": True,
            "downside": 0.0,
            "distribution_basis": "conditional_implied_payout_gordon_cost_of_equity",
            "distribution_available": True,
            "total_return_conditional": False,
        }
        moments = _portfolio_moments({"A": 0.5, "B": 0.5}, {"A": _verified(0.1, 0.0), "B": conditional})
        self.assertTrue(moments["return_bases_compatible"])
        self.assertEqual(moments["return_basis_mix"], {"conditional_total_return": 0.5, "verified_total_return": 0.5})

        moments = _portfolio_moments({"A": 0.5, "B": 0.5}, {"A": _verified(0.1, 0.0), "B": _price_only(0.02, -0.1)})
        self.assertFalse(moments["return_bases_compatible"])
        self.assertEqual(set(moments["basis_compatibility"]["material_groups"]), {"total_return", "price_only"})
        # Numerical alternative remains visible.
        self.assertAlmostEqual(moments["expected_annual_return"], 0.06, places=9)

    def test_generic_mix_is_incompatible_and_cash_is_not(self):
        moments = _portfolio_moments({"A": 0.5, "B": 0.5}, {"A": _verified(0.1, 0.0), "B": _generic()})
        self.assertFalse(moments["return_bases_compatible"])
        moments = _portfolio_moments({"A": 0.9, "C": 0.1}, {"A": _verified(0.1, 0.0), "C": {"basis": "cash", "expected_return": 0.0}})
        self.assertTrue(moments["return_bases_compatible"])
        self.assertEqual(moments["return_basis_by_asset"]["C"], "cash")

    def test_missing_never_zero(self):
        moments = _portfolio_moments({"A": 1.0}, {})
        self.assertIsNone(moments["expected_annual_return"])
        self.assertIsNone(moments["expected_annual_return_on_covered"])
        self.assertEqual(moments["return_basis_mix"], {"missing": 1.0})
        self.assertAlmostEqual(moments["unresolved_weight"], 1.0, places=9)

    def test_mixed_total_price_withholds_active_recommendation(self):
        base, computed, cur = _actionable()
        target = dict(cur)
        target["issuer:A"] = cur["issuer:A"] + 0.3
        target["issuer:B"] = max(0.0, cur["issuer:B"] - 0.3)
        mixed = {"issuer:A": _verified(0.6, 0.2), "issuer:B": _price_only(-0.1, -0.2)}
        cf = _compare(base, computed, cur, target, mixed)
        self.assertGreater(cf["alternatives"]["apply"]["executed_trades"], 0)
        self.assertIsNotNone(cf["alternatives"]["apply"]["wealth_after_known_taxes"])
        self.assertFalse(cf["alternatives"]["apply"]["return_bases_compatible"])
        self.assertEqual(cf["recommendation"]["selection"], "do_nothing")
        self.assertEqual(cf["recommendation"]["status"], "withheld_incompatible_return_bases")
        self.assertEqual(cf["recommendation"]["reason_code"], "incompatible_return_bases")

    def test_uniform_bases_still_select_apply(self):
        base, computed, cur = _actionable()
        target = dict(cur)
        target["issuer:A"] = cur["issuer:A"] + 0.3
        target["issuer:B"] = max(0.0, cur["issuer:B"] - 0.3)
        both_verified = {"issuer:A": _verified(0.6, 0.2), "issuer:B": _verified(-0.1, -0.2)}
        self.assertEqual(_compare(base, computed, cur, target, both_verified)["recommendation"]["selection"], "apply")
        both_price = {"issuer:A": _price_only(0.6, 0.2), "issuer:B": _price_only(-0.1, -0.2)}
        self.assertEqual(_compare(base, computed, cur, target, both_price)["recommendation"]["selection"], "apply")


class ProvenanceTests(unittest.TestCase):
    def test_provenance_proportions(self):
        weights = {"A": 0.5, "B": 0.3, "C": 0.1, "D": 0.1}
        er = {"A": _verified(0.10, 0.0), "B": _generic(0.05), "C": {"basis": "cash", "expected_return": 0.0}}
        moments = _portfolio_moments(weights, er)
        prov = moments["return_basis_provenance"]
        self.assertEqual(prov, moments["expected_return_provenance"])
        cats = prov["categories"]
        self.assertAlmostEqual(cats["company_specific_financial_research"]["weight_fraction"], 0.5, places=9)
        self.assertAlmostEqual(cats["generic_fallback"]["weight_fraction"], 0.3, places=9)
        self.assertAlmostEqual(cats["cash_assumptions"]["weight_fraction"], 0.1, places=9)
        self.assertAlmostEqual(cats["unresolved_exposures"]["weight_fraction"], 0.1, places=9)
        self.assertAlmostEqual(sum(c["weight_fraction"] for c in cats.values()), 1.0, places=9)
        self.assertAlmostEqual(cats["company_specific_financial_research"]["expected_return_contribution"], 0.05, places=9)
        self.assertAlmostEqual(cats["generic_fallback"]["expected_return_contribution"], 0.015, places=9)
        self.assertIsNone(cats["unresolved_exposures"]["expected_return_contribution"])
        self.assertAlmostEqual(cats["company_specific_financial_research"]["share_of_covered_expected_return"], 0.05 / 0.065, places=6)
        self.assertEqual(moments["return_classification_weight"], {"company_specific": 0.5, "baseline": 0.3, "cash": 0.1, "missing": 0.1})

    def test_compare_top_level_provenance(self):
        base, computed, cur = _actionable()
        cf = _compare(base, computed, cur, cur, {"issuer:A": _legacy_company(0.1, 0.0), "issuer:B": _legacy_company(0.1, 0.0)})
        self.assertIsNotNone(cf["expected_return_provenance"])
        self.assertEqual(cf["expected_return_provenance"], cf["return_basis_provenance"])
        self.assertEqual(cf["expected_return_provenance"], cf["alternatives"]["do_nothing"]["return_basis_provenance"])
        self.assertAlmostEqual(cf["expected_return_provenance"]["company_specific_financial_research_weight_fraction"], 1.0, places=9)

    def test_expected_map_preserves_canonical_and_withheld_guard(self):
        price_only_analysis = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0)
        assessment = build_security_assessment({"issuer_id": "X", "ticker": "X"}, price_only_analysis, None)
        row = _expected_map([assessment])["issuer:X"]
        self.assertEqual(row["canonical_return_basis"], "price_only_return")
        self.assertTrue(row["company_specific"])

        verified_analysis = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0, dividend_yield=0.03)
        assessment = build_security_assessment({"issuer_id": "Y", "ticker": "Y"}, verified_analysis, None)
        self.assertEqual(_expected_map([assessment])["issuer:Y"]["canonical_return_basis"], "verified_total_return")

        withheld = {
            "issuer_id": "Z",
            "expected_return_bounded": {"available": True, "expected_return": 0.2, "basis": "dcf_roll_forward_company_valuation", "company_specific": True},
            "eligibility": {"point_estimate_publishable": False},
        }
        row = _expected_map([withheld])["issuer:Z"]
        self.assertFalse(row["company_specific"])
        self.assertEqual(row["canonical_return_basis"], "generic_market_baseline")

    def test_generic_only_do_nothing_says_insufficient_not_optimal(self):
        base, computed, cur = _actionable()
        cf = _compare(base, computed, cur, cur, {"issuer:A": _generic(), "issuer:B": _generic()})
        rec = cf["recommendation"]
        self.assertEqual(rec["selection"], "do_nothing")
        self.assertEqual(rec["status"], "withheld_insufficient_research")
        self.assertEqual(rec["reason_code"], "insufficient_company_specific_research")
        self.assertIn("NOT a proven-optimal", rec["reason"])
        self.assertAlmostEqual(cf["expected_return_provenance"]["generic_fallback_weight_fraction"], 1.0, places=9)
        self.assertAlmostEqual(cf["expected_return_provenance"]["company_specific_financial_research_weight_fraction"], 0.0, places=9)

    def test_research_and_summary_blocks_carry_provenance(self):
        provenance = {"company_specific_financial_research_weight_fraction": 0.25}
        block = _research_block([], {}, counterfactual={"expected_return_provenance": provenance, "alternatives": {}})
        self.assertEqual(block["expected_return_provenance"], provenance)
        self.assertEqual(block["return_basis_provenance"], provenance)
        summary = _summary_block(
            computations={"totals": {}},
            redflags={},
            decisions={"by_classification": {}},
            counterfactual={
                "recommendation": {"selection": "do_nothing", "status": "feasible_do_nothing", "reason_code": "insufficient_company_specific_research"},
                "expected_return_provenance": provenance,
            },
            optimizer_result={},
        )
        self.assertEqual(summary["counterfactual_reason_code"], "insufficient_company_specific_research")
        self.assertEqual(summary["expected_return_provenance"], provenance)


class CounterfactualAlternativesTests(unittest.TestCase):
    def test_required_alternatives_present_and_unavailable_are_explicit(self):
        required = {
            "do_nothing",
            "apply",
            "lower_turnover",
            "cash_only",
            "contributions_only",
            "risk_reduction_only",
            "strategic_adjustment",
            "deferred_pending_research",
        }
        self.assertTrue(required.issubset(set(ALTERNATIVES)))
        base, computed, cur = _actionable()
        cf = _compare(base, computed, cur, cur, {"issuer:A": _legacy_company(0.1, 0.0), "issuer:B": _legacy_company(0.1, 0.0)})
        self.assertTrue(required.issubset(set(cf["alternatives"])))
        self.assertTrue(required.issubset(set(cf["recommendation"]["candidates"])))

        contributions = cf["alternatives"]["contributions_only"]
        self.assertFalse(contributions["available"])
        self.assertIn("contributions not provided", contributions["availability_reason"])
        self.assertEqual(contributions["executed_trades"], 0)
        self.assertEqual(contributions["weights"], cur)

        strategic = cf["alternatives"]["strategic_adjustment"]
        self.assertFalse(strategic["available"])
        self.assertIn("strategic target", strategic["availability_reason"].lower())
        self.assertEqual(strategic["executed_trades"], 0)
        self.assertEqual(strategic["weights"], cur)

        deferred = cf["alternatives"]["deferred_pending_research"]
        self.assertTrue(deferred["available"])
        self.assertEqual(deferred["alternative_status"], "deferred_pending_research")
        self.assertTrue(deferred["deferred_pending_research"])
        self.assertEqual(deferred["executed_trades"], 0)
        self.assertEqual(deferred["weights"], cur)
        self.assertIn("deferred pending research", cf["recommendation"]["rejections"]["deferred_pending_research"])

    def test_contributions_only_uses_current_weights_and_never_sells(self):
        base, computed, cur = _actionable()
        cf = _compare(base, computed, cur, cur, {"issuer:A": _legacy_company(0.6, 0.2), "issuer:B": _legacy_company(-0.1, -0.2)}, base_extra={"contributions": 1000.0})
        scenario = cf["alternatives"]["contributions_only"]
        self.assertTrue(scenario["available"])
        self.assertEqual(scenario["target_weights"], cur)

    def test_strategic_adjustment_uses_explicit_targets(self):
        base, computed, cur = _actionable()
        supplied = {"issuer:A": 0.6, "issuer:B": 0.4}
        cf = _compare(base, computed, cur, cur, {"issuer:A": _legacy_company(0.1, 0.0), "issuer:B": _legacy_company(0.1, 0.0)}, base_extra={"strategic_target_weights": supplied})
        scenario = cf["alternatives"]["strategic_adjustment"]
        self.assertTrue(scenario["available"])
        self.assertEqual(scenario["target_weights"], supplied)

    def test_risk_reduction_only_reduces_negative_downside_without_purchases(self):
        base, computed, cur = _actionable()
        cf = _compare(base, computed, cur, cur, {"issuer:A": _legacy_company(0.1, -0.2), "issuer:B": _legacy_company(0.1, 0.1)})
        scenario = cf["alternatives"]["risk_reduction_only"]
        self.assertTrue(scenario["available"])
        self.assertAlmostEqual(scenario["target_weights"]["issuer:A"], 0.75 * cur["issuer:A"], places=9)
        self.assertAlmostEqual(scenario["target_weights"]["issuer:B"], cur["issuer:B"], places=9)
        for asset_id, weight in scenario["target_weights"].items():
            self.assertLessEqual(weight, cur[asset_id] + 1e-12)

    def test_unknown_tax_remains_flagged(self):
        base, computed, cur = _actionable()
        target = dict(cur)
        target["issuer:A"] = cur["issuer:A"] + 0.3
        target["issuer:B"] = max(0.0, cur["issuer:B"] - 0.3)

        def unknown_tax(plan):
            for sell in plan.get("sells") or []:
                sell["tax"] = {"estimate": {"status": "unknown", "tax": None}}
            return plan

        cf = _compare(base, computed, cur, target, {"issuer:A": _legacy_company(0.6, 0.2), "issuer:B": _legacy_company(-0.1, -0.2)}, apply_tax=unknown_tax)
        apply_scenario = cf["alternatives"]["apply"]
        self.assertFalse(apply_scenario["tax_known"])
        self.assertFalse(apply_scenario["recommendation_eligible"])
        self.assertGreater(apply_scenario["unknown_tax_fraction_base"], 0.0)
        self.assertLessEqual(apply_scenario["conditional_net_wealth_low"], apply_scenario["conditional_net_wealth_high"])
        self.assertNotEqual(cf["recommendation"]["selection"], "apply")


def _scen(wealth, *, trades=1, gross=None, downside_wealth=0.85, feasible=True, eligible=True, company_fraction=None, compatible=None, compat_reason=None):
    scenario = {
        "executed_trades": trades,
        "recommendation_eligible": eligible,
        "feasibility": feasible,
        "available": True,
        "wealth_after_known_taxes": wealth,
        "conditional_net_wealth_low": wealth,
        "conditional_net_wealth_high": wealth,
        "downside_wealth_after_known_taxes": downside_wealth,
        "gross_wealth_multiplier": wealth if gross is None else gross,
        "volatility": 0.15,
        "concentration": {"hhi": 0.2},
        "turnover": 0.1,
        "unresolved_weight": 0.0,
    }
    if company_fraction is not None:
        scenario["return_basis_provenance"] = {"company_specific_financial_research_weight_fraction": company_fraction}
    if compatible is not None:
        scenario["return_bases_compatible"] = compatible
        scenario["basis_compatibility"] = {"compatible": compatible, "reason": compat_reason}
    return scenario


class DoNothingSemanticsTests(unittest.TestCase):
    def _rec(self, apply_scenario, base_scenario=None):
        base = base_scenario if base_scenario is not None else _scen(1.20, trades=0, downside_wealth=0.80)
        scenarios = {"do_nothing": base, "apply": apply_scenario}
        return _recommend(scenarios, policy=DEFAULT_POLICY, nav=100000.0)

    def test_insignificant_improvement(self):
        rec = self._rec(_scen(1.201))
        self.assertEqual(rec["status"], "feasible_do_nothing")
        self.assertEqual(rec["reason_code"], "improvements_economically_insignificant")

    def test_costs_exceed_gross_benefits(self):
        rec = self._rec(_scen(1.19, gross=1.30))
        self.assertEqual(rec["reason_code"], "costs_exceed_expected_benefits")

    def test_current_portfolio_preferable(self):
        rec = self._rec(_scen(1.19, gross=1.19))
        self.assertEqual(rec["reason_code"], "current_portfolio_preferable")

    def test_restrictions_prevent_improvements(self):
        rec = self._rec(_scen(1.30, feasible=False))
        self.assertEqual(rec["status"], "feasible_do_nothing")
        self.assertEqual(rec["reason_code"], "restrictions_prevent_improvements")

    def test_infeasible_mandate(self):
        rec = self._rec(_scen(1.30, feasible=False), base_scenario=_scen(1.20, trades=0, feasible=False))
        self.assertEqual(rec["status"], "infeasible")
        self.assertEqual(rec["reason_code"], "infeasible_mandate")

    def test_insufficient_research_not_optimal(self):
        rec = self._rec(_scen(1.20, trades=0), base_scenario=_scen(1.20, trades=0, company_fraction=0.0))
        self.assertEqual(rec["reason_code"], "insufficient_company_specific_research")
        self.assertIn("NOT a proven-optimal", rec["reason"])

    def test_incompatible_bases_withheld_direct(self):
        base = _scen(1.20, trades=0, compatible=False, compat_reason="mix of total and price-only")
        rec = self._rec(_scen(1.30), base_scenario=base)
        self.assertEqual(rec["selection"], "do_nothing")
        self.assertEqual(rec["status"], "withheld_incompatible_return_bases")
        self.assertEqual(rec["reason_code"], "incompatible_return_bases")

    def test_legacy_scenarios_without_basis_fields_still_select(self):
        rec = self._rec(_scen(1.30))
        self.assertEqual(rec["selection"], "apply")
        self.assertEqual(rec["status"], "recommended")


class EffectivePlanTests(unittest.TestCase):
    def _call(self, selection, selected_target=None):
        calls = []

        def build_trades(weights):
            calls.append(dict(weights))
            return {"trades": [{"asset_id": "x"}], "cash": {}}

        effective, trades = _effective_plan(
            selection=selection,
            base={},
            full_targets={"issuer:A": 0.9},
            current_weights={"issuer:A": 0.5},
            cash_weight=0.5,
            trades_full={"trades": [{"asset_id": "full"}], "cash": {}},
            build_trades=build_trades,
            no_sales=False,
            selected_target_weights=selected_target,
        )
        return effective, trades, calls

    def test_contributions_only_builds_from_current(self):
        effective, _trades, calls = self._call("contributions_only")
        self.assertEqual(effective, {"issuer:A": 0.5})
        self.assertEqual(calls, [{"issuer:A": 0.5}])

    def test_risk_reduction_uses_selected_target(self):
        effective, _trades, calls = self._call("risk_reduction_only", selected_target={"issuer:A": 0.25})
        self.assertEqual(effective, {"issuer:A": 0.25})
        self.assertEqual(calls, [{"issuer:A": 0.25}])

    def test_deferred_yields_no_trades(self):
        effective, trades, calls = self._call("deferred_pending_research")
        self.assertEqual(effective, {"issuer:A": 0.5})
        self.assertEqual(trades["trades"], [])
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
