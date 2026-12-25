# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,too-many-lines
"""Milestone 7.4 WP10/WP11 — strategic modes and constraint enforcement.

Synthetic deterministic cases for the four strategic integration semantics (current preserved,
soft preference, hard mandate, user-specified target), the WP11 constraint_enforcement catalog,
pre-solve enforcement of supported constraints, unsupported-mandatory blocking of authoritative
recommendations, preservation of the current portfolio alternative, and no-leverage/cash
conservation.  No network is used; expected returns are supplied as overrides.
"""

from __future__ import annotations

import unittest

from invest.portfolio.optimizer import build_investable_base, optimize_portfolio
from invest.portfolio.optimizer_constraints import (
    CANONICAL_CONSTRAINTS,
    build_constraint_enforcement,
    evaluate_constraints,
)
from invest.portfolio.strategic import (
    MODES,
    apply_sleeve_bounds,
    equity_sleeve_constraints,
    implementation_gaps,
    resolve_mode,
    sleeve_budget_cap,
)


def _computed(rows, *, cash=1000.0):
    positions = []
    for row in rows:
        positions.append(
            {
                "lot_id": f"lot_{row['symbol']}",
                "listing_id": row["symbol"],
                "instrument_id": f"inst_{row['symbol']}",
                "issuer_id": row.get("issuer_id", row["symbol"]),
                "symbol": row["symbol"],
                "name": row["symbol"],
                "asset_class": row.get("asset_class", "equity"),
                "currency": row.get("currency", "EUR"),
                "economic_currency": row.get("economic_currency"),
                "liquidity_score": row.get("liquidity_score"),
                "quantity": row["quantity"],
                "market_price": row["price"],
                "market_value_base": row["quantity"] * row["price"],
                "nontradable": row.get("nontradable", False),
                "external_asset": row.get("external_asset", False),
                "account_id": row.get("account_id", "A"),
                "sector": row.get("sector", "Tech"),
                "country": row.get("country", "US"),
            }
        )
    cash_total = cash if not isinstance(cash, dict) else sum(cash.values())
    nav = sum(p["market_value_base"] for p in positions) + cash_total
    return {
        "portfolio_id": "m74",
        "positions": positions,
        "totals": {"total_net_assets": nav, "available_cash": cash_total},
    }


def _base(rows, *, cash=1000.0):
    return build_investable_base(_computed(rows, cash=cash), [])


def _asset(base, symbol):
    for asset_id in base["investable_asset_ids"]:
        if base["holdings"][asset_id].get("symbol") == symbol:
            return asset_id
    raise AssertionError(f"no investable asset for {symbol}")


def _overrides(base, returns):
    """returns: {symbol: expected_return} -> expected_overrides keyed by asset id."""
    out = {}
    for symbol, rate in returns.items():
        out[_asset(base, symbol)] = {
            "expected_return": rate,
            "available": True,
            "confidence": "high",
            "uncertainty": 0.1,
            "downside": rate - 0.2,
            "upside": rate + 0.2,
        }
    return out


def _strategic(equities=0.30, lower=0.25, upper=0.35, **extra_weights):
    weights = {"equities": equities, **extra_weights}
    return {"recommendation": {"weights": weights, "ranges": {"equities": {"lower": lower, "upper": upper}}}}


def _two_equities():
    return [
        {"symbol": "A", "quantity": 10, "price": 100.0, "sector": "Tech", "country": "US"},
        {"symbol": "B", "quantity": 10, "price": 100.0, "sector": "Finance", "country": "DE"},
    ]


class StrategicModeTests(unittest.TestCase):
    """WP10: four distinct semantics, backward-compatible names, gaps, no renormalisation."""

    def test_modes_include_legacy_and_new_names(self):
        for name in ("security_selection_within_sleeve", "implement_strategic_allocation", "full_multiasset_rebalance", "strategic_soft_preference", "user_specified_target"):
            self.assertIn(name, MODES)

    def test_current_allocation_preserved(self):
        base = _base(_two_equities(), cash=1000.0)
        sleeve = equity_sleeve_constraints(base)
        self.assertEqual(sleeve["mode"], "security_selection_within_sleeve")
        self.assertEqual(sleeve["semantic"], "current_allocation_preserved")
        self.assertFalse(sleeve["hard_mandate"])
        self.assertFalse(sleeve["is_soft_preference"])
        self.assertAlmostEqual(sleeve["equity_lower"], sleeve["equity_current"], places=9)
        self.assertAlmostEqual(sleeve["equity_upper"], sleeve["equity_current"], places=9)

    def test_soft_preference_distinct_from_hard_mandate(self):
        base = _base(_two_equities(), cash=1000.0)
        soft = equity_sleeve_constraints(base, strategic=_strategic(), mode="strategic_soft_preference")
        hard = equity_sleeve_constraints(base, strategic=_strategic())
        self.assertEqual(soft["mode"], "strategic_soft_preference")
        self.assertEqual(soft["semantic"], "strategic_allocation_soft_preference")
        self.assertFalse(soft["hard_mandate"])
        self.assertTrue(soft["is_soft_preference"])
        # Soft: hard bounds stay wide; the band lives in the soft fields only.
        self.assertAlmostEqual(soft["equity_lower"], 0.0)
        self.assertAlmostEqual(soft["equity_upper"], 1.0)
        self.assertAlmostEqual(soft["soft_equity_target"], 0.30)
        self.assertAlmostEqual(soft["soft_equity_lower"], 0.25)
        self.assertAlmostEqual(soft["soft_equity_upper"], 0.35)
        self.assertEqual(soft["mandate_status"], "soft_preference")
        self.assertIsNone(sleeve_budget_cap(base, soft))
        # Hard (legacy name/default with a strategic allocation): band enforced.
        self.assertEqual(hard["mode"], "implement_strategic_allocation")
        self.assertEqual(hard["semantic"], "strategic_allocation_hard_mandate")
        self.assertTrue(hard["hard_mandate"])
        self.assertAlmostEqual(hard["equity_lower"], 0.25)
        self.assertAlmostEqual(hard["equity_upper"], 0.35)
        self.assertAlmostEqual(sleeve_budget_cap(base, hard), 0.35)
        # apply_sleeve_bounds annotates differently and never bounds softly.
        self.assertIn("_sleeve", apply_sleeve_bounds(base, {}, hard))
        self.assertNotIn("_sleeve", apply_sleeve_bounds(base, {}, soft))
        self.assertIn("_sleeve_soft", apply_sleeve_bounds(base, {}, soft))

    def test_soft_flag_resolves_to_soft_mode(self):
        self.assertEqual(resolve_mode(strategic=_strategic(), mode=None, soft_preference=True), "strategic_soft_preference")
        self.assertEqual(resolve_mode(strategic=_strategic(), mode=None), "implement_strategic_allocation")
        with self.assertRaises(ValueError):
            resolve_mode(strategic=None, mode="not_a_mode")

    def test_user_specified_target_hard_and_soft(self):
        base = _base(_two_equities(), cash=1000.0)
        hard = equity_sleeve_constraints(base, user_target={"equities": 0.50, "ranges": {"equities": {"lower": 0.45, "upper": 0.55}}})
        self.assertEqual(hard["mode"], "user_specified_target")
        self.assertEqual(hard["semantic"], "user_specified_target_allocation")
        self.assertTrue(hard["hard_mandate"])
        self.assertAlmostEqual(hard["user_equity_target"], 0.50)
        self.assertAlmostEqual(hard["equity_lower"], 0.45)
        self.assertAlmostEqual(hard["equity_upper"], 0.55)
        self.assertEqual(hard["target_source"], "user_specified")

        soft = equity_sleeve_constraints(base, user_target={"equities": 0.30, "hard": False})
        self.assertEqual(soft["mode"], "user_specified_target")
        self.assertTrue(soft["is_soft_preference"])
        self.assertFalse(soft["hard_mandate"])
        self.assertAlmostEqual(soft["soft_equity_target"], 0.30)
        self.assertAlmostEqual(soft["equity_upper"], 1.0)

        # User target carried on the base also resolves the mode.
        base2 = dict(base, user_specified_target={"equities": 0.40})
        sleeve2 = equity_sleeve_constraints(base2)
        self.assertEqual(sleeve2["mode"], "user_specified_target")
        self.assertAlmostEqual(sleeve2["equity_target"], 0.40)

    def test_user_target_missing_falls_back_explicitly(self):
        base = _base(_two_equities(), cash=1000.0)
        sleeve = equity_sleeve_constraints(base, mode="user_specified_target")
        self.assertEqual(sleeve["mode"], "security_selection_within_sleeve")
        self.assertEqual(sleeve["requested_mode"], "user_specified_target")
        self.assertTrue(any(g["issue"] == "user_target_requested_but_unavailable" for g in sleeve["implementation_gaps"]))

    def test_no_permitted_instrument_reports_gap_not_forced(self):
        # Only a non-investable bond is held: there is no permitted equity instrument at all.
        base = {
            "nav": 100000.0,
            "cash_weight": 0.10,
            "current_investable_share_of_nav": 0.0,
            "holdings": {"listing:BOND": {"asset_class": "government_bond", "value_base": 90000.0, "investable": False}},
        }
        sleeve = equity_sleeve_constraints(base, strategic=_strategic())
        self.assertTrue(sleeve["hard_mandate"])
        self.assertEqual(sleeve["mandate_status"], "infeasible")
        self.assertFalse(sleeve["implementation_feasible"])
        issues = {g["issue"] for g in sleeve["implementation_gaps"]}
        self.assertIn("no_permitted_instrument_for_asset_class", issues)
        # The hard band is reported as-is, never silently relaxed toward what exists.
        self.assertAlmostEqual(sleeve["equity_lower"], 0.25)
        self.assertAlmostEqual(sleeve["equity_upper"], 0.35)

    def test_unmet_asset_class_target_without_instrument_is_gap(self):
        base = _base(_two_equities(), cash=1000.0)
        sleeve = equity_sleeve_constraints(base, strategic=_strategic(government_bonds=0.30))
        gaps = implementation_gaps(base, sleeve)
        gov = [g for g in gaps if g.get("asset_class") == "government_bonds"]
        self.assertTrue(gov)
        self.assertTrue(gov[0]["blocking"])

    def test_hard_mandate_beyond_deployable_capital_is_infeasible(self):
        base = {
            "nav": 100000.0,
            "cash_weight": 0.01,
            "current_investable_share_of_nav": 0.09,
            "holdings": {"listing:A": {"asset_class": "equity", "value_base": 9000.0, "investable": True}},
        }
        sleeve = equity_sleeve_constraints(base, strategic=_strategic(equities=0.60, lower=0.50, upper=0.70))
        self.assertEqual(sleeve["mandate_status"], "infeasible")
        self.assertTrue(any(g["issue"] == "strategic_target_exceeds_deployable_capital" for g in sleeve["implementation_gaps"]))
        # Locked/restricted capital is distinguished from deployable capital.
        self.assertAlmostEqual(sleeve["deployable_equity_max"], 0.10)

    def test_equity_sleeve_not_renormalised_to_portfolio(self):
        rows = [
            {"symbol": "A", "quantity": 200, "price": 100.0},
            {"symbol": "B", "quantity": 200, "price": 100.0},
            {"symbol": "BOND", "quantity": 500, "price": 100.0, "asset_class": "government_bond"},
        ]
        base = _base(rows, cash=10000.0)  # NAV 100k: equities 40%, fund excluded 50%, cash 10%
        sleeve = equity_sleeve_constraints(base, strategic=_strategic())
        self.assertAlmostEqual(sleeve["equity_current"], 0.40, places=9)
        self.assertNotAlmostEqual(sleeve["equity_current"], 1.0)
        self.assertAlmostEqual(sleeve["class_weights"]["equities"], 0.40, places=9)
        self.assertAlmostEqual(sleeve["investable_capital"]["investable_share_of_nav"], 0.40, places=9)
        # Whole-portfolio target is a fraction of NAV, not of the sleeve.
        self.assertEqual(sleeve["equity_target_basis"], "whole_portfolio_nav_weight")
        self.assertAlmostEqual(sleeve["equity_target"], 0.30)
        res = optimize_portfolio(dict(base, strategic_sleeve=sleeve), [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0})
        self.assertLessEqual(res["budget"], 0.35 + 1e-9)  # hard upper band, as a NAV fraction
        self.assertLessEqual(sum(res["methods"]["mean_variance"]["weights"].values()), 0.35 + 1e-9)

    def test_preferences_vs_hard_constraints(self):
        base = _base(_two_equities(), cash=1000.0)
        sleeve = equity_sleeve_constraints(base)
        self.assertAlmostEqual(sleeve["preferences"]["drawdown_tolerance"], 0.35)
        self.assertTrue(sleeve["preferences"]["long_horizon"])
        self.assertTrue(sleeve["hard_constraints"]["no_leverage"])

    def test_trading_vs_economic_currency_preserved(self):
        rows = [{"symbol": "A", "quantity": 10, "price": 100.0, "currency": "EUR", "economic_currency": "USD"}]
        base = _base(rows, cash=0.0)
        meta = base["metadata"][_asset(base, "A")]
        self.assertEqual(meta["trading_currency"], "EUR")
        self.assertEqual(meta["economic_currency"], "USD")
        sleeve = equity_sleeve_constraints(base)
        dist = sleeve["trading_vs_economic_currency"]
        self.assertEqual(len(dist), 1)
        self.assertEqual(dist[0]["trading_currency"], "EUR")
        self.assertEqual(dist[0]["economic_currency"], "USD")


class ConstraintEnforcementTests(unittest.TestCase):
    """WP11: catalog completeness, honest statuses, post-solve evaluation additions."""

    def test_catalog_covers_every_canonical_constraint(self):
        catalog = build_constraint_enforcement(constraints={})
        self.assertEqual(tuple(catalog), CANONICAL_CONSTRAINTS)
        for name, entry in catalog.items():
            self.assertIn(entry["status"], ("enforced", "partially_enforced", "unsupported", "not_applicable"), name)
            self.assertTrue(entry["mechanism"], name)
            self.assertTrue(entry["evidence"], name)
            self.assertTrue(entry["reason"], name)

    def test_only_reported_is_never_enforced(self):
        # Standalone evaluation is post-solve only: checks exist but nothing is guaranteed pre-solve.
        catalog = build_constraint_enforcement(
            constraints={"max_sector_weight": 0.3, "max_single_position": 0.2},
            weights={"a": 0.2},
            metadata={"a": {"sector": "Tech"}},
        )
        self.assertEqual(catalog["sector_concentration"]["status"], "partially_enforced")
        self.assertEqual(catalog["position_limits"]["status"], "partially_enforced")
        self.assertEqual(catalog["no_leverage"]["status"], "partially_enforced")

    def test_issuer_concentration_evaluated_by_issuer(self):
        metadata = {"l1": {"issuer_id": "A"}, "l2": {"issuer_id": "A"}, "l3": {"issuer_id": "B"}}
        result = evaluate_constraints({"l1": 0.2, "l2": 0.2, "l3": 0.1}, constraints={"max_issuer_weight": 0.3, "max_single_position": 1.0}, metadata=metadata)
        self.assertFalse(result["feasible"])
        self.assertTrue(any(v["constraint"] == "max_issuer_weight" for v in result["hard_violations"]))
        self.assertEqual(result["constraint_enforcement"]["issuer_concentration"]["status"], "partially_enforced")

    def test_factor_without_exposure_is_unsupported(self):
        result = evaluate_constraints({"a": 0.2}, constraints={"max_factor_weight": 0.3, "max_single_position": 1.0}, metadata={"a": {}}, factor_exposure=None)
        self.assertEqual(result["constraint_enforcement"]["shared_economic_factor_exposure"]["status"], "unsupported")
        with_data = evaluate_constraints(
            {"a": 0.2, "b": 0.2}, constraints={"max_factor_weight": 0.3, "max_single_position": 1.0}, metadata={"a": {}, "b": {}}, factor_exposure={"a": {"oil": 1.0}, "b": {"oil": 1.0}}
        )
        self.assertEqual(with_data["constraint_enforcement"]["shared_economic_factor_exposure"]["status"], "partially_enforced")
        self.assertFalse(with_data["feasible"])

    def test_missing_metadata_is_unsupported_not_enforced(self):
        catalog = build_constraint_enforcement(constraints={"max_sector_weight": 0.3, "max_region_weight": 0.4}, weights={"a": 0.2}, metadata={"a": {}})
        self.assertEqual(catalog["sector_concentration"]["status"], "unsupported")
        self.assertEqual(catalog["geographic_exposure"]["status"], "unsupported")

    def test_broker_reserves_partial_with_data_unsupported_without(self):
        ev = evaluate_constraints({"a": 0.2}, constraints={"min_cash_per_broker": 0.05, "max_single_position": 1.0}, metadata={"a": {}}, per_broker_cash={"ibkr": 0.01})
        self.assertEqual(ev["constraint_enforcement"]["broker_account_cash_reserves"]["status"], "partially_enforced")
        self.assertTrue(any(v["constraint"] == "min_cash_per_broker" for v in ev["hard_violations"]))
        no_data = build_constraint_enforcement(constraints={"min_cash_per_broker": 0.05}, weights={"a": 0.2}, metadata={"a": {}})
        self.assertEqual(no_data["broker_account_cash_reserves"]["status"], "unsupported")

    def test_user_specified_group_limits_evaluated(self):
        ev = evaluate_constraints({"a": 0.4}, constraints={"max_single_position": 1.0, "user_specified_constraints": {"max_sector_weight": {"Tech": 0.25}}}, metadata={"a": {"sector": "Tech"}})
        self.assertFalse(ev["feasible"])
        self.assertTrue(any(v["constraint"] == "user_specified:sector" for v in ev["hard_violations"]))
        self.assertEqual(ev["constraint_enforcement"]["user_specified_constraints"]["status"], "partially_enforced")

    def test_user_specified_unknown_keys_unsupported(self):
        catalog = build_constraint_enforcement(constraints={"user_specified_constraints": {"alchemy": {"gold": 0.1}}}, weights={"a": 0.2}, metadata={"a": {}})
        self.assertEqual(catalog["user_specified_constraints"]["status"], "unsupported")

    def test_tax_lot_preference_is_unsupported_in_weight_solve(self):
        catalog = build_constraint_enforcement(constraints={"tax_lot_preference": "fifo"}, weights={"a": 0.2}, metadata={"a": {}})
        entry = catalog["tax_lot_preferences"]
        self.assertEqual(entry["status"], "unsupported")
        self.assertIn("downstream", entry["mechanism"])

    def test_liquidity_without_metadata_unsupported(self):
        catalog = build_constraint_enforcement(constraints={"min_liquidity_score": 0.5}, weights={"a": 0.2}, metadata={"a": {}})
        self.assertEqual(catalog["liquidity_requirements"]["status"], "unsupported")


class OptimizerWiringTests(unittest.TestCase):
    """WP11/WP10: pre-solve tightening, mandatory blocking, soft vs hard in the optimizer."""

    def test_default_catalog_enforced_vs_partial(self):
        base = _base(_two_equities(), cash=1000.0)
        res = optimize_portfolio(base, [], covariance=None)
        cat = res["constraint_enforcement"]
        self.assertEqual(cat["no_leverage"]["status"], "enforced")
        self.assertEqual(cat["position_limits"]["status"], "enforced")
        self.assertEqual(cat["turnover_limits"]["status"], "partially_enforced")
        self.assertEqual(cat["sector_concentration"]["status"], "not_applicable")
        self.assertTrue(res["mandatory_constraints_satisfied"])
        self.assertIn("current", res["methods"])

    def test_sector_limit_tightens_pre_solve_but_reports_partial(self):
        rows = [
            {"symbol": "A", "quantity": 10, "price": 100.0, "sector": "Tech"},
            {"symbol": "B", "quantity": 10, "price": 100.0, "sector": "Tech"},
            {"symbol": "C", "quantity": 10, "price": 100.0, "sector": "Finance"},
        ]
        base = _base(rows, cash=1000.0)
        res = optimize_portfolio(
            base, [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0, "max_sector_weight": 0.40}, expected_overrides=_overrides(base, {"A": 0.30, "B": 0.0, "C": 0.05})
        )
        a_id, b_id = _asset(base, "A"), _asset(base, "B")
        weights = res["methods"]["mean_variance"]["weights"]
        self.assertLessEqual(weights[a_id], 0.40 + 1e-9)
        self.assertLessEqual(weights[b_id], 0.40 + 1e-9)
        self.assertEqual(res["constraint_enforcement"]["sector_concentration"]["status"], "partially_enforced")

    def test_issuer_limit_tightens_per_asset(self):
        rows = [
            {"symbol": "A1", "quantity": 10, "price": 100.0, "issuer_id": "A"},
            {"symbol": "A2", "quantity": 10, "price": 100.0, "issuer_id": "A"},
            {"symbol": "B", "quantity": 10, "price": 100.0, "issuer_id": "B"},
        ]
        base = _base(rows, cash=1000.0)
        res = optimize_portfolio(
            base, [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0, "max_issuer_weight": 0.30}, expected_overrides=_overrides(base, {"A1": 0.30, "A2": 0.0, "B": 0.05})
        )
        self.assertLessEqual(res["methods"]["mean_variance"]["weights"][_asset(base, "A1")], 0.30 + 1e-9)
        self.assertEqual(res["constraint_enforcement"]["issuer_concentration"]["status"], "partially_enforced")

    def test_factor_limit_tightens_per_asset_with_exposure(self):
        base = _base(_two_equities(), cash=1000.0)
        a_id, b_id = _asset(base, "A"), _asset(base, "B")
        factor_exposure = {a_id: {"oil": 1.0}, b_id: {"oil": 0.5}}
        res = optimize_portfolio(
            base,
            [],
            covariance=None,
            constraints={"max_single_position": 1.0, "max_turnover": 1.0, "max_factor_weight": 0.30},
            expected_overrides=_overrides(base, {"A": 0.30, "B": 0.0}),
            factor_exposure=factor_exposure,
        )
        self.assertLessEqual(res["methods"]["mean_variance"]["weights"][a_id], 0.30 + 1e-9)
        self.assertEqual(res["constraint_enforcement"]["shared_economic_factor_exposure"]["status"], "partially_enforced")

    def test_user_specified_limit_tightens_pre_solve(self):
        base = _base(_two_equities(), cash=1000.0)
        res = optimize_portfolio(
            base,
            [],
            covariance=None,
            constraints={"max_single_position": 1.0, "max_turnover": 1.0, "user_specified_constraints": {"max_sector_weight": {"Tech": 0.25}}},
            expected_overrides=_overrides(base, {"A": 0.30, "B": 0.0}),
        )
        self.assertLessEqual(res["methods"]["mean_variance"]["weights"][_asset(base, "A")], 0.25 + 1e-9)
        self.assertEqual(res["constraint_enforcement"]["user_specified_constraints"]["status"], "partially_enforced")

    def test_liquidity_blocks_increase_pre_solve(self):
        rows = [
            {"symbol": "A", "quantity": 10, "price": 100.0, "liquidity_score": 0.1},
            {"symbol": "B", "quantity": 10, "price": 100.0, "liquidity_score": 0.9, "sector": "Finance"},
        ]
        base = _base(rows, cash=1000.0)
        a_id = _asset(base, "A")
        current_a = base["current_investable_weights"][a_id]
        res = optimize_portfolio(
            base, [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0, "min_liquidity_score": 0.5}, expected_overrides=_overrides(base, {"A": 0.40, "B": 0.0})
        )
        self.assertLessEqual(res["methods"]["mean_variance"]["weights"][a_id], current_a + 1e-9)
        self.assertEqual(res["constraint_enforcement"]["liquidity_requirements"]["status"], "partially_enforced")

    def test_purchase_and_locked_bounds_enforced_in_solve(self):
        rows = [*_two_equities(), {"symbol": "LOCK", "quantity": 10, "price": 100.0, "sector": "Energy"}]
        base = _base(rows, cash=0.0)
        b_id, lock_id = _asset(base, "B"), _asset(base, "LOCK")
        cur_b = base["current_investable_weights"][b_id]
        cur_lock = base["current_investable_weights"][lock_id]
        bounds = {b_id: {"upper": cur_b, "reason": "purchase_blocked"}, lock_id: {"lower": cur_lock, "upper": cur_lock, "locked": True}}
        res = optimize_portfolio(
            base, [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0}, expected_overrides=_overrides(base, {"A": 0.0, "B": 0.40, "LOCK": 0.40}), weight_bounds=bounds
        )
        weights = res["methods"]["mean_variance"]["weights"]
        self.assertLessEqual(weights[b_id], cur_b + 1e-9)
        self.assertAlmostEqual(weights[lock_id], cur_lock, places=6)
        self.assertEqual(res["constraint_enforcement"]["purchase_restrictions"]["status"], "enforced")
        self.assertEqual(res["constraint_enforcement"]["locked_positions"]["status"], "enforced")

    def test_restricted_holdings_excluded_and_reported_enforced(self):
        rows = [*_two_equities(), {"symbol": "R", "quantity": 10, "price": 100.0, "nontradable": True, "sector": "Energy"}]
        base = _base(rows, cash=0.0)
        res = optimize_portfolio(base, [], covariance=None)
        for result in res["methods"].values():
            self.assertTrue(all("R" not in asset_id for asset_id in result["weights"]))
        self.assertEqual(res["constraint_enforcement"]["restricted_holdings"]["status"], "enforced")

    def test_unsupported_mandatory_factor_blocks_authoritative(self):
        base = _base(_two_equities(), cash=1000.0)
        overrides = _overrides(base, {"A": 0.30, "B": 0.0})
        control = optimize_portfolio(base, [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0, "max_factor_weight": 0.90}, expected_overrides=overrides)
        self.assertTrue(control["mandatory_constraints_satisfied"])  # control: factor limit not mandatory

        blocked = optimize_portfolio(
            base,
            [],
            covariance=None,
            constraints={"max_single_position": 1.0, "max_turnover": 1.0, "max_factor_weight": 0.90, "mandatory_constraints": ["shared_economic_factor_exposure"]},
            expected_overrides=overrides,
        )
        self.assertEqual(blocked["constraint_enforcement"]["shared_economic_factor_exposure"]["status"], "unsupported")
        self.assertFalse(blocked["mandatory_constraints_satisfied"])
        self.assertFalse(blocked["authoritative_recommendation_eligible"])
        self.assertTrue(blocked["authoritative_recommendation_blocked_reasons"])
        self.assertFalse(blocked["actionable"])
        self.assertEqual(blocked["recommended_method"]["method"], "current")
        # Current portfolio remains a genuine alternative with zero turnover.
        self.assertEqual(blocked["methods"]["current"]["turnover_vs_current"], 0.0)
        self.assertEqual(blocked["methods"]["current"]["weights"], base["current_investable_weights"])

    def test_unsupported_mandatory_tax_lot_blocks_authoritative(self):
        base = _base(_two_equities(), cash=1000.0)
        res = optimize_portfolio(
            base,
            [],
            covariance=None,
            constraints={"max_single_position": 1.0, "max_turnover": 1.0, "tax_lot_preference": "fifo", "mandatory_constraints": ["tax_lot_preferences"]},
            expected_overrides=_overrides(base, {"A": 0.30, "B": 0.0}),
        )
        self.assertEqual(res["constraint_enforcement"]["tax_lot_preferences"]["status"], "unsupported")
        self.assertFalse(res["mandatory_constraints_satisfied"])
        self.assertFalse(res["actionable"])
        self.assertEqual(res["recommended_method"]["method"], "current")

    def test_mandatory_enforced_constraints_do_not_block(self):
        base = _base(_two_equities(), cash=1000.0)
        res = optimize_portfolio(
            base,
            [],
            covariance=None,
            constraints={"max_single_position": 1.0, "max_turnover": 1.0, "mandatory_constraints": ["no_leverage", "position_limits"]},
            expected_overrides=_overrides(base, {"A": 0.30, "B": 0.0}),
        )
        self.assertTrue(res["mandatory_constraints_satisfied"])
        self.assertTrue(res["authoritative_recommendation_eligible"])

    def test_hard_mandate_infeasible_explicit_in_optimizer(self):
        base = _base(_two_equities(), cash=1000.0)  # investable budget 2/3 of NAV
        sleeve = equity_sleeve_constraints(base, strategic=_strategic(equities=0.90, lower=0.85, upper=0.95))
        res = optimize_portfolio(
            dict(base, strategic_sleeve=sleeve), [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0}, expected_overrides=_overrides(base, {"A": 0.30, "B": 0.0})
        )
        self.assertEqual(res["feasibility_status"], "infeasible_mandate")
        self.assertFalse(res["mandate_feasible"])
        self.assertIn("strategic_lower_band_exceeds_deployable_budget", res["mandate_infeasible_reasons"])
        self.assertFalse(res["actionable"])
        self.assertFalse(res["authoritative_recommendation_eligible"])
        self.assertEqual(res["recommended_method"]["method"], "current")
        self.assertEqual(res["methods"]["current"]["turnover_vs_current"], 0.0)
        # Separation: the solver can converge while the mandate is mathematically infeasible.
        self.assertTrue(res["convergence"]["solver_converged"])
        self.assertFalse(res["mathematical_feasibility"])
        for result in res["methods"].values():
            self.assertFalse(result["constraints"]["feasible"])

    def test_soft_preference_guides_without_infeasibility(self):
        base = _base(_two_equities(), cash=1000.0)  # budget 2/3
        overrides = _overrides(base, {"A": 0.30, "B": 0.10})
        soft_sleeve = equity_sleeve_constraints(base, strategic=_strategic(equities=0.90, lower=0.85, upper=0.95), mode="strategic_soft_preference")
        soft = optimize_portfolio(dict(base, strategic_sleeve=soft_sleeve), [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0}, expected_overrides=overrides)
        # Soft target unreachable inside the budget: still feasible, deviation reported only.
        self.assertEqual(soft["feasibility_status"], "feasible")
        self.assertAlmostEqual(soft["budget"], base["current_investable_share_of_nav"], places=9)
        mv = soft["methods"]["mean_variance"]
        self.assertTrue(mv["constraints"]["feasible"])
        self.assertIsNotNone(mv["strategic_band_status"]["soft_deviation"])
        self.assertTrue(mv["constraints"]["soft_breaches"])  # outside the soft band, not hard

    def test_soft_vs_hard_optimizer_budgets_differ(self):
        base = _base(_two_equities(), cash=1000.0)
        overrides = _overrides(base, {"A": 0.30, "B": 0.10})
        soft_sleeve = equity_sleeve_constraints(base, strategic=_strategic(), mode="strategic_soft_preference")
        hard_sleeve = equity_sleeve_constraints(base, strategic=_strategic())
        soft = optimize_portfolio(dict(base, strategic_sleeve=soft_sleeve), [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0}, expected_overrides=overrides)
        hard = optimize_portfolio(dict(base, strategic_sleeve=hard_sleeve), [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0}, expected_overrides=overrides)
        self.assertAlmostEqual(soft["budget"], base["current_investable_share_of_nav"], places=9)
        self.assertLessEqual(hard["budget"], 0.35 + 1e-9)
        hard_total = sum(hard["methods"]["mean_variance"]["weights"].values())
        self.assertGreaterEqual(hard_total, 0.25 - 1e-6)
        self.assertLessEqual(hard_total, 0.35 + 1e-6)
        self.assertTrue(hard["methods"]["mean_variance"]["constraints"]["feasible"])

    def test_user_target_optimizer_enforces_band(self):
        base = _base(_two_equities(), cash=1000.0)
        sleeve = equity_sleeve_constraints(base, user_target={"equities": 0.50, "ranges": {"equities": {"lower": 0.45, "upper": 0.55}}})
        res = optimize_portfolio(
            dict(base, strategic_sleeve=sleeve), [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0}, expected_overrides=_overrides(base, {"A": 0.30, "B": 0.0})
        )
        self.assertEqual(res["strategic_mode"], "user_specified_target")
        total = sum(res["methods"]["mean_variance"]["weights"].values())
        self.assertGreaterEqual(total, 0.45 - 1e-6)
        self.assertLessEqual(total, 0.55 + 1e-6)
        self.assertTrue(res["methods"]["mean_variance"]["constraints"]["feasible"])

    def test_legacy_strategic_equity_cap_still_works(self):
        base = _base(_two_equities(), cash=1000.0)
        capped = dict(base, strategic_equity_cap=0.20)
        res = optimize_portfolio(capped, [], covariance=None, constraints={"max_single_position": 1.0, "max_turnover": 1.0})
        self.assertLessEqual(res["budget"], 0.20 + 1e-9)

    def test_no_leverage_and_cash_conservation(self):
        base = _base(_two_equities(), cash=1000.0)
        res = optimize_portfolio(base, [], covariance=None)
        self.assertLessEqual(res["budget"], 1.0)
        for result in res["methods"].values():
            weights = result["weights"]
            self.assertTrue(all(w >= -1e-12 for w in weights.values()))
            self.assertLessEqual(sum(weights.values()), 1.0 + 1e-9)
            self.assertAlmostEqual(sum(weights.values()) + result["cash_weight"], 1.0, places=6)

    def test_separation_fields_present(self):
        base = _base(_two_equities(), cash=1000.0)
        res = optimize_portfolio(base, [], covariance=None)
        for key in (
            "numerical_convergence",
            "mathematical_feasibility",
            "economic_eligibility",
            "implementation_feasibility",
            "recommendation_eligibility",
            "constraint_enforcement",
            "mandatory_constraints_satisfied",
            "authoritative_recommendation_eligible",
            "feasibility_status",
        ):
            self.assertIn(key, res)
        self.assertIn("solver_converged", res["convergence"])
        self.assertIn("current", res["methods"])


if __name__ == "__main__":
    unittest.main()
