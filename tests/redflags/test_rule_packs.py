"""7.2E-C/D/F behavioral tests: governance integrity-vs-competence, capital discipline, business."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest

from invest.redflags import CompanyContext, build_default_registry, evaluate_all


def _find(findings, rule_id):
    return next(f for f in findings if f.rule_id == rule_id)


REG = build_default_registry()


def _ctx(**kw):
    base = {"issuer_id": "ACME", "industry": "industrials", "facts": {}, "prior_facts": {}, "as_of": "2024-12-31", "period_end": "2024-12-31"}
    base.update(kw)
    return CompanyContext(**base)


class GovernanceTests(unittest.TestCase):
    def test_routine_departures_and_scheduled_sales_not_flagged(self):
        ctx = _ctx(
            governance={
                "executive_turnover": [{"role": "CFO", "unexpected": False}],
                "insider_transactions": [{"type": "sale", "scheduled_10b5_1": True}] * 5,
                "turnover_covered": True,
                "insider_covered": True,
            }
        )
        fs = evaluate_all(ctx, REG)
        self.assertEqual(_find(fs, "GOV_EXEC_TURNOVER").status.value, "clear")
        self.assertEqual(_find(fs, "GOV_INSIDER_TXN").status.value, "clear")

    def test_poor_performance_alone_does_not_flag_integrity(self):
        # Bad accounting but no governance events: governance rules stay unknown/clear, not serious.
        ctx = _ctx(facts={"revenue": 1000, "net_income": -50, "operating_cash_flow": -80})
        fs = evaluate_all(ctx, REG)
        gov = [f for f in fs if f.category == "management_and_governance"]
        self.assertFalse(any(f.status.value in ("serious", "critical") for f in gov))

    def test_governance_unknown_not_clear_when_uncovered(self):
        fs = evaluate_all(_ctx(), REG)
        self.assertEqual(_find(fs, "GOV_BOARD_INDEPENDENCE").status.value, "unknown")

    def test_allegation_vs_confirmed_litigation(self):
        open_matter = _ctx(governance={"investigations": [{"severity": "high", "regulator_confirmed": False}]})
        confirmed = _ctx(governance={"investigations": [{"severity": "high", "regulator_confirmed": True}]})
        self.assertEqual(_find(evaluate_all(open_matter, REG), "GOV_LITIGATION").claim_category.value, "allegation")
        self.assertEqual(_find(evaluate_all(confirmed, REG), "GOV_LITIGATION").claim_category.value, "confirmed_fact")


class CapitalTests(unittest.TestCase):
    def test_buyback_merely_offsets_dilution(self):
        ctx = _ctx(capital={"buyback_spend": 1000, "net_share_reduction": 0.0, "sbc_dilution": 0.03})
        self.assertEqual(_find(evaluate_all(ctx, REG), "CAP_BUYBACK_DILUTION").status.value, "warning")

    def test_debt_funded_buyback(self):
        ctx = _ctx(capital={"buyback_spend": 1000, "debt_increase_same_period": 900}, metrics={"net_debt": 500, "ebitda": 100})
        self.assertEqual(_find(evaluate_all(ctx, REG), "CAP_DEBT_BUYBACK").status.value, "warning")

    def test_excessive_dilution(self):
        ctx = _ctx(capital={"net_share_reduction": -0.10})
        self.assertEqual(_find(evaluate_all(ctx, REG), "CAP_DILUTION").status.value, "warning")
        self.assertEqual(_find(evaluate_all(_ctx(capital={"net_share_reduction": 0.02}), REG), "CAP_DILUTION").status.value, "clear")


class BusinessTests(unittest.TestCase):
    def test_market_share_loss(self):
        ctx = _ctx(business={"market_share": 0.15, "prior_market_share": 0.20})
        self.assertEqual(_find(evaluate_all(ctx, REG), "BUS_MARKET_SHARE").status.value, "warning")

    def test_cyclical_vs_structural(self):
        cyclical = _ctx(business={"cyclical": True, "decline_signals": [{"name": "volume drop", "structural": False}]})
        structural = _ctx(business={"cyclical": False, "decline_signals": [{"name": "obsolescence", "structural": True}]})
        self.assertEqual(_find(evaluate_all(cyclical, REG), "BUS_STRUCTURAL_DECLINE").status.value, "clear")
        self.assertEqual(_find(evaluate_all(structural, REG), "BUS_STRUCTURAL_DECLINE").status.value, "warning")

    def test_unsupported_industry_emits_diagnostic_proposal(self):
        ctx = _ctx(industry="shipping")
        f = _find(evaluate_all(ctx, REG), "BUS_INDUSTRY_TEMPLATE")
        self.assertEqual(f.status.value, "informational")
        self.assertIn("proposed_diagnostic", f.calculations)


if __name__ == "__main__":
    unittest.main()


class BranchCoverageRegressionTests(unittest.TestCase):
    def test_accruals_flagged_branch(self):
        ctx = _ctx(facts={"net_income": 100, "operating_cash_flow": 10, "total_assets": 500}, prior_facts={"total_assets": 480})
        f = _find(evaluate_all(ctx, REG), "ACC_ACCRUALS")
        self.assertEqual(f.status.value, "warning")
        self.assertEqual(f.claim_category.value, "statistical_anomaly")

    def test_acquisition_impaired_branch(self):
        ctx = _ctx(capital={"acquisitions": [{"spend": 500, "subsequent_impairment": True}, {"spend": 300, "subsequent_impairment": True}]})
        f = _find(evaluate_all(ctx, REG), "CAP_ACQUISITIONS")
        self.assertEqual(f.status.value, "warning")
        self.assertEqual(f.claim_category.value, "confirmed_fact")
