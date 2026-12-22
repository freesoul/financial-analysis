"""FCFF discounted cash flow valuation and input validation."""

import math
from dataclasses import dataclass

from ..errors import ModelValidationError


def validate_discount_rates(wacc: float, terminal_growth: float) -> None:
    """Validate that WACC is positive and exceeds terminal growth."""
    if wacc <= 0:
        raise ModelValidationError("WACC must be positive")
    if terminal_growth <= -1:
        raise ModelValidationError("terminal growth must be greater than -100%")
    if wacc <= terminal_growth:
        raise ModelValidationError(f"WACC ({wacc:.4f}) must be greater than terminal growth ({terminal_growth:.4f})")


@dataclass(frozen=True)
class ValuationInputs:
    """Inputs for an FCFF discounted cash flow valuation."""

    fcff_forecast: tuple[float, ...]
    terminal_growth: float
    wacc: float
    net_debt: float
    diluted_shares: float
    currency: str = "EUR"

    def validate(self) -> None:
        """Validate fields and raise a validation error on invalid input."""
        if not self.fcff_forecast:
            raise ModelValidationError("at least one explicit forecast year is required")
        for value in (
            *self.fcff_forecast,
            self.terminal_growth,
            self.wacc,
            self.net_debt,
            self.diluted_shares,
        ):
            if not math.isfinite(value):
                raise ModelValidationError("valuation inputs must be finite")
        if self.diluted_shares <= 0:
            raise ModelValidationError("diluted shares must be positive")
        validate_discount_rates(self.wacc, self.terminal_growth)


@dataclass(frozen=True)
class ValuationResult:
    """Result of an FCFF discounted cash flow valuation."""

    terminal_value: float
    pv_explicit_fcff: float
    pv_terminal_value: float
    enterprise_value: float
    equity_value: float
    value_per_share: float
    terminal_value_share: float
    currency: str

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "terminal_value": self.terminal_value,
            "pv_explicit_fcff": self.pv_explicit_fcff,
            "pv_terminal_value": self.pv_terminal_value,
            "enterprise_value": self.enterprise_value,
            "equity_value": self.equity_value,
            "value_per_share": self.value_per_share,
            "terminal_value_share": self.terminal_value_share,
            "currency": self.currency,
        }


def value_fcff(inputs: ValuationInputs) -> ValuationResult:
    """Run the FCFF discounted cash flow valuation."""
    inputs.validate()
    discount_factors = [(1.0 + inputs.wacc) ** year for year in range(1, len(inputs.fcff_forecast) + 1)]
    pv_explicit = math.fsum(fcff / factor for fcff, factor in zip(inputs.fcff_forecast, discount_factors, strict=False))
    final_fcff = inputs.fcff_forecast[-1]
    terminal_value = final_fcff * (1.0 + inputs.terminal_growth) / (inputs.wacc - inputs.terminal_growth)
    pv_terminal = terminal_value / discount_factors[-1]
    enterprise_value = pv_explicit + pv_terminal
    equity_value = enterprise_value - inputs.net_debt
    value_per_share = equity_value / inputs.diluted_shares
    return ValuationResult(
        terminal_value=terminal_value,
        pv_explicit_fcff=pv_explicit,
        pv_terminal_value=pv_terminal,
        enterprise_value=enterprise_value,
        equity_value=equity_value,
        value_per_share=value_per_share,
        terminal_value_share=pv_terminal / enterprise_value if enterprise_value != 0 else 0.0,
        currency=inputs.currency,
    )
