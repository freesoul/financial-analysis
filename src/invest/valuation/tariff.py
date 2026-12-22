"""Temporary tariff cost overlay and demand response calculations."""

import math
from dataclasses import dataclass

from ..errors import ModelValidationError
from ..units import Quantity
from .dcf import ValuationResult
from .graph import CalculationGraph


@dataclass(frozen=True)
class DutyExposure:
    """Inputs for a temporary tariff cost overlay."""

    customs_value: float
    recovery_rate: float
    tax_rate: float
    baseline_ebit: float = 0.0
    volume_decline_rate: float = 0.0
    currency: str = "EUR"

    def validate(self) -> None:
        """Validate fields and raise a validation error on invalid input."""
        for value in (
            self.customs_value,
            self.recovery_rate,
            self.tax_rate,
            self.baseline_ebit,
            self.volume_decline_rate,
        ):
            if not math.isfinite(value):
                raise ModelValidationError("duty exposure inputs must be finite")
        if self.customs_value < 0:
            raise ModelValidationError("customs value cannot be negative")
        if not 0.0 <= self.recovery_rate <= 1.0:
            raise ModelValidationError("recovery rate must be between 0 and 1")
        if not 0.0 <= self.tax_rate <= 1.0:
            raise ModelValidationError("tax rate must be between 0 and 1")
        if self.baseline_ebit < 0:
            raise ModelValidationError("baseline EBIT cannot be negative")
        if not 0.0 <= self.volume_decline_rate <= 1.0:
            raise ModelValidationError("volume decline rate must be between 0 and 1")


def annual_ebit_loss(exposure: DutyExposure, duty_rate: Quantity) -> Quantity:
    """Compute annual pre-tax EBIT loss from tariff exposure."""
    exposure.validate()
    graph = CalculationGraph()
    graph.add_input("duty_rate", duty_rate, expected_unit="fraction")
    graph.add_input("customs_value", Quantity(exposure.customs_value, f"{exposure.currency}_m"))
    graph.add_input("recovery_rate", Quantity(exposure.recovery_rate, "fraction"))
    graph.add_input("baseline_ebit", Quantity(exposure.baseline_ebit, f"{exposure.currency}_m"))
    graph.add_input("volume_decline_rate", Quantity(exposure.volume_decline_rate, "fraction"))
    graph.add_node(
        "absorbed_rate",
        "fraction",
        ("recovery_rate",),
        lambda deps: Quantity(1.0 - deps["recovery_rate"].value, "fraction"),
    )
    graph.add_node(
        "direct_ebit_loss",
        f"{exposure.currency}_m",
        ("customs_value", "duty_rate", "absorbed_rate"),
        lambda deps: Quantity(
            deps["customs_value"].value * deps["duty_rate"].value * deps["absorbed_rate"].value,
            f"{exposure.currency}_m",
        ),
    )
    graph.add_node(
        "demand_ebit_loss",
        f"{exposure.currency}_m",
        ("baseline_ebit", "volume_decline_rate"),
        lambda deps: Quantity(
            deps["baseline_ebit"].value * deps["volume_decline_rate"].value,
            f"{exposure.currency}_m",
        ),
    )
    graph.add_node(
        "annual_ebit_loss",
        f"{exposure.currency}_m",
        ("direct_ebit_loss", "demand_ebit_loss"),
        lambda deps: Quantity(
            deps["direct_ebit_loss"].value + deps["demand_ebit_loss"].value,
            f"{exposure.currency}_m",
        ),
    )
    return graph.evaluate()["annual_ebit_loss"]


def temporary_cost_per_share(
    annual_after_tax_cash_cost: float,
    wacc: float,
    diluted_shares: float,
    years: int,
) -> float:
    """Discount a temporary annual cost to a per-share present value."""
    if not math.isfinite(annual_after_tax_cash_cost) or annual_after_tax_cash_cost < 0:
        raise ModelValidationError("annual after-tax cash cost cannot be negative")
    if wacc <= 0:
        raise ModelValidationError("WACC must be positive")
    if diluted_shares <= 0:
        raise ModelValidationError("diluted shares must be positive")
    if not isinstance(years, int) or years < 0:
        raise ModelValidationError("temporary cost duration must be a non-negative integer")
    present_value = math.fsum(annual_after_tax_cash_cost / ((1.0 + wacc) ** year) for year in range(1, years + 1))
    return present_value / diluted_shares


@dataclass(frozen=True)
class TemporaryDutyResult:
    """Result of a temporary tariff cost overlay."""

    annual_ebit_loss: float
    annual_after_tax_cash_cost: float
    duration_years: int
    pv_cost: float
    impact_per_share: float
    value_per_share: float
    one_year_impact_per_share: float
    three_year_impact_per_share: float
    terminal_value_unchanged: float
    currency: str

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "annual_ebit_loss": self.annual_ebit_loss,
            "annual_after_tax_cash_cost": self.annual_after_tax_cash_cost,
            "duration_years": self.duration_years,
            "pv_cost": self.pv_cost,
            "impact_per_share": self.impact_per_share,
            "value_per_share": self.value_per_share,
            "one_year_impact_per_share": self.one_year_impact_per_share,
            "three_year_impact_per_share": self.three_year_impact_per_share,
            "terminal_value_unchanged": self.terminal_value_unchanged,
            "currency": self.currency,
        }


def temporary_duty_impact(
    base: ValuationResult,
    exposure: DutyExposure,
    duty_rate: Quantity,
    wacc: float,
    diluted_shares: float,
    duration_years: int,
) -> TemporaryDutyResult:
    """Compute the per-share impact of a temporary duty overlay."""
    ebit_loss = annual_ebit_loss(exposure, duty_rate)
    if ebit_loss.unit != f"{base.currency}_m":
        raise ModelValidationError(f"currency mismatch: exposure in {ebit_loss.unit}, valuation in {base.currency}")
    annual_after_tax = ebit_loss.value * (1.0 - exposure.tax_rate)
    impact = temporary_cost_per_share(annual_after_tax, wacc, diluted_shares, duration_years)
    pv_cost = impact * diluted_shares
    one_year = temporary_cost_per_share(annual_after_tax, wacc, diluted_shares, 1)
    three_year = temporary_cost_per_share(annual_after_tax, wacc, diluted_shares, 3)
    return TemporaryDutyResult(
        annual_ebit_loss=ebit_loss.value,
        annual_after_tax_cash_cost=annual_after_tax,
        duration_years=duration_years,
        pv_cost=pv_cost,
        impact_per_share=impact,
        value_per_share=base.value_per_share - impact,
        one_year_impact_per_share=one_year,
        three_year_impact_per_share=three_year,
        terminal_value_unchanged=base.terminal_value,
        currency=base.currency,
    )
