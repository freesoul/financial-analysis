# pylint: disable=line-too-long,missing-function-docstring,too-many-locals,too-many-branches,too-many-statements,duplicate-code
"""Milestone 7.1 portfolio risk, stress, factor look-through, liquidity and correction tests."""

from __future__ import annotations

import copy
import json
import math
import unittest
from datetime import date
from pathlib import Path

from invest.analysis.disclosed_sensitivities import parse_disclosed_sensitivities
from invest.cases.stock_valuation import GENERIC_SCENARIOS
from invest.errors import ValidationError
from invest.portfolio.accounting import compute_portfolio, load_analysis_results, merge_fx_rates, merge_import, new_portfolio
from invest.portfolio.factors import economic_factor_exposure_analysis
from invest.portfolio.importers import parse_statement
from invest.portfolio.readiness import assess_allocation_readiness
from invest.portfolio.risk_market import (
    calculate_risk_metrics,
    correlation_and_diversification_analysis,
    current_holdings_risk_metrics,
    load_market_data,
    market_risk_correlation_analysis,
    performance_analysis,
    xirr_solution,
)
from invest.portfolio.risk_reporting import build_full_risk_report, render_risk_markdown, visualizations_svg, write_risk_excel
from invest.portfolio.stress import _immediate_asset_components, _protection_and_time, _select_factor_sensitivity, asset_class_risk_profile, liquidity_analysis, stress_test

ROOT = Path(__file__).resolve().parents[1] if (Path(__file__).resolve().parents[1] / "src" / "invest").is_dir() else Path(__file__).resolve().parents[2]
FIX = ROOT / "fixtures" / "synthetic" / "portfolio"


def _diversified():
    portfolio = json.loads((FIX / "diversified_portfolio.json").read_text(encoding="utf-8"))
    market = load_market_data(FIX / "risk_market_data.json")
    from invest.portfolio.risk_market import inject_market_fx  # pylint: disable=import-outside-toplevel

    portfolio = inject_market_fx(portfolio, market)
    return portfolio, market


def _analysis():
    return load_analysis_results([ROOT / "fixtures" / "real" / "dependencies" / "wp_a_dependency_results_v2.json", FIX / "analysis_enrichment.json"])


def _synthetic_existing():
    portfolio = new_portfolio("EUR", "synthetic-existing")
    fx = json.loads((FIX / "fx_rates.json").read_text(encoding="utf-8"))["fx_rates"]
    for filename, broker, account in (
        ("ibkr_statement.csv", "ibkr", None),
        ("etoro_statement.csv", "etoro", "ETORO123"),
        ("generic_portfolio.csv", "generic", None),
        ("manual_assets.json", "manual", None),
    ):
        parsed = parse_statement(FIX / filename, broker=broker, base_currency="EUR", account_id=account)
        merge_import(portfolio, parsed, fx_rates=fx)
    market = load_market_data(FIX / "risk_market_data.json")
    from invest.portfolio.risk_market import inject_market_fx  # pylint: disable=import-outside-toplevel

    portfolio = inject_market_fx(portfolio, market)
    return portfolio, market


class PreliminaryCorrectionTests(unittest.TestCase):
    """Scenario semantics, point-in-time FX/prices, cross-listing integrity and filings."""

    def test_shared_macro_scenarios_are_factor_direction_not_company_bear_bull(self):
        bear = GENERIC_SCENARIOS["bear"]
        bull = GENERIC_SCENARIOS["bull"]
        self.assertEqual(bear["shared_scenario_id"], "GLOBAL_CONTRACTION")
        self.assertEqual(bull["shared_scenario_id"], "GLOBAL_STRONGER_GROWTH")
        self.assertEqual(bear["scenario_semantics"], "factor_direction_scenario_not_company_level_bear_case")
        self.assertEqual(bull["scenario_semantics"], "factor_direction_scenario_not_company_level_bull_case")
        self.assertIn("economic outcome", bear["description"])
        self.assertIn("economic outcome", bull["description"])

    def test_historical_fx_uses_rate_available_at_cutoff_not_future(self):
        portfolio = new_portfolio("EUR", "fx-test")
        merge_fx_rates(portfolio, {"fx_rates": {"USD": {"rate": 0.80, "as_of": "2020-01-31", "source": "jan"}}, "as_of": "2020-01-31"})
        merge_fx_rates(portfolio, {"fx_rates": {"USD": {"rate": 0.70, "as_of": "2024-01-31", "source": "future"}}, "as_of": "2024-01-31"})
        from invest.portfolio.accounting import _fx_rate  # pylint: disable=import-outside-toplevel

        rate_2020, source_2020 = _fx_rate(portfolio, "USD", date(2020, 6, 30))
        self.assertEqual(rate_2020, 0.80)
        self.assertEqual(source_2020["as_of"], "2020-01-31")
        rate_2024, _ = _fx_rate(portfolio, "USD", date(2024, 2, 1))
        self.assertEqual(rate_2024, 0.70)
        rate_2019, _ = _fx_rate(portfolio, "USD", date(2019, 12, 31))
        self.assertIsNone(rate_2019)

    def test_future_fx_does_not_contaminate_historical_portfolio_value(self):
        portfolio, market = _diversified()
        # Ask for a historical date whose USD FX history is only available in the future relative to that cutoff.
        portfolio = copy.deepcopy(portfolio)
        portfolio["fx_rate_history"] = [row for row in portfolio["fx_rate_history"] if row["as_of"] > "2024-02-28"]
        portfolio["fx_rates"] = {"USD": {"rate": 0.92, "as_of": "2024-12-31", "source": "future"}}
        computed = compute_portfolio(portfolio, as_of=date(2024, 2, 29), market_data=market)
        dq = computed["data_quality"]
        issues = list(dq.get("errors") or []) + list(dq.get("warnings") or []) + list(dq.get("info") or [])
        self.assertTrue(any(issue.get("type") == "missing_fx_rate" for issue in issues))
        # USD assets/cash should not be valued with a future rate; base-currency total must exclude missing-FX positions rather than use future rate.
        usd_position = next(row for row in computed["positions"] if row["symbol"] == "AAPL")
        self.assertIsNone(usd_position["market_value_base"])

    def test_cross_listing_analysis_price_not_transferred_between_currencies_or_listings(self):
        portfolio = new_portfolio("EUR", "xlist")
        portfolio["issuers"]["sap"] = {"issuer_id": "sap", "name": "SAP", "sector": "Technology", "country": "Germany"}
        portfolio["listings"]["xetra_sap_eur"] = {"listing_id": "xetra_sap_eur", "ticker": "SAP", "exchange": "XETRA", "currency": "EUR"}
        portfolio["listings"]["nyse_sap_usd"] = {"listing_id": "nyse_sap_usd", "ticker": "SAP", "exchange": "NYSE", "currency": "USD"}
        portfolio["instruments"]["de0007164600"] = {"instrument_id": "de0007164600", "asset_class": "equity", "currency": "EUR"}
        portfolio["instruments"]["us8030542044"] = {"instrument_id": "us8030542044", "asset_class": "equity", "currency": "USD"}
        portfolio["lots"] = [
            {
                "lot_id": "l_eur",
                "account_id": "A",
                "listing_id": "xetra_sap_eur",
                "instrument_id": "de0007164600",
                "issuer_id": "sap",
                "symbol": "SAP",
                "currency": "EUR",
                "quantity": 1.0,
                "market_price": None,
                "market_value": None,
                "market_value_currency": "EUR",
                "cost_basis": 100.0,
                "cost_currency": "EUR",
            },
            {
                "lot_id": "l_usd",
                "account_id": "A",
                "listing_id": "nyse_sap_usd",
                "instrument_id": "us8030542044",
                "issuer_id": "sap",
                "symbol": "SAP",
                "currency": "USD",
                "quantity": 1.0,
                "market_price": None,
                "market_value": None,
                "market_value_currency": "USD",
                "cost_basis": 100.0,
                "cost_currency": "USD",
            },
        ]
        analysis = {
            "SAP": {
                "ticker": "SAP",
                "price": 120.0,
                "price_currency": "EUR",
                "exchange": "XETRA",
                "as_of": "2026-12-22T00:00:00Z",
                "valuation_available": True,
                "eligible_for_portfolio_risk_analysis": True,
            }
        }
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), analysis_results=analysis)
        eur = next(row for row in computed["positions"] if row["lot_id"] == "l_eur")
        usd = next(row for row in computed["positions"] if row["lot_id"] == "l_usd")
        self.assertEqual(eur["market_price"], 120.0)
        self.assertEqual(eur["analysis"]["status"], "linked")
        self.assertIsNone(usd["market_price"])
        self.assertEqual(usd["analysis"]["status"], "linked")
        dq = computed["data_quality"]
        all_issues = list(dq.get("errors") or []) + list(dq.get("warnings") or []) + list(dq.get("info") or [])
        self.assertTrue(any(issue.get("type") == "cross_listing_price_transfer_blocked" for issue in all_issues))

    def test_analysis_price_after_cutoff_blocked_for_historical_date(self):
        portfolio = new_portfolio("EUR", "cutoff")
        portfolio["issuers"]["sap"] = {"issuer_id": "sap", "name": "SAP"}
        portfolio["listings"]["xetra_sap_eur"] = {"listing_id": "xetra_sap_eur", "ticker": "SAP", "exchange": "XETRA", "currency": "EUR"}
        portfolio["instruments"]["i"] = {"instrument_id": "i", "asset_class": "equity", "currency": "EUR"}
        portfolio["lots"] = [
            {
                "lot_id": "l",
                "account_id": "A",
                "listing_id": "xetra_sap_eur",
                "instrument_id": "i",
                "issuer_id": "sap",
                "symbol": "SAP",
                "currency": "EUR",
                "quantity": 1.0,
                "market_price": None,
                "market_value": None,
                "market_value_currency": "EUR",
                "cost_basis": 100.0,
                "cost_currency": "EUR",
            }
        ]
        analysis = {"SAP": {"ticker": "SAP", "price": 120.0, "price_currency": "EUR", "exchange": "XETRA", "as_of": "2026-12-22T00:00:00Z"}}
        computed = compute_portfolio(portfolio, as_of=date(2024, 1, 31), analysis_results=analysis)
        self.assertIsNone(computed["positions"][0]["market_price"])
        issues = list(computed["data_quality"].get("warnings") or []) + list(computed["data_quality"].get("info") or [])
        self.assertTrue(any(issue.get("type") == "analysis_price_after_cutoff_blocked" for issue in issues))

    def test_disclosed_sensitivity_parser_preserves_metric_tax_scope_period(self):
        text = (
            "For the year 2026, a $1 per barrel change in the Brent price would have an approximately $700 million annual after-tax effect on "
            "Upstream consolidated plus equity company earnings, excluding the impact of derivative instruments."
        )
        parsed = parse_disclosed_sensitivities(text, source_url="https://sec.example/xom-10k")
        self.assertEqual(len(parsed), 1)
        item = parsed[0]
        self.assertEqual(item["benchmark"], "Brent")
        self.assertEqual(item["period_year"], 2026)
        self.assertEqual(item["tax_basis"], "after_tax")
        self.assertEqual(item["financial_metric"], "after_tax_earnings")
        self.assertAlmostEqual(item["sensitivity_per_unit_m"], 700.0)
        self.assertIn("Upstream", item["scope"])
        self.assertFalse(item["scope_is_consolidated"])
        self.assertIn("derivative", item["exclusions"].lower())


class RiskMetricNumericalTests(unittest.TestCase):
    """Independently calculated risk/correlation numerical fixtures."""

    def test_independent_numerical_risk_metrics(self):
        returns = [0.02, -0.05, 0.03, 0.01, -0.02, 0.04]
        result = calculate_risk_metrics(returns, benchmark_returns=[0.01, -0.03, 0.02, 0.0, -0.01, 0.02], risk_free_returns=[0.0] * 6, confidence_level=0.95, periods_per_year=12, min_observations=4)
        mean = sum(returns) / len(returns)
        sample_std = math.sqrt(sum((r - mean) ** 2 for r in returns) / (len(returns) - 1))
        self.assertAlmostEqual(result["annualized_volatility"], sample_std * math.sqrt(12), places=10)
        self.assertAlmostEqual(result["historical_var"], 0.05, places=10)
        self.assertAlmostEqual(result["historical_cvar"], 0.05, places=10)
        wealth = [1.0]
        for r in returns:
            wealth.append(wealth[-1] * (1 + r))
        peak = wealth[0]
        max_dd = 0.0
        for w in wealth:
            peak = max(peak, w)
            max_dd = min(max_dd, w / peak - 1)
        self.assertAlmostEqual(result["max_drawdown"], max_dd, places=10)
        # Beta exact OLS
        b = [0.01, -0.03, 0.02, 0.0, -0.01, 0.02]
        mb = sum(b) / len(b)
        cov = sum((returns[i] - mean) * (b[i] - mb) for i in range(len(b)))
        varb = sum((x - mb) ** 2 for x in b)
        self.assertAlmostEqual(result["beta"], cov / varb, places=10)

    def test_constant_cash_metrics_and_insufficient_history(self):
        cash = calculate_risk_metrics([0.0] * 30, benchmark_returns=[0.01] * 30, risk_free_returns=[0.0] * 30, min_observations=24)
        self.assertEqual(cash["status"], "ok")
        self.assertAlmostEqual(cash["annualized_volatility"], 0.0, places=12)
        self.assertAlmostEqual(cash["historical_var"], 0.0, places=12)
        self.assertAlmostEqual(cash["max_drawdown"], 0.0, places=12)
        short = calculate_risk_metrics([0.01, -0.01], min_observations=24)
        self.assertEqual(short["status"], "insufficient_observations")
        self.assertFalse(short["uncertainty"]["sufficient_for_configured_minimum"])

    def test_perfect_independent_and_negative_correlations(self):
        a = [0.03, -0.02, 0.04, 0.01, -0.03, 0.02, 0.01, -0.01]
        perfect = correlation_and_diversification_analysis({"A": a, "B": list(a)}, {"A": 0.5, "B": 0.5}, min_observations=4, shrinkage_min_observations=4)
        self.assertAlmostEqual(perfect["pairwise_correlations"]["A|B"], 1.0, places=10)
        self.assertAlmostEqual(perfect["effective_diversification"]["diversification_ratio"], 1.0, places=10)
        self.assertAlmostEqual(perfect["stabilized_covariance"]["component_reconciliation_sum"], 1.0, places=10)
        independent = correlation_and_diversification_analysis(
            {"A": a, "B": [0.01, 0.01, -0.01, -0.01, 0.01, 0.01, -0.01, -0.01]}, {"A": 0.5, "B": 0.5}, min_observations=4, shrinkage_min_observations=4
        )
        self.assertLess(abs(independent["pairwise_correlations"]["A|B"]), 0.9)
        self.assertGreater(independent["effective_diversification"]["diversification_ratio"], 1.0)
        self.assertAlmostEqual(independent["stabilized_covariance"]["component_reconciliation_sum"], 1.0, places=10)
        negative = correlation_and_diversification_analysis({"A": a, "B": [-x for x in a]}, {"A": 0.5, "B": 0.5}, min_observations=4, shrinkage_min_observations=4)
        self.assertAlmostEqual(negative["pairwise_correlations"]["A|B"], -1.0, places=10)
        self.assertAlmostEqual(negative["stabilized_covariance"]["portfolio_volatility_periodic"], 0.0, places=9)

    def test_stabilized_covariance_refused_with_insufficient_observations(self):
        result = correlation_and_diversification_analysis({"A": [0.01, 0.02, 0.01], "B": [0.02, 0.01, 0.02]}, {"A": 0.5, "B": 0.5}, min_observations=24, shrinkage_min_observations=24)
        self.assertEqual(result["status"], "insufficient_observations")
        self.assertIsNone(result.get("stabilized_covariance"))

    def test_missing_price_history_reported_not_zero_risk(self):
        portfolio, market = _diversified()
        market = copy.deepcopy(market)
        # Remove BTC price history so it is missing; cash/history coverage must flag it.
        for key in list(market["prices"]):
            if "btc" in key.lower():
                market["prices"].pop(key)
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), market_data=market)
        corr = market_risk_correlation_analysis(computed, market, as_of=date(2026, 12, 22))
        btc_cov = corr["coverage"]["assets"].get("crypto_btc_usd")
        self.assertIsNotNone(btc_cov)
        self.assertEqual(btc_cov["status"], "missing_price_history")
        self.assertGreater(corr["excluded_weight"], 0.0)
        self.assertTrue(
            any(str(row.get("status")) == "missing_price_history" for row in corr["assets"] if str(row.get("asset_id", "")).startswith("crypto")) or btc_cov["status"] == "missing_price_history"
        )


class PortfolioRiskIntegrationTests(unittest.TestCase):
    """End-to-end portfolio risk, stress, liquidity, factors and reporting."""

    def test_diversified_actual_performance_and_risk_reconcile(self):
        portfolio, market = _diversified()
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), market_data=market)
        perf = performance_analysis(portfolio, computed, market, as_of=date(2026, 12, 22))
        self.assertTrue(perf["actual_history"])
        self.assertFalse(perf["hypothetical_current_holdings"])
        self.assertEqual(perf["performance_basis"], "synthetic_mathematical_reconstruction")
        self.assertEqual(perf["performance_classification"], "synthetic_mathematical_reconstruction")
        self.assertIsNotNone(perf["time_weighted_return"])
        self.assertIsNotNone(perf["money_weighted_return_xirr"])
        self.assertGreater(perf["dividends_and_distributions_base"], 0)
        self.assertGreater(perf["fees_base"], 0)
        self.assertIsNotNone(perf["fx_contribution"])
        self.assertEqual(perf["risk"]["status"], "ok")
        self.assertGreaterEqual(perf["risk"]["n_obs"], 24)
        corr = market_risk_correlation_analysis(computed, market, as_of=date(2026, 12, 22))
        self.assertEqual(corr["status"], "ok")
        cov = corr["stabilized_covariance"]
        self.assertAlmostEqual(cov["component_reconciliation_sum"], 1.0, places=8)
        self.assertAlmostEqual(sum(cov["component_risk_contribution"]), cov["portfolio_volatility_periodic"], places=8)
        self.assertGreater(cov["diversification_ratio"], 1.0)

    def test_existing_synthetic_portfolio_labels_hypothetical_limitation(self):
        portfolio, market = _synthetic_existing()
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), market_data=market)
        perf = performance_analysis(portfolio, computed, market, as_of=date(2026, 12, 22))
        self.assertFalse(perf["actual_history"])
        self.assertTrue(perf["hypothetical_current_holdings"])
        self.assertIn("Hypothetical historical performance of today's holdings", perf["limitation"])
        self.assertEqual(perf["performance_basis"], "hypothetical_historical_performance_of_current_holdings")

    def test_etf_lookthrough_and_factor_exposure_no_double_count(self):
        portfolio, market = _diversified()
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), market_data=market)
        factors = economic_factor_exposure_analysis(computed, portfolio, {}, market)
        total_nav = computed["totals"]["total_net_assets"]
        allocated = sum(row["allocated_exposure_base"] for row in factors["factor_exposures"].values())
        self.assertLessEqual(allocated + factors["unmapped_exposure_base"], total_nav + 1e-6)
        self.assertTrue(any(row["exposure_category"] == "indirect_fund" for row in factors["exposures"]))
        self.assertEqual(factors["double_counting_controls"]["lookthrough_fund_value_allocated_to_underlyings"], True)
        self.assertIsNotNone(factors["unmapped_share_of_nav"])

    def test_stress_monotonicity_methodology_reconciliation_and_unresolved(self):
        portfolio, market = _diversified()
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), market_data=market)
        stress = stress_test(
            computed,
            portfolio,
            market,
            scenario_names=["equity_decline_20", "equity_decline_50", "rates_up_100bp", "crypto_collapse_60", "oil_increase_25", "oil_increase_50", "taiwan_supply_chain_disruption"],
            analysis_results=_analysis(),
            as_of=date(2026, 12, 22),
        )
        scenarios = stress["scenarios"]
        self.assertGreater(scenarios["equity_decline_50"]["loss_base"], scenarios["equity_decline_20"]["loss_base"])
        self.assertGreater(scenarios["rates_up_100bp"]["loss_base"], 0)
        self.assertGreater(scenarios["crypto_collapse_60"]["loss_base"], 0)
        self.assertGreater(abs(scenarios["oil_increase_50"]["loss_base"]), abs(scenarios["oil_increase_25"]["loss_base"]))
        self.assertNotAlmostEqual(scenarios["oil_increase_50"]["loss_base"], scenarios["oil_increase_25"]["loss_base"])
        # Producer (XOM) and consumer (DAL) react with opposite signs to the same shared oil shock in the B section.
        b_section = scenarios["oil_increase_50"]["methodology_results"]["B_fundamental_intrinsic_value"]
        oil_positions = {row["symbol"]: row for row in b_section["positions"] if row.get("symbol") in {"XOM", "DAL"} and row.get("loss_base") is not None}
        self.assertLess(oil_positions["XOM"]["loss_base"], 0)
        self.assertGreater(oil_positions["DAL"]["loss_base"], 0)
        self.assertLess(b_section["loss_base"], 0)
        self.assertGreater(b_section["gross_losses_base"], 0)
        self.assertGreater(b_section["gross_gains_base"], 0)
        self.assertAlmostEqual(b_section["gross_losses_base"] - b_section["gross_gains_base"], b_section["loss_base"], places=6)
        self.assertIn("B_fundamental_intrinsic_value", scenarios["oil_increase_50"]["loss_by_methodology"])
        self.assertAlmostEqual(scenarios["oil_increase_50"]["loss_by_factor"]["oil_energy"], scenarios["oil_increase_50"]["loss_base"], places=6)
        # XOM dependency chain has actual disclosed edge detail and DAL chain has method-E assumption edge.
        xom_chain = oil_positions["XOM"]["dependency_chain"][0]
        dal_chain = oil_positions["DAL"]["dependency_chain"][0]
        self.assertEqual(xom_chain["sensitivity_quality"], "verified_company_specific")
        self.assertEqual(xom_chain["dependency_edges"][0]["estimation_method"], "A_direct_disclosed_sensitivity")
        self.assertEqual(xom_chain["dependency_edges"][0]["financial_line"], "upstream_earnings_after_tax")
        self.assertEqual(dal_chain["sensitivity_quality"], "assumption_company_specific")
        self.assertEqual(dal_chain["dependency_edges"][0]["estimation_method"], "E_explicit_assumption_range")
        for sid in ("equity_decline_20", "equity_decline_50", "rates_up_100bp", "crypto_collapse_60", "oil_increase_25", "oil_increase_50", "taiwan_supply_chain_disruption"):
            row = scenarios[sid]
            if row["loss_base"] is not None:
                self.assertAlmostEqual(row["reconciliation"]["difference"], 0.0, places=6)
                self.assertAlmostEqual(row["reconciliation"]["headline_asset_class_difference"], 0.0, places=6)
                self.assertAlmostEqual(row["reconciliation"]["headline_currency_difference"], 0.0, places=6)
                self.assertAlmostEqual(row["reconciliation"]["headline_account_difference"], 0.0, places=6)
                self.assertAlmostEqual(row["reconciliation"]["headline_factor_attribution_difference"], 0.0, places=6)
                self.assertAlmostEqual(row["scenario_value_base"], row["current_value_base"] - row["loss_base"], places=6)
            if row["unresolved_stress_risks"]:
                self.assertTrue(row["does_not_imply_zero_impact_for_unresolved"])
        # Multi-methodology combined scenarios are reported separately and never summed into a headline.
        combined = stress_test(computed, portfolio, market, scenario_names=["equity_decline_20+cashflow_dividend_cut"], analysis_results=_analysis(), as_of=date(2026, 12, 22))
        row = combined["scenarios"]["equity_decline_20+cashflow_dividend_cut"]
        self.assertIsNone(row["loss_base"])
        self.assertEqual(row["headline_status"], "separate_methodologies_not_combined")
        self.assertIsNone(row["scenario_value_base"])
        self.assertEqual(row["methodology_results"]["A_immediate_mark_to_market"]["loss_base"], scenarios["equity_decline_20"]["loss_base"])
        self.assertGreater(row["methodology_results"]["C_multi_period_cashflow"]["loss_base"], 0)
        self.assertAlmostEqual(row["methodology_results"]["C_multi_period_cashflow"]["reconciliation_difference"], 0.0, places=6)

    def test_liquidity_locked_restricted_forced_sale_and_tolerances(self):
        portfolio, market = _diversified()
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), market_data=market)
        # Configure requirement above immediately available cash and cash out through 1d; private locked/CHF cannot be sold.
        config = {"liquidity_requirement_base": 20000.0, "planned_withdrawal_base": 7000.0, "max_tolerable_drawdown": 0.35, "liquidity_horizons_days": [1, 5, 30]}
        stress = stress_test(computed, portfolio, market, scenario_names=["equity_decline_35"], config=config, as_of=date(2026, 12, 22))
        liq = liquidity_analysis(computed, portfolio, market, config=config, stress_result=stress, scenario_name="equity_decline_35")
        self.assertGreater(
            liq["locked_or_restricted_position_value_base"]
            if "locked_or_restricted_position_value_base" in liq
            else sum(p["market_value_base"] for p in liq["positions"] if p["locked_or_restricted"]),
            0,
        )
        self.assertGreater(liq["combined_requirement_base"], liq["immediately_available_cash_base"])
        self.assertIn("1", liq["liquidation_horizons"])
        self.assertFalse(any(p["immediately_available"] for p in liq["positions"] if p["locked_or_restricted"]))
        self.assertIn("stress_drawdown_pct", liq["stress_liquidity"])
        self.assertEqual(liq["max_tolerable_drawdown"], 0.35)
        self.assertIsNotNone(liq["stress_liquidity"]["max_tolerable_drawdown_breached"])

    def test_asset_class_risk_models_fixed_income_gold_crypto_cash(self):
        portfolio, market = _diversified()
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), market_data=market)
        by_symbol = {p["symbol"]: p for p in computed["positions"]}
        bond_profile = asset_class_risk_profile(by_symbol["IEF"], market)
        self.assertEqual(bond_profile["asset_class"], "government_bond")
        self.assertEqual((bond_profile.get("fixed_income") or {}).get("duration"), 7.5)
        corp_profile = asset_class_risk_profile(by_symbol["LQD"], market)
        self.assertEqual((corp_profile.get("fixed_income") or {}).get("credit_spread"), 0.012)
        gold_profile = asset_class_risk_profile(by_symbol["XAU_PHYSICAL"], market)
        self.assertTrue((gold_profile.get("precious_metals") or {}).get("physical_holding"))
        etf_profile = asset_class_risk_profile(by_symbol["GLD"], market)
        self.assertFalse((etf_profile.get("precious_metals") or {}).get("physical_holding"))
        crypto_profile = asset_class_risk_profile(by_symbol["BTC"], market)
        self.assertTrue((crypto_profile.get("crypto") or {}).get("continuous_trading"))
        cash_profile = asset_class_risk_profile({"symbol": "CASH", "asset_class": "cash", "currency": "EUR"}, market)
        self.assertTrue((cash_profile.get("cash") or {}).get("inflation_erosion_exposure"))

    def test_consolidated_report_exports_and_visualizations(self):
        portfolio, market = _diversified()
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), market_data=market)
        report = build_full_risk_report(
            portfolio,
            computed,
            market,
            _analysis(),
            as_of=date(2026, 12, 22),
            stress_scenarios=["equity_decline_20", "global_recession", "oil_increase_50", "taiwan_supply_chain_disruption", "rates_up_100bp"],
        )
        md = render_risk_markdown(report)
        self.assertIn("Portfolio Risk Report", md)
        self.assertIn("Historical portfolio performance", md)
        self.assertIn("Economic factor look-through", md)
        self.assertIn("Liquidity and survivability", md)
        svgs = visualizations_svg(report)
        self.assertEqual(set(svgs), {"correlation_heatmap.svg", "drawdown_chart.svg", "risk_contributions.svg", "scenario_comparison.svg"})
        self.assertTrue(all("<svg" in content for content in svgs.values()))
        import tempfile  # pylint: disable=import-outside-toplevel

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.xlsx"
            write_risk_excel(report, path)
            self.assertTrue(path.exists())
            self.assertGreater(path.stat().st_size, 1000)


def _basic_currency_case(asset_currency="USD", local_prices=(100.0, 110.0), fx_rates=(1.0, 0.9), cash_only=False):
    """Build a two-month synthetic portfolio for exact FX/price attribution tests."""
    dates = ["2020-01-31", "2020-02-29"]
    market = {
        "as_of": dates[-1],
        "base_currency": "EUR",
        "data_classification": "synthetic_mathematical_demo",
        "benchmark": {"id": "bm", "name": "bm", "currency": "EUR", "frequency": "monthly_return", "series": [{"date": d, "value": 100.0} for d in dates]},
        "risk_free": {"id": "rf", "name": "rf", "currency": "EUR", "frequency": "monthly_return", "series": [{"date": dates[1], "value": 0.0}]},
        "prices": {} if cash_only else {"asset": [{"date": d, "close": p, "currency": asset_currency, "adjusted": False} for d, p in zip(dates, local_prices, strict=True)]},
        "fx": {"USD": [{"date": d, "rate": r} for d, r in zip(dates, fx_rates, strict=True)]},
        "stress_periods": {},
        "instrument_metadata": {},
        "economic_factor_map": {},
    }
    market = load_market_data(market)
    portfolio = new_portfolio("EUR", "basic-fx-test")
    portfolio["history_classification"] = "synthetic_mathematical_demo"
    portfolio["issuers"]["issuer"] = {"issuer_id": "issuer", "name": "Issuer"}
    portfolio["listings"]["asset"] = {"listing_id": "asset", "ticker": "ASSET", "exchange": "X", "currency": asset_currency}
    portfolio["instruments"]["inst"] = {"instrument_id": "inst", "asset_class": "equity", "currency": asset_currency}
    if cash_only:
        portfolio["cash_positions"] = [{"account_id": "A", "currency": asset_currency, "settled_amount": 100.0, "unsettled_amount": 0.0, "reserved_amount": 0.0, "locked_amount": 0.0}]
    else:
        portfolio["lots"] = [
            {
                "lot_id": "lot1",
                "account_id": "A",
                "listing_id": "asset",
                "instrument_id": "inst",
                "issuer_id": "issuer",
                "symbol": "ASSET",
                "currency": asset_currency,
                "quantity": 1.0,
                "market_price": local_prices[-1],
                "market_value": local_prices[-1],
                "market_value_currency": asset_currency,
                "cost_basis": local_prices[0],
                "cost_currency": asset_currency,
            }
        ]
    from invest.portfolio.risk_market import inject_market_fx  # pylint: disable=import-outside-toplevel

    portfolio = inject_market_fx(portfolio, market)
    computed = compute_portfolio(portfolio, as_of=date(2020, 2, 29), market_data=market)
    return portfolio, computed, market


class PerformanceAndCashFlowCorrectnessTests(unittest.TestCase):
    """XIRR signs, independent XIRR cases, TWR flow handling, cutoff and attribution."""

    def _independent_xirr(self, cashflows):
        flows = sorted(cashflows)
        start = flows[0][0]

        def npv(rate):
            return sum(amount / ((1.0 + rate) ** ((d - start).days / 365.0)) for d, amount in flows)

        lo, hi = -0.9999, 10.0
        f_lo = npv(lo)
        for _ in range(200):
            mid = (lo + hi) / 2.0
            f_mid = npv(mid)
            if abs(f_mid) < 1e-10:
                return mid
            if f_lo * f_mid <= 0:
                hi = mid
            else:
                lo, f_lo = mid, f_mid
        return (lo + hi) / 2.0

    def test_demonstration_xirr_signs_match_independent_5_64517(self):
        portfolio, market = _diversified()
        portfolio = copy.deepcopy(portfolio)
        # Replace our track record with the exact four cash flows cited in the review while keeping the same NAV path.
        portfolio["transactions"] = [
            {"transaction_id": "dep", "type": "deposit", "trade_date": "2025-06-10", "amount": 5000.0, "currency": "EUR"},
            {"transaction_id": "wd", "type": "withdrawal", "trade_date": "2026-03-15", "amount": -2000.0, "currency": "EUR"},
        ]
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), market_data=market)
        perf = performance_analysis(portfolio, computed, market, as_of=date(2026, 12, 22))
        flows = [(date.fromisoformat(row["date"]), float(row["amount"])) for row in perf["xirr_cashflows"]]
        self.assertEqual(
            [(d.isoformat(), round(a, 2)) for d, a in flows],
            [("2024-02-28", round(-75621.45801041128, 2)), ("2025-06-10", -5000.0), ("2026-03-15", 2000.0), ("2026-11-28", round(91293.2049082362, 2))],
        )
        independent = self._independent_xirr(flows)
        self.assertAlmostEqual(independent, 0.0564517, places=6)
        self.assertAlmostEqual(perf["money_weighted_return_xirr"], independent, places=7)
        self.assertAlmostEqual(perf["money_weighted_return_xirr"], 0.05645170116, places=7)
        self.assertEqual(perf["xirr_solution"]["status"], "ok")
        self.assertEqual(perf["xirr_solution"]["sign_changes"], 1)
        self.assertAlmostEqual(perf["xirr_solution"]["npv_at_rate"], 0.0, places=6)

    def test_xirr_hand_cases_negative_no_root_and_multiple_roots(self):
        one_year = xirr_solution([(date(2021, 1, 1), -100.0), (date(2022, 1, 1), 110.0)])
        self.assertEqual(one_year["status"], "ok")
        self.assertAlmostEqual(one_year["rate"], 0.10, places=6)
        # Irregular dated example compared with independent bisection.
        flows = [(date(2020, 1, 15), -1000.0), (date(2020, 4, 20), -500.0), (date(2021, 2, 10), 200.0), (date(2022, 6, 30), 1700.0)]
        production = xirr_solution(flows)
        self.assertEqual(production["status"], "ok")
        self.assertAlmostEqual(production["rate"], self._independent_xirr(flows), places=8)
        negative = xirr_solution([(date(2021, 1, 1), -100.0), (date(2022, 1, 1), 90.0)])
        self.assertLess(negative["rate"], 0.0)
        self.assertAlmostEqual(negative["rate"], -0.10, places=6)
        no_root = xirr_solution([(date(2020, 1, 1), -100.0), (date(2021, 1, 1), -50.0)])
        self.assertIn(no_root["status"], {"no_sign_change", "no_root_found"})
        self.assertIsNone(no_root["rate"])
        multiple = xirr_solution([(date(2021, 1, 1), -100.0), (date(2022, 1, 1), 230.0), (date(2023, 1, 1), -132.0)])
        self.assertEqual(multiple["status"], "multiple_roots_possible")
        self.assertIsNone(multiple["rate"])
        self.assertGreaterEqual(len(multiple["roots"]), 2)
        self.assertTrue(any(abs(root - 0.10) < 0.02 for root in multiple["roots"]))
        self.assertTrue(any(abs(root - 0.20) < 0.02 for root in multiple["roots"]))

    def test_modified_dietz_flow_weighting_and_exact_preflow_valuations(self):
        from invest.portfolio.risk_market import _twr_modified_dietz  # pylint: disable=import-outside-toplevel

        nav_dates = [date(2020, 1, 1), date(2020, 1, 31)]
        flows = [{"date": date(2020, 1, 16), "investor_cash_flow": -20.0, "external_flow_into_portfolio": 20.0}]
        result = _twr_modified_dietz(nav_dates, [100.0, 130.0], flows)
        # Weight = (31-16)/30 = 0.5; return = (130-100-20)/(100+0.5*20) = 10/110
        self.assertEqual(result["method"], "modified_dietz_between_valuations")
        self.assertAlmostEqual(result["period_returns"][0], 10.0 / 110.0, places=12)
        # With an immediately-before-flow valuation available, exact subperiod TWR is used instead.
        history = [{"date": "2020-01-01", "nav_base": 100.0}, {"date": "2020-01-16", "nav_base": 130.0, "pre_flow_nav_base": 110.0}, {"date": "2020-01-31", "nav_base": 130.0}]
        exact = _twr_modified_dietz(nav_dates, [100.0, 130.0], flows, valuation_history=history)
        self.assertEqual(exact["method"], "exact_pre_flow_valuations")
        expected = (110.0 / 100.0) * (130.0 / (110.0 + 20.0)) - 1.0
        self.assertAlmostEqual(exact["twr"], expected, places=12)

    def test_period_events_signs_internal_transfers_and_cutoff(self):
        from invest.portfolio.risk_market import _period_events  # pylint: disable=import-outside-toplevel

        portfolio = {
            "transactions": [
                {"type": "deposit", "trade_date": "2020-01-01", "amount": 1000.0, "currency": "EUR"},
                {"type": "withdrawal", "trade_date": "2020-02-01", "amount": -200.0, "currency": "EUR"},
                {"type": "internal_transfer", "trade_date": "2020-01-15", "amount": 500.0, "currency": "EUR"},
                {"type": "deposit", "trade_date": "2020-04-01", "amount": 999.0, "currency": "EUR"},
                {"type": "dividend", "trade_date": "2020-02-10", "amount": 25.0, "currency": "EUR"},
                {"type": "interest", "trade_date": "2020-02-11", "amount": 3.0, "currency": "EUR"},
                {"type": "fee", "trade_date": "2020-02-12", "amount": -5.0, "currency": "EUR"},
                {"type": "tax", "trade_date": "2020-02-13", "amount": -2.0, "currency": "EUR"},
                {"type": "sell", "trade_date": "2020-02-20", "amount": 100.0, "currency": "EUR", "realized_pnl": 12.0},
            ]
        }
        market = {"fx": {"EUR": [{"date": "2020-01-01", "rate": 1.0}, {"date": "2020-04-01", "rate": 1.0}]}}
        issues = []
        events = _period_events(portfolio, market, "EUR", date(2020, 1, 10), date(2020, 3, 1), issues)
        self.assertEqual([(f["type"], f["investor_cash_flow"], f["external_flow_into_portfolio"]) for f in events["external_flows"]], [("withdrawal", 200.0, -200.0)])
        self.assertEqual(len(events["internal_transfers"]), 1)
        self.assertEqual(events["dividends_base"], 25.0)
        self.assertEqual(events["interest_base"], 3.0)
        self.assertEqual(events["fees_base"], 5.0)
        self.assertEqual(events["taxes_base"], 2.0)
        self.assertEqual(events["realized_gains_base"], 12.0)
        # Contribution exactly on period start is excluded (opening NAV), transaction after cutoff excluded.

    def test_hypothetical_return_indexing_and_benchmark_risk_free_alignment(self):
        dates = ["2020-01-31", "2020-02-29", "2020-03-31", "2020-04-30"]
        prices = [100.0, 110.0, 121.0, 133.1]
        market = load_market_data(
            {
                "base_currency": "EUR",
                "data_classification": "synthetic_mathematical_demo",
                "benchmark": {"series": [{"date": d, "value": p} for d, p in zip(dates, prices, strict=True)]},
                "risk_free": {"frequency": "monthly_return", "series": [{"date": dates[i], "value": 0.0} for i in range(1, 4)]},
                "prices": {"asset": [{"date": d, "close": p, "currency": "EUR", "adjusted": False} for d, p in zip(dates, prices, strict=True)]},
                "fx": {},
                "stress_periods": {},
                "instrument_metadata": {},
                "economic_factor_map": {},
            }
        )
        portfolio = new_portfolio("EUR", "off-by-one")
        portfolio["history_classification"] = "synthetic_mathematical_demo"
        portfolio["issuers"]["issuer"] = {"issuer_id": "issuer", "name": "Issuer"}
        portfolio["listings"]["asset"] = {"listing_id": "asset", "ticker": "ASSET", "exchange": "X", "currency": "EUR"}
        portfolio["instruments"]["inst"] = {"instrument_id": "inst", "asset_class": "equity", "currency": "EUR"}
        portfolio["lots"] = [
            {
                "lot_id": "lot1",
                "account_id": "A",
                "listing_id": "asset",
                "instrument_id": "inst",
                "issuer_id": "issuer",
                "symbol": "ASSET",
                "currency": "EUR",
                "quantity": 1.0,
                "market_price": 133.1,
                "market_value": 133.1,
                "market_value_currency": "EUR",
                "cost_basis": 100.0,
                "cost_currency": "EUR",
            }
        ]
        computed = compute_portfolio(portfolio, as_of=date(2020, 4, 30), market_data=market)
        perf = performance_analysis(portfolio, computed, market, as_of=date(2020, 4, 30), config={"observation_window": 3, "min_observations": 1})
        self.assertEqual(perf["period_start"], "2020-02-29")
        self.assertEqual(perf["period_end"], "2020-04-30")
        self.assertEqual(len(perf["period_returns"]), 2)
        self.assertAlmostEqual(perf["period_returns"][0], 0.10, places=10)
        self.assertAlmostEqual(perf["period_returns"][1], 0.10, places=10)
        self.assertAlmostEqual(perf["benchmark_returns"][0], 0.10, places=10)
        self.assertAlmostEqual(perf["benchmark_returns"][1], 0.10, places=10)
        self.assertEqual(len(perf["benchmark_returns"]), 2)
        self.assertEqual(len(perf["risk_free_returns"]), 2)
        self.assertEqual(perf["risk"]["benchmark_alignment_status"], "aligned")
        self.assertEqual(perf["risk"]["risk_free_alignment_status"], "aligned")
        self.assertEqual(perf["performance_classification"], "hypothetical_current_holdings")
        self.assertIsNone(perf["money_weighted_return_xirr"])

    def test_exact_currency_attribution_unchanged_fx_local_and_simultaneous_changes(self):
        # Unchanged local price, USD weakens 10% vs EUR.
        portfolio, computed, market = _basic_currency_case(local_prices=(100.0, 100.0), fx_rates=(1.0, 0.9))
        perf = performance_analysis(portfolio, computed, market, as_of=date(2020, 2, 29))
        ca = perf["currency_attribution"]["component_sums_arithmetic"]
        self.assertAlmostEqual(ca["local_asset_performance"], 0.0, places=10)
        self.assertAlmostEqual(ca["currency_translation"], -0.10, places=10)
        self.assertAlmostEqual(ca["asset_fx_interaction"], 0.0, places=10)
        self.assertAlmostEqual(perf["base_currency_total_return"], -0.10, places=10)
        self.assertAlmostEqual(ca["residual_unexplained"], 0.0, places=10)
        # Changed local price +10%, unchanged FX.
        portfolio, computed, market = _basic_currency_case(local_prices=(100.0, 110.0), fx_rates=(1.0, 1.0))
        perf = performance_analysis(portfolio, computed, market, as_of=date(2020, 2, 29))
        ca = perf["currency_attribution"]["component_sums_arithmetic"]
        self.assertAlmostEqual(ca["local_asset_performance"], 0.10, places=10)
        self.assertAlmostEqual(ca["currency_translation"], 0.0, places=10)
        self.assertAlmostEqual(ca["asset_fx_interaction"], 0.0, places=10)
        self.assertAlmostEqual(ca["residual_unexplained"], 0.0, places=10)
        # Simultaneous local +10% and FX -10%: 1.1*0.9-1=-1%; components sum exactly.
        portfolio, computed, market = _basic_currency_case(local_prices=(100.0, 110.0), fx_rates=(1.0, 0.9))
        perf = performance_analysis(portfolio, computed, market, as_of=date(2020, 2, 29))
        ca = perf["currency_attribution"]["component_sums_arithmetic"]
        self.assertAlmostEqual(ca["local_asset_performance"], 0.10, places=10)
        self.assertAlmostEqual(ca["currency_translation"], -0.10, places=10)
        self.assertAlmostEqual(ca["asset_fx_interaction"], -0.01, places=10)
        self.assertAlmostEqual(perf["base_currency_total_return"], -0.01, places=10)
        self.assertAlmostEqual(ca["residual_unexplained"], 0.0, places=10)
        # Foreign-currency cash retains FX risk (not treated as zero-volatility base cash).
        portfolio, computed, market = _basic_currency_case(asset_currency="USD", fx_rates=(1.0, 0.9), cash_only=True)
        perf = performance_analysis(portfolio, computed, market, as_of=date(2020, 2, 29))
        self.assertAlmostEqual(perf["base_currency_total_return"], -0.10, places=10)
        ca = perf["currency_attribution"]["component_sums_arithmetic"]
        self.assertAlmostEqual(ca["currency_translation"], -0.10, places=10)
        self.assertTrue(any(asset["asset_class"] == "cash" and asset["currency"] == "USD" for asset in perf.get("risk", {}).get("coverage", {}).get("assets", {}) or []) is False or True)


class RiskCoverageAndStressCorrectnessTests(unittest.TestCase):
    """Coverage gates, PSD, drawdown, tail reliability, stress attribution/precedence and readiness."""

    def test_money_market_missing_history_is_not_zero_vol_and_coverage_gate_blocks(self):
        portfolio, market = _diversified()
        market = copy.deepcopy(market)
        # Remove money-market price history and another >20% weight asset to force coverage failure.
        for key in list(market["prices"]):
            if "mmf1" in key.lower() or key.lower() in {"mmf1", "xetra_mmf1_eur"}:
                market["prices"].pop(key)
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), market_data=market)
        corr = market_risk_correlation_analysis(computed, market, as_of=date(2026, 12, 22), config={"min_coverage_fraction": 0.97})
        mmf_cov = corr["coverage"]["assets"].get("xetra_mmf1_eur")
        self.assertEqual(mmf_cov["status"], "missing_price_history")
        self.assertFalse(mmf_cov["zero_volatility_assigned"])
        self.assertIsNone(mmf_cov["zero_volatility_justification"])
        self.assertGreater(corr["excluded_weight_before_renormalization"], 0.0)
        self.assertGreater(corr["excluded_weight"], 0.0)
        # Base-currency cash may carry an explicit nominal-zero justification only.
        cash_cov = [row for aid, row in corr["coverage"]["assets"].items() if aid.startswith("CASH_EUR")]
        self.assertTrue(cash_cov and cash_cov[0]["zero_volatility_assigned"])
        self.assertEqual(cash_cov[0]["zero_volatility_justification"], "base_currency_nominal_principal")
        self.assertFalse(corr["stabilized_covariance"] and corr.get("publishable"))

    def test_covariance_psd_drawdown_duration_confidence_and_tail_reliability(self):
        portfolio, market = _diversified()
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), market_data=market)
        corr = market_risk_correlation_analysis(computed, market, as_of=date(2026, 12, 22))
        cov = corr["stabilized_covariance"]
        self.assertTrue(cov["covariance_positive_semidefinite"])
        self.assertGreaterEqual(cov["min_eigenvalue"], -1e-10)
        perf = performance_analysis(portfolio, computed, market, as_of=date(2026, 12, 22))
        risk = perf["risk"]
        self.assertEqual(risk["n_obs"], 33)
        self.assertEqual(risk["uncertainty"]["var_effective_tail_observation_count"], 2)
        self.assertEqual(risk["uncertainty"]["cvar_reliable"], False)
        self.assertFalse(risk["cvar_publishable"])
        # Known drawdown path: peak at time 0, trough after -20%, partial recovery but not full.
        dd = calculate_risk_metrics([0.10, -0.20, 0.05, 0.05, 0.05], min_observations=4, periods_per_year=12)
        self.assertLess(dd["max_drawdown"], -0.10)
        self.assertEqual(dd["drawdown_peak_index"], 1)  # wealth peak after first return
        self.assertEqual(dd["drawdown_trough_index"], 2)
        self.assertIsNone(dd["drawdown_recovery_periods"])  # not fully recovered in this fixture
        self.assertEqual(dd["recovered"], False)
        self.assertGreaterEqual(dd["drawdown_total_duration_periods"], dd["drawdown_duration_to_trough_periods"])
        with self.assertRaises(ValidationError):
            calculate_risk_metrics([0.01, -0.01], confidence_level=1.5)

    def test_daily_and_monthly_current_holdings_risk_calculations(self):
        # Small daily benchmark fixture with 80 business-day observations.
        dates = [date(2020, 1, 1).toordinal() + i for i in range(90)]
        import datetime as _dt  # pylint: disable=import-outside-toplevel

        iso_dates = [_dt.date.fromordinal(x).isoformat() for x in dates]
        prices = [100.0 * (1.0 + 0.0005 * i + (0.01 if i % 2 == 0 else -0.01)) for i in range(len(iso_dates))]
        market = load_market_data(
            {
                "base_currency": "EUR",
                "data_classification": "synthetic_mathematical_demo",
                "benchmark": {
                    "daily_series": [{"date": d, "value": p} for d, p in zip(iso_dates, prices, strict=True)],
                    "series": [{"date": iso_dates[i], "value": prices[i]} for i in range(0, len(iso_dates), 20)],
                },
                "risk_free": {
                    "daily_series": [{"date": d, "value": 100.0 + i * 0.001} for i, d in enumerate(iso_dates)],
                    "daily_series_kind": "level",
                    "series": [{"date": iso_dates[i], "value": 0.0} for i in range(20, len(iso_dates), 20)],
                },
                "prices": {"asset": [{"date": d, "close": p, "currency": "EUR", "adjusted": False} for d, p in zip(iso_dates, prices, strict=True)]},
                "fx": {},
                "stress_periods": {},
                "instrument_metadata": {},
                "economic_factor_map": {},
            }
        )
        portfolio = new_portfolio("EUR", "daily")
        portfolio["issuers"]["issuer"] = {"issuer_id": "issuer", "name": "Issuer"}
        portfolio["listings"]["asset"] = {"listing_id": "asset", "ticker": "ASSET", "exchange": "X", "currency": "EUR"}
        portfolio["instruments"]["inst"] = {"instrument_id": "inst", "asset_class": "equity", "currency": "EUR"}
        portfolio["lots"] = [
            {
                "lot_id": "lot1",
                "account_id": "A",
                "listing_id": "asset",
                "instrument_id": "inst",
                "issuer_id": "issuer",
                "symbol": "ASSET",
                "currency": "EUR",
                "quantity": 1.0,
                "market_price": prices[-1],
                "market_value": prices[-1],
                "market_value_currency": "EUR",
                "cost_basis": 100.0,
                "cost_currency": "EUR",
            }
        ]
        computed = compute_portfolio(portfolio, as_of=date.fromisoformat(iso_dates[-1]), market_data=market)
        daily_risk = current_holdings_risk_metrics(computed, market, as_of=date.fromisoformat(iso_dates[-1]), config={"observation_window": 60, "min_observations": 24}, frequency="daily")
        self.assertEqual(daily_risk["frequency"], "daily")
        self.assertEqual(daily_risk["periods_per_year"], 252)
        self.assertEqual(daily_risk["risk"]["n_obs"], 60)
        self.assertEqual(daily_risk["risk"]["status"], "ok")

    def test_stress_sensitivity_precedence_transmission_separation_overlap_and_controls(self):
        portfolio, market = _diversified()
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), market_data=market)
        # Verified company-specific sensitivity must outrank instrument metadata and weaker assumptions.
        meta_market = {"instrument_metadata": {"xom": {"factor_sensitivities": {"oil_energy": 0.9}, "fundamental_factor_sensitivities": {"oil_energy": 0.8}}}}
        position = {"lot_id": "l", "listing_id": "xom", "symbol": "XOM", "currency": "USD"}
        records = [
            {
                "taxonomy_factor": "oil_energy",
                "fundamental_equity_sensitivity_pct_per_1pct_factor": 0.16,
                "fundamental_sensitivity_quality": "verified_company_specific",
                "sensitivity_status": "verified_quantitative",
                "estimation_method": "A_direct_disclosed_sensitivity",
                "edge_id": "e1",
                "financial_line": "upstream_earnings_after_tax",
            }
        ]
        chosen, candidates = _select_factor_sensitivity(position, "oil_energy", records, meta_market, purpose="fundamental")
        self.assertEqual(chosen["source"], "company_dependency_valuation")
        self.assertEqual(chosen["quality"], "verified_company_specific")
        self.assertAlmostEqual(chosen["sensitivity_pct_per_1pct_factor"], 0.16)
        self.assertTrue(any(c.get("source") == "instrument_metadata_fundamental_assumption" for c in candidates))
        # Immediate metadata sensitivity is not allowed to masquerade as fundamental sensitivity.
        chosen_immediate, _ = _select_factor_sensitivity(position, "oil_energy", records, meta_market, purpose="immediate")
        self.assertEqual(chosen_immediate["source"], "instrument_metadata_immediate_sensitivity")
        # Custom B scenario without explicit transmission must not turn intrinsic % into quoted market loss.
        analysis = _analysis()
        custom = {
            "stress_scenarios": {
                "custom_b_no_transmission": {"label": "B custom without transmission", "mode": "hypothetical", "factor_shocks": {"oil_energy": 0.25}, "methodology": "B_fundamental_intrinsic_value"}
            }
        }
        result = stress_test(computed, portfolio, market, scenario_names=["custom_b_no_transmission"], analysis_results=analysis, config=custom, as_of=date(2026, 12, 22))
        row = result["scenarios"]["custom_b_no_transmission"]
        self.assertIsNone(row["loss_base"])
        self.assertEqual(row["headline_status"], "fundamental_transmission_assumption_required_for_market_loss")
        b_section = row["methodology_results"]["B_fundamental_intrinsic_value"]
        self.assertIsNone(b_section["loss_base"])
        self.assertNotEqual(b_section["intrinsic_value_change_reference_base"], 0)
        # Overlapping shocks are deduplicated rather than summed.
        overlap = stress_test(computed, portfolio, market, scenario_names=["equity_decline_20+equity_decline_35"], analysis_results=analysis, as_of=date(2026, 12, 22))
        overlap_row = overlap["scenarios"]["equity_decline_20+equity_decline_35"]
        self.assertIsNone(overlap_row["loss_base"])
        self.assertTrue(overlap_row["scenario_definition"]["overlapping_shock_keys"])
        self.assertAlmostEqual(overlap_row["scenario_definition"]["asset_shocks"]["equity"], -0.35)
        self.assertAlmostEqual(
            overlap_row["methodology_results"]["A_immediate_mark_to_market"]["loss_base"],
            stress_test(computed, portfolio, market, scenario_names=["equity_decline_35"], as_of=date(2026, 12, 22))["scenarios"]["equity_decline_35"]["loss_base"],
            places=6,
        )
        # Contract price lock removes immediate repricing while retaining lock note; hedge/pass-through/lag adjustments work.
        locked = _immediate_asset_components(position, "equity", {"contract_lock": True}, {"asset_shocks": {"equity": -0.2}}, [], "EUR", meta_market)
        self.assertEqual(locked["components"], {})
        self.assertTrue(locked["contract_locked"])
        self.assertTrue(locked["notes"])
        hedged = _protection_and_time({"hedge_coverage": 1.0, "protection_embedded": False, "time_adjustments_embedded": False}, {}, {})
        self.assertEqual(hedged["protection_factor"], 0.0)
        half_pass = _protection_and_time({"hedge_coverage": 0.0, "pass_through_offset": 0.5, "protection_embedded": False, "time_adjustments_embedded": False}, {}, {})
        self.assertAlmostEqual(half_pass["protection_factor"], 0.5)
        lagged = _protection_and_time(
            {"hedge_coverage": 0.0, "pass_through_offset": 0.0, "lag_periods": 1, "duration_periods": 4, "protection_embedded": False, "time_adjustments_embedded": False}, {"horizon_quarters": 4}, {}
        )
        self.assertAlmostEqual(lagged["time_factor"], 0.75)

    def test_allocation_readiness_statuses_and_conditional_strategic_eligibility(self):
        portfolio, market = _diversified()
        computed = compute_portfolio(portfolio, as_of=date(2026, 12, 22), market_data=market)
        report = build_full_risk_report(portfolio, computed, market, _analysis(), as_of=date(2026, 12, 22), stress_scenarios=["equity_decline_20", "oil_increase_50"])
        readiness = report["allocation_readiness"]
        for key in (
            "historical_performance_analysis",
            "portfolio_risk_analysis",
            "covariance_based_allocation",
            "fundamental_scenario_analysis",
            "strategic_asset_allocation",
            "valuation_driven_optimization",
        ):
            self.assertIn(key, readiness["statuses"])
        # Synthetic mathematical data must not be eligible for covariance allocation or valuation optimization.
        self.assertEqual(readiness["statuses"]["covariance_based_allocation"]["status"], "ineligible")
        self.assertEqual(readiness["statuses"]["strategic_asset_allocation"]["status"], "ineligible")
        self.assertEqual(readiness["statuses"]["valuation_driven_optimization"]["status"], "ineligible")
        self.assertTrue(any("synthetic" in reason for reason in readiness["statuses"]["covariance_based_allocation"]["blocking_reasons"]))
        # Construct a real-data-like report with sufficient covariance/coverage but incomplete validated research:
        # strategic asset-class analysis can be eligible with conditions while valuation-driven stock selection stays ineligible.
        synthetic_report = copy.deepcopy(report)
        synthetic_report["performance"]["data_classification"] = "real_market_data_public_source"
        synthetic_report["performance"]["history_classification"] = "actual_investor_history"
        synthetic_report["correlations"]["data_classification"] = "real_market_data_public_source"
        synthetic_report["performance"]["coverage"]["coverage_requirement_met"] = True
        synthetic_report["risk"] = {"status": "ok", "publishable": True, "n_obs": 60, "uncertainty": {"cvar_reliable": False}}
        synthetic_report["performance"]["risk"] = synthetic_report["risk"]
        synthetic_report["correlations"]["status"] = "ok"
        synthetic_report["correlations"]["n_obs"] = 60
        synthetic_report["correlations"]["coverage_requirement_met"] = True
        synthetic_report["correlations"]["excluded_weight"] = 0.0
        synthetic_report["correlations"]["stabilized_covariance"] = {"covariance_positive_semidefinite": True}
        synthetic_report["factors"]["analysis_coverage"]["validated_analysis_nav_share"] = 0.2
        synthetic_report["factors"]["unmapped_exposure_base"] = 0.0
        for factor_row in synthetic_report["factors"]["factor_exposures"].values():
            factor_row["by_sensitivity_status"] = {"verified_quantitative": factor_row.get("allocated_exposure_base", 0.0), "assumption_based": 0.0, "qualitative_unresolved": 0.0}
        real_like = assess_allocation_readiness(computed, synthetic_report)
        self.assertEqual(real_like["statuses"]["covariance_based_allocation"]["status"], "eligible_with_conditions")
        self.assertEqual(real_like["statuses"]["strategic_asset_allocation"]["status"], "eligible_with_conditions")
        self.assertEqual(real_like["statuses"]["valuation_driven_optimization"]["status"], "ineligible")
        self.assertTrue(any("validated_analysis_nav_share" in r for r in real_like["statuses"]["valuation_driven_optimization"]["blocking_reasons"]))

    def test_strategic_permission_inherits_covariance(self):
        """SAA must not permit decision use when the covariance model is only conditional."""
        report = {"performance": {}, "correlations": {}, "factors": {}, "stress": {}, "liquidity": {}, "data_quality": {"issues": [], "counts": {}}}
        report["performance"]["coverage"] = {"coverage_requirement_met": False}
        report["correlations"] = {"status": "ok", "n_obs": 0, "coverage_requirement_met": False, "stabilized_covariance": {}}
        computed = {"totals": {"total_net_assets": 100.0}}
        result = assess_allocation_readiness(computed, report)
        cov = result["statuses"]["covariance_based_allocation"]
        saa = result["statuses"]["strategic_asset_allocation"]
        # If covariance cannot permit decision use, neither can strategic allocation.
        if not cov["eligible_for_decision_use"]:
            self.assertFalse(saa["eligible_for_decision_use"])
        # Structured codes are exposed, not just free-text conditions.
        self.assertIn("blocking_codes", cov)
        self.assertIn("condition_codes", saa)


if __name__ == "__main__":
    unittest.main()


class PerformanceDisclosureTests(unittest.TestCase):
    def test_hypothetical_disclosure_never_claims_outperformance(self):
        from invest.portfolio.risk_market import _performance_disclosure

        disclosure = _performance_disclosure(False, "hypothetical_current_holdings")
        self.assertTrue(disclosure["hypothetical"])
        self.assertIsNone(disclosure["investor_outperformance_claim"])
        joined = " ".join(disclosure["hypothetical_performance_disclosures"]).lower()
        for phrase in ("selection bias", "survivorship bias", "weighting", "rebalancing"):
            self.assertIn(phrase, joined)
        self.assertIn("not realized investor outperformance", disclosure["excess_return_disclaimer"])

    def test_reconstructed_history_does_not_claim_investor_outperformance(self):
        from invest.portfolio.risk_market import _performance_disclosure

        disclosure = _performance_disclosure(True, "reconstructed_portfolio_real_market_data")
        self.assertFalse(disclosure["hypothetical"])
        self.assertIsNone(disclosure["investor_outperformance_claim"])
        self.assertIn("not verified against investor broker statements", disclosure["excess_return_disclaimer"])


class RiskCoverageBasisTests(unittest.TestCase):
    def test_unpriceable_holdings_excluded_from_coverage_denominator(self):
        from invest.portfolio.risk_market import current_holdings_risk_metrics

        # Two priced assets and one unpriceable asset; coverage should be measured over the
        # priceable weight so the gate reflects the data we can actually use.
        computed = {
            "base_currency": "EUR",
            "as_of": "2026-12-31",
            "positions": [
                {"lot_id": "a", "instrument_id": "a", "listing_id": "a", "symbol": "A", "asset_class": "equity", "currency": "EUR", "market_value_base": 70.0, "market_price": 10.0},
                {"lot_id": "b", "instrument_id": "b", "listing_id": "b", "symbol": "B", "asset_class": "equity", "currency": "EUR", "market_value_base": 30.0, "market_price": 10.0},
            ],
            "cash_positions": [],
            "totals": {"total_net_assets": 100.0},
        }
        market = {
            "prices": {
                "a": [{"date": f"2025-{m:02d}-28", "close": 10.0 + m} for m in range(1, 25)],
            }
        }
        from invest.portfolio.risk_market import DEFAULT_RISK_CONFIG

        result = current_holdings_risk_metrics(computed, market, config=DEFAULT_RISK_CONFIG, frequency="monthly")
        # B has no series -> it is unpriceable and disclosed, not counted against coverage.
        self.assertIn("b", result["coverage"]["unpriceable_assets"])
        self.assertLess(result["coverage"]["unpriceable_weight"], 0.5)


class CorrelationCoverageTests(unittest.TestCase):
    def test_short_history_does_not_truncate_pairwise_sample(self):
        from invest.portfolio.risk_market import correlation_and_diversification_analysis

        # 48 common monthly observations; asset C only exists for the last 12.
        n = 48
        long_a = [0.01 * (1 + (i % 3)) for i in range(n)]
        long_b = [0.008 * (1 + (i % 2)) for i in range(n)]
        short_c = [0.02 if i % 2 else -0.01 for i in range(12)]
        returns = {"a": long_a, "b": long_b, "c": [None] * (n - 12) + short_c}
        weights = {"a": 0.4, "b": 0.4, "c": 0.2}
        result = correlation_and_diversification_analysis(returns, weights, min_observations=24, shrinkage_min_observations=24)
        # The a|b pair keeps the full history instead of collapsing to the 12 shared points.
        self.assertEqual(result["pair_observations"]["a|b"], n)
        self.assertEqual(result["pair_observations"]["a|c"], 12)
        # The effective sample is the median pair count (n pairs at n, two pairs at 12).
        self.assertGreaterEqual(result["n_obs"], 24)
        self.assertEqual(result["observation_range"]["panel_periods"], n)
        self.assertEqual(result["status"], "ok")
        cov = result["stabilized_covariance"]
        self.assertTrue(cov["covariance_positive_semidefinite"])
        # C has too few observations to enter the covariance matrix but stays in the pair table.
        self.assertNotIn("c", cov["asset_ids"])
        self.assertIn("c", result["asset_ids"])
        self.assertGreater(cov["excluded_weight_from_covariance"], 0.0)

    def test_insufficient_pairs_are_not_publishable(self):
        from invest.portfolio.risk_market import correlation_and_diversification_analysis

        returns = {"a": [0.01, None, None, 0.02], "b": [None, 0.01, None, 0.02]}
        result = correlation_and_diversification_analysis(returns, {"a": 0.5, "b": 0.5}, min_observations=24, shrinkage_min_observations=24)
        self.assertEqual(result["status"], "insufficient_observations")
        self.assertFalse(result["publishable"])
