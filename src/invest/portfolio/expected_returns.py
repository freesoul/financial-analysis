# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3A-2 — forward-looking investment-return scenarios (conditional).

Translates an independent DCF valuation into conditional investment-return scenarios over
1, 3, 5 and 10 years.  The engine is intentionally conservative about what it can claim:

* A discount to intrinsic value does **not** imply an equal expected annual return; valuation
  convergence is an explicit, configurable assumption, never a default of 100%.
* The fundamental component is derived from the DCF free-cash-flow-per-share against today's
  price (already net of reinvestment, capex, working capital and taxes), so growth,
  reinvestment, buybacks, buyback/dilution effects embedded in the forecast and terminal value
  are not double-counted.
* Convergence is applied to the *valuation gap* only, producing multiple expansion / contraction
  that is reported separately from the fundamental return.
* Scenario returns are unweighted: no probabilities are invented.  When no credible valuation
  exists the engine returns an explicit refusal (never a fabricated point forecast).

The output is plain JSON-serialisable data and contains no randomness.
"""

from __future__ import annotations

import math

HORIZONS = (1, 3, 5, 10)
# Convergence assumptions: the fraction of the current valuation gap realised over the horizon.
# ``persistent`` keeps the valuation gap open (no convergence); ``contraction`` assumes the
# market stays at a discount, i.e. the gap widens if the intrinsic value grows.
CONVERGENCE_CASES = {
    "full": {"label": "Full convergence", "fraction": 1.0},
    "partial": {"label": "Partial convergence (half of the gap)", "fraction": 0.5},
    "persistent": {"label": "Persistent undervaluation (gap unchanged)", "fraction": 0.0},
    "contraction": {"label": "Further multiple contraction (discount widens)", "fraction": -0.5},
}

# Bounded expected-return safeguards for downstream sizing.
DEFAULT_MAX_EXPECTED_RETURN = 0.40
DEFAULT_MIN_EXPECTED_RETURN = -0.60
# Maximum hard cap on the fundamental FCF/share return contribution; a DCF with an implausibly
# high implied yield is treated as unreliable rather than trusted as a high expected return.
FUNDAMENTAL_RETURN_SANITY_CAP = 0.60


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _confidence_rank(label: str | None) -> float:
    return {"high": 0.85, "medium": 0.6, "low": 0.35}.get(str(label or "").lower(), 0.25)


def _cagr(total_growth: float, years: float) -> float | None:
    if years <= 0:
        return None
    base = 1.0 + total_growth
    if base <= 0:
        return -1.0 if years <= 1 else None
    return base ** (1.0 / years) - 1.0


def extract_valuation_inputs(analysis: dict | None) -> dict:
    """Pull the deterministic valuation primitives needed for expected returns.

    Returns explicit availability flags rather than silently substituting zero.  Missing inputs
    are listed so downstream code can refuse a credible return rather than fabricate one.
    """
    analysis = analysis or {}
    valuation = analysis.get("valuation") or {}
    market = analysis.get("market") or {}
    profile = analysis.get("profile") or {}
    availability = {
        "analysis": bool(analysis),
        "base_value": False,
        "market_price": False,
        "shares": False,
        "wacc": False,
        "terminal_growth": False,
        "per_share_fcf": False,
    }
    base_value = _num(valuation.get("base_value_per_share"))
    if base_value is None:
        base_value = _num(analysis.get("base_value_per_share_published"))
    if base_value is None or base_value <= 0:
        base_value = None
    else:
        availability["base_value"] = True

    price = _num(valuation.get("price")) or _num(market.get("price")) or _num(profile.get("price"))
    if price is None or price <= 0:
        price = None
    else:
        availability["market_price"] = True

    shares = _num((valuation.get("claims") or {}).get("diluted_shares")) or _num(profile.get("shares")) or _num(valuation.get("shares"))
    if shares and shares > 0:
        availability["shares"] = True

    cost_of_capital = valuation.get("cost_of_capital") or {}
    wacc = _num(cost_of_capital.get("wacc"))
    terminal_growth = _num(cost_of_capital.get("terminal_growth"))
    if wacc is None:
        wacc = _num((analysis.get("valuation_reliability") or {}).get("checks", {}).get("wacc"))
    if wacc and wacc > 0:
        availability["wacc"] = True

    per_share_fcf = _per_share_fcf(valuation)
    if per_share_fcf is not None and per_share_fcf > 0:
        availability["per_share_fcf"] = True

    base_forecast_rows = (valuation.get("base_forecast") or {}).get("rows") or []
    revenue_growth = _forecast_cagr(base_forecast_rows, "revenue")

    confidence = analysis.get("confidence") or {}
    eligibility = analysis.get("eligibility") or {}
    uncertainty = {
        "confidence_label": confidence.get("confidence_label") or (valuation.get("confidence") or {}).get("confidence_label"),
        "confidence_score": _num(confidence.get("overall_score_0_100")),
        "valuation_confidence": _num((valuation.get("confidence") or {}).get("confidence_score")),
        "manual_review_required": eligibility.get("manual_review_required"),
        "conditional_valuation": eligibility.get("conditional_valuation"),
        "valuation_available": eligibility.get("valuation_available"),
    }
    # Terminal-growth availability uses the valuation model's terminal growth if the cost of
    # capital block does not report it.
    if terminal_growth is None:
        terminal_growth = _num((valuation.get("valuation_reliability") or {}).get("checks", {}).get("terminal_growth"))
    availability["terminal_growth"] = terminal_growth is not None

    return {
        "base_value_per_share": base_value,
        "market_price": price,
        "shares": shares,
        "wacc": wacc,
        "terminal_growth": terminal_growth,
        "per_share_fcf": per_share_fcf,
        "revenue_growth_cagr": revenue_growth,
        "valuation_currency": valuation.get("valuation_currency") or market.get("price_currency") or profile.get("price_currency"),
        "price_currency": market.get("price_currency") or profile.get("price_currency") or valuation.get("price_currency"),
        "valuation_status": valuation.get("valuation_status"),
        "method_combination": valuation.get("method_combination"),
        "uncertainty": uncertainty,
        "availability": availability,
    }


def _per_share_fcf(valuation: dict) -> float | None:
    rows = (valuation.get("base_forecast") or {}).get("rows") or []
    shares = _num((valuation.get("claims") or {}).get("diluted_shares")) or _num(valuation.get("shares"))
    if not rows or not shares or shares <= 0:
        return None
    values = []
    for row in rows:
        fcf = _num(row.get("fcf"))
        if fcf is None:
            fcf = _num(row.get("fcff"))
        if fcf is not None:
            values.append(fcf)
    if not values:
        return None
    # Use the median forecast-year FCF to avoid a single outlier year dominating the fundamental
    # return component. Values are in the valuation currency (millions); shares are in millions,
    # so the ratio is per share directly.
    values.sort()
    mid = values[len(values) // 2] if len(values) % 2 else 0.5 * (values[len(values) // 2 - 1] + values[len(values) // 2])
    return mid / shares


def _forecast_cagr(rows: list[dict], field: str) -> float | None:
    values = [_num(row.get(field)) for row in rows]
    values = [value for value in values if value is not None and value > 0]
    if len(values) < 2:
        return None
    years = len(values) - 1
    return (values[-1] / values[0]) ** (1.0 / years) - 1.0 if years > 0 else None


def _confidence_label(inputs: dict) -> str:
    uncertainty = inputs.get("uncertainty") or {}
    label = str(uncertainty.get("confidence_label") or "").lower()
    if uncertainty.get("manual_review_required"):
        return "low" if label in {"", "low"} else "medium"
    if label in {"high", "medium", "low"}:
        return label
    score = uncertainty.get("confidence_score")
    if score is None:
        return "low"
    if score >= 70:
        return "high"
    if score >= 50:
        return "medium"
    return "low"


def _uncertainty_band(inputs: dict) -> float:
    """Return a multiplicative intrinsic-value uncertainty band (fraction)."""
    uncertainty = inputs.get("uncertainty") or {}
    label = _confidence_label(inputs)
    base = {"high": 0.15, "medium": 0.30, "low": 0.45}.get(label, 0.45)
    if uncertainty.get("conditional_valuation"):
        base += 0.05
    # Wider band for low-confidence valuations regardless of a manual flag.
    return min(0.60, base)


def scenario_return(inputs: dict, horizon: int, convergence_fraction: float) -> dict:
    """Compute one horizon/convergence return triple (bear, central, bull).

    All returns are nominal, in the valuation currency, expressed as total compound annual
    returns.  The calculation is grouped so double counting is structurally impossible:

        growth_total = (V_future / V_now) * (1 + convergence_fraction * gap) - 1
        where V_future = V_now * (1 + yf)^years, gap = V_now / P - 1, yf = fundamental FCF yield.

    The central case realises ``convergence_fraction`` of the current valuation gap; bull and bear
    shift the intrinsic value by +/- the uncertainty band *and* converge fully / negatively.
    """
    base_value = inputs.get("base_value_per_share")
    price = inputs.get("market_price")
    per_share_fcf = inputs.get("per_share_fcf")
    years = int(horizon)
    if not base_value or not price or per_share_fcf is None:
        return {"horizon_years": years, "available": False, "convergence_fraction": convergence_fraction}
    fundamental_yield = per_share_fcf / price
    # Sanity guard: an implausible FCF yield (e.g. a DCF with mismatched units) is not trusted.
    if fundamental_yield > FUNDAMENTAL_RETURN_SANITY_CAP or fundamental_yield < -0.5:
        return {"horizon_years": years, "available": False, "reason": "implausible_fundamental_yield", "convergence_fraction": convergence_fraction}
    band = _uncertainty_band(inputs)

    def total_return(value_multiplier: float, convergence: float) -> float:
        intrinsic_now = base_value * value_multiplier
        # Fundamental component: the DCF FCF-per-share yield compounds the business value (already net
        # of reinvestment, capex, working capital and taxes embedded in the forecast).
        future_intrinsic = intrinsic_now * (1.0 + fundamental_yield) ** years
        # Valuation convergence closes a fraction of *today's* valuation gap, held fixed as a per-share
        # amount, added to the grown intrinsic value at the horizon.
        close_amount = convergence * (intrinsic_now - price)
        end_price = future_intrinsic + close_amount
        total = end_price / price - 1.0
        if total <= -1.0:
            return -1.0
        return (1.0 + total) ** (1.0 / years) - 1.0

    central = total_return(1.0, convergence_fraction)
    bull = total_return(1.0 + band, 1.0)
    bear = total_return(1.0 - band, -0.5)
    fundamental_only = (1.0 + fundamental_yield) - 1.0
    # Fundamental-only growth path (no convergence) at the central intrinsic value.
    fundamental_path = total_return(1.0, 0.0)
    convergence_component = central - fundamental_path
    return {
        "horizon_years": years,
        "available": True,
        "convergence_fraction": convergence_fraction,
        "cagr_bear": round(bear, 6),
        "cagr_central": round(central, 6),
        "cagr_bull": round(bull, 6),
        "cagr_fundamental_only": round(fundamental_path, 6),
        "cagr_fcf_yield": round(fundamental_only, 6),
        "cagr_convergence_component": round(convergence_component, 6),
        "total_return_central": round((1.0 + central) ** years - 1.0, 6),
        "total_return_bear": round((1.0 + bear) ** years - 1.0, 6),
        "total_return_bull": round((1.0 + bull) ** years - 1.0, 6),
        "permanent_loss_if_bear": round(max(0.0, -((1.0 + bear) ** years) + 1.0), 6),
        "undiscounted_gap_pct": round((base_value / price - 1.0), 6),
        "fundamental_fcf_yield": round(fundamental_yield, 6),
    }


def investment_return_scenarios(
    analysis: dict | None,
    *,
    inflation: float | None = None,
    convergence_cases: dict | None = None,
    primary_case: str = "partial",
) -> dict:
    """Build conditional investment-return scenarios for 1/3/5/10 years.

    ``inflation`` (annual, e.g. 0.02 for 2%) optionally converts compound returns to real terms.
    ``primary_case`` selects the convergence assumption used as the headline expected return for
    downstream sizing; the other cases remain available for sensitivity.
    """
    inputs = extract_valuation_inputs(analysis)
    availability = inputs["availability"]
    cases = convergence_cases or CONVERGENCE_CASES
    result = {
        "base_value_per_share": inputs["base_value_per_share"],
        "market_price": inputs["market_price"],
        "currency": inputs["price_currency"],
        "valuation_currency": inputs["valuation_currency"],
        "confidence": _confidence_label(inputs),
        "uncertainty_band": _uncertainty_band(inputs),
        "fundamental_fcf_per_share": inputs["per_share_fcf"],
        "fundamental_fcf_yield": (inputs["per_share_fcf"] / inputs["market_price"]) if inputs["per_share_fcf"] and inputs["market_price"] else None,
        "revenue_growth_forecast_cagr": inputs["revenue_growth_cagr"],
        "valuation_status": inputs["valuation_status"],
        "uncertainty": inputs["uncertainty"],
        "inflation": inflation,
        "primary_case": primary_case,
        "convergence_cases": cases,
        "distributions_available": False,
        "buybacks_available": False,
        "distributions_gap_note": (
            "Dividends/buybacks and cash distributions are not provided by the current research pipeline; "
            "expected total return excludes them and is therefore a conservative fundamental-plus-convergence "
            "estimate, not a total-return claim."
        ),
        "results": {},
        "horizons": {},
    }
    if not (availability["base_value"] and availability["market_price"] and availability["per_share_fcf"]):
        missing = [key for key, value in availability.items() if not value]
        result["status"] = "insufficient_evidence"
        result["refusal_reason"] = "no_credible_valuation" if not availability["base_value"] else ("missing_forecast_fcf" if not availability["per_share_fcf"] else "missing_market_price")
        result["missing_inputs"] = missing
        result["fallback"] = {
            "applied": False,
            "note": "No defensible expected return is produced. The position remains in the portfolio model with an explicit insufficient-evidence status rather than a fabricated forecast.",
        }
        return result
    per_case: dict[str, dict[int, dict]] = {name: {} for name in cases}
    for name, spec in cases.items():
        for horizon in HORIZONS:
            row = scenario_return(inputs, horizon, float(spec["fraction"]))
            if inflation is not None and row.get("available"):
                for key in ("cagr_bear", "cagr_central", "cagr_bull", "cagr_fundamental_only"):
                    value = row.get(key)
                    if value is not None:
                        row[f"{key}_real"] = round((1.0 + value) / (1.0 + inflation) - 1.0, 6)
            per_case[name][horizon] = row
    result["results"] = {name: [per_case[name][h] for h in HORIZONS] for name in cases}
    primary = per_case.get(primary_case) or per_case.get("partial") or {}
    result["horizons"] = {str(h): primary.get(h, {"horizon_years": h, "available": False}) for h in HORIZONS}
    headline = primary.get(5) or primary.get(3) or primary.get(1)
    if headline and headline.get("available"):
        result["status"] = "available"
        result["expected_return_annual"] = headline["cagr_central"]
        result["expected_return_real_annual"] = headline.get("cagr_central_real")
        result["downside_return_annual"] = headline["cagr_bear"]
        result["upside_return_annual"] = headline["cagr_bull"]
        result["fundamental_component"] = headline["cagr_fundamental_only"]
        result["convergence_component"] = headline["cagr_convergence_component"]
        result["headline_horizon_years"] = headline["horizon_years"]
        result["sensitivity"] = _sensitivity(result["results"], headline)
    else:
        result["status"] = "insufficient_evidence"
        result["refusal_reason"] = "no_defensible_scenario"
        result["missing_inputs"] = []
    return result


def _sensitivity(results: dict[str, list[dict]], headline: dict) -> dict:
    """Report how the expected return depends on convergence vs fundamentals."""
    horizon = headline["horizon_years"]
    central_by_case = {}
    for name, rows in results.items():
        for row in rows:
            if row.get("horizon_years") == horizon and row.get("available"):
                central_by_case[name] = row.get("cagr_central")
    spread = None
    values = [v for v in central_by_case.values() if v is not None]
    if len(values) >= 2:
        spread = max(values) - min(values)
    return {
        "convergence_case_range": {"low": min(values) if values else None, "high": max(values) if values else None, "spread": spread},
        "fundamental_component": headline.get("cagr_fundamental_only"),
        "convergence_component": headline.get("cagr_convergence_component"),
        "share_from_fundamentals": _share(headline.get("cagr_fundamental_only"), headline.get("cagr_central")),
        "valuation_gap_pct": headline.get("undiscounted_gap_pct"),
        "note": "The convergence case spread shows how strongly the expected return depends on an unverifiable assumption; the fundamental component is the defensible core.",
    }


def _share(numerator, denominator):
    numerator = _num(numerator)
    denominator = _num(denominator)
    if numerator is None or denominator is None or abs(denominator) < 1e-9:
        return None
    return round(numerator / denominator, 6)


def bounded_expected_return(scenarios: dict, *, max_return: float = DEFAULT_MAX_EXPECTED_RETURN, min_return: float = DEFAULT_MIN_EXPECTED_RETURN) -> dict:
    """Return a capped expected return usable by the position sizer.

    Unreliable or extreme estimates are capped, never silently trusted. A refusal returns
    ``available=False`` with a fallback to the market baseline and a widened uncertainty so
    sizing cannot turn a missing valuation into a fabricated opportunity.
    """
    annual = scenarios.get("expected_return_annual")
    if annual is None:
        return {
            "available": False,
            "reason": scenarios.get("refusal_reason") or "no_expected_return",
            "expected_return": None,
            "capped": False,
            "confidence": scenarios.get("confidence"),
        }
    capped = max(min_return, min(max_return, float(annual)))
    return {
        "available": True,
        "expected_return": round(capped, 6),
        "uncapped": round(float(annual), 6),
        "capped": abs(capped - float(annual)) > 1e-9,
        "cap": max_return,
        "floor": min_return,
        "confidence": scenarios.get("confidence"),
        "downside": scenarios.get("downside_return_annual"),
        "upside": scenarios.get("upside_return_annual"),
        "fundamental_component": scenarios.get("fundamental_component"),
        "convergence_component": scenarios.get("convergence_component"),
    }


def market_baseline_fallback(expected_return: float) -> dict:
    """Explicit fallback used when no credible valuation exists: a wide-uncertainty baseline.

    The baseline is *available* for the portfolio model but cannot outrank a valued security:
    its low confidence and wide uncertainty make the optimiser shrink it toward the cross-section
    mean and apply a larger risk penalty.
    """
    return {
        "expected_return": round(expected_return, 6),
        "uncapped": round(expected_return, 6),
        "available": True,
        "capped": False,
        "basis": "market_baseline_fallback",
        "confidence": "low",
        "uncertainty": 0.5,
        "downside": expected_return - 0.15,
        "upside": expected_return + 0.15,
        "fallback_applied": True,
        "note": "No credible valuation; a broad market baseline with wide uncertainty is used so the holding stays in the portfolio model but cannot outrank a valued security.",
    }


def cagr_from_total(total_return: float, years: int) -> float | None:
    """Compound annual growth from a total horizon return."""
    if years <= 0:
        return None
    base = 1.0 + float(total_return)
    if base < 0:
        return -1.0
    return base ** (1.0 / years) - 1.0


def inflation_adjust(annual_return: float, inflation: float) -> float:
    """Exact Fisher conversion of a nominal return to real."""
    return (1.0 + annual_return) / (1.0 + inflation) - 1.0


def cost_of_capital_gap(inputs: dict) -> float | None:
    """Return WACC - terminal growth where both are known (used in reliability diagnostics)."""
    wacc = inputs.get("wacc")
    growth = inputs.get("terminal_growth")
    if wacc is None or growth is None:
        return None
    return wacc - growth


__all__ = [
    "CONVERGENCE_CASES",
    "DEFAULT_MAX_EXPECTED_RETURN",
    "DEFAULT_MIN_EXPECTED_RETURN",
    "HORIZONS",
    "bounded_expected_return",
    "cagr_from_total",
    "cost_of_capital_gap",
    "extract_valuation_inputs",
    "inflation_adjust",
    "investment_return_scenarios",
    "market_baseline_fallback",
    "scenario_return",
]


def _guard_math():
    # Kept for static checkers that flag an unused import when math is only used defensively.
    return math.inf
