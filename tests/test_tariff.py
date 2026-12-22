"""Tests for tariff overlays."""

import unittest

from invest.errors import ModelValidationError, UnitMismatchError
from invest.units import Quantity
from invest.valuation.dcf import ValuationInputs, value_fcff
from invest.valuation.tariff import DutyExposure, annual_ebit_loss, temporary_duty_impact


class TariffTests(unittest.TestCase):
    """Tests for temporary duty overlays."""

    def setUp(self):
        self.base = value_fcff(ValuationInputs((92.0, 96.0), 0.03, 0.09, 200.0, 200.0))
        self.exposure = DutyExposure(
            customs_value=1000.0,
            recovery_rate=0.60,
            tax_rate=0.25,
        )

    def test_five_percentage_point_duty_one_and_three_year_costs(self):
        result = temporary_duty_impact(
            self.base,
            self.exposure,
            Quantity(0.05, "fraction"),
            wacc=0.09,
            diluted_shares=200.0,
            duration_years=1,
        )
        self.assertAlmostEqual(result.annual_ebit_loss, 20.0, places=9)
        self.assertAlmostEqual(result.annual_after_tax_cash_cost, 15.0, places=9)
        self.assertAlmostEqual(result.one_year_impact_per_share, 0.068807, places=6)
        self.assertAlmostEqual(result.three_year_impact_per_share, 0.189847, places=6)
        self.assertAlmostEqual(result.value_per_share, 6.692661, places=6)
        self.assertAlmostEqual(result.terminal_value_unchanged, self.base.terminal_value)

    def test_remove_duty_in_year_two_leaves_only_first_year_cost(self):
        one_year = temporary_duty_impact(
            self.base,
            self.exposure,
            Quantity(0.05, "fraction"),
            wacc=0.09,
            diluted_shares=200.0,
            duration_years=1,
        )
        self.assertEqual(one_year.duration_years, 1)
        self.assertAlmostEqual(one_year.impact_per_share, one_year.one_year_impact_per_share)
        self.assertAlmostEqual(one_year.pv_cost, 15.0 / 1.09, places=9)

    def test_full_recovery_with_fixed_volume_removes_direct_cost(self):
        full_recovery = DutyExposure(
            customs_value=1000.0,
            recovery_rate=1.0,
            tax_rate=0.25,
        )
        result = temporary_duty_impact(
            self.base,
            full_recovery,
            Quantity(0.05, "fraction"),
            wacc=0.09,
            diluted_shares=200.0,
            duration_years=3,
        )
        self.assertAlmostEqual(result.annual_ebit_loss, 0.0, places=12)
        self.assertAlmostEqual(result.impact_per_share, 0.0, places=12)
        self.assertAlmostEqual(result.value_per_share, self.base.value_per_share, places=12)

    def test_demand_decline_restores_loss_when_duty_fully_recovered(self):
        demand_hit = DutyExposure(
            customs_value=1000.0,
            recovery_rate=1.0,
            tax_rate=0.25,
            baseline_ebit=100.0,
            volume_decline_rate=0.10,
        )
        result = temporary_duty_impact(
            self.base,
            demand_hit,
            Quantity(0.05, "fraction"),
            wacc=0.09,
            diluted_shares=200.0,
            duration_years=1,
        )
        self.assertAlmostEqual(result.annual_ebit_loss, 10.0, places=9)
        self.assertAlmostEqual(result.annual_after_tax_cash_cost, 7.5, places=9)
        self.assertGreater(result.impact_per_share, 0.0)
        self.assertAlmostEqual(result.impact_per_share, 7.5 / 1.09 / 200.0, places=9)

    def test_duty_is_temporary_and_never_a_terminal_haircut(self):
        result = temporary_duty_impact(
            self.base,
            self.exposure,
            Quantity(0.05, "fraction"),
            wacc=0.09,
            diluted_shares=200.0,
            duration_years=3,
        )
        self.assertAlmostEqual(result.terminal_value_unchanged, 1648.0, places=6)
        self.assertAlmostEqual(
            self.base.value_per_share - result.value_per_share,
            result.pv_cost / 200.0,
            places=9,
        )
        self.assertAlmostEqual(
            result.pv_cost,
            15.0 / 1.09 + 15.0 / 1.09**2 + 15.0 / 1.09**3,
            places=9,
        )

    def test_inconsistent_units_are_rejected(self):
        with self.assertRaises(UnitMismatchError):
            annual_ebit_loss(self.exposure, Quantity(5.0, "EUR_m"))

    def test_invalid_exposure_ranges_are_rejected(self):
        with self.assertRaises(ModelValidationError):
            DutyExposure(1000.0, 1.2, 0.25).validate()
        with self.assertRaises(ModelValidationError):
            DutyExposure(1000.0, 0.6, -0.1).validate()


if __name__ == "__main__":
    unittest.main()
