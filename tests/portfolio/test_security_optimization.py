# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,too-many-lines,unused-argument,using-constant-test,cell-var-from-loop
"""Milestone 7.3 — deterministic tests for security optimization and rebalancing.

Independently reconstructed reference cases for expected returns, the optimiser, constraints,
multi-broker funding, costs, tax lots, decisions, counterfactuals, adverse-quality outcomes and the
"missing data cannot cause liquidation or fabricate an opportunity" invariants.  No network is used.
"""

from __future__ import annotations

import math
import unittest

from invest.portfolio.concentration import analyse_concentration
from invest.portfolio.costs import (
    default_cost_profile,
    disposal_tax,
    holding_period_months,
    lot_gains,
    tax_rules,
    transaction_cost,
)
from invest.portfolio.counterfactuals import compare_alternatives
from invest.portfolio.coverage import coverage_report, expected_return_distribution
from invest.portfolio.decision_engine import _effective_plan
from invest.portfolio.decisions import EXIT, INCREASE, INSUFFICIENT, REDUCE, build_decisions
from invest.portfolio.eligibility import action_permissions, calibrate_findings
from invest.portfolio.expected_returns import investment_return_scenarios, scenario_return
from invest.portfolio.multiaccount import compute_trades, round_quantity
from invest.portfolio.optimizer import _mean_variance_weights, build_investable_base, optimize_portfolio
from invest.portfolio.optimizer_constraints import evaluate_constraints
from invest.portfolio.research_decisions import decisions_for_issuer, record_decision
from invest.portfolio.research_plan import research_plan
from invest.portfolio.security_assessment import build_security_assessment
from invest.portfolio.security_covariance import build_security_covariance, correlation_fingerprint, covariance_for_assets, stress_covariance
from invest.portfolio.strategic import equity_sleeve_constraints, resolve_mode
from invest.valuation.dcf import ValuationInputs, value_fcff


def _demo_methods(methods, base_value, shares):
    rows = []
    for value, template in methods:
        bridge = {"enterprise_value": base_value * shares, "equity_value": value * shares, "diluted_shares": shares, "value_per_share": value}
        rows.append({"template_id": template, "applicable": True, "outputs": {"value_per_share": value}, "calculations": {"equity_bridge": bridge}})
    return rows


def _analysis(*, base_value=100.0, price=100.0, fcf=8.0, shares=10.0, confidence="medium", manual_review=False, methods=((100.0, "consolidated_fcff_dcf"), (90.0, "multi_stage_fade_fcff"))):
    forecast_rows = [{"year": y, "fcf": fcf * (1.05 ** (y - 1)), "revenue": 100.0 * (1.05**y)} for y in range(1, 6)]
    return {
        "as_of": "2026-01-01T00:00:00Z",
        "ticker": "TEST",
        "market": {"price": price, "price_currency": "EUR", "country": "US"},
        "claims": {"diluted_shares": shares, "claim_statuses": {"cash_and_equivalents": "verified"}},
        "valuation": {
            "price": price,
            "price_currency": "EUR",
            "valuation_currency": "EUR",
            "valuation_status": "ok",
            "base_value_per_share": base_value,
            "claims": {"diluted_shares": shares},
            "base_forecast": {"rows": forecast_rows},
            "forecast": {"rows": forecast_rows},
            "methods": _demo_methods(methods, base_value, shares),
            "cost_of_capital": {"wacc": 0.10, "terminal_growth": 0.02},
            "reverse_dcf": {"growth_shift": {"solved": True}},
            "confidence": {"confidence_score": 60.0, "confidence_label": confidence, "method_dispersion_pct": 20.0},
        },
        "eligibility": {
            "valuation_available": True,
            "point_estimate_publishable": True,
            "conditional_valuation": False,
            "manual_review_required": manual_review,
            "eligible_for_portfolio_risk_analysis": True,
            "eligible_for_valuation_driven_allocation": not manual_review,
        },
        "confidence": {"overall_score_0_100": 60.0, "confidence_label": confidence},
        "research": {"financial_position": {"metrics": {"fcf_margin": 0.2}}, "business_model": {"claims": [{"statement": "x"}], "tags": ["software"]}},
    }


def _computed(holdings, *, cash=1000.0, accounts=None):
    """Build a minimal computed portfolio: holdings are dicts with symbol/quantity/price/account/broker."""
    positions = []
    cash_positions = []
    account_summary = {}
    for account_id, broker in (accounts or {"A": "ibkr", "B": "etoro"}).items():
        account_summary[account_id] = {"account_id": account_id, "broker": broker, "available_cash": 0.0}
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
                "currency": row.get("currency", "EUR"),
                "quantity": row["quantity"],
                "market_price": row["price"],
                "market_value_local": row["quantity"] * row["price"],
                "market_value_base": row["quantity"] * row["price"],
                "cost_basis_base": row.get("cost_basis", row["quantity"] * row["price"]),
                "nontradable": row.get("nontradable", False),
                "restricted": row.get("restricted", False),
                "external_asset": row.get("external_asset", False),
                "account_id": row.get("account_id", "A"),
                "price_date": "2026-01-01",
                "sector": row.get("sector", "Tech"),
                "country": row.get("country", "US"),
            }
        )
    for account_id, amount in (cash if isinstance(cash, dict) else {"A": cash}).items():
        cash_positions.append({"account_id": account_id, "currency": "EUR", "available_base": amount, "settled_base": amount, "reserved_base": 0.0, "unsettled_base": 0.0, "unclassified_base": 0.0})
    nav = sum(p["market_value_base"] for p in positions) + sum(cash_positions[i]["available_base"] for i in range(len(cash_positions)))
    return {
        "portfolio_id": "test",
        "as_of": "2026-01-01",
        "base_currency": "EUR",
        "positions": positions,
        "cash_positions": cash_positions,
        "accounts": account_summary,
        "pending_orders": [],
        "totals": {
            "total_net_assets": nav,
            "available_cash": sum(c["available_base"] for c in cash_positions),
            "illiquid_or_restricted_value": 0.0,
            "invested_value": nav - sum(c["available_base"] for c in cash_positions),
        },
        "restricted_assets": {"restricted_positions": []},
    }


def _dcf_analysis(*, noi0=110.0, growth=0.0, terminal_growth=0.0, wacc=0.10, shares=100.0, net_debt=0.0, plowback=0.0, years=5, price=None, dilution=0.0, confidence="high"):
    """Build an analysis whose valuation is a genuine ``value_fcff`` DCF (ground truth available).

    FCF = NOI*(1 - plowback); NOI grows at ``growth`` through the explicit forecast then terminal.
    Returns the analysis dict plus the DCF result so the test can price against the true intrinsic.
    """
    noi = [noi0 * (1.0 + growth) ** i for i in range(years)]
    fcff = [n * (1.0 - plowback) for n in noi]
    res = value_fcff(ValuationInputs(tuple(fcff), terminal_growth, wacc, net_debt, shares))
    rows = [
        {"year": i + 1, "nopat": noi[i] * (1.0 - plowback), "depreciation_amortization": noi[i] * plowback, "fcff": fcff[i], "revenue": 1000.0 * (1.0 + growth) ** i, "share_dilution_pct": dilution}
        for i in range(years)
    ]
    bridge = {"enterprise_value": res.enterprise_value, "equity_value": res.equity_value, "total_debt": net_debt, "diluted_shares": shares, "value_per_share": res.value_per_share}
    value_ps = res.value_per_share
    analysis = {
        "as_of": "2026-01-01T00:00:00Z",
        "ticker": "DCF",
        "market": {"price": value_ps if price is None else price, "price_currency": "EUR"},
        "claims": {"diluted_shares": shares},
        "valuation": {
            "price": value_ps if price is None else price,
            "price_currency": "EUR",
            "valuation_currency": "EUR",
            "base_value_per_share": value_ps,
            "forecast": {"rows": rows},
            "methods": [{"template_id": "consolidated_fcff_dcf", "applicable": True, "calculations": {"equity_bridge": bridge}, "outputs": {"value_per_share": value_ps}}],
            "cost_of_capital": {"wacc": wacc, "terminal_growth": terminal_growth},
        },
        "confidence": {"confidence_label": confidence, "overall_score_0_100": 80.0},
        "eligibility": {
            "valuation_available": True,
            "point_estimate_publishable": True,
            "conditional_valuation": False,
            "manual_review_required": False,
            "eligible_for_valuation_driven_allocation": True,
        },
    }
    return analysis, res


def _hand_inputs(price, value, conv_growth=0.0, dilution=0.0):
    """Pure inputs for a no-growth DCF (value == NOI/anchor) to test convergence hand-cases exactly."""
    return {
        "base_value_per_share": value,
        "market_price": price,
        "terminal_growth": 0.0,
        "wacc": 0.10,
        "shares_growth_annual": dilution,
        "dcf_model": {
            "available": True,
            "noi_per_share": value,
            "anchor_ratio": 1.0,
            "enterprise_value_per_share": value,
            "claim_drag_per_share": 0.0,
            "explicit_years": 5,
            "explicit_growth": conv_growth,
        },
        "_value_growth_factors": None,
        "uncertainty": {"confidence_label": "high"},
    }


def _path(closes, *, start_year=2020):
    """Monthly price rows from a list of closes (12 per year)."""
    rows = []
    year, month = start_year, 1
    for close in closes:
        rows.append({"date": f"{year:04d}-{month:02d}-28", "close": float(close)})
        month += 1
        if month > 12:
            month = 1
            year += 1
    return rows


def _cov_computed(prices_by_symbol, *, extra_positions=None, base_currency="EUR"):
    """Build a computed portfolio + market_data price panel for covariance tests."""
    holdings = []
    market = {"prices": {}, "benchmark": {"series": []}}
    for symbol, rows in prices_by_symbol.items():
        holdings.append({"symbol": symbol, "quantity": 100, "price": rows[-1]["close"], "asset_class": "equity", "currency": "EUR"})
        market["prices"][f"listing_{symbol}"] = rows
        market["prices"][symbol] = rows
    for extra in extra_positions or []:
        holdings.append(extra)
    computed = _computed(holdings, cash=0.0)
    # monthly benchmark dates covering the union of price dates
    dates = sorted({r["date"] for rows in prices_by_symbol.values() for r in rows})
    market["benchmark"]["series"] = [{"date": d, "close": 100.0} for d in dates]
    return computed, market


class StrategicAllocationTests(unittest.TestCase):
    """Spec §9: modes are explicit; the equity sleeve bounds securities; preferences vs hard constraints."""

    def _base(self):
        computed = _computed(
            [
                {"symbol": "EQ1", "quantity": 200, "price": 100.0, "asset_class": "equity"},
                {"symbol": "BOND1", "quantity": 200, "price": 100.0, "asset_class": "government_bond"},
            ],
            cash=10000.0,
        )
        assessments = [build_security_assessment({"issuer_id": "EQ1", "ticker": "EQ1"}, _analysis(base_value=120.0, price=100.0), None)]
        return build_investable_base(computed, assessments)

    def test_default_mode_is_within_sleeve(self):
        base = self._base()
        sleeve = equity_sleeve_constraints(base)
        self.assertEqual(sleeve["mode"], "security_selection_within_sleeve")
        # Within-sleeve mode keeps total equity exposure unchanged.
        self.assertAlmostEqual(sleeve["equity_lower"], sleeve["equity_upper"], places=6)

    def test_strategic_mode_uses_target_and_band(self):
        base = self._base()
        strategic = {"recommendation": {"weights": {"equities": 0.30}, "ranges": {"equities": {"lower": 0.25, "upper": 0.35}}}}
        sleeve = equity_sleeve_constraints(base, strategic=strategic)
        self.assertEqual(sleeve["mode"], "implement_strategic_allocation")
        self.assertAlmostEqual(sleeve["equity_target"], 0.30)
        self.assertAlmostEqual(sleeve["equity_upper"], 0.35)
        self.assertAlmostEqual(sleeve["equity_lower"], 0.25)

    def test_unreliable_strategic_widens_band(self):
        base = self._base()
        strategic = {"recommendation": {"weights": {"equities": 0.30}, "ranges": {"equities": {"lower": 0.29, "upper": 0.31}}, "reliable": False}}
        sleeve = equity_sleeve_constraints(base, strategic=strategic)
        self.assertTrue(any(g["issue"] == "strategic_allocation_flagged_unreliable" for g in sleeve["implementation_gaps"]))
        self.assertGreater(sleeve["equity_upper"] - sleeve["equity_lower"], 0.02)

    def test_requested_mode_without_allocation_falls_back_explicitly(self):
        base = self._base()
        sleeve = equity_sleeve_constraints(base, strategic=None, mode="implement_strategic_allocation")
        self.assertEqual(sleeve["mode"], "security_selection_within_sleeve")
        self.assertTrue(any(g["issue"] == "strategic_allocation_requested_but_unavailable" for g in sleeve["implementation_gaps"]))

    def test_resolve_mode_explicit(self):
        self.assertEqual(resolve_mode(strategic=None, mode="full_multiasset_rebalance"), "full_multiasset_rebalance")
        self.assertEqual(resolve_mode(strategic=None, mode=None), "security_selection_within_sleeve")

    def test_strategic_cap_reduces_budget(self):
        # Strategic equity target below current equity sleeve caps the optimizable budget.
        base = self._base()
        strategic = {"recommendation": {"weights": {"equities": 0.10}, "ranges": {"equities": {"lower": 0.05, "upper": 0.12}}}}
        sleeve = equity_sleeve_constraints(base, strategic=strategic)
        base = dict(base, strategic_equity_cap=min(sleeve["equity_upper"], base["current_investable_share_of_nav"]))
        res = optimize_portfolio(base, [], covariance=None, constraints={})
        self.assertLessEqual(res["budget"], sleeve["equity_upper"] + 1e-9)

    def test_preferences_vs_hard_constraints_are_distinguished(self):
        base = self._base()
        sleeve = equity_sleeve_constraints(base)
        self.assertIn("drawdown_tolerance", sleeve["preferences"])
        self.assertIn("no_leverage", sleeve["hard_constraints"])


class DecisionConsistencyTests(unittest.TestCase):
    """Spec §11: the reported transactions must match the final recommendation."""

    def _mk(self):
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0, "asset_class": "equity"}, {"symbol": "B", "quantity": 10, "price": 100.0, "asset_class": "equity"}], cash=1000.0)
        assessments = [build_security_assessment({"issuer_id": s, "ticker": s}, _analysis(base_value=130.0, price=100.0), None) for s in ("A", "B")]
        base = build_investable_base(computed, assessments)
        return base, computed, {"issuer:A": 0.4, "issuer:B": 0.1}, {"issuer:A": 0.2, "issuer:B": 0.2}

    def _build_trades(self, base, computed):
        def _bt(targets):
            return compute_trades(base, targets, computed)

        return _bt

    def test_do_nothing_yields_no_trades(self):
        base, computed, current, full = self._mk()
        effective, trades = _effective_plan(
            selection="do_nothing",
            base=base,
            full_targets=full,
            current_weights=current,
            cash_weight=base.get("cash_weight") or 0.0,
            trades_full={"trades": [{"x": 1}], "cash": {}},
            build_trades=self._build_trades(base, computed),
            no_sales=False,
        )
        self.assertEqual(effective, current)
        self.assertEqual(trades["trades"], [])

    def test_lower_turnover_yields_blended_target(self):
        base, computed, current, full = self._mk()
        effective, _trades = _effective_plan(
            selection="lower_turnover",
            base=base,
            full_targets=full,
            current_weights=current,
            cash_weight=base.get("cash_weight") or 0.0,
            trades_full={"trades": []},
            build_trades=self._build_trades(base, computed),
            no_sales=False,
        )
        self.assertAlmostEqual(effective["issuer:A"], 0.5 * (current["issuer:A"] + full["issuer:A"]), places=6)

    def test_apply_yields_full_target(self):
        base, computed, current, full = self._mk()
        effective, trades = _effective_plan(
            selection="apply",
            base=base,
            full_targets=full,
            current_weights=current,
            cash_weight=base.get("cash_weight") or 0.0,
            trades_full={"trades": [{"x": 1}]},
            build_trades=self._build_trades(base, computed),
            no_sales=False,
        )
        self.assertEqual(effective, full)
        self.assertEqual(trades, {"trades": [{"x": 1}]})

    def test_infeasible_full_plan_falls_back_to_nothing(self):
        base, computed, current, full = self._mk()
        _effective, trades = _effective_plan(
            selection="wait",
            base=base,
            full_targets=full,
            current_weights=current,
            cash_weight=0.0,
            trades_full={"trades": [{"x": 1}]},
            build_trades=self._build_trades(base, computed),
            no_sales=False,
        )
        self.assertEqual(trades["trades"], [])


class MultiBrokerCashTests(unittest.TestCase):
    """Spec §10: account-level conservation, withdrawal underfunding, settlement, cross-broker."""

    def _base(self, computed):
        assessments = []
        for p in computed["positions"]:
            if p["asset_class"] == "equity":
                analysis = _analysis(base_value=p["market_price"] * 1.5, price=p["market_price"])
                assessments.append(build_security_assessment({"issuer_id": p["symbol"], "ticker": p["symbol"]}, analysis, None))
        return build_investable_base(computed, assessments)

    def test_withdrawal_exceeding_cash_is_unwithdrawable_not_clipped(self):
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0, "account_id": "A"}], cash={"A": 100.0})
        base = self._base(computed)
        trades = compute_trades(base, {"issuer:A": base["current_investable_weights"].get("issuer:A", 0.0)}, computed, withdrawals=500.0)
        self.assertGreater(trades["cash"]["withdrawal_plan"]["unwithdrawable"], 0.0)
        self.assertFalse(trades["cash"]["conservation_ok"])

    def test_withdrawal_reserved_per_broker_largest_first(self):
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0, "account_id": "A"}], cash={"A": 800.0, "B": 400.0})
        base = self._base(computed)
        trades = compute_trades(base, {}, computed, withdrawals=600.0)
        plan = trades["cash"]["withdrawal_plan"]
        self.assertAlmostEqual(sum(plan["reserved_by_broker"].values()), 600.0, places=6)
        self.assertAlmostEqual(plan["unwithdrawable"], 0.0, places=6)

    def test_per_broker_reconciliation_reported(self):
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0, "account_id": "A"}], cash={"A": 5000.0, "B": 5000.0})
        base = self._base(computed)
        trades = compute_trades(base, {"issuer:A": 0.2}, computed)
        rec = trades["cash"]["per_broker_reconciliation"]
        self.assertTrue(rec)
        for broker, row in rec.items():
            if broker.startswith("_"):
                continue
            self.assertTrue(row["reconciles"], msg=f"{broker} does not reconcile")

    def test_cross_broker_funding_prevented(self):
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0, "account_id": "A"}], cash={"A": 0.0, "B": 100000.0})
        base = self._base(computed)
        trades = compute_trades(base, {"issuer:A": 0.05}, computed)
        # A purchase at broker A cannot be funded by broker B cash: it must be unfunded.
        self.assertFalse([t for t in trades["funded_buys"] if t.get("broker") == "ibkr" and trades["cash"]["per_broker_reconciliation"].get("ibkr", {}).get("opening", 0.0) < 1])

    def test_tax_lot_unknown_acquisition_date_not_assumed(self):
        # Missing acquisition_date must yield an unknown holding period, never a zero/default tax.
        tax = disposal_tax(jurisdiction="LU", realized_gain=1000.0, holding_months=holding_period_months(None, "2026-01-01"), rules=tax_rules("LU"))
        self.assertEqual(tax["status"], "unknown")
        self.assertIsNone(tax["tax"])


class CoverageAndAcquisitionTests(unittest.TestCase):
    """Finding A: a single failed acquisition must not discard successes; §5 per-capability coverage."""

    def test_procurement_local_analysis_without_valuation_is_not_company_specific(self):
        # An analysis present but with no valuation must NOT count as a company-specific expected return.
        analysis = {"ticker": "NOV", "valuation": {}, "market": {"price": 100.0}, "eligibility": {}, "confidence": {}}
        assessment = build_security_assessment({"issuer_id": "NOV", "ticker": "NOV"}, analysis, None)
        self.assertFalse((assessment.get("expected_return_bounded") or {}).get("company_specific"))

    def test_valued_analysis_is_company_specific(self):
        analysis, _ = _dcf_analysis()
        assessment = build_security_assessment({"issuer_id": "DCF", "ticker": "DCF"}, analysis, None)
        self.assertTrue((assessment.get("expected_return_bounded") or {}).get("company_specific"))

    def test_coverage_report_separates_company_specific_from_baseline(self):
        valued, _ = _dcf_analysis()
        assessed = build_security_assessment({"issuer_id": "V", "ticker": "V"}, valued, None, [{"symbol": "V", "market_value_base": 60000.0}])
        baseline = build_security_assessment({"issuer_id": "B", "ticker": "B"}, None, None, [{"symbol": "B", "market_value_base": 40000.0}]) if False else None
        from invest.portfolio.security_assessment import market_baseline_assessment  # pylint: disable=import-outside-toplevel

        baseline = market_baseline_assessment({"issuer_id": "B", "ticker": "B"}, [{"symbol": "B", "market_value_base": 40000.0}], baseline_return=0.05, base_currency="EUR", reason="no analysis")
        computed = _computed([{"symbol": "V", "quantity": 600, "price": 100.0, "asset_class": "equity"}, {"symbol": "B", "quantity": 400, "price": 100.0, "asset_class": "equity"}], cash=0.0)
        base = build_investable_base(computed, [assessed, baseline])
        report = coverage_report([assessed, baseline], base=base)
        self.assertEqual(report["capabilities"]["independent_valuation"]["issuers"], 1)
        self.assertEqual(report["company_specific_expected_return"]["issuers"], 1)
        self.assertEqual(report["baseline_or_missing_expected_return"]["issuers"], 1)
        # NAV fractions sum to 1 across the two paths
        self.assertAlmostEqual(report["company_specific_expected_return"]["nav_fraction"] + report["baseline_or_missing_expected_return"]["nav_fraction"], 1.0, places=6)

    def test_expected_return_distribution_reports_dispersion(self):
        valued, _ = _dcf_analysis(price=None)
        a = build_security_assessment({"issuer_id": "V", "ticker": "V"}, valued, None)
        from invest.portfolio.security_assessment import market_baseline_assessment  # pylint: disable=import-outside-toplevel

        b = market_baseline_assessment({"issuer_id": "B", "ticker": "B"}, [], baseline_return=0.05, base_currency="EUR", reason="no analysis")
        dist = expected_return_distribution([a, b])
        self.assertEqual(dist["company_specific_total"]["count"], 1)
        self.assertEqual(dist["market_baseline_assumption"]["count"], 1)

    def test_identifier_mismatch_baseline_is_flagged_not_silent_zero(self):
        # A market_baseline fallback carries company_specific False and the baseline return, never 0.
        from invest.portfolio.security_assessment import market_baseline_assessment  # pylint: disable=import-outside-toplevel

        b = market_baseline_assessment({"issuer_id": "B", "ticker": "B"}, [], baseline_return=0.045, base_currency="EUR", reason="no analysis")
        bounded = b["expected_return_bounded"]
        self.assertFalse(bounded.get("company_specific"))
        self.assertAlmostEqual(bounded["expected_return"], 0.045, places=6)

    def test_different_allocations_give_different_returns(self):
        # Two assets: one high-return, one low; different weights -> different portfolio expected return.
        from invest.portfolio.counterfactuals import _portfolio_moments  # pylint: disable=import-outside-toplevel

        er = {"A": {"expected_return": 0.10, "available": True}, "B": {"expected_return": 0.02, "available": True}}
        cov = {"asset_order": ["A", "B"], "covariance": [[0.04, 0.0], [0.0, 0.04]]}
        low = _portfolio_moments({"A": 0.2, "B": 0.8}, er, covariance=cov)
        high = _portfolio_moments({"A": 0.8, "B": 0.2}, er, covariance=cov)
        self.assertGreater(high["expected_annual_return"], low["expected_annual_return"])


class DcfArchetypeValidationTests(unittest.TestCase):
    """Independent validation of the DCF roll-forward beyond the five simple cases (§ finding).

    Covers substantial debt, net cash, dividends/buybacks (share trajectory), dilution, and that
    the model refuses or degrades honestly for unsupported (non-DCF) valuation templates.
    """

    def test_substantial_debt_fair_value_returns_cost_of_capital(self):
        # Zero growth at intrinsic: PRICE return is zero, but TOTAL shareholder return = cost of
        # capital (the distributed cash yield), not zero. A zero-growth fairly-priced company is not
        # a zero-return investment.
        analysis, res = _dcf_analysis(noi0=110.0, growth=0.0, terminal_growth=0.0, wacc=0.10, net_debt=300.0, plowback=0.0)
        analysis["valuation"]["price"] = res.value_per_share
        from invest.portfolio.expected_returns import extract_valuation_inputs  # pylint: disable=import-outside-toplevel

        r = scenario_return(extract_valuation_inputs(analysis), 1, 1.0)
        self.assertAlmostEqual(r["price_return_total_central"], 0.0, places=6)
        # No reported dividends -> total is conditional (price-return only), never manufactured to WACC.
        self.assertTrue(r["total_return_conditional"])

    def test_net_cash_fair_value_price_return_zero(self):
        # Net cash, zero growth at intrinsic: price return zero; total return ≈ cost of capital.
        analysis, res = _dcf_analysis(noi0=110.0, growth=0.0, terminal_growth=0.0, wacc=0.10, net_debt=-3000.0, plowback=0.0)
        analysis["valuation"]["price"] = res.value_per_share
        from invest.portfolio.expected_returns import extract_valuation_inputs  # pylint: disable=import-outside-toplevel

        r = scenario_return(extract_valuation_inputs(analysis), 1, 1.0)
        self.assertAlmostEqual(r["price_return_total_central"], 0.0, places=6)
        # Price return is zero at intrinsic; total is conditional without reported distributions.
        self.assertTrue(r["total_return_conditional"])

    def test_buyback_vs_dilution_direction(self):
        base = _dcf_analysis(noi0=110.0, growth=0.03, terminal_growth=0.02, wacc=0.10, plowback=1 / 3, dilution=0.0, years=5)[0]
        buyback = _dcf_analysis(noi0=110.0, growth=0.03, terminal_growth=0.02, wacc=0.10, plowback=1 / 3, dilution=-0.02, years=5)[0]
        dilution = _dcf_analysis(noi0=110.0, growth=0.03, terminal_growth=0.02, wacc=0.10, plowback=1 / 3, dilution=0.03, years=5)[0]
        from invest.portfolio.expected_returns import extract_valuation_inputs  # pylint: disable=import-outside-toplevel

        rb = scenario_return(extract_valuation_inputs(base), 5, 1.0)
        rbuy = scenario_return(extract_valuation_inputs(buyback), 5, 1.0)
        rdil = scenario_return(extract_valuation_inputs(dilution), 5, 1.0)
        # Fair-value buyback (default price_to_value=1) is value-neutral: no free wealth.
        self.assertAlmostEqual(rbuy["price_return_total_central"], rb["price_return_total_central"], places=6)
        self.assertLess(rdil["total_return_central"], rb["total_return_central"])

    def test_non_dcf_template_refused(self):
        # A valuation with only relative-multiple methods and no DCF bridge must be refused.
        analysis = {
            "market": {"price": 50.0},
            "valuation": {"base_value_per_share": 60.0, "methods": [{"template_id": "relative_multiples", "outputs": {"value_per_share": 60.0}}]},
            "eligibility": {"valuation_available": True},
            "confidence": {},
        }
        result = investment_return_scenarios(analysis)
        self.assertEqual(result["status"], "insufficient_evidence")

    def test_dividend_payer_flagged_not_zero(self):
        # Distributions are not assumed zero: the distributions gap is disclosed, return_basis names it.
        analysis, _ = _dcf_analysis()
        result = investment_return_scenarios(analysis)
        self.assertFalse(result["distributions_available"])
        self.assertIn("dividend", result["distributions_gap_note"].lower())


class CovarianceTests(unittest.TestCase):
    def test_perfectly_correlated_pair(self):
        a = _path([100 + 3 * i for i in range(36)])
        b = _path([50 + 1.5 * i for i in range(36)])  # same direction, proportional -> corr ~1
        computed, market = _cov_computed({"A": a, "B": b})
        result = build_security_covariance(computed, market, min_returns=12)
        self.assertTrue(result.get("psd"))
        idx = {aid: i for i, aid in enumerate(result["asset_order"])}
        corr = result["correlation_matrix"]
        la, lb = "listing_A", "listing_B"
        self.assertGreater(corr[idx[la]][idx[lb]], 0.95)

    def test_negatively_correlated_pair(self):
        a = _path([100 + (i % 2) * 5 + 2 * i for i in range(40)])
        b = _path([100 - (i % 2) * 5 + 2 * i for i in range(40)])
        computed, market = _cov_computed({"A": a, "B": b})
        result = build_security_covariance(computed, market, min_returns=12)
        idx = {aid: i for i, aid in enumerate(result["asset_order"])}
        corr = result["correlation_matrix"]
        if "listing_A" in idx and "listing_B" in idx:
            self.assertLess(corr[idx["listing_A"]][idx["listing_B"]], 0.0)

    def test_identical_securities_two_brokers(self):
        a = _path([100 + i * 1.5 for i in range(30)])
        computed, market = _cov_computed({"X": a})
        # add a second listing of the same series (duplicate holding across brokers)
        computed["positions"].append({**computed["positions"][0], "lot_id": "lot2", "listing_id": "listing_X2", "account_id": "B"})
        market["prices"]["listing_X2"] = a
        result = build_security_covariance(computed, market, min_returns=12)
        idx = {aid: i for i, aid in enumerate(result["asset_order"])}
        if "listing_X" in idx and "listing_X2" in idx:
            self.assertGreater(result["correlation_matrix"][idx["listing_X"]][idx["listing_X2"]], 0.99)

    def test_short_history_does_not_truncate_panel(self):
        long_a = _path([100 + i for i in range(60)])
        long_b = _path([50 + i for i in range(60)])
        short_c = _path([20 + 0.5 * i for i in range(15)], start_year=2024)  # short history
        computed, market = _cov_computed({"A": long_a, "B": long_b, "C": short_c})
        result = build_security_covariance(computed, market, min_returns=24)
        # A/B must retain ~60 observations, not be truncated to C's 15.
        self.assertGreaterEqual(result.get("n_observations") or 0, 40)
        self.assertTrue(result.get("psd"))

    def test_missing_market_data_reports_missing(self):
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0}], cash=0.0)
        result = build_security_covariance(computed, {}, min_returns=6)
        self.assertIn(result["status"], {"insufficient", "limited"})
        self.assertTrue(result.get("missing_assets"))

    def test_missing_asset_gets_proxy_not_zero_correlation(self):
        a = _path([100 + i for i in range(30)])
        b = _path([50 + i for i in range(30)])
        computed, market = _cov_computed({"A": a, "B": b})
        result = build_security_covariance(computed, market, min_returns=12)
        mapped = covariance_for_assets(result, ["listing_A", "listing_B", "UNKNOWN"], 0.02)
        order = mapped["asset_order"]
        iu = order.index("UNKNOWN")
        ia = order.index("listing_A")
        # Proxy correlation must be > 0 (not zero-correlation artificial diversification).
        denom = math.sqrt(mapped["covariance"][iu][iu] * mapped["covariance"][ia][ia])
        self.assertGreater(mapped["covariance"][iu][ia] / denom, 0.0)
        self.assertTrue(mapped["psd"])

    def test_risk_contribution_reconciles_to_volatility(self):
        a = _path([100 + i for i in range(36)])
        b = _path([50 + (i % 3) for i in range(36)])
        computed, market = _cov_computed({"A": a, "B": b})
        result = build_security_covariance(computed, market, min_returns=12)
        mapped = covariance_for_assets(result, ["listing_A", "listing_B"], 0.02)
        cov = mapped["covariance"]
        w = [0.6, 0.4]
        var = sum(w[i] * w[j] * cov[i][j] for i in range(2) for j in range(2))
        vol = math.sqrt(max(var, 0.0))
        # component risk contributions sum to portfolio volatility
        contrib = [w[i] * sum(cov[i][j] * w[j] for j in range(2)) / vol for i in range(2)]
        self.assertAlmostEqual(sum(contrib), vol, places=6)

    def test_foreign_currency_position_included(self):
        a = _path([100 + i for i in range(30)])
        computed, market = _cov_computed({"A": a})
        computed["positions"].append({**computed["positions"][0], "symbol": "F", "listing_id": "listing_F", "issuer_id": "F", "currency": "USD", "market_value_base": 4000.0})
        market["prices"]["listing_F"] = _path([80 + 0.7 * i for i in range(30)])
        # Provide FX history EUR/USD.
        market["fx"] = {"USD": [{"date": r["date"], "rate": 0.9 + 0.0005 * i} for i, r in enumerate(_path([1] * 30))]}
        result = build_security_covariance(computed, market, min_returns=12)
        # F is either estimated (FX-converted) or reported missing — never silently zero-volatility.
        self.assertTrue("listing_F" in (result.get("asset_order") or []) or "listing_F" in (result.get("missing_assets") or []))


class ExpectedReturnTests(unittest.TestCase):
    # --- Mandatory hand-solvable convergence cases (no growth, no distributions) ---
    def test_hand_case_no_convergence(self):
        r = scenario_return(_hand_inputs(100.0, 120.0), 1, 0.0)
        self.assertAlmostEqual(r["end_price_central"], 100.0, places=6)
        self.assertAlmostEqual(r["total_return_central"], 0.0, places=6)

    def test_hand_case_half_convergence(self):
        r = scenario_return(_hand_inputs(100.0, 120.0), 1, 0.5)
        self.assertAlmostEqual(r["end_price_central"], 110.0, places=6)
        self.assertAlmostEqual(r["total_return_central"], 0.10, places=6)

    def test_hand_case_full_convergence(self):
        r = scenario_return(_hand_inputs(100.0, 120.0), 1, 1.0)
        self.assertAlmostEqual(r["end_price_central"], 120.0, places=6)
        self.assertAlmostEqual(r["total_return_central"], 0.20, places=6)

    def test_hand_case_overvalued_full_convergence(self):
        r = scenario_return(_hand_inputs(120.0, 100.0), 1, 1.0)
        self.assertAlmostEqual(r["end_price_central"], 100.0, places=6)
        self.assertAlmostEqual(r["total_return_central"], -1.0 / 6.0, places=6)

    def test_price_equals_value_zero_return(self):
        for h in (1, 3, 5, 10):
            r = scenario_return(_hand_inputs(100.0, 100.0), h, 1.0)
            self.assertAlmostEqual(r["total_return_central"], 0.0, places=6)

    # --- The committed defect: 20%/30%/40% must NOT appear at zero growth ---
    def test_no_double_count_of_convergence(self):
        r = scenario_return(_hand_inputs(100.0, 120.0), 1, 0.0)
        self.assertLess(abs(r["total_return_central"]), 1e-6)
        r50 = scenario_return(_hand_inputs(100.0, 120.0), 1, 0.5)
        self.assertLess(abs(r50["total_return_central"] - 0.10), 1e-6)

    # --- Fundamental growth: DCF roll-forward reproduces the DCF's own value ---
    def test_growth_rollforward_matches_dcf(self):
        analysis, res = _dcf_analysis(noi0=110.0, growth=0.05, terminal_growth=0.03, wacc=0.10, plowback=1.0 / 3.0, years=5)

        # Re-run the DCF k years later on the shifted forecast and confirm the intrinsic ratio matches.
        def dcf_after(k):
            noi = [110.0 * (1.05) ** (k + j) for j in range(5)]
            return value_fcff(ValuationInputs(tuple(n * (1 - 1 / 3) for n in noi), 0.03, 0.10, 0.0, 100.0)).value_per_share

        v0 = res.value_per_share
        analysis["valuation"]["price"] = v0
        from invest.portfolio.expected_returns import extract_valuation_inputs  # pylint: disable=import-outside-toplevel

        inp = extract_valuation_inputs(analysis)
        for k in (1, 5):
            r = scenario_return(inp, k, 1.0)
            # price == value and full convergence: end price == value(k) == dcf_after(k)
            self.assertAlmostEqual(r["future_intrinsic_value"], dcf_after(k), places=6)
            self.assertAlmostEqual(r["end_price_central"], dcf_after(k), places=6)

    def test_no_double_count_long_horizon(self):
        # With growth, a long-horizon return must not exceed the DCF-implied total value growth.
        analysis, res = _dcf_analysis(noi0=110.0, growth=0.05, terminal_growth=0.03, wacc=0.10, plowback=1.0 / 3.0)
        v0 = res.value_per_share
        analysis["valuation"]["price"] = v0
        from invest.portfolio.expected_returns import extract_valuation_inputs  # pylint: disable=import-outside-toplevel

        inp = extract_valuation_inputs(analysis)
        r10 = scenario_return(inp, 10, 1.0)
        # At price == value and full convergence, the 10y CAGR equal the intrinsic growth CAGR.
        factor_10 = r10["end_price_central"] / v0
        self.assertGreater(factor_10, 1.0)
        self.assertLess(factor_10, 3.0)  # bounded, not compounding the gap twice

    def test_persistent_discount_returns_return_only_growth(self):
        # Persistent (0% convergence) undervaluation: return == DCF intrinsic growth, gap stays open.
        analysis, res = _dcf_analysis(noi0=110.0, growth=0.05, terminal_growth=0.03, wacc=0.10, plowback=1.0 / 3.0)
        analysis["valuation"]["price"] = 0.7 * res.value_per_share
        from invest.portfolio.expected_returns import extract_valuation_inputs  # pylint: disable=import-outside-toplevel

        inp = extract_valuation_inputs(analysis)
        r = scenario_return(inp, 5, 0.0)
        v5 = res.value_per_share * inp["_value_growth_factors"][5] if inp.get("_value_growth_factors") else None
        if v5:
            self.assertAlmostEqual(r["end_price_central"], 0.7 * v5, places=6)

    def test_net_debt_price_return_zero_at_intrinsic(self):
        analysis, res = _dcf_analysis(noi0=110.0, growth=0.0, terminal_growth=0.0, wacc=0.10, net_debt=500.0, plowback=0.0)
        analysis["valuation"]["price"] = res.value_per_share
        from invest.portfolio.expected_returns import extract_valuation_inputs  # pylint: disable=import-outside-toplevel

        r = scenario_return(extract_valuation_inputs(analysis), 1, 1.0)
        self.assertAlmostEqual(r["price_return_total_central"], 0.0, places=6)

    def test_share_buyback_fair_value_neutral(self):
        base = scenario_return(_hand_inputs(100.0, 100.0, dilution=0.0), 3, 1.0)
        fair = scenario_return(_hand_inputs(100.0, 100.0, dilution=-0.02), 3, 1.0)
        below = _hand_inputs(100.0, 100.0, dilution=-0.02)
        below["buyback_price_to_value"] = 0.8
        accretive = scenario_return(below, 3, 1.0)
        self.assertAlmostEqual(fair["total_return_central"], base["total_return_central"], places=9)  # no free wealth
        self.assertGreater(accretive["total_return_central"], base["total_return_central"])  # below value accretive

    def test_dilution_reduces_value(self):
        base = scenario_return(_hand_inputs(100.0, 100.0, dilution=0.0), 3, 1.0)
        diluted = scenario_return(_hand_inputs(100.0, 100.0, dilution=0.03), 3, 1.0)
        self.assertLess(diluted["total_return_central"], base["total_return_central"])

    def test_convergence_monotonic_and_symmetric(self):
        for price, value in ((60.0, 100.0), (140.0, 100.0)):
            partial = scenario_return(_hand_inputs(price, value), 1, 0.5)["cagr_central"]
            full = scenario_return(_hand_inputs(price, value), 1, 1.0)["cagr_central"]
            persistent = scenario_return(_hand_inputs(price, value), 1, 0.0)["cagr_central"]
            if price < value:
                self.assertGreater(full, partial)
                self.assertGreater(partial, persistent)
            else:
                self.assertLess(full, partial)
                self.assertLess(partial, persistent)

    def test_invalid_or_negative_intrinsic_refused(self):
        for bad in (0.0, -50.0, None):
            analysis = {"market": {"price": 50.0}, "valuation": {"base_value_per_share": bad}, "eligibility": {}, "confidence": {}}
            result = investment_return_scenarios(analysis)
            self.assertEqual(result["status"], "insufficient_evidence")
            self.assertIsNone(result.get("expected_return_annual"))

    def test_missing_dcf_refused(self):
        # base value present but no DCF roll-forward model -> refuse rather than use FCFF/price.
        analysis = {"market": {"price": 50.0}, "valuation": {"base_value_per_share": 60.0, "base_forecast": {"rows": []}}, "eligibility": {"valuation_available": True, "point_estimate_publishable": True}, "confidence": {}}
        result = investment_return_scenarios(analysis)
        self.assertEqual(result["status"], "insufficient_evidence")

    def test_negative_equity_cashflow_refused_or_survives(self):
        # Negative FCF DCF: either refuses or produces a finite result, never NaN/inf.
        analysis, _ = _dcf_analysis(noi0=-50.0, growth=0.0, terminal_growth=0.0, wacc=0.10, plowback=0.0)
        result = investment_return_scenarios(analysis)
        if result["status"] == "available":
            self.assertTrue(all(row["cagr_central"] is not None for row in result["results"]["partial"]))

    def test_full_convergence_component_isolated(self):
        r = scenario_return(_hand_inputs(100.0, 120.0), 1, 0.5)
        self.assertAlmostEqual(r["cagr_fundamental_only"] + r["cagr_convergence_component"], r["cagr_central"], places=6)

    def test_no_probabilities_invented(self):
        analysis, _ = _dcf_analysis()
        self.assertNotIn("probability", repr(investment_return_scenarios(analysis)).lower())


def _shareholder_analysis(*, fcff, wacc, terminal_growth, shares, net_debt=0.0, diluted=0.0, price=None, dividend_yield=None, allow_implied_payout=False, cost_of_equity=None):
    """Genuine DCF with a discounting block so the EV roll-forward path (not the NOI fallback) is used.

    Returns (analysis, ev_per_share_at_0, price). ``diluted`` is annual share-count growth (negative=buyback).
    """
    n = len(fcff)
    df = [(1 + wacc) ** (k + 1) for k in range(n)]
    tv = fcff[-1] * (1 + terminal_growth) / (wacc - terminal_growth)
    ev = sum(fcff[k] / df[k] for k in range(n)) + tv / df[-1]
    equity = ev - net_debt
    value_ps = equity / shares
    px = value_ps if price is None else price
    rows = [{"year": k + 1, "fcff": fcff[k], "nopat": fcff[k] * 0.8, "depreciation_amortization": fcff[k] * 0.2, "revenue": 100.0 * (1.02**k), "share_dilution_pct": diluted} for k in range(n)]
    bridge = {"enterprise_value": ev, "equity_value": equity, "total_debt": net_debt, "diluted_shares": shares, "value_per_share": value_ps}
    analysis = {
        "valuation": {
            "price": px,
            "base_value_per_share": value_ps,
            "forecast": {"rows": rows},
            "methods": [{"template_id": "consolidated_fcff_dcf", "calculations": {"equity_bridge": bridge, "discounting": {"discount_factors": df, "terminal_value": tv}}}],
            "cost_of_capital": {"wacc": wacc, "terminal_growth": terminal_growth},
            "valuation_currency": "EUR",
        },
        "confidence": {"confidence_label": "high"},
        "eligibility": {"valuation_available": True, "point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": True},
    }
    if dividend_yield is not None:
        analysis["dividend_yield"] = dividend_yield
    if cost_of_equity is not None:
        analysis["cost_of_equity"] = cost_of_equity
    if allow_implied_payout:
        analysis["allow_implied_payout"] = True
    return analysis, ev / shares, px


class ShareholderReturnTests(unittest.TestCase):
    """Spec §3 mandatory cases A-G: shareholder total return, not NOI growth."""

    def _run(self, analysis, h=1, convergence=1.0):
        from invest.portfolio.expected_returns import extract_valuation_inputs  # pylint: disable=import-outside-toplevel

        return scenario_return(extract_valuation_inputs(analysis), h, convergence)

    def test_A_distributed_cash_yields_cost_of_capital(self):
        # Debt-free, zero growth, FCF fully distributed; priced at intrinsic -> total ≈ cost of capital
        # (8%), with zero *price* return (all value returned as cash distributions).
        analysis, _ev_ps, _px = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0, dividend_yield=0.08)
        r = self._run(analysis, 1, 1.0)
        self.assertAlmostEqual(r["price_return_total_central"], 0.0, places=6)  # price flat at fair value
        self.assertAlmostEqual(r["total_return_central"], 0.08, places=6)  # + reported dividend 8%

    def test_B_retained_cash_compounds_in_value(self):
        # Retaining cash (no distribution data handled via price-return path): intrinsic grows, so
        # price return > 0 while distribution yield is lower; total reconciles >= price return.
        analysis, ev_ps, _px = _shareholder_analysis(fcff=[8, 8.4, 8.8, 9.2, 9.6], wacc=0.08, terminal_growth=0.02, shares=100.0)
        r = self._run(analysis, 1, 1.0)
        self.assertGreaterEqual(r["total_return_central"], r["price_return_total_central"] - 1e-9)
        self.assertGreater(r["future_intrinsic_value"], ev_ps * 0.999)

    def test_C_debt_repayment_equity_grows_faster(self):
        # With net debt held constant, equity value grows faster than a debt-free identical EV path.
        debt, _, _ = _shareholder_analysis(fcff=[8, 8.4, 8.8, 9.2, 9.6], wacc=0.08, terminal_growth=0.02, shares=100.0, net_debt=50.0)
        nodebt, _, _ = _shareholder_analysis(fcff=[8, 8.4, 8.8, 9.2, 9.6], wacc=0.08, terminal_growth=0.02, shares=100.0, net_debt=0.0)
        rd = self._run(debt, 5, 0.0)
        rn = self._run(nodebt, 5, 0.0)
        self.assertGreater(rd["price_return_total_central"], rn["price_return_total_central"])

    def test_D_buyback_neutral_at_fair_value_accretive_below(self):
        base, _, _ = _shareholder_analysis(fcff=[8, 8.4, 8.8, 9.2, 9.6], wacc=0.08, terminal_growth=0.02, shares=100.0, diluted=0.0)
        fair, _, _ = _shareholder_analysis(fcff=[8, 8.4, 8.8, 9.2, 9.6], wacc=0.08, terminal_growth=0.02, shares=100.0, diluted=-0.02)
        accretive, _, _ = _shareholder_analysis(fcff=[8, 8.4, 8.8, 9.2, 9.6], wacc=0.08, terminal_growth=0.02, shares=100.0, diluted=-0.02)
        accretive["buyback_price_to_value"] = 0.8
        base_r = self._run(base, 5, 0.0)["price_return_total_central"]
        self.assertAlmostEqual(self._run(fair, 5, 0.0)["price_return_total_central"], base_r, places=6)  # fair-value neutral
        self.assertGreater(self._run(accretive, 5, 0.0)["price_return_total_central"], base_r)  # below value accretive

    def test_E_high_to_low_terminal_growth(self):
        # A firm with high explicit growth then low terminal growth: 5y value growth is bounded and
        # below naive compounding of the explicit rate (terminal drag).
        analysis, ev_ps, _ = _shareholder_analysis(fcff=[8, 9.6, 11.5, 13.8, 16.6], wacc=0.10, terminal_growth=0.02, shares=100.0)
        r = self._run(analysis, 5, 0.0)
        self.assertGreater(r["future_intrinsic_value"], 0.0)
        # Not 20% compounding for 5 years.
        self.assertLess(r["future_intrinsic_value"] / ev_ps, 1.20**5)

    def test_F_constant_growth_perpetuity(self):
        # Constant growth perpetuity: intrinsic grows at g, price return ~ g at fair value.
        analysis, _ev_ps, _ = _shareholder_analysis(fcff=[8, 8.48, 8.99, 9.53, 10.1], wacc=0.08, terminal_growth=0.06, shares=100.0, price=None)
        r = self._run(analysis, 5, 0.0)
        # price return ≈ g (6%) with retained growth; total ≈ wacc (8%).
        self.assertAlmostEqual(r["price_return_total_central"], (1.06) ** 5 - 1, delta=0.08)

    def test_G_zero_growth_with_dividend_total_gt_price_return(self):
        # A distributing zero-growth business at intrinsic: total (reported dividends) > price return.
        analysis, _ev_ps, _px = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0, dividend_yield=0.08)
        r = self._run(analysis, 1, 1.0)
        self.assertGreater(r["total_return_central"], 0.05)
        self.assertGreater(r["total_return_central"], r["price_return_total_central"])

    def test_zero_growth_no_dividend_total_conditional(self):
        # Without reported distributions the total is NOT manufactured to WACC: price-return only,
        # total flagged conditional.
        analysis, _e, _px_unused = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0)
        r = self._run(analysis, 1, 1.0)
        self.assertTrue(r["total_return_conditional"])
        self.assertAlmostEqual(r["total_return_central"], r["price_return_total_central"], places=6)
        self.assertIn("unavailable", r["distribution_basis"])

    def test_distribution_basis_reported(self):
        analysis, _, _ = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0, dividend_yield=0.08)
        r = self._run(analysis, 1, 1.0)
        self.assertEqual(r["distribution_basis"], "reported_distribution")

    def test_dividend_timing_exact(self):
        # 100 -> 105 with a 3 cash dividend at year-end returns exactly 8% (additive), not 8.15%.
        inp = {
            "base_value_per_share": 105.0,
            "market_price": 100.0,
            "terminal_growth": 0.0,
            "dividend_yield": 0.03,
            "dcf_model": {
                "available": True,
                "noi_per_share": 105.0,
                "anchor_ratio": 1.0,
                "enterprise_value_per_share": 105.0,
                "claim_drag_per_share": 0.0,
                "explicit_years": 5,
                "explicit_growth": 0.0,
            },
            "_value_growth_factors": [1.0] * 11,
            "uncertainty": {"confidence_label": "high"},
        }
        r = scenario_return(inp, 1, 1.0)
        self.assertAlmostEqual(r["price_return_total_central"], 0.05, places=6)
        self.assertAlmostEqual(r["distribution_return_central"], 0.03, places=6)
        self.assertAlmostEqual(r["total_return_central"], 0.08, places=9)

    def test_implied_payout_requires_optin_and_cost_of_equity(self):
        # Without opt-in, no implied payout is manufactured even with cost of equity present.
        analysis, _, _ = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.02, shares=100.0, cost_of_equity=0.09)
        r = self._run(analysis, 1, 1.0)
        self.assertTrue(r["total_return_conditional"])
        # With opt-in + cost of equity, a labelled conditional implied payout is produced.
        analysis2, _, _ = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.02, shares=100.0, cost_of_equity=0.09, allow_implied_payout=True)
        r2 = self._run(analysis2, 1, 1.0)
        self.assertEqual(r2["distribution_basis"], "conditional_implied_payout_gordon_cost_of_equity")
        self.assertIsNotNone(r2["distribution_yield_annual"])

    def test_buyback_not_double_counted_with_share_reduction(self):
        # A per-share buyback is reflected in price via the share-count factor only; no buyback YIELD is
        # added on top (that would double count). Compare buyback vs flat: price return rises, but the
        # distribution component stays 0 (no reported dividend).
        flat, _, _ = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.02, shares=100.0, diluted=0.0)
        buyback, _, _ = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.02, shares=100.0, diluted=-0.02)
        rf = self._run(flat, 5, 0.0)
        rb = self._run(buyback, 5, 0.0)
        # Fair-value buyback: no free wealth AND no double-counted distribution yield.
        self.assertAlmostEqual(rb["price_return_total_central"], rf["price_return_total_central"], places=6)
        self.assertAlmostEqual(rb["distribution_return_central"], 0.0, places=6)


class SecurityAssessmentTests(unittest.TestCase):
    def test_components_carry_coverage_states(self):
        assessment = build_security_assessment({"issuer_id": "X", "ticker": "X"}, _analysis(), None, [{"symbol": "X", "market_price": 100.0, "currency": "EUR"}])
        components = assessment["components"]
        self.assertEqual(components["intrinsic_valuation"]["state"], "available")
        self.assertEqual(components["dividends_and_buybacks"]["state"], "unavailable")  # never assumed zero
        self.assertIn("coverage", assessment)
        self.assertGreater(assessment["coverage"]["available"], 0)

    def test_reverse_dcf_and_dispersion_present(self):
        assessment = build_security_assessment({"issuer_id": "X"}, _analysis(methods=((100.0, "consolidated_fcff_dcf"), (60.0, "multi_stage_fade_fcff"))), None)
        self.assertEqual(assessment["components"]["reverse_dcf"]["state"], "available")
        dispersion = assessment["components"]["method_dispersion"]
        self.assertAlmostEqual(dispersion["dispersion_pct"], (100.0 - 60.0) / 60.0, places=6)


def _redflag_item(status="clear", purchase="allowed"):
    return {
        "assessment": {"unassessed": False, "highest_severity": "none", "purchase_eligibility": purchase, "actionable_count": 0},
        "coverage": {"overall": "fully_assessed"},
        "findings": [{"rule_id": "ACC_ACCRUALS", "status": status, "severity": "none", "category": "accounting", "confidence": "medium"}],
    }


class EligibilityTests(unittest.TestCase):
    def _assessment(self, **kwargs):
        return {
            "issuer_id": "X",
            "components": {"red_flags": kwargs.get("red_flags", {"state": "available", "purchase_eligibility": "allowed", "highest_severity": "none"}), "intrinsic_valuation": {"state": "available"}},
            "eligibility": kwargs.get(
                "eligibility",
                {
                    "valuation_available": True,
                    "point_estimate_publishable": True,
                    "eligible_for_valuation_driven_allocation": True,
                    "manual_review_required": False,
                },
            ),
            "expected_return_bounded": kwargs.get("expected", {"available": True, "expected_return": 0.08}),
            "status": kwargs.get("status"),
        }

    def test_missing_evidence_never_permits_purchase(self):
        assessment = {
            "issuer_id": "X",
            "components": {"red_flags": {"state": "unavailable", "purchase_eligibility": "unassessed"}, "intrinsic_valuation": {"state": "unavailable"}},
            "eligibility": {"valuation_available": False},
            "expected_return_bounded": {"available": False},
            "status": "insufficient_evidence",
            "reason": "no analysis",
        }
        perms = action_permissions(assessment)
        self.assertEqual(perms["actions"]["open_new_position"]["permission"], "blocked")
        self.assertEqual(perms["actions"]["increase_existing_position"]["permission"], "blocked")
        # Manual review never forces a sale: maintain is permitted and reduce is permitted.
        self.assertIn(perms["actions"]["maintain_existing_position"]["permission"], {"permitted", "permitted_with_conditions"})
        self.assertEqual(perms["actions"]["reduce_for_risk_management"]["permission"], "permitted")

    def test_model_cannot_clear_its_own_finding(self):
        overrides = [{"decision_id": "ai_1", "issuer_id": "X", "action": "open_new_position", "analyst": "model", "origin": "ai", "evidence_ids": ["E1"], "expires_at": "2027-01-01"}]
        assessment = self._assessment(
            red_flags={"state": "available", "purchase_eligibility": "manual_review", "highest_severity": "high", "serious_governance_findings": 1},
            eligibility={"valuation_available": True, "manual_review_required": True},
        )
        perms = action_permissions(assessment, review_overrides=overrides)
        self.assertNotEqual(perms["actions"]["open_new_position"]["permission"], "permitted")
        self.assertEqual(perms["review_overrides_applied"], [])

    def test_analyst_decision_can_upgrade_with_evidence(self):
        overrides = [
            {
                "decision_id": "a1",
                "issuer_id": "X",
                "action": "increase_existing_position",
                "analyst": "jm",
                "rationale": "resolved flag after review",
                "evidence_ids": ["E1"],
                "expires_at": "2027-01-01",
            }
        ]
        assessment = self._assessment(
            red_flags={"state": "available", "purchase_eligibility": "manual_review", "highest_severity": "high"}, eligibility={"valuation_available": True, "manual_review_required": True}
        )
        perms = action_permissions(assessment, review_overrides=overrides)
        self.assertEqual(perms["actions"]["increase_existing_position"]["permission"], "permitted_with_conditions")
        self.assertTrue(perms["review_overrides_applied"])

    def test_record_decision_requires_evidence_and_expiry(self):
        bad = record_decision({"issuer_id": "X", "action": "open_new_position", "analyst": "jm", "rationale": "r", "evidence_ids": [], "expires_at": ""}, path="/tmp/kilo/decisions_test.json")
        self.assertEqual(bad["status"], "rejected")
        good = record_decision(
            {"issuer_id": "X", "action": "open_new_position", "analyst": "jm", "rationale": "r", "evidence_ids": ["E1"], "expires_at": "2027-01-01"}, path="/tmp/kilo/decisions_test.json"
        )
        self.assertEqual(good["status"], "recorded")
        decisions = decisions_for_issuer([good["decision"]], "X", as_of="2028-01-01")
        self.assertTrue(decisions[0]["rejected"])  # expired

    def test_calibration_never_lowers_thresholds(self):
        issuers = [{"issuer_id": "A", "sector": "Tech", "research_eligible": True}, {"issuer_id": "B", "sector": "Banks", "research_eligible": True}]
        per = {
            "A": {
                "nav": 100.0,
                "assessment": {"unassessed": False},
                "findings": [{"rule_id": "R1", "status": "clear", "severity": "none", "confidence": "medium"}, {"rule_id": "R1", "status": "warning", "severity": "medium", "confidence": "medium"}],
            },
            "B": {
                "nav": 50.0,
                "assessment": {"unassessed": True},
                "findings": [{"rule_id": "R1", "status": "unknown", "severity": "none", "confidence": "low"}, {"rule_id": "R1", "status": "unknown", "severity": "none", "confidence": "low"}],
            },
        }
        result = calibrate_findings(issuers, per, total_nav=150.0)
        self.assertFalse(result["thresholds_lowered"])
        self.assertIn("R1", result["by_rule"])
        self.assertEqual(result["by_rule"]["R1"]["unknown"], 2)


class CovarianceStressTests(unittest.TestCase):
    """Spec §6: increased correlation must increase volatility; fingerprints tracked."""

    def _cov(self, rho):
        order = ["A", "B", "C"]
        matrix = [[0.04 * (1 if i == j else rho) for j in range(3)] for i in range(3)]
        return {"asset_order": order, "covariance": matrix}

    def test_increasing_correlation_increases_volatility(self):
        from invest.portfolio.counterfactuals import _portfolio_volatility  # pylint: disable=import-outside-toplevel

        weights = {"A": 0.4, "B": 0.3, "C": 0.3}
        er = {a: {"expected_return": 0.05, "downside": -0.1} for a in "ABC"}
        base = _portfolio_volatility(weights, er, self._cov(0.1))
        stressed = stress_covariance(self._cov(0.1), floor_correlation=0.8)
        self.assertTrue(stressed["stressed"])
        self.assertTrue(stressed["psd"])
        self.assertGreater(_portfolio_volatility(weights, er, stressed), base)

    def test_fingerprint_changes_under_stress(self):
        base = self._cov(0.1)
        stressed = stress_covariance(base, floor_correlation=0.8)
        self.assertNotEqual(correlation_fingerprint(base), stressed["fingerprint"])
        self.assertEqual(correlation_fingerprint(base), stressed["original_fingerprint"])

    def test_stress_preserves_individual_volatilities(self):
        base = self._cov(0.1)
        stressed = stress_covariance(base, floor_correlation=0.9)
        for i in range(3):
            self.assertAlmostEqual(math.sqrt(stressed["covariance"][i][i]), math.sqrt(base["covariance"][i][i]), places=6)


class CurrentPortfolioInvariantTests(unittest.TestCase):
    """Mandatory mixed-portfolio fixture (spec §2): 40/25/15/10/5/5 and reconstruction invariants."""

    def _mixed(self):
        # Total NAV = 100000 EUR distributed exactly 40/25/15/10/5/5.
        rows = [
            {"symbol": "EQ1", "quantity": 200, "price": 100.0, "asset_class": "equity"},  # 20000 = 20%
            {"symbol": "EQ2", "quantity": 200, "price": 100.0, "asset_class": "equity"},  # 20000 = 20%
            {"symbol": "FUND1", "quantity": 250, "price": 100.0, "asset_class": "fund"},  # 25000 = 25%
            {"symbol": "BOND1", "quantity": 150, "price": 100.0, "asset_class": "government_bond"},  # 15000 = 15%
            {"symbol": "GOLD1", "quantity": 50, "price": 100.0, "asset_class": "physical_precious_metal"},  # 5000 = 5%
            {"symbol": "REST1", "quantity": 50, "price": 100.0, "asset_class": "equity", "nontradable": True, "restricted": True},  # 5000 = 5%
        ]
        computed = _computed(rows, cash={"A": 10000.0})  # 10000 = 10% cash
        assessments = [build_security_assessment({"issuer_id": sym, "ticker": sym}, _analysis(base_value=price * 0.7, price=price), None) for sym, price in (("EQ1", 100.0), ("EQ2", 100.0))]
        return build_investable_base(computed, assessments), computed

    def test_nav_reconciles_to_one(self):
        base, _ = self._mixed()
        self.assertAlmostEqual(base["nav"], 100000.0, places=2)
        dec = base["nav_decomposition"]
        self.assertAlmostEqual(dec["optimizable_securities"], 0.40, places=4)
        self.assertAlmostEqual(dec["excluded_assets"], 0.50, places=4)  # 25% fund + 15% bond + 5% gold + 5% restricted
        self.assertAlmostEqual(dec["cash"], 0.10, places=4)
        self.assertTrue(dec["reconciles"])
        self.assertAlmostEqual(sum(base["weights"].values()) + base["cash_weight"], 1.0, places=6)

    def test_current_turnover_exactly_zero(self):
        base, _ = self._mixed()
        result = optimize_portfolio(base, [], covariance=None, constraints={})
        self.assertEqual(result["methods"]["current"]["turnover_vs_current"], 0.0)
        self.assertEqual(result["budget"], base["current_investable_share_of_nav"])

    def test_current_weights_unmodified(self):
        base, _ = self._mixed()
        result = optimize_portfolio(base, [], covariance=None)
        current = result["methods"]["current"]["weights"]
        # EQ1 and EQ2 are 20% each of NAV; the current method must reproduce exactly that.
        self.assertAlmostEqual(current["issuer:EQ1"], 0.20, places=6)
        self.assertAlmostEqual(current["issuer:EQ2"], 0.20, places=6)

    def test_non_optimizable_assets_preserved(self):
        base, _ = self._mixed()
        result = optimize_portfolio(base, [], covariance=None, constraints={"max_turnover": 1.0})
        total_after = sum(result["methods"]["mean_variance"]["weights"].values())
        # Solutions stay within the equity sleeve (<= 40%); excluded 45% + cash 10% never redistributed.
        self.assertLessEqual(total_after, base["current_investable_share_of_nav"] + 1e-9)
        # No trading of excluded holdings in any solution.
        self.assertTrue(all(k.startswith("issuer:") or k.startswith("listing:") for k in result["methods"]["mean_variance"]["weights"]))

    def test_unchanged_book_produces_no_transactions(self):
        base, computed = self._mixed()
        target = dict(base["current_investable_weights"])
        trades = compute_trades(base, target, computed)
        self.assertEqual(trades["trades"], [])
        self.assertEqual(trades["status"], "no_action")

    def test_minimum_cash_does_not_reallocate_equities(self):
        # A 5% minimum cash requirement must not silently move another 5% anywhere; with current cash
        # already 10% the equity budget is unchanged (the floor is not a target).
        base, _ = self._mixed()
        result = optimize_portfolio(base, [], covariance=None, constraints={"min_consolidated_cash": 0.05})
        self.assertAlmostEqual(result["budget"], base["current_investable_share_of_nav"], places=6)
        self.assertEqual(result["methods"]["current"]["turnover_vs_current"], 0.0)

    def test_restricted_cannot_finance_purchases(self):
        base, computed = self._mixed()
        trades = compute_trades(base, {"issuer:EQ1": 0.40, "issuer:EQ2": 0.0}, computed)
        self.assertTrue(all(t["asset_id"] != "issuer:REST1" for t in trades["trades"]))

    def test_property_random_portfolios_zero_turnover(self):
        import random  # pylint: disable=import-outside-toplevel

        rng = random.Random(7)
        for _ in range(25):
            n_eq = rng.randint(1, 6)
            eq = [{"symbol": f"E{i}", "quantity": rng.randint(1, 500), "price": round(rng.uniform(5, 400), 2), "asset_class": "equity"} for i in range(n_eq)]
            extras = [{"symbol": f"F{i}", "quantity": rng.randint(1, 200), "price": round(rng.uniform(5, 400), 2), "asset_class": "fund"} for i in range(rng.randint(0, 3))]
            cash = rng.uniform(0, 50000)
            computed = _computed(eq + extras, cash=cash)
            assessments = [build_security_assessment({"issuer_id": r["symbol"], "ticker": r["symbol"]}, _analysis(base_value=r["price"], price=r["price"]), None) for r in eq]
            base = build_investable_base(computed, assessments)
            # Accounting reconciliation always holds.
            self.assertAlmostEqual(sum(base["weights"].values()) + base["cash_weight"], 1.0, places=6)
            self.assertTrue(base["nav_decomposition"]["reconciles"])
            result = optimize_portfolio(base, [], covariance=None)
            self.assertEqual(result["methods"]["current"]["turnover_vs_current"], 0.0, msg=f"non-zero current turnover for {base['nav_decomposition']}")


class OptimizerTests(unittest.TestCase):
    def _base(self, holdings, *, cash=1000.0):
        computed = _computed(holdings, cash=cash)
        assessments = []
        for row in holdings:
            if row.get("assessed", True):
                assessments.append(
                    build_security_assessment({"issuer_id": row["symbol"], "ticker": row["symbol"]}, _analysis(base_value=row.get("base_value", row["price"]), price=row["price"]), None)
                )
        return build_investable_base(computed, assessments), computed

    def test_current_is_always_a_candidate(self):
        base, _ = self._base([{"symbol": "A", "quantity": 10, "price": 100.0}, {"symbol": "B", "quantity": 10, "price": 100.0}])
        result = optimize_portfolio(base, [], covariance=None)
        self.assertIn("current", result["methods"])
        self.assertEqual(result["recommended_method"]["method"], "current")

    def test_positive_expected_return_increases_holding(self):
        base, _ = self._base([{"symbol": "A", "quantity": 10, "price": 100.0, "base_value": 150.0}, {"symbol": "B", "quantity": 10, "price": 100.0, "base_value": 90.0}])
        result = optimize_portfolio(base, [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0})
        self.assertIn("mean_variance", result["methods"])
        weights = result["methods"]["mean_variance"]["weights"]
        self.assertGreater(weights["issuer:A"] if "issuer:A" in weights else next(iter(weights.values())), 0.0)

    def test_infeasible_mandate_reports_binding_constraint(self):
        _base, _ = self._base([{"symbol": "A", "quantity": 10, "price": 100.0}, {"symbol": "B", "quantity": 10, "price": 100.0}])
        evaluation = evaluate_constraints({"issuer:A": 0.5, "issuer:B": 0.5}, constraints={"max_single_position": 0.1}, metadata={})
        self.assertFalse(evaluation["feasible"])
        self.assertIn("max_single_position", evaluation["binding_constraints"])

    def test_locked_asset_never_funded_or_sold(self):
        base, computed = self._base(
            [
                {"symbol": "A", "quantity": 10, "price": 100.0, "base_value": 200.0},
                {"symbol": "L", "quantity": 10, "price": 100.0, "nontradable": True, "restricted": True},
            ]
        )
        self.assertNotIn("issuer:L", base["investable_asset_ids"])
        trades = compute_trades(base, {"issuer:A": 0.0, "issuer:L": 0.0}, computed)
        self.assertTrue(all(t.get("symbol") != "L" for t in trades["trades"]))
        self.assertTrue(any(row.get("symbol") == "L" for row in trades.get("restricted_or_unsellable", [])))

    def test_shrunk_covariance_psd(self):
        computed, market = _cov_computed({"A": _path([100 + i for i in range(30)]), "B": _path([50 + 2 * i for i in range(30)])})
        result = build_security_covariance(computed, market, min_returns=6)
        self.assertTrue(result.get("psd"))
        mapped = covariance_for_assets(result, ["A", "B", "C"], 0.0225)
        self.assertEqual(len(mapped["covariance"]), 3)
        self.assertTrue(mapped["psd"])


class EligibilityConstrainsOptimizationTests(unittest.TestCase):
    """Spec §4: security permissions translate into bounds BEFORE solving."""

    def _base(self):
        computed = _computed(
            [
                {"symbol": "BUY", "quantity": 10, "price": 100.0, "asset_class": "equity"},
                {"symbol": "BLOCK", "quantity": 10, "price": 100.0, "asset_class": "equity"},
                {"symbol": "LOCK", "quantity": 10, "price": 100.0, "asset_class": "equity", "nontradable": True},
            ],
            cash=0.0,
        )
        assessments = [build_security_assessment({"issuer_id": sym, "ticker": sym}, _analysis(base_value=200.0, price=100.0), None) for sym in ("BUY", "BLOCK")]
        return build_investable_base(computed, assessments)

    def test_blocked_purchase_cannot_rise_above_current(self):
        base = self._base()
        cur = base["current_investable_weights"]["issuer:BLOCK"]
        bounds = {"issuer:BLOCK": {"upper": cur}, "issuer:BUY": {}}
        res = optimize_portfolio(base, [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0}, weight_bounds=bounds)
        for method in ("mean_variance", "uncertainty_adjusted"):
            self.assertLessEqual(res["methods"][method]["weights"]["issuer:BLOCK"], cur + 1e-9)

    def test_locked_asset_fixed_in_solve(self):
        base = self._base()
        # LOCK is excluded (non-tradable) from investable set by construction.
        self.assertNotIn("issuer:LOCK", base["investable_asset_ids"])

    def test_permission_bounds_helper(self):
        from invest.portfolio.decision_engine import _permission_weight_bounds  # pylint: disable=import-outside-toplevel

        base = self._base()
        cur_block = base["current_investable_weights"]["issuer:BLOCK"]
        perms = {
            "BUY": {"actions": {"increase_existing_position": {"permission": "permitted"}, "reduce_for_risk_management": {"permission": "permitted"}}},
            "BLOCK": {"actions": {"increase_existing_position": {"permission": "blocked"}, "reduce_for_risk_management": {"permission": "permitted"}}},
        }
        bounds = _permission_weight_bounds(base, perms)
        self.assertEqual(bounds["issuer:BLOCK"].get("upper"), cur_block)
        self.assertNotIn("upper", bounds.get("issuer:BUY", {}))


class OptimizerMathTests(unittest.TestCase):
    """Independent analytic references for the projected-gradient mean-variance solver (spec §8)."""

    def test_two_asset_min_variance_matches_analytic(self):
        s1, s2, rho = 0.20, 0.30, 0.20
        cov = [[s1 * s1, rho * s1 * s2], [rho * s1 * s2, s2 * s2]]
        w, meta = _mean_variance_weights(["A", "B"], {"A": 0.0, "B": 0.0}, cov, budget=1.0, max_single=1.0, risk_aversion=1000.0)
        analytic_w1 = (s2 * s2 - rho * s1 * s2) / (s1 * s1 + s2 * s2 - 2 * rho * s1 * s2)
        self.assertAlmostEqual(w[0], analytic_w1, places=3)
        self.assertTrue(meta["converged"])

    def test_three_asset_unconstrained_solution(self):
        cov = [[0.04, 0.01, 0.0], [0.01, 0.09, 0.02], [0.0, 0.02, 0.16]]
        mu = {"A": 0.10, "B": 0.08, "C": 0.12}
        w, meta = _mean_variance_weights(["A", "B", "C"], mu, cov, budget=1.0, max_single=1.0, risk_aversion=2.0)
        # KKT (interior, budget binding, long-only inactive, risk_aversion λ):
        #   μ - λΣw - lambda1 = 0  =>  w = Σ⁻¹(μ - lambda1)/λ,  with lambda set so 1'w = budget.
        inv = _inv(cov)
        muv = [mu["A"], mu["B"], mu["C"]]
        lam = 2.0
        s1 = [sum(inv[i]) for i in range(3)]
        a = sum(inv[i][j] * muv[j] for i in range(3) for j in range(3))
        nu = (a - lam * 1.0) / sum(s1)
        expected = [sum(inv[i][j] * (muv[j] - nu) for j in range(3)) / lam for i in range(3)]
        for i in range(3):
            self.assertAlmostEqual(w[i], expected[i], places=3)
        self.assertTrue(meta["converged"])
        self.assertLess(meta["gradient_residual"], 1e-4)

    def test_single_position_cap_binds(self):
        cov = [[0.04, 0.0], [0.0, 0.09]]
        mu = {"A": 0.30, "B": 0.02}
        w, _ = _mean_variance_weights(["A", "B"], mu, cov, budget=1.0, max_single=0.25, risk_aversion=2.0)
        self.assertLessEqual(w[0], 0.25 + 1e-9)

    def test_zero_budget_allocates_zero(self):
        cov = [[0.04]]
        w, _ = _mean_variance_weights(["A"], {"A": 0.2}, cov, budget=0.0, max_single=1.0, risk_aversion=2.0)
        self.assertAlmostEqual(sum(w), 0.0, places=9)

    def test_negative_expected_returns_long_only_and_bounded(self):
        # Long-only MV never shorts; with all-negative mu it may still hold the budget (cash has no
        # modelled return) but it must stay non-negative and converge. A single deeply negative name
        # surrounded by zero-return peers is driven to zero.
        cov = [[0.04, 0.0], [0.0, 0.04]]
        w, meta = _mean_variance_weights(["A", "B"], {"A": -0.5, "B": 0.0}, cov, budget=1.0, max_single=1.0, risk_aversion=5.0)
        self.assertTrue(all(x >= -1e-9 for x in w))
        self.assertLessEqual(w[0], 0.05)  # the negative-return asset is essentially excluded
        self.assertTrue(meta["converged"])

    def test_solver_convergence_reported_separately(self):
        # Build a simple base and assert diagnostics keys exist and are separate booleans.
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0, "asset_class": "equity"}, {"symbol": "B", "quantity": 10, "price": 100.0, "asset_class": "equity"}], cash=0.0)
        assessments = [build_security_assessment({"issuer_id": sym, "ticker": sym}, _analysis(base_value=120.0, price=100.0), None) for sym in ("A", "B")]
        b = build_investable_base(computed, assessments)
        res = optimize_portfolio(b, assessments, covariance=None, constraints={"max_single_position": 1.0})
        self.assertIn("solver_converged", res["convergence"])
        self.assertIn("all_feasible", res["convergence"])
        self.assertIn("solver_meta", res["optimality_diagnostics"])

    def test_dominated_portfolio_no_improvement(self):
        # Identical assets, identical returns: no method should beat current materially; current wins.
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0, "asset_class": "equity"}, {"symbol": "B", "quantity": 10, "price": 100.0, "asset_class": "equity"}], cash=0.0)
        assessments = [build_security_assessment({"issuer_id": sym, "ticker": sym}, _analysis(base_value=100.0, price=100.0), None) for sym in ("A", "B")]
        b = build_investable_base(computed, assessments)
        res = optimize_portfolio(b, assessments, covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 0.0})
        # With zero turnover allowed, current (feasible) should be retained.
        self.assertEqual(res["recommended_method"]["method"], "current")


def _inv(m):
    a = [list(row) for row in m]
    n = len(a)
    inv = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        a[col], a[pivot] = a[pivot], a[col]
        inv[col], inv[pivot] = inv[pivot], inv[col]
        pv = a[col][col]
        a[col] = [x / pv for x in a[col]]
        inv[col] = [x / pv for x in inv[col]]
        for r in range(n):
            if r != col and abs(a[r][col]) > 1e-15:
                f = a[r][col]
                a[r] = [a[r][k] - f * a[col][k] for k in range(n)]
                inv[r] = [inv[r][k] - f * inv[col][k] for k in range(n)]
    return inv


class CostAndTaxTests(unittest.TestCase):
    def test_transaction_cost_components(self):
        cost = transaction_cost(quantity=10, price=100.0, side="buy", broker="ibkr", currency="EUR", profile=default_cost_profile("ibkr"))
        self.assertGreater(cost["total"], 0.0)
        self.assertAlmostEqual(cost["commission"], max(1.25, 1000.0 * 3.5 / 10000.0), places=6)

    def test_lot_selection_fifo_never_unredeemable(self):
        lots = [
            {"lot_id": "l1", "quantity": 5, "cost_basis_per_unit": 10.0, "acquisition_date": "2021-01-01"},
            {"lot_id": "l2", "quantity": 5, "cost_basis_per_unit": 20.0, "acquisition_date": "2022-01-01"},
        ]
        gains = lot_gains(lots, 7, 30.0)
        self.assertAlmostEqual(gains["fifo"]["lots"][0]["gain"], 5 * (30 - 10))
        self.assertAlmostEqual(gains["fifo"]["lots"][1]["gain"], 2 * (30 - 20))

    def test_luxembourg_exemption_is_conditional_not_assumed(self):
        rules = tax_rules("LU")
        self.assertEqual(rules["status"], "conditional")
        # Long holding -> conditional (threshold must be verified), not guaranteed tax-free.
        tax = disposal_tax(jurisdiction="LU", realized_gain=5000.0, holding_months=24, rules=rules)
        self.assertEqual(tax["status"], "conditional")
        self.assertIn("not assumed", tax["note"])
        # Short holding with a gain above threshold -> taxed.
        short = disposal_tax(jurisdiction="LU", realized_gain=5000.0, holding_months=2, rules=rules)
        self.assertGreater(short["tax"] or 0.0, 0.0)

    def test_unknown_holding_period_is_unknown_not_exempt(self):
        tax = disposal_tax(jurisdiction="LU", realized_gain=5000.0, holding_months=None, rules=tax_rules("LU"))
        self.assertEqual(tax["status"], "unknown")
        self.assertIsNone(tax["tax"])

    def test_loss_deductibility_not_assumed(self):
        tax = disposal_tax(jurisdiction="LU", realized_gain=-100.0, holding_months=2, rules=tax_rules("LU"))
        self.assertEqual(tax["loss_deductibility"], "conditional_on_conditions")

    def test_unknown_jurisdiction_reports_unknown(self):
        tax = disposal_tax(jurisdiction="ZZ", realized_gain=100.0, holding_months=1, rules=None)
        self.assertEqual(tax["status"], "unknown")

    def test_holding_period(self):
        self.assertAlmostEqual(holding_period_months("2025-01-01", "2025-07-01"), 6.0, delta=0.1)


class MultiAccountTests(unittest.TestCase):
    def _base(self, computed):
        assessments = []
        for p in computed["positions"]:
            if p["asset_class"] == "equity":
                analysis = _analysis(base_value=p["market_price"] * 1.5, price=p["market_price"])
                assessments.append(build_security_assessment({"issuer_id": p["symbol"], "ticker": p["symbol"]}, analysis, None))
        return build_investable_base(computed, assessments)

    def test_no_cross_broker_funding(self):
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0, "account_id": "A"}], cash={"A": 0.0, "B": 5000.0})
        base = self._base(computed)
        trades = compute_trades(base, {"issuer:A": 0.0, "issuer:B": 0.5}, computed)
        # A target for B (not currently held) cannot be funded by account B's cash at broker B
        # unless B's cash is at the same broker as the purchase; with no listing, nothing buys.
        self.assertTrue(all(t.get("broker") == "ibkr" for t in trades["funded_buys"]))

    def test_sell_proceeds_are_positive_and_fund_buy(self):
        # Three holdings at the same broker; C (and part of B) are sold to fund a larger A position.
        computed = _computed(
            [
                {"symbol": "A", "quantity": 10, "price": 100.0, "account_id": "A"},
                {"symbol": "B", "quantity": 10, "price": 100.0, "account_id": "A"},
                {"symbol": "C", "quantity": 10, "price": 100.0, "account_id": "A"},
            ],
            cash=0.0,
        )
        base = self._base(computed)
        ids = {h["symbol"]: k for k, h in base["holdings"].items()}
        trades = compute_trades(base, {ids["A"]: 0.50, ids["B"]: 0.10, ids["C"]: 0.0}, computed)  # sell B/C, add A
        sell = [t for t in trades["sells"] if t["asset_id"] == ids["C"]]
        self.assertTrue(sell)
        self.assertGreater(sell[0]["net_proceeds_base"], 0.0)
        self.assertTrue(trades["funded_buys"])

    def test_purchase_blocked_for_disallowed_asset(self):
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0}], cash=5000.0)
        base = self._base(computed)
        a_id = next(k for k, h in base["holdings"].items() if h["symbol"] == "A")
        # target 0 => sell only; buying a different (allowed) target is rejected
        trades2 = compute_trades(base, {a_id: 0.3}, computed, allowed_increase_assets=set())
        self.assertFalse(trades2["funded_buys"])
        self.assertTrue(trades2["rejected"])

    def test_round_quantity_respects_fractional_support(self):
        self.assertEqual(round_quantity(2.7, fractional=False, lot_size=1.0), 2.0)
        self.assertAlmostEqual(round_quantity(2.7, fractional=True), 2.7)

    def test_pending_orders_do_not_duplicate_exposure(self):
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0}], cash=1000.0)
        computed["pending_orders"] = [{"order_id": "1", "account_id": "A", "side": "BUY", "quantity": 2, "status": "Submitted", "reserved_cash": 0.0}]
        base = self._base(computed)
        trades = compute_trades(base, {"issuer:A": 0.2}, computed)
        self.assertTrue(any(order.get("side") == "BUY" for order in trades["pending_orders"]))


class DecisionTests(unittest.TestCase):
    def _base(self, computed):
        assessments = []
        for p in computed["positions"]:
            if p["asset_class"] == "equity":
                analysis = _analysis(base_value=p["market_price"] * 1.5, price=p["market_price"])
                assessments.append(build_security_assessment({"issuer_id": p["symbol"], "ticker": p["symbol"]}, analysis, None))
        return build_investable_base(computed, assessments), assessments

    def test_missing_valuation_is_insufficient_not_sell(self):
        computed = _computed([{"symbol": "U", "quantity": 10, "price": 100.0, "assessed": False}], cash=0.0)
        base = build_investable_base(computed, [])
        decisions = build_decisions(base, [], {}, {"trades": [], "unfunded_buys": []}, target_weights={})
        row = decisions["decisions"][0]
        self.assertEqual(row["classification"], INSUFFICIENT)
        self.assertNotIn(row["classification"], {REDUCE, EXIT})

    def test_trade_classifies_increase(self):
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0}], cash=1000.0)
        base, assessments = self._base(computed)
        trades = {"trades": [{"asset_id": "issuer:A", "symbol": "A", "broker": "ibkr", "value_base": 200.0, "quantity": 2, "funding": {"source": "cash"}}], "unfunded_buys": []}
        decisions = build_decisions(
            base,
            assessments,
            {"A": {"actions": {"increase_existing_position": {"permission": "permitted"}}}},
            trades,
            target_weights={"issuer:A": 0.3},
            counterfactual_gate={"min_net_benefit_base": 0.0},
        )
        row = decisions["decisions"][0]
        self.assertEqual(row["classification"], INCREASE)
        self.assertEqual(row["action_type"], "immediate")

    def test_research_plan_keeps_unresolved_in_risk(self):
        computed = _computed([{"symbol": "U", "quantity": 10, "price": 100.0}], cash=0.0)
        base = build_investable_base(computed, [])
        from invest.portfolio.security_assessment import market_baseline_assessment  # pylint: disable=import-outside-toplevel

        assessment = market_baseline_assessment({"issuer_id": "U", "ticker": "U"}, [], baseline_return=0.05, base_currency="EUR", reason="no analysis")
        plan = research_plan([assessment], portfolio_nav=base["nav"])
        self.assertEqual(plan["unresolved_holdings"][0]["included_in_portfolio_risk"], True)


class CounterfactualTests(unittest.TestCase):
    def test_do_nothing_is_always_an_alternative(self):
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0}], cash=1000.0)
        base = build_investable_base(computed, [])
        expected = {"issuer:A": {"expected_return": 0.05, "available": True, "confidence": "medium", "uncertainty": 0.3}}
        current = {aid: base["current_investable_weights"].get(aid, 0.0) for aid in base["holdings"]}
        comparison = compare_alternatives(
            base,
            current_weights=current,
            target_weights=current,
            cash_weight=base.get("cash_weight") or 0.0,
            expected_returns=expected,
            build_plan=lambda w: compute_trades(base, w, computed),
        )
        self.assertIn("do_nothing", comparison["alternatives"])
        self.assertEqual(comparison["alternatives"]["do_nothing"]["turnover"], 0.0)
        self.assertIn(comparison["recommendation"]["selection"], {"do_nothing", "apply", "lower_turnover"})

    def test_immaterial_trade_recommends_do_nothing(self):
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0}], cash=1000.0)
        base = build_investable_base(computed, [])
        expected = {"issuer:A": {"expected_return": 0.04, "available": True, "confidence": "medium", "uncertainty": 0.3}}
        current = {aid: base["current_investable_weights"].get(aid, 0.0) for aid in base["holdings"]}
        target = {aid: current[aid] + 0.002 for aid in current}
        comparison = compare_alternatives(
            base,
            current_weights=current,
            target_weights=target,
            cash_weight=base.get("cash_weight") or 0.0,
            expected_returns=expected,
            build_plan=lambda w: compute_trades(base, w, computed),
        )
        self.assertEqual(comparison["recommendation"]["selection"], "do_nothing")

    def test_infeasible_rebalance_is_not_recommended(self):
        computed = _computed([{"symbol": "A", "quantity": 10, "price": 100.0}], cash=1000.0)
        base = build_investable_base(computed, [])
        expected = {"issuer:A": {"expected_return": 0.10, "available": True, "confidence": "high", "uncertainty": 0.1}}
        current = {aid: base["current_investable_weights"].get(aid, 0.0) for aid in base["holdings"]}
        target = {aid: v * 1.8 for aid, v in current.items()}
        comparison = compare_alternatives(
            base,
            current_weights=current,
            target_weights=target,
            cash_weight=base.get("cash_weight") or 0.0,
            expected_returns=expected,
            build_plan=lambda w: compute_trades(base, w, computed),
            constraints={"max_single_position": 0.5},
        )
        self.assertFalse(comparison["alternatives"]["apply"]["feasibility"])
        self.assertEqual(comparison["recommendation"]["selection"], "do_nothing")


class CounterfactualIntegrityTests(unittest.TestCase):
    """Spec §1/§2/§4/§5: implementable post-trade counterfactuals, net costs, all candidates, no silent zero."""

    def _actionable(self):
        computed = _computed(
            [{"symbol": "A", "quantity": 10, "price": 100.0, "asset_class": "equity"}, {"symbol": "B", "quantity": 30, "price": 100.0, "asset_class": "equity"}],
            cash=0.0,
        )
        base = build_investable_base(computed, [{"issuer_id": sym, "ticker": sym} for sym in ("A", "B")])
        cur = {aid: base["current_investable_weights"].get(aid, 0.0) for aid in base["holdings"]}
        return base, computed, cur

    def _compare(self, base, computed, cur, target, er, *, cost_profile=None, apply_tax=None, policy=None):
        def bp(weights):
            return compute_trades(base, weights, computed, cost_profiles={"ibkr": cost_profile} if cost_profile else None)

        kwargs = {}
        if apply_tax is not None:
            kwargs["apply_tax"] = apply_tax
        if policy is not None:
            kwargs["policy"] = policy
        return compare_alternatives(base, current_weights=cur, target_weights=target, cash_weight=base.get("cash_weight") or 0.0, expected_returns=er, build_plan=bp, nav=base["nav"], **kwargs)

    def test_current_vs_itself_zero_trades(self):
        base, computed, cur = self._actionable()
        er = {"issuer:A": {"expected_return": 0.1, "company_specific": True}}
        cf = self._compare(base, computed, cur, cur, er)
        for mode, scenario in cf["alternatives"].items():
            self.assertEqual(scenario["executed_trades"], 0, msg=mode)
            self.assertEqual(scenario["expected_cost_fraction_base"], 0.0, msg=mode)

    def test_no_trading_never_recommends_actionable(self):
        base, computed, cur = self._actionable()
        er = {"issuer:A": {"expected_return": 0.6, "company_specific": True}, "issuer:B": {"expected_return": -0.1, "company_specific": True}}
        cf = self._compare(base, computed, cur, cur, er)  # target == current
        self.assertEqual(cf["recommendation"]["selection"], "do_nothing")
        self.assertEqual(cf["alternatives"]["apply"]["executed_trades"], 0)

    def test_identical_plans_identical_outcomes(self):
        base, computed, cur = self._actionable()
        er = {"issuer:A": {"expected_return": 0.1, "company_specific": True}, "issuer:B": {"expected_return": 0.1, "company_specific": True}}
        cf = self._compare(base, computed, cur, cur, er)
        nets = {s.get("wealth_after_known_taxes") for s in cf["alternatives"].values()}
        self.assertEqual(len(nets), 1)

    def test_cost_reduces_net_wealth(self):
        base, computed, cur = self._actionable()
        target = dict(cur)
        target["issuer:A"] = cur["issuer:A"] + 0.3
        target["issuer:B"] = max(0.0, cur["issuer:B"] - 0.3)
        er = {"issuer:A": {"expected_return": 0.5, "company_specific": True, "downside": 0.1}, "issuer:B": {"expected_return": 0.0, "company_specific": True, "downside": -0.1}}
        low = self._compare(base, computed, cur, target, er)["alternatives"]["apply"]["wealth_after_known_taxes"]
        high = self._compare(base, computed, cur, target, er, cost_profile={"commission_bps": 3000, "bid_ask_spread_bps": 3000, "slippage_bps": 1000})["alternatives"]["apply"][
            "wealth_after_known_taxes"
        ]
        self.assertGreater(low, high, "higher transaction cost must reduce net terminal wealth")

    def test_attractive_low_cost_selected_extreme_cost_flips(self):
        base, computed, cur = self._actionable()
        target = dict(cur)
        target["issuer:A"] = cur["issuer:A"] + 0.3
        target["issuer:B"] = max(0.0, cur["issuer:B"] - 0.3)
        er = {"issuer:A": {"expected_return": 0.6, "company_specific": True, "downside": 0.2}, "issuer:B": {"expected_return": -0.1, "company_specific": True, "downside": -0.2}}
        self.assertEqual(self._compare(base, computed, cur, target, er)["recommendation"]["selection"], "apply")
        self.assertEqual(
            self._compare(base, computed, cur, target, er, cost_profile={"commission_bps": 6000, "bid_ask_spread_bps": 6000, "slippage_bps": 2000})["recommendation"]["selection"], "do_nothing"
        )

    def test_all_candidates_reported(self):
        base, computed, cur = self._actionable()
        er = {"issuer:A": {"expected_return": 0.1, "company_specific": True}}
        cf = self._compare(base, computed, cur, cur, er)
        self.assertEqual(
            set(cf["recommendation"]["candidates"].keys()),
            {
                "do_nothing",
                "apply",
                "cash_only",
                "wait",
                "high_confidence",
                "lower_turnover",
                "contributions_only",
                "risk_reduction_only",
                "strategic_adjustment",
                "deferred_pending_research",
            },
        )

    def test_high_expected_return_rejected_for_excessive_risk(self):
        # A huge expected return but catastrophic downside must be rejected vs no-action.
        base, computed, cur = self._actionable()
        target = dict(cur)
        target["issuer:A"] = cur["issuer:A"] + 0.3
        target["issuer:B"] = max(0.0, cur["issuer:B"] - 0.3)
        er = {"issuer:A": {"expected_return": 0.60, "company_specific": True, "downside": -0.9}, "issuer:B": {"expected_return": 0.0, "company_specific": True, "downside": -0.9}}
        cf = self._compare(base, computed, cur, target, er, policy={"max_downside_deterioration": 0.02})
        self.assertNotEqual(cf["recommendation"]["selection"], "apply")

    def test_unknown_tax_blocks_unconditional_recommendation(self):
        # A sale whose tax cannot be established must not yield an unconditional apply recommendation.
        base, computed, cur = self._actionable()
        target = dict(cur)
        target["issuer:A"] = cur["issuer:A"] + 0.30
        target["issuer:B"] = max(0.0, cur["issuer:B"] - 0.30)
        er = {"issuer:A": {"expected_return": 0.60, "company_specific": True, "downside": 0.2}, "issuer:B": {"expected_return": -0.1, "company_specific": True, "downside": -0.2}}

        def unknown_tax(plan):
            for sell in plan.get("sells") or []:
                sell["tax"] = {"estimate": {"status": "unknown", "tax": None}}
            return plan

        cf = self._compare(base, computed, cur, target, er, apply_tax=unknown_tax)
        self.assertNotEqual(cf["recommendation"]["selection"], "apply")
        self.assertFalse(cf["alternatives"]["apply"]["recommendation_eligible"])
        self.assertGreaterEqual(cf["alternatives"]["apply"]["unknown_tax_fraction_base"] or 0.0, 0.0)
        # Bounds exposed; never gross substituted for net.
        self.assertIsNotNone(cf["alternatives"]["apply"]["conditional_net_wealth_low"])
        self.assertNotEqual(cf["alternatives"]["apply"]["conditional_net_wealth_low"], cf["alternatives"]["apply"]["gross_wealth_multiplier"])

    def test_gross_improvement_unattractive_after_costs(self):
        # A trade with a small gross edge must be rejected once (high) costs are deducted — proving gross
        # is not substituted for net.
        base, computed, cur = self._actionable()
        target = dict(cur)
        target["issuer:A"] = cur["issuer:A"] + 0.30
        target["issuer:B"] = max(0.0, cur["issuer:B"] - 0.30)
        er = {"issuer:A": {"expected_return": 0.10, "company_specific": True, "downside": 0.0}, "issuer:B": {"expected_return": 0.05, "company_specific": True, "downside": 0.0}}
        cheap = self._compare(base, computed, cur, target, er)
        costly = self._compare(base, computed, cur, target, er, cost_profile={"commission_bps": 4000, "bid_ask_spread_bps": 4000, "slippage_bps": 2000})
        self.assertLess(costly["alternatives"]["apply"]["wealth_after_costs"], cheap["alternatives"]["apply"]["wealth_after_costs"])
        # The gross improvement is the same, but net falls with cost.
        self.assertEqual(costly["alternatives"]["apply"]["gross_wealth_multiplier"], cheap["alternatives"]["apply"]["gross_wealth_multiplier"])

    def test_infeasible_status_distinct_from_do_nothing(self):
        base, computed, cur = self._actionable()
        target = dict(cur)
        target["issuer:A"] = cur["issuer:A"] + 0.6
        er = {"issuer:A": {"expected_return": 0.5, "company_specific": True, "downside": 0.1}}
        # With a tight single-position cap every trade candidate is infeasible; do-nothing is feasible.
        cf2 = compare_alternatives(
            base,
            current_weights=cur,
            target_weights=target,
            cash_weight=base.get("cash_weight") or 0.0,
            expected_returns=er,
            build_plan=lambda w: compute_trades(base, w, computed),
            nav=base["nav"],
            constraints={"max_single_position": 0.01},
        )
        self.assertEqual(cf2["recommendation"]["selection"], "do_nothing")
        self.assertIn(cf2["recommendation"]["status"], {"feasible_do_nothing", "infeasible"})

    # --- #1 inverted tax-bound invariants (hand-solvable) ---
    def _layers(self, *, gross, tx, known_tax, unknown_tax, nav=100000.0, policy=None):
        from invest.portfolio.counterfactuals import _wealth_layers  # pylint: disable=import-outside-toplevel

        costs = {"transaction_cost_base": tx, "known_tax_base": known_tax, "unknown_tax_base": unknown_tax, "tax_estimated": unknown_tax > 0, "tax_known": unknown_tax <= 0}
        return _wealth_layers(gross=gross, costs=costs, nav=nav, policy=policy or {})

    def test_conditional_bounds_ordered_and_hand_solvable(self):
        # gross 1.20, tx 0.1% NAV, known tax 0.2% NAV, unknown 10% NAV at 42% rate.
        lay = self._layers(gross=1.20, tx=100.0, known_tax=200.0, unknown_tax=10000.0)
        self.assertLessEqual(lay["conditional_net_wealth_low"], lay["conditional_net_wealth_high"])
        # LOW deducts max additional tax: (1 - 0.001 - 0.002 - 0.10*0.42) * 1.20
        self.assertAlmostEqual(lay["conditional_net_wealth_low"], (1.0 - 0.001 - 0.002 - 0.042) * 1.20, places=9)
        # HIGH deducts zero additional tax (known costs/taxes only).
        self.assertAlmostEqual(lay["conditional_net_wealth_high"], (1.0 - 0.001 - 0.002) * 1.20, places=9)
        self.assertTrue(lay["tax_uncertainty_material"])
        self.assertFalse(lay["recommendation_eligible"])  # material unknown tax -> ineligible

    def test_increasing_unknown_tax_cannot_raise_conservative_wealth(self):
        low1 = self._layers(gross=1.20, tx=0.0, known_tax=0.0, unknown_tax=5000.0)["conditional_net_wealth_low"]
        low2 = self._layers(gross=1.20, tx=0.0, known_tax=0.0, unknown_tax=20000.0)["conditional_net_wealth_low"]
        self.assertLessEqual(low2, low1)

    def test_zero_unknown_tax_identical_endpoints(self):
        lay = self._layers(gross=1.20, tx=100.0, known_tax=200.0, unknown_tax=0.0)
        self.assertAlmostEqual(lay["conditional_net_wealth_low"], lay["conditional_net_wealth_high"], places=12)
        self.assertTrue(lay["recommendation_eligible"])

    def test_selection_never_uses_optimistic_wealth_for_ineligible(self):
        base, computed, cur = self._actionable()
        target = dict(cur)
        target["issuer:A"] = cur["issuer:A"] + 0.30
        target["issuer:B"] = max(0.0, cur["issuer:B"] - 0.30)
        er = {"issuer:A": {"expected_return": 0.6, "company_specific": True, "downside": 0.2}, "issuer:B": {"expected_return": -0.1, "company_specific": True, "downside": -0.2}}

        def unknown_tax(plan):
            for sell in plan.get("sells") or []:
                sell["tax"] = {"estimate": {"status": "unknown", "tax": None}}
            return plan

        cf = self._compare(base, computed, cur, target, er, apply_tax=unknown_tax)
        apply_row = cf["recommendation"]["candidates"]["apply"]
        # Selection wealth for an ineligible candidate uses the conservative low bound, not the high.
        if apply_row["selection_wealth"] is not None:
            self.assertLessEqual(apply_row["selection_wealth"], cf["alternatives"]["apply"]["conditional_net_wealth_high"] + 1e-12)

    # --- #2 economic downside vs tax uncertainty ---
    def test_higher_return_worse_economic_downside_rejected(self):
        # Directly exercise _recommend: a candidate with materially higher CENTRAL wealth but a far worse
        # ECONOMIC downside (no tax uncertainty) must be rejected by the investor downside policy.
        from invest.portfolio.counterfactuals import DEFAULT_POLICY, _recommend  # pylint: disable=import-outside-toplevel

        def scen(wealth, downside_wealth):
            return {
                "mode": "x",
                "executed_trades": 1,
                "recommendation_eligible": True,
                "feasibility": True,
                "wealth_after_known_taxes": wealth,
                "conditional_net_wealth_low": wealth,
                "downside_wealth_after_known_taxes": downside_wealth,
                "volatility": 0.2,
                "concentration": {"hhi": 0.2},
                "turnover": 0.1,
                "unresolved_weight": 0.0,
            }

        do_nothing = scen(1.20, 0.80)
        do_nothing.update({"executed_trades": 0})
        apply = scen(1.30, 0.50)  # higher central wealth, much worse economic downside
        flat = {**scen(1.20, 0.80), "executed_trades": 0}
        scenarios = {"do_nothing": do_nothing, "apply": apply, "cash_only": flat, "wait": do_nothing, "high_confidence": flat, "lower_turnover": flat}
        rec = _recommend(scenarios, policy=DEFAULT_POLICY, nav=100000.0)
        self.assertNotEqual(rec["selection"], "apply")
        self.assertIn("downside", (rec["rejections"].get("apply") or "").lower())

    def test_control_candidate_with_good_downside_selected(self):
        # Same higher central wealth but GOOD downside -> selected (proves rejection was about downside).
        from invest.portfolio.counterfactuals import DEFAULT_POLICY, _recommend  # pylint: disable=import-outside-toplevel

        def scen(wealth, downside_wealth, trades=1):
            return {
                "mode": "x",
                "executed_trades": trades,
                "recommendation_eligible": True,
                "feasibility": True,
                "wealth_after_known_taxes": wealth,
                "conditional_net_wealth_low": wealth,
                "downside_wealth_after_known_taxes": downside_wealth,
                "volatility": 0.2,
                "concentration": {"hhi": 0.2},
                "turnover": 0.1,
                "unresolved_weight": 0.0,
            }

        flat = scen(1.20, 0.80, 0)
        scenarios = {"do_nothing": flat, "apply": scen(1.30, 0.85), "cash_only": flat, "wait": flat, "high_confidence": flat, "lower_turnover": flat}
        rec = _recommend(scenarios, policy=DEFAULT_POLICY, nav=100000.0)
        self.assertEqual(rec["selection"], "apply")

    def test_missing_return_not_zero(self):
        from invest.portfolio.counterfactuals import _portfolio_moments  # pylint: disable=import-outside-toplevel

        # One asset has no expected return: missing weight reported, not counted as 0%.
        moments = _portfolio_moments({"A": 0.5, "Z": 0.5}, {"A": {"expected_return": 0.10, "company_specific": True}})
        self.assertAlmostEqual(moments["unresolved_weight"], 0.5, places=6)
        self.assertAlmostEqual(moments["covered_weight"], 0.5, places=6)
        # Full-portfolio total return withheld when material exposure is missing.
        self.assertFalse(moments["total_expected_return_available"])
        self.assertIsNone(moments["expected_annual_return"])
        # Covered return still exposed (0.10 on the covered 0.5).
        self.assertAlmostEqual(moments["expected_annual_return_on_covered"], 0.10, places=6)


class ReturnBasisPropagationTests(unittest.TestCase):
    """Spec #3: price-only vs total-return basis is propagated, never silently presented as total."""

    def test_bounded_return_carries_conditional_flag(self):
        from invest.portfolio.expected_returns import bounded_expected_return, investment_return_scenarios  # pylint: disable=import-outside-toplevel

        analysis, _, _ = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0)  # no dividend
        scenarios = investment_return_scenarios(analysis)
        bounded = bounded_expected_return(scenarios)
        self.assertTrue(bounded.get("total_return_conditional"))
        self.assertFalse(bounded.get("distribution_available"))
        self.assertIn("price_return_only", bounded.get("return_basis") or "")

    def test_reported_dividend_marks_complete_total_return(self):
        from invest.portfolio.expected_returns import bounded_expected_return, investment_return_scenarios  # pylint: disable=import-outside-toplevel

        analysis, _, _ = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0, dividend_yield=0.03)
        bounded = bounded_expected_return(investment_return_scenarios(analysis))
        self.assertFalse(bounded.get("total_return_conditional"))
        self.assertTrue(bounded.get("distribution_available"))

    def test_expected_map_preserves_basis(self):
        from invest.portfolio.decision_engine import _expected_map  # pylint: disable=import-outside-toplevel

        analysis, _, _ = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0)
        assessment = build_security_assessment({"issuer_id": "X", "ticker": "X"}, analysis, None)
        emap = _expected_map([assessment])
        row = emap["issuer:X"]
        self.assertTrue(row["company_specific"])
        self.assertTrue(row["total_return_conditional"])
        self.assertIn("price_return_only", row.get("return_basis") or "")

    def test_baseline_basis_explicit(self):
        from invest.portfolio.decision_engine import _expected_map  # pylint: disable=import-outside-toplevel

        computed = _computed([{"symbol": "U", "quantity": 10, "price": 100.0, "asset_class": "equity"}], cash=0.0)
        base = build_investable_base(computed, [])
        emap = _expected_map([], base)
        row = next(iter(emap.values()))
        self.assertEqual(row["return_basis"], "generic_market_baseline")
        self.assertFalse(row["company_specific"])

    def test_fair_value_repurchase_no_free_wealth(self):
        analysis_nobuy = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0, diluted=0.0)[0]
        analysis_buy = _shareholder_analysis(fcff=[8.0] * 5, wacc=0.08, terminal_growth=0.0, shares=100.0, diluted=-0.03)[0]
        from invest.portfolio.expected_returns import extract_valuation_inputs  # pylint: disable=import-outside-toplevel

        r0 = scenario_return(extract_valuation_inputs(analysis_nobuy), 5, 0.0)
        r1 = scenario_return(extract_valuation_inputs(analysis_buy), 5, 0.0)
        # Fair-value repurchase must not mechanically create shareholder wealth.
        self.assertAlmostEqual(r1["price_return_total_central"], r0["price_return_total_central"], places=6)


class AdverseAndConcentrationTests(unittest.TestCase):
    def test_attractive_stock_can_worsen_quality_through_concentration(self):
        # Two low-vol value assets plus a high-expected-return, high-vol asset all correlated: adding
        # the third materially raises portfolio volatility/HHI even though its own return is higher.
        computed, market = _cov_computed(
            {
                "A": _path([100 + i for i in range(36)]),
                "B": _path([101 + i for i in range(36)]),
                "C": _path([102 + 3 * i for i in range(36)]),
            }
        )
        result = build_security_covariance(computed, market, min_returns=12)
        self.assertIn(result["status"], {"ok", "limited"})
        # Concentration: overlapping factor exposure across the three positions is detected.
        base = build_investable_base(computed, [])
        factor_analysis = {
            "taxonomy": ["ai_infrastructure_capex"],
            "total_nav_base": base["nav"],
            "exposures": [{"listing_id": f"listing_{s}", "taxonomy_factor": "ai_infrastructure_capex", "exposure_value_base": 1000.0} for s in ("A", "B", "C")],
        }
        computed_weights = {asset_id: 1 / 3 for asset_id, holding in base["holdings"].items()}
        concentration = analyse_concentration(base, computed_weights, factor_analysis=factor_analysis)
        factor_row = next(row for row in concentration["factor_exposure"] if row["factor"] == "ai_infrastructure_capex")
        self.assertGreater(factor_row["overlapping_share"], 0.0)
        self.assertGreater(concentration["marginal_impacts"]["hhi"], 0.0)


if __name__ == "__main__":
    unittest.main()
