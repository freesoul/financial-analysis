"""Canonical-factor economic mechanism reconciliation tests (Milestone 7.2G objective 2 / R1).

Financial-line equality is not economic identity. These tests pin the channel-identity contract:
overlap/double count is decided on (canonical factor, mechanism, exposure/segment, line, timing,
accounting basis), independent mechanisms on the same line are preserved, the same mechanism on
different lines is de-duplicated once, and unresolved identities disclose both treatments instead of
silently claiming a proven double-count elimination.
"""

from __future__ import annotations

import unittest

from invest.valuation.forecasting import build_fcff_forecast, dependency_adjustment_schedule
from invest.valuation.methods import reconcile_overlay_against_schedule


def _line(financial_line: str, delta: float, **extra) -> dict:
    line = {"financial_line": financial_line, "values": [float(delta)] * 5, "evidence_ids": ["E1"]}
    line.update(extra)
    return line


def _schedule(lines: dict) -> dict:
    return {"lines": lines}


def _oil_identity(**overrides) -> dict:
    identity = {
        "factor": "oil_energy",
        "mechanism": "input_cost_pass_through",
        "segment_ids": ["jet_fuel"],
        "lag_periods": 0,
        "duration_years": 5,
    }
    identity.update(overrides)
    return identity


def _oil_overlay(**channel_overrides) -> dict:
    channel = {
        "id": "oil_input_cost",
        "factor": "oil_energy",
        "mechanism": "input_cost_pass_through",
        "financial_line": "ebit",
        "segment": "jet_fuel",
        "lag_years": 0,
        "duration_years": 5,
        "accounting_basis": "pre_tax",
        "keys": ["margin_shift_y1", "margin_shift_y2"],
    }
    channel.update(channel_overrides)
    overlay = {"margin_shift_y1": -0.02, "margin_shift_y2": -0.01, "channels": [channel]}
    return overlay


class CanonicalChannelIdentityTests(unittest.TestCase):
    def test_same_line_different_mechanisms_preserved(self):
        # Macro demand growth and a researched pricing mechanism both move revenue; they are distinct
        # economic channels and must not be de-duplicated by line-name equality.
        overlay = {"revenue_growth_shift_y1": -0.03, "revenue_growth_shift_y2": -0.02}
        schedule = _schedule({"revenue": _line("revenue", -20.0, factor="corporate_membership", mechanism="pricing", segment_ids=["membership"])})
        reconciled, meta = reconcile_overlay_against_schedule(overlay, schedule)
        self.assertIn("revenue_growth_shift_y1", reconciled)
        self.assertIn("revenue_growth_shift_y2", reconciled)
        self.assertEqual(meta["double_count_status"], "no_overlap")
        self.assertEqual(meta["overlaps_resolved"], [])
        self.assertEqual(meta["unresolved_overlaps"], [])
        self.assertTrue(meta["independent_preserved"])
        self.assertFalse(meta["overlay_revenue_overlap"])
        self.assertEqual(meta["channels_dependency"][0]["mechanism"], "pricing")
        self.assertEqual(meta["channels_overlay"][0]["mechanism"], "macro_revenue_growth")

    def test_same_mechanism_different_lines_deduplicated_once(self):
        # The same oil input-cost mechanism transmits through revenue and EBIT: one economic channel,
        # therefore the overlay channel is suppressed exactly once (not twice).
        overlay = _oil_overlay()
        schedule = _schedule(
            {
                "revenue": _line("revenue", -12.0, tax_basis="pre_tax", **_oil_identity()),
                "ebit": _line("ebit", -8.0, tax_basis="pre_tax", **_oil_identity()),
            }
        )
        reconciled, meta = reconcile_overlay_against_schedule(overlay, schedule)
        self.assertNotIn("margin_shift_y1", reconciled)
        self.assertNotIn("margin_shift_y2", reconciled)
        self.assertEqual(len(meta["overlaps_resolved"]), 1)
        self.assertEqual(meta["overlaps_resolved"][0]["action"], "suppressed_overlay_channel")
        self.assertEqual(len(meta["overlaps_resolved"][0]["channels"]), 3)  # overlay + two dependency lines
        self.assertEqual(meta["double_count_status"], "resolved")
        self.assertEqual(meta["unresolved_overlaps"], [])
        self.assertTrue(meta["overlay_margin_overlap"])
        self.assertTrue(meta["dependency_material"])

    def test_distinct_factor_same_line_preserved(self):
        overlay = {
            "revenue_growth_shift_y1": -0.02,
            "channels": [
                {
                    "id": "oil_revenue",
                    "factor": "oil_energy",
                    "mechanism": "input_cost_pass_through",
                    "financial_line": "revenue",
                    "segment": "jet_fuel",
                    "lag_years": 0,
                    "duration_years": 5,
                    "accounting_basis": "pre_tax",
                    "keys": ["revenue_growth_shift_y1"],
                }
            ],
        }
        schedule = _schedule({"revenue": _line("revenue", -10.0, **_oil_identity(factor="gas_price"))})
        reconciled, meta = reconcile_overlay_against_schedule(overlay, schedule)
        self.assertIn("revenue_growth_shift_y1", reconciled)
        self.assertEqual(meta["double_count_status"], "no_overlap")
        self.assertEqual(meta["independent_preserved"][0]["reason"], "distinct_factor")

    def test_distinct_segment_same_factor_and_line_preserved(self):
        overlay = {
            "revenue_growth_shift_y1": -0.02,
            "channels": [
                {
                    "id": "oil_revenue",
                    "factor": "oil_energy",
                    "mechanism": "input_cost_pass_through",
                    "financial_line": "revenue",
                    "segment": "jet_fuel",
                    "lag_years": 0,
                    "duration_years": 5,
                    "accounting_basis": "pre_tax",
                    "keys": ["revenue_growth_shift_y1"],
                }
            ],
        }
        schedule = _schedule({"revenue": _line("revenue", -10.0, **_oil_identity(segment_ids=["marine"]))})
        reconciled, meta = reconcile_overlay_against_schedule(overlay, schedule)
        self.assertIn("revenue_growth_shift_y1", reconciled)
        self.assertEqual(meta["double_count_status"], "no_overlap")
        self.assertEqual(meta["independent_preserved"][0]["reason"], "distinct_segment")

    def test_unresolved_identity_exposes_independent_and_deduplicated_deltas(self):
        # A generic researched revenue line carries no factor/mechanism identity, so neither coincidence nor
        # independence can be proven against the macro demand channel.
        overlay = {"revenue_growth_shift_y1": -0.03, "revenue_growth_shift_y2": -0.02}
        schedule = _schedule({"revenue": _line("revenue", -20.0)})
        reconciled, meta = reconcile_overlay_against_schedule(overlay, schedule)
        self.assertEqual(meta["double_count_status"], "unresolved")
        self.assertEqual(meta["overlaps_resolved"], [])
        self.assertTrue(meta["unresolved_overlaps"])
        entry = meta["unresolved_overlaps"][0]
        self.assertEqual(entry["reason"], "insufficient_identity")
        self.assertEqual(entry["alternative_treatment"], "independent_vs_deduplicated")
        self.assertEqual(entry["conservative_treatment"], "suppressed_overlay_channel")
        self.assertAlmostEqual(entry["delta_independent"]["overlay"], -0.05)
        self.assertAlmostEqual(entry["delta_independent"]["dependency"], -20.0)
        self.assertAlmostEqual(entry["delta_deduplicated"]["overlay"], 0.0)
        self.assertAlmostEqual(entry["delta_deduplicated"]["dependency"], -20.0)
        # Conservative reconciled overlay is still returned, with the ambiguous macro channel suppressed.
        self.assertNotIn("revenue_growth_shift_y1", reconciled)
        self.assertNotEqual(meta["double_count_status"], "resolved")
        self.assertFalse(meta["channels_dependency"][0]["factor_known"])

    def test_incompatible_accounting_basis_blocks_dedup(self):
        overlay = _oil_overlay(accounting_basis="after_tax")
        schedule = _schedule({"ebit": _line("ebit", -11.0, tax_basis="pre_tax", **_oil_identity())})
        reconciled, meta = reconcile_overlay_against_schedule(overlay, schedule)
        self.assertIn("margin_shift_y1", reconciled)
        self.assertEqual(meta["overlaps_resolved"], [])
        self.assertEqual(meta["independent_preserved"][0]["reason"], "incompatible_accounting_basis")
        self.assertEqual(meta["double_count_status"], "no_overlap")

    def test_incompatible_timing_blocks_dedup(self):
        overlay = _oil_overlay()
        schedule = _schedule({"ebit": _line("ebit", -11.0, tax_basis="pre_tax", **_oil_identity(duration_years=3))})
        reconciled, meta = reconcile_overlay_against_schedule(overlay, schedule)
        self.assertIn("margin_shift_y1", reconciled)
        self.assertEqual(meta["overlaps_resolved"], [])
        self.assertEqual(meta["independent_preserved"][0]["reason"], "incompatible_timing")

    def test_opposing_signs_on_same_line_preserved(self):
        # Sign is never part of channel identity: an opposite-signed but distinct FX mechanism is retained.
        overlay = {"revenue_growth_shift_y1": 0.02}
        schedule = _schedule({"revenue": _line("revenue", -15.0, factor="eur_usd_fx", mechanism="currency_translation", segment_ids=["domestic"])})
        reconciled, meta = reconcile_overlay_against_schedule(overlay, schedule)
        self.assertEqual(reconciled["revenue_growth_shift_y1"], 0.02)
        self.assertEqual(meta["channels_dependency"][0]["delta"], -15.0)
        self.assertEqual(meta["double_count_status"], "no_overlap")

    def test_no_schedule_returns_overlay_unchanged(self):
        overlay = {"revenue_growth_shift_y1": -0.03, "margin_shift_y1": -0.02}
        reconciled, meta = reconcile_overlay_against_schedule(overlay, None)
        self.assertEqual(reconciled, overlay)
        self.assertEqual(meta["double_count_status"], "no_overlap")
        self.assertFalse(meta["dependency_material"])
        self.assertEqual(meta["channels_dependency"], [])
        for legacy_key in ("overlay_revenue_overlap", "overlay_margin_overlap", "dependency_lines", "overlap_resolution", "overlay_channels_retained", "dependency_material"):
            self.assertIn(legacy_key, meta)

    def test_scaling_is_metamorphic_and_unrelated_channel_stays_independent(self):
        small_number, small_meta = reconcile_overlay_against_schedule({"revenue_growth_shift_y1": -0.01}, _schedule({"revenue": _line("revenue", -20.0)}))
        large_number, large_meta = reconcile_overlay_against_schedule({"revenue_growth_shift_y1": -0.03}, _schedule({"revenue": _line("revenue", -20.0)}))
        self.assertEqual(small_meta["double_count_status"], large_meta["double_count_status"])
        self.assertEqual(small_meta["overlay_revenue_overlap"], large_meta["overlay_revenue_overlap"])
        self.assertAlmostEqual(large_meta["channels_overlay"][0]["delta"], 3 * small_meta["channels_overlay"][0]["delta"])
        self.assertNotIn("revenue_growth_shift_y1", small_number)
        self.assertNotIn("revenue_growth_shift_y1", large_number)

        # Adding a second, unrelated dependency channel must not suppress the independent margin overlay.
        overlay = {"revenue_growth_shift_y1": -0.02, "margin_shift_y1": -0.01}
        one_channel = reconcile_overlay_against_schedule(overlay, _schedule({"revenue": _line("revenue", -20.0)}))
        two_channels = reconcile_overlay_against_schedule(overlay, _schedule({"revenue": _line("revenue", -20.0), "capex": _line("capex", -5.0)}))
        self.assertIn("margin_shift_y1", one_channel[0])
        self.assertIn("margin_shift_y1", two_channels[0])
        self.assertIn("capex", two_channels[1]["dependency_lines"])


class IdentityPropagationScheduleTests(unittest.TestCase):
    """WP-C1: a revenue edge plus its margin-flow identity edge must count once in FCFF."""

    def _simulation(self):
        periods_rev = [{"period": p, "delta": 20.0, "low": 20.0, "high": 20.0, "baseline": 1000.0} for p in range(4)]
        periods_profit = [{"period": p, "delta": 5.0, "low": 5.0, "high": 5.0, "baseline": 250.0} for p in range(4)]
        return {
            "company_impacts": {
                "chainco": {
                    "financial_estimate_changes": {
                        "revenue": {"periods": periods_rev},
                        "operating_profit": {"periods": periods_profit},
                    },
                    "operating_driver_changes": [
                        {"node_id": "chainco.revenue", "changes": [{"period": 0, "delta": 20.0, "financial_line": "revenue"}]},
                        {"node_id": "chainco.operating_profit", "changes": [{"period": 0, "delta": 5.0, "financial_line": "operating_profit"}]},
                    ],
                    "qualitative_dependencies": [],
                }
            },
            "edge_contributions": [
                {
                    "edge_id": "factor:rev",
                    "periods": [
                        {
                            "period": p,
                            "delta_base": 20.0,
                            "delta_low": 20.0,
                            "delta_high": 20.0,
                            "cause_id": "demand_index",
                            "effect_id": "chainco.revenue",
                            "financial_line": "revenue",
                        }
                        for p in range(4)
                    ],
                },
                {
                    "edge_id": "rev:profit",
                    "periods": [
                        {
                            "period": p,
                            "delta_base": 5.0,
                            "delta_low": 5.0,
                            "delta_high": 5.0,
                            "cause_id": "chainco.revenue",
                            "effect_id": "chainco.operating_profit",
                            "financial_line": "operating_profit",
                        }
                        for p in range(4)
                    ],
                },
            ],
            "break_even": [],
            "extrapolation_events": [],
            "empirical_model_usage": [],
        }

    def test_identity_profit_line_excluded_and_margin_flow_counted_once(self):
        schedule = dependency_adjustment_schedule(self._simulation(), "chainco", horizon=5, duration_years=1, fade_years=1)
        self.assertEqual(set(schedule["lines"]), {"revenue"})
        self.assertEqual(schedule["dropped_identity_propagation_lines"], ["operating_profit"])
        exclusion = schedule["identity_propagation_exclusions"][0]
        self.assertEqual(exclusion["edge_id"], "rev:profit")
        self.assertEqual(exclusion["originating_cause_id"], "demand_index")
        self.assertEqual(exclusion["reason"], "identity_propagation_double_count_excluded")
        forecast = build_fcff_forecast(
            {"revenue": 1000.0, "operating_income": 250.0, "cash_tax_rate": 0.25, "depreciation_amortization": 50.0, "capex": 100.0},
            [],
            horizon=2,
            dependency_schedule=schedule,
        )
        # Revenue year-1 delta 80 at 25% forecast margin = 20 EBIT effect, once
        # (not 20 revenue-margin + 20 identity margin-flow).
        self.assertAlmostEqual(forecast["rows"][0]["ebit_adjustment"], 20.0)


if __name__ == "__main__":
    unittest.main()
