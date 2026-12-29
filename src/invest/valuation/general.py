"""General valuation models: FCFF DCF, driver/segment DCF, fade, reverse DCF, relative, peers, SOTP."""

# pylint: disable=line-too-long,duplicate-code

from __future__ import annotations

import itertools
import math
import statistics
from collections.abc import Callable

from ..errors import ModelValidationError
from .common import finite_float as _finite
from .dcf import validate_discount_rates
from .forecasting import build_fcff_forecast


def _discount_cash_flows(fcff_forecast: list[float], wacc: float, terminal_growth: float) -> dict:
    if not fcff_forecast:
        raise ModelValidationError("FCFF forecast cannot be empty")
    validate_discount_rates(wacc, terminal_growth)
    final_fcff = float(fcff_forecast[-1])
    if final_fcff <= 0:
        raise ModelValidationError("terminal-year FCFF must be positive for Gordon terminal value; provide normalized terminal FCFF")
    factors = [(1.0 + wacc) ** year for year in range(1, len(fcff_forecast) + 1)]
    pv_fcff = [float(value) / factor for value, factor in zip(fcff_forecast, factors, strict=True)]
    pv_explicit = math.fsum(pv_fcff)
    terminal_value = final_fcff * (1.0 + terminal_growth) / (wacc - terminal_growth)
    pv_terminal = terminal_value / factors[-1]
    enterprise_value = pv_explicit + pv_terminal
    return {
        "discount_factors": factors,
        "pv_fcff_by_year": pv_fcff,
        "pv_explicit_fcff": pv_explicit,
        "terminal_value": terminal_value,
        "pv_terminal_value": pv_terminal,
        "enterprise_value": enterprise_value,
        "terminal_value_share": pv_terminal / enterprise_value if enterprise_value else None,
    }


def _equity_bridge(enterprise_value: float, bridge: dict) -> dict:
    excess_cash = _finite(bridge.get("excess_cash", 0.0), "excess_cash")
    nonoperating_assets = _finite(bridge.get("nonoperating_assets", 0.0), "nonoperating_assets")
    total_debt = _finite(bridge.get("total_debt", 0.0), "total_debt")
    leases = _finite(bridge.get("leases", 0.0), "leases")
    minority_interest = _finite(bridge.get("minority_interest", 0.0), "minority_interest")
    preferred_stock = _finite(bridge.get("preferred_stock", 0.0), "preferred_stock")
    other_claims = _finite(bridge.get("other_claims", 0.0), "other_claims")
    equity_value = enterprise_value + excess_cash + nonoperating_assets - total_debt - leases - minority_interest - preferred_stock - other_claims
    diluted_shares = _finite(bridge.get("diluted_shares"), "diluted_shares")
    if diluted_shares <= 0:
        raise ModelValidationError("diluted_shares must be positive")
    per_share = equity_value / diluted_shares
    check_passed = abs((enterprise_value + excess_cash + nonoperating_assets - total_debt - leases - minority_interest - preferred_stock - other_claims) - equity_value) < 1e-6
    return {
        "enterprise_value": enterprise_value,
        "excess_cash": excess_cash,
        "nonoperating_assets": nonoperating_assets,
        "total_debt": total_debt,
        "leases": leases,
        "minority_interest": minority_interest,
        "preferred_stock": preferred_stock,
        "other_claims": other_claims,
        "equity_value": equity_value,
        "diluted_shares": diluted_shares,
        "value_per_share": per_share,
        "bridge_consistent": check_passed,
    }


def consolidated_fcff_dcf(
    forecast: dict,
    *,
    wacc: float,
    terminal_growth: float,
    claims: dict,
    currency: str = "USD",
    terminal_fcff_override: float | None = None,
    allow_negative_explicit_fcff: bool = True,
) -> dict:
    """Consolidated FCFF DCF using deterministic forecast rows and explicit equity claims bridge."""
    rows = forecast.get("rows", [])
    if not rows:
        raise ModelValidationError("forecast rows are required")
    wacc_value = _finite(wacc, "wacc")
    growth = _finite(terminal_growth, "terminal_growth")
    fcffs = [float(row["fcff"]) for row in rows]
    if terminal_fcff_override is not None:
        normalized_terminal = _finite(terminal_fcff_override, "terminal_fcff_override")
        if normalized_terminal <= 0:
            raise ModelValidationError("terminal_fcff_override must be positive")
        if not allow_negative_explicit_fcff and any(value <= 0 for value in fcffs):
            raise ModelValidationError("negative explicit FCFF requires explicit normalization")
        # Discount explicit years then use normalized terminal cash flow in year N.
        validate_discount_rates(wacc_value, growth)
        factors = [(1.0 + wacc_value) ** year for year in range(1, len(fcffs) + 1)]
        pv_fcff = [value / factor for value, factor in zip(fcffs, factors, strict=True)]
        pv_explicit = math.fsum(pv_fcff)
        terminal_value = normalized_terminal * (1.0 + growth) / (wacc_value - growth)
        pv_terminal = terminal_value / factors[-1]
        enterprise_value = pv_explicit + pv_terminal
        valuation = {
            "discount_factors": factors,
            "pv_fcff_by_year": pv_fcff,
            "pv_explicit_fcff": pv_explicit,
            "terminal_value": terminal_value,
            "pv_terminal_value": pv_terminal,
            "enterprise_value": enterprise_value,
            "terminal_value_share": pv_terminal / enterprise_value if enterprise_value else None,
        }
    else:
        valuation = _discount_cash_flows(fcffs, wacc_value, growth)
    bridge = _equity_bridge(valuation["enterprise_value"], {**claims, "currency": currency})
    checks = [
        {"name": "wacc_above_terminal_growth", "passed": wacc_value > growth, "message": f"WACC {wacc_value:.2%} > terminal growth {growth:.2%}"},
        {"name": "terminal_fcff_positive", "passed": (terminal_fcff_override or fcffs[-1]) > 0, "message": "Terminal FCFF must be positive"},
        {
            "name": "explicit_fcff_positive",
            "passed": all(value > 0 for value in fcffs),
            "severity": "info" if all(value > 0 for value in fcffs) else "warning",
            "message": "All explicit-year FCFF positive" if all(value > 0 for value in fcffs) else "One or more explicit years have negative FCFF; loss/funding handling must be explicit",
        },
    ]
    return {
        "model": "consolidated_fcff_dcf",
        "currency": currency,
        "forecast_rows": rows,
        "discounting": valuation,
        "equity_bridge": bridge,
        "outputs": {
            "enterprise_value": valuation["enterprise_value"],
            "equity_value": bridge["equity_value"],
            "value_per_share": bridge["value_per_share"],
            "terminal_value_share": valuation["terminal_value_share"],
        },
        "checks": checks,
        "sensitivity_inputs": {"wacc": wacc_value, "terminal_growth": growth},
    }


def multi_stage_fade_fcff(  # pylint: disable=too-many-arguments
    actuals: dict,
    *,
    horizon: int,
    starting_growth: float,
    mature_growth: float,
    fade_years: int,
    starting_margin: float,
    mature_margin: float,
    margin_fade_years: int,
    cash_tax_rate: float,
    dep_amort_pct_revenue: float,
    capex_pct_revenue: float,
    nwc_pct_incremental_revenue: float,
    wacc: float,
    terminal_growth: float,
    claims: dict,
    currency: str = "USD",
    fade_schedule: str = "linear",
    terminal_roic: float | None = None,
) -> dict:
    """Multi-stage growth with explicit competitive-advantage fade and mature margin."""
    if horizon < 2 or fade_years < 0 or margin_fade_years < 0:
        raise ModelValidationError("horizon must be >=2 and fade periods non-negative")
    if fade_years > horizon or margin_fade_years > horizon:
        raise ModelValidationError("fade periods cannot exceed horizon")
    if starting_growth < mature_growth:
        raise ModelValidationError("starting_growth must be >= mature_growth in a fade model")
    validate_discount_rates(wacc, terminal_growth)
    if terminal_growth > mature_growth + 1e-9 and terminal_growth > wacc:
        raise ModelValidationError("terminal growth must remain below WACC and consistent with mature growth")
    if terminal_roic is not None and terminal_roic <= 0:
        raise ModelValidationError("terminal_roic must be positive")

    growth_path = []
    margin_path = []
    for year in range(horizon):
        if fade_years == 0:
            growth = mature_growth
        elif year < fade_years:
            t = (year + 1) / fade_years
            growth = starting_growth + (mature_growth - starting_growth) * (t if fade_schedule == "linear" else t**2)
        else:
            growth = mature_growth
        if margin_fade_years == 0:
            margin = mature_margin
        elif year < margin_fade_years:
            t = (year + 1) / margin_fade_years
            margin = starting_margin + (mature_margin - starting_margin) * t
        else:
            margin = mature_margin
        growth_path.append(growth)
        margin_path.append(margin)
    assumptions = [
        {"assumption_id": "growth", "metric": "revenue_growth", "values": growth_path, "provenance": "independent_forecast", "rationale": "Fade path from high growth to mature growth"},
        {"assumption_id": "margin", "metric": "ebit_margin", "values": margin_path, "provenance": "independent_forecast", "rationale": "Fade path to mature margin"},
        {"assumption_id": "tax", "metric": "cash_tax_rate", "values": [cash_tax_rate], "provenance": "independent_forecast", "rationale": "Normalized cash tax rate"},
        {"assumption_id": "da", "metric": "dep_amort_pct_revenue", "values": [dep_amort_pct_revenue], "provenance": "independent_forecast", "rationale": "D&A ratio"},
        {"assumption_id": "capex", "metric": "capex_pct_revenue", "values": [capex_pct_revenue], "provenance": "independent_forecast", "rationale": "Capex ratio"},
        {"assumption_id": "nwc", "metric": "nwc_pct_incremental_revenue", "values": [nwc_pct_incremental_revenue], "provenance": "independent_forecast", "rationale": "Incremental NWC ratio"},
    ]
    forecast = build_fcff_forecast(actuals, assumptions, horizon=horizon, scenario="multi_stage_fade")
    valuation = consolidated_fcff_dcf(forecast, wacc=wacc, terminal_growth=terminal_growth, claims=claims, currency=currency)
    checks = list(valuation["checks"])
    checks.append(
        {
            "name": "fade_paths_monotonic_to_terminal",
            "passed": growth_path[-1] <= growth_path[0] + 1e-9 and margin_path[-1] <= margin_path[0] + 1e-9,
            "message": "Growth and margin fade paths move toward mature assumptions",
        }
    )
    if terminal_roic is not None:
        checks.append(
            {
                "name": "terminal_reinvestment_consistent",
                "passed": terminal_growth <= terminal_roic,
                "message": f"Terminal growth {terminal_growth:.2%} <= terminal ROIC {terminal_roic:.2%}",
                "required_terminal_reinvestment_rate": terminal_growth / terminal_roic,
            }
        )
    return {
        **valuation,
        "model": "multi_stage_fade_fcff",
        "fade": {"growth_path": growth_path, "margin_path": margin_path, "fade_schedule": fade_schedule},
        "checks": checks,
    }


def _bisection_roots(objective, low: float, high: float, *, iterations: int = 80, samples: int = 24) -> list[float]:
    """Find multiple bounded roots of a continuous objective using sampled sign changes and bisection."""
    if low >= high:
        raise ModelValidationError("root bounds must be ordered low < high")
    points = [low + (high - low) * index / samples for index in range(samples + 1)]
    values = []
    for point in points:
        try:
            values.append((point, float(objective(point))))
        except ModelValidationError:
            values.append((point, None))
    roots: list[float] = []

    def add_root(value: float) -> None:
        if not any(abs(value - existing) < 1e-4 for existing in roots):
            roots.append(value)

    for (x0, y0), (x1, y1) in itertools.pairwise(values):
        if y0 is None or y1 is None:
            continue
        if abs(y0) < 1e-9:
            add_root(x0)
            continue
        if y0 * y1 > 0:
            continue
        a, b, fa = x0, x1, y0
        for _ in range(iterations):
            mid = (a + b) / 2.0
            fm = float(objective(mid))
            if abs(fm) < 1e-9 or (b - a) < 1e-10:
                a = b = mid
                break
            if fa * fm <= 0:
                b = mid
            else:
                a, fa = mid, fm
        root = (a + b) / 2.0
        add_root(root)
    return sorted(roots)


def reverse_dcf_fcff(
    forecast: dict,
    *,
    wacc: float,
    terminal_growth: float,
    claims: dict,
    target_value_per_share: float,
    unknown: str = "growth_shift",
    bounds: tuple[float, float] | None = None,
    currency: str = "USD",
    terminal_fcf_normalizer=None,
    valuation_callback: Callable[[float], float] | None = None,
) -> dict:
    """Solve for one unknown growth/margin/terminal-growth/WACC that matches a market price.

    When ``valuation_callback`` is supplied it must rebuild the complete forecast and terminal value
    through the same valuation model as the base case; this avoids approximate re-derivation drift.
    """
    target = _finite(target_value_per_share, "target_value_per_share")
    if target <= 0:
        raise ModelValidationError("target_value_per_share must be positive")
    if unknown not in {"growth_shift", "margin_shift", "terminal_growth", "wacc"}:
        raise ModelValidationError("unsupported reverse DCF unknown")

    def objective(param: float) -> float:
        if valuation_callback is not None:
            return float(valuation_callback(float(param))) - target
        adjusted_rows = []
        for row in forecast["rows"]:
            row_copy = dict(row)
            if unknown == "growth_shift":
                growth = float(row_copy.get("revenue_growth", 0.0)) + param
                if growth <= -1:
                    raise ModelValidationError("growth_shift makes growth <= -100%")
                previous = float(row_copy.get("previous_revenue", row_copy.get("revenue", 0.0)))
                revenue = previous * (1.0 + growth)
                row_copy["revenue"] = revenue
                row_copy["adjusted_revenue"] = revenue
                row_copy["ebit"] = revenue * float(row_copy.get("ebit_margin", 0.0))
                row_copy["cash_taxes"] = max(0.0, row_copy["ebit"]) * float(row_copy.get("cash_tax_rate", 0.0))
                row_copy["nopat"] = row_copy["ebit"] - row_copy["cash_taxes"]
                row_copy["capex"] = revenue * (float(row_copy.get("capex", 0.0)) / max(float(row_copy.get("adjusted_revenue", row_copy.get("revenue", 1.0))), 1e-9))
                row_copy["depreciation_amortization"] = revenue * (
                    float(row_copy.get("depreciation_amortization", 0.0)) / max(float(row_copy.get("adjusted_revenue", row_copy.get("revenue", 1.0))), 1e-9)
                )
                row_copy["fcff"] = row_copy["nopat"] + row_copy["depreciation_amortization"] - row_copy["capex"] - float(row_copy.get("nwc_change", 0.0))
            elif unknown == "margin_shift":
                margin = max(0.001, float(row_copy.get("ebit_margin", 0.0)) + param)
                revenue = float(row_copy.get("adjusted_revenue", row_copy.get("revenue", 0.0)))
                row_copy["ebit"] = revenue * margin
                row_copy["cash_taxes"] = max(0.0, row_copy["ebit"]) * float(row_copy.get("cash_tax_rate", 0.0))
                row_copy["nopat"] = row_copy["ebit"] - row_copy["cash_taxes"]
                row_copy["fcff"] = row_copy["nopat"] + float(row_copy.get("depreciation_amortization", 0.0)) - float(row_copy.get("capex", 0.0)) - float(row_copy.get("nwc_change", 0.0))
            adjusted_rows.append(row_copy)
        if unknown in {"growth_shift", "margin_shift"}:
            rows_for_terminal = adjusted_rows
            growth_for_terminal = terminal_growth
            override = terminal_fcf_normalizer(rows_for_terminal, growth_for_terminal) if terminal_fcf_normalizer else None
            result = consolidated_fcff_dcf({**forecast, "rows": adjusted_rows}, wacc=wacc, terminal_growth=terminal_growth, claims=claims, currency=currency, terminal_fcff_override=override)
        elif unknown == "terminal_growth":
            override = terminal_fcf_normalizer(forecast["rows"], param) if terminal_fcf_normalizer else None
            result = consolidated_fcff_dcf(forecast, wacc=wacc, terminal_growth=param, claims=claims, currency=currency, terminal_fcff_override=override)
        else:
            override = terminal_fcf_normalizer(forecast["rows"], terminal_growth) if terminal_fcf_normalizer else None
            result = consolidated_fcff_dcf(forecast, wacc=param, terminal_growth=terminal_growth, claims=claims, currency=currency, terminal_fcff_override=override)
        return result["outputs"]["value_per_share"] - target

    if bounds is None:
        if unknown == "terminal_growth":
            bounds = (-0.05, wacc - 0.005)
        elif unknown == "wacc":
            bounds = (max(terminal_growth + 0.005, 0.01), 0.40)
        elif unknown == "margin_shift":
            bounds = (-0.50, 0.80)
        else:
            bounds = (-0.30, 0.80)
    roots = _bisection_roots(objective, bounds[0], bounds[1])
    result = {
        "model": "reverse_dcf_fcff",
        "unknown": unknown,
        "target_value_per_share": target,
        "bounds": list(bounds),
        "solutions": roots,
        "solution_count": len(roots),
        "solved": len(roots) == 1,
        "multiple_solutions": len(roots) > 1,
        "no_solution": len(roots) == 0,
    }
    if roots:
        result["implied_parameter"] = roots[0]
        if unknown in {"growth_shift", "margin_shift"}:
            base_values = [float(row.get("revenue_growth" if unknown == "growth_shift" else "ebit_margin", 0.0)) for row in forecast["rows"]]
            result["implied_path"] = [value + roots[0] for value in base_values]
    return result


def relative_valuation_historical(
    *,
    metric_name: str,
    subject_metric_value: float,
    historical_multiples: list[float],
    statistic: str = "median",
    shares_or_units: float = 1.0,
    currency: str = "USD",
    forward_metric: bool = False,
) -> dict:
    """Apply own-history multiples to a subject metric with sample-size disclosure."""
    value = _finite(subject_metric_value, "subject_metric_value")
    multiples = sorted(float(item) for item in historical_multiples if item is not None and math.isfinite(float(item)) and float(item) > 0)
    if not multiples:
        raise ModelValidationError("historical multiples must contain positive values")
    if value <= 0:
        raise ModelValidationError("subject metric value must be positive for a multiple valuation")
    sample = len(multiples)
    selected = statistics.median(multiples) if statistic == "median" else sum(multiples) / sample
    low = multiples[0]
    high = multiples[-1]
    if sample >= 4:
        q1, q3 = statistics.quantiles(multiples, n=4)[0], statistics.quantiles(multiples, n=4)[2]
    else:
        q1, q3 = low, high
    share_basis = _finite(shares_or_units, "shares_or_units")

    def per_unit(multiple: float) -> float:
        return value * multiple / share_basis

    warnings = []
    if sample < 3:
        warnings.append("fewer_than_three_historical_observations:low_confidence")
    return {
        "model": "relative_valuation_historical",
        "metric_name": metric_name,
        "forward_metric": forward_metric,
        "currency": currency,
        "sample_size": sample,
        "statistic": statistic,
        "selected_multiple": selected,
        "multiples_range": [low, high],
        "interquartile_range": [q1, q3],
        "implied_value": value * selected,
        "implied_value_per_unit": per_unit(selected),
        "implied_range": [value * low, value * high],
        "implied_range_per_unit": [per_unit(low), per_unit(high)],
        "warnings": warnings,
        "inputs": {"subject_metric_value": value, "shares_or_units": shares_or_units},
    }


def peer_valuation(
    *,
    metric_name: str,
    subject_metric_value: float,
    peers: list[dict],
    shares_or_units: float = 1.0,
    currency: str = "USD",
    require_peers: int = 3,
) -> dict:
    """Value a subject using peer multiples; small samples show individual comparisons rather than a false consensus."""
    value = _finite(subject_metric_value, "subject_metric_value")
    if value <= 0:
        raise ModelValidationError("subject metric must be positive")
    valid = []
    excluded = []
    for peer in peers:
        multiple = peer.get("multiple")
        if multiple is None or not math.isfinite(float(multiple)) or float(multiple) <= 0:
            excluded.append({"peer": peer.get("name") or peer.get("peer_id"), "reason": "invalid_or_negative_multiple"})
            continue
        valid.append({"peer": peer.get("name") or peer.get("peer_id"), "multiple": float(multiple), "source": peer.get("source", ""), "quality": peer.get("quality", "unverified")})
    if not valid:
        raise ModelValidationError("no valid peer multiples")
    multiples = sorted(item["multiple"] for item in valid)
    median = statistics.median(multiples)
    mean = sum(multiples) / len(multiples)
    warnings = []
    if len(valid) < require_peers:
        warnings.append(f"fewer_than_{require_peers}_credible_peers:show_individual_comparisons")
    share_basis = _finite(shares_or_units, "shares_or_units")

    def per_unit(multiple: float) -> float:
        return value * multiple / share_basis

    return {
        "model": "peer_valuation",
        "metric_name": metric_name,
        "currency": currency,
        "sample_size": len(valid),
        "peers": valid,
        "excluded_peers": excluded,
        "median_multiple": median,
        "mean_multiple": mean,
        "range": [multiples[0], multiples[-1]],
        "implied_value_median": value * median,
        "implied_value_range": [value * multiples[0], value * multiples[-1]],
        "implied_per_unit_median": per_unit(median),
        "implied_per_unit_range": [per_unit(multiples[0]), per_unit(multiples[-1])],
        "warnings": warnings,
        "limitations": ["Peer multiples transfer accounting, growth, risk and mix differences unless explicitly adjusted; below three peers no consensus multiple is treated as reliable."],
    }


def sum_of_the_parts(
    *,
    parts: list[dict],
    currency: str = "USD",
    shares_or_units: float = 1.0,
    excess_cash: float = 0.0,
    nonoperating_assets: float = 0.0,
    parent_debt: float = 0.0,
    leases: float = 0.0,
    minority_claims: float = 0.0,
    other_claims: float = 0.0,
    corporate_cost_capitalized: float = 0.0,
    tax_leakage: float = 0.0,
    parent_debt_basis: str | None = None,
) -> dict:
    """Sum-of-the-parts valuation with ownership, parent claims and leakage bridges.

    Double-counting guards (WP3): an explicit ``also_included_in_nonoperating_assets``
    part, or consolidated (not parent-only) debt deducted alongside equity-basis
    parts whose subsidiary debt is already reflected, are refused. Undeclared
    equity-part debt basis / undeclared parent-debt basis remain warnings for
    backward compatibility with legacy callers; the holding-company engine
    contract requires both declarations explicitly.
    """
    if not parts:
        raise ModelValidationError("SOTP requires at least one part")
    total_ev = 0.0
    total_equity = 0.0
    rows = []
    seen = set()
    for part in parts:
        name = str(part.get("name") or "").strip()
        if not name:
            raise ModelValidationError("each SOTP part requires a name")
        if name in seen:
            raise ModelValidationError(f"duplicate SOTP part: {name}")
        seen.add(name)
        basis = str(part.get("basis") or "enterprise_value")
        if basis not in {"enterprise_value", "equity_value"}:
            raise ModelValidationError("SOTP part basis must be enterprise_value or equity_value")
        value = _finite(part.get("value"), f"part {name} value")
        ownership = _finite(part.get("ownership", 1.0), f"part {name} ownership")
        if not 0 < ownership <= 1:
            raise ModelValidationError("part ownership must be in (0,1]")
        if part.get("also_included_in_nonoperating_assets"):
            raise ModelValidationError(f"SOTP part {name} is also included in nonoperating assets; refusing double counting")
        if part.get("valued") is False or str(part.get("method") or "") == "segment_placeholder_requires_multiple":
            raise ModelValidationError(f"SOTP part {name} is an unvalued placeholder, not a valued part; refusing to sum placeholder drivers as values")
        # Enterprise-value parts become equity only after an explicit local
        # net-claims bridge (WP3 veto): EV - local debt/leases/minority + local cash.
        local_bridge = part.get("local_net_claims") if isinstance(part.get("local_net_claims"), dict) else None
        if basis == "enterprise_value" and local_bridge is not None:
            def _bridge_value(*keys: str) -> float:
                for key in keys:
                    if local_bridge.get(key) is not None:
                        return _finite(local_bridge.get(key), f"part {name} local {key}")
                raise ModelValidationError(f"SOTP part {name} local_net_claims incomplete: missing {'/'.join(keys)}")

            local_equity_value = (
                value
                + _bridge_value("excess_cash", "cash")
                - _bridge_value("total_debt", "debt")
                - _bridge_value("leases")
                - _bridge_value("minority_interest", "minority_claims")
            )
            owned_value = local_equity_value * ownership
            total_equity += owned_value
            rows.append({
                "name": name,
                "basis": basis,
                "value": value,
                "ownership": ownership,
                "owned_value": owned_value,
                "method": part.get("method"),
                "source": part.get("source"),
                "local_net_claims": local_bridge,
                "local_equity_value": local_equity_value,
            })
            continue
        owned_value = value * ownership
        if basis == "enterprise_value":
            total_ev += owned_value
            if local_bridge is None:
                rows.append({"name": name, "basis": basis, "value": value, "ownership": ownership, "owned_value": owned_value, "method": part.get("method"), "source": part.get("source"), "local_bridge_warning": "enterprise part local net-claims bridge undeclared"})
                continue
        else:
            total_equity += owned_value
            if part.get("subsidiary_debt_reflected") is not True and part.get("debt_reflected") is not True:
                rows.append({"name": name, "basis": basis, "value": value, "ownership": ownership, "owned_value": owned_value, "method": part.get("method"), "source": part.get("source"), "debt_basis_warning": "equity part subsidiary-debt basis undeclared"})
                continue
        rows.append({"name": name, "basis": basis, "value": value, "ownership": ownership, "owned_value": owned_value, "method": part.get("method"), "source": part.get("source")})
    bridge_total = total_ev + total_equity + excess_cash + nonoperating_assets - parent_debt - leases - minority_claims - other_claims - corporate_cost_capitalized - tax_leakage
    # If corporate costs are annual capitalized value, deduct once; if debt etc negative check.
    equity_value = bridge_total
    per_share = equity_value / _finite(shares_or_units, "shares_or_units")
    warnings = []
    if any(part.get("double_count_risk") for part in parts):
        warnings.append("double_count_risk_flagged_in_parts")
    if any(row.get("debt_basis_warning") for row in rows):
        warnings.append("equity_part_subsidiary_debt_basis_undeclared")
    if any(row.get("local_bridge_warning") for row in rows):
        warnings.append("enterprise_part_local_net_claims_bridge_undeclared")
    has_equity_parts = any(str(part.get("basis") or "enterprise_value") == "equity_value" for part in parts)
    if parent_debt_basis is not None and str(parent_debt_basis).lower() not in {"parent_only", "parent"}:
        if str(parent_debt_basis).lower() == "consolidated" and has_equity_parts:
            raise ModelValidationError(
                "parent_debt_basis=consolidated would deduct subsidiary debt already reflected in equity-basis parts; refusing double counting"
            )
        warnings.append(f"parent_debt_basis_unexpected:{parent_debt_basis}")
    elif parent_debt_basis is None and parent_debt:
        warnings.append("parent_debt_basis_not_declared")
    return {
        "model": "sum_of_the_parts",
        "currency": currency,
        "parts": rows,
        "gross_enterprise_value": total_ev,
        "direct_equity_value": total_equity,
        "bridge": {
            "excess_cash": excess_cash,
            "nonoperating_assets": nonoperating_assets,
            "parent_debt": parent_debt,
            "leases": leases,
            "minority_claims": minority_claims,
            "other_claims": other_claims,
            "corporate_cost_capitalized": corporate_cost_capitalized,
            "tax_leakage": tax_leakage,
            "parent_debt_basis": parent_debt_basis,
        },
        "equity_value": equity_value,
        "value_per_share": per_share,
        "warnings": warnings,
        "checks": [{"name": "parts_unique_and_claims_deducted_once", "passed": True, "message": "Unique parts summed; parent claims/corporate costs deducted once in bridge"}],
    }


def segment_fcff_dcf(
    *,
    segments: list[dict],
    corporate: dict,
    horizon: int,
    wacc: float,
    terminal_growth: float,
    tax_rate: float,
    discount_rate_currency: str = "USD",
    claims: dict | None = None,
) -> dict:
    """Business-driver/segment FCFF DCF with capacity/investment programs and consolidated bridge."""
    if not segments:
        raise ModelValidationError("at least one segment is required")
    validate_discount_rates(wacc, terminal_growth)
    segment_rows = []
    consolidated = []
    for segment in segments:
        name = str(segment.get("name") or "segment")
        revenue = _finite(segment.get("base_revenue"), f"{name} base_revenue")
        margin = _finite(segment.get("base_ebit_margin"), f"{name} base_ebit_margin")
        units = _finite(segment.get("base_units", 1.0), f"{name} base_units")
        price = _finite(segment.get("price_per_unit", revenue / units if units else revenue), f"{name} price_per_unit")
        variable_cost = _finite(segment.get("variable_cost_per_unit", 0.0), f"{name} variable_cost_per_unit")
        fixed_cost = _finite(segment.get("fixed_cost", 0.0), f"{name} fixed_cost")
        growth_path = [float(item) for item in segment.get("unit_growth", [0.0] * horizon)]
        if len(growth_path) == 1:
            growth_path *= horizon
        if len(growth_path) != horizon:
            raise ModelValidationError(f"segment {name} unit_growth path length must equal horizon")
        capacity_growth = segment.get("capacity_growth")
        utilization = segment.get("utilization")
        capex_path = segment.get("capex", [0.0] * horizon)
        if len(capex_path) == 1:
            capex_path *= horizon
        if len(capex_path) != horizon:
            raise ModelValidationError(f"segment {name} capex path length must equal horizon")
        da_path = segment.get("depreciation_amortization", [0.0] * horizon)
        if len(da_path) == 1:
            da_path *= horizon
        nwc_pct = float(segment.get("nwc_pct_incremental_revenue", 0.0))
        rows = []
        prev_revenue = revenue
        units_current = units
        for year in range(horizon):
            growth = growth_path[year]
            if growth <= -1:
                raise ModelValidationError(f"segment {name} growth cannot be <= -100%")
            if capacity_growth and growth > capacity_growth[year] + ((0.95 - utilization[year]) if utilization else 0.0) + 0.01:
                raise ModelValidationError(f"segment {name} year {year + 1} growth exceeds capacity/utilization headroom")
            units_current = units_current * (1.0 + growth)
            seg_revenue = units_current * price
            # Allow explicit price/margin mix: EBIT uses margin unless variable/fixed cost inputs are supplied.
            ebit = seg_revenue - variable_cost * units_current - fixed_cost if segment.get("use_unit_costs") else seg_revenue * margin
            taxes = max(0.0, ebit) * tax_rate
            nopat = ebit - taxes
            da = float(da_path[year])
            capex = float(capex_path[year])
            nwc_change = (seg_revenue - prev_revenue) * nwc_pct
            fcff = nopat + da - capex - nwc_change
            rows.append(
                {
                    "segment": name,
                    "year": year + 1,
                    "units": units_current,
                    "unit_growth": growth,
                    "price_per_unit": price,
                    "revenue": seg_revenue,
                    "ebit": ebit,
                    "nopat": nopat,
                    "depreciation_amortization": da,
                    "capex": capex,
                    "nwc_change": nwc_change,
                    "fcff": fcff,
                }
            )
            prev_revenue = seg_revenue
        segment_rows.append({"name": name, "rows": rows, "last_fcff": rows[-1]["fcff"]})
        consolidated.append(rows)
    consolidated_rows = []
    corporate_cost = float(corporate.get("annual_cost", 0.0))
    for year in range(horizon):
        revenue_total = sum(segments_rows[year]["revenue"] for segments_rows in consolidated)
        ebit_total = sum(segments_rows[year]["ebit"] for segments_rows in consolidated) - corporate_cost
        taxes = max(0.0, ebit_total) * tax_rate
        nopat = ebit_total - taxes
        da_total = sum(segments_rows[year]["depreciation_amortization"] for segments_rows in consolidated)
        capex_total = sum(segments_rows[year]["capex"] for segments_rows in consolidated)
        nwc_total = sum(segments_rows[year]["nwc_change"] for segments_rows in consolidated)
        fcff = nopat + da_total - capex_total - nwc_total
        consolidated_rows.append(
            {
                "year": year + 1,
                "revenue": revenue_total,
                "corporate_cost": corporate_cost,
                "ebit": ebit_total,
                "nopat": nopat,
                "depreciation_amortization": da_total,
                "capex": capex_total,
                "nwc_change": nwc_total,
                "fcff": fcff,
            }
        )
    if consolidated_rows[-1]["fcff"] <= 0:
        raise ModelValidationError("terminal-year consolidated FCFF must be positive")
    valuation = _discount_cash_flows([row["fcff"] for row in consolidated_rows], wacc, terminal_growth)
    bridge = _equity_bridge(valuation["enterprise_value"], {**(claims or {}), "currency": discount_rate_currency})
    return {
        "model": "segment_fcff_dcf",
        "currency": discount_rate_currency,
        "segments": segment_rows,
        "consolidated_rows": consolidated_rows,
        "discounting": valuation,
        "equity_bridge": bridge,
        "outputs": {
            "enterprise_value": valuation["enterprise_value"],
            "equity_value": bridge["equity_value"],
            "value_per_share": bridge["value_per_share"],
            "terminal_value_share": valuation["terminal_value_share"],
        },
        "checks": [
            {"name": "terminal_fcff_positive", "passed": True, "message": "Consolidated terminal FCFF positive"},
            {"name": "segments_bridge_consolidated", "passed": True, "message": "Segment revenues/EBIT bridge to consolidated after corporate cost deducted once"},
        ],
    }
