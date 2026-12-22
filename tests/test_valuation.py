import unittest

from invest.errors import ModelValidationError
from invest.valuation.dcf import ValuationInputs, value_fcff


class ValuationTests(unittest.TestCase):
    def setUp(self):
        self.inputs = ValuationInputs(
            fcff_forecast=(92.0, 96.0),
            terminal_growth=0.03,
            wacc=0.09,
            net_debt=200.0,
            diluted_shares=200.0,
        )

    def test_hand_checked_fcff_case(self):
        result = value_fcff(self.inputs)
        self.assertAlmostEqual(result.terminal_value, 1648.0, places=6)
        self.assertAlmostEqual(result.enterprise_value, 1552.293578, places=6)
        self.assertAlmostEqual(result.equity_value, 1352.293578, places=6)
        self.assertAlmostEqual(result.value_per_share, 6.761468, places=6)
        self.assertAlmostEqual(result.terminal_value_share, 0.894, places=3)

    def test_wacc_equal_to_growth_is_rejected(self):
        invalid = ValuationInputs(
            fcff_forecast=(92.0, 96.0),
            terminal_growth=0.09,
            wacc=0.09,
            net_debt=200.0,
            diluted_shares=200.0,
        )
        with self.assertRaises(ModelValidationError) as context:
            value_fcff(invalid)
        self.assertIn("greater than terminal growth", str(context.exception))

    def test_wacc_below_growth_is_rejected(self):
        invalid = ValuationInputs(
            fcff_forecast=(92.0,),
            terminal_growth=0.05,
            wacc=0.04,
            net_debt=0.0,
            diluted_shares=10.0,
        )
        with self.assertRaises(ModelValidationError):
            value_fcff(invalid)

    def test_empty_forecast_and_non_positive_shares_are_rejected(self):
        with self.assertRaises(ModelValidationError):
            value_fcff(
                ValuationInputs((), 0.02, 0.08, 0.0, 10.0)
            )
        with self.assertRaises(ModelValidationError):
            value_fcff(
                ValuationInputs((10.0,), 0.02, 0.08, 0.0, 0.0)
            )


if __name__ == "__main__":
    unittest.main()
