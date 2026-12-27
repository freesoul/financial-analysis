"""Evidence-ordered tax and financing assumptions; rates are decimal fractions."""

from __future__ import annotations

import math

from ..coercion import to_float


def _number(value, name):
    number = to_float(value)
    if number is None:
        raise ValueError(f"{name} must be finite")
    return number


def resolve_tax_rate(
    *,
    guidance=None,
    historical_effective=None,
    statutory=None,
    geographic_weights=None,
    statutory_by_country=None,
    scenario_range=None,
    carryforward_benefit=0.0,
    deferred_tax_effect=0.0,
    tax_incentive=0.0,
) -> dict:
    """Resolve tax evidence in order.

    History may be a scalar or a sequence of rates / mappings with ``rate`` and
    ``exceptional`` fields. Flagged observations are excluded. Explicit
    carryforward and incentive benefits subtract percentage points; the signed
    deferred-tax effect is added. Adjustments apply to the selected rate/range.
    A scenario midpoint is conditional, not a verified point estimate.
    """
    adjustment = _number(deferred_tax_effect, "deferred_tax_effect") - _number(carryforward_benefit, "carryforward_benefit") - _number(tax_incentive, "tax_incentive")
    if guidance is not None:
        rate, tier, basis = _number(guidance, "guidance"), "tier_1", "management guidance"
    else:
        history = historical_effective
        if history is not None and not isinstance(history, (list, tuple)):
            history = [history]
        usable = []
        for item in history or []:
            if isinstance(item, dict):
                if item.get("exceptional") or item.get("rate") is None:
                    continue
                item = item["rate"]
            usable.append(_number(item, "historical_effective"))
        if usable:
            rate, tier, basis = sum(usable) / len(usable), "tier_2", "normalized historical effective rate; exceptional observations excluded"
        elif statutory is not None:
            rate, tier, basis = _number(statutory, "statutory"), "tier_3", "verified jurisdiction statutory rate supplied by caller"
        elif geographic_weights and statutory_by_country and all(country in statutory_by_country for country in geographic_weights):
            weights = {country: _number(weight, "geographic weight") for country, weight in geographic_weights.items()}
            if any(weight < 0 for weight in weights.values()) or not math.isclose(sum(weights.values()), 1.0, abs_tol=1e-6):
                raise ValueError("geographic weights must be nonnegative and sum to one")
            rate = sum(weight * _number(statutory_by_country[country], "statutory rate") for country, weight in weights.items())
            tier, basis = "tier_4", "profit-exposure-weighted supplied statutory rates"
        elif scenario_range is not None:
            low, high = (_number(value, "scenario range") for value in scenario_range)
            if low > high:
                raise ValueError("scenario range low exceeds high")
            return {
                "rate": (low + high) / 2 + adjustment,
                "tier": "tier_5",
                "basis": "conditional midpoint of evidence-grounded scenario range; explicit adjustments applied",
                "range": (low + adjustment, high + adjustment),
                "refused": False,
                "reason": "conditional on supplied scenario range",
            }
        else:
            return {
                "rate": None,
                "tier": "tier_6",
                "basis": "no sufficient tax evidence",
                "range": None,
                "refused": True,
                "reason": "no guidance, usable history, verified statutory rate, complete geographic rates, or scenario range",
            }
    if adjustment:
        basis += "; adjusted for supplied carryforward benefit, deferred-tax effect and tax incentive"
    return {"rate": rate + adjustment, "tier": tier, "basis": basis, "range": None, "refused": False, "reason": None}


def resolve_cost_of_debt(
    *,
    risk_free_rate,
    reported_yield=None,
    refinancing=None,
    company_spread=None,
    rating_spread=None,
    normalized_borrowing_cost=None,
    comparable_benchmark=None,
    coverage=None,
    coverage_table=None,
) -> dict:
    """Resolve decimal borrowing cost; spreads are added to the risk-free rate.

    ``rating_spread`` is an explicitly supplied market spread for a verified
    rating. A coverage table is a sequence of (minimum coverage, spread) pairs.
    No geography-based spread is inferred.
    """
    rf = _number(risk_free_rate, "risk_free_rate")
    choices = (
        (reported_yield, "tier_1", "observable reported interest yield", False),
        (refinancing, "tier_2", "current refinancing conditions", False),
        (company_spread, "tier_3", "company-specific credit spread", True),
        (rating_spread, "tier_4", "verified rating market spread supplied by caller", True),
        (normalized_borrowing_cost, "tier_5", "normalized effective borrowing cost", False),
        (comparable_benchmark, "tier_6", "comparable credit benchmark", False),
    )
    for value, tier, basis, is_spread in choices:
        if value is not None:
            value = _number(value, basis)
            return {"rate": rf + value if is_spread else value, "tier": tier, "basis": basis, "reason": None}
    table = coverage_table if coverage_table is not None else ((12, 0.008), (8, 0.012), (4, 0.020), (2, 0.035), (float("-inf"), 0.060))
    if coverage is None:
        spread = 0.025
        basis = "bounded assumption: missing interest/coverage; 250bp spread"
    else:
        coverage = _number(coverage, "coverage")
        matches = [(minimum, spread) for minimum, spread in table if coverage >= minimum]
        if not matches:
            raise ValueError("coverage table has no applicable threshold")
        minimum, spread = max(matches, key=lambda item: item[0])
        spread = _number(spread, "coverage spread")
        basis = f"bounded assumption: interest coverage {coverage:.1f}x, threshold {minimum:g}x; spread {spread:.2%}"
    return {"rate": rf + spread, "tier": "tier_7", "basis": basis, "reason": None, "spread": spread}
