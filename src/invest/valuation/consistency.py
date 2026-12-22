"""Economic and accounting consistency checks for valuation forecasts and bridges."""

from __future__ import annotations


def _issue(checks: list[dict], name: str, passed: bool, message: str, *, severity: str = "error", details: dict | None = None) -> None:
    checks.append(
        {
            "name": name,
            "status": "passed" if passed else severity,
            "passed": bool(passed),
            "severity": "info" if passed else severity,
            "message": message,
            **(details or {}),
        }
    )


def check_revenue_growth_vs_capacity(
    revenue_growth: list[float],
    *,
    capacity_growth: list[float] | None = None,
    demand_growth: list[float] | None = None,
    utilization: list[float] | None = None,
    price_mix_growth: list[float] | None = None,
) -> list[dict]:
    """Validate revenue growth against capacity, utilization, demand and price/mix evidence."""
    checks: list[dict] = []
    horizon = len(revenue_growth)
    for year, growth in enumerate(revenue_growth, start=1):
        if growth < -1:
            _issue(checks, f"revenue_growth_valid_y{year}", False, "Revenue growth must be greater than -100%", details={"growth": growth})
        if capacity_growth is not None and demand_growth is not None:
            allowed = max(capacity_growth[year - 1], demand_growth[year - 1]) + (price_mix_growth[year - 1] if price_mix_growth else 0.0)
            headroom = max(0.0, 0.95 - utilization[year - 1]) if utilization else 0.0
            _issue(
                checks,
                f"revenue_growth_vs_capacity_y{year}",
                growth <= allowed + headroom + 0.01,
                f"Year {year} revenue growth {growth:.2%} exceeds capacity/demand/price support {allowed:.2%} plus utilization headroom {headroom:.2%}"
                if growth > allowed + headroom + 0.01
                else f"Year {year} revenue growth is supported by capacity/demand/price assumptions",
                severity="warning",
                details={"growth": growth, "supported": allowed + headroom},
            )
        elif capacity_growth is not None:
            _issue(
                checks,
                f"revenue_growth_vs_capacity_y{year}",
                growth <= capacity_growth[year - 1] + (price_mix_growth[year - 1] if price_mix_growth else 0.0) + 0.01,
                f"Year {year} revenue growth {growth:.2%} versus capacity growth {capacity_growth[year - 1]:.2%}",
                severity="warning",
                details={"growth": growth, "capacity_growth": capacity_growth[year - 1]},
            )
        elif demand_growth is not None:
            _issue(
                checks,
                f"revenue_growth_vs_demand_y{year}",
                growth <= demand_growth[year - 1] + (price_mix_growth[year - 1] if price_mix_growth else 0.0) + 0.01,
                f"Year {year} revenue growth {growth:.2%} versus demand growth {demand_growth[year - 1]:.2%}",
                severity="warning",
                details={"growth": growth, "demand_growth": demand_growth[year - 1]},
            )
    if capacity_growth is None and demand_growth is None:
        _issue(checks, "capacity_demand_data", False, "Capacity/demand constraints not supplied; revenue growth not independently constrained", severity="warning")
    if len(revenue_growth) != horizon:
        _issue(checks, "revenue_growth_shape", False, "Invalid revenue growth path")
    return checks


def check_margin_conditions(
    margins: list[float],
    historical_margins: list[float] | None = None,
    *,
    competitive_pressure: bool = False,
    max_improvement_without_rationale_pp: float = 5.0,
    rationale_provided: bool = False,
) -> list[dict]:
    """Check EBIT margin paths against history and competitive conditions."""
    checks: list[dict] = []
    for year, margin in enumerate(margins, start=1):
        _issue(checks, f"margin_range_y{year}", 0 < margin <= 1, f"Year {year} EBIT margin {margin:.2%} must be within (0, 100%]", details={"margin": margin})
    if historical_margins:
        anchor = historical_margins[-1]
        for year, margin in enumerate(margins, start=1):
            improvement_pp = (margin - anchor) * 100.0
            threshold = max_improvement_without_rationale_pp * year
            _issue(
                checks,
                f"margin_vs_history_y{year}",
                improvement_pp <= threshold or rationale_provided,
                f"Year {year} margin {margin:.2%} is {improvement_pp:+.1f}pp versus latest historical {anchor:.2%}"
                + (" without explicit rationale" if improvement_pp > threshold and not rationale_provided else ""),
                severity="warning",
                details={"margin": margin, "historical_anchor": anchor, "improvement_pp": improvement_pp},
            )
    if competitive_pressure and margins and margins[-1] > (historical_margins[-1] if historical_margins else margins[0]) + 0.02 and not rationale_provided:
        _issue(checks, "competitive_pressure_margin", False, "Margins expand materially while competitive pressure is flagged without rationale", severity="warning")
    return checks


def check_reinvestment_and_roic(
    rows: list[dict],
    *,
    terminal_growth: float,
    terminal_roic: float,
    incremental_roic: float | None = None,
    tolerance: float = 0.10,
) -> list[dict]:
    """Validate reinvestment versus growth and incremental/terminal ROIC consistency."""
    checks: list[dict] = []
    if not rows:
        _issue(checks, "reinvestment_rows", False, "Forecast rows are required")
        return checks
    for row in rows:
        year = row.get("year", "?")
        nopat = float(row.get("nopat", 0.0))
        if nopat <= 0:
            _issue(checks, f"reinvestment_nopat_y{year}", False, f"Year {year} NOPAT is non-positive; ROIC consistency cannot be assessed without loss handling", severity="warning")
            continue
        reinvestment = float(row.get("capex", 0.0)) - float(row.get("depreciation_amortization", 0.0)) + float(row.get("nwc_change", 0.0))
        rate = reinvestment / nopat
        row["reinvestment_rate"] = rate
        if row.get("revenue") and row.get("previous_revenue"):
            revenue_growth = float(row["revenue"]) / float(row["previous_revenue"]) - 1.0
            implied_roic = revenue_growth / rate if rate > 1e-9 else None
            row["implied_incremental_roic"] = implied_roic
            if incremental_roic is not None and implied_roic is not None:
                _issue(
                    checks,
                    f"reinvestment_growth_vs_roic_y{year}",
                    abs(implied_roic - incremental_roic) <= max(tolerance, abs(incremental_roic) * 0.25),
                    f"Year {year} implied incremental ROIC {implied_roic:.2%} versus stated incremental ROIC {incremental_roic:.2%}",
                    severity="warning",
                    details={"implied_roic": implied_roic, "stated_incremental_roic": incremental_roic, "reinvestment_rate": rate},
                )
    if terminal_roic <= 0:
        _issue(checks, "terminal_roic_positive", False, "Terminal ROIC must be positive", details={"terminal_roic": terminal_roic})
    else:
        required_terminal_reinvestment = terminal_growth / terminal_roic
        _issue(
            checks,
            "terminal_growth_vs_terminal_roic",
            terminal_growth <= terminal_roic,
            f"Terminal growth {terminal_growth:.2%} must not exceed terminal ROIC {terminal_roic:.2%} in the long run",
            details={"required_terminal_reinvestment_rate": required_terminal_reinvestment},
        )
        _issue(
            checks,
            "terminal_reinvestment_rate_valid",
            0.0 <= required_terminal_reinvestment < 1.0,
            f"Terminal reinvestment rate {required_terminal_reinvestment:.2%} must be between 0 and 100%",
            details={"required_terminal_reinvestment_rate": required_terminal_reinvestment},
        )
    return checks


def check_depreciation_capex(rows: list[dict], *, tolerance_ratio: float = 5.0) -> list[dict]:
    """Check D&A versus capital expenditure consistency."""
    checks: list[dict] = []
    for row in rows:
        year = row.get("year", "?")
        da = float(row.get("depreciation_amortization", 0.0))
        capex = float(row.get("capex", 0.0))
        if capex < 0 or da < 0:
            _issue(checks, f"da_capex_nonnegative_y{year}", False, "D&A and capex cannot be negative")
            continue
        if da > 0 and capex / da > tolerance_ratio:
            _issue(
                checks,
                f"capex_da_ratio_y{year}",
                False,
                f"Capex/D&A ratio {capex / da:.1f}x exceeds {tolerance_ratio:.1f}x without explanation",
                severity="warning",
                details={"capex": capex, "da": da},
            )
        if capex == 0 and da > 0 and float(row.get("revenue", 0.0)) > 0:
            _issue(checks, f"capex_zero_y{year}", False, "Positive D&A with zero capex may be unsustainable", severity="warning", details={"da": da})
    return checks


def check_working_capital(rows: list[dict], *, nwc_pct_incremental_revenue: float | None = None, tolerance: float = 0.02) -> list[dict]:
    """Validate working-capital changes against incremental revenue assumptions."""
    checks: list[dict] = []
    for row in rows:
        year = row.get("year", "?")
        if "previous_revenue" in row and row.get("revenue") and nwc_pct_incremental_revenue is not None:
            expected = (float(row["revenue"]) - float(row["previous_revenue"])) * nwc_pct_incremental_revenue
            actual = float(row.get("nwc_change", 0.0))
            _issue(
                checks,
                f"nwc_vs_incremental_revenue_y{year}",
                abs(actual - expected) <= max(1.0, abs(expected) * tolerance),
                f"Year {year} ΔNWC {actual:.2f} versus incremental-revenue rule {expected:.2f}",
                severity="warning",
                details={"nwc_change": actual, "expected": expected},
            )
    return checks


def check_cash_taxes(
    rows: list[dict],
    *,
    statutory_tax_rate: float | None = None,
    loss_carryforward_used: bool = False,
) -> list[dict]:
    """Validate cash tax rates, loss usage and tax basis consistency."""
    checks: list[dict] = []
    for row in rows:
        year = row.get("year", "?")
        rate = row.get("cash_tax_rate")
        ebit = float(row.get("ebit", 0.0))
        if rate is not None and not 0 <= float(rate) <= 1:
            _issue(checks, f"cash_tax_rate_range_y{year}", False, "Cash tax rate must be between 0 and 100%")
        if ebit < 0 and float(row.get("cash_taxes", 0.0)) < 0 and not loss_carryforward_used:
            _issue(checks, f"loss_tax_benefit_y{year}", False, "Tax benefit on losses requires explicit loss-carryforward/recognition assumption", severity="warning")
        if statutory_tax_rate is not None and rate is not None and abs(float(rate) - statutory_tax_rate) > 0.15:
            _issue(
                checks, f"cash_tax_vs_statutory_y{year}", False, f"Cash tax rate {float(rate):.2%} deviates from statutory {statutory_tax_rate:.2%} by >15pp without explanation", severity="warning"
            )
        if float(row.get("double_tax_guard_violation", 0)) > 0:
            _issue(checks, f"double_tax_guard_y{year}", False, "After-tax earnings adjustment was taxed again or applied to pre-tax EBIT")
    return checks


def check_sbc_dilution(
    *,
    sbc_amount: float,
    diluted_shares_path: list[float],
    starting_diluted_shares: float,
    sbc_added_back_to_fcff: bool,
) -> list[dict]:
    """Prevent double counting or omission of stock-based compensation and dilution."""
    checks: list[dict] = []
    if not diluted_shares_path or starting_diluted_shares <= 0:
        _issue(checks, "diluted_shares_valid", False, "Positive starting diluted shares and share path are required")
        return checks
    if any(shares < starting_diluted_shares * 0.2 for shares in diluted_shares_path):
        _issue(checks, "diluted_shares_range", False, "Diluted share path collapsed by more than 80%; verify buybacks/splits", severity="warning")
    dilution_pct = diluted_shares_path[-1] / starting_diluted_shares - 1.0
    if sbc_added_back_to_fcff and dilution_pct <= 0.0001:
        _issue(checks, "sbc_addback_without_dilution", False, "SBC added back to FCFF while diluted shares do not increase; this double counts SBC economics")
    if not sbc_added_back_to_fcff and sbc_amount > 0 and dilution_pct > 0.0001:
        _issue(checks, "dilution_charged_twice_or_sbc_omitted", False, "Diluted shares increase materially while SBC was not added back; verify treatment", severity="warning")
    if not checks:
        _issue(checks, "sbc_dilution_consistency", True, "SBC and diluted-share treatment are consistent")
    return checks


def check_buybacks_financing(
    *,
    beginning_cash: float,
    operating_cash_flow: float,
    capex: float,
    dividends: float,
    buybacks: float,
    debt_issuance: float,
    debt_repayment: float,
    ending_cash_reported_or_forecast: float,
    tolerance: float = 0.02,
) -> list[dict]:
    """Reconcile cash movement with buybacks, dividends and financing flows."""
    expected = beginning_cash + operating_cash_flow - capex - dividends - buybacks + debt_issuance - debt_repayment
    tolerance_value = max(1.0, abs(ending_cash_reported_or_forecast) * tolerance)
    passed = abs(expected - ending_cash_reported_or_forecast) <= tolerance_value
    return [
        {
            "name": "cash_buyback_financing_bridge",
            "status": "passed" if passed else "warning",
            "passed": passed,
            "severity": "info" if passed else "warning",
            "message": f"Expected ending cash {expected:.2f} versus reported/forecast {ending_cash_reported_or_forecast:.2f}",
            "expected_ending_cash": expected,
            "difference": expected - ending_cash_reported_or_forecast,
        }
    ]


def check_balance_claims(
    *,
    enterprise_value: float,
    excess_cash: float,
    nonoperating_assets: float,
    total_debt: float,
    leases: float,
    minority_interest: float,
    other_claims: float,
    equity_value: float,
    preferred_stock: float = 0.0,
    tolerance: float = 1.0,
) -> list[dict]:
    """Reconcile enterprise value to equity value net of all senior/minority/preferred claims."""
    expected_equity = enterprise_value + excess_cash + nonoperating_assets - total_debt - leases - minority_interest - preferred_stock - other_claims
    passed = abs(expected_equity - equity_value) <= max(tolerance, abs(expected_equity) * 0.002)
    return [
        {
            "name": "enterprise_to_equity_claims_bridge",
            "status": "passed" if passed else "error",
            "passed": passed,
            "severity": "info" if passed else "error",
            "message": f"EV + non-operating assets - debt/leases/minorities/preferred/other claims = {expected_equity:.3f} versus reported equity value {equity_value:.3f}",
            "expected_equity_value": expected_equity,
            "difference": expected_equity - equity_value,
        }
    ]


def check_terminal_assumptions(
    *,
    wacc: float,
    terminal_growth: float,
    terminal_roic: float | None = None,
    terminal_margin: float | None = None,
    historical_margins: list[float] | None = None,
    nominal_growth_ceiling: float | None = None,
) -> list[dict]:
    """Validate terminal growth, ROIC, mature margins and discount-rate compatibility."""
    checks: list[dict] = []
    _issue(checks, "wacc_above_growth", wacc > terminal_growth, f"WACC {wacc:.2%} must exceed terminal growth {terminal_growth:.2%}")
    if nominal_growth_ceiling is not None:
        _issue(
            checks,
            "terminal_growth_below_long_run_ceiling",
            terminal_growth <= nominal_growth_ceiling,
            f"Terminal growth {terminal_growth:.2%} should not exceed long-run nominal ceiling {nominal_growth_ceiling:.2%}",
            severity="warning",
        )
    if terminal_roic is not None and terminal_roic > 0:
        _issue(checks, "terminal_growth_le_roic", terminal_growth <= terminal_roic, f"Terminal growth {terminal_growth:.2%} cannot sustainably exceed terminal ROIC {terminal_roic:.2%}")
    if terminal_margin is not None:
        _issue(checks, "terminal_margin_range", 0 < terminal_margin <= 1, f"Terminal margin {terminal_margin:.2%} must be within (0,100%]")
        if historical_margins:
            _issue(
                checks,
                "terminal_margin_vs_history",
                terminal_margin <= max(historical_margins) + 0.05,
                f"Terminal margin {terminal_margin:.2%} materially exceeds historical range {max(historical_margins):.2%}",
                severity="warning",
            )
    return checks


def check_currency_inflation(
    *,
    cashflow_currency: str,
    discount_currency: str,
    nominally_consistent: bool,
    inflation_rate: float | None = None,
    discount_rate_is_nominal: bool | None = None,
) -> list[dict]:
    """Ensure cash-flow/discount currency and nominal/real basis are consistent."""
    checks: list[dict] = []
    _issue(checks, "currency_consistency", cashflow_currency.upper() == discount_currency.upper(), f"Cash-flow currency {cashflow_currency} must match discount-rate currency {discount_currency}")
    _issue(checks, "nominal_real_consistency", bool(nominally_consistent), "Nominal cash flows must be discounted with nominal rates and real cash flows with real rates; mixed basis is invalid")
    if inflation_rate is not None:
        _issue(checks, "inflation_plausible", -0.05 <= inflation_rate <= 0.30, f"Inflation assumption {inflation_rate:.2%} outside plausible range", severity="warning")
    if discount_rate_is_nominal is False and nominally_consistent:
        _issue(checks, "discount_basis_flag", True, "Real discount-rate flag recorded", severity="info")
    return checks
