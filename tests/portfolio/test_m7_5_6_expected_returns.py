# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,too-many-lines
"""Milestone 7.5.6 WP3: same-convergence expected-return bound invariant.

Hand-calculable zero-growth reconstruction.  With constant FCFF, zero terminal
growth, no net debt and no share-count change, the rolled-forward intrinsic
value equals V0 at every horizon.  With price P0, value V0, convergence
fraction c (cap=1 inside the explicit forecast) and present-value multiplier m,
the end price is

    P_h(m) = V0 * ((1 - k) * P0/V0 + k*m),        k = c * cap

because P_h = (V0*m) * (r0/m + k*(1 - r0/m)) with r0 = P0/V0.  The tests
compute expectations from this closed form directly, not via production code.
"""

from __future__ import annotations

import json
import math
import unittest
from pathlib import Path

from invest.portfolio.expected_returns import (
    bounded_expected_return,
    extract_valuation_inputs,
    investment_return_scenarios,
    scenario_return,
)


def _analysis(*, value_ps, price, confidence="high", dividend_yield=None, share_dilution_pct=0.0):
    """Zero-growth DCF builder: constant FCFF, WACC 8%, terminal growth 0.

    FCFF total per year is chosen so equity value per share equals ``value_ps``
    (EV/share = fcff/0.08/100 with 100 shares and no net debt).
    """
    shares = 100.0
    wacc, tg = 0.08, 0.0
    fcff_year = value_ps * shares * wacc
    rows = [
        {
            "year": k + 1,
            "fcff": fcff_year,
            "nopat": fcff_year * 0.8,
            "depreciation_amortization": fcff_year * 0.2,
            "revenue": 100.0,
            "share_dilution_pct": share_dilution_pct,
        }
        for k in range(5)
    ]
    df = [(1 + wacc) ** (k + 1) for k in range(5)]
    tv = fcff_year * (1 + tg) / (wacc - tg)
    ev = sum(fcff_year / df[k] for k in range(5)) + tv / df[-1]
    analysis = {
        "valuation": {
            "price": price,
            "base_value_per_share": value_ps,
            "forecast": {"rows": rows},
            "methods": [
                {
                    "template_id": "consolidated_fcff_dcf",
                    "calculations": {
                        "equity_bridge": {"enterprise_value": ev, "equity_value": ev, "diluted_shares": shares, "value_per_share": value_ps},
                        "discounting": {"discount_factors": df, "terminal_value": tv},
                    },
                }
            ],
            "cost_of_capital": {"wacc": wacc, "terminal_growth": tg},
            "valuation_currency": "USD",
        },
        "confidence": {"confidence_label": confidence},
        "eligibility": {"valuation_available": True, "point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": True},
        "market": {"price": price, "price_currency": "USD"},
    }
    if dividend_yield is not None:
        analysis["dividend_yield"] = dividend_yield
    return analysis


def _hand_total(p0, v0, m, c, years=5):
    """Closed-form total return for the zero-growth builder (cap=1)."""
    k = c
    end = v0 * ((1.0 - k) * (p0 / v0) + k * m)
    return end / p0 - 1.0


def _hand_ann(p0, v0, m, c, years=5):
    return (1.0 + _hand_total(p0, v0, m, c, years)) ** (1.0 / years) - 1.0


class SameConvergenceBoundsTests(unittest.TestCase):
    def _row(self, analysis, horizon=5, c=0.5):
        inputs = extract_valuation_inputs(analysis)
        row = scenario_return(inputs, horizon, c)
        self.assertTrue(row["available"], row)
        return row

    def test_overvalued_partial_convergence_ordered(self):
        # Netflix-style: price >> value with partial convergence.  Old code used
        # full convergence for bull, giving end=115 (m=1.15,k=1) < central end=140.
        old_bull_ann = (115.0 / 180.0) ** 0.2 - 1.0
        row = self._row(_analysis(value_ps=100.0, price=180.0))
        central_ann = _hand_ann(180.0, 100.0, 1.0, 0.5)
        self.assertLess(old_bull_ann, central_ann)  # documents the old defect
        self.assertEqual(row["uncertainty_band"], 0.15)
        self.assertEqual(row["convergence_cap"], 1.0)
        self.assertAlmostEqual(row["cagr_bear"], _hand_ann(180.0, 100.0, 0.85, 0.5), places=6)
        self.assertAlmostEqual(row["cagr_central"], central_ann, places=6)
        self.assertAlmostEqual(row["cagr_bull"], _hand_ann(180.0, 100.0, 1.15, 0.5), places=6)
        self.assertLessEqual(row["cagr_bear"], row["cagr_central"])
        self.assertLessEqual(row["cagr_central"], row["cagr_bull"])
        self.assertLessEqual(row["cumulative_return_bear"], row["cumulative_return_central"])
        self.assertLessEqual(row["cumulative_return_central"], row["cumulative_return_bull"])
        self.assertEqual(row["bounds_semantics"], "ordered_value_uncertainty_bounds_same_convergence")
        # Same convergence treatment for all three legs.
        self.assertEqual(row["convergence_treatment"], "same_convergence_fraction_and_cap_for_bear_central_bull")

    def test_undervalued_partial_convergence(self):
        # Hand case P0=100, V0=120: central end=110 (+10%), impaired=101, improved=119.
        row = self._row(_analysis(value_ps=120.0, price=100.0))
        self.assertAlmostEqual(row["total_return_central"], 0.10, places=6)
        self.assertAlmostEqual(row["total_return_bear"], 0.01, places=6)
        self.assertAlmostEqual(row["total_return_bull"], 0.19, places=6)
        self.assertAlmostEqual(row["cagr_central"], 1.1**0.2 - 1.0, places=6)
        self.assertLessEqual(row["cagr_bear"], row["cagr_central"])
        self.assertLessEqual(row["cagr_central"], row["cagr_bull"])

    def test_at_value(self):
        # P0=V0=100: central total 0; impaired end=92.5, improved end=107.5.
        row = self._row(_analysis(value_ps=100.0, price=100.0))
        self.assertAlmostEqual(row["total_return_central"], 0.0, places=6)
        self.assertAlmostEqual(row["total_return_bear"], -0.075, places=6)
        self.assertAlmostEqual(row["total_return_bull"], 0.075, places=6)
        self.assertLessEqual(row["cagr_bear"], row["cagr_central"])
        self.assertLessEqual(row["cagr_central"], row["cagr_bull"])

    def test_at_value_full_and_zero_convergence(self):
        analysis = _analysis(value_ps=100.0, price=100.0)
        full = self._row(analysis, c=1.0)
        self.assertAlmostEqual(full["total_return_central"], 0.0, places=6)
        self.assertAlmostEqual(full["total_return_bear"], -0.15, places=6)
        self.assertAlmostEqual(full["total_return_bull"], 0.15, places=6)
        persistent = self._row(analysis, c=0.0)
        # k=0: end price independent of the multiplier -> degenerate equal triple.
        self.assertAlmostEqual(persistent["total_return_bear"], 0.0, places=6)
        self.assertAlmostEqual(persistent["total_return_central"], 0.0, places=6)
        self.assertAlmostEqual(persistent["total_return_bull"], 0.0, places=6)

    def test_low_confidence_band_ordered(self):
        row = self._row(_analysis(value_ps=120.0, price=100.0, confidence="low"))
        self.assertEqual(row["uncertainty_band"], 0.45)
        self.assertAlmostEqual(row["cagr_bear"], _hand_ann(100.0, 120.0, 0.55, 0.5), places=6)
        self.assertAlmostEqual(row["cagr_bull"], _hand_ann(100.0, 120.0, 1.45, 0.5), places=6)
        self.assertLessEqual(row["cagr_bear"], row["cagr_central"])
        self.assertLessEqual(row["cagr_central"], row["cagr_bull"])

    def test_contraction_labelled_non_ordered(self):
        # c=-0.5: impaired (m=0.85) maps ABOVE central and improved (m=1.15)
        # BELOW central.  These are independent shocks, not ordered bounds.
        row = self._row(_analysis(value_ps=120.0, price=100.0), c=-0.5)
        self.assertEqual(row["bounds_semantics"], "independent_economic_shocks_same_convergence_not_ordered_bounds")
        self.assertIsNone(row["cagr_bear"])
        self.assertIsNone(row["cagr_bull"])
        self.assertIsNone(row["annualized_return_bear"])
        self.assertIsNone(row["cumulative_return_bull"])
        # Raw hand values: central end=90 (-10%), impaired end=99 (-1%), improved end=81 (-19%).
        self.assertAlmostEqual(row["total_return_central"], -0.10, places=6)
        self.assertAlmostEqual(row["total_return_value_impaired"], -0.01, places=6)
        self.assertAlmostEqual(row["total_return_value_improved"], -0.19, places=6)
        self.assertGreater(row["cagr_value_impaired"], row["cagr_central"])
        self.assertGreater(row["cagr_central"], row["cagr_value_improved"])

    def test_contraction_headline_emits_no_bound_triple(self):
        scenarios = investment_return_scenarios(_analysis(value_ps=120.0, price=100.0), primary_case="contraction")
        self.assertEqual(scenarios["status"], "available")
        self.assertIsNotNone(scenarios["expected_return_annual"])
        self.assertIsNone(scenarios["downside_return_annual"])
        self.assertIsNone(scenarios["upside_return_annual"])
        self.assertIsNone(scenarios["downside_return_cumulative"])
        self.assertIsNone(scenarios["upside_return_cumulative"])
        self.assertEqual(scenarios["bounds_semantics"], "independent_economic_shocks_same_convergence_not_ordered_bounds")
        bounded = bounded_expected_return(scenarios)
        self.assertTrue(bounded["available"])
        self.assertIsNone(bounded["downside"])
        self.assertIsNone(bounded["upside"])
        self.assertFalse(bounded["bounds_inconsistent"])

    def test_inconsistent_bounds_refused_loudly(self):
        # Negative rolled-forward equity (claim drag > EV) inverts the mapping
        # for c>=0; the row must be refused, never sorted/clipped/swapped.
        analysis = _analysis(value_ps=100.0, price=100.0)
        inputs = extract_valuation_inputs(analysis)
        inputs = dict(inputs)
        inputs["dcf_model"] = dict(inputs["dcf_model"])
        inputs["dcf_model"]["claim_drag_per_share"] = inputs["dcf_model"]["enterprise_value_per_share"] + 10.0
        row = scenario_return(inputs, 5, 0.5)
        self.assertFalse(row["available"])
        self.assertEqual(row["reason"], "inconsistent_scenario_bounds")
        self.assertTrue(row["bounds_inconsistent"])
        # Cumulative (raw) mapping is inverted; annualized values collapse to
        # the -100% floor because every end price is negative in this fixture.
        self.assertGreater(row["total_return_value_impaired"], row["total_return_value_improved"])


class BoundedExpectedReturnTests(unittest.TestCase):
    def test_bounded_ordered_for_overvalued(self):
        scenarios = investment_return_scenarios(_analysis(value_ps=100.0, price=180.0))
        self.assertEqual(scenarios["status"], "available")
        self.assertLessEqual(scenarios["downside_return_annual"], scenarios["expected_return_annual"])
        self.assertLessEqual(scenarios["expected_return_annual"], scenarios["upside_return_annual"])
        bounded = bounded_expected_return(scenarios)
        self.assertTrue(bounded["available"])
        self.assertLessEqual(bounded["downside"], bounded["expected_return"])
        self.assertLessEqual(bounded["expected_return"], bounded["upside"])
        self.assertFalse(bounded["bounds_inconsistent"])

    def test_bounded_refuses_inconsistent_handbuilt(self):
        scenarios = {
            "expected_return_annual": -0.036979,
            "downside_return_annual": -0.058045,
            "upside_return_annual": -0.055526,
            "canonical_return_basis": "price_only_return",
            "return_basis": "price_return_only_distributions_unavailable",
            "distribution_available": False,
            "confidence": "medium",
            "headline_horizon_years": 5,
            "horizons": {"5": {}},
        }
        bounded = bounded_expected_return(scenarios)
        self.assertFalse(bounded["available"])
        self.assertEqual(bounded["reason"], "inconsistent_scenario_bounds")
        self.assertTrue(bounded["bounds_inconsistent"])
        self.assertIsNone(bounded["downside"])
        self.assertIsNone(bounded["upside"])
        self.assertIsNone(bounded["expected_return"])
        self.assertEqual(bounded["downside_uncapped"], -0.058045)
        self.assertEqual(bounded["upside_uncapped"], -0.055526)

    def test_bounded_caps_bounds_consistently(self):
        scenarios = {
            "expected_return_annual": 0.50,
            "downside_return_annual": 0.45,
            "upside_return_annual": 0.55,
            "canonical_return_basis": "verified_total_return",
            "return_basis": "price_return_plus_reported_dividends",
            "distribution_available": True,
            "confidence": "high",
            "headline_horizon_years": 5,
            "horizons": {"5": {"total_return_conditional": False, "distribution_basis": "reported_distribution"}},
        }
        bounded = bounded_expected_return(scenarios)
        self.assertTrue(bounded["available"])
        self.assertEqual(bounded["expected_return"], 0.40)  # default cap
        self.assertLessEqual(bounded["downside"], bounded["expected_return"])
        self.assertLessEqual(bounded["expected_return"], bounded["upside"])
        self.assertEqual(bounded["downside_uncapped"], 0.45)
        self.assertEqual(bounded["upside_uncapped"], 0.55)
        self.assertTrue(bounded["capped"])


class NflxFrozenReconstructionTests(unittest.TestCase):
    def test_nflx_old_vs_new_triple(self):
        path = Path(".cache/reports/research/NFLX_72g2.json")
        if not path.exists():
            self.skipTest("frozen NFLX document not present")
        doc = json.loads(path.read_text())
        result = doc["results"][0] if isinstance(doc.get("results"), list) and doc["results"] else doc
        inputs = extract_valuation_inputs(result, allow_diagnostic=True)
        self.assertAlmostEqual(inputs["market_price"], 65.61, places=2)
        row = scenario_return(inputs, 5, 0.5)
        self.assertTrue(row["available"], row)
        # Hand reconstruction (diagnostic inputs):
        #   P0=65.61, V0=35.169862, band=0.35 (medium 0.30 + conditional 0.05), cap=1
        #   central (m=1.00): end=54.343677  -> ann -0.036979 (unchanged from old code)
        #   impaired (m=0.65): end=47.706033 -> ann -0.061746 (old bear fallback value)
        #   improved OLD (m=1.35, k=1): end=51.204684 -> ann -0.048370 < central (BUG)
        #   improved NEW (m=1.35, k=0.5): end=60.981321 -> ann -0.014526 (ordered)
        self.assertAlmostEqual(row["cagr_central"], -0.036979, places=6)
        self.assertAlmostEqual(row["cagr_bear"], -0.061746, places=6)
        self.assertAlmostEqual(row["cagr_bull"], -0.014526, places=6)
        self.assertAlmostEqual(math.pow(51.204684 / 65.61, 0.2) - 1.0, -0.048370, places=6)
        self.assertLess(-0.048370, row["cagr_central"])  # old bull below central
        self.assertLessEqual(row["cagr_bear"], row["cagr_central"])
        self.assertLessEqual(row["cagr_central"], row["cagr_bull"])
        scenarios = investment_return_scenarios(result, allow_diagnostic=True)
        self.assertEqual(scenarios["expected_return_annual"], row["cagr_central"])
        self.assertLessEqual(scenarios["downside_return_annual"], scenarios["expected_return_annual"])
        self.assertLessEqual(scenarios["expected_return_annual"], scenarios["upside_return_annual"])


class PayoutAndBoundsReviewTests(unittest.TestCase):
    """Milestone 7.5.6 review: approximation labelling, funded repurchases,
    contraction negative-price refusal, integrated headline carry-through."""

    def _inputs(self, **overrides):
        inputs = extract_valuation_inputs(_analysis(value_ps=100.0, price=100.0))
        inputs.update(overrides)
        return inputs

    def test_payout_row_labels_simple_addition_not_timed_irr(self):
        inputs = self._inputs(distribution_state="payer_with_forecast_evidence", dividend_yield=0.03)
        row = scenario_return(inputs, 5, 0.5)
        self.assertTrue(row["available"])
        self.assertEqual(row["distribution_timing_assumption"], "simple_addition_non_reinvested_cash_yield_not_timed_irr")
        self.assertIn("not a timed IRR", row["return_reconciliation_note"])
        self.assertTrue(any("not a timed IRR" in note for note in row["return_limitations"]))
        self.assertIn("buyback", row["return_reconciliation_note"])
        self.assertTrue(row["return_limitations"])

    def test_funded_repurchase_accretive_case(self):
        # Funded repurchase at half of intrinsic value: the share-count factor
        # (1 - b*p/v)/(1-b) is accretive; at p/v=1 it is exactly neutral.
        price_only = scenario_return(self._inputs(shares_growth_annual=None), 5, 0.0)
        neutral = scenario_return(self._inputs(shares_growth_annual=-0.02, buyback_price_to_value=1.0), 5, 0.0)
        accretive = scenario_return(self._inputs(shares_growth_annual=-0.02, buyback_price_to_value=0.5), 5, 0.0)
        self.assertTrue(price_only["available"] and neutral["available"] and accretive["available"])
        self.assertAlmostEqual(neutral["cumulative_return_central"], price_only["cumulative_return_central"], places=9)
        self.assertGreater(accretive["cumulative_return_central"], neutral["cumulative_return_central"])
        # Buyback accretion is a share-count effect, never dividend yield.
        self.assertFalse(accretive["distribution_yield_annual"])
        dilutive = scenario_return(self._inputs(shares_growth_annual=-0.02, buyback_price_to_value=1.5), 5, 0.0)
        self.assertLess(dilutive["cumulative_return_central"], neutral["cumulative_return_central"])

    def test_contraction_negative_terminal_price_refused(self):
        inputs = self._inputs(distribution_state="verified_non_payer", dividend_yield=0.0)
        # Claim drag exceeding the rolled-forward EV makes the terminal
        # intrinsic value negative; with a contraction path this must refuse.
        inputs = dict(inputs)
        model = dict(inputs["dcf_model"])
        model["claim_drag_per_share"] = (model.get("enterprise_value_per_share") or inputs["base_value_per_share"] or 0) + 50.0
        inputs["dcf_model"] = model
        row = scenario_return(inputs, 5, -0.5)
        self.assertFalse(row["available"])
        self.assertEqual(row["reason"], "negative_terminal_share_price")
        self.assertNotIn("end_price_central", row)

    def test_noi_fallback_labelling(self):
        analysis = _analysis(value_ps=100.0, price=100.0)
        # Forecast rows present but no discounting block: genuine EV rebuild is
        # unavailable and the labelled NOI-ratio approximation fallback is used.
        analysis["valuation"]["methods"][0]["calculations"].pop("discounting", None)
        inputs = extract_valuation_inputs(analysis)
        self.assertFalse(inputs["dcf_model"]["ev_rebuild_available"])
        row = scenario_return(inputs, 5, 0.5)
        self.assertEqual(row["valuation_rollforward_basis"], "noi_ratio_approximation_fallback")
        self.assertTrue(any("NOI-ratio approximation" in note for note in row["return_limitations"]))
        self.assertTrue(any("does not imply" in note for note in row["return_limitations"]))

    def test_integrated_headline_carries_bounds_and_distribution_fields(self):
        from invest.portfolio.integrated import _expected_return_summary

        assessment = {
            "issuer_id": "TST",
            "ticker": "TST",
            "expected_return_bounded": {
                "available": False,
                "expected_return": None,
                "capped": False,
                "uncapped": None,
                "cap": 0.25,
                "floor": -0.05,
                "bounds_semantics": "independent_economic_shocks_same_convergence_not_ordered_bounds",
                "bounds_inconsistent": True,
                "reason": "inconsistent_scenario_bounds",
                "downside_uncapped": -0.4,
                "upside_uncapped": 0.9,
                "distribution_state": "payer_with_forecast_evidence",
            },
            "expected_returns": {
                "available": False,
                "refusal_reason": "inconsistent_scenario_bounds",
                "bounds_semantics": "independent_economic_shocks_same_convergence_not_ordered_bounds",
                "distribution_state": "payer_with_forecast_evidence",
                "distribution_available": True,
            },
        }
        summary = _expected_return_summary([assessment], None)
        row = summary["rows"][0]
        self.assertEqual(row["refusal_reason"], "inconsistent_scenario_bounds")
        self.assertEqual(row["bounds_semantics"], "independent_economic_shocks_same_convergence_not_ordered_bounds")
        self.assertFalse(row["expected_return_capped"])
        self.assertIn("expected_return_uncapped", row)
        self.assertEqual(row["distribution_state"], "payer_with_forecast_evidence")
        self.assertTrue(row["bounds_inconsistent"])


if __name__ == "__main__":
    unittest.main()
