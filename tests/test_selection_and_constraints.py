"""7.2 audit 3 & 7: recommendation selection and drawdown/constraint engine tests."""

import unittest

from invest.portfolio.constraints import assess_drawdown, audit_constraints, split_risk_tolerance_and_capacity
from invest.portfolio.selection import evaluate_candidates

CLASSES = ("equities", "government_bonds", "corporate_bonds", "cash", "gold", "commodities", "crypto", "real_estate")


def _mu():
    return {"equities": 0.05, "government_bonds": 0.02, "corporate_bonds": 0.03, "cash": 0.02, "gold": 0.025, "commodities": 0.02, "crypto": 0.06, "real_estate": 0.045}


def _vol():
    return {"equities": 0.16, "government_bonds": 0.06, "corporate_bonds": 0.08, "cash": 0.005, "gold": 0.16, "commodities": 0.18, "crypto": 0.55, "real_estate": 0.14}


def _profile(max_dd=0.35, min_cash=0.05, tol=0.65, cap=0.65):
    return {"max_acceptable_drawdown": max_dd, "min_cash_fraction": min_cash, "risk_tolerance": tol, "risk_capacity": cap}


class DrawdownTests(unittest.TestCase):
    def test_simulation_based_and_bounded(self):
        w = {"equities": 0.6, "cash": 0.05, "government_bonds": 0.2, "gold": 0.05, "corporate_bonds": 0.1}
        dd = assess_drawdown(w, _mu(), _vol(), horizon_years=10, investor_max_drawdown=0.35, n_sims=500)
        self.assertIn("median_max_drawdown", dd)
        self.assertIsNotNone(dd["median_max_drawdown"])
        self.assertLessEqual(dd["median_max_drawdown"], dd["severe_drawdown_p95"])
        self.assertEqual(dd["guarantee"], "none (drawdowns are probabilistic, not guaranteed)")
        self.assertIn("diagnostic_heuristic_drawdown", dd)  # heuristic demoted to diagnostic

    def test_high_equity_has_larger_drawdown_than_cash_heavy(self):
        eq = assess_drawdown({"equities": 0.9, "cash": 0.1}, _mu(), _vol(), horizon_years=10, n_sims=600)
        cash = assess_drawdown({"equities": 0.1, "cash": 0.9}, _mu(), _vol(), horizon_years=10, n_sims=600)
        self.assertGreater(eq["median_max_drawdown"], cash["median_max_drawdown"])


class ConstraintAuditTests(unittest.TestCase):
    def test_enforced_and_unsupported_classified(self):
        audit = audit_constraints({"equities": 0.5, "cash": 0.1, "government_bonds": 0.4}, profile=_profile(min_cash=0.05))
        self.assertEqual(audit["checks"]["min_cash_fraction"]["status"], "enforced")
        self.assertEqual(audit["checks"]["no_leverage"]["status"], "enforced")
        self.assertEqual(audit["checks"]["geographic_limits"]["status"], "unsupported")
        self.assertTrue(audit["all_enforced_or_labelled"])

    def test_cash_violation_detected(self):
        audit = audit_constraints({"equities": 0.95, "cash": 0.0, "government_bonds": 0.05}, profile=_profile(min_cash=0.05))
        self.assertEqual(audit["checks"]["min_cash_fraction"]["status"], "violated")
        self.assertIn("min_cash_fraction", audit["violated"])

    def test_tolerance_vs_capacity_separate(self):
        out = split_risk_tolerance_and_capacity(_profile(tol=0.4, cap=0.7))
        self.assertTrue(out["capacity_exceeds_tolerance"])


class SelectionTests(unittest.TestCase):
    def test_current_can_win_when_best(self):
        # Current is a well-balanced mix with adequate cash; candidates include a bad all-equity.
        current = {"equities": 0.5, "government_bonds": 0.2, "corporate_bonds": 0.1, "cash": 0.1, "gold": 0.05, "commodities": 0.0, "crypto": 0.0, "real_estate": 0.05}
        candidates = {"all_equity": {"weights": {"equities": 0.95, "cash": 0.05}}, "current_like": {"weights": current}}
        result = evaluate_candidates(
            candidates,
            profile=_profile(),
            cmas={"inflation_assumption": 0.02},
            horizon=10,
            mu_central=_mu(),
            mu_down={k: v - 0.05 for k, v in _mu().items()},
            vol=_vol(),
            inflation=0.02,
            current_weights=current,
        )
        self.assertIn("current", [r["candidate"] for r in result["ranking"]])
        self.assertIsNotNone(result["selected"])

    def test_disqualified_candidate_rejected_with_reason(self):
        current = {"equities": 0.5, "cash": 0.1, "government_bonds": 0.4}
        candidates = {"no_cash_equity": {"weights": {"equities": 0.95, "cash": 0.0, "government_bonds": 0.05}}, "balanced": {"weights": {"equities": 0.5, "cash": 0.1, "government_bonds": 0.4}}}
        result = evaluate_candidates(
            candidates,
            profile=_profile(min_cash=0.05),
            cmas={"inflation_assumption": 0.02},
            horizon=10,
            mu_central=_mu(),
            mu_down={k: v - 0.05 for k, v in _mu().items()},
            vol=_vol(),
            inflation=0.02,
            current_weights=current,
        )
        bad = next(r for r in result["ranking"] if r["candidate"] == "no_cash_equity")
        self.assertFalse(bad["eligible"])
        self.assertTrue(bad["disqualified"])

    def test_no_change_forced_when_current_wins(self):
        current = {"equities": 0.4, "cash": 0.1, "government_bonds": 0.3, "corporate_bonds": 0.2}
        candidates = {"identical": {"weights": current}}
        result = evaluate_candidates(
            candidates,
            profile=_profile(max_dd=0.5),
            cmas={"inflation_assumption": 0.02},
            horizon=10,
            mu_central=_mu(),
            mu_down={k: v - 0.03 for k, v in _mu().items()},
            vol=_vol(),
            inflation=0.02,
            current_weights=current,
        )
        self.assertIn(result["selected"], {"current", "identical"})


if __name__ == "__main__":
    unittest.main()
