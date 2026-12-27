"""7.2 audit 8: comprehensive allocation report tests (offline, synthetic inputs)."""

import unittest

from invest.portfolio.allocation_report import allocation_workbook_sheets, build_allocation_report, render_allocation_markdown
from invest.portfolio.assumptions import build_capital_market_assumptions

CLASSES = ("equities", "government_bonds", "corporate_bonds", "cash", "gold", "commodities", "crypto", "real_estate")


def _report():
    cmas = build_capital_market_assumptions({}, base_currency="EUR", as_of="2026-12-22")
    cmas["current_market_informed"] = True
    cmas["acquisition"] = {"inputs": {"policy_rate": {"value": 0.0275, "data_class": "observed"}}}
    strategic = {
        "recommendation_method": "robust",
        "recommendation": {"weights": {"equities": 0.5, "government_bonds": 0.2, "corporate_bonds": 0.1, "cash": 0.1, "gold": 0.05, "real_estate": 0.05}},
        "selection": {"selected": "robust", "status": "selected", "rationale": [{"candidate": "robust", "decision": "accept", "reason": "best score"}], "forces_change": True},
        "comparison": [{"method": "robust", "expected_return_annual": 0.05, "volatility_annual": 0.09, "equities": 0.5, "cash": 0.1}],
        "covariance": {"source": "empirical_hybrid", "coverage_fraction": 0.875},
    }
    tactical = {
        "tactical_weights": dict(strategic["recommendation"]["weights"]),
        "adjustments": [],
        "tracking_error_vs_strategic": 0.0,
        "dynamic_cash_reserve": {"tactical_cash_target": 0.1},
        "signals": {},
    }
    classification = {
        "coarse_weights": {"equities": 0.6, "cash": 0.15, "government_bonds": 0.1, "corporate_bonds": 0.05, "gold": 0.05, "commodities": 0.0, "crypto": 0.0, "real_estate": 0.05},
        "unresolved_weight": 0.0,
        "detailed_weights": {},
        "restricted_weight": 0.0,
    }
    return build_allocation_report(
        profile={"horizon_years": 15, "risk_tolerance": 0.65, "risk_capacity": 0.65, "max_acceptable_drawdown": 0.35, "min_cash_fraction": 0.05, "leverage_allowed": False},
        cmas=cmas,
        strategic=strategic,
        tactical=tactical,
        current_classification=classification,
        portfolio_summary={"total_net_assets": 100000.0},
        economic_environment={"signal_summary": {"available_signals": ["credit_stress"], "active_signals": [], "unavailable_signals": []}},
        total_nav=100000.0,
        horizon_years=5,
    )


class AllocationReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The report is deterministic and read-only for these assertions: build it once.
        cls.report = _report()

    def test_report_structure_amounts_and_no_action(self):
        report = self.report
        for key in (
            "1_current_portfolio",
            "2_economic_environment",
            "3_investor_policy",
            "4_capital_market_assumptions",
            "5_strategic_alternatives",
            "6_selected_strategic",
            "7_tactical_adjustments",
            "8_proposed_allocation",
            "9_risk_contributions_current_vs_proposed",
            "10_returns",
            "11_drawdown",
            "12_stress",
            "13_monte_carlo",
            "14_block_bootstrap",
            "15_robustness",
            "16_no_action_comparison",
            "17_constraints_and_limitations",
            "18_readiness_and_permissions",
            "19_evidence_trail",
        ):
            self.assertIn(key, report)
        # Capital amounts are denominated in EUR at the proposed weights.
        eq = next(r for r in report["8_proposed_allocation"] if r["asset_class"] == "equities")
        self.assertAlmostEqual(eq["capital_eur"], 0.5 * 100000.0, places=0)
        self.assertLess(eq["band_low"], eq["band_high"])
        # No-action comparison and probabilistic-drawdown guarantee language.
        self.assertIn("drawdowns are probabilistic, not guaranteed", report["11_drawdown"]["guarantee"])
        self.assertIn("zero observed exceedances is not zero risk", report["11_drawdown"]["guarantee"])
        self.assertIn("delta_return", report["16_no_action_comparison"])

    def test_markdown_and_workbook(self):
        report = self.report
        md = render_allocation_markdown(report)
        self.assertIn("Not an allocation or trade recommendation", md)
        self.assertIn("Proposed allocation", md)
        sheets = allocation_workbook_sheets(report)
        self.assertEqual({s["name"] for s in sheets}, {"Allocation", "Alternatives", "Stress"})


if __name__ == "__main__":
    unittest.main()
