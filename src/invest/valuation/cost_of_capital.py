"""Transparent cost of equity/debt and WACC with bottom-up beta and country-risk handling."""

# pylint: disable=line-too-long,duplicate-code

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

from ..errors import ModelValidationError


def _finite(value, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ModelValidationError(f"{name} must be numeric") from exc
    if not math.isfinite(number):
        raise ModelValidationError(f"{name} must be finite")
    return number


def unlever_beta(levered_beta: float, tax_rate: float, debt_to_equity: float, debt_beta: float = 0.0) -> float:
    """Unlever equity beta using Hamada with optional debt beta."""
    beta_l = _finite(levered_beta, "levered_beta")
    tax = _finite(tax_rate, "tax_rate")
    de = _finite(debt_to_equity, "debt_to_equity")
    bd = _finite(debt_beta, "debt_beta")
    if not 0 <= tax <= 1:
        raise ModelValidationError("tax_rate must be between 0 and 1")
    if de < 0:
        raise ModelValidationError("debt_to_equity cannot be negative")
    denominator = 1.0 + (1.0 - tax) * de
    beta_u = (beta_l + bd * (1.0 - tax) * de) / denominator
    return beta_u


def relever_beta(unlevered_beta: float, tax_rate: float, debt_to_equity: float, debt_beta: float = 0.0) -> float:
    """Relever an unlevered beta to target debt-to-equity with optional debt beta."""
    beta_u = _finite(unlevered_beta, "unlevered_beta")
    tax = _finite(tax_rate, "tax_rate")
    de = _finite(debt_to_equity, "debt_to_equity")
    bd = _finite(debt_beta, "debt_beta")
    if not 0 <= tax <= 1:
        raise ModelValidationError("tax_rate must be between 0 and 1")
    if de < 0:
        raise ModelValidationError("debt_to_equity cannot be negative")
    return beta_u * (1.0 + (1.0 - tax) * de) - bd * (1.0 - tax) * de


def bottom_up_beta(
    peers: list[dict],
    *,
    target_tax_rate: float,
    target_debt_to_equity: float,
    debt_beta: float = 0.0,
    aggregate: str = "median",
) -> dict:
    """Unlever peer betas, aggregate them and relever to target capital structure."""
    if not peers:
        raise ModelValidationError("bottom_up_beta requires at least one peer")
    unlevered = []
    for peer in peers:
        beta_u = unlever_beta(peer["levered_beta"], peer.get("tax_rate", target_tax_rate), peer.get("debt_to_equity", 0.0), debt_beta=peer.get("debt_beta", 0.0))
        unlevered.append({"peer": peer.get("peer_id") or peer.get("name") or "peer", "unlevered_beta": beta_u, "source": peer.get("source", "")})
    values = [item["unlevered_beta"] for item in unlevered]
    if aggregate == "mean":
        selected = sum(values) / len(values)
    elif aggregate == "median":
        selected = statistics.median(values)
    else:
        raise ModelValidationError("aggregate must be 'median' or 'mean'")
    relevered = relever_beta(selected, target_tax_rate, target_debt_to_equity, debt_beta=debt_beta)
    warnings = []
    if len(peers) < 3:
        warnings.append("fewer_than_three_peers:low_confidence_beta")
    if max(values) - min(values) > 1.0:
        warnings.append("wide_peer_beta_dispersion")
    return {
        "peers": unlevered,
        "sample_size": len(peers),
        "aggregate": aggregate,
        "unlevered_beta": selected,
        "target_tax_rate": target_tax_rate,
        "target_debt_to_equity": target_debt_to_equity,
        "relevered_beta": relevered,
        "warnings": warnings,
    }


def weighted_country_risk_premium(exposures: dict[str, float], crp_by_country: dict[str, float]) -> dict:
    """Compute economic-exposure-weighted country risk premium; unmatched exposure is rejected."""
    if not exposures:
        raise ModelValidationError("country exposures are required")
    total = 0.0
    missing = []
    weighted = 0.0
    rows = []
    for country, share in exposures.items():
        share_value = _finite(share, f"exposure[{country}]")
        if share_value < 0:
            raise ModelValidationError("country exposure shares cannot be negative")
        if country not in crp_by_country:
            missing.append(country)
            continue
        crp = _finite(crp_by_country[country], f"crp[{country}]")
        total += share_value
        weighted += share_value * crp
        rows.append({"country": country, "exposure_share": share_value, "country_risk_premium": crp, "contribution": share_value * crp})
    if missing:
        raise ModelValidationError("missing country risk premium for exposures: " + ", ".join(sorted(missing)))
    if total <= 0:
        raise ModelValidationError("country exposure shares must sum to a positive value")
    return {
        "exposure_sum": total,
        "normalised": abs(total - 1.0) > 1e-6,
        "weighted_country_risk_premium": weighted / total,
        "rows": [{**row, "exposure_share": row["exposure_share"] / total, "contribution": row["contribution"] / total} for row in rows],
        "missing_countries": [],
    }


def cost_of_debt_from_interest(interest_expense: float, total_debt: float) -> float:
    """Derive pre-tax cost of debt from reported interest expense and total debt."""
    interest = _finite(interest_expense, "interest_expense")
    debt = _finite(total_debt, "total_debt")
    if interest < 0:
        raise ModelValidationError("interest_expense cannot be negative")
    if debt <= 0:
        raise ModelValidationError("total_debt must be positive")
    return interest / debt


def cost_of_equity(
    *,
    risk_free_rate: float,
    equity_risk_premium: float,
    beta: float,
    country_exposures: dict[str, float] | None = None,
    crp_by_country: dict[str, float] | None = None,
    size_premium: float = 0.0,
    company_specific_premium: float = 0.0,
    include_country_risk_in_discount_rate: bool = True,
    country_risk_reflected_in_cash_flows: bool = False,
) -> dict:
    """Compute CAPM cost of equity with explicit country-risk double-counting control."""
    rf = _finite(risk_free_rate, "risk_free_rate")
    erp = _finite(equity_risk_premium, "equity_risk_premium")
    beta_value = _finite(beta, "beta")
    size = _finite(size_premium, "size_premium")
    company = _finite(company_specific_premium, "company_specific_premium")
    warnings = []
    crp_result = None
    effective_crp = 0.0
    if country_exposures and crp_by_country:
        crp_result = weighted_country_risk_premium(country_exposures, crp_by_country)
        if include_country_risk_in_discount_rate and country_risk_reflected_in_cash_flows:
            raise ModelValidationError("country risk cannot be charged in both cash-flow scenarios and the discount rate")
        if include_country_risk_in_discount_rate:
            effective_crp = crp_result["weighted_country_risk_premium"]
        else:
            warnings.append("country_risk_in_cash_flows:excluded_from_discount_rate_to_avoid_double_counting")
    elif country_exposures and not crp_by_country:
        raise ModelValidationError("country_exposures supplied without country risk premiums")
    ke = rf + beta_value * erp + effective_crp + size + company
    if ke <= rf:
        warnings.append("cost_of_equity_not_above_risk_free_rate")
    return {
        "risk_free_rate": rf,
        "equity_risk_premium": erp,
        "beta": beta_value,
        "country_risk_premium_in_discount_rate": effective_crp,
        "country_risk_detail": crp_result,
        "size_premium": size,
        "company_specific_premium": company,
        "cost_of_equity": ke,
        "warnings": warnings,
    }


@dataclass(frozen=True)
class WaccInputs:
    """Inputs for WACC calculation."""

    risk_free_rate: float
    equity_risk_premium: float
    beta: float
    pre_tax_cost_of_debt: float
    tax_rate: float
    market_value_equity: float | None = None
    market_value_debt: float | None = None
    target_debt_weight: float | None = None
    target_equity_weight: float | None = None
    debt_beta: float = 0.0
    country_exposures: dict[str, float] | None = None
    crp_by_country: dict[str, float] | None = None
    size_premium: float = 0.0
    company_specific_premium: float = 0.0
    include_country_risk_in_discount_rate: bool = True
    country_risk_reflected_in_cash_flows: bool = False
    currency: str = "USD"


def calculate_wacc(inputs: WaccInputs) -> dict:
    """Compute cost of equity, after-tax cost of debt and WACC with transparent weights."""
    tax = _finite(inputs.tax_rate, "tax_rate")
    kd = _finite(inputs.pre_tax_cost_of_debt, "pre_tax_cost_of_debt")
    if not 0 <= tax <= 1:
        raise ModelValidationError("tax_rate must be between 0 and 1")
    if kd < 0:
        raise ModelValidationError("pre_tax_cost_of_debt cannot be negative")
    have_market = inputs.market_value_equity is not None and inputs.market_value_debt is not None
    have_target = inputs.target_debt_weight is not None and inputs.target_equity_weight is not None
    if not have_market and not have_target:
        raise ModelValidationError("provide market-value capital structure or target debt/equity weights")
    if have_target:
        wd = _finite(inputs.target_debt_weight, "target_debt_weight")
        we = _finite(inputs.target_equity_weight, "target_equity_weight")
        if wd < 0 or we < 0:
            raise ModelValidationError("target weights cannot be negative")
        if abs(wd + we - 1.0) > 0.02:
            raise ModelValidationError("target debt and equity weights must sum to approximately 1")
        total = wd + we
        wd, we = wd / total, we / total
        weight_basis = "target_weights"
    else:
        equity = _finite(inputs.market_value_equity, "market_value_equity")
        debt = _finite(inputs.market_value_debt, "market_value_debt")
        if equity <= 0 or debt < 0:
            raise ModelValidationError("market equity must be positive and debt non-negative")
        wd = debt / (equity + debt)
        we = equity / (equity + debt)
        weight_basis = "market_values"
    ke_result = cost_of_equity(
        risk_free_rate=inputs.risk_free_rate,
        equity_risk_premium=inputs.equity_risk_premium,
        beta=inputs.beta,
        country_exposures=inputs.country_exposures,
        crp_by_country=inputs.crp_by_country,
        size_premium=inputs.size_premium,
        company_specific_premium=inputs.company_specific_premium,
        include_country_risk_in_discount_rate=inputs.include_country_risk_in_discount_rate,
        country_risk_reflected_in_cash_flows=inputs.country_risk_reflected_in_cash_flows,
    )
    ke = ke_result["cost_of_equity"]
    kd_after_tax = kd * (1.0 - tax)
    wacc = we * ke + wd * kd_after_tax
    warnings = list(ke_result["warnings"])
    if wacc <= 0:
        warnings.append("non_positive_wacc_check_inputs")
    return {
        "currency": inputs.currency,
        "weight_basis": weight_basis,
        "equity_weight": we,
        "debt_weight": wd,
        "cost_of_equity_inputs": ke_result,
        "cost_of_equity": ke,
        "pre_tax_cost_of_debt": kd,
        "after_tax_cost_of_debt": kd_after_tax,
        "tax_rate": tax,
        "wacc": wacc,
        "warnings": warnings,
    }
