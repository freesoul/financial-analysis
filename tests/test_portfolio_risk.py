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
from invest.portfolio.accounting import compute_portfolio, load_analysis_results, merge_fx_rates, merge_import, new_portfolio
from invest.portfolio.factors import economic_factor_exposure_analysis
from invest.portfolio.importers import parse_statement
from invest.portfolio.risk_market import (
    calculate_risk_metrics,
    correlation_and_diversification_analysis,
    load_market_data,
    market_risk_correlation_analysis,
    performance_analysis,
)
from invest.portfolio.risk_reporting import build_full_risk_report, render_risk_markdown, visualizations_svg, write_risk_excel
from invest.portfolio.stress import asset_class_risk_profile, liquidity_analysis, stress_test

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "fixtures" / "synthetic" / "portfolio"


def _diversified():
    portfolio = json.loads((FIX / "diversified_portfolio.json").read_text(encoding="utf-8"))
    market = load_market_data(FIX / "risk_market_data.json")
    from invest.portfolio.risk_market import inject_market_fx  # pylint: disable=import-outside-toplevel

    portfolio = inject_market_fx(portfolio, market)
    return portfolio, market


def _analysis():
    return load_analysis_results([ROOT / "docs" / "audit" / "wp_a_dependency_results_v2.json", FIX / "analysis_enrichment.json"])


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
        self.assertEqual(perf["performance_basis"], "actual_historical_portfolio")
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
        # Producer (XOM) and consumer (DAL) react with opposite signs to the same shared oil shock when validated sensitivities exist.
        oil_positions = {row["symbol"]: row for row in scenarios["oil_increase_50"]["positions"] if row.get("symbol") in {"XOM", "DAL"} and row.get("loss_base") is not None}
        if oil_positions.get("XOM", {}).get("loss_base") not in (None, 0) and oil_positions.get("DAL", {}).get("loss_base") not in (None, 0):
            self.assertLess(oil_positions["XOM"]["loss_base"], 0)  # XOM gains (negative loss) when Brent rises.
            self.assertGreater(oil_positions["DAL"]["loss_base"], 0)  # DAL loses when fuel cost rises.
        for row in scenarios.values():
            self.assertAlmostEqual(row["reconciliation"]["difference"], 0.0, places=6)
            self.assertAlmostEqual(row["reconciliation"]["row_loss_sum"], row["loss_base"], places=6)
            self.assertAlmostEqual(row["scenario_value_base"], row["current_value_base"] - row["loss_base"], places=6)
            if row["unresolved_stress_risks"]:
                self.assertTrue(row["does_not_imply_zero_impact_for_unresolved"])
        # Combined scenario reconciles without double counting A/B and C.
        combined = stress_test(computed, portfolio, market, scenario_names=["equity_decline_20+cashflow_dividend_cut"], analysis_results=_analysis(), as_of=date(2026, 12, 22))
        row = combined["scenarios"]["equity_decline_20+cashflow_dividend_cut"]
        self.assertAlmostEqual(row["reconciliation"]["row_loss_sum"], row["loss_base"], places=6)
        self.assertIn("B_fundamental_intrinsic_value", scenarios["oil_increase_50"]["loss_by_methodology"])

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


if __name__ == "__main__":
    unittest.main()
