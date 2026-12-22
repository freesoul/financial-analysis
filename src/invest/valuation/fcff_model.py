"""Initial consolidated FCFF cash-flow model with real-issuer checks."""

import math
from dataclasses import dataclass, replace

from ..errors import ModelValidationError
from .dcf import validate_discount_rates

REQUIRED_ACTUAL_FIELDS = (
    "revenue",
    "operating_income",
    "pretax_income",
    "cash_taxes",
    "depreciation_amortization",
    "capex",
    "nwc_change",
    "operating_cash_flow",
    "interest_expense",
    "nonoperating_income",
    "total_debt",
    "cash_and_investments",
    "diluted_shares",
)


@dataclass(frozen=True)
class ConsolidatedActuals:
    """Verified actual drivers for one fiscal period."""

    period_label: str
    currency: str
    revenue: float | None = None
    operating_income: float | None = None
    pretax_income: float | None = None
    cash_taxes: float | None = None
    depreciation_amortization: float | None = None
    capex: float | None = None
    nwc_change: float | None = None
    operating_cash_flow: float | None = None
    interest_expense: float | None = None
    nonoperating_income: float | None = None
    total_debt: float | None = None
    cash_and_investments: float | None = None
    diluted_shares: float | None = None
    source_filing: str = ""

    def validate(self) -> None:
        """Check required fields and value ranges, naming any missing inputs."""
        missing = []
        for field_name in REQUIRED_ACTUAL_FIELDS:
            value = getattr(self, field_name)
            if value is None or not math.isfinite(float(value)):
                missing.append(field_name)
        if missing:
            raise ModelValidationError("missing or invalid actual inputs: " + ", ".join(missing))
        if self.revenue <= 0:
            raise ModelValidationError("actual revenue must be positive")
        if self.diluted_shares <= 0:
            raise ModelValidationError("diluted shares must be positive")
        if self.pretax_income <= 0:
            raise ModelValidationError("pretax income must be positive for tax rate")


@dataclass(frozen=True)
class ForecastAssumptions:
    """Explicit forecast drivers and discount rates for consolidated FCFF."""

    scenario: str
    currency: str
    revenue_growth: tuple[float, ...] | None = None
    ebit_margin: tuple[float, ...] | None = None
    cash_tax_rate: float | None = None
    dep_amort_pct_revenue: float | None = None
    capex_pct_revenue: float | None = None
    nwc_pct_incremental_revenue: float | None = None
    wacc: float | None = None
    terminal_growth: float | None = None
    net_debt: float | None = None
    diluted_shares: float | None = None
    rationale: str = ""

    def _validate_presence(self) -> None:
        required = (
            "revenue_growth",
            "ebit_margin",
            "cash_tax_rate",
            "dep_amort_pct_revenue",
            "capex_pct_revenue",
            "nwc_pct_incremental_revenue",
            "wacc",
            "terminal_growth",
            "net_debt",
            "diluted_shares",
        )
        missing = [name for name in required if getattr(self, name) is None]
        if missing:
            raise ModelValidationError("missing forecast assumptions: " + ", ".join(missing))

    def _validate_paths(self) -> None:
        if not self.revenue_growth or not self.ebit_margin:
            raise ModelValidationError("forecast horizon cannot be empty")
        if len(self.revenue_growth) != len(self.ebit_margin):
            raise ModelValidationError("revenue growth and margin paths must have equal length")
        for growth in self.revenue_growth:
            if growth <= -1:
                raise ModelValidationError("revenue growth must be greater than -100%")
        for margin in self.ebit_margin:
            if not 0 < margin <= 1:
                raise ModelValidationError("EBIT margin must be between 0 and 100%")

    def _validate_ranges(self) -> None:
        values = (
            *self.revenue_growth,
            *self.ebit_margin,
            self.cash_tax_rate,
            self.dep_amort_pct_revenue,
            self.capex_pct_revenue,
            self.nwc_pct_incremental_revenue,
            self.wacc,
            self.terminal_growth,
            self.net_debt,
            self.diluted_shares,
        )
        if any(value is None or not math.isfinite(float(value)) for value in values):
            raise ModelValidationError("forecast inputs must be finite")
        if not 0 <= self.cash_tax_rate <= 1:
            raise ModelValidationError("cash tax rate must be between 0 and 100%")
        for name in (
            "dep_amort_pct_revenue",
            "capex_pct_revenue",
            "nwc_pct_incremental_revenue",
        ):
            if getattr(self, name) < 0:
                raise ModelValidationError(f"{name} cannot be negative")
        if self.diluted_shares <= 0:
            raise ModelValidationError("diluted shares must be positive")
        validate_discount_rates(self.wacc, self.terminal_growth)

    def validate(self) -> None:
        """Validate forecast assumptions and reject missing or incoherent inputs."""
        self._validate_presence()
        self._validate_paths()
        self._validate_ranges()


def actual_cash_flow_drivers(actuals: ConsolidatedActuals) -> dict:
    """Build and reconcile FY actual FCFF from NOPAT drivers and reported OCF."""
    actuals.validate()
    tax_rate = float(actuals.cash_taxes) / float(actuals.pretax_income)
    nopat = float(actuals.operating_income) * (1.0 - tax_rate)
    fcff_drivers = nopat + float(actuals.depreciation_amortization) - float(actuals.capex) - float(actuals.nwc_change)
    after_tax_interest = float(actuals.interest_expense) * (1.0 - tax_rate)
    after_tax_nonoperating = float(actuals.nonoperating_income) * (1.0 - tax_rate)
    fcff_ocf = float(actuals.operating_cash_flow) + after_tax_interest - after_tax_nonoperating - float(actuals.capex)
    difference = fcff_drivers - fcff_ocf
    tolerance = max(1.0, abs(fcff_ocf) * 0.05)
    passed = abs(difference) <= tolerance
    return {
        "cash_tax_rate": tax_rate,
        "nopat": nopat,
        "depreciation_amortization": float(actuals.depreciation_amortization),
        "capex": float(actuals.capex),
        "nwc_change": float(actuals.nwc_change),
        "fcff_drivers": fcff_drivers,
        "fcff_ocf_bridge": fcff_ocf,
        "reported_operating_cash_flow": float(actuals.operating_cash_flow),
        "difference": difference,
        "tolerance": tolerance,
        "status": "passed" if passed else "quarantined",
        "passed": passed,
        "net_debt": float(actuals.total_debt) - float(actuals.cash_and_investments),
        "check_message": (
            "FCFF from NOPAT drivers reconciles to OCF-based FCFF within 5% tolerance"
            if passed
            else "Material difference between FCFF drivers and reported OCF bridge"
        ),
    }


def run_consolidated_fcff(
    actuals: ConsolidatedActuals,
    assumptions: ForecastAssumptions,
) -> dict:
    """Run a consolidated FCFF forecast and return values, checks and drivers."""
    actuals.validate()
    assumptions.validate()
    bridge = actual_cash_flow_drivers(actuals)
    revenue = float(actuals.revenue)
    tax_rate = float(assumptions.cash_tax_rate)
    wacc = float(assumptions.wacc)
    terminal_growth = float(assumptions.terminal_growth)
    rows = []
    for year, (growth, margin) in enumerate(
        zip(assumptions.revenue_growth, assumptions.ebit_margin, strict=False), start=1
    ):
        previous_revenue = revenue
        revenue = revenue * (1.0 + growth)
        ebit = revenue * margin
        nopat = ebit * (1.0 - tax_rate)
        depreciation_amortization = revenue * float(assumptions.dep_amort_pct_revenue)
        capex = revenue * float(assumptions.capex_pct_revenue)
        nwc_change = (revenue - previous_revenue) * float(assumptions.nwc_pct_incremental_revenue)
        fcff = nopat + depreciation_amortization - capex - nwc_change
        discount_factor = 1.0 / ((1.0 + wacc) ** year)
        pv_fcff = fcff * discount_factor
        rows.append(
            {
                "year": year,
                "revenue_growth": growth,
                "ebit_margin": margin,
                "revenue": revenue,
                "ebit": ebit,
                "nopat": nopat,
                "depreciation_amortization": depreciation_amortization,
                "capex": capex,
                "nwc_change": nwc_change,
                "fcff": fcff,
                "discount_factor": discount_factor,
                "pv_fcff": pv_fcff,
            }
        )
    final_fcff = rows[-1]["fcff"]
    if final_fcff <= 0:
        raise ModelValidationError("terminal FCFF must be positive for this template")
    terminal_value = final_fcff * (1.0 + terminal_growth) / (wacc - terminal_growth)
    final_discount = 1.0 / ((1.0 + wacc) ** len(rows))
    pv_terminal_value = terminal_value * final_discount
    pv_explicit = sum(row["pv_fcff"] for row in rows)
    enterprise_value = pv_explicit + pv_terminal_value
    net_debt = float(assumptions.net_debt)
    equity_value = enterprise_value - net_debt
    per_share = equity_value / float(assumptions.diluted_shares)
    terminal_share = pv_terminal_value / enterprise_value if enterprise_value else 0.0
    checks = [
        {
            "name": "wacc_above_terminal_growth",
            "status": "passed",
            "passed": True,
            "message": f"WACC {wacc:.2%} exceeds terminal growth {terminal_growth:.2%}",
        },
        {
            "name": "forecast_fcff_positive",
            "status": "passed" if all(row["fcff"] > 0 for row in rows) else "quarantined",
            "passed": all(row["fcff"] > 0 for row in rows),
            "message": "Forecast FCFF must remain positive in the base explicit horizon",
        },
        {
            "name": "actual_fcff_bridge",
            "status": bridge["status"],
            "passed": bridge["passed"],
            "difference": bridge["difference"],
            "tolerance": bridge["tolerance"],
            "message": bridge["check_message"],
        },
    ]
    return {
        "scenario": assumptions.scenario,
        "currency": assumptions.currency,
        "unit": f"{assumptions.currency}_m",
        "actual_period": actuals.period_label,
        "source_filing": actuals.source_filing,
        "actual_bridge": bridge,
        "forecast_rows": rows,
        "terminal_value": terminal_value,
        "pv_explicit_fcff": pv_explicit,
        "pv_terminal_value": pv_terminal_value,
        "enterprise_value": enterprise_value,
        "net_debt": net_debt,
        "equity_value": equity_value,
        "diluted_shares": float(assumptions.diluted_shares),
        "value_per_share": per_share,
        "terminal_value_share": terminal_share,
        "checks": checks,
        "assumption_rationale": assumptions.rationale,
    }


def sensitivity_grid(
    actuals: ConsolidatedActuals,
    assumptions: ForecastAssumptions,
    wacc_values: tuple[float, ...] = (0.08, 0.09, 0.10),
    growth_values: tuple[float, ...] = (0.02, 0.03, 0.04),
) -> list[dict]:
    """Compute a two-way WACC and terminal-growth per-share sensitivity table."""
    rows = []
    for wacc in wacc_values:
        for growth in growth_values:
            if wacc <= growth:
                continue
            variant = replace(assumptions, wacc=wacc, terminal_growth=growth)
            result = run_consolidated_fcff(actuals, variant)
            rows.append(
                {
                    "wacc": wacc,
                    "terminal_growth": growth,
                    "value_per_share": result["value_per_share"],
                    "terminal_value_share": result["terminal_value_share"],
                }
            )
    return rows
